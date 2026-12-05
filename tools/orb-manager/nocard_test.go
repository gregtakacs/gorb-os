package main

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// noCardHub answers the apps ledger the way the firmware does with no card mounted
// (orb_net.c's mounted:false branch, carrying orb_sd_why's sentence).
func noCardHub(t *testing.T, body string) *Server {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		if r.URL.Path == "/api/v1/apps" {
			w.Write([]byte(body))
			return
		}
		w.Write([]byte(`{}`))
	}))
	t.Cleanup(srv.Close)
	s := newHub()
	s.device = orbnet.NewClient(deviceTimeout)
	s.device.DevicePort = portOf(srv.URL)
	return s
}

// A new orb with an empty socket finishes its setup: the seed says so and what to do next,
// ends `done` rather than refused, and drops the wipe mark so a later join cannot erase the
// apps the owner installs by hand once a card is in (owner, 2026-11-07).
func TestSeedWithNoCardEndsSetUpAndSaysWhatIsNext(t *testing.T) {
	shortCardWait(t)
	for _, tc := range []struct{ why, want string }{
		{"no card answered: push it fully into the socket, or try another card", "has no SD card"},
		{"the card answered, but the orb cannot read its format: it needs FAT32", "cannot use its SD card (the card answered"},
		// the wait below ends on a card it could not read, and says what the last answer said
		{"no card in the socket", "has no SD card"},
	} {
		s := noCardHub(t, `{"mounted":false,"why":"`+tc.why+`","count":-1,"apps":[],"installed":[]}`)
		s.slate.mark("44bd8d782618")
		var steps []installStep
		if !s.seedEndsWithoutCard(context.Background(), "127.0.0.1", "44bd8d782618", func(st installStep) { steps = append(steps, st) }) {
			t.Fatalf("%q: the seed went on to the ladder over a board with no card", tc.why)
		}
		// a not-read-yet answer waits first, and says so on one line before the ending
		n := len(steps)
		if n < 2 || n > 3 || steps[n-2].Action != "nocard" || steps[n-1].Action != "done" ||
			(n == 3) != (tc.why == cardNotReadYet) {
			t.Fatalf("%q: steps %+v, want nocard then done (after one waiting line for a card not read yet)", tc.why, steps)
		}
		if note := steps[n-2].Note; !strings.Contains(note, tc.want) || !strings.Contains(note, "Install on Clock on the Apps tab") {
			t.Errorf("%q: the note does not say what happened and what to press: %s", tc.why, note)
		}
		if s.slate.pending("44bd8d782618") {
			t.Errorf("%q: the wipe mark stood, so the next join would erase the apps installed by hand", tc.why)
		}
	}
}

// A card in the socket, or a ledger that does not answer, is the ladder's to decide.
func TestSeedWithACardRunsTheLadder(t *testing.T) {
	s := noCardHub(t, `{"mounted":true,"count":0,"apps":[],"installed":[]}`)
	s.slate.mark("44bd8d782618")
	if s.seedEndsWithoutCard(context.Background(), "127.0.0.1", "44bd8d782618", func(installStep) {}) {
		t.Fatal("a mounted card ended the seed before the install")
	}
	if !s.slate.pending("44bd8d782618") {
		t.Error("a mounted card cleared the wipe mark")
	}
	s = noCardHub(t, `not json`)
	if s.seedEndsWithoutCard(context.Background(), "127.0.0.1", "", func(installStep) {}) {
		t.Fatal("an unreadable ledger ended the seed")
	}
}

// shortCardWait shrinks awaitCardRead's clock for a test.
func shortCardWait(t *testing.T) {
	t.Helper()
	w, p, b := seedCardWait, seedCardPoll, seedCardBeat
	seedCardWait, seedCardPoll, seedCardBeat = 300*time.Millisecond, 10*time.Millisecond, time.Hour
	t.Cleanup(func() { seedCardWait, seedCardPoll, seedCardBeat = w, p, b })
}

// cardSequenceHub answers the apps ledger with bodies in turn, the last one for good; an
// empty body is a read that fails, as a restarting orb's does.
func cardSequenceHub(t *testing.T, bodies ...string) (*Server, *atomic.Int32) {
	t.Helper()
	var n atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/v1/apps" {
			w.Header().Set("Content-Type", "application/json")
			w.Write([]byte(`{}`))
			return
		}
		i := int(n.Add(1)) - 1
		if i >= len(bodies) {
			i = len(bodies) - 1
		}
		if bodies[i] == "" {
			http.Error(w, "restarting", http.StatusServiceUnavailable)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Write([]byte(bodies[i]))
	}))
	t.Cleanup(srv.Close)
	s := newHub()
	s.device = orbnet.NewClient(deviceTimeout)
	s.device.DevicePort = portOf(srv.URL)
	return s, &n
}

const notReadYet = `{"mounted":false,"why":"no card in the socket","count":-1,"apps":[],"installed":[]}`

// The bench case (2026-12-05): setup over the cable reaches the seed while the orb is still in
// its setup boot, which never reads the card. The seed waits through the restart into the dial
// and installs onto the card that boot mounts, rather than ending "no SD card".
func TestSeedWaitsForTheSetupBootToReadTheCard(t *testing.T) {
	shortCardWait(t)
	s, reads := cardSequenceHub(t, notReadYet, notReadYet, "", "", notReadYet,
		`{"mounted":true,"count":0,"apps":[],"installed":[]}`)
	s.slate.mark("44bd8d782618")
	var steps []installStep
	if s.seedEndsWithoutCard(context.Background(), "127.0.0.1", "44bd8d782618", func(st installStep) { steps = append(steps, st) }) {
		t.Fatalf("the seed ended without apps over a card the orb had not read yet: %+v", steps)
	}
	if reads.Load() < 6 {
		t.Fatalf("the seed stopped asking after %d reads, before the dial boot answered", reads.Load())
	}
	if len(steps) != 1 || steps[0].Action != "waiting" || steps[0].Code != "hub.line.install.waiting-for-the-restart-after-wifi" {
		t.Fatalf("steps %+v, want the one waiting line", steps)
	}
	if !s.slate.pending("44bd8d782618") {
		t.Error("the wait cleared the wipe mark, so the adoption would skip its wipe")
	}
}

// The wait ends on the dial boot's own verdict: an empty socket there is a real no card.
func TestSeedWaitEndsOnARealEmptySocket(t *testing.T) {
	shortCardWait(t)
	s, _ := cardSequenceHub(t, notReadYet, "",
		`{"mounted":false,"why":"no card answered: push it fully into the socket, or try another card","count":-1,"apps":[],"installed":[]}`)
	var steps []installStep
	if !s.seedEndsWithoutCard(context.Background(), "127.0.0.1", "", func(st installStep) { steps = append(steps, st) }) {
		t.Fatal("an empty socket after the restart did not end the seed")
	}
	if n := len(steps); n < 2 || steps[n-2].Action != "nocard" || steps[n-1].Action != "done" {
		t.Fatalf("steps %+v, want the wait, then nocard and done", steps)
	}
}

// A cancelled run stops waiting at once rather than holding the route for the whole budget.
func TestSeedWaitStopsWithTheRun(t *testing.T) {
	shortCardWait(t)
	seedCardWait = time.Hour
	s, _ := cardSequenceHub(t, notReadYet)
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	start := time.Now()
	s.seedEndsWithoutCard(ctx, "127.0.0.1", "", func(installStep) {})
	if d := time.Since(start); d > 5*time.Second {
		t.Fatalf("a cancelled run waited %s", d)
	}
}
