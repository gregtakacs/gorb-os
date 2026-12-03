package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

// Bench v1.9.16c (M7): after a factory reset Bronze sat on its own setup hotspot, off the
// LAN, and its tile still read "Bronze · connected" at 95 s. These pin the three ways the
// hub now learns the truth: an announce older than the grace with no answered dial is not
// a present-tense claim, a dial the page made that got no answer is a dead verdict, and the
// orb's own "resetting" (its reply to the requester's factory/wait poll) marks the tile as
// reset until something at that address answers again.

func TestAnAgedAnnounceWithNoAnswerIsNotConnected(t *testing.T) {
	s := newHub()
	now := time.Now()
	rows := []orbRow{
		{IP: "192.0.2.10", Via: []string{"lan"}, AgeS: 95},
		{IP: "192.0.2.11", Via: []string{"lan"}, AgeS: 20},
		{IP: "192.0.2.12", Via: []string{"lan"}, AgeS: 95, OnCable: true},
	}
	s.annotateReachability(rows, now)
	if rows[0].Connected || rows[0].Reachable != "unknown" {
		t.Errorf("an announce 95 s old with no verdict reads connected=%v reachable=%q; want not connected, unknown",
			rows[0].Connected, rows[0].Reachable)
	}
	if !rows[1].Connected {
		t.Error("an announce 20 s old lost its claim before any dial said otherwise")
	}
	if !rows[2].Connected {
		t.Error("a board on a lead read not connected because its announce aged")
	}
	// A fresh dead verdict says not connected whatever the announce age.
	s.live.record("192.0.2.11", false, now)
	rows = []orbRow{{IP: "192.0.2.11", Via: []string{"lan"}, AgeS: 5}}
	s.annotateReachability(rows, now)
	if rows[0].Connected || rows[0].Reachable != "dead" {
		t.Errorf("a dead verdict reads connected=%v reachable=%q", rows[0].Connected, rows[0].Reachable)
	}
}

func TestAPageDialWithNoAnswerIsADeadVerdict(t *testing.T) {
	s := newHub()
	s.grants.learn("192.0.2.1") // TEST-NET-1: never routable, the dial fails
	s.live.record("192.0.2.1", true, time.Now())
	rr := httptest.NewRecorder()
	s.proxyOrb(rr, httptest.NewRequest(http.MethodGet, "/orb/192.0.2.1/api/v1/status", nil))
	if rr.Code != http.StatusBadGateway {
		t.Fatalf("status %d, want 502", rr.Code)
	}
	if alive, known := s.live.verdict("192.0.2.1", time.Now()); !known || alive {
		t.Errorf("after an unanswered page dial the verdict is alive=%v known=%v; want a fresh dead one", alive, known)
	}
	if body := rr.Body.String(); strings.Contains(body, "dial tcp") || strings.Contains(body, "Get \"") {
		t.Errorf("the refusal carries the raw Go error: %s", body)
	}
}

func TestAResettingOrbReadsAsResetUntilItAnswers(t *testing.T) {
	s := newHub()
	ip := "192.0.2.20"
	s.live.record(ip, true, time.Now().Add(-time.Minute)) // aged: no fresh verdict
	s.foldResetWait(ip, []byte(`{"state":"confirm"}`))
	if s.resetMarked(ip) {
		t.Fatal("a reset still waiting for the knob was taken as done")
	}
	s.foldResetWait(ip, []byte(`{"state":"resetting"}`))
	rows := []orbRow{{IP: ip, Via: []string{"lan"}, AgeS: 3, Connected: true}}
	s.annotateReachability(rows, time.Now())
	if !rows[0].Reset || rows[0].Connected || hasStr(rows[0].Via, "lan") {
		t.Errorf("a resetting orb reads reset=%v connected=%v via=%v; want reset, not connected, off the LAN",
			rows[0].Reset, rows[0].Connected, rows[0].Via)
	}
	// Something answers at that address again (the orb set up anew, same lease): the
	// fresh alive verdict outranks the mark, and the probe clears it.
	s.live.record(ip, true, time.Now())
	rows = []orbRow{{IP: ip, Via: []string{"lan"}, AgeS: 3}}
	s.annotateReachability(rows, time.Now())
	if rows[0].Reset || !rows[0].Connected {
		t.Errorf("an orb answering again still reads reset=%v connected=%v", rows[0].Reset, rows[0].Connected)
	}
	s.clearReset(ip)
	if s.resetMarked(ip) {
		t.Error("clearReset left the mark")
	}
}

// The tile's words come from the words file, and a reset orb has its own.
func TestTileBadgeSaysResetAndNotAnswering(t *testing.T) {
	app := readWebFileRaw(t, "app.js")
	fn := webFn(t, app, "function statusBadge(o)")
	for _, want := range []string{`o.reset === true`, `W("hub.fleet.reset-needs-setup")`, `W("hub.fleet.not-answering")`, `W("hub.fleet.connected")`} {
		if !strings.Contains(fn, want) {
			t.Errorf("statusBadge lost %s", want)
		}
	}
	if strings.Contains(fn, `"disconnected"`) || strings.Contains(fn, `return "connected"`) {
		t.Error("statusBadge still returns words that are not in the words file")
	}
}

// Bench v1.9.16d (M7): after a knob factory reset the tile went "connected", then
// "checking… · 270s" and never "not answering": every sweep dial was declined (the lane
// busy) or never ran, so no dead verdict was filed and the last alive one aged into
// "unknown" with nothing to end it. "Checking" now has a deadline counted from the last
// answer the address gave.
func TestCheckingEndsInNotAnswering(t *testing.T) {
	s := newHub()
	ip := "192.0.2.30"
	t0 := time.Now()
	s.live.record(ip, true, t0) // the orb answered once, then went to its own hotspot
	// The sweep asks and is declined every time: nothing is filed.
	s.live.probe = func(string) (bool, bool) { return false, false }
	row := func(age int) []orbRow { return []orbRow{{IP: ip, Via: []string{"lan"}, AgeS: age}} }

	at := t0.Add(50 * time.Second) // the alive verdict is stale (45 s), the deadline not yet
	s.live.check(ip)
	rows := row(90)
	s.annotateReachability(rows, at)
	if rows[0].Connected || rows[0].Reachable != "unknown" {
		t.Fatalf("50 s quiet reads connected=%v reachable=%q; want checking", rows[0].Connected, rows[0].Reachable)
	}
	at = t0.Add(liveCheckingMax + 5*time.Second)
	s.live.check(ip)
	rows = row(130)
	s.annotateReachability(rows, at)
	if rows[0].Connected || rows[0].Reachable != "silent" {
		t.Fatalf("%v quiet with no verdict reads connected=%v reachable=%q; want not answering (silent)",
			liveCheckingMax+5*time.Second, rows[0].Connected, rows[0].Reachable)
	}
	// An announce inside the grace keeps the row's claim: the deadline is about silence.
	rows = row(10)
	s.annotateReachability(rows, at)
	if !rows[0].Connected {
		t.Error("a row that announced 10 s ago read not connected")
	}
	// A board on a lead is connected whatever its address does.
	rows = []orbRow{{IP: ip, AgeS: 300, OnCable: true}}
	s.annotateReachability(rows, at)
	if !rows[0].Connected {
		t.Error("a board on a lead read not connected")
	}
	// The address answers again: alive, and the clock starts over.
	s.live.record(ip, true, at)
	rows = row(130)
	s.annotateReachability(rows, at.Add(time.Second))
	if !rows[0].Connected || rows[0].Reachable != "alive" {
		t.Errorf("an answering address reads connected=%v reachable=%q", rows[0].Connected, rows[0].Reachable)
	}
	if q := s.live.quietFor(ip, at.Add(time.Second)); q > 2*time.Second {
		t.Errorf("quietFor after a fresh answer is %v", q)
	}
}

// The badge words: a silent row is "not answering", in the words file.
func TestSilentRowSaysNotAnswering(t *testing.T) {
	app := readWebFileRaw(t, "app.js")
	fn := webFn(t, app, "function statusBadge(o)")
	if !strings.Contains(fn, `o.reachable === "unknown" ? W("hub.fleet.asking") : W("hub.fleet.not-answering")`) {
		t.Error("statusBadge no longer says not answering for every non-unknown silent row")
	}
}
