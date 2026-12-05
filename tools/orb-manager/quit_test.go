package main

import (
	"context"
	"encoding/json"
	"net"
	"net/http"
	"os"
	"sync/atomic"
	"testing"
	"time"
)

// TestQuitStopsAReArmingSweep is the termination shape the bench saw on
// 2026-10-28, at test scale: a hub closed over live serial work waited on an op
// queue the sweep loop kept refilling, so quit looked like a hang while the
// second Ctrl-C it promised sat unread in the channel. quit now closes the sweep
// context BEFORE draining, so the loop's next pass sees ctx.Err and never starts
// the next op. The loop below is that refill, minus the USB: it re-arms a fresh
// read the moment its current one dies, for as long as its context lives. The
// assertions are the two halves of the fix: quit returns inside the grace, and
// the registry stays empty afterwards because no re-arm landed after the cancel.
func TestQuitStopsAReArmingSweep(t *testing.T) {
	old := quietQuitBudget
	quietQuitBudget = 300 * time.Millisecond
	defer func() { quietQuitBudget = old }()

	s := newHub()
	ctx, cancel := context.WithCancel(context.Background())
	s.stopCables = cancel

	var rearms int64
	loopDone := make(chan struct{})
	go func() {
		defer close(loopDone)
		for ctx.Err() == nil {
			job, octx, err := s.ops.start(ctx, "/dev/ttyACM0", opCmd, 0)
			if err != nil {
				return // registry shutting down: same exit the real loops take
			}
			<-octx.Done() // cancelled by quit (parent) or the registry (belt)
			s.ops.finish(job)
			atomic.AddInt64(&rearms, 1)
			time.Sleep(2 * time.Millisecond) // the sweep's re-arm cadence, shrunk
		}
	}()
	time.Sleep(30 * time.Millisecond) // let the loop take the port at least once

	start := time.Now()
	s.quit(&http.Server{})
	<-loopDone // the loop must end on its own: quit closed its context
	if d := time.Since(start); d > 3*time.Second {
		t.Errorf("quit spent %v on a refilling queue; the cancel is supposed to end the loop, not outrun it", d)
	}
	if got := atomic.LoadInt64(&rearms); got > 2 {
		t.Errorf("the sweep re-armed %d time(s) after quit; stopCables did not close its context", got)
	}
	time.Sleep(50 * time.Millisecond)
	if live := s.ops.running(); len(live) != 0 {
		t.Errorf("%d operation(s) live after quit returned: a re-arm slipped past the cancel", len(live))
	}
}

// TestQuitSavesStateOnTheWayOut is the second half of the same bench failure: the
// hub ended on a plain SIGTERM without running quit at all, so the lonely mark
// written by the erase a minute earlier never reached the file and the erased
// board came back as an orb on the next launch. quit is the last write that
// matters; this pins that it writes, with a forget as the mutation in flight.
func TestQuitSavesStateOnTheWayOut(t *testing.T) {
	dir := t.TempDir()
	path := dir + "/state.json"

	s := newHub()
	s.statePath = path
	s.lonely.mark("44:bd:8d:00:11:22") // the mark an erase just wrote

	s.quit(&http.Server{})

	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("quit left no state file: %v", err)
	}
	var got hubState
	if err := json.Unmarshal(raw, &got); err != nil {
		t.Fatalf("state file unreadable: %v", err)
	}
	if len(got.Lonely) != 1 || got.Lonely[0] != "44bd8d001122" {
		t.Fatalf("the lonely mark written before quit is not in the state file: %s", raw)
	}
}

// The quit guard, and the bench failure it answers (2026-10-26): closing the hub
// while a plain PING was live printed "1 port operation(s) live (cmd:/dev/ttyACM0);
// waiting up to 5m0s" and sat there — almost always. The old guard sheltered every
// kind for the full flash budget, but a read or a round-trip interrupted at any byte
// cannot half-write a board, and its stall lives below the context (a serial open or
// close that ignores cancellation), so waiting out its budget waits on nothing. The
// guard now shelters only kinds that write flash, and steps over a wedged reader
// after a short grace. These drive quit itself, with the grace shrunk so the wedge
// costs milliseconds and the pin still measures what it guards.

func TestQuitCancelsALiveRead(t *testing.T) {
	s := newHub()
	job, ctx, err := s.ops.start(context.Background(), "/dev/ttyACM0", opCmd, cmdBudget)
	if err != nil {
		t.Fatal(err)
	}
	go func() { <-ctx.Done(); s.ops.finish(job) }() // well-behaved: leaves on the cancel

	s.quit(&http.Server{})

	if ctx.Err() == nil {
		t.Error("quit left the cmd uncancelled")
	}
	if _, ok := s.ops.busy("/dev/ttyACM0"); ok {
		t.Error("quit returned while the cancelled cmd still held its port")
	}
}

// TestQuitWalksOverWedgedRead is the reported failure, shrunk to test scale: an op
// that never finishes — cancel honoured or not — must not hold quit anywhere near
// opQuitBudget. With the grace at 250 ms, quit returns on the grace's clock.
func TestQuitWalksOverWedgedRead(t *testing.T) {
	old := quietQuitBudget
	quietQuitBudget = 250 * time.Millisecond
	defer func() { quietQuitBudget = old }()

	s := newHub()
	_, ctx, err := s.ops.start(context.Background(), "/dev/ttyACM0", opCmd, cmdBudget)
	if err != nil {
		t.Fatal(err)
	} // deliberately never finished: this is the wedge

	start := time.Now()
	s.quit(&http.Server{})
	if d := time.Since(start); d > 3*time.Second {
		t.Errorf("quit spent %v on one wedged read; the grace is %v and the old 5-minute shelter is gone", d, quietQuitBudget)
	}
	if ctx.Err() == nil {
		t.Error("quit stepped over the wedged read without even cancelling it")
	}
}

// TestQuitStillSheltersFlashWrites holds the other hand of the fix: a live writer is
// never cancelled by quit and never stepped over. The finisher below doubles as the
// tripwire — if quit ever cancels the flash's context, the test fails outright.
func TestQuitStillSheltersFlashWrites(t *testing.T) {
	old := quietQuitBudget
	quietQuitBudget = 100 * time.Millisecond
	defer func() { quietQuitBudget = old }()

	s := newHub()
	job, ctx, err := s.ops.start(context.Background(), "/dev/ttyACM1", opFlash, 0)
	if err != nil {
		t.Fatal(err)
	}
	landed := make(chan error, 1)
	go func() {
		select {
		case <-ctx.Done():
			landed <- ctx.Err() // quit cancelled a writer: the one thing it must not do
		case <-time.After(300 * time.Millisecond):
			s.ops.finish(job)
			landed <- nil
		}
	}()

	start := time.Now()
	s.quit(&http.Server{})
	if err := <-landed; err != nil {
		t.Fatalf("quit cancelled the live flash: %v", err)
	}
	if d := time.Since(start); d < 300*time.Millisecond {
		t.Errorf("quit returned after %v, before the 300ms flash write could land", d)
	}
}

// TestWritesFlashClassification pins the split itself, so a new op kind cannot
// silently join the sheltered list — or leave it — without failing here.
func TestWritesFlashClassification(t *testing.T) {
	writers := []opKind{opFlash, opLonely, opWipe, opProvision}
	readers := []opKind{opProbe, opCmd, opConsole, opTheme}
	for _, k := range writers {
		if !k.writesFlash() {
			t.Errorf("%s stopped writing flash: quit would now kill it mid-block", k)
		}
	}
	for _, k := range readers {
		if k.writesFlash() {
			t.Errorf("%s joined the sheltered list: one wedged %s would hold quit for the full flash budget again", k, k)
		}
	}
}

// The owner's report (2026-11-18): on macOS a hub that quit left its own Chrome
// running on the hub's profile, and the next Chrome the owner opened was that
// one. Every quit ends with the hub's browser told to close, once.
func TestQuitClosesTheHubsBrowser(t *testing.T) {
	s := newHub()
	var closes int64
	s.closeAppBrowser = func() { atomic.AddInt64(&closes, 1) }
	s.quit(&http.Server{})
	if got := atomic.LoadInt64(&closes); got != 1 {
		t.Fatalf("quit closed the hub's browser %d time(s), want 1", got)
	}
}

// TestServeWaitsForQuitToCloseTheBrowser is a Mac owner's report (v1.9.16,
// 2026-12-05): closing the window left the hub's Chrome running. quit closes the
// browser after srv.Shutdown, and Shutdown makes Serve return at once, so a main
// that returned with Serve ended the process before the close ran. The hook here
// is slow on purpose: a serve that does not wait for quit returns before it lands.
func TestServeWaitsForQuitToCloseTheBrowser(t *testing.T) {
	s := newHub()
	var closed atomic.Bool
	s.closeAppBrowser = func() {
		time.Sleep(100 * time.Millisecond)
		closed.Store(true)
	}
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	srv := &http.Server{Handler: http.NotFoundHandler()}
	served := make(chan error, 1)
	go func() { served <- s.serveUntilQuit(srv, ln) }()
	// serving: one answered request, so the Shutdown below meets a live Serve
	res, err := http.Get("http://" + ln.Addr().String() + "/")
	if err != nil {
		t.Fatal(err)
	}
	_ = res.Body.Close()

	go s.quit(srv) // the window-close path: quit runs beside main
	select {
	case err := <-served:
		if err != nil {
			t.Fatalf("serveUntilQuit = %v, want nil after a quit", err)
		}
	case <-time.After(10 * time.Second):
		t.Fatal("serveUntilQuit never returned after quit")
	}
	if !closed.Load() {
		t.Fatal("serve returned before quit closed the hub's browser")
	}
}

// TestServeReturnsAListenFailure keeps the other half: a Serve that fails on its
// own is main's fatal, not a wait for a quit that never comes.
func TestServeReturnsAListenFailure(t *testing.T) {
	s := newHub()
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	_ = ln.Close()
	done := make(chan error, 1)
	go func() { done <- s.serveUntilQuit(&http.Server{}, ln) }()
	select {
	case err := <-done:
		if err == nil {
			t.Fatal("serveUntilQuit = nil on a closed listener, want its error")
		}
	case <-time.After(5 * time.Second):
		t.Fatal("serveUntilQuit waited on a quit after a listen failure")
	}
}
