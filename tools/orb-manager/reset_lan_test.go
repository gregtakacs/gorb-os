package main

// The Manager's LAN factory reset, end to end: the dialog's POST /api/v1/factory
// asks an enforcing orb, the orb answers with a card on its glass naming the hub
// as the requester, and the knob — the fake's Knob, the human's finger — settles
// it.  The hub's signing proxy is the only road: the allow-list must carry the
// two watch paths beside /factory, a second door answers as the board's own 409,
// a confirmed card ends the pair the dialog lived behind, and a cancelled one
// leaves every secret standing.  These drive the routes the web flow calls, with
// the same folds and signature; the web flow's own shape is pinned in
// webui_test.go and exercised by hand against a real orb.

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
)

// resetPaired is the enforcing double and a hub that holds its manager row: the
// shape a paired Manager sits in. The card on the glass names the caller the orb
// paired under, which pairSeed and pairStore write in lockstep.
type resetPaired struct {
	fake *orbfake.Orb
	s    *Server
}

const resetCallerName = "Orb Manager on testhost"

func resetPairedHub(t *testing.T) *resetPaired {
	t.Helper()
	f := orbfake.New()
	ts := pairFake(t, f)
	hubSecret, _ := pairSeed(t, f)
	s := pairHub(t, ts)
	pairStore(t, s, pairHubID, hubSecret)
	foldHubStatus(t, s)
	return &resetPaired{fake: f, s: s}
}

// foldHubStatus is the GET /api/v1/status the page always issues first: it hands
// the hub the address, boot and clock the signed envelopes fold from.
func foldHubStatus(t *testing.T, s *Server) {
	t.Helper()
	rr := httptest.NewRecorder()
	s.proxyOrb(rr, httptest.NewRequest(http.MethodGet, "/orb/"+testOrbIP+"/api/v1/status", nil))
	if rr.Code != 200 {
		t.Fatalf("status fold: code=%d, want the hub to read its own orb", rr.Code)
	}
}

// lanPost proxies one POST with a JSON body, exactly as hubFetch sends it, and
// decodes the answer the flow reads.
func lanPost(t *testing.T, h *resetPaired, uri, body string) (int, map[string]any) {
	t.Helper()
	rr := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPost, uri, strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	h.s.proxyOrb(rr, req)
	var j map[string]any
	if err := json.Unmarshal(rr.Body.Bytes(), &j); err != nil {
		if rr.Code == 200 {
			t.Fatalf("%s: code 200 but body %q is not the JSON the flow reads", uri, rr.Body.String())
		}
		return rr.Code, nil
	}
	return rr.Code, j
}

// lanSignedGet proxies one signed GET — the proof of an intact (or gone) pair.
func lanSignedGet(t *testing.T, h *resetPaired, uri string) int {
	t.Helper()
	rr := httptest.NewRecorder()
	h.s.proxyOrb(rr, httptest.NewRequest(http.MethodGet, uri, nil))
	return rr.Code
}

// waitResetGlass waits out the arm delay, looking at the glass: while a card
// stands there, the knob has a decision to make. It returns the moment the card
// is up, and fails if none ever stands.
func waitResetGlass(t *testing.T, h *resetPaired) {
	t.Helper()
	deadline := time.Now().Add(8 * time.Second)
	for time.Now().Before(deadline) {
		if name, _, _, ok := h.fake.ResetOnGlass(); ok {
			if name != resetCallerName {
				t.Fatalf("the card names requester %q, want %q", name, resetCallerName)
			}
			return
		}
		time.Sleep(20 * time.Millisecond)
	}
	t.Fatal("no factory card ever stood on the glass")
}

// A press of the dialog's Reset button arms the card: the hub signs, the enforcing
// fake answers 200 with the card's id, and the glass shows the hub by its paired
// name and the manager kind — never "the cable".
func TestResetLanArmsTheCardTheKnobAnswers(t *testing.T) {
	h := resetPairedHub(t)
	code, j := lanPost(t, h, "/orb/"+testOrbIP+"/api/v1/factory", `{"confirm":"ALL"}`)
	if code != 200 {
		t.Fatalf("factory POST: code=%d, want 200 confirm; body %v", code, j)
	}
	if id, _ := j["reset"].(string); len(id) != 16 {
		t.Fatalf("factory POST: want a 16 hex reset id, got %v", j)
	}
	name, kind, state, ok := h.fake.ResetOnGlass()
	if !ok {
		t.Fatal("the orb shows no factory card")
	}
	if name != resetCallerName || kind != "manager" {
		t.Errorf("card shows %q kind=%s state=%s, want the hub by its paired name as a manager request", name, kind, state)
	}
}

// A second door while a card stands answers as the board's own 409 card_busy,
// forwarded whole: a reset waiting on a knob is nobody else's to interrupt.
func TestResetLanSecondDoorIsTheBoardBusyCard(t *testing.T) {
	h := resetPairedHub(t)
	if code, j := lanPost(t, h, "/orb/"+testOrbIP+"/api/v1/factory", `{"confirm":"ALL"}`); code != 200 {
		t.Fatalf("first POST: code=%d, want 200; %v", code, j)
	}
	code, j := lanPost(t, h, "/orb/"+testOrbIP+"/api/v1/factory", `{"confirm":"ALL"}`)
	if code != 409 {
		t.Fatalf("second POST: code=%d, want the board's own 409", code)
	}
	if c, _ := j["code"].(string); c != "card_busy" {
		t.Errorf("second POST body=%v, want the board's card_busy code forwarded", j)
	}
}

// The knob is the confirm. Past the arm delay a press settles the card as
// confirmed, the watch answers resetting, and once the board has wiped its own
// secrets the next signed call comes back the fake's 401 unpaired — the road the
// panel drives really ends the pair, and that is the ending its sentences tell.
func TestResetLanKnobConfirmErasesAndEndsThePair(t *testing.T) {
	h := resetPairedHub(t)
	code, j := lanPost(t, h, "/orb/"+testOrbIP+"/api/v1/factory", `{"confirm":"ALL"}`)
	if code != 200 {
		t.Fatalf("factory POST: code=%d, want 200; %v", code, j)
	}
	id, _ := j["reset"].(string)
	waitResetGlass(t, h)
	// The knob ignores presses before the card's 1500 ms arm delay, and the fake's
	// clock steps in whole seconds (§3.2): two seconds is the honest wait.
	time.Sleep(2300 * time.Millisecond)
	h.fake.Knob(true)
	deadline := time.Now().Add(8 * time.Second)
	for {
		code, j = lanPost(t, h, "/orb/"+testOrbIP+"/api/v1/factory/wait", `{"reset":"`+id+`"}`)
		if (code == 200 && j["state"] == "resetting") || time.Now().After(deadline) {
			break
		}
		time.Sleep(250 * time.Millisecond)
	}
	if code != 200 || j["state"] != "resetting" {
		t.Fatalf("wait after the press: code=%d body=%v, want 200 {state:resetting}", code, j)
	}
	// The fake applies the wipe two seconds under the confirmed press; the next
	// signed call is the one that feels it — the orb no longer knows this caller.
	for {
		if code := lanSignedGet(t, h, "/orb/"+testOrbIP+"/api/v1/paired"); code == 401 {
			break
		} else if time.Now().After(deadline) {
			t.Fatal("the reset never reached the keyring — the pair still answers /paired")
		}
		time.Sleep(100 * time.Millisecond)
	}
}

// A fresh card cancelled is gone, its watch answers the hub's 410 no_reset, and
// every secret still stands. The knob's turn is not a press.
func TestResetLanCancelBeforeThePressKeepsEverySecret(t *testing.T) {
	h := resetPairedHub(t)
	code, j := lanPost(t, h, "/orb/"+testOrbIP+"/api/v1/factory", `{"confirm":"ALL"}`)
	if code != 200 {
		t.Fatalf("factory POST: code=%d, want 200; %v", code, j)
	}
	id, _ := j["reset"].(string)
	if code, j := lanPost(t, h, "/orb/"+testOrbIP+"/api/v1/factory/cancel", `{"reset":"`+id+`"}`); code != 200 || j["state"] != "cancelled" {
		t.Fatalf("cancel: code=%d body=%v, want 200 {state:cancelled}", code, j)
	}
	if _, _, _, ok := h.fake.ResetOnGlass(); ok {
		t.Error("the cancelled card still stands on the glass")
	}
	if code, j := lanPost(t, h, "/orb/"+testOrbIP+"/api/v1/factory/wait", `{"reset":"`+id+`"}`); code != http.StatusGone {
		t.Errorf("wait after the cancel: code=%d body=%v, want 410", code, j)
	} else if c, _ := j["code"].(string); c != "no_reset" {
		t.Errorf("wait after the cancel: body=%v, want the hub's no_reset code", j)
	}
	if code := lanSignedGet(t, h, "/orb/"+testOrbIP+"/api/v1/paired"); code != 200 {
		t.Errorf("paired after the cancel: code=%d, want the pair untouched", code)
	}
}

// The proxy forwards the two watch paths as POSTs, signed like every other call
// the flow makes, and refuses their GET shapes the way it refuses everything the
// allow-list does not carry.
func TestResetLanWatchPathsAreForwardedAndTheirGetsRefused(t *testing.T) {
	h := resetPairedHub(t)
	if code, _ := lanPost(t, h, "/orb/"+testOrbIP+"/api/v1/factory/wait", `{"reset":"0000000000000000"}`); code != http.StatusGone {
		t.Fatalf("wait with no card: code=%d, want the board's own 410, not a hub refusal", code)
	}
	if code, j := lanPost(t, h, "/orb/"+testOrbIP+"/api/v1/factory/cancel", `{"reset":"0000000000000000"}`); code != http.StatusGone {
		t.Fatalf("cancel of an unknown id: code=%d body=%v, want the board's own 410, not a hub refusal", code, j)
	}
	for _, p := range []string{"/api/v1/factory/wait", "/api/v1/factory/cancel"} {
		if code := lanSignedGet(t, h, "/orb/"+testOrbIP+p); code != http.StatusForbidden {
			t.Errorf("GET %s: code=%d, want 403 from the hub's allow-list", p, code)
		}
	}
}
