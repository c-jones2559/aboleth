// Command whatsapp is a linked device that reads your WhatsApp and saves what was said for aboleth.
//
// "whatsapp link" shows a QR code to scan with your phone. Without that it stays connected and saves what arrives.
// It never sends a message, marks anything as read or shows you as online. The WhatsApp library it uses tells WhatsApp
// that messages arrived, as every linked device has to, in the way that doesn't show as ticks for the sender.
//
// WhatsApp's terms don't allow clients other than its own. If it objects, this stops until someone starts it again.
package main

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"os"
	"os/signal"
	"path/filepath"
	"sync/atomic"
	"syscall"
	"time"

	"github.com/mdp/qrterminal/v3"
	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/proto/waCompanionReg"
	"go.mau.fi/whatsmeow/store"
	"go.mau.fi/whatsmeow/store/sqlstore"
	"go.mau.fi/whatsmeow/types"
	"go.mau.fi/whatsmeow/types/events"
	waLog "go.mau.fi/whatsmeow/util/log"
	"google.golang.org/protobuf/proto"
)

const (
	tidyEvery = 5 * time.Minute
	quiet     = 2 * time.Minute // how long without more history until linking counts as done
	longest   = time.Hour       // and how long to wait at the most
)

func folder(setting, usual string) string {
	if path := os.Getenv(setting); path != "" {
		return path
	}
	return usual
}

type reader struct {
	client *whatsmeow.Client
	saved  *saved
	latest atomic.Int64  // when history last arrived
	over   chan struct{} // WhatsApp has objected, or the device is no longer linked
}

func main() {
	syscall.Umask(0o077) // what it writes is private from the start
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err := run(ctx, len(os.Args) > 1 && os.Args[1] == "link"); err != nil {
		fmt.Fprintln(os.Stderr, "Stopped:", err)
		os.Exit(1)
	}
}

func run(ctx context.Context, link bool) error {
	saved, err := openSaved(filepath.Join(folder("ABOLETH_CHATS", "/chats"), "whatsapp.db"))
	if err != nil {
		return fmt.Errorf("couldn't open the chats folder: %w", err)
	}
	defer saved.Close()
	db, err := sql.Open("sqlite", "file:"+filepath.Join(folder("ABOLETH_SESSION", "/session"), "session.db")+
		"?_pragma=foreign_keys(1)&_pragma=busy_timeout(10000)")
	if err != nil {
		return err
	}
	defer db.Close()
	db.SetMaxOpenConns(1)
	log := waLog.Stdout("WhatsApp", "WARN", false)
	container := sqlstore.NewWithDB(db, "sqlite3", log)
	if err := container.Upgrade(ctx); err != nil {
		return fmt.Errorf("couldn't open the session folder: %w", err)
	}
	device, err := container.GetFirstDevice(ctx)
	if err != nil {
		return err
	}

	// What your phone shows under Linked devices, and a request for as much history as it will send.
	store.SetOSInfo("aboleth", [3]uint32{1, 0, 0})
	store.DeviceProps.PlatformType = waCompanionReg.DeviceProps_DESKTOP.Enum()
	store.DeviceProps.RequireFullSync = proto.Bool(true)
	store.DeviceProps.HistorySyncConfig.FullSyncDaysLimit = proto.Uint32(10000)
	store.DeviceProps.HistorySyncConfig.FullSyncSizeMbLimit = proto.Uint32(10240)

	r := &reader{client: whatsmeow.NewClient(device, log), saved: saved, over: make(chan struct{}, 1)}
	r.client.SynchronousAck = true // a message that couldn't be saved is sent again
	r.client.AddEventHandlerWithSuccessStatus(r.handle)
	defer r.client.Disconnect()
	if link {
		return r.link(ctx)
	}
	return r.stay(ctx)
}

// stay keeps the connection open. Without one it waits instead of ending, so that Docker doesn't start it over and over.
func (r *reader) stay(ctx context.Context) error {
	if r.client.Store.ID == nil {
		// Why it was unlinked is worth more than that it is.
		if r.saved.note("problem") == "" {
			r.saved.setNote("problem", "it isn't linked to your phone yet")
		}
		fmt.Println("Not linked. Stop this, and run: docker compose run --rm whatsapp link")
		<-ctx.Done()
		return nil
	}
	if err := r.connect(ctx); err != nil {
		return err // Docker tries again, waiting longer each time
	}
	every := time.NewTicker(tidyEvery)
	defer every.Stop()
	for {
		select {
		case <-ctx.Done():
			return nil
		case <-r.over:
			r.client.Disconnect()
			<-ctx.Done()
			return nil
		case <-every.C:
			r.tidy(ctx)
		}
	}
}

func (r *reader) connect(ctx context.Context) error {
	if err := r.client.ConnectContext(ctx); err != nil {
		return fmt.Errorf("couldn't connect to WhatsApp: %w", err)
	}
	return nil
}

func (r *reader) link(ctx context.Context) error {
	if r.client.Store.ID != nil {
		return errors.New("it's already linked. To link it again, remove aboleth under Linked devices on your phone first")
	}
	codes, err := r.client.GetQRChannel(ctx)
	if err != nil {
		return err
	}
	if err := r.connect(ctx); err != nil {
		return err
	}
	fmt.Println("On your phone, open WhatsApp > Settings > Linked devices > Link a device, and scan this. It changes every so often.")
	for item := range codes {
		switch item.Event {
		case whatsmeow.QRChannelEventCode:
			fmt.Println()
			qrterminal.GenerateHalfBlock(item.Code, qrterminal.L, os.Stdout)
		case whatsmeow.QRChannelSuccess.Event:
			return r.firstHistory(ctx)
		case whatsmeow.QRChannelTimeout.Event:
			return errors.New("nobody scanned it in time. Run it again for a new one")
		case whatsmeow.QRChannelClientOutdated.Event:
			return errors.New(outdated)
		case whatsmeow.QRChannelEventPasskeyRequest:
			return errors.New("WhatsApp asked for a passkey, which this can't give")
		case whatsmeow.QRChannelEventError:
			return fmt.Errorf("WhatsApp didn't link it: %w", item.Error)
		default:
			return fmt.Errorf("WhatsApp didn't link it (%s)", item.Event)
		}
	}
	return ctx.Err()
}

// firstHistory waits for what the phone sends after linking. If it's cut short, the rest arrives on the next connection.
func (r *reader) firstHistory(ctx context.Context) error {
	fmt.Println("\nLinked. Your phone is sending the history, so keep WhatsApp open on it. This can take a while.")
	began := time.Now()
	r.latest.Store(began.UnixNano())
	every := time.NewTicker(10 * time.Second)
	defer every.Stop()
	for before := -1; ; {
		select {
		case <-ctx.Done():
			return nil
		case <-r.over:
			return errors.New(r.saved.note("problem"))
		case <-every.C:
		}
		n := r.saved.count()
		if n != before {
			fmt.Printf("%d messages so far\n", n)
			before = n
		}
		if time.Since(time.Unix(0, r.latest.Load())) > quiet || time.Since(began) > longest {
			r.tidy(ctx)
			fmt.Println("That seems to be all. Start the reader now, as the README says. Anything more arrives by itself.")
			return nil
		}
	}
}

const outdated = "WhatsApp wants a newer version of the reader. Update aboleth, then rebuild it"

// objected notes what's wrong for the page, and stops.
func (r *reader) objected(why string) {
	fmt.Println("Stopped:", why)
	r.saved.setNote("problem", why)
	select {
	case r.over <- struct{}{}:
	default:
	}
}

// handle says whether an event was dealt with. WhatsApp sends a message again if it wasn't.
func (r *reader) handle(event any) bool {
	ctx := context.Background()
	var err error
	switch event := event.(type) {
	case *events.Connected:
		r.saved.setNote("problem", "")
		go func() {
			r.groups(ctx)
			r.tidy(ctx)
		}()
	case *events.Message:
		if row := r.row(ctx, event); row != nil {
			err = r.saved.add([]message{*row})
		}
	case *events.HistorySync:
		r.latest.Store(time.Now().UnixNano())
		err = r.history(ctx, event)
		r.latest.Store(time.Now().UnixNano())
	case *events.JoinedGroup:
		err = r.saved.setNames(map[string]string{event.JID.String(): event.Name})
	case *events.GroupInfo:
		if event.Name != nil {
			err = r.saved.setNames(map[string]string{event.JID.String(): event.Name.Name})
		}
	case *events.LoggedOut:
		r.objected(fmt.Sprintf("it was unlinked (%s). Link it again if your account is fine", event.Reason))
	case *events.TemporaryBan:
		r.objected("WhatsApp has banned your account for a while. Unlink aboleth on your phone")
	case *events.ClientOutdated:
		r.objected(outdated)
	case *events.ConnectFailure:
		r.objected(fmt.Sprintf("WhatsApp refused the connection (%d)", event.Reason))
	case *events.StreamReplaced:
		r.objected("something else is using the same link, so restart this one")
	}
	if err != nil { // the words of these are about the file, never about a message
		fmt.Println("Couldn't save:", err)
	}
	return err == nil
}

func (r *reader) history(ctx context.Context, event *events.HistorySync) error {
	var rows []message
	names := map[string]string{}
	for _, chat := range event.Data.GetConversations() {
		id, err := types.ParseJID(chat.GetID())
		if err != nil || !wanted(id) {
			continue
		}
		if id.Server == types.GroupServer && chat.GetName() != "" {
			names[id.String()] = chat.GetName()
		}
		for _, item := range chat.GetMessages() {
			found, err := r.client.ParseWebMessage(id, item.GetMessage())
			if err != nil {
				continue // a notice without a sender
			}
			if row := r.row(ctx, found); row != nil {
				rows = append(rows, *row)
			}
		}
	}
	if err := r.saved.setNames(names); err != nil {
		return err
	}
	return r.saved.add(rows)
}

func wanted(chat types.JID) bool { // not statuses, channels or bots
	return chat.Server == types.DefaultUserServer || chat.Server == types.HiddenUserServer || chat.Server == types.GroupServer
}

// known is someone's id with their phone number in it if that's known, because WhatsApp uses two kinds for the same person.
func (r *reader) known(ctx context.Context, id types.JID, others ...types.JID) types.JID {
	id = id.ToNonAD()
	if id.Server != types.HiddenUserServer {
		return id
	}
	for _, other := range others {
		if other.Server == types.DefaultUserServer && other.User != "" {
			return other.ToNonAD()
		}
	}
	if number, err := r.client.Store.LIDs.GetPNForLID(ctx, id); err == nil && !number.IsEmpty() {
		return number.ToNonAD()
	}
	return id
}

func (r *reader) row(ctx context.Context, event *events.Message) *message {
	info := event.Info
	if !wanted(info.Chat) || info.Timestamp.Unix() <= 0 {
		return nil
	}
	content, id := event.Message, info.ID
	if edit := edited(content); edit != nil {
		content, id = edit.GetEditedMessage(), edit.GetKey().GetID()
	}
	text := words(content)
	if text == "" {
		return nil
	}
	if event.IsEphemeral || event.SourceWebMsg.GetEphemeralDuration() > 0 || disappears(content) {
		text = disappearing
	}
	row := &message{id: id, at: float64(info.Timestamp.UnixMilli()) / 1000, mine: info.IsFromMe, text: text}
	if info.IsGroup || info.Chat.Server == types.GroupServer {
		row.chat = info.Chat.ToNonAD().String()
	} else if info.IsFromMe {
		row.chat = r.known(ctx, info.Chat, info.RecipientAlt).String()
	} else {
		row.chat = r.known(ctx, info.Chat, info.SenderAlt).String()
	}
	if !info.IsFromMe {
		row.author = r.known(ctx, info.Sender, info.SenderAlt).String()
	}
	return row
}

func (r *reader) groups(ctx context.Context) {
	found, err := r.client.GetJoinedGroups(ctx)
	if err != nil {
		return // the names from the history are still there
	}
	names := map[string]string{}
	for _, group := range found {
		names[group.JID.String()] = group.Name
	}
	r.report(r.saved.setNames(names))
}

// tidy saves the names there are by now, joins chats that turned out to be with the same person, and notes that it's still connected.
func (r *reader) tidy(ctx context.Context) {
	contacts, err := r.client.Store.Contacts.GetAllContacts(ctx)
	if err != nil {
		r.report(err)
		return
	}
	// Someone can be there under both kinds of id, and the best name of the two wins.
	names, best := map[string]string{}, map[string]int{}
	for id, contact := range contacts {
		who := r.known(ctx, id).String()
		for rank, name := range []string{contact.PushName, contact.BusinessName, contact.FullName} {
			if name != "" && rank+1 > best[who] {
				names[who], best[who] = name, rank+1
			}
		}
	}
	if own := r.client.Store.ID; own != nil {
		names[own.ToNonAD().String()] = "Yourself"
	}
	r.report(r.saved.setNames(names))
	for _, old := range r.saved.withoutNumber() {
		if id, err := types.ParseJID(old); err == nil {
			if now := r.known(ctx, id).String(); now != old {
				r.report(r.saved.join(old, now))
			}
		}
	}
	if r.client.IsConnected() && r.client.IsLoggedIn() {
		r.saved.setNote("seen", fmt.Sprint(time.Now().Unix()))
	}
}

func (r *reader) report(err error) {
	if err != nil {
		fmt.Println("Couldn't save:", err)
	}
}
