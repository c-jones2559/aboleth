package main

import (
	"context"
	"path/filepath"
	"testing"
	"time"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/proto/waAdv"
	"go.mau.fi/whatsmeow/proto/waCommon"
	"go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/proto/waHistorySync"
	"go.mau.fi/whatsmeow/proto/waWeb"
	"go.mau.fi/whatsmeow/store/sqlstore"
	"go.mau.fi/whatsmeow/types"
	"go.mau.fi/whatsmeow/types/events"
	"google.golang.org/protobuf/proto"
)

// Everything here is made up. The numbers are ones that Ofcom keeps for drama.
var (
	me    = types.NewJID("447700900001", types.DefaultUserServer)
	robin = types.NewJID("447700900002", types.DefaultUserServer)
	lid   = types.NewJID("99900002", types.HiddenUserServer)
	club  = types.NewJID("12036300001", types.GroupServer)
)

func madeUpReader(t *testing.T) *reader {
	folder := t.TempDir()
	s, err := openSaved(filepath.Join(folder, "whatsapp.db"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { s.Close() })
	container, err := sqlstore.New(context.Background(), "sqlite", "file:"+filepath.Join(folder, "session.db")+"?_pragma=foreign_keys(1)", nil)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { container.Close() })
	device := container.NewDevice()
	device.ID = &me
	device.Account = &waAdv.ADVSignedDeviceIdentity{Details: []byte{1}, AccountSignature: make([]byte, 64),
		AccountSignatureKey: make([]byte, 32), DeviceSignature: make([]byte, 64)}
	if err := container.PutDevice(context.Background(), device); err != nil {
		t.Fatal(err)
	}
	return &reader{client: whatsmeow.NewClient(device, nil), saved: s, over: make(chan struct{}, 1)}
}

func said(chat, sender types.JID, id string, m *waE2E.Message) *events.Message {
	event := &events.Message{RawMessage: m, Info: types.MessageInfo{ID: id, Timestamp: time.Unix(1784000000, 0), MessageSource: types.MessageSource{
		Chat: chat, Sender: sender, IsFromMe: sender == me, IsGroup: chat.Server == types.GroupServer}}}
	return event.UnwrapRaw()
}

func text(words string) *waE2E.Message { return &waE2E.Message{Conversation: proto.String(words)} }

func (r *reader) all(t *testing.T) map[string]message {
	rows, err := r.saved.Query("SELECT chat, id, at, mine, author, text FROM messages")
	if err != nil {
		t.Fatal(err)
	}
	defer rows.Close()
	found := map[string]message{}
	for rows.Next() {
		var m message
		if err := rows.Scan(&m.chat, &m.id, &m.at, &m.mine, &m.author, &m.text); err != nil {
			t.Fatal(err)
		}
		found[m.id] = m
	}
	return found
}

func TestSavingMessages(t *testing.T) {
	r := madeUpReader(t)
	for _, event := range []*events.Message{
		said(robin, me, "A", text("hello")),
		said(robin, robin, "B", text("hi")),
		said(club, robin, "C", &waE2E.Message{ImageMessage: &waE2E.ImageMessage{Caption: proto.String("look")}}),
		said(types.StatusBroadcastJID, robin, "D", text("a status")),
		said(robin, robin, "E", &waE2E.Message{ReactionMessage: &waE2E.ReactionMessage{Text: proto.String("👍")}}),
		said(robin, robin, "F", &waE2E.Message{ExtendedTextMessage: &waE2E.ExtendedTextMessage{Text: proto.String("secret"),
			ContextInfo: &waE2E.ContextInfo{Expiration: proto.Uint32(86400)}}}),
		said(robin, robin, "G", &waE2E.Message{EphemeralMessage: &waE2E.FutureProofMessage{Message: text("secret too")}}),
		said(robin, robin, "H", &waE2E.Message{ProtocolMessage: &waE2E.ProtocolMessage{Type: waE2E.ProtocolMessage_MESSAGE_EDIT.Enum(),
			Key: &waCommon.MessageKey{ID: proto.String("B")}, EditedMessage: text("hi!")}}),
		said(robin, robin, "I", &waE2E.Message{ProtocolMessage: &waE2E.ProtocolMessage{Type: waE2E.ProtocolMessage_REVOKE.Enum(),
			Key: &waCommon.MessageKey{ID: proto.String("B")}}}),
	} {
		if !r.handle(event) {
			t.Fatal("not handled")
		}
	}
	found := r.all(t)
	want := map[string]message{
		"A": {robin.String(), "A", 1784000000, true, "", "hello"},
		"B": {robin.String(), "B", 1784000000, false, robin.String(), "hi!"},
		"C": {club.String(), "C", 1784000000, false, robin.String(), "[photo] look"},
		"F": {robin.String(), "F", 1784000000, false, robin.String(), disappearing},
		"G": {robin.String(), "G", 1784000000, false, robin.String(), disappearing},
	}
	if len(found) != len(want) {
		t.Errorf("got %v", found)
	}
	for id, m := range want {
		if found[id] != m {
			t.Errorf("%s: got %+v, want %+v", id, found[id], m)
		}
	}
}

func TestOnePersonWithTwoIds(t *testing.T) {
	r, ctx := madeUpReader(t), context.Background()
	r.handle(said(lid, lid, "A", text("before the number was known")))
	r.handle(said(robin, robin, "B", text("after")))
	r.handle(said(club, lid, "C", text("in a group")))
	both := said(lid, lid, "D", text("with both"))
	both.Info.SenderAlt = robin
	r.handle(both)
	if err := r.client.Store.Contacts.PutContactName(ctx, robin, "Robin", "Robin  B"); err != nil {
		t.Fatal(err)
	}
	r.client.Store.Contacts.PutPushName(ctx, lid, "rob")
	r.client.StoreLIDPNMapping(ctx, lid, robin)
	r.tidy(ctx)
	for id, m := range r.all(t) {
		if (id != "C" && m.chat != robin.String()) || m.author != robin.String() {
			t.Errorf("%s: %+v", id, m)
		}
	}
	var name string
	r.saved.QueryRow("SELECT name FROM names WHERE id = ?", robin.String()).Scan(&name)
	if name != "Robin B" {
		t.Errorf("called %q", name)
	}
	before := r.saved.note("renamed")
	if r.tidy(ctx); before == "" || r.saved.note("renamed") != before {
		t.Error("the names count as changed when they didn't")
	}
}

func TestHistory(t *testing.T) {
	r := madeUpReader(t)
	item := func(id, words string, mine bool, ephemeral uint32) *waHistorySync.HistorySyncMsg {
		return &waHistorySync.HistorySyncMsg{Message: &waWeb.WebMessageInfo{Key: &waCommon.MessageKey{ID: proto.String(id), FromMe: proto.Bool(mine)},
			Participant: proto.String(robin.String()), MessageTimestamp: proto.Uint64(1577000000), Message: text(words), EphemeralDuration: proto.Uint32(ephemeral)}}
	}
	event := &events.HistorySync{Data: &waHistorySync.HistorySync{Conversations: []*waHistorySync.Conversation{{ID: proto.String(club.String()), Name: proto.String("Book Club"),
		Messages: []*waHistorySync.HistorySyncMsg{item("A", "old", false, 0), item("B", "mine", true, 0), item("C", "gone", false, 60)}}}}}
	for range 2 { // the same again changes nothing
		if !r.handle(event) {
			t.Fatal("not handled")
		}
	}
	found := r.all(t)
	if len(found) != 3 || found["A"].author != robin.String() || !found["B"].mine || found["C"].text != disappearing {
		t.Errorf("got %+v", found)
	}
}

func TestStopsWhenWhatsAppObjects(t *testing.T) {
	for _, event := range []any{&events.LoggedOut{Reason: events.ConnectFailureLoggedOut}, &events.TemporaryBan{}, &events.ClientOutdated{},
		&events.ConnectFailure{Reason: 400}, &events.StreamReplaced{}} {
		r := madeUpReader(t)
		r.handle(event)
		select {
		case <-r.over:
		default:
			t.Errorf("%T didn't stop it", event)
		}
		if r.saved.note("problem") == "" {
			t.Errorf("%T left no reason", event)
		}
	}
}
