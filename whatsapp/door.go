package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"os"
	"strings"
	"sync"
	"time"

	waLog "go.mau.fi/whatsmeow/util/log"

	"go.mau.fi/whatsmeow/store/sqlstore"
	"rsc.io/qr"
)

const (
	unlinked = "unlinked" // nothing is linked, and WhatsApp isn't being asked anything
	waiting  = "waiting"  // asked for a code
	scanning = "code"     // there's a code to scan
	history  = "history"  // linked, and the phone is sending what it has
	linked   = "linked"
	stopped  = "stopped" // linked, but WhatsApp objected
)

// keeper looks after the link while the container runs. aboleth's page can ask it to link through a socket in a folder
// that only the two of them share. It can start and stop a link, and see the code. It can't get at the keys to one.
type keeper struct {
	container *sqlstore.Container
	saved     *saved
	log       waLog.Logger
	asked     chan struct{} // someone wants to link, or to try again

	mu      sync.Mutex
	state   string
	problem string   // why the last try didn't work
	code    []string // the squares of the QR code, as rows of 0 and 1. It's only ever in memory
	cancel  context.CancelFunc
	reader  *reader
	since   time.Time // when it was linked from the page
}

type answer struct {
	State    string   `json:"state"`
	Problem  string   `json:"problem"`
	Code     []string `json:"code"`
	Messages int      `json:"messages"`
}

func newKeeper(container *sqlstore.Container, saved *saved, log waLog.Logger) *keeper {
	return &keeper{container: container, saved: saved, log: log, asked: make(chan struct{}, 1), state: waiting}
}

func (k *keeper) set(state, problem string, code []string) {
	k.mu.Lock()
	defer k.mu.Unlock()
	k.state, k.problem, k.code = state, problem, code
}

// stay keeps the connection open. Without a link it waits for one instead of ending, so that Docker doesn't start it over and over.
func (k *keeper) stay(ctx context.Context) error {
	for ctx.Err() == nil {
		r, err := k.current(ctx)
		if err != nil {
			return err
		}
		if r.client.Store.ID != nil {
			if err := r.connect(ctx); err != nil {
				return err // Docker tries again, waiting longer each time
			}
			k.set(linked, "", nil)
		} else if r = k.link(ctx); r == nil {
			return nil
		}
		gone := r.keep(ctx)
		r.client.Disconnect()
		if gone {
			time.Sleep(time.Second) // the library is still removing it from the disk
		}
		if ctx.Err() != nil || gone {
			continue
		}
		k.set(stopped, "", nil)
		select {
		case <-ctx.Done():
		case <-k.asked:
			k.set(waiting, "", nil)
		}
	}
	return nil
}

// current is a reader for the link on disk, or for a new one if there isn't any.
func (k *keeper) current(ctx context.Context) (*reader, error) {
	device, err := k.container.GetFirstDevice(ctx)
	if err != nil {
		return nil, err
	}
	return newReader(device, k.saved, k.log), nil
}

// link waits until it's asked to link, and tries as often as it's asked. It gives back a connected reader, or nil when it's told to end.
func (k *keeper) link(ctx context.Context) *reader {
	// Why it was unlinked is worth more than that it is.
	if k.saved.note("problem") == "" {
		k.saved.setNote("problem", "it isn't linked to your phone yet")
	}
	fmt.Println("Not linked. Link it from aboleth's Settings page, or stop this and run: docker compose run --rm whatsapp link")
	k.set(unlinked, "", nil)
	for {
		select {
		case <-ctx.Done():
			return nil
		case <-k.asked:
		}
		r, err := k.try(ctx)
		if err == nil {
			return r
		}
		problem := err.Error()
		if errors.Is(err, context.Canceled) {
			problem = ""
		} else if errors.Is(err, errUnreachable) { // the rest is only of use in the logs
			fmt.Println(err)
			problem = errUnreachable.Error()
		}
		k.set(unlinked, problem, nil)
	}
}

func (k *keeper) try(ctx context.Context) (*reader, error) {
	r, err := k.current(ctx)
	if err != nil {
		return nil, err
	}
	if r.client.Store.ID != nil { // it was linked from the terminal in the meantime
		if err := r.connect(ctx); err != nil {
			return nil, err
		}
		k.set(linked, "", nil)
		return r, nil
	}
	attempt, cancel := context.WithCancel(ctx)
	defer cancel()
	k.mu.Lock()
	k.cancel = cancel
	k.mu.Unlock()
	if err := r.scan(ctx, attempt, func(code string) { k.set(scanning, "", squares(code)) }); err != nil {
		r.client.Disconnect()
		return nil, err
	}
	fmt.Println("Linked from the Settings page")
	r.latest.Store(time.Now().UnixNano())
	k.mu.Lock()
	defer k.mu.Unlock()
	k.state, k.problem, k.code, k.reader, k.since = history, "", nil, r, time.Now()
	return r, nil
}

func squares(text string) []string {
	code, err := qr.Encode(text, qr.L)
	if err != nil {
		return nil
	}
	rows := make([]string, code.Size)
	for y := range rows {
		var row strings.Builder
		for x := range code.Size {
			if code.Black(x, y) {
				row.WriteByte('1')
			} else {
				row.WriteByte('0')
			}
		}
		rows[y] = row.String()
	}
	return rows
}

// answer does what one word from the page asks for, and says how things are.
func (k *keeper) answer(word string) answer {
	k.mu.Lock()
	defer k.mu.Unlock()
	switch word {
	case "link": // an existing link is never touched
		if k.state == unlinked || k.state == stopped {
			k.state, k.problem = waiting, ""
			select {
			case k.asked <- struct{}{}:
			default:
			}
		}
	case "stop":
		if (k.state == waiting || k.state == scanning) && k.cancel != nil {
			k.cancel()
		}
	}
	found := answer{State: k.state, Problem: k.problem, Code: k.code}
	if k.state == history {
		found.Messages = k.saved.count()
		if k.reader.settled(k.since) {
			k.state, found.State = linked, linked
		}
	}
	return found
}

// open starts listening for the page. Each connection is one word, and then one answer.
func (k *keeper) open(path string) (net.Listener, error) {
	os.Remove(path) // left over from last time
	door, err := net.Listen("unix", path)
	if err != nil {
		return nil, err
	}
	go func() {
		for {
			line, err := door.Accept()
			if err != nil {
				return
			}
			go func() {
				defer line.Close()
				line.SetDeadline(time.Now().Add(5 * time.Second))
				word, err := bufio.NewReaderSize(line, 64).ReadSlice('\n')
				if err == nil {
					json.NewEncoder(line).Encode(k.answer(strings.TrimSpace(string(word))))
				}
			}()
		}
	}()
	return door, nil
}
