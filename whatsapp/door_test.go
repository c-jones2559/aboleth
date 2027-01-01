package main

import (
	"bufio"
	"context"
	"encoding/json"
	"net"
	"path/filepath"
	"testing"
	"time"
)

func madeUpKeeper(t *testing.T) (*keeper, func(word string) answer) {
	r := madeUpReader(t)
	k := newKeeper(nil, r.saved, nil)
	k.reader = r
	path := filepath.Join(t.TempDir(), "door")
	for range 2 { // what's left over from last time isn't in the way
		door, err := k.open(path)
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { door.Close() })
	}
	return k, func(word string) (found answer) {
		line, err := net.Dial("unix", path)
		if err != nil {
			t.Fatal(err)
		}
		defer line.Close()
		line.Write([]byte(word + "\n"))
		if err := json.NewDecoder(bufio.NewReader(line)).Decode(&found); err != nil {
			t.Fatal(err)
		}
		return found
	}
}

func TestThePageCanLinkAndStop(t *testing.T) {
	k, say := madeUpKeeper(t)
	k.set(unlinked, "nobody scanned it", nil)
	if found := say("look"); found.State != unlinked || found.Problem == "" || len(k.asked) != 0 {
		t.Errorf("looking: %+v", found)
	}
	if found := say("link"); found.State != waiting || found.Problem != "" || len(k.asked) != 1 {
		t.Errorf("linking: %+v", found)
	}
	say("link") // twice is the same as once
	k.set(scanning, "", squares("2@made-up,words"))
	if found := say("look"); len(found.Code) < 21 || len(found.Code) != len(found.Code[0]) || found.Code[0][:8] != "11111110" {
		t.Errorf("code: %+v", found)
	}
	attempt, cancel := context.WithCancel(context.Background())
	k.cancel = cancel
	if say("stop"); attempt.Err() == nil {
		t.Error("it didn't stop")
	}
}

func TestThePageLeavesALinkAlone(t *testing.T) {
	k, say := madeUpKeeper(t)
	_, k.cancel = context.WithCancel(context.Background())
	for _, state := range []string{linked, history} {
		k.since = time.Now()
		k.reader.latest.Store(time.Now().UnixNano())
		k.set(state, "", nil)
		for _, word := range []string{"link", "stop", "nonsense", ""} {
			if found := say(word); found.State != state || len(k.asked) != 0 {
				t.Errorf("%s while %s: %+v", word, state, found)
			}
		}
	}
	k.reader.latest.Store(time.Now().Add(-time.Hour).UnixNano())
	if found := say("look"); found.State != linked {
		t.Errorf("the history never ends: %+v", found)
	}
	k.set(stopped, "", nil)
	if say("link"); len(k.asked) != 1 {
		t.Error("it can't be tried again")
	}
}

// Without a network, a try ends with a reason, and the next one can start.
func TestALinkThatFails(t *testing.T) {
	r := madeUpReader(t)
	k := newKeeper(nil, r.saved, nil)
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if err := r.scan(ctx, ctx, func(string) {}); err == nil {
		t.Error("it linked something that has a link already")
	}
	if k.link(ctx) != nil || k.state != unlinked || r.saved.note("problem") == "" {
		t.Errorf("%s", k.state)
	}
}
