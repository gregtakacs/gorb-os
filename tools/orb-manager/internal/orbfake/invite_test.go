// invite_test.go — wm-design §2 over the enforcing fake's wire: the trio
// behind the caller gate, the mint's wrapped answer and echoed nonce, and the
// invited reveal that pairs a caller with no hand on the knob. The state
// machine's own tests are internal/orbauth's; these are the bytes a hub sees.

package orbfake

import (
	"encoding/hex"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbauth"
)

// mintInvite is POST /api/v1/pair/invite as a caller's client sends it, with
// the wrapped answer opened the way the hub's relay opens it. It returns the
// invite id and the live sixteen bytes; nonce and at are the request's own so
// a test can sign twice without tripping the replay cache or the stale wall.
func mintInvite(t *testing.T, srv *httptest.Server, id string, secret []byte, nonce string, at int64) (string, []byte) {
	t.Helper()
	p := signedAt(t, srv, id, secret, http.MethodPost, "/api/v1/pair/invite", []byte(`{}`),
		at, func() (string, error) { return nonce, nil })
	if p.status != 200 {
		t.Fatalf("mint: %d %s", p.status, p.body)
	}
	if got := p.hdr.Get("X-Orb-Nonce"); got != nonce {
		t.Errorf("mint echoed %q, want the request's own %q (the hub unwraps with it)", got, nonce)
	}
	var m struct {
		ID      string `json:"id"`
		Wrapped string `json:"wrapped"`
		Expires int    `json:"expires"`
	}
	if err := json.Unmarshal([]byte(p.body), &m); err != nil {
		t.Fatalf("mint body %q: %v", p.body, err)
	}
	if len(m.ID) != 16 || m.Expires != int(orbauth.InviteTTL.Seconds()) {
		t.Fatalf("mint answer %+v, want a 16-hex id and the TTL's seconds", m)
	}
	wrapped, err := hex.DecodeString(m.Wrapped)
	if err != nil || len(wrapped) != 16 {
		t.Fatalf("wrapped %q: %v", m.Wrapped, err)
	}
	idRaw := mustHexOf(t, m.ID)
	invite := orbauth.Unwrap16(wrapped, secret, idRaw, []byte(nonce))
	if len(invite) != 16 || string(invite) == strings.Repeat("\x00", 16) {
		t.Fatalf("unwrapped invite %x, want sixteen unseen bytes", invite)
	}
	return m.ID, invite
}

// agePastPairing moves the gate's clock one second past the paired-answer
// window, so the pairing a just-finished pair() left on the glass is pruned
// by the next door that asks. Real hubs wait half a minute for the same
// silence; a test buys it from the clock the fake lets you hold.
func agePastPairing(t *testing.T, f *Orb) {
	t.Helper()
	f.k2.v.S.SetClock(func() int64 { return statusEpoch + 31 })
	t.Cleanup(func() { f.k2.v.S.SetClock(func() int64 { return statusEpoch }) })
}

// invitedPair is §2.2 end over end: begin, reveal with the third key, and the
// ECDH the reveal's orb_pub completes, so the caller's secret comes back like
// PairOverLAN's does. The status and body let a test name the answer it wants.
func invitedPair(t *testing.T, srv *httptest.Server, name, kind string, invite []byte) (int, string, string, []byte) {
	t.Helper()
	p, err := orbauth.NewPairing(name, kind)
	if err != nil {
		t.Fatal(err)
	}
	b := dial(t, srv, http.MethodPost, "/api/v1/pair/begin", []byte(p.BeginBody()), nil)
	if b.status != 200 {
		t.Fatalf("begin: %d %s", b.status, b.body)
	}
	id, _ := fieldOf(b.body, "pair").(string)
	orb, _ := fieldOf(b.body, "orb_pub").(string)
	pub, err := hex.DecodeString(orb)
	if err != nil {
		t.Fatalf("orb_pub %q: %v", orb, err)
	}
	proof := orbauth.InviteProof(invite, mustHexOf(t, id), p.Keys.Public, pub, name)
	body := `{"pair":"` + id + `","pub":"` + hex.EncodeToString(p.Keys.Public) +
		`","proof":"` + hex.EncodeToString(proof) + `"}`
	r := dial(t, srv, http.MethodPost, "/api/v1/pair/reveal", []byte(body), nil)
	if r.status != 200 || fieldOf(r.body, "state") != "paired" {
		return r.status, r.body, "", nil
	}
	shared, err := orbauth.Shared(p.Keys.Private, pub)
	if err != nil {
		t.Fatal(err)
	}
	return r.status, r.body, fieldOf(r.body, "id").(string), orbauth.Secret(shared, p.Keys.Public, pub)
}

func mustHexOf(t *testing.T, s string) []byte {
	t.Helper()
	b, err := hex.DecodeString(s)
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func TestInviteTrioNeedsACaller(t *testing.T) {
	_, srv := enforced(t)
	for _, path := range []string{"/api/v1/pair/invite", "/api/v1/pair/invite/wait", "/api/v1/pair/invite/cancel"} {
		p := dial(t, srv, http.MethodPost, path, []byte(`{}`), nil)
		p.refusal(t, 401, "unpaired", "pair with this orb first")
	}
}

func TestInviteMintWaitCancelOnTheWire(t *testing.T) {
	f, srv := enforced(t)
	id, secret := pair(t, srv, f, "hub", "manager")

	inviteID, _ := mintInvite(t, srv, id, secret, "00112233445566778899aabbccddeeff", statusEpoch)
	p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/pair/invite/wait",
		[]byte(`{"id":"`+inviteID+`"}`))
	if p.status != 200 || fieldOf(p.body, "state") != "waiting" {
		t.Errorf("wait = %d %s, want waiting", p.status, p.body)
	}
	p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/pair/invite/wait",
		[]byte(`{"id":"0000000000000000"}`))
	p.refusal(t, 410, "no_invite", "that invite is not valid any more")

	// One at a time: the second mint (fresh nonce, same clock) buries the
	// first, whose id is now nobody's.
	mintInvite(t, srv, id, secret, "ffeeddccbbaa99887766554433221100", statusEpoch)
	p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/pair/invite/wait",
		[]byte(`{"id":"`+inviteID+`"}`))
	p.refusal(t, 410, "no_invite", "that invite is not valid any more")

	// Cancel of a gone invite is the same 410; the route needs an id it owns.
	p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/pair/invite/cancel",
		[]byte(`{"id":"0000000000000000"}`))
	p.refusal(t, 410, "no_invite", "that invite is not valid any more")
}

// TestInviteRevealPairsWithoutAKnob is §2's promise on the wire: no press, and
// the newcomer's own first signed request goes through the gate.
func TestInviteRevealPairsWithoutAKnob(t *testing.T) {
	f, srv := enforced(t)
	hubID, hubSecret := pair(t, srv, f, "hub", "manager")
	agePastPairing(t, f)
	at := int64(statusEpoch + 31)

	id, invite := mintInvite(t, srv, hubID, hubSecret, "0123456789abcdef0123456789abcdef", at)
	status, body, newID, csecret := invitedPair(t, srv, "Kitchen phone", "phone", invite)
	if status != 200 || fieldOf(body, "state") != "paired" {
		t.Fatalf("invited reveal = %d %s, want 200 paired", status, body)
	}
	if len(newID) != 16 {
		t.Fatalf("paired id %q", newID)
	}
	who := signedAt(t, srv, newID, csecret, http.MethodGet, "/api/v1/paired", nil,
		at, orbauth.NewNonce)
	if who.status != 200 || !strings.Contains(who.body, "Kitchen phone") {
		t.Errorf("the invited caller's paired list = %d %s", who.status, who.body)
	}
	// The invite is spent, and the burn answers from the minter's side too.
	p := signedAt(t, srv, hubID, hubSecret, http.MethodPost, "/api/v1/pair/invite/wait",
		[]byte(`{"id":"`+id+`"}`), at, orbauth.NewNonce)
	if p.status != 200 || fieldOf(p.body, "state") != "used" {
		t.Errorf("the used invite waits %d %s, want used", p.status, p.body)
	}
}

// A proof the invite cannot match — computed over other bytes — is one guess,
// and the invite is spent by it: the wait after answers the burn.
func TestInviteWrongProofBurnsNothing(t *testing.T) {
	f, srv := enforced(t)
	hubID, hubSecret := pair(t, srv, f, "hub", "manager")
	agePastPairing(t, f)
	at := int64(statusEpoch + 31)

	id, invite := mintInvite(t, srv, hubID, hubSecret, "abcdef0123456789abcdef0123456789", at)
	fake := make([]byte, len(invite))
	copy(fake, invite)
	fake[0] ^= 0xff
	status, body, _, _ := invitedPair(t, srv, "Phone", "phone", fake)
	if status != 403 || refusalCodeOf(body) != "bad_proof" {
		t.Errorf("reveal on a live invite with a wrong proof = %d %s, want 403 bad_proof", status, body)
	}
	p := signedAt(t, srv, hubID, hubSecret, http.MethodPost, "/api/v1/pair/invite/wait",
		[]byte(`{"id":"`+id+`"}`), at, orbauth.NewNonce)
	p.refusal(t, 410, "no_invite", "that invite is not valid any more")
}
