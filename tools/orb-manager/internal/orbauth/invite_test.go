package orbauth

// wm-design §2's invite, at the Session's own door: the fixture vector's two masks, and
// §8's hostile rows. The proof is what a hub computes after unwrapping, so these tests
// play the hub: they open a mint's wrapped answer with the minter's secret and the nonce
// they signed with, exactly like settingsdoor.go does, and pair with the invite that
// comes out.

import (
	"encoding/hex"
	"encoding/json"
	"os"
	"testing"
	"time"
)

// inviteVector is the fixture file's invite object: C made every byte in it.
type inviteVector struct {
	CreatorSecret string `json:"creator_secret"`
	Invite        string `json:"invite"`
	InviteID      string `json:"invite_id"`
	PairID        string `json:"pair_id"`
	Nonce         string `json:"nonce"`
	Name          string `json:"name"`
	PKCaller      string `json:"pk_caller"`
	PKOrb         string `json:"pk_orb"`
	Proof         string `json:"proof"`
	Wrapped       string `json:"wrapped"`
	Expires       int    `json:"expires"`
}

func loadInviteVector(t *testing.T) *inviteVector {
	t.Helper()
	raw, err := os.ReadFile(vectorsPath)
	if err != nil {
		t.Fatalf("read %s: %v", vectorsPath, err)
	}
	var all struct {
		Invite *inviteVector `json:"invite"`
	}
	if err := json.Unmarshal(raw, &all); err != nil {
		t.Fatalf("parse %s: %v", vectorsPath, err)
	}
	if all.Invite == nil {
		t.Fatalf("%s has no invite vector in it", vectorsPath)
	}
	return all.Invite
}

func rawHex(t *testing.T, s string) []byte {
	t.Helper()
	b, err := hex.DecodeString(s)
	if err != nil {
		t.Fatalf("hex %q: %v", s, err)
	}
	return b
}

// TestInviteVectors pins the two envelopes C's fixture file proves out: the wrapped
// answer opens back to the invite with the minter's secret, the invite id and the
// request nonce, and the proof is the HMAC over the pair id, both public keys and the
// name — with one mutation each, because an envelope that never says no checks nothing.
func TestInviteVectors(t *testing.T) {
	f := loadInviteVector(t)
	if f.Expires != 120 {
		t.Errorf("the vector's invite lives %d s, want the design's 120", f.Expires)
	}
	invite := rawHex(t, f.Invite)
	if len(invite) != 16 {
		t.Fatalf("the vector's invite is %d bytes, want 16", len(invite))
	}
	got := Unwrap16(rawHex(t, f.Wrapped), rawHex(t, f.CreatorSecret),
		rawHex(t, f.InviteID), []byte(f.Nonce))
	if hex.EncodeToString(got) != f.Invite {
		t.Errorf("Unwrap16 opened %x, want the vector's invite %s", got, f.Invite)
	}
	// and back: the same call re-mints the wrapped bytes the orb answered with.
	re := Unwrap16(invite, rawHex(t, f.CreatorSecret), rawHex(t, f.InviteID), []byte(f.Nonce))
	if hex.EncodeToString(re) != f.Wrapped {
		t.Errorf("the mask re-mints %x, want the vector's wrapped %s", re, f.Wrapped)
	}
	proof := InviteProof(invite, rawHex(t, f.PairID), rawHex(t, f.PKCaller), rawHex(t, f.PKOrb), f.Name)
	if hex.EncodeToString(proof) != f.Proof {
		t.Errorf("InviteProof computed %x, want the vector's %s", proof, f.Proof)
	}
	for _, m := range []struct {
		what             string
		pairID, pkC, pkO string
		name             string
	}{
		{"another pair id", "0011223344556677", f.PKCaller, f.PKOrb, f.Name},
		{"another caller key", f.PairID, "00" + f.PKCaller[2:], f.PKOrb, f.Name},
		{"another orb key", f.PairID, f.PKCaller, "00" + f.PKOrb[2:], f.Name},
		{"another name", f.PairID, f.PKCaller, f.PKOrb, "Living Room"},
	} {
		if hex.EncodeToString(InviteProof(invite, rawHex(t, m.pairID), rawHex(t, m.pkC),
			rawHex(t, m.pkO), m.name)) == f.Proof {
			t.Errorf("the proof does not cover %s", m.what)
		}
	}
	// A different invite changes the proof too: the key is the invite itself.
	if hex.EncodeToString(InviteProof(rawHex(t, "ffffffffffffffffffffffffffffffff"),
		rawHex(t, f.PairID), rawHex(t, f.PKCaller), rawHex(t, f.PKOrb), f.Name)) == f.Proof {
		t.Error("the proof does not cover the invite it redeems")
	}
}

// inviteHub is the test's stand-in for the invited hub: it mints through the Session,
// opens the wrapped answer with its own caller record the way settingsdoor.go does, and
// can compute the proof its reveal will carry.
type inviteHub struct {
	t    *testing.T
	v    *Verifier
	c    *Caller
	id   string // the invite id the mint answered with
	key  []byte // the 16 invite bytes, recovered by unwrapping
	nonc string // the nonce the mint was signed with
}

func (h *inviteHub) mint(nonce string) []byte {
	h.t.Helper()
	h.nonc = nonce
	id, wrapped, e := h.v.S.InviteMint(h.c, nonce)
	if e != nil {
		h.t.Fatalf("InviteMint: %v", e)
	}
	h.id = id
	h.key = Unwrap16(wrapped, h.c.Secret, rawHex(h.t, id), []byte(nonce))
	if allZero(h.key) {
		h.t.Fatal("the mint recovered an all-zero invite")
	}
	return wrapped
}

// proof is what the invited caller will send: §2.2's HMAC over this pairing's id.
func (h *inviteHub) proof(pairID string, pkc, pko []byte, name string) string {
	return hex.EncodeToString(InviteProof(h.key, rawHex(h.t, pairID), pkc, pko, name))
}

func allZero(b []byte) bool {
	for _, x := range b {
		if x != 0 {
			return false
		}
	}
	return true
}

// TestInviteMintNeedsAPersonAndANonce: §2.1's front door. A key cannot mint — an invite
// hands out a person's view, and keys have no name a person would trust — and a mint is
// signed with a real nonce, so anything else is the request's own bad_request.
func TestInviteMintNeedsAPersonAndANonce(t *testing.T) {
	v, _ := newTestVerifier(t, 1763450000)
	mgr := pairCaller(t, v, "Mgr", "manager", nil)
	key := pairKey(t, v, mgr, "control")
	if _, _, e := v.S.InviteMint(key, "00112233445566778899aabbccddeeff"); e == nil || e.Code != "forbidden" {
		t.Errorf("a key minted: %v", e)
	}
	phone := pairCaller(t, v, "Phone", "phone", nil)
	if _, _, e := v.S.InviteMint(phone, "nope"); e == nil || e.Code != "bad_request" {
		t.Errorf("a nonceless mint answered %v, want bad_request", e)
	}
	id, wrapped, e := v.S.InviteMint(phone, "00112233445566778899aabbccddeeff")
	if e != nil || len(id) != 16 || len(wrapped) != 16 || allZero(wrapped) {
		t.Fatalf("mint = %q %x, %v", id, wrapped, e)
	}
}

// TestInviteOneLiveReplaceAndOwner: §2.1's one at a time and §2.3's owner rule. The
// second mint replaces the first, and every ask about the spent one is the same 410 an
// outsider gets. A caller cannot wait or cancel under someone else's invite.
func TestInviteOneLiveReplaceAndOwner(t *testing.T) {
	var ms int64 = 1763450000_000
	v, now := newTestVerifier(t, 1763450000)
	v.S.SetKnobClock(func() int64 { return ms })
	advance := func(d int64) { ms += d * 1000; *now += d }
	hub := &inviteHub{t: t, v: v, c: pairCaller(t, v, "Hub", "manager", nil)}
	other := pairCaller(t, v, "Other", "phone", nil)

	hub.mint("00112233445566778899aabbccddeeff")
	first := hub.id
	hub.mint("ffeeddccbbaa99887766554433221100")
	if st, _, e := v.S.InviteWait(hub.c, first); e == nil || e.Code != "no_invite" {
		t.Errorf("the replaced invite waits %q %v, want one 410", st, e)
	}
	if st, name, e := v.S.InviteWait(hub.c, hub.id); e != nil || st != "waiting" || name != "" {
		t.Errorf("the live invite waits %q %q %v, want waiting", st, name, e)
	}
	if _, _, e := v.S.InviteWait(other, hub.id); e == nil || e.Code != "no_invite" {
		t.Errorf("another caller's wait answered %v, want the same 410", e)
	}
	if e := v.S.InviteCancel(other, hub.id); e == nil || e.Code != "no_invite" {
		t.Errorf("another caller's cancel answered %v, want the same 410", e)
	}
	if e := v.S.InviteCancel(hub.c, hub.id); e != nil {
		t.Fatalf("cancel: %v", e)
	}
	if _, _, e := v.S.InviteWait(hub.c, hub.id); e == nil || e.Code != "no_invite" {
		t.Errorf("a cancelled invite waits %v, want 410", e)
	}
	// and the cancel took the invite, not the clock: a fresh mint lives the full TTL.
	advance(int64(InviteTTL.Seconds()) - 1)
	hub.mint("0102030405060708090a0b0c0d0e0f10")
	if st, _, e := v.S.InviteWait(hub.c, hub.id); e != nil || st != "waiting" {
		t.Errorf("a mint after cancel waits %q %v, want waiting", st, e)
	}
}

// TestInviteClock: §2.3's two windows, run on the Session's own knob clock the same
// instrument TestReset uses — 119 s is alive, 121 s is gone, and a used invite answers
// its one extra answer for 30 s and no longer.
func TestInviteClock(t *testing.T) {
	var ms int64 = 1763450000_000
	v, _ := newTestVerifier(t, 1763450000)
	v.S.SetKnobClock(func() int64 { return ms })
	hub := &inviteHub{t: t, v: v, c: pairCaller(t, v, "Hub", "manager", nil)}

	hub.mint("00112233445566778899aabbccddeeff")
	ms += int64(InviteTTL/time.Second-1) * 1000
	if st, _, e := v.S.InviteWait(hub.c, hub.id); e != nil || st != "waiting" {
		t.Errorf("at 119 s the invite waits %q %v, want alive", st, e)
	}
	ms += 2 * 1000
	if _, _, e := v.S.InviteWait(hub.c, hub.id); e == nil || e.Code != "no_invite" {
		t.Errorf("at 121 s the invite waits %v, want dead", e)
	}
	pk, _ := NewKeyPair()
	pid, pko, _, e := v.S.PairBegin("Kitchen phone", "phone", CommitHex(pk.Public))
	if e != nil {
		t.Fatalf("PairBegin: %v", e)
	}
	if _, e := v.S.PairRevealInvite(pid, hex.EncodeToString(pk.Public),
		hub.proof(pid, pk.Public, pko, "Kitchen phone")); e == nil || e.Code != "no_invite" {
		t.Errorf("a reveal on an expired invite answered %v, want 410 and no pairing", e)
	}
	if _, _, e := v.S.PairWait(pid); e == nil || e.Code != "no_pairing" {
		t.Errorf("the dead reveal left a pairing: %v", e)
	}

	// The used window: pair once, and wait answers used+name for 30 s, then one 410.
	hub.mint("101112131415161718191a1b1c1d1e1f")
	pk, _ = NewKeyPair()
	pid, pko, _, e = v.S.PairBegin("Kitchen phone", "phone", CommitHex(pk.Public))
	if e != nil {
		t.Fatal(e)
	}
	cid, e := v.S.PairRevealInvite(pid, hex.EncodeToString(pk.Public),
		hub.proof(pid, pk.Public, pko, "Kitchen phone"))
	if e != nil {
		t.Fatalf("the live reveal: %v", e)
	}
	if st, _, e := v.S.InviteWait(hub.c, hub.id); e != nil || st != "used" {
		t.Errorf("a used invite waits %q %v, want used", st, e)
	}
	ms += int64(PairedKeepS)*1000 + 1000
	if _, _, e := v.S.InviteWait(hub.c, hub.id); e == nil || e.Code != "no_invite" {
		t.Errorf("31 s after the pairing the invite waits %v, want 410", e)
	}
	if v.S.Caller(cid) == nil {
		t.Error("the invite did not leave a caller behind")
	}
}

// TestInviteWrongProofBurnsOnce: §2.2's one guess. A bad proof costs the invite — the
// next correct proof is the same 410 as any other stranger's, and the pairing went
// with it, so nothing about this orb can be probed through a burned invite.
func TestInviteWrongProofBurnsOnce(t *testing.T) {
	v, _ := newTestVerifier(t, 1763450000)
	hub := &inviteHub{t: t, v: v, c: pairCaller(t, v, "Hub", "manager", nil)}
	hub.mint("00112233445566778899aabbccddeeff")
	pk, _ := NewKeyPair()
	pid, pko, _, e := v.S.PairBegin("Kitchen phone", "phone", CommitHex(pk.Public))
	if e != nil {
		t.Fatal(e)
	}
	wrong := hub.proof(pid, pk.Public, pko, "Living Room") // the name is in the proof
	if _, e := v.S.PairRevealInvite(pid, hex.EncodeToString(pk.Public), wrong); e == nil || e.Code != "bad_proof" {
		t.Fatalf("a wrong proof answered %v, want 403 bad_proof", e)
	}
	// The pairing went with the wrong proof, so the burn shows on a fresh
	// begin: the right bytes at a live pairing answer the same 410 a stranger
	// gets, which is §2.2's one guess.
	pk2, _ := NewKeyPair()
	pid2, pko2, _, e := v.S.PairBegin("Kitchen phone", "phone", CommitHex(pk2.Public))
	if e != nil {
		t.Fatal(e)
	}
	if _, e := v.S.PairRevealInvite(pid2, hex.EncodeToString(pk2.Public),
		hub.proof(pid2, pk2.Public, pko2, "Kitchen phone")); e == nil || e.Code != "no_invite" {
		t.Errorf("the right proof after a wrong one answered %v, want the burned 410", e)
	}
	if _, _, e := v.S.InviteWait(hub.c, hub.id); e == nil || e.Code != "no_invite" {
		t.Errorf("the burned invite waits %v, want 410", e)
	}
}

// TestInviteFullKeepsTheInvite: §8's row the design singles out — a full caller list is
// not the invite's doing. The pairing dies with the 409, the invite stays live, and the
// moment a row is free the same invite pairs.
func TestInviteFullKeepsTheInvite(t *testing.T) {
	v, _ := newTestVerifier(t, 1763450000)
	hub := &inviteHub{t: t, v: v, c: pairCaller(t, v, "Hub", "manager", nil)}
	hub.mint("00112233445566778899aabbccddeeff")
	// Seven rows are pairs, the eighth a minted key — the last slot goes in
	// through a door that does not need begin's free row, so it is the reveal
	// alone that meets the ceiling. Begin comes first because a pending
	// pairing owns the screen no other pairing can share.
	for len(v.S.Paired()) < MaxCallers-1 {
		pairCaller(t, v, "Extra", "phone", nil)
	}
	pk, _ := NewKeyPair()
	pid, pko, _, e := v.S.PairBegin("Kitchen phone", "phone", CommitHex(pk.Public))
	if e != nil {
		t.Fatal(e)
	}
	for len(v.S.Paired()) < MaxCallers {
		if _, _, _, _, e := v.S.Keys(hub.c, freshNonce(t), "fill", "bearer", []string{"control"}); e != nil {
			t.Fatalf("filling the list to the ceiling: %v", e)
		}
	}
	if _, e := v.S.PairRevealInvite(pid, hex.EncodeToString(pk.Public),
		hub.proof(pid, pk.Public, pko, "Kitchen phone")); e == nil || e.Code != "full" {
		t.Fatalf("a reveal on a full list answered %v, want 409 full", e)
	}
	if _, _, e := v.S.InviteWait(hub.c, hub.id); e != nil {
		t.Errorf("the full answer spent the invite: %v", e)
	}
	if _, _, e := v.S.PairWait(pid); e == nil || e.Code != "no_pairing" {
		t.Errorf("the full reveal left the pairing alive: %v", e)
	}
	// Free one row (not the minter's), and the invite still works.
	for _, c := range v.S.Paired() {
		if c.ID != hub.c.ID {
			if e := v.S.Remove(c.ID); e != nil {
				t.Fatal(e)
			}
			break
		}
	}
	pk, _ = NewKeyPair()
	pid, pko, _, e = v.S.PairBegin("Kitchen phone", "phone", CommitHex(pk.Public))
	if e != nil {
		t.Fatal(e)
	}
	cid, e := v.S.PairRevealInvite(pid, hex.EncodeToString(pk.Public),
		hub.proof(pid, pk.Public, pko, "Kitchen phone"))
	if e != nil {
		t.Fatalf("the freed invite did not pair: %v", e)
	}
	if v.S.Caller(cid) == nil {
		t.Error("the freed reveal left no caller")
	}
}

// TestInviteMinterRemovedTakesItWith: §2.3's removal rule, read through the reveal —
// the only door an invite has. A removed minter's invite cannot pair, and the note a
// used invite left does not survive either. The glass's own invite has no minter, so no
// removal takes it: the camera is still a door until it expires.
func TestInviteMinterRemovedTakesItWith(t *testing.T) {
	v, _ := newTestVerifier(t, 1763450000)
	mgr := pairCaller(t, v, "Mgr", "manager", nil)
	hub := &inviteHub{t: t, v: v, c: mgr}
	hub.mint("00112233445566778899aabbccddeeff")
	pk, _ := NewKeyPair()
	pid, pko, _, e := v.S.PairBegin("Kitchen phone", "phone", CommitHex(pk.Public))
	if e != nil {
		t.Fatal(e)
	}
	if e := v.S.Remove(mgr.ID); e != nil {
		t.Fatalf("Remove: %v", e)
	}
	if _, e := v.S.PairRevealInvite(pid, hex.EncodeToString(pk.Public),
		hub.proof(pid, pk.Public, pko, "Kitchen phone")); e == nil || e.Code != "no_invite" {
		t.Errorf("a removed minter's invite paired anyway: %v", e)
	}

	// The glass's own: no owner, so nobody's removal is its end.
	gh := &inviteHub{t: t, v: v, c: pairCaller(t, v, "Hub2", "manager", nil)}
	hexKey := gh.v.S.InviteGlass()
	key := rawHex(t, hexKey)
	gh.id = ""
	gh.key = key
	pk, _ = NewKeyPair()
	var orbPub []byte
	pid, orbPub, _, e = v.S.PairBegin("Patio tab", "phone", CommitHex(pk.Public))
	if e != nil {
		t.Fatal(e)
	}
	if cid, e := v.S.PairRevealInvite(pid, hex.EncodeToString(pk.Public),
		gh.proof(pid, pk.Public, orbPub, "Patio tab")); e != nil || v.S.Caller(cid) == nil {
		t.Errorf("the glass's invite paired through removals badly: %v", e)
	}
}

// TestInviteNoteTakeOnceAndFactoryReset: §3.2's one-line note — one reader, and a wipe
// takes every invite and every unread note with it, glass ones included.
func TestInviteNoteTakeOnceAndFactoryReset(t *testing.T) {
	v, _ := newTestVerifier(t, 1763450000)
	hub := &inviteHub{t: t, v: v, c: pairCaller(t, v, "Hub", "manager", nil)}
	hub.mint("00112233445566778899aabbccddeeff")
	pk, _ := NewKeyPair()
	pid, pko, _, e := v.S.PairBegin("Kitchen phone", "phone", CommitHex(pk.Public))
	if e != nil {
		t.Fatal(e)
	}
	if _, e := v.S.PairRevealInvite(pid, hex.EncodeToString(pk.Public),
		hub.proof(pid, pk.Public, pko, "Kitchen phone")); e != nil {
		t.Fatal(e)
	}
	if name, ok := v.S.InviteNoteTake(); !ok || name != "Kitchen phone" {
		t.Errorf("the note = %q %v, want Kitchen phone once", name, ok)
	}
	if _, ok := v.S.InviteNoteTake(); ok {
		t.Error("the note was read twice")
	}
	hub.mint("101112131415161718191a1b1c1d1e1f")
	v.S.FactoryReset()
	if _, _, e := v.S.InviteWait(hub.c, hub.id); e == nil || e.Code != "no_invite" {
		t.Errorf("a wiped invite waits %v, want 410", e)
	}
	if _, ok := v.S.InviteNoteTake(); ok {
		t.Error("FactoryReset left an unread note")
	}
}
