package main

// wm-4 (wm-design §2.1/§2.5/§5.3): the invite's three through the settings door, the
// mint's answer rewritten and nothing else's, and reprov gone from the door. The board
// below speaks the mint's wire honestly — it echoes the nonce the hub signed with and
// masks a known invite with the hub's own stored secret — so the hub can only recover
// the invite by doing exactly what §2.1 says, and can only fail the unreadable rows by
// saying its own sentence. The pairing itself, proof and all, is exercised against the
// enforcing double in internal/orbfake; what lives here is the door.

import (
	"bytes"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbauth"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// inviteSeed is the 16 bytes the stub "mints": the invite the hub must hand the page,
// byte for byte.
var inviteSeed = []byte{0x00, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77,
	0x88, 0x99, 0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0xff}

// inviteStubOrb is a board that answers the invite's three and the try's read. mode
// picks the mint's answer; everything else is an honest body the relay must pass.
type inviteStubOrb struct {
	mu        sync.Mutex
	dials     int
	sawHeader http.Header
	sawPath   string
	secret    []byte // the hub's pairing secret, so wrapped is the real mask
	mode      string
	hubID     string
}

// inviteTestID is the invite id the stub board mints: its own, never the caller's.
const inviteTestID = "c0ffee00d15ea5e5"

func (o *inviteStubOrb) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	o.mu.Lock()
	o.dials++
	o.sawHeader = r.Header.Clone()
	o.sawPath = r.URL.Path
	mode := o.mode
	o.mu.Unlock()
	nonce := r.Header.Get("X-Orb-Nonce")
	w.Header().Set("Content-Type", "application/json")
	switch {
	case r.URL.Path == "/api/v1/wifi/try":
		_, _ = w.Write([]byte(`{"state":"idle"}`))
	case r.URL.Path == "/api/v1/pair/invite/wait":
		_, _ = w.Write([]byte(`{"state":"waiting","expires":41}`))
	case r.URL.Path == "/api/v1/pair/invite/cancel":
		_, _ = w.Write([]byte(`{"cancelled":"` + o.hubID + `"}`))
	case r.URL.Path != "/api/v1/pair/invite":
		http.NotFound(w, r)
	case mode == "junk":
		w.Header().Set("X-Orb-Nonce", nonce)
		_, _ = w.Write([]byte(`{"wrapped":"zz","id":"` + inviteTestID + `"}`))
	case mode == "nonceless": // the firmware always echoes it; an answer without it cannot be opened
		_, _ = w.Write([]byte(`{"wrapped":"00112233445566778899aabbccddeeff","id":"` +
			inviteTestID + `","expires":120}`))
	case mode == "otherid": // an id that is not 16 hex: not the firmware's envelope
		w.Header().Set("X-Orb-Nonce", nonce)
		_, _ = w.Write([]byte(`{"wrapped":"00112233445566778899aabbccddeeff","id":"0011","expires":120}`))
	case mode == "big":
		_, _ = w.Write(bytes.Repeat([]byte("x"), 600))
	case mode == "refuse":
		w.WriteHeader(http.StatusGone)
		_, _ = w.Write([]byte(`{"error":"that invite is not valid any more","code":"no_invite"}`))
	default: // mint: the firmware's own envelope (orb_auth_invite_mint, h_pair_invite): the
		// invite's own id in the body, the nonce this request signed with echoed as a header
		idRaw, err := hex.DecodeString(inviteTestID)
		if err != nil || nonce == "" {
			w.WriteHeader(http.StatusInternalServerError)
			return
		}
		wrapped := orbauth.Unwrap16(inviteSeed, o.secret, idRaw, []byte(nonce))
		w.Header().Set("X-Orb-Nonce", nonce)
		_, _ = w.Write([]byte(`{"id":"` + inviteTestID + `","wrapped":"` + hex.EncodeToString(wrapped) +
			`","expires":120}`))
	}
}

// inviteRelayHub pairs a hub with an inviteStubOrb board and returns both. The shape
// is settingsHubWith's, with the board swapped for one that speaks the mint's wire.
func inviteRelayHub(t *testing.T, mode string) (*settingsHub, *inviteStubOrb) {
	t.Helper()
	secret := make([]byte, 32)
	if _, err := rand.Read(secret); err != nil {
		t.Fatal(err)
	}
	orb := &inviteStubOrb{mode: mode, secret: secret, hubID: settingsTestCalID}
	srv := httptest.NewServer(orb)
	t.Cleanup(srv.Close)
	s := newHub()
	host, port, err := net.SplitHostPort(strings.TrimPrefix(srv.URL, "http://"))
	if err != nil {
		t.Fatal(err)
	}
	s.device.DevicePort = port
	s.grants.learnAs(host, settingsTestMAC)
	s.pairPath = filepath.Join(t.TempDir(), "pairings.json")
	raw, _ := json.Marshal(pairingsFile{Version: 1, Orbs: map[string]pairedOrb{
		settingsTestMAC: {ID: settingsTestCalID, Secret: hex.EncodeToString(secret), Name: "Orb Manager"},
	}})
	if err := os.WriteFile(s.pairPath, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	orbnet.SetSigner(s.pairingFor)
	t.Cleanup(func() { orbnet.SetSigner(nil) })
	return &settingsHub{s: s, ip: host, secret: secret}, orb
}

// inviteCall is one settings-door call, dressed as the page's own.
func inviteCall(h *settingsHub, method, target string, body []byte) *httptest.ResponseRecorder {
	req := httptest.NewRequest(method, target, bytes.NewReader(body))
	req.Host = settingsHostFor(h.s, settingsTestMAC)
	req.Header.Set(settingsTokenHeader, h.s.settingsToken(settingsTestMAC))
	req.Header.Set("Sec-Fetch-Site", "same-origin")
	req.Header.Set("Origin", h.s.settingsOrigin(settingsTestMAC))
	rec := httptest.NewRecorder()
	h.s.editorHandler().ServeHTTP(rec, req)
	return rec
}

// TestInviteRelayMintAnswersWithTheInviteItself is §2.1's whole promise at the door:
// the page gets id, invite and expires — the invite it could not have unwrapped itself
// — and nothing of the envelope: not the wrapped bytes, not the nonce, no header.
func TestInviteRelayMintAnswersWithTheInviteItself(t *testing.T) {
	h, orb := inviteRelayHub(t, "mint")
	rec := inviteCall(h, http.MethodPost, "/api/v1/pair/invite", []byte(`{}`))
	if rec.Code != http.StatusOK {
		t.Fatalf("mint: status %d body %.300s", rec.Code, rec.Body)
	}
	var said map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &said); err != nil {
		t.Fatalf("mint body %s", rec.Body)
	}
	if len(said) != 3 || said["id"] != inviteTestID ||
		said["invite"] != hex.EncodeToString(inviteSeed) || said["expires"] != float64(120) {
		t.Errorf("mint answer %s, want exactly id, invite and expires", rec.Body)
	}
	body := rec.Body.String()
	for _, leak := range []string{"wrapped", "nonce"} {
		if strings.Contains(strings.ToLower(body), leak) {
			t.Errorf("the mint answer carries %q: %s", leak, body)
		}
	}
	if v := rec.Header().Get("X-Orb-Nonce"); v != "" {
		t.Errorf("the mint answer carries the header X-Orb-Nonce: %q", v)
	}
	orb.mu.Lock()
	defer orb.mu.Unlock()
	if orb.dials != 1 || orb.sawPath != "/api/v1/pair/invite" {
		t.Fatalf("the board saw %d dials at %s", orb.dials, orb.sawPath)
	}
	if orb.sawHeader.Get("X-Orb-Sig") == "" || orb.sawHeader.Get("X-Orb-Caller") != settingsTestCalID ||
		len(orb.sawHeader.Get("X-Orb-Nonce")) != 32 {
		t.Errorf("the board's mint arrived unsigned: %v", orb.sawHeader)
	}
}

// TestInviteRelayUnreadableIsTheHubsOwn502 walks §5.3's failure arms: an answer that
// does not parse, one with no nonce to unwrap with, one with a malformed invite id, one too
// long to be the orb's frame. The hub says its own sentence and no bytes of anything.
func TestInviteRelayUnreadableIsTheHubsOwn502(t *testing.T) {
	for _, c := range []struct{ mode, want string }{
		{"junk", "a wrapped field that is not hex"},
		{"nonceless", "no nonce in the answer"},
		{"otherid", "an answer whose invite id is not 16 hex"},
		{"big", "an answer past the orb's own mint frame"},
	} {
		h, _ := inviteRelayHub(t, c.mode)
		rec := inviteCall(h, http.MethodPost, "/api/v1/pair/invite", []byte(`{}`))
		settingsWantRefusal(t, rec, http.StatusBadGateway, "hub.refuse.settings-invite-unreadable", c.want)
		if strings.Contains(rec.Body.String(), "wrapped") {
			t.Errorf("%s: the 502 body carries the orb's bytes: %s", c.want, rec.Body)
		}
	}
}

// TestInviteRelayInviteRefusalsPassThrough: a 410 no_invite is the orb's answer about
// an invite, not an unreadable one. The relay has no business softening it.
func TestInviteRelayInviteRefusalsPassThrough(t *testing.T) {
	h, _ := inviteRelayHub(t, "refuse")
	rec := inviteCall(h, http.MethodPost, "/api/v1/pair/invite", []byte(`{}`))
	settingsWantRefusal(t, rec, http.StatusGone, "no_invite", "the orb's 410 through the door")
}

// TestInviteRelayWaitAndCancelPassThrough: only the mint's 200 is rewritten. wait's
// answer and cancel's go out exactly as the orb wrote them.
func TestInviteRelayWaitAndCancelPassThrough(t *testing.T) {
	h, orb := inviteRelayHub(t, "mint")
	for _, c := range []struct{ path, want string }{
		{"/api/v1/pair/invite/wait", `{"state":"waiting","expires":41}`},
		{"/api/v1/pair/invite/cancel", `{"cancelled":"` + settingsTestCalID + `"}`},
	} {
		rec := inviteCall(h, http.MethodPost, c.path, []byte(`{"id":"`+settingsTestCalID+`"}`))
		if rec.Code != http.StatusOK || rec.Body.String() != c.want {
			t.Errorf("%s: status %d body %s, want the orb's bytes", c.path, rec.Code, rec.Body)
		}
	}
	orb.mu.Lock()
	defer orb.mu.Unlock()
	if orb.dials != 2 {
		t.Errorf("the board saw %d dials, want the two the page asked", orb.dials)
	}
}

// TestTryReadIsNotRelayed: the hosted page has no Wi-Fi fold (wm-design §4.1, W2), so the
// relay carries no Wi-Fi route at all: GET /api/v1/wifi/try is the door's own refusal, and
// nothing dials the board. Orb Manager's Wi-Fi panel reads it through /orb/ instead.
func TestTryReadIsNotRelayed(t *testing.T) {
	h, orb := inviteRelayHub(t, "mint")
	before := orb.dials
	rec := inviteCall(h, http.MethodGet, "/api/v1/wifi/try", nil)
	settingsWantRefusal(t, rec, http.StatusForbidden, "hub.refuse.settings-route-not-relayed", "wifi/try on the hosted page")
	if n := orb.dials; n != before {
		t.Errorf("the try read dialed the orb %d times, want none", n-before)
	}
}

// TestReprovNoLongerPassesTheDoor: the recovery POST is gone from the relay list, and
// the refusal is the door's own sentence, not the proxy's — and nothing dialed.
func TestReprovNoLongerPassesTheDoor(t *testing.T) {
	h, orb := inviteRelayHub(t, "mint")
	before := orb.dials
	rec := inviteCall(h, http.MethodPost, "/api/v1/reprov", []byte(`{}`))
	settingsWantRefusal(t, rec, http.StatusForbidden, "hub.refuse.settings-route-not-relayed", "reprov after wm-4")
	if n := orb.dials; n != before {
		t.Errorf("reprov dialed the orb %d times, want none", n-before)
	}
}

// TestInviteRelayWithoutAPairingRowDialsNothing: an unpaired hub's mint dies at the
// door's own pairing gate — the door that needs a pairing to speak cannot mint without
// one, and no bytes go out for the orb to answer.
func TestInviteRelayWithoutAPairingRowDialsNothing(t *testing.T) {
	orb := &inviteStubOrb{mode: "mint", hubID: settingsTestCalID}
	srv := httptest.NewServer(orb)
	t.Cleanup(srv.Close)
	s := newHub()
	host, port, err := net.SplitHostPort(strings.TrimPrefix(srv.URL, "http://"))
	if err != nil {
		t.Fatal(err)
	}
	s.device.DevicePort = port
	s.grants.learnAs(host, settingsTestMAC)
	s.pairPath = filepath.Join(t.TempDir(), "pairings.json")
	orbnet.SetSigner(s.pairingFor)
	t.Cleanup(func() { orbnet.SetSigner(nil) })
	h := &settingsHub{s: s, ip: host}
	rec := inviteCall(h, http.MethodPost, "/api/v1/pair/invite", []byte(`{}`))
	if rec.Code != http.StatusUnauthorized || rec.Header().Get(settingsPairHeader) != "needed" {
		t.Errorf("unpaired mint: status %d pair %q, want 401 needed", rec.Code, rec.Header().Get(settingsPairHeader))
	}
	orb.mu.Lock()
	defer orb.mu.Unlock()
	if orb.dials != 0 {
		t.Errorf("the unpaired door dialed the orb %d times", orb.dials)
	}
}
