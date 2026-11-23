package orbfake

// The one card on the glass, tested where the three cards meet: over HTTP, at an enforcing double,
// with signed requests, and with K1's confirm card actually HELD — the OTA request standing in the
// router's task waiting for a knob a test moves with Orb.Knob, the way a person's hand moves it.
//
// Every case here is a hostile one, in the sense that two cards were asked for at once and the
// double has to say which one it showed. The rule they all read the same way is the one the firmware
// has had since K1: one card on the glass, and the ask that arrived second is the one refused. The
// immediate fixture answers (the words SetKnobAnswer files) are k1_test.go's subject; "hold" is this
// file's, because it is the only answer that makes the card a state a caller can collide with.

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbauth"
)

// k2Older and k2Running are the two stamps this file pushes: an image that the order gate cannot
// call newer than what the board runs, which is the only kind that raises the card at all.
const (
	k2Running = "v1.2.38+2222222"
	k2Older   = "v1.2.37+1111111"
)

// otaAnswer is one OTA push's reply as the goroutine that is waiting for it hands it back: the wire's
// status and body, and the transport error a caller that hung up leaves behind.
type otaAnswer struct {
	status int
	body   string
	err    error
}

// holdOTA is the push that raises the card. It is signed here, with the same oracle signedBy signs
// with, and sent on its own goroutine with the caller's context — because the whole point is that the
// answer arrives later, possibly when the test has stopped wanting it.
func holdOTA(ctx context.Context, srv *httptest.Server, id string, secret []byte, boot string,
	body []byte, path string) <-chan otaAnswer {
	n, err := orbauth.NewNonce()
	if err != nil {
		ch := make(chan otaAnswer, 1)
		ch <- otaAnswer{err: err}
		return ch
	}
	h := orbauth.Sign(secret, http.MethodPost, path, body, statusEpoch, n, boot, id)
	hdr := h.Map()
	return otaPush(ctx, srv, path, body, hdr)
}

// otaPush is the same send with the headers the caller built, which is what a run with the auth down
// needs: those doors answer an unsigned request, and the card they raise is the same card.
func otaPush(ctx context.Context, srv *httptest.Server, path string, body []byte,
	hdr map[string]string) <-chan otaAnswer {
	ch := make(chan otaAnswer, 1)
	go func() {
		req, err := http.NewRequestWithContext(ctx, http.MethodPost, srv.URL+path,
			bytes.NewReader(body))
		if err != nil {
			ch <- otaAnswer{err: err}
			return
		}
		for k, v := range hdr {
			req.Header.Set(k, v)
		}
		req.ContentLength = int64(len(body))
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			ch <- otaAnswer{err: err}
			return
		}
		defer resp.Body.Close()
		var buf bytes.Buffer
		_, _ = buf.ReadFrom(resp.Body)
		ch <- otaAnswer{status: resp.StatusCode, body: buf.String()}
	}()
	return ch
}

// cardUp is the poll for a card going up, and cardDown the poll for it coming back down: no test
// here sleeps for a fixed while and hopes, which is what a slow runner turns into a flake.
func cardUp(t *testing.T, o *Orb) (string, string) {
	t.Helper()
	deadline := time.Now().Add(4 * time.Second)
	for time.Now().Before(deadline) {
		if title, body, ok := o.ConfirmOnGlass(); ok {
			return title, body
		}
		time.Sleep(5 * time.Millisecond)
	}
	t.Fatal("no confirm card went up")
	return "", ""
}

func cardDown(t *testing.T, o *Orb) {
	t.Helper()
	deadline := time.Now().Add(4 * time.Second)
	for time.Now().Before(deadline) {
		if _, _, ok := o.ConfirmOnGlass(); !ok {
			return
		}
		time.Sleep(5 * time.Millisecond)
	}
	t.Fatal("the confirm card never came down")
}

// heldCard is the setup every test here starts from: an enforcing double with a paired manager, a
// board running k2Running, the knob set to wait for a real press, and a patience a test can name
// rather than the firmware's minute. The card this leaves on the glass belongs to the returned
// answer channel, and only the press the test files ends the wait.
func heldCard(t *testing.T, wait time.Duration, opts ...func(*Orb),
) (*Orb, *httptest.Server, string, []byte, <-chan otaAnswer) {
	t.Helper()
	return heldCardCtx(context.Background(), t, wait, opts...)
}

// TestHeldConfirmCardIsTheGlassUntilAPressIsTheWholeRule: the card is up, so every other ask is
// refused, and the press that finally lands is the one that stages the image the card was about.
func TestHeldConfirmCardIsTheGlassUntilAPress(t *testing.T) {
	f, srv, id, secret, ans := heldCard(t, 8*time.Second)

	title, body := cardUp(t, f)
	if title != "OLDER FIRMWARE" {
		t.Errorf("the card's title is %q, and an older install says OLDER FIRMWARE", title)
	}
	for _, want := range []string{k2Older, k2Running, "Press the knob to allow", "Turn it to cancel"} {
		if !strings.Contains(body, want) {
			t.Errorf("the card's body %q does not name %q", body, want)
		}
	}

	// §3.1's pairing door, §3.2's reset door, and §7's two control doors, all while K1's card stands.
	signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/pair/begin",
		[]byte(`{"name":"Guest","kind":"sdk","commit":`+strconv.Quote(strings.Repeat("ab", 32))+`}`)).
		refusal(t, 409, "card_busy", "another request is waiting on the orb's screen")
	signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/factory", []byte(`{"confirm":"ALL"}`)).
		refusal(t, 409, "card_busy", "another request is waiting on the orb's screen")
	if _, _, _, ok := f.ResetOnGlass(); ok {
		t.Error("the refused reset left a reset card standing under the confirm card")
	}
	for _, tc := range []struct{ path, body string }{
		{"/api/v1/control/knob", `{"press":true}`},
		{"/api/v1/control/show", `{"slug":"pomodoro"}`},
	} {
		signedBy(t, srv, id, secret, http.MethodPost, tc.path, []byte(tc.body)).
			refusal(t, 409, "confirm_on_glass", "a confirmation is waiting on the orb's screen")
	}

	// A second ask of the same kind is the one refusal the OTA door answers itself: the slot is
	// taken, so the second image never got a card and never got staged.
	again := holdOTA(context.Background(), srv, id, secret, f.Boot(), k1Image(k2Older), "/api/v1/ota")
	select {
	case a := <-again:
		if a.status != 409 || !strings.Contains(a.body, `"confirm_busy"`) {
			t.Errorf("a second ask under the card -> %d %s, want 409 confirm_busy", a.status, a.body)
		}
	case <-time.After(4 * time.Second):
		t.Fatal("the second ask was held too, which is two cards on one glass")
	}
	if n, _, _ := f.OTAState(); n != 0 {
		t.Fatal("the refused second ask staged an image")
	}

	// The press. The first request is the one it answers, and it answers with the staging the caller
	// was told to wait for.
	f.Knob(true)
	var a otaAnswer
	select {
	case a = <-ans:
	case <-time.After(4 * time.Second):
		t.Fatal("the press did not answer the held request")
	}
	if a.err != nil || a.status != 200 || !strings.Contains(a.body, `"staged"`) {
		t.Fatalf("the pressed ask -> %d %s %v, want 200 staged", a.status, a.body, a.err)
	}
	if n, _, fw := f.OTAState(); n == 0 || fw != k2Running {
		t.Errorf("the press staged %d bytes and left the running stamp at %q", n, fw)
	}
	dl := f.Downlog()
	if len(dl) == 0 || dl[len(dl)-1] != "firmware "+k2Running+" -> "+k2Older {
		t.Errorf("the ledger reads %v, and the allow is written before the act", dl)
	}
	cardDown(t, f)

	// And the glass is somebody else's again: the reset door, refused while the card stood, answers
	// the same caller now — with its own card, which the same hand on the dial turns down.
	if p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/factory",
		[]byte(`{"confirm":"ALL"}`)); p.status != 200 {
		t.Errorf("the factory door after the card came down: %d %s", p.status, p.body)
	} else if _, _, _, ok := f.ResetOnGlass(); !ok {
		t.Error("the accepted reset raised no card of its own")
	}
	f.Knob(false) // a turn, not a press: the next test wants a clean glass
	if _, _, _, ok := f.ResetOnGlass(); ok {
		t.Error("the turn did not take the reset card down")
	}
}

// TestHeldConfirmCardTurnIsACancel is the dial's other answer: a turn is the owner's no, the same
// sentence the fixture that files "turn" answers, and the same nothing-on-the-slot a timeout leaves.
func TestHeldConfirmCardTurnIsACancel(t *testing.T) {
	f, _, _, _, ans := heldCard(t, 8*time.Second)
	cardUp(t, f)

	f.Knob(false)
	a := <-ans
	if a.err != nil {
		t.Fatalf("the held request: %v", a.err)
	}
	if a.status != 409 || !strings.Contains(a.body, `"downgrade_not_confirmed"`) {
		t.Fatalf("the turn -> %d %s, want 409 downgrade_not_confirmed", a.status, a.body)
	}
	for _, want := range []string{k2Running, k2Older} {
		if !strings.Contains(a.body, want) {
			t.Errorf("the refusal does not name %q: %s", want, a.body)
		}
	}
	if n, _, _ := f.OTAState(); n != 0 {
		t.Error("a cancelled ask staged an image")
	}
	if dl := f.Downlog(); len(dl) != 0 {
		t.Errorf("a cancelled ask wrote to the ledger: %v", dl)
	}
	cardDown(t, f)
}

// TestHeldConfirmCardWaitsOutItsPatience is the third answer, the one with nobody at the orb: the
// wait SetConfirmWait names passes, and the orb refuses the way an orb with an untouched card does.
func TestHeldConfirmCardWaitsOutItsPatience(t *testing.T) {
	f, _, _, _, ans := heldCard(t, 150*time.Millisecond)
	cardUp(t, f)

	start := time.Now()
	a := <-ans
	if time.Since(start) < 100*time.Millisecond {
		t.Errorf("the answer came in %v, before the wait the test named had passed", time.Since(start))
	}
	if a.err != nil {
		t.Fatalf("the held request: %v", a.err)
	}
	if a.status != 409 || !strings.Contains(a.body, `"downgrade_not_confirmed"`) {
		t.Errorf("the timeout -> %d %s, want 409 downgrade_not_confirmed", a.status, a.body)
	}
	if n, _, _ := f.OTAState(); n != 0 {
		t.Error("the timeout staged an image")
	}
	cardDown(t, f)
}

// TestHeldConfirmCardEndsWhenTheCallerHangsUp is the fourth answer, the only one with no response to
// write: the caller gives up on the request, and the double's own tidy-up takes the card down rather
// than leave a question on the glass that nobody is asking any more.
func TestHeldConfirmCardEndsWhenTheCallerHangsUp(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	f, srv, id, secret, ans := heldCardCtx(ctx, t, 8*time.Second)
	cardUp(t, f)
	// Give the handler a moment to be genuinely inside its wait, not merely about to enter it.
	time.Sleep(120 * time.Millisecond)
	cancel()

	a := <-ans
	if a.err == nil {
		t.Errorf("the hung-up request answered anyway: %d %s", a.status, a.body)
	}
	cardDown(t, f)
	if n, _, _ := f.OTAState(); n != 0 {
		t.Error("the hung-up push staged an image")
	}
	// The glass belongs to whoever asks next, and the answer they get is the ordinary one.
	if p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/factory",
		[]byte(`{"confirm":"ALL"}`)); p.status != 200 {
		t.Errorf("the factory door after the hang-up: %d %s", p.status, p.body)
	}
	f.Knob(false)
}

// TestOtherCardHoldsTheGlassRefusesTheOtdaDoor and its install twin are below: the confirm ask that
// arrives second is the one refused, whichever card it arrived under.

// heldCardCtx is heldCard with the hung-up-capable context a cancellation test needs.
func heldCardCtx(ctx context.Context, t *testing.T, wait time.Duration,
	opts ...func(*Orb)) (*Orb, *httptest.Server, string, []byte, <-chan otaAnswer) {
	t.Helper()
	f, srv, id, secret := holdOrb(t, wait, opts...)
	ans := holdOTA(ctx, srv, id, secret, f.Boot(), k1Image(k2Older), "/api/v1/ota")
	return f, srv, id, secret, ans
}

// holdOrb is the double every test here starts from: enforcing, paired, on k2Running, with the knob
// set to wait for a hand and a patience a test can name rather than the firmware's minute. The pairing
// arrives the way TestAPairingOnTheGlassOwnsTheGlass shows it can — through a paired file restored on
// a fresh double — because §3 keeps a finished pairing answerable for PairedKeepS after its press, and
// every test here wants a glass whose only card is the one it raises itself.
func holdOrb(t *testing.T, wait time.Duration, opts ...func(*Orb),
) (*Orb, *httptest.Server, string, []byte) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "paired.json")
	restored := func(o *Orb) { o.SetPairedFile(path) }
	f1, srv1 := enforced(t, append([]func(*Orb){restored}, opts...)...)
	id, secret := pair(t, srv1, f1, "Hub", "manager")

	f, srv := enforced(t, append([]func(*Orb){restored}, opts...)...)
	f.SetFirmware(k2Running)
	f.SetKnobAnswer("hold")
	f.SetConfirmWait(wait)
	return f, srv, id, secret
}

// otherCard is one of the three shapes the confirm ask loses to: a reset card waiting, a pairing
// begun and not revealed, and a pairing revealed and awaiting the dial. Each returns the cancel that
// cleans the glass afterwards, so a test that checks three of them leaves nothing for the next.
func otherCard(t *testing.T, f *Orb, srv *httptest.Server, id string, secret []byte, which string,
) func() {
	t.Helper()
	switch which {
	case "reset":
		p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/factory",
			[]byte(`{"confirm":"ALL"}`))
		if p.status != 200 {
			t.Fatalf("the reset request the confirm ask is to lose to: %d %s", p.status, p.body)
		}
		return func() { f.Knob(false) }
	case "begun":
		p2, err := orbauth.NewPairing("Guest", "sdk")
		if err != nil {
			t.Fatal(err)
		}
		b := dial(t, srv, http.MethodPost, "/api/v1/pair/begin", []byte(p2.BeginBody()), nil)
		if b.status != 200 {
			t.Fatalf("begin: %d %s", b.status, b.body)
		}
		return func() { f.Knob(false) }
	case "glass":
		p2, err := orbauth.NewPairing("Guest", "sdk")
		if err != nil {
			t.Fatal(err)
		}
		b := dial(t, srv, http.MethodPost, "/api/v1/pair/begin", []byte(p2.BeginBody()), nil)
		if b.status != 200 {
			t.Fatalf("begin: %d %s", b.status, b.body)
		}
		p2.ID = fieldOf(b.body, "pair").(string)
		pub, ok := orbauth.Hex(fieldOf(b.body, "orb_pub").(string), 64)
		if !ok {
			t.Fatalf("begin's orb_pub is not 64 hex: %s", b.body)
		}
		p2.OrbPub = pub
		if p := dial(t, srv, http.MethodPost, "/api/v1/pair/reveal", []byte(p2.RevealBody()), nil); p.status != 200 {
			t.Fatalf("reveal: %d %s", p.status, p.body)
		}
		return func() { f.Knob(false) }
	}
	t.Fatalf("no other card named %q", which)
	return nil
}

// TestOtherCardHoldsTheGlassRefusesTheOTAAsk is the confirm ask losing to each of the three: the OTA
// door answers its own confirm_busy at once — no wait, no card, no staging — because the guard the
// firmware runs before arming is the slot the double just refused.
func TestOtherCardHoldsTheGlassRefusesTheOTAAsk(t *testing.T) {
	for _, tc := range []struct{ which, answer string }{
		{"reset", "hold"}, {"begun", "hold"}, {"glass", "hold"},
		// The immediate fixture a hub test files ("press" allows at once) still asks the one
		// slot first: a card already on the glass refuses it the same way.
		{"reset", "press"}, {"begun", "press"}, {"glass", "press"},
	} {
		which := tc.which
		t.Run(which+"-"+tc.answer, func(t *testing.T) {
			f, srv, id, secret := holdOrb(t, 8*time.Second)
			f.SetKnobAnswer(tc.answer)
			cancel := otherCard(t, f, srv, id, secret, which)
			defer cancel()

			a := <-holdOTA(context.Background(), srv, id, secret, f.Boot(),
				k1Image(k2Older), "/api/v1/ota")
			if a.err != nil {
				t.Fatalf("the ask that should be refused: %v", a.err)
			}
			if a.status != 409 || !strings.Contains(a.body, `"confirm_busy"`) {
				t.Errorf("an OTA ask under the %s card -> %d %s, want 409 confirm_busy",
					which, a.status, a.body)
			}
			if n, _, fw := f.OTAState(); n != 0 || fw != k2Running {
				t.Errorf("the refused ask left %d bytes staged on a board at %q", n, fw)
			}
			if title, _, ok := f.ConfirmOnGlass(); ok {
				t.Errorf("the refused ask raised a confirm card of its own: %q", title)
			}
		})
	}
}

// k2InstallReply writes an older container over an installed row, asks the dial to install it, and
// returns the sentence the job left in the ledger and the door's own reply (F14: a busy glass is
// refused there). Signed, because every test here is at a double the gate is up on.
func k2InstallReply(t *testing.T, srv *httptest.Server, id string, secret []byte,
	slug, title, version string) (string, probe) {
	t.Helper()
	if p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/sd/app?overwrite=1",
		k1App(slug, title, version)); p.status != 200 {
		t.Fatalf("the card write -> %d %s", p.status, p.body)
	}
	post := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/apps/install?id="+slug, nil)
	p := signedBy(t, srv, id, secret, http.MethodGet, "/api/v1/apps", nil)
	var got struct {
		TryWhy string `json:"try_why"`
	}
	if err := json.Unmarshal([]byte(p.body), &got); err != nil {
		t.Fatalf("apps body is not JSON: %s", p.body)
	}
	return got.TryWhy, post
}

// k2Row is k1Row with the signature the listing needs at a double this file runs enforced.
func k2Row(t *testing.T, srv *httptest.Server, id string, secret []byte,
	slug string) map[string]any {
	t.Helper()
	p := signedBy(t, srv, id, secret, http.MethodGet, "/api/v1/apps", nil)
	var got struct {
		Installed []map[string]any `json:"installed"`
	}
	if err := json.Unmarshal([]byte(p.body), &got); err != nil {
		t.Fatalf("apps body is not JSON: %s", p.body)
	}
	for _, r := range got.Installed {
		if r["slug"] == slug {
			return r
		}
	}
	return nil
}

// installedHue is the row the install ask exists to order: a slot on v2.0.0, sealed, whose card file
// a test is about to replace with an older build.
func installedHue() func(*Orb) {
	return func(o *Orb) {
		o.WithCardApps(CardApp{Stem: "hue", Slug: "hue", Title: "Hue", Installed: true,
			Version: "v2.0.0+5555555", InstalledVersion: "v2.0.0+5555555", Sig: "signed"})
	}
}

// TestOtherCardHoldsTheGlassRefusesTheInstallAsk is the same three collisions one door over: an older
// app install under a reset card, under a begun pairing, and under a pairing on the glass. F14: the
// install door refuses in its reply, 409 confirm_busy as the OTA door does, with the firmware's
// sentence in detail and the same in the ledger, and the row it refused keeps its seal and stamp.
func TestOtherCardHoldsTheGlassRefusesTheInstallAsk(t *testing.T) {
	for _, which := range []string{"reset", "begun", "glass"} {
		t.Run(which, func(t *testing.T) {
			f, srv, id, secret := holdOrb(t, 8*time.Second, installedHue())
			cancel := otherCard(t, f, srv, id, secret, which)
			defer cancel()

			why, post := k2InstallReply(t, srv, id, secret, "hue", "Hue", "v1.0.0+1111111")
			if why != "another question is on the orb's glass; try again" {
				t.Errorf("install under the %s card left %q, want the busy sentence", which, why)
			}
			if post.status != 409 || !strings.Contains(post.body, `"error":"confirm_busy"`) ||
				!strings.Contains(post.body, `"detail":"another question is on the orb's glass; try again"`) {
				t.Errorf("install under the %s card -> %d %s, want 409 confirm_busy", which, post.status, post.body)
			}
			row := k2Row(t, srv, id, secret, "hue")
			if row == nil {
				t.Fatal("the refusal uninstalled the row")
			}
			if row["version"] != "v2.0.0+5555555" || row["sig"] != "signed" {
				t.Errorf("the refused install moved the row: %v", row)
			}
			if _, _, ok := f.ConfirmOnGlass(); ok {
				t.Errorf("the refused install raised a confirm card under the %s card", which)
			}
		})
	}
}

// TestInstallUnderAHeldOtdaCardIsRefused is the collision the two askers share one slot for: the OTA
// card is up and waiting, and the install that arrives second is the one refused.
func TestInstallUnderAHeldOtdaCardIsRefused(t *testing.T) {
	f, srv, id, secret, ans := heldCard(t, 8*time.Second, installedHue())
	cardUp(t, f)

	why, post := k2InstallReply(t, srv, id, secret, "hue", "Hue", "v1.0.0+1111111")
	if why != "another question is on the orb's glass; try again" {
		t.Errorf("the install under the held OTA card left %q", why)
	}
	if post.status != 409 || !strings.Contains(post.body, `"error":"confirm_busy"`) {
		t.Errorf("the install under the held OTA card -> %d %s, want 409 confirm_busy", post.status, post.body)
	}
	f.Knob(true) // the OTA keeps its promise, which is the point of refusing the install
	if a := <-ans; a.status != 200 {
		t.Errorf("the pressed OTA -> %d %s, want 200 staged", a.status, a.body)
	}
}

// TestTheOrderThatDecidesAloneRaisesNoCard is the other half of the rule: the two pushes the version
// order answers for itself never touch the glass, whatever the knob fixture is set to.
func TestTheOrderThatDecidesAloneRaisesNoCard(t *testing.T) {
	f, srv, id, secret := holdOrb(t, 8*time.Second)

	if p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/ota",
		k1Image(k2Running)); p.status != 409 || !strings.Contains(p.body, `"same_version"`) {
		t.Errorf("the identical push -> %d %s, want 409 same_version", p.status, p.body)
	}
	if _, _, ok := f.ConfirmOnGlass(); ok {
		t.Error("the identical push put a card on the glass")
	}

	if p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/ota",
		k1Image("v1.2.39+3333333")); p.status != 200 || !strings.Contains(p.body, `"staged"`) {
		t.Errorf("the newer push -> %d %s, want 200 staged", p.status, p.body)
	}
	if _, _, ok := f.ConfirmOnGlass(); ok {
		t.Error("the newer push put a card on the glass")
	}
	if n, _, _ := f.OTAState(); n == 0 {
		t.Error("the newer push staged nothing")
	}
	if dl := f.Downlog(); len(dl) != 0 {
		t.Errorf("an upgrade is not a downgrade, and the ledger reads %v", dl)
	}
}

// TestAutopressAnswersTheHeldCard is the headless run's hand: nothing in the test moves the dial, the
// card prints, and some seconds later the image is staged.
func TestAutopressAnswersTheHeldCard(t *testing.T) {
	f, _, _, _, ans := heldCard(t, 30*time.Second, func(o *Orb) { o.SetAutoPress(true) })
	cardUp(t, f)

	a := <-ans
	if a.err != nil {
		t.Fatalf("the held request: %v", a.err)
	}
	if a.status != 200 || !strings.Contains(a.body, `"staged"`) {
		t.Fatalf("the auto-pressed ask -> %d %s, want 200 staged", a.status, a.body)
	}
	if n, _, _ := f.OTAState(); n == 0 {
		t.Error("the auto-press staged nothing")
	}
	cardDown(t, f)
}

// TestGateDownHoldAnswersFromTheStash is the card with the auth down: no pairing and no reset card can
// exist in that mode, so the slot is the fake's own — and the hand at the dial cannot tell.
func TestGateDownHoldAnswersFromTheStash(t *testing.T) {
	f := New()
	srv := httptest.NewServer(f)
	t.Cleanup(srv.Close)
	f.SetFirmware(k2Running)
	f.SetKnobAnswer("hold")
	f.SetConfirmWait(8 * time.Second)

	ans := otaPush(context.Background(), srv, "/api/v1/ota", k1Image(k2Older), nil)
	title, body := cardUp(t, f)
	if title != "OLDER FIRMWARE" || !strings.Contains(body, k2Older) {
		t.Errorf("the stashed card reads %q %q", title, body)
	}
	f.Knob(true)
	a := <-ans
	if a.err != nil {
		t.Fatalf("the unsigned push: %v", a.err)
	}
	if a.status != 200 || !strings.Contains(a.body, `"staged"`) {
		t.Errorf("the pressed push -> %d %s, want 200 staged", a.status, a.body)
	}
	cardDown(t, f)

	// And the slot is a slot with the gate down too: the second ask is refused while the first stands.
	ans = otaPush(context.Background(), srv, "/api/v1/ota", k1Image(k2Older), nil)
	cardUp(t, f)
	second := otaPush(context.Background(), srv, "/api/v1/ota", k1Image(k2Older), nil)
	b := <-second
	if b.status != 409 || !strings.Contains(b.body, `"confirm_busy"`) {
		t.Errorf("the second push -> %d %s, want 409 confirm_busy", b.status, b.body)
	}
	f.Knob(false)
	<-ans
	cardDown(t, f)
}

// TestConfirmWaitDefaultsToTheFirmwareMinute pins the number a test overrides: the double's own
// patience is the board's ORB_CONFIRM_WAIT_MS, read from the header rather than recalled, and a zero
// from a test means "say the firmware's number again", not "no patience at all".
func TestConfirmWaitDefaultsToTheFirmwareMinute(t *testing.T) {
	src := confirmHeader(t)
	want := regexp.MustCompile(`#define\s+ORB_CONFIRM_WAIT_MS\s+(\d+)`).FindStringSubmatch(src)
	if want == nil {
		t.Fatal("the firmware's wait is not in main/app/orb_confirm.h")
	}
	ms, err := strconv.Atoi(want[1])
	if err != nil {
		t.Fatalf("ORB_CONFIRM_WAIT_MS reads %q: %v", want[1], err)
	}
	if got := confirmWaitDefault; got != time.Duration(ms)*time.Millisecond {
		t.Errorf("the double's default hold is %v, the board's is %d ms", got, ms)
	}

	f := New()
	if got := f.confirmWaitLocked(); got != confirmWaitDefault {
		t.Errorf("a fresh double holds %v, want the firmware's %v", got, confirmWaitDefault)
	}
	f.SetConfirmWait(250 * time.Millisecond)
	if got := f.confirmWaitLocked(); got != 250*time.Millisecond {
		t.Errorf("SetConfirmWait filed 250ms and the double holds %v", got)
	}
	f.SetConfirmWait(0)
	if got := f.confirmWaitLocked(); got != confirmWaitDefault {
		t.Errorf("a zero wait left %v, want the default %v", got, confirmWaitDefault)
	}
}

// confirmHeader is repoFile's walk pointed at main/app, where orb_confirm.h lives.
func confirmHeader(t *testing.T) string {
	t.Helper()
	dir, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 8; i++ {
		p := filepath.Join(dir, "..", "..", "..", "main", "app", "orb_confirm.h")
		if b, err := os.ReadFile(p); err == nil {
			return string(b)
		}
		dir = filepath.Join(dir, "..")
	}
	t.Fatal("the firmware's main/app/orb_confirm.h is not in this tree")
	return ""
}
