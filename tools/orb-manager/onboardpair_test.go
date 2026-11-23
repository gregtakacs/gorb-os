package main

import (
	"context"
	"encoding/hex"
	"net/http"
	"strings"
	"testing"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbauth"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
)

// F28 (owner ruling, 2026-11-22): cable onboarding pairs over the cable in the same session,
// then always seeds the clock and its Skeleton. On the bench the erase took the pairing with
// it: after the cable flash and the Wi-Fi provision every read answered 401, the seed never
// ran, and the pane said nothing about why.

// webFn cuts one top-level function out of a web file for the text gates.
func webFn(t *testing.T, src, decl string) string {
	t.Helper()
	at := strings.Index(src, decl)
	if at < 0 {
		t.Fatalf("no %q in the web source", decl)
	}
	fn := src[at:]
	if n := strings.Index(fn[1:], "\nfunction "); n > 0 {
		fn = fn[:n+1]
	}
	if n := strings.Index(fn[1:], "\nasync function "); n > 0 {
		fn = fn[:n+1]
	}
	return fn
}

// The join's order, as the page runs it: Wi-Fi joined -> pair over the cable -> home -> seed.
func TestOnboardingPairsOverTheCableBeforeTheHomeAndTheSeed(t *testing.T) {
	app := readWebFile(t, "app.js")
	done := webFn(t, app, "function joinDone(ip, st)")
	p, h, a := strings.Index(done, "joinPair(ip)"), strings.Index(done, "setJoinHome(ip)"), strings.Index(done, "autoInstall(ip)")
	if p < 0 || h < 0 || a < 0 || !(p < h && h < a) {
		t.Fatalf("joinDone must pair (%d), then set the home (%d), then seed (%d)", p, h, a)
	}
	// A pair that did not land is said, with the way to pair by hand, and the window lets go.
	fail := done[p:h]
	for _, want := range []string{"if (why)", "releaseSeed(", "could not pair with the orb over the cable",
		"Pairing face", "return;"} {
		if !strings.Contains(fail, want) {
			t.Errorf("a failed cable pair is swallowed: joinDone's failure branch lacks %q", want)
		}
	}

	pair := webFn(t, app, "async function joinPair(ip)")
	for _, want := range []string{
		`"/api/orb/paired?ip="`,            // already paired: a second pair would only add a row
		`if (!provPort) return "the cable`, // the cable gone is said, not waited on
		`cable: true, port: provPort`,      // the existing cable verb, no knob press
		`d.state === "paired"`,
		`(d && said(d))`, // the hub's own sentence on a refusal, in words when it is coded
	} {
		if !strings.Contains(pair, want) {
			t.Errorf("joinPair lacks %q", want)
		}
	}

	// The watch's no-address ending still holds the cable: it pairs there too and says so.
	at := strings.Index(app, `joinPair("").then((why) => {`)
	if at < 0 || !strings.Contains(app[at:at+600], "could not pair with it over the cable") {
		t.Error("the no-address ending neither pairs over the cable nor says why it did not")
	}

	// The seed is the join's own clock run every time — never gated on the card's wipe word,
	// which a full flash erase never sends (the owner's correction, 2026-11-22).
	seed := webFn(t, app, "async function autoInstall(ip)")
	if !strings.Contains(seed, `streamInstall(ip, "clock", true, frame, false, false`) {
		t.Error("the onboarding seed is no longer the clock's automatic run")
	}
	if strings.Contains(seed, "wipe") {
		t.Error("the onboarding seed is gated on the card's wipe word; it must run after every cable onboarding")
	}
}

// The two hub doors joinPair stands on, against the enforcing fake: the paired read refuses an
// unpaired hub (so the page pairs), the cable verb pairs with no press, and the paired read then
// answers 200 (so a later join of the same session does not pair twice).
func TestTheCablePairTurnsTheJoinsPairedReadGreen(t *testing.T) {
	f := orbfake.New()
	ts, _ := pairFakeRecord(t, f)
	s := pairHub(t, ts)
	if code, _, raw := pairCall(t, s, http.MethodGet, "/api/orb/paired?ip=127.0.0.1", nil); code == http.StatusOK {
		t.Fatalf("an unpaired hub read the paired list: %d %s — joinPair would skip the pair", code, raw)
	}
	secret := pairRand(t)
	callerID := "0de2c0ffee15b00d"
	seedRows(t, f, pairRow{callerID, "Orb Manager on testhost", "manager",
		orbauth.ScopeOf["control"] | orbauth.ScopeOf["read"], secret})
	s.cables = pairHeld("/dev/ttyTEST0")
	s.pairCable = func(ctx context.Context, port, name string) (string, string, string, error) {
		return callerID, hex.EncodeToString(secret), "", nil
	}
	code, m, raw := pairCall(t, s, http.MethodPost, "/api/orb/pair",
		map[string]any{"ip": "127.0.0.1", "cable": true, "port": "/dev/ttyTEST0"})
	if code != http.StatusOK || m["state"] != "paired" {
		t.Fatalf("the cable pair answered %d %s", code, raw)
	}
	if code, _, raw := pairCall(t, s, http.MethodGet, "/api/orb/paired?ip=127.0.0.1", nil); code != http.StatusOK {
		t.Fatalf("after the cable pair the paired read is %d %s — the seed would meet 401 again", code, raw)
	}

	// A cable the hub no longer holds is a 409 in words, which joinPair shows as it is.
	s2 := pairHub(t, ts)
	s2.cables = pairHeld()
	code, m, raw = pairCall(t, s2, http.MethodPost, "/api/orb/pair",
		map[string]any{"ip": "127.0.0.1", "cable": true, "port": "/dev/ttyTEST0"})
	if code != http.StatusConflict || !strings.Contains(m["error"].(string), "not on a cable") {
		t.Errorf("an unheld cable answered %d %s", code, raw)
	}
}
