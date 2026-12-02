// Package orbauth is K2's door: pairing, signed requests, keys and the route gate.
//
// It is the Go side of docs/specs/k2-design.md and it is deliberately the same code for both ends
// of the wire. A caller uses Commit, Code, Secret, Sign, Unwrap, BearerHeader and PairOverLAN;
// the orb side uses Clock, Session and Verifier — §3's pairing conversation, §5's keys, §9's
// list, and §8's gate in the order the design gives it. internal/orbfake puts a Verifier in front
// of its routes when it runs in enforcing mode, so the fake answers what the firmware answers,
// and main/net/orb_auth.c is the third copy: tests/fixtures/k2-auth-vectors.json is the one set of
// answers all three are tested against, and internal/orbfake's parity test reads the C tables.
//
// The primitives are X25519 and SHA-256/HMAC-SHA-256, for the reason §1 gives: the P4's hardware
// hashes SHA-256, its RSA/ECC accelerators cannot be driven from a task that must not block, so
// Ed25519 would be software at ~1 ms a signature against X25519's ~0.15 ms, and one SHA-256 of a
// fresh shared secret replaces a long-term key, a CSR and a CA. The cost, named out loud: the orb
// signs nothing, so every caller that isn't paired gets 401 and no QR code to pair from.
//
// Standard library only, so apps/sdk/orbauth.py — the Python side of the same rules — can be
// diffed against this file line for line.
package orbauth

import (
	"bytes"
	"context"
	"crypto/ecdh"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"time"
)

// Protocol constants, §1 through §7. An id is 8 random bytes shown as 16 lowercase hex, and a
// pairing id is that same shape meaning "this pairing" the way a caller id means "this caller".
const (
	IDHex        = 16      // a caller or pairing id, in hex
	BootHex      = 32      // the boot id, in hex
	NonceHex     = 32      // the request nonce, in hex
	SigHex       = 64      // the signature, in hex
	MaxCallers   = 8       // §2's ceiling: pairings and keys counted together
	NameMax      = 32      // §2's caller name, in characters
	WindowS      = 300     // §4's clock skew allowance, in seconds
	NonceSlots   = 32      // §4's replay store, per caller (F17; the C's ORB_AUTH_NONCE_SLOTS)
	BodyMax      = 512     // §3's body ceiling, in bytes
	PairTTLS     = 120     // §3: a pairing dies this long after its begin
	RevealS      = 30      // §3: the code sits on the glass this long
	PairedKeepS  = 30      // §3: "paired" stays answerable this long after the press
	KnobTokens   = 5       // §7: the knob burst ceiling
	KnobRefillMs = 250     // §7: one token every 250 ms
	ResetTTLS    = 120     // K2b §3.2: a reset card lives this long
	ResetArmMs   = 1500    // K2b §3.2: a press this soon after the request is ignored
	BearerPrefix = "orbk_" // §5: the bearer token's shape, orbk_<id16>_<secret64>
)

// The labels, as their ASCII bytes with no terminator (§3, §4, §5).
const (
	CodeLabel   = "GORB-CODE-1"
	PairLabel   = "GORB-PAIR-1"
	WrapLabel   = "GORB-WRAP-1"
	InviteLabel = "GORB-INVITE-1" // wm-design §2.2: the invited reveal's HMAC label
	SigPrefix   = "GORB-HMAC-1"
	HKDFLabel   = "GORB-HKDF-1" // §1's forward-security upgrade: named, so K3 can take it up
	DefaultPort = 8080
)

// ScopeBits is §5's list, as the byte a caller holds. A person's rights come from its kind; these
// bits only ever gate a key.
const (
	ScopeRead     uint8 = 1 << 0
	ScopeSettings uint8 = 1 << 1
	ScopeThemes   uint8 = 1 << 2
	ScopeApps     uint8 = 1 << 3
	ScopeControl  uint8 = 1 << 4
)

// ScopeNames is the five in §5's order, and ScopeOf lines up with it name for name.
var (
	ScopeNames = []string{"read", "settings", "themes", "apps", "control"}
	ScopeOf    = map[string]uint8{"read": ScopeRead, "settings": ScopeSettings,
		"themes": ScopeThemes, "apps": ScopeApps, "control": ScopeControl}
	Kinds      = []string{"manager", "phone", "sdk", "key"}
	KeyTypes   = []string{"signed", "bearer"}
	PairKinds  = map[string]bool{"manager": true, "phone": true, "sdk": true} // a key does not pair
	TurnBounds = 10                                                           // §7: |turn| <= 10
)

// PersonScopes is what a kind holds: everything it could mint a key for. K2b §1: a person is a
// person — all five scopes for all three kinds, `apps` included, so the kind argument stays only
// to keep the call sites reading as the rule it is.
func PersonScopes(kind string) uint8 {
	_ = kind
	return ScopeRead | ScopeSettings | ScopeThemes | ScopeApps | ScopeControl
}

// Refusal is one answer out of §8's table: the status, the name it names, the sentence it says.
type Refusal struct {
	Status   int
	Code     string
	Sentence string
}

// Refusals is §8's table verbatim, in the table's order, including the one row whose status is two
// numbers: `full` is a 409 wherever a caller could still be added and the 410 §3 step 4's press race
// names. Every answer this package gives is one of these rows; internal/orbfake's test compares it
// to main/net/orb_auth.c's MSGS[] line for line, and to the design's own table word for word.
var Refusals = []Refusal{
	{421, "wrong_host", "this orb answers only to its own address"},
	{401, "unpaired", "pair with this orb first"},
	{401, "stale_boot", "the orb restarted since this was signed"},
	{401, "stale_time", "the request's time is more than five minutes from the orb's clock"},
	{401, "bad_signature", "the request's signature did not check out"},
	{401, "replayed", "this request was already used"},
	{403, "forbidden", "this caller is not allowed to do that"},
	{409, "card_busy", "another request is waiting on the orb's screen"},
	{410, "no_reset", "that factory reset is not waiting any more"},
	{409, "too_late", "the orb is already erasing itself"},
	{409, "reset_on_glass", "a factory reset is waiting on the orb's screen"},
	{409, "confirm_on_glass", "a confirmation is waiting on the orb's screen"},
	{429, "busy", "too many signed requests at once; try again in a minute"},
	{429, "slow_down", "too many knob events; slow down"},
	{413, "too_large", "the request body is too large"},
	{400, "bad_request", "the request is not valid"},
	{415, "json_only", "send this as application/json"},
	{409, "full", "this orb already has 8 paired callers; remove one first"},
	{409, "pairing_busy", "another pairing is waiting on the orb's screen"},
	{410, "no_pairing", "that pairing is not waiting any more"},
	{400, "bad_commit", "the key does not match its commitment"},
	{400, "bad_key", "that key cannot be used"},
	{404, "no_such_caller", "no paired caller with that id"},
	{404, "no_such_app", "no installed app by that name"},
	{409, "not_walkable", "that app can't be put on the display"},
	{409, "pairing_on_glass", "a pairing is waiting on the orb's screen"},
	{409, "not_app_on_glass", "knob input goes to an app; show one first"},
	{409, "not_armed", "a turn goes to an app that owns the knob; press first"},
	// page-auth-design §3.3, appended in the order MSGS[] appends them.
	{403, "page_closed", "this page has closed: open the page from the orb's settings or from Orb Manager"},
	{404, "no_page", "this app has no page on this orb"},
	{503, "sd_busy", "the card is busy: try again in a moment"},
	{503, "no_address", "the orb could not read this request's address: try again"},
	// BF §12 (docs/specs/bf-v191-bench-fixes-firmware.md §12.1), appended after page-auth's rows.
	{401, "paired_before_owner_change", "this orb has a new owner since this was paired: pair again"},
	// v1.9.8: the firmware's API-key switch (CONFIG_ORB_API_KEYS) off, its default: no key is
	// minted and no key's request is answered. This model keeps keys on (the switch's other side).
	{403, "keys_off", "API keys are not available on this orb"},
	// wm-design §2.4 (W4's invites), appended in the table's order as the rows above were.
	{410, "no_invite", "that invite is not valid any more"},
	{403, "bad_proof", "the invite did not check out; ask for a new one"},
}

// refusalOfStatus is the table plus §3 step 4's one special case, where `full` is a 410.
func refusalStatus(name string, status int) int {
	if status != 0 {
		return status
	}
	return refusal(name).Status
}

// Err is one refusal, with the two hints a client needs: what the orb says its clock and boot id
// are now, which is exactly what §4 tells a client to re-sync from.
type Err struct {
	Status int
	Code   string
	Say    string
	Epoch  int64  // 0 unless the answer carried one
	Boot   string // "" unless the answer carried one
}

func (e *Err) Error() string { return fmt.Sprintf("%d %s: %s", e.Status, e.Code, e.Say) }

// Stale is §4's one recoverable pair: sync again from the answer, sign again with a fresh nonce,
// retry once. Anything else is final.
func (e *Err) Stale() bool { return e.Code == "stale_time" || e.Code == "stale_boot" }

// refusal looks a row up by name; the table's order is the design's and a scan is fine at 27 rows.
func refusal(name string) Refusal {
	for _, r := range Refusals {
		if r.Code == name {
			return r
		}
	}
	return Refusal{Status: 500, Code: name, Sentence: name}
}

// refuse turns a row into an *Err, with the status a handler already knows when it is not the
// table's — a refusal this package answers with is always the table's own.
func refuse(name string, epoch int64, boot string) *Err {
	r := refusal(name)
	return &Err{Status: r.Status, Code: r.Code, Say: r.Sentence, Epoch: epoch, Boot: boot}
}

// Sum is SHA-256 over the parts, in order — the one hash call in this file, so that every label
// concatenation in it reads as the one idea it is.
func Sum(parts ...[]byte) []byte {
	h := sha256.New()
	for _, p := range parts {
		h.Write(p)
	}
	return h.Sum(nil)
}

// MAC is HMAC-SHA-256, the only MAC in the design (§4).
func MAC(key, msg []byte) []byte {
	m := hmac.New(sha256.New, key)
	m.Write(msg)
	return m.Sum(nil)
}

// Hex is exactly length lowercase hex characters and nothing else. The gate uses it on every
// field a signature covers: "5" and "05" sign as different byte strings, and so does uppercase,
// so a caller that sent either has not signed the canonical this side matches (§8 step 8).
func Hex(s string, length int) ([]byte, bool) {
	if len(s) != length || strings.ToLower(s) != s {
		return nil, false
	}
	b, err := hex.DecodeString(s)
	if err != nil || len(b) != length/2 {
		return nil, false
	}
	return b, true
}

// NewID is 8 random bytes as 16 hex characters: a caller id, a pairing id, whatever the design
// needs a handle for.
func NewID() (string, error) {
	var b [8]byte
	if _, err := rand.Read(b[:]); err != nil {
		return "", err
	}
	return hex.EncodeToString(b[:]), nil
}

// KeyPair is one X25519 pair, as raw 32-byte little-endian scalars and points — the same bytes the
// C and the Python sides hold, not a Go-only structure.
type KeyPair struct {
	Private []byte
	Public  []byte
}

// NewKeyPair makes a fresh pair for one pairing. Go clamps the scalar as it uses it (RFC 7748's
// three bit operations), which is why a pair this returns and a pair imported from the same bytes
// agree.
func NewKeyPair() (KeyPair, error) {
	k, err := ecdh.X25519().GenerateKey(rand.Reader)
	if err != nil {
		return KeyPair{}, err
	}
	return KeyPair{Private: k.Bytes(), Public: k.PublicKey().Bytes()}, nil
}

// KeyPairFromPrivate is the import that lets a caller keep its pair: any 32 bytes are a private
// key here, clamped on use, and the public key comes out of them.
func KeyPairFromPrivate(sk []byte) (KeyPair, error) {
	k, err := ecdh.X25519().NewPrivateKey(sk)
	if err != nil {
		return KeyPair{}, err
	}
	return KeyPair{Private: k.Bytes(), Public: k.PublicKey().Bytes()}, nil
}

// Commit is §3 step 1's promise: SHA-256 of the raw public key, sent before the orb's key is seen.
func Commit(pk []byte) []byte { return Sum(pk) }

// CommitHex is Commit the way the wire wants it.
func CommitHex(pk []byte) string { return hex.EncodeToString(Commit(pk)) }

// Code is §3 step 3's six digits: the first four bytes of SHA-256(label ‖ pkC ‖ pkO) read
// big-endian, mod 1 000 000, printed with leading zeros. pkC first, because that is the order the
// design writes the label in; both sides compute it and the orb never sends it.
func Code(pkc, pko []byte) string {
	d := Sum([]byte(CodeLabel), pkc, pko)
	n := int(uint32(d[0])<<24|uint32(d[1])<<16|uint32(d[2])<<8|uint32(d[3])) % 1000000
	return fmt.Sprintf("%06d", n)
}

// Secret is §3 step 5's derivation: SHA-256(label ‖ shared ‖ pkC ‖ pkO). The network never carries
// it; a capture of a whole pairing yields nothing that signs, which is the case §11 tests.
func Secret(shared, pkc, pko []byte) []byte { return Sum([]byte(PairLabel), shared, pkc, pko) }

// Shared is X25519(sk, pk), and the all-zero answer of a low-order public key comes back as an
// error here rather than as a secret. Go's X25519 is not itself the place that check lives: the
// §1 refusal is this package's, so both ends of every use get it.
func Shared(sk, pk []byte) ([]byte, error) {
	priv, err := ecdh.X25519().NewPrivateKey(sk)
	if err != nil {
		return nil, err
	}
	pub, err := ecdh.X25519().NewPublicKey(pk)
	if err != nil {
		return nil, err
	}
	s, err := priv.ECDH(pub)
	if err != nil {
		return nil, err
	}
	for _, b := range s {
		if b != 0 {
			return s, nil
		}
	}
	return nil, fmt.Errorf("orbauth: the shared secret came out all zero (a low-order key)")
}

// Wrap is §5's one-time envelope on a key's secret: the secret XOR SHA-256(label ‖ the creator's
// secret ‖ the new id as its 16 ASCII hex characters ‖ the request's 32 ASCII hex nonce). XOR is
// its own inverse, so Unwrap is this function.
func Wrap(secret, creatorSecret, id, nonceHex []byte) []byte {
	mask := Sum([]byte(WrapLabel), creatorSecret, []byte(hex.EncodeToString(id)), nonceHex)
	out := make([]byte, len(secret))
	for i := range out {
		out[i] = secret[i] ^ mask[i]
	}
	return out
}

// Unwrap is a new key's secret out of the `wrapped` an orb answers with (§5).
func Unwrap(wrapped, creatorSecret, id, nonceHex []byte) []byte {
	return Wrap(wrapped, creatorSecret, id, nonceHex)
}

// InviteProof is wm-design §2.2's HMAC-SHA-256: key is the invite's 16 bytes, the message the
// label, the pairing id's 8 raw bytes, both public keys, and the name as begin carried it. The
// name is in it because the name is what a person is being asked to trust.
func InviteProof(invite, pairID, pkc, pko []byte, name string) []byte {
	msg := append([]byte(InviteLabel), pairID...)
	msg = append(msg, pkc...)
	msg = append(msg, pko...)
	msg = append(msg, name...)
	return MAC(invite, msg)
}

// Unwrap16 is §2.1's invite envelope: Wrap's mask, cut to an invite's 16 bytes. XOR is its own
// inverse, so this both mints the `wrapped` and redeems it. The id and the nonce are the raw and
// the hex-ASCII bytes, exactly as Wrap takes them.
func Unwrap16(wrapped, creatorSecret, id, nonceHex []byte) []byte {
	mask := Sum([]byte(WrapLabel), creatorSecret, []byte(hex.EncodeToString(id)), nonceHex)
	out := make([]byte, len(wrapped))
	for i := range out {
		out[i] = wrapped[i] ^ mask[i%16]
	}
	return out
}

// Canonical is §4's eight lines joined with \n and no trailing newline: the label, the method in
// upper case, the request-target exactly as it was sent (path and query, percent-encoding and
// all), and then the X-Orb-Body, X-Orb-Time, X-Orb-Nonce, X-Orb-Boot and X-Orb-Caller values
// exactly as they will go on the wire.
//
// The second half is the rule that matters, and it is why this function takes strings and joins
// them instead of taking bytes and formatting them. A caller that upper-cases its nonce here, or
// trims a leading zero off its time, has not signed the string the orb matches: the header and the
// signature have to be two renderings of one value, so the value that gets signed is the value
// that gets sent. The test in orbauth_test.go flips one byte of a good signature and gets
// bad_signature; the case that would pass a sloppier build is a caller whose canonical differs
// from this one by a case.
func Canonical(method, target, bodyHex string, t int64, nonceHex, bootHex, callerHex string) string {
	return strings.Join([]string{
		SigPrefix,
		strings.ToUpper(method),
		target,
		bodyHex,
		strconv.FormatInt(t, 10),
		nonceHex,
		bootHex,
		callerHex,
	}, "\n")
}

// Headers is the six X-Orb-* headers §4 puts on a signed request. Body is the hash of the exact
// body bytes — of the empty string when there is none — so an unpaired or forged request is
// refused before a byte of the body is read.
type Headers struct {
	Caller string
	Boot   string
	Time   int64
	Nonce  string
	Body   string
	Sig    string
}

// Names is the header set's wire names, in the order §4 lists them.
var Names = []string{"X-Orb-Caller", "X-Orb-Boot", "X-Orb-Time", "X-Orb-Nonce", "X-Orb-Body", "X-Orb-Sig"}

// Map is the headers as the wire sends them. The time is the decimal that was signed, so a client
// that re-rendered it here could not drift from the signature above.
func (h Headers) Map() map[string]string {
	return map[string]string{
		Names[0]: h.Caller, Names[1]: h.Boot, Names[2]: strconv.FormatInt(h.Time, 10),
		Names[3]: h.Nonce, Names[4]: h.Body, Names[5]: h.Sig,
	}
}

// Sign is the six headers for one request, including the body's own hash (§4). A fresh nonce per
// request is the caller's job — NewNonce is here so it is the same 16 random bytes everywhere.
func Sign(secret []byte, method, target string, body []byte, t int64, nonceHex, bootHex, callerHex string) Headers {
	bodyHex := hex.EncodeToString(Sum(body))
	sig := MAC(secret, []byte(Canonical(method, target, bodyHex, t, nonceHex, bootHex, callerHex)))
	return Headers{Caller: callerHex, Boot: bootHex, Time: t, Nonce: nonceHex, Body: bodyHex,
		Sig: hex.EncodeToString(sig)}
}

// NewNonce is 16 random bytes as the 32 hex characters §4 wants.
func NewNonce() (string, error) {
	var b [16]byte
	if _, err := rand.Read(b[:]); err != nil {
		return "", err
	}
	return hex.EncodeToString(b[:]), nil
}

// BearerHeader is §5's Authorization value for a bearer key: only the control routes take it, and
// only because a token on a LAN is replayable by anyone who watches it.
func BearerHeader(idHex string, secret []byte) string {
	return "Bearer " + BearerPrefix + idHex + "_" + hex.EncodeToString(secret)
}

// ParseBearer splits an Authorization value into a bearer key's id and secret, and says whether
// it was one at all. Anything that is not `Bearer orbk_<16 hex>_<64 hex>` is not a bearer token.
func ParseBearer(value string) (idHex string, secret []byte, ok bool) {
	v, found := strings.CutPrefix(value, "Bearer ")
	if !found {
		return "", nil, false
	}
	head, rest, found := strings.Cut(v, BearerPrefix)
	if !found || head != "" {
		return "", nil, false
	}
	idHex, secretHex, found := strings.Cut(rest, "_")
	if !found {
		return "", nil, false
	}
	if _, ok := Hex(idHex, IDHex); !ok {
		return "", nil, false
	}
	if secret, ok = Hex(secretHex, SigHex); !ok {
		return "", nil, false
	}
	return idHex, secret, true
}

// Clock is the orb's clock as a caller sees it (§4): the offset from the orb's epoch to our local
// now, and its boot id, both read out of GET /api/v1/status. Sign with Now(); after a stale_time
// or stale_boot, Sync again and retry once with a fresh nonce.
type Clock struct {
	Offset int64        // orb's epoch minus our local now, seconds
	Boot   string       // the orb's boot id, 32 hex
	Local  func() int64 // where the local clock comes from; unixNow unless a test says otherwise
}

// Sync takes the fields off a status body — a map with "epoch" and "boot" in it, which is what
// decoding JSON into a map gives — and leaves either one alone when it isn't there. ClassFirmware
// older than K2 has no boot, and a caller that synced "" would sign a boot id no request can
// carry; that is also the reading of §4's "a client with no pairing for an orb whose status has
// no auth field sends unsigned requests as before".
func (c *Clock) Sync(status map[string]any) {
	if v, ok := status["epoch"]; ok && v != nil {
		c.Offset = toInt64(v) - c.local()
	}
	if v, ok := status["boot"].(string); ok && v != "" {
		c.Boot = v
	}
}

// Now is the orb's time, which is what §4 says to sign with.
func (c *Clock) Now() int64 { return c.local() + c.Offset }

func (c *Clock) local() int64 {
	if c.Local != nil {
		return c.Local()
	}
	return unixNow()
}

// unixNow is the wall clock in whole seconds, the unit every §4 time is in.
func unixNow() int64 { return time.Now().Unix() }

// A Pairing is one caller's whole side of §3: its key pair, the commitment it sent before it saw
// the orb's key, the orb's key, and the secret and caller id a press gives back. The private key
// stays here for the length of one pairing and nothing else — the secret is what outlives it, and
// Wipe takes the pair down when the pairing is over.
type Pairing struct {
	Name     string // §2's 1-32 characters, as sent
	Kind     string // manager, phone or sdk — a key does not pair
	Keys     KeyPair
	ID       string // the pairing id the orb named
	OrbPub   []byte // pkO, the orb's own for this pairing only
	Expires  int    // the TTL the orb named, seconds
	CallerID string // the id the press gave back, 16 hex
	Secret   []byte // §3 step 5's 32 bytes, which never cross the network
}

// NewPairing makes the key pair a pairing needs and checks the name and kind the way §2 and §3 do,
// so a caller finds out before it puts anything on the wire.
func NewPairing(name, kind string) (*Pairing, error) {
	if !NameOK(name) {
		return nil, fmt.Errorf("orbauth: a caller name is 1 to %d characters, and %q is not", NameMax, name)
	}
	if !PairKinds[kind] {
		return nil, fmt.Errorf("orbauth: %q does not pair; a key is minted, not paired", kind)
	}
	kp, err := NewKeyPair()
	if err != nil {
		return nil, err
	}
	return &Pairing{Name: name, Kind: kind, Keys: kp}, nil
}

// NameOK is §2's name rule: 1 to 32 characters, and no control character, quote or backslash —
// the same rule the C's name_ok() enforces, including the two bytes a JSON body has no business
// carrying.
func NameOK(s string) bool {
	n := 0
	for _, r := range s {
		if r < 0x20 || r == 0x7f || r == '"' || r == '\'' {
			return false
		}
		n++
		if n > NameMax {
			return false
		}
	}
	return n > 0
}

// Wipe takes the private key down. The Go runtime's GC has the last word on the bytes themselves,
// which is the same honesty the C's orb_wipe() deserves: this says "nothing may use it", not "it
// is gone from memory".
func (p *Pairing) Wipe() {
	for i := range p.Keys.Private {
		p.Keys.Private[i] = 0
	}
}

// BeginBody, RevealBody and WaitBody are the three §3 bodies, built here so the shapes cannot
// drift from what the other sides parse. The keys are exactly the ones the route names.
func (p *Pairing) BeginBody() string {
	return `{"name":` + quote(p.Name) + `,"kind":` + quote(p.Kind) +
		`,"commit":` + quote(CommitHex(p.Keys.Public)) + `}`
}

func (p *Pairing) RevealBody() string {
	return `{"pair":` + quote(p.ID) + `,"pub":` + quote(hex.EncodeToString(p.Keys.Public)) + `}`
}

func (p *Pairing) WaitBody() string {
	return `{"pair":` + quote(p.ID) + `}`
}

// Code is the six digits §3 step 3 says both screens show. It needs the reveal to have happened.
func (p *Pairing) Code() string {
	if p.OrbPub == nil {
		return ""
	}
	return Code(p.Keys.Public, p.OrbPub)
}

// quote is a JSON string with the one escape set a caller name can need (§2 keeps control
// characters, quotes and backslashes out of names, so this is belt-and-braces for a hand-built
// body).
func quote(s string) string {
	b, err := json.Marshal(s)
	if err != nil {
		return `""`
	}
	return string(b)
}

// A Client is one orb as a caller sees it: where it is, what its clock says, and the pairing or
// secret this caller has for it. It is what the tests use and what a Go program that is not the
// SDK would use; it makes no claim to be the SDK's CLI.
type Client struct {
	Base   string // http://host:port, no trailing slash
	HTTP   *http.Client
	Clock  Clock
	Secret []byte // the 32 bytes from a pairing, or from unwrapping a key
	ID     string // our caller id, 16 hex
}

// NewClient points a client at an orb, at "host" or "http://host:port". A bare host gets §10's
// port.
func NewClient(base string) *Client {
	if !strings.Contains(base, "://") {
		host := strings.TrimSuffix(base, "/")
		if !strings.Contains(host, ":") {
			host += ":" + strconv.Itoa(DefaultPort)
		}
		base = "http://" + host
	}
	return &Client{Base: strings.TrimSuffix(base, "/"), HTTP: http.DefaultClient}
}

// Post sends one request with whatever headers the caller named and returns the status, the
// decoded body, and the raw bytes. A body that is not JSON comes back as nil with the bytes, which
// is what a caller that expects an event stream wants.
func (c *Client) Post(method, path string, body []byte, hdr map[string]string) (int, map[string]any, []byte, error) {
	req, err := http.NewRequest(method, c.Base+path, bytesReader(body))
	if err != nil {
		return 0, nil, nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	for k, v := range hdr {
		req.Header.Set(k, v)
	}
	res, err := c.client().Do(req)
	if err != nil {
		return 0, nil, nil, err
	}
	defer res.Body.Close()
	raw, err := io.ReadAll(res.Body)
	if err != nil {
		return res.StatusCode, nil, raw, err
	}
	var out map[string]any
	if json.Unmarshal(raw, &out) != nil {
		out = nil
	}
	return res.StatusCode, out, raw, nil
}

func (c *Client) client() *http.Client {
	if c.HTTP != nil {
		return c.HTTP
	}
	return http.DefaultClient
}

// refusalOf turns an answer into the *Err it says it is, keeping the epoch and boot §4 sends with
// the two stale codes so a caller can re-sync off the answer itself.
func refusalOf(status int, body map[string]any) *Err {
	e := &Err{Status: status}
	if body != nil {
		if v, ok := body["code"].(string); ok {
			e.Code = v
			e.Say = refusal(v).Sentence
			if s, ok := body["error"].(string); ok && s != "" {
				e.Say = s
			}
		}
		e.Epoch = toInt64(body["epoch"])
		if v, ok := body["boot"].(string); ok {
			e.Boot = v
		}
	}
	if e.Code == "" {
		e.Code = "bad_request"
		e.Say = refusal("bad_request").Sentence
	}
	return e
}

// Status is the open GET /api/v1/status, decoded.
func (c *Client) Status() (map[string]any, error) {
	code, body, _, err := c.Post(http.MethodGet, "/api/v1/status", nil, nil)
	if err != nil {
		return nil, err
	}
	if code != http.StatusOK {
		return nil, refusalOf(code, body)
	}
	c.Clock.Sync(body)
	return body, nil
}

// Signed sends one §4-signed request, and is where the design's one retry lives: a stale_time or
// stale_boot answer carries the orb's epoch and boot, so the client syncs from the answer it got
// and sends again with a fresh nonce. Exactly once, whatever the second answer is.
func (c *Client) Signed(method, path string, body []byte) (int, map[string]any, error) {
	code, out, err := c.signed(method, path, body)
	if e, ok := err.(*Err); ok && e.Stale() {
		c.Clock.Sync(map[string]any{"epoch": e.Epoch, "boot": e.Boot})
		code, out, err = c.signed(method, path, body)
	}
	return code, out, err
}

func (c *Client) signed(method, path string, body []byte) (int, map[string]any, error) {
	nonce, err := NewNonce()
	if err != nil {
		return 0, nil, err
	}
	h := Sign(c.Secret, method, path, body, c.Clock.Now(), nonce, c.Clock.Boot, c.ID)
	code, out, _, err := c.Post(method, path, body, h.Map())
	if err != nil {
		return code, out, err
	}
	if code >= 400 {
		return code, out, refusalOf(code, out)
	}
	return code, out, nil
}

// bytesReader is io.Reader over a body that may be empty, which http.NewRequest reads as no body
// at all — the case §4's empty-string hash is about.
func bytesReader(b []byte) io.Reader {
	if len(b) == 0 {
		return nil
	}
	return bytes.NewReader(b)
}

// Class is what §6 calls a route's class: the one word that says which key may open it. The
// values are the design's, in the design's order.
type Class string

// The classes, §6.
const (
	ClassOpen      Class = "OPEN"
	ClassCaptive   Class = "CAPTIVE"
	ClassPairing   Class = "PAIRING"
	ClassWifiSetup Class = "WIFI_SETUP"
	ClassWifi      Class = "WIFI"
	ClassFirmware  Class = "FIRMWARE"
	ClassPairAdmin Class = "PAIRADMIN"
	ClassControl   Class = "CONTROL"
	ClassFiles     Class = "FILES"
	ClassThemes    Class = "THEMES"
	ClassApps      Class = "APPS"
	ClassSettings  Class = "SETTINGS"
	ClassRead      Class = "READ"
	ClassReset     Class = "RESET" // K2b §2: appended after READ, as in the C enum
	ClassDebug     Class = "DEBUG"
	ClassNever     Class = "NEVER"
	// ClassPage is gal5's page server under K2: /apps/... for a GET and an app's own
	// /api/v1/apps/<slug>/<rest> for any method, admitted by a live page session for the slug from
	// the caller's address and nothing else (page-auth-design §3.3, app-platform-plan §69 rule 2),
	// never by a signature. Appended after RESET, as in the C enum.
	ClassPage Class = "PAGE"
	// ClassPageOpen is POST /api/v1/pages/open (page-auth §3.1): signed, persons only. Appended
	// after PAGE, as in the C enum.
	ClassPageOpen Class = "PAGEOPEN"
)

// A Route is one row of §6's table: the path, the method it serves, and the class it belongs to.
// A path the table does not name, or names with another method, is ClassNever: fail closed. The order
// is the design's, which is also the C's, so a diff of the two reads as nothing.
type Route struct {
	Path   string
	Method string
	Class  Class
}

// Routes is §6's table. internal/orbfake's test compares it to main/net/orb_auth.c's ROUTES[] row
// for row, and to the design's own §6 as written; a route that moves class in one place and not
// another is a hole, and that test is what keeps the two shut.
var Routes = []Route{
	{"/", http.MethodGet, ClassOpen},
	{"/manifest.webmanifest", http.MethodGet, ClassOpen},
	{"/icon.png", http.MethodGet, ClassOpen},
	{"/maps.js", http.MethodGet, ClassOpen},
	{"/api/v1/status", http.MethodGet, ClassOpen},
	{"/api/v1/sd/preview", http.MethodGet, ClassRead}, // v1.9.15 (owner 2026-11-30): was OPEN
	{"/generate_204", http.MethodGet, ClassCaptive},
	{"/hotspot-detect.html", http.MethodGet, ClassCaptive},
	{"/favicon.ico", http.MethodGet, ClassCaptive},
	{"/gen_204", http.MethodGet, ClassCaptive},
	{"/connect/test.php", http.MethodGet, ClassCaptive},
	{"/connecttest.txt", http.MethodGet, ClassCaptive},
	{"/redirect", http.MethodGet, ClassCaptive},
	{"/api/v1/pair/begin", http.MethodPost, ClassPairing},
	{"/api/v1/pair/reveal", http.MethodPost, ClassPairing},
	{"/api/v1/pair/wait", http.MethodPost, ClassPairing},
	// wm-design §2.5 (W4): the invite's three doors. PAIRADMIN, because only a paired person can
	// hand one out — and the core refuses a key again behind that class (§2.1).
	{"/api/v1/pair/invite", http.MethodPost, ClassPairAdmin},
	{"/api/v1/pair/invite/wait", http.MethodPost, ClassPairAdmin},
	{"/api/v1/pair/invite/cancel", http.MethodPost, ClassPairAdmin},
	{"/api/v1/wifi/scan", http.MethodGet, ClassWifiSetup},
	{"/api/v1/wifi/join", http.MethodPost, ClassWifiSetup},
	{"/api/v1/wifi/try", http.MethodGet, ClassWifi}, // wm-design §2.5: signed callers only
	{"/api/v1/wifi/ap", http.MethodPost, ClassWifiSetup},
	{"/api/v1/setup/sdwipe", http.MethodPost, ClassWifiSetup}, // sdw-design §4.2
	{"/api/v1/wifi/mode", http.MethodPost, ClassWifi},
	{"/api/v1/reprov", http.MethodPost, ClassWifi},
	{"/api/v1/ota", http.MethodPost, ClassFirmware},
	{"/api/v1/factory", http.MethodPost, ClassReset},
	{"/api/v1/factory/wait", http.MethodPost, ClassReset},
	{"/api/v1/factory/cancel", http.MethodPost, ClassReset},
	{"/api/v1/paired", http.MethodGet, ClassPairAdmin},
	{"/api/v1/paired/remove", http.MethodPost, ClassPairAdmin},
	{"/api/v1/keys", http.MethodPost, ClassPairAdmin},
	{"/api/v1/control/show", http.MethodPost, ClassControl},
	{"/api/v1/control/knob", http.MethodPost, ClassControl},
	{"/api/v1/sd/mkdir", http.MethodPost, ClassFiles},
	{"/api/v1/sd/rm", http.MethodPost, ClassFiles},
	{"/api/v1/sd/write", http.MethodPost, ClassFiles},
	{"/api/v1/images/delete", http.MethodPost, ClassFiles},
	{"/api/v1/sd/theme", http.MethodPost, ClassThemes},
	{"/api/v1/sd/bundle", http.MethodPost, ClassThemes},
	{"/api/v1/sd/delete", http.MethodPost, ClassThemes},
	{"/api/v1/sd/rescan", http.MethodPost, ClassThemes},
	{"/api/v1/pages/open", http.MethodPost, ClassPageOpen}, // page-auth §3.1
	{"/api/v1/apps/install", http.MethodPost, ClassApps},
	{"/api/v1/apps/face", http.MethodPost, ClassApps},
	{"/api/v1/apps/uninstall", http.MethodPost, ClassApps},
	{"/api/v1/apps/clear", http.MethodPost, ClassApps},
	{"/api/v1/apps/perms", http.MethodPost, ClassApps}, // v1.9.16: an app's permissions, off the dial
	{"/api/v1/sd/app", http.MethodPost, ClassApps},
	{"/api/v1/config", http.MethodPost, ClassSettings},
	{"/api/v1/name", http.MethodPost, ClassSettings},
	{"/api/v1/home", http.MethodPost, ClassSettings},
	{"/api/v1/places", http.MethodPost, ClassSettings},
	{"/api/v1/places/maps", http.MethodPost, ClassSettings},
	{"/api/v1/maps/source", http.MethodPost, ClassSettings}, // §67.11
	{"/api/v1/sound", http.MethodPost, ClassSettings},
	{"/api/v1/sound/test", http.MethodPost, ClassSettings},
	{"/api/v1/units", http.MethodPost, ClassSettings},
	{"/api/v1/display", http.MethodPost, ClassSettings},
	{"/api/v1/carousel", http.MethodPost, ClassSettings},
	{"/api/v1/apps/cfg", http.MethodPost, ClassSettings},
	{"/api/v1/reboot", http.MethodPost, ClassSettings},
	{"/api/v1/studio/check", http.MethodPost, ClassSettings}, // om-fw F4: the settings page's Check for updates now
	{"/api/v1/studio", http.MethodPost, ClassSettings},       // v1.9.16: the check-in and reach switches
	{"/api/v1/config", http.MethodGet, ClassRead},
	{"/api/v1/home", http.MethodGet, ClassRead},
	{"/api/v1/places", http.MethodGet, ClassRead},
	{"/api/v1/maps/source", http.MethodGet, ClassRead}, // §67.11
	{"/api/v1/sound", http.MethodGet, ClassRead},
	{"/api/v1/units", http.MethodGet, ClassRead},
	{"/api/v1/display", http.MethodGet, ClassRead},
	{"/api/v1/apps", http.MethodGet, ClassRead},
	{"/api/v1/apps/editor", http.MethodGet, ClassRead},
	{"/api/v1/apps/cfg", http.MethodGet, ClassRead},
	{"/api/v1/apps/settings", http.MethodGet, ClassRead},
	{"/api/v1/apps/perms", http.MethodGet, ClassRead},
	{"/api/v1/studio", http.MethodGet, ClassRead},
	{"/api/v1/carousel", http.MethodGet, ClassRead},
	{"/api/v1/sd", http.MethodGet, ClassRead},
	{"/api/v1/sd/ls", http.MethodGet, ClassRead},
	{"/api/v1/sd/design", http.MethodGet, ClassRead},
	{"/api/v1/theme_cache", http.MethodGet, ClassRead},
	{"/api/v1/screen", http.MethodGet, ClassDebug},
	{"/api/v1/fb", http.MethodGet, ClassDebug},
	{"/api/v1/log", http.MethodGet, ClassDebug},
}

// ClassOf is §6's lookup: the class of one request-target and method, or ClassNever for anything the
// table does not name. The target is matched exactly, query and all, because that is how the
// firmware matches it: a route with a query is not a different route to the gate.
func ClassOf(target, method string) Class {
	path := target
	if i := strings.IndexByte(path, '?'); i >= 0 {
		path = path[:i]
	}
	m := strings.ToUpper(method)
	for _, r := range Routes {
		if r.Path == path && r.Method == m {
			return r.Class
		}
	}
	// The debug family, the way the firmware scans it: the table names three GET doors and the
	// prefix covers every other path under it, whatever method a bench script tries (orb_auth.c:311).
	if strings.HasPrefix(path, DebugPrefix) {
		return ClassDebug
	}
	// gal5's page routes, after every exact row, the way orb_auth_route_class scans them: the
	// slash after the slug is what tells an app's own route from an OS door under /api/v1/apps/.
	// The session check is Gate's (pageGate), not this table's.
	if strings.HasPrefix(path, "/apps/") && len(path) > len("/apps/") {
		if m == http.MethodGet {
			return ClassPage
		}
		return ClassNever
	}
	if rest := strings.TrimPrefix(path, "/api/v1/apps/"); rest != path && rest != "" &&
		rest[0] != '/' && strings.IndexByte(rest, '/') > 0 {
		return ClassPage
	}
	return ClassNever
}

// DebugPrefix is the path the firmware's one prefix rule covers, and the reason a route not in the
// table is not always NEVER.
const DebugPrefix = "/api/v1/debug/"

// ClassScope is the scope bit a class needs from a key, and 0 for a class no key may open at all:
// §6's FILES door is a person's, whatever scopes a key was minted with, and since K2b §2 so is
// RESET.
func ClassScope(c Class) uint8 {
	switch c {
	case ClassRead:
		return ScopeRead
	case ClassSettings:
		return ScopeSettings
	case ClassThemes:
		return ScopeThemes
	case ClassApps:
		return ScopeApps
	case ClassControl:
		return ScopeControl
	}
	return 0
}

// Allowed is §6's right check as K2b §1 rewrites it: one rule per kind and in the firmware's
// order. A manager, a phone and an SDK caller are person callers and may ask for anything the
// table itself allows except NEVER — the phone's smaller list is gone, a phone is a person like
// the other two. A key gets its scopes and nothing else: a bearer key not even for those, since
// §5 gives it CONTROL, and RESET has no scope to mint (§2).
func Allowed(c *Caller, class Class) bool {
	if c == nil || class == ClassNever {
		return false
	}
	switch c.Kind {
	case "manager", "phone", "sdk":
		return true
	case "key":
		if c.Type == "bearer" {
			return class == ClassControl // §5: control only, because the token is replayable
		}
		if c.Type != "signed" {
			return false
		}
		want := ClassScope(class) // a key: its scopes and nothing else
		return want != 0 && c.Scopes&want == want
	}
	return false
}

// PairOverLAN is §3 end to end for one caller on the LAN: begin, reveal, the code goes to the
// caller's callback while it sits on the orb's glass, then one poll a second at wait until the
// press or the expiry. onCode may be nil for a caller that only scripts the press.
//
// The wait loop is the design's, not a taste: §3 step 4 says about once a second, and the poll
// stops on the first answer that is final — paired, or one of the 410s. A caller that wants the
// press to come from a person passes this a callback and gets nothing back until the person
// pressed.
func PairOverLAN(ctx context.Context, base, name, kind string, onCode func(string)) (*Pairing, error) {
	p, err := NewPairing(name, kind)
	if err != nil {
		return nil, err
	}
	c := NewClient(base)
	code, body, raw, err := c.Post(http.MethodPost, "/api/v1/pair/begin", []byte(p.BeginBody()), nil)
	if err != nil {
		return nil, err
	}
	if code != http.StatusOK {
		return nil, refusalOf(code, body)
	}
	p.ID = asString(body["pair"])
	p.OrbPub, _ = Hex(asString(body["orb_pub"]), IDHex*4)
	p.Expires = int(toInt64(body["expires"]))
	if p.ID == "" || len(p.ID) != IDHex || p.OrbPub == nil {
		return nil, fmt.Errorf("orbauth: pair/begin answered %s", raw)
	}
	if p.Expires == 0 {
		p.Expires = PairTTLS
	}

	code, body, raw, err = c.Post(http.MethodPost, "/api/v1/pair/reveal", []byte(p.RevealBody()), nil)
	if err != nil {
		return nil, err
	}
	if code != http.StatusOK || asString(body["state"]) != "confirm" {
		if code >= 400 {
			return nil, refusalOf(code, body)
		}
		return nil, fmt.Errorf("orbauth: pair/reveal answered %s", raw)
	}
	shared, err := Shared(p.Keys.Private, p.OrbPub)
	if err != nil {
		return nil, err
	}
	p.Secret = Secret(shared, p.Keys.Public, p.OrbPub)
	if onCode != nil {
		onCode(p.Code())
	}

	// The press is a person's. Poll at a second, and give up when the context says so or the
	// orb's own window has closed by the clock it named.
	deadline := time.Now().Add(time.Duration(p.Expires) * time.Second)
	for {
		select {
		case <-ctx.Done():
			return nil, ctx.Err()
		default:
		}
		code, body, _, err := c.Post(http.MethodPost, "/api/v1/pair/wait", []byte(p.WaitBody()), nil)
		if err != nil {
			return nil, err
		}
		if code == http.StatusOK && asString(body["state"]) == "paired" {
			p.CallerID = asString(body["id"])
			if len(p.CallerID) != IDHex {
				return nil, fmt.Errorf("orbauth: pair/wait said paired without an id")
			}
			return p, nil
		}
		if code != http.StatusOK || asString(body["state"]) != "confirm" {
			return nil, refusalOf(code, body)
		}
		if time.Now().After(deadline) {
			return nil, refuse("no_pairing", 0, "")
		}
		select {
		case <-ctx.Done():
			return nil, ctx.Err()
		case <-time.After(time.Second):
		}
	}
}

// toInt64 reads a JSON number, which encoding/json hands back as a float64, and a string of
// digits, which is what an older status body uses for epoch.
func toInt64(v any) int64 {
	switch n := v.(type) {
	case float64:
		return int64(n)
	case int64:
		return n
	case int:
		return int64(n)
	case json.Number:
		i, _ := n.Int64()
		return i
	case string:
		i, _ := strconv.ParseInt(n, 10, 64)
		return i
	}
	return 0
}

// A Caller is one entry in §2's list of eight: a paired person or a minted key, with the secret the
// signature is an HMAC of and the two things §9 shows a person about it.
type Caller struct {
	ID      string // 16 hex, the handle every request names
	Name    string // §2's 1-32 characters
	Kind    string // manager, phone, sdk or key
	Type    string // signed or bearer, and only for a key
	Scopes  uint8
	Secret  []byte // 32 bytes, never on the wire after the pairing or the one wrapped answer
	Created int64
	LastUse int64
}

// nonceSlot is one entry of §4's store: the nonce as it arrived and the orb-second its signature
// carried. Live means what the design says it means — used, and within WindowS of now — so an
// unsynced orb that restarts its clock at the same epoch does not lock its own door shut, and so a
// signature from just before a reboot cannot be replayed after it.
type nonceSlot struct {
	nonce string
	at    int64 // 0 is the empty slot, which is also what a reboot leaves behind
}

// PairedCaller is one row of §9's list: what a person sees on the PAIRED page, and what
// GET /api/v1/paired answers with. It carries no secret, because the list never does.
type PairedCaller struct {
	ID      string   `json:"id"`
	Name    string   `json:"name"`
	Kind    string   `json:"kind"`
	Type    string   `json:"type,omitempty"`
	Scopes  []string `json:"scopes,omitempty"`
	Created int64    `json:"created"`
	LastUse int64    `json:"last_use"`
}

// Paired is §9's list of one caller, in the order it was made.
func (s *Session) Paired() []PairedCaller {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := make([]PairedCaller, 0, len(s.callers))
	for _, c := range s.callers {
		out = append(out, c.paired())
	}
	return out
}

// paired builds one §9 row, with the scopes as the five names rather than the byte.
func (c *Caller) paired() PairedCaller {
	p := PairedCaller{ID: c.ID, Name: c.Name, Kind: c.Kind, Created: c.Created, LastUse: c.LastUse}
	if c.Kind == "key" {
		p.Type = c.Type
		for _, n := range ScopeNames {
			if c.Scopes&ScopeOf[n] != 0 {
				p.Scopes = append(p.Scopes, n)
			}
		}
	}
	return p
}

// A Session is one orb's whole K2 state: its boot id, its callers, the one pairing it has room for
// at a time, and §7's knob bucket. The zero value is not usable; NewSession makes one.
//
// It is safe for concurrent use, which the fake needs because its HTTP server hands each request to
// its own goroutine — the firmware has the same problem in the other direction, and solves it with
// one lock around the same fields.
type Session struct {
	mu       sync.Mutex
	boot     string       // 32 hex, once per boot (§4)
	now      func() int64 // the orb's clock, seconds
	kms      func() int64 // the same clock, milliseconds, for §7's bucket
	callers  []*Caller
	p        *pairState
	replay   map[string]*replayStore // §4's replay store, one per caller id (F17)
	knob     int                     // §7's tokens, whole, as the C counts them
	knobAt   int64                   // the millisecond the bucket was last touched
	knobNext int64                   // when the next token comes back
	last     pairRecord              // the last pairing's code and name, which a test reads back
	reset    *resetState             // K2b §3.2: the one reset card, RAM-only like the pairing
	confirm  *confirmState           // ki-1 contract 1: K1's confirm card, the second card on the glass
	pages    [PageSessions]pageSess  // page-auth §3.2: the open pages, RAM only (never in Save)
	pageRand func([]byte) error      // the page tokens' source; crypto/rand unless a test says
	invite   *inviteState            // wm-design §2: the one live invite, RAM only like the cards
	noteName string                  // §3.2: the "paired by invite" note, taken once
	noteUp   bool
}

// resetSt is K2b §3.2's three states. CONFIRMED is final for the boot: the card stays up, the
// poll answers resetting, and only a factory reset takes it down.
type resetSt int

const (
	rNone resetSt = iota
	rWaiting
	rConfirmed
)

// resetState is the one reset card: the id wait and cancel name, the requester bound by id and
// not by list index (removal and re-addition move rows), the name and kind the glass prints, and
// the millisecond the arm delay and the TTL are measured from. It never reaches Save.
type resetState struct {
	id, cid, name, kind string
	begin               int64
	st                  resetSt
}

// pairRecord is what §3's glass held, kept after the pairing is gone so the fake's PairOnGlass and
// an audit of one run can both say what a person was asked to compare.
type pairRecord struct {
	code, name, kind string
	seen             bool
}

// NewSession makes an orb's state for one boot. The boot id is 16 random bytes as 32 hex, which is
// what §4 says a caller signs over; a caller that sent another boot gets stale_boot.
func NewSession(boot string) (*Session, error) {
	if _, ok := Hex(boot, BootHex); !ok {
		return nil, fmt.Errorf("orbauth: a boot id is %d lowercase hex characters, and %q is not", BootHex, boot)
	}
	s := &Session{boot: boot, callers: make([]*Caller, 0, MaxCallers)}
	s.now = unixNow
	s.kms = func() int64 { return time.Now().UnixMilli() }
	s.knob = KnobTokens
	s.knobAt = s.kms()
	s.knobNext = s.knobAt + KnobRefillMs
	return s, nil
}

// NewBootID is the 16 random bytes §4 makes once per boot, as the 32 hex a caller signs.
func NewBootID() (string, error) {
	var b [16]byte
	if _, err := rand.Read(b[:]); err != nil {
		return "", err
	}
	return hex.EncodeToString(b[:]), nil
}

// Boot is the id this session was made with: the value every signature names, and the one that
// changes on a reboot so a captured request cannot cross it.
func (s *Session) Boot() string { return s.boot }

// SetClock points the session at a clock the caller controls. §3's windows and §4's skew are
// measured against it, so a test that wants to watch a pairing expire sets this rather than
// sleeping.
func (s *Session) SetClock(fn func() int64) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.now = fn
	s.kms = func() int64 { return fn() * 1000 }
	s.knobAt = s.kms()
	s.knobNext = s.knobAt + KnobRefillMs
}

// SetKnobClock is SetClock's millisecond half, for §7's bucket: a burst of five and a refill at
// KnobRefillMs are both about sub-second time, which a clock in seconds cannot show.
func (s *Session) SetKnobClock(fn func() int64) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.kms = fn
	s.knobAt = fn()
	s.knobNext = fn() + KnobRefillMs
}

// Now is what the orb thinks the second is, which is the second §4's window is measured in.
func (s *Session) Now() int64 {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.now()
}

// Body is a §3 or §7 request body, read the way those routes want it read: one flat JSON object
// with exactly the keys the route names and nothing else.
type Body map[string]json.RawMessage

// ParseBody is the check behind every 400 bad_request in §3 and §7. It is strict on purpose and in
// a particular order: the shape first, then the keys, so a body that is not one flat object never
// reaches a field's rule. The C's body_scan() does the same, and for the same reason — a route
// that accepted an extra key would be a route with an undocumented option.
func ParseBody(raw []byte, keys ...string) (Body, *Err) {
	dec := json.NewDecoder(bytesReader(raw))
	dec.UseNumber()
	tok, err := dec.Token()
	if err != nil {
		return nil, refuse("bad_request", 0, "")
	}
	if d, ok := tok.(json.Delim); !ok || d != '{' {
		return nil, refuse("bad_request", 0, "")
	}
	fields := Body{}
	for dec.More() {
		tok, err := dec.Token()
		if err != nil {
			return nil, refuse("bad_request", 0, "")
		}
		key, ok := tok.(string)
		if !ok {
			return nil, refuse("bad_request", 0, "")
		}
		var val json.RawMessage
		if err := dec.Decode(&val); err != nil {
			return nil, refuse("bad_request", 0, "")
		}
		if _, dup := fields[key]; dup {
			return nil, refuse("bad_request", 0, "") // two of one key is not one of it twice
		}
		fields[key] = val
	}
	if _, err := dec.Token(); err != nil {
		return nil, refuse("bad_request", 0, "")
	}
	if err := dec.Decode(&json.RawMessage{}); err == nil { // a second value after the object
		return nil, refuse("bad_request", 0, "")
	}
	if len(fields) != len(keys) {
		return nil, refuse("bad_request", 0, "")
	}
	for _, k := range keys {
		if _, ok := fields[k]; !ok {
			return nil, refuse("bad_request", 0, "")
		}
	}
	return fields, nil
}

// Str is a field that must be a JSON string. A number is not a string that looks like one: §3's
// `expires` and §4's time are the design's own counter-examples.
func (b Body) Str(key string) (string, bool) {
	var s string
	if err := json.Unmarshal(b[key], &s); err != nil {
		return "", false
	}
	return s, true
}

// Int is a field that must be a bare JSON integer: no fraction, no exponent, no string of digits.
// §7's `turn` is the reason it is spelled out rather than decoded into a float64, where 2.0 and 2
// would agree and only one of them is what the design allows.
func (b Body) Int(key string) (int64, bool) {
	raw, ok := b[key]
	if !ok {
		return 0, false
	}
	s := string(raw)
	n, err := strconv.ParseInt(s, 10, 64)
	if err != nil { // catches 2.5, 2e1, "2", true, {} and the rest in one go
		return 0, false
	}
	if strconv.FormatInt(n, 10) != s { // rejects "+2" and "-0", which are not what signed
		return 0, false
	}
	return n, true
}

// IsTrue is a field that must be the literal `true`, which is what §7's press and hold must be.
func (b Body) IsTrue(key string) bool {
	return string(b[key]) == "true"
}

// Strs is a field that must be an array of JSON strings, and returns them in order.
func (b Body) Strs(key string) ([]string, bool) {
	raw, ok := b[key]
	if !ok || len(raw) == 0 || raw[0] != '[' {
		return nil, false
	}
	var out []string
	if err := json.Unmarshal(raw, &out); err != nil {
		return nil, false
	}
	if len(out) == 0 { // §5's list is non-empty, and an empty one is not a subset of anything
		return nil, false
	}
	return out, true
}

// replayStore is one caller's §4 store (F17, main/net/orb_auth.c's orb_replay_t): NonceSlots
// entries and a floor no accepted request may go back to.
type replayStore struct {
	floor int64
	e     [NonceSlots]nonceSlot
}

// live is §4's window on one entry: used, above the caller's floor, and with the time its
// signature carried still inside the window of now. Any other entry is the slot a new nonce takes.
func (r *replayStore) live(i int, now int64) bool {
	at := r.e[i].at
	return at != 0 && at > r.floor && abs64(at-now) <= WindowS
}

// takeNonce is §8 step 11 and §4's store, the C's nonce_take: nil when the nonce fit, `replayed`
// when a live entry of this caller already carries it or its time is at or below the caller's
// floor, `busy` only when the caller sent more than NonceSlots requests with one time. A full
// store evicts its oldest entry and raises the floor to it, so every nonce the window accepted is
// still stored or under the floor: replays stay refused, and one caller's traffic never refuses
// another's (bench integration-7: one 96-slot store for the whole orb filled in 2.5 minutes of
// polling). Called only after the signature held, so garbage cannot fill a store.
func (s *Session) takeNonce(caller, nonce string, t, now int64) *Err {
	if s.replay == nil {
		s.replay = map[string]*replayStore{}
	}
	r := s.replay[caller]
	if r == nil {
		if len(s.replay) >= 4*MaxCallers { // forget the stores of callers no longer listed
			keep := map[string]*replayStore{}
			for _, c := range s.callers {
				if st := s.replay[c.ID]; st != nil {
					keep[c.ID] = st
				}
			}
			s.replay = keep
		}
		r = &replayStore{}
		s.replay[caller] = r
	}
	if t <= r.floor {
		return refuse("replayed", 0, "")
	}
	for i := range r.e {
		if r.live(i, now) && r.e[i].nonce == nonce {
			return refuse("replayed", 0, "")
		}
	}
	// §4 still means "a nonce is one request", whoever sent it: one another listed caller has live
	// is spent here too. An exact match only, so a busy caller costs the others nothing.
	for _, c := range s.callers {
		if o := s.replay[c.ID]; o != nil && o != r {
			for i := range o.e {
				if o.live(i, now) && o.e[i].nonce == nonce {
					return refuse("replayed", 0, "")
				}
			}
		}
	}
	slot, old := -1, 0
	for i := range r.e {
		if !r.live(i, now) {
			slot = i
			break
		}
		if r.e[i].at < r.e[old].at {
			old = i
		}
	}
	if slot < 0 {
		if r.e[old].at >= t {
			return refuse("busy", 0, "")
		}
		r.floor = r.e[old].at
		slot = old
	}
	r.e[slot] = nonceSlot{nonce: nonce, at: t}
	return nil
}

// knobTake is §7's bucket: five tokens, one back every 250 ms, and a 429 slow_down with
// Retry-After: 1 when there is nothing to take. Whole tokens on a scheduled next refill, which is how
// the C does it and why the answers agree at 100 ms apart; a clock that jumps backward (an SNTP
// answer lands) restarts the interval rather than minting a hundred tokens.
func (s *Session) knobTake() *Err {
	ms := s.kms()
	if ms < s.knobAt {
		s.knobNext = ms + KnobRefillMs
	}
	s.knobAt = ms
	for s.knob < KnobTokens && ms >= s.knobNext {
		s.knob++
		s.knobNext += KnobRefillMs
	}
	if s.knob == 0 {
		return refuse("slow_down", 0, "")
	}
	s.knob--
	if s.knob == KnobTokens-1 {
		s.knobNext = ms + KnobRefillMs
	}
	return nil
}

// abs64 is the one absolute value in the time window.
func abs64(v int64) int64 {
	if v < 0 {
		return -v
	}
	return v
}

// The pairing's four live states and why each one dies. The windows are the design's, in seconds,
// and they run off the same clock §8 step 9 measures a signature against.
type pairSt int

const (
	pNone    pairSt = iota
	pBegin          // committed to, not revealed: RevealS to reveal or it is gone
	pConfirm        // on the glass: PairTTLS from the begin, which is what `expires` named
	pPaired         // pressed, answerable for PairedKeepS
	pEnded          // cancelled or refused, answerable for PairedKeepS with the reason it said
)

// pairState is one pairing: the commitment, the orb's own for-this-one-only key, and where it has
// got to. Only one exists at a time, which is what §3's pairing_busy answer is about.
type pairState struct {
	id, name, kind string
	commit         []byte // SHA-256(pkC), wiped the moment it has been checked
	sk, pk         []byte // skO and pkO
	shared, pkc    []byte
	code           string // the six digits, computed at the reveal and never sent
	st             pairSt
	begin          int64 // when it began, for both of the windows above
	answer         int64 // when it last had an answer worth keeping
	end            string
	cid            string // the caller id a press gave
}

// PairBegin is §3 step 1. The caller's commitment comes in as hex and the orb's fresh key goes back
// with the pairing id and the TTL; a name or a kind the design disallows, an orb already full, or a
// pairing already waiting are the three ways it says no.
func (s *Session) PairBegin(name, kind, commitHex string) (string, []byte, int, *Err) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if !NameOK(name) || !PairKinds[kind] {
		return "", nil, 0, refuse("bad_request", 0, "")
	}
	commit, ok := Hex(commitHex, SigHex)
	if !ok {
		return "", nil, 0, refuse("bad_request", 0, "")
	}
	s.prune()
	if len(s.callers) >= MaxCallers {
		return "", nil, 0, refuse("full", 0, "")
	}
	// K2b §3.1: one card at a time across pairing and reset, and the reset wall comes up
	// first — the same order orb_auth_pair_begin keeps.
	s.resetPrune()
	if s.reset != nil || s.confirm != nil { // ki-1 contract 3: the confirm card is busy glass too
		return "", nil, 0, refuse("card_busy", 0, "")
	}
	if s.p != nil {
		return "", nil, 0, refuse("pairing_busy", 0, "")
	}
	id, err := NewID()
	if err != nil {
		return "", nil, 0, refuse("bad_request", 0, "")
	}
	kp, err := NewKeyPair()
	if err != nil {
		return "", nil, 0, refuse("bad_request", 0, "")
	}
	s.p = &pairState{id: id, name: name, kind: kind, commit: commit, sk: kp.Private, pk: kp.Public,
		st: pBegin, begin: s.now(), answer: s.now()}
	return id, kp.Public, PairTTLS, nil
}

// PairReveal is §3 step 2: the commitment is checked in constant time against the key that shows
// up, the shared secret is X25519 of this pairing's own private key, and a low-order public key that
// would have made it all zero ends the pairing rather than weakening it. The answer never carries
// the code, which is the whole point of the commitment.
func (s *Session) PairReveal(id, pubHex string) *Err {
	s.mu.Lock()
	defer s.mu.Unlock()
	p, e := s.revealCore(id, pubHex)
	if e != nil {
		return e
	}
	p.code = Code(p.pkc, p.pk)
	p.st = pConfirm
	p.answer = s.now()
	s.last = pairRecord{code: p.code, name: p.name, kind: p.kind, seen: true}
	return nil
}

// revealCore is §3 step 2's shared half, which the invited reveal (§2.2) runs exactly as the
// plain one does: the commitment checked in constant time, the shared secret from this pairing's
// own key, and a low-order key ending the pairing rather than weakening it. Called locked.
func (s *Session) revealCore(id, pubHex string) (*pairState, *Err) {
	pkc, ok := Hex(pubHex, IDHex*4)
	if !ok {
		return nil, refuse("bad_request", 0, "")
	}
	s.prune()
	if s.p == nil || s.p.st != pBegin || s.p.id != id {
		return nil, refuse("no_pairing", 0, "")
	}
	p := s.p
	if !hmac.Equal(Sum(pkc), p.commit) { // the key is not the one it promised
		s.drop()
		return nil, refuse("bad_commit", 0, "")
	}
	for i := range p.commit {
		p.commit[i] = 0 // spent: it has just been checked
	}
	shared, err := Shared(p.sk, pkc)
	for i := range p.sk {
		p.sk[i] = 0 // the private key never outlives this
	}
	if err != nil {
		s.drop()
		return nil, refuse("bad_key", 0, "")
	}
	p.shared, p.pkc = shared, pkc
	return p, nil
}

// PairRevealInvite is wm-design §2.2's invited reveal: K2's own answers first and untouched by
// the invite, then the invite's — no live invite drops the pairing with 410 no_invite; a full
// list drops the pairing and keeps the invite, because a full list is not the invite's doing;
// a wrong proof burns the invite (one guess per invite) and drops the pairing for 403 bad_proof.
// A proof that matches spends the invite, creates the caller with pairMakeCaller — the exact
// record a knob press makes — and puts the pairing in paired without ever touching the glass:
// the proof IS the confirmation. The glass's one-line note goes up for whoever reads it.
func (s *Session) PairRevealInvite(id, pubHex, proofHex string) (string, *Err) {
	s.mu.Lock()
	defer s.mu.Unlock()
	proof, ok := Hex(proofHex, SigHex)
	if !ok {
		return "", refuse("bad_request", 0, "")
	}
	p, e := s.revealCore(id, pubHex)
	if e != nil {
		return "", e
	}
	s.invitePrune()
	if s.invite == nil || s.invite.st != iLive {
		s.drop() // none, expired, cancelled, replaced, used, burned: one answer, and it is final
		return "", refuse("no_invite", 0, "")
	}
	if len(s.callers) >= MaxCallers {
		s.drop()
		return "", refuse("full", 0, "")
	}
	want := InviteProof(s.invite.key, mustHex(p.id), p.pkc, p.pk, p.name)
	match := hmac.Equal(want, proof)
	for i := range want {
		want[i] = 0
	}
	if !match {
		s.inviteDrop() // one guess per invite: the next right proof is a 410
		s.drop()
		return "", refuse("bad_proof", 0, "")
	}
	c, err := s.pairMakeCaller(p)
	if err != nil { // the cap racing the check above, or no rng
		s.drop()
		return "", err
	}
	s.invite.st = iUsed
	s.invite.usedAt = s.kms()
	s.invite.name = p.name
	for i := range s.invite.key {
		s.invite.key[i] = 0 // spent: it paired, and it can never pair again
	}
	p.cid = c.ID
	p.st = pPaired
	p.answer = s.now()
	s.noteName, s.noteUp = p.name, true
	return c.ID, nil
}

// pairMakeCaller is §3 step 5's record in one place, because §2.2's invited reveal has to make
// exactly what a knob press makes: kind, name, the person's scopes, and the derived secret.
func (s *Session) pairMakeCaller(p *pairState) (*Caller, *Err) {
	return s.add(p.kind, "", PersonScopes(p.kind), p.name, Secret(p.shared, p.pkc, p.pk))
}

// PairWait is §3 step 4: confirm while the glass waits, paired with the caller id once the press
// has happened, and one 410 for cancelled, expired and unknown alike.
func (s *Session) PairWait(id string) (string, string, *Err) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.prune()
	if s.p == nil || s.p.id != id {
		return "", "", refuse("no_pairing", 0, "")
	}
	p := s.p
	switch p.st {
	case pBegin: // the glass only lights at the reveal, so there is nothing to confirm yet
		return "", "", refuse("no_pairing", 0, "")
	case pPaired:
		return "paired", p.cid, nil
	case pEnded:
		e := refuse(p.end, 0, "")
		if p.end == "full" { // §3 step 4's race: `full` is a 410 here and a 409 anywhere else
			e.Status = http.StatusGone
		}
		return "", "", e
	}
	return "confirm", "", nil
}

// PairOnGlass is what §3 step 3 says is on the display: the code, the name and kind it is for, and
// whether there is anything to compare at all. The fake's PairOnGlass() is this.
func (s *Session) PairOnGlass() (string, string, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.prune()
	if s.p == nil || s.p.st != pConfirm {
		return "", "", false
	}
	return s.p.code, s.p.name, true
}

// PairKnob is §3 step 3's physical knob: a press pairs, a turn or a hold cancels, and neither answer
// is a refusal the caller of the knob gets to keep — the pairing's own poll is what reports how it
// ended. A press with all eight slots taken (a cable pairing raced it) ends the pairing as full.
func (s *Session) PairKnob(press bool) *Err {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.prune()
	if s.p == nil || s.p.st != pConfirm {
		return refuse("no_pairing", 0, "")
	}
	p := s.p
	if !press {
		p.end = "no_pairing"
		p.st = pEnded
		p.answer = s.now()
		return nil
	}
	if len(s.callers) >= MaxCallers {
		p.end = "full"
		p.st = pEnded
		p.answer = s.now()
		return nil
	}
	c, err := s.pairMakeCaller(p)
	if err != nil {
		return err
	}
	p.cid = c.ID
	p.st = pPaired
	p.answer = s.now()
	return nil
}

// LastPairing is the code and name the glass last showed, which is what the fake's -autopress flag
// prints and what a test of one run reads back. The pairing itself is gone by then; the record is
// what §3's glass said.
func (s *Session) LastPairing() (string, string, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.last.code, s.last.name, s.last.seen
}

// confirmState is the one confirm card K1's OTA and install asks put on the glass, and it is the
// whole state: the firmware renders straight from the words, with no mode, no clock and no id, so
// the Go mirror needs nothing else. The slot has no id because orb_confirm_pending and
// orb_confirm_busy give the guards their yes or no and never a name to check.
// ConfirmTitleMax and ConfirmBodyMax are orb_confirm.h's ORB_CONFIRM_TITLE_MAX and
// ORB_CONFIRM_BODY_MAX: the longest words a confirm card carries, in bytes.
const (
	ConfirmTitleMax = 15
	ConfirmBodyMax  = 160
)

type confirmState struct {
	title string
	body  string
}

// ConfirmBegin is orb_confirm_ask's guard on this side of the mirror: the card goes up when the slot
// is empty and nothing else is waiting on the glass, and the answer is no otherwise. Both prunes run
// first, in the order the C's orb_auth_card_held keeps them — the pairing's, which frees a dead
// pairing, then the reset's — and neither touches this slot: the ask owns it, and ki-1's contract
// item 7 says plainly that a reset that arrives leaves a standing ask where it found it. The card
// has no timer of its own: firmware waits on the knob, and the slot empties when its holder calls
// ConfirmEnd.
func (s *Session) ConfirmBegin(title, body string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.prune()
	s.resetPrune()
	if s.confirm != nil || s.reset != nil ||
		(s.p != nil && (s.p.st == pBegin || s.p.st == pConfirm)) {
		return false // the glass is somebody else's, including this card's own holder's second ask
	}
	// The ceilings orb_confirm_core_ask keeps (ORB_CONFIRM_TITLE_MAX 15 and ORB_CONFIRM_BODY_MAX 160,
	// bytes, NUL excluded), and a card with no words at all would render as a blank screen the knob
	// owns. A stamp that carries a NUL is the C's snprintf stopping at it, so the mirror keeps the
	// prefix and raises the card the same words would have written.
	if i := strings.IndexByte(title, 0); i >= 0 {
		title = title[:i]
	}
	if i := strings.IndexByte(body, 0); i >= 0 {
		body = body[:i]
	}
	if title == "" || body == "" || len(title) > ConfirmTitleMax || len(body) > ConfirmBodyMax {
		return false
	}
	s.confirm = &confirmState{title: title, body: body}
	return true
}

// ConfirmEnd is orb_confirm_hide: the card goes down by the holder saying so, whoever it is, and
// twice in a row says the same thing. The reset path goes through here too; what it must never
// reach is FactoryReset, which holds s.mu and would self-deadlock — §2.3's point, and the reason
// the slot lives outside the erasure it does not clear.
func (s *Session) ConfirmEnd() {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.confirm = nil
}

// ConfirmOnGlass is orb_confirm_pending: the two lines of the card as it was raised, or no at all.
func (s *Session) ConfirmOnGlass() (title, body string, ok bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.confirm == nil {
		return "", "", false
	}
	return s.confirm.title, s.confirm.body, true
}

// prune is the three windows, in the design's own reading: an unrevealed pairing has RevealS to be
// revealed, a revealed one lives until PairTTLS after its begin, and an ended one is answerable for
// PairedKeepS after the answer that ended it.
func (s *Session) prune() {
	if s.p == nil {
		return
	}
	dead := false
	switch s.p.st {
	case pBegin:
		dead = s.now()-s.p.begin > RevealS
	case pConfirm:
		dead = s.now()-s.p.begin > PairTTLS
	case pPaired, pEnded:
		dead = s.now()-s.p.answer > PairedKeepS
	}
	if dead {
		s.drop()
	}
}

// drop is the one place a pairing dies, so no path can leave a private key or a shared secret
// behind in it.
func (s *Session) drop() {
	if s.p == nil {
		return
	}
	for _, b := range [][]byte{s.p.sk, s.p.shared, s.p.commit} {
		for i := range b {
			b[i] = 0
		}
	}
	s.p = nil
}

// ---- K2b §3.2: the factory reset card, one at a time ---------------------------------
//
// The card's clock is the knob's millisecond clock, measured not told, exactly as orb_auth.c's
// reset_prune and orb_auth_reset_answer run on now_ms. CONFIRMED is final for the boot.

// resetDrop is the one place the card dies. Called with the lock held.
func (s *Session) resetDrop() { s.reset = nil }

// resetPrune is the WAITING card's two deaths before the knob ever moves: the TTL, and the
// requester no longer being in the list. A CONFIRMED card outlives every `now` and every removal.
// Called with the lock held.
func (s *Session) resetPrune() {
	if s.reset == nil || s.reset.st != rWaiting {
		return
	}
	now := s.kms()
	if now-s.reset.begin > int64(ResetTTLS)*1000 {
		s.resetDrop()
		return
	}
	if !s.hasCaller(s.reset.cid) {
		s.resetDrop()
	}
}

// hasCaller is the list-membership half of resetPrune — by id, never by position.
func (s *Session) hasCaller(id string) bool {
	for _, c := range s.callers {
		if c.ID == id {
			return true
		}
	}
	return false
}

// ResetRequest is POST /api/v1/factory: a person asks, the card goes up. Any card already waiting
// or confirmed — whoever asked, this same caller included — and any pairing begun or on the glass
// answers card_busy first. The id it returns is the handle wait and cancel carry; the caller is
// bound by id, not by the slot it sits in.
func (s *Session) ResetRequest(c *Caller) (string, *Err) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if c == nil || c.Kind == "key" { // the gate's verdict caller, and never a key
		return "", refuse("forbidden", 0, "")
	}
	s.resetPrune()
	s.prune()
	// ki-1's contract item 4: the confirm card joins the busy condition here and nowhere else —
	// the request that loses does not take the winner's card down, because a reset route that
	// cleared a card it never raised would answer the same caller's next request with a
	// different wall than the glass shows. The ask owns its own slot.
	if s.reset != nil || s.confirm != nil ||
		(s.p != nil && (s.p.st == pBegin || s.p.st == pConfirm)) {
		return "", refuse("card_busy", 0, "")
	}
	id, err := NewID()
	if err != nil { // a platform with no random source cannot promise a fresh reset id
		return "", refuse("bad_request", 0, "")
	}
	s.reset = &resetState{id: id, cid: c.ID, name: c.Name, kind: c.Kind,
		begin: s.kms(), st: rWaiting}
	return id, nil
}

// ResetWait is POST /api/v1/factory/wait: the requester's own poll. confirm while the card
// waits, resetting once the knob has confirmed it (answered until the orb restarts), and 410
// no_reset when no reset with that id is waiting for this caller — unknown id, another
// caller's id, cancelled, expired.
func (s *Session) ResetWait(c *Caller, id string) (string, *Err) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if c == nil || c.Kind == "key" {
		return "", refuse("forbidden", 0, "")
	}
	s.resetPrune()
	if s.reset == nil || s.reset.cid != c.ID || s.reset.id != id {
		return "", refuse("no_reset", 0, "")
	}
	if s.reset.st == rConfirmed {
		return "resetting", nil
	}
	return "confirm", nil
}

// ResetCancel is POST /api/v1/factory/cancel: the requester's own way out, before the press.
// After it the answer is 409 too_late; without the card it is 410 no_reset, same as wait's.
func (s *Session) ResetCancel(c *Caller, id string) *Err {
	s.mu.Lock()
	defer s.mu.Unlock()
	if c == nil || c.Kind == "key" {
		return refuse("forbidden", 0, "")
	}
	s.resetPrune()
	if s.reset == nil || s.reset.cid != c.ID || s.reset.id != id {
		return refuse("no_reset", 0, "")
	}
	if s.reset.st == rConfirmed {
		return refuse("too_late", 0, "")
	}
	s.resetDrop()
	return nil
}

// ResetOnGlass is what the display holds: the requester's name and kind, and the copy the card
// shows — "confirm" while it waits, "resetting" once confirmed. The fake's -autopress printer
// and the reset gates of the control routes read it; pruning runs first, so an expired card
// never prints.
func (s *Session) ResetOnGlass() (name, kind, state string, ok bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.resetPrune()
	if s.reset == nil {
		return "", "", "", false
	}
	if s.reset.st == rConfirmed {
		return s.reset.name, s.reset.kind, "resetting", true
	}
	return s.reset.name, s.reset.kind, "confirm", true
}

// ResetKnob is the physical knob's answer, and the only way the card moves to CONFIRMED: a
// press at least ResetArmMs after the request confirms it exactly once, a press sooner is
// ignored (neither yes nor no — a hand already on the knob must not erase the orb), and a turn
// or a long press cancels. The caller that hears true runs the reset.
func (s *Session) ResetKnob(press bool) (confirmed bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.resetPrune()
	if s.reset == nil || s.reset.st != rWaiting { // none, or already decided
		return false
	}
	if press && s.kms()-s.reset.begin < int64(ResetArmMs) {
		return false // too soon: ignored, the card waits on (§3.2)
	}
	if !press {
		s.resetDrop()
		return false
	}
	s.reset.st = rConfirmed // final: the poll answers resetting from here
	return true
}

// ---- wm-design §2: the one live invite, minted by a paired person ---------------------
//
// The invite is 16 bytes the orb makes and never says out loud: the door hands out its id and
// the secret wrapped (§2.1), and the reveal that comes back carrying a proof is what spends it
// (§2.2). The clock is the knob's millisecond clock, measured not told, exactly as the reset
// card's: 120 s live, 30 s answerable once used. It is RAM only, the key is wiped at every death,
// and the whole of it is one at a time: a mint — any minter's, the glass's included — is the old
// one's funeral.

// InviteTTL is ORB_AUTH_INVITE_TTL_S: an invite's whole life, mint to burn.
const InviteTTL = 120 * time.Second

// inviteSt is the C's three states; ORB_INVITE_NONE is s.invite == nil.
type inviteSt int

const (
	iLive inviteSt = iota + 1
	iUsed
)

// inviteState is one invite: the handle wait and cancel carry, the 16 secret bytes, the minter
// bound by caller id and not by slot (the glass's own has none), the milliseconds the two windows
// are measured from, and the name a used one answers wait with. It never reaches disk.
type inviteState struct {
	st     inviteSt
	id     string // 16 hex
	key    []byte // 16 bytes, wiped at the death
	owner  string // the minter's caller id, "" for the glass's
	glass  bool
	begin  int64 // ms
	usedAt int64 // ms
	name   string
}

// inviteDrop is the one place an invite dies, so no path can leave its key behind. The invite
// key is the value a reveal is checked against; once the invite has spoken — paired, burned,
// expired, replaced — it is worth nothing, and less than nothing in RAM. Called locked.
func (s *Session) inviteDrop() {
	if s.invite == nil {
		return
	}
	for i := range s.invite.key {
		s.invite.key[i] = 0
	}
	s.invite = nil
}

// invitePrune is §2.3's three deaths before anyone asks: a live invite past 120 s, a used one
// past the 30 s its answer stays true, and a live or used invite whose minter is no longer in the
// paired list — an invite is worth exactly what the view behind it is worth. The glass's own has
// no minter, so no removal takes it. Called locked.
func (s *Session) invitePrune() {
	if s.invite == nil {
		return
	}
	now := s.kms()
	if s.invite.st == iLive && now-s.invite.begin > InviteTTL.Milliseconds() {
		s.inviteDrop()
		return
	}
	if s.invite.st == iUsed && now-s.invite.usedAt > int64(PairedKeepS)*1000 {
		s.inviteDrop()
		return
	}
	if !s.invite.glass && !s.hasCaller(s.invite.owner) {
		s.inviteDrop()
	}
}

// InviteMint is POST /api/v1/pair/invite: the caller's own nonce is the wrap's second ingredient,
// so a malformed one is a bad request before anything is looked at — keys' rule, for the same
// reason — and a key caller hears the class's no a second time here, whichever way it came. The
// body rule (§2.1: an object with nothing in it) is the door's, next to these two. A mint starts
// the 120 s and replaces whatever invite was live, whoever minted it.
func (s *Session) InviteMint(c *Caller, nonceHex string) (string, []byte, *Err) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := Hex(nonceHex, NonceHex); !ok {
		return "", nil, refuse("bad_request", 0, "")
	}
	if c == nil || c.Kind == "key" {
		return "", nil, refuse("forbidden", 0, "")
	}
	id, err := NewID()
	if err != nil { // a platform with no random source cannot promise a secret nobody has seen
		return "", nil, refuse("bad_request", 0, "")
	}
	key := make([]byte, 16)
	if _, err := rand.Read(key); err != nil {
		return "", nil, refuse("bad_request", 0, "")
	}
	s.invitePrune()
	s.inviteDrop()
	s.invite = &inviteState{st: iLive, id: id, key: key, owner: c.ID, begin: s.kms()}
	return id, Unwrap16(key, c.Secret, mustHex(id), []byte(nonceHex)), nil
}

// InviteWait is POST /api/v1/pair/invite/wait: this caller's own invite, by id and by owner.
// waiting while it is live, used with the name it paired for while that answer is true, and one
// 410 for everything else — unknown, another caller's, the glass's, cancelled, replaced, expired,
// burned. indistinguishable from the outside, which is how it should be.
func (s *Session) InviteWait(c *Caller, id string) (string, string, *Err) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if c == nil || c.Kind == "key" {
		return "", "", refuse("forbidden", 0, "")
	}
	if _, ok := Hex(id, IDHex); !ok {
		return "", "", refuse("bad_request", 0, "")
	}
	s.invitePrune()
	if s.invite == nil || s.invite.id != id || s.invite.owner != c.ID {
		return "", "", refuse("no_invite", 0, "")
	}
	if s.invite.st == iUsed {
		return "used", s.invite.name, nil
	}
	return "waiting", "", nil
}

// InviteCancel is POST /api/v1/pair/invite/cancel: only this caller's live invite, and only once.
// A used invite is not a thing to take back — the pairing it let happen happened — and every
// other id answers the same 410 wait does.
func (s *Session) InviteCancel(c *Caller, id string) *Err {
	s.mu.Lock()
	defer s.mu.Unlock()
	if c == nil || c.Kind == "key" {
		return refuse("forbidden", 0, "")
	}
	if _, ok := Hex(id, IDHex); !ok {
		return refuse("bad_request", 0, "")
	}
	s.invitePrune()
	if s.invite == nil || s.invite.st != iLive || s.invite.id != id || s.invite.owner != c.ID {
		return refuse("no_invite", 0, "")
	}
	s.inviteDrop()
	return nil
}

// InviteGlass is W3's own mint: the display's QR, replacing any invite there is, with no minter a
// caller could wait or cancel under. The 32 hex are for the glass and never cross the network —
// redeeming one needs a reveal and the proof, which is what the camera is for.
func (s *Session) InviteGlass() string {
	s.mu.Lock()
	defer s.mu.Unlock()
	key := make([]byte, 16)
	if _, err := rand.Read(key); err != nil {
		return "" // §2.3: false without an rng; the caller shows its own no
	}
	id, err := NewID()
	if err != nil {
		return ""
	}
	s.invitePrune()
	s.inviteDrop()
	s.invite = &inviteState{st: iLive, id: id, key: key, glass: true, begin: s.kms()}
	return hex.EncodeToString(key)
}

// InviteNoteTake is §3.2's one-line note: true once per invite pairing, with the caller's name.
// The fake's stdout is its stand-in; the glass has the real thing.
func (s *Session) InviteNoteTake() (string, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if !s.noteUp {
		return "", false
	}
	name := s.noteName
	s.noteUp, s.noteName = false, ""
	return name, true
}

// add is the one place a caller record is made, so no path can forget a field or skip the cap —
// the reason the C has one new_caller() too. The secret is copied, never borrowed: a pairing wipes
// its own the moment the record exists. It is called with the session's lock held.
func (s *Session) add(kind, ctype string, scopes uint8, name string, secret []byte) (*Caller, *Err) {
	if len(s.callers) >= MaxCallers {
		return nil, refuse("full", 0, "")
	}
	id, err := NewID()
	if err != nil {
		return nil, refuse("bad_request", 0, "")
	}
	sec := make([]byte, 32)
	if secret == nil {
		if _, err := rand.Read(sec); err != nil {
			return nil, refuse("bad_request", 0, "")
		}
	} else {
		if len(secret) != 32 {
			return nil, refuse("bad_request", 0, "")
		}
		copy(sec, secret)
	}
	c := &Caller{ID: id, Name: name, Kind: kind, Type: ctype, Scopes: scopes, Secret: sec,
		Created: s.now(), LastUse: 0}
	s.callers = append(s.callers, c)
	return c, nil
}

// Caller is one entry by id, or nil. The gate's step 6 answer for a caller id that is not in the
// list is unpaired, and this is where it finds out.
func (s *Session) Caller(id string) *Caller {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, c := range s.callers {
		if c.ID == id {
			return c
		}
	}
	return nil
}

// Remove is §9's other half: the list and the RAM at once, so the removed caller's very next
// request is 401 unpaired. A caller may remove itself, which is how a phone leaves.
func (s *Session) Remove(id string) *Err {
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := Hex(id, IDHex); !ok {
		return refuse("bad_request", 0, "")
	}
	for i, c := range s.callers {
		if c.ID == id {
			s.callers = append(s.callers[:i], s.callers[i+1:]...)
			s.pageWipeCaller(id) // page-auth §3.2: its pages go too
			// wm-design §2.3: and so does any invite it minted, live or used — a removed
			// person's view of the orb is no longer anybody's door.
			if s.invite != nil && !s.invite.glass && s.invite.owner == id {
				s.inviteDrop()
			}
			return nil
		}
	}
	return refuse("no_such_caller", 0, "")
}

// FactoryReset is §9's other end and §11's last row: the list is empty, the pairing is gone, the
// bucket is full again. What the firmware wipes from NVS the fake never wrote, so this is the
// whole of it.
func (s *Session) FactoryReset() {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.drop()
	s.resetDrop()                      // K2b §3.2: the card goes with the list
	s.inviteDrop()                     // wm-design §2.3: every invite with it, below the line
	s.noteUp, s.noteName = false, ""   // and the note it never took
	s.pages = [PageSessions]pageSess{} // page-auth §3.2: every open page with it
	for _, c := range s.callers {
		for i := range c.Secret {
			c.Secret[i] = 0
		}
	}
	s.callers = s.callers[:0]
	s.knob = KnobTokens
	s.knobNext = s.kms() + KnobRefillMs
}

// Keys is §5: a person mints a key, and the new secret leaves once, wrapped in the creator's own.
//
// The scope list is checked against the creator before it is checked against itself, and the order
// matters for the answer: a caller asking for a scope it does not itself hold gets bad_request,
// which is what the design says, and would get it for the wrong reason if a duplicate were caught
// first. §5's "each one the creator itself holds" is the rule that makes a minted key narrower than
// its maker and never wider — and since K2b §1 every person holds all five, so every person can
// mint an `apps` key.
func (s *Session) Keys(creator *Caller, nonceHex, name, ctype string, scopes []string) (id, typ string, scopeList []string, wrapped []byte, e *Err) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, ok := Hex(nonceHex, NonceHex); !ok { // the wrap's second ingredient
		return "", "", nil, nil, refuse("bad_request", 0, "")
	}
	if creator == nil || creator.Kind == "key" {
		return "", "", nil, nil, refuse("forbidden", 0, "")
	}
	if !NameOK(name) {
		return "", "", nil, nil, refuse("bad_request", 0, "")
	}
	if ctype != "signed" && ctype != "bearer" {
		return "", "", nil, nil, refuse("bad_request", 0, "")
	}
	if len(scopes) == 0 {
		return "", "", nil, nil, refuse("bad_request", 0, "")
	}
	got := uint8(0)
	for _, n := range scopes {
		bit, ok := ScopeOf[n]
		if !ok || got&bit != 0 { // unknown, or a duplicate
			return "", "", nil, nil, refuse("bad_request", 0, "")
		}
		if creator.Scopes&bit == 0 { // never more than the creator
			return "", "", nil, nil, refuse("bad_request", 0, "")
		}
		got |= bit
	}
	if ctype == "bearer" && got != ScopeControl { // §5: exactly ["control"]
		return "", "", nil, nil, refuse("bad_request", 0, "")
	}
	if len(s.callers) >= MaxCallers {
		return "", "", nil, nil, refuse("full", 0, "")
	}
	c, err := s.add("key", ctype, got, name, nil) // add() is the one writer, and holds no lock
	if err != nil {
		return "", "", nil, nil, err
	}
	// The id enters the hash as its 16 ASCII hex characters, not as 8 raw bytes: that is what the
	// fixture wraps and what a client that is not this package unwraps, and Wrap() is the one place
	// that does the encoding.
	wrapped = Wrap(c.Secret, creator.Secret, mustHex(c.ID), []byte(nonceHex))
	for _, n := range ScopeNames {
		if got&ScopeOf[n] != 0 {
			scopeList = append(scopeList, n)
		}
	}
	return c.ID, ctype, scopeList, wrapped, nil
}

// mustHex is the decode that cannot fail, on a string this package made.
func mustHex(s string) []byte {
	b, _ := hex.DecodeString(s)
	return b
}

// asString is the one read a JSON body's field gets: nothing but a string is a string.
func asString(v any) string {
	s, _ := v.(string)
	return s
}

// A Request is the gate's whole input, in the shape an http.Request can be flattened into. Body is
// the exact bytes and ContentLen is what the request declared, because §4's empty-body rule is about
// the two of them disagreeing: a signature over a body that was not sent must fail here rather than
// after something has been committed.
type Request struct {
	Method      string
	Target      string // path and query, exactly as sent
	Host        string // the Host header, verbatim
	Headers     http.Header
	Body        []byte
	ContentType string
	ContentLen  int64
	SetupBoot   bool // the hotspot is the only way in, so WIFI_SETUP's doors are open
	Debug       bool // CONFIG_ORB_DEBUG_HTTP: the three debug doors exist at all
	// Peer is the client's address as the page sessions keep it (IPv4 as ::ffff:a.b.c.d), and
	// PeerOK false when it could not be read: a page request then fails closed (page-auth §3.3).
	Peer   [16]byte
	PeerOK bool
}

// RequestOf flattens an http.Request for the gate, having read the body already. The reading is the
// caller's, and for a reason: the firmware hashes the body as the handler reads it, which a Go
// server with a buffered body cannot imitate — so this reads it whole, compares, and only then runs
// the route, which is the same guarantee in the other order.
func RequestOf(r *http.Request, body []byte, setupBoot, debug bool) *Request {
	t := r.RequestURI
	if t == "" {
		t = r.URL.Path
		if r.URL.RawQuery != "" {
			t += "?" + r.URL.RawQuery
		}
	}
	cl := r.ContentLength
	if cl < 0 {
		cl = 0
	}
	peer, peerOK := PeerOf(r.RemoteAddr)
	return &Request{Method: r.Method, Target: t, Host: r.Host, Headers: r.Header, Body: body,
		ContentType: r.Header.Get("Content-Type"), ContentLen: int64(cl),
		SetupBoot: setupBoot, Debug: debug, Peer: peer, PeerOK: peerOK}
}

// A Glass is what §7's two control routes need from the device the gate is bolted to: what is on the
// display, whether the knob is armed for it, whether a slug could be shown at all, and where to
// record the event that got through. internal/orbfake implements it.
type Glass interface {
	OnGlass() string                         // the app on the display, or "" for a page's
	Armed() bool                             // a press has given the knob to that app
	App(slug string) (exists, walkable bool) // §7: an installed app's row, and only that
	Show(slug string)                        // the display's problem now, recorded
	Knob(k KnobEvent)                        // one knob event, recorded
}

// A Verifier is §8's gate: the session's state, the names the orb answers to, and the glass the
// control routes talk to. One per orb.
type Verifier struct {
	S     *Session
	Glass Glass
	Hosts []string // the station IP, the hotspot IP and orb-xxxxxx.local, §8 step 1
	Port  int      // the port a ":port" suffix is allowed to name
	Debug bool     // the three debug doors
	// Hotspot is the setup hotspot's address while it is up and "" otherwise — the firmware's
	// ap_ip. It is one of the orb's own names, and (F16) where a setup boot's portal points.
	Hotspot string
	// Pages is orb_page_has for the open route (page-auth §3.1): 1 the slug has a page, 0 it has
	// none (404 no_page), -1 the card cannot say now (503 sd_busy). Nil answers 0: no page.
	Pages func(slug string) int
}

// NewVerifier makes the gate for one boot, with the boot id the caller generated.
func NewVerifier(boot string, hosts []string, port int) (*Verifier, error) {
	s, err := NewSession(boot)
	if err != nil {
		return nil, err
	}
	return &Verifier{S: s, Hosts: hosts, Port: port}, nil
}

// Boot is the id every signature names, which is what a caller syncs from status.
func (v *Verifier) Boot() string { return v.S.boot }

// HostOK is §8 step 1, the check a rebinding cannot get past. The rules are the ones the design
// writes down and the C implements: lower-case the header, one trailing dot and one ":<port>"
// suffix may come off, a second dot or a port that is not this one's is not ours to answer, and what
// is left must be the station IP, the hotspot IP or the mDNS name. CAPTIVE's probes skip the check
// because the whole point of them is a device that has not joined this network yet.
func (v *Verifier) HostOK(host string) bool {
	want, ok := hostName(host, v.Port)
	if !ok {
		return false
	}
	for _, mine := range append(v.Hosts, v.Hotspot) {
		if mine == "" {
			continue
		}
		if strings.EqualFold(want, mine) {
			return true
		}
	}
	return false
}

// hostName is the normalisation step 1 does before it compares: the name with its case, one
// trailing dot and one port suffix taken off.
func hostName(host string, port int) (string, bool) {
	if host == "" {
		return "", false
	}
	n := strings.ToLower(host)
	if strings.HasSuffix(n, ".") {
		n = n[:len(n)-1]
		if n == "" || strings.HasSuffix(n, ".") {
			return "", false
		}
	}
	i := strings.IndexByte(n, ':')
	if i < 0 {
		return n, true
	}
	digits := n[i+1:]
	if digits == "" || len(digits) > 5 || i == 0 {
		return "", false
	}
	v, err := strconv.Atoi(digits)
	if err != nil || v != port || strings.ContainsAny(digits, "-+ ") {
		return "", false
	}
	return n[:i], true
}

// The verdict of §8: the caller that got through, if any, the class the route is in, and the refusal
// that says no.
type Verdict struct {
	Caller *Caller
	Class  Class
	Err    *Err
	// Portal is set instead of Err when step 1a sends a setup boot's foreign-Host GET to the
	// hotspot's own page (F16): the answer is a 302 to this URL, and no handler runs.
	Portal string
	// Page is the admitted page-session row on ClassPage, -1 for none (and for every other
	// class): the C verdict's `page`.
	Page int
}

// PortalURL is the setup hotspot's own page, "http://<ip>/" with ":<port>" when it is not 80, or ""
// with no hotspot — the bytes orb_auth_portal_url writes.
func PortalURL(hotspot string, port int) string {
	if hotspot == "" || port <= 0 {
		return ""
	}
	if port == 80 {
		return "http://" + hotspot + "/"
	}
	return "http://" + hotspot + ":" + strconv.Itoa(port) + "/"
}

// Gate is §8's steps 1 through 12, in the order the design writes them, with the first failure the
// only answer. It returns the caller that passed — nil for an open door, which is not the same thing
// as a refusal — so a handler that needs to know who asked has it without looking it up twice.
func (v *Verifier) Gate(r *Request) Verdict {
	cls := ClassOf(r.Target, r.Method)
	knob := cls == ClassControl && pathOf(r.Target) == "/api/v1/control/knob"
	d := Verdict{Class: cls, Page: -1}

	// 1a. F16: during a setup boot with the hotspot up, a GET under a Host that is not ours (a
	// phone's sign-in browser, asking under the probe's own name) is sent to the hotspot's page
	// rather than refused. Only a GET, only a Host that was sent; nothing else changes.
	if r.SetupBoot && r.Method == http.MethodGet && cls != ClassCaptive && v.Hotspot != "" &&
		r.Host != "" && !v.HostOK(r.Host) {
		if u := PortalURL(v.Hotspot, v.Port); u != "" {
			d.Portal = u
			return d
		}
	}
	// 1. the host check, which a captive probe cannot possibly get right.
	if cls != ClassCaptive && !v.HostOK(r.Host) {
		d.Err = refuse("wrong_host", 0, "")
		return d
	}
	// 2. a request-target that is not a path is not ours to answer.
	if !strings.HasPrefix(r.Target, "/") {
		d.Err = refuse("bad_request", 0, "")
		return d
	}
	// 3. the open doors, and set-up's Wi-Fi while the hotspot is the only way in.
	if cls == ClassOpen || cls == ClassCaptive || cls == ClassPairing ||
		(cls == ClassWifiSetup && r.SetupBoot) {
		return d
	}
	// 3b. an app's page: a live page session and nothing else (page-auth §3.3). K2 headers on
	// this class are ignored, as they always were: no nonce is spent.
	if cls == ClassPage {
		v.S.pageGate(r, &d)
		return d
	}
	// 4. the doors the network does not answer at all. K2b §2: since the factory reset grew a
	// card, NEVER is just NEVER — every path left of the table gets the one 403.
	if cls == ClassNever {
		d.Err = refuse("forbidden", 0, "")
		return d
	}
	// 4b. a debug door that this build does not have is not a route at all.
	if cls == ClassDebug && !v.Debug {
		d.Err = refuse("forbidden", 0, "")
		return d
	}
	// 5. a bearer key: replayable by anyone who watches the LAN, so CONTROL and nothing else.
	// ParseBearer takes the whole header value, "Bearer " and all, because that is the string the
	// firmware's byte-compare works on (orb_auth.c:586).
	if auth := r.Headers.Get("Authorization"); strings.HasPrefix(auth, "Bearer ") {
		idHex, secret, ok := ParseBearer(auth)
		if !ok {
			d.Err = refuse("unpaired", 0, "")
			return d
		}
		c := v.S.Caller(idHex)
		if c == nil || c.Kind != "key" || c.Type != "bearer" ||
			subtle.ConstantTimeCompare(c.Secret, secret) != 1 {
			d.Err = refuse("unpaired", 0, "")
			return d
		}
		if cls != ClassControl {
			d.Err = refuse("forbidden", 0, "")
			return d
		}
		if err := v.knob(knob); err != nil {
			d.Err = err
			return d
		}
		d.Caller = c
		v.used(c)
		return d
	}
	// 6. who is signing: a stored caller, and never a bearer key.
	cid := r.Headers.Get(Names[0])
	if _, ok := Hex(cid, IDHex); !ok {
		d.Err = refuse("unpaired", 0, "")
		return d
	}
	c := v.S.Caller(cid)
	if c == nil || (c.Kind == "key" && c.Type == "bearer") {
		d.Err = refuse("unpaired", 0, "")
		return d
	}
	// 7. one boot only: the nonce store dies with the boot, so must the signature.
	boot := r.Headers.Get(Names[1])
	if b, ok := Hex(boot, BootHex); !ok || subtle.ConstantTimeCompare(b, mustHex(v.S.boot)) != 1 {
		d.Err = refuse("stale_boot", v.S.now(), v.S.boot)
		return d
	}
	// 8. the orb's own clock, whatever it says it is (§4's decision).
	t, err := timeField(r.Headers.Get(Names[2]))
	if err != nil {
		d.Err = refuse("stale_time", v.S.now(), v.S.boot)
		return d
	}
	now := v.S.now()
	if abs64(t-now) > WindowS {
		d.Err = refuse("stale_time", now, v.S.boot)
		return d
	}
	// 9. the three hex fields, the empty-body rule, and the HMAC over the canonical string.
	nonceH := r.Headers.Get(Names[3])
	bodyH := r.Headers.Get(Names[4])
	sigH := r.Headers.Get(Names[5])
	if _, ok := Hex(nonceH, NonceHex); !ok {
		d.Err = refuse("bad_signature", 0, "")
		return d
	}
	want, ok := Hex(bodyH, SigHex)
	if !ok {
		d.Err = refuse("bad_signature", 0, "")
		return d
	}
	sig, ok := Hex(sigH, SigHex)
	if !ok {
		d.Err = refuse("bad_signature", 0, "")
		return d
	}
	// §4's body integrity, in the other order from the firmware's: the signature covers the hash, the
	// hash covers the bytes, and both are here before the route runs. The device hashes as the handler
	// reads and fails the read; this reads whole, so a body that is not the one signed is answered
	// where the signature is — bad_signature, which is what a forged request's answer is.
	if r.ContentLen == 0 && !hmac.Equal(want, Sum()) {
		// A request that declares no body and names another hash signed a request that had one.
		d.Err = refuse("bad_signature", 0, "")
		return d
	}
	if !hmac.Equal(want, Sum(r.Body)) {
		d.Err = refuse("bad_signature", 0, "")
		return d
	}
	got := MAC(c.Secret, []byte(Canonical(r.Method, r.Target, bodyH, t, nonceH, boot,
		r.Headers.Get(Names[0]))))
	if subtle.ConstantTimeCompare(got, sig) != 1 {
		d.Err = refuse("bad_signature", 0, "")
		return d
	}
	// 10. may this caller do this thing (§6's rights).
	if !Allowed(c, cls) {
		d.Err = refuse("forbidden", 0, "")
		return d
	}
	// 10b. the knob's one global bucket, in front of everything it could cost (§7).
	if err := v.knob(knob); err != nil {
		d.Err = err
		return d
	}
	// 11. once, and only once.
	if err := v.S.take(c.ID, nonceH, t, now); err != nil {
		d.Err = err
		return d
	}
	// 12. the body is the handler's problem now, and the hash above is the guard on it.
	d.Caller = c
	v.used(c)
	return d
}

func (v *Verifier) knob(knob bool) *Err {
	if !knob {
		return nil
	}
	return v.S.knobTake()
}

// used is §8 step 12's last_use, which is what §9's list shows a person.
func (v *Verifier) used(c *Caller) {
	v.S.mu.Lock()
	defer v.S.mu.Unlock()
	c.LastUse = v.S.now() // §9 shows a person when their caller was last at the door
}

// take is the store's own name, kept off the exported surface so a caller cannot record a nonce
// without the signature that earned it.
func (s *Session) take(caller, nonce string, t, now int64) *Err {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.takeNonce(caller, nonce, t, now)
}

// pathOf is the target without its query, which is what the table matches on.
func pathOf(target string) string {
	if i := strings.IndexByte(target, '?'); i >= 0 {
		return target[:i]
	}
	return target
}

// timeField is §8 step 8's shape rule: 1 to 12 decimal digits, no sign, no space, no plus. A field
// that is not that is not a slightly-off time; it is a client that does not know the orb's clock, and
// the answer is the same stale_time the window gives.
func timeField(s string) (int64, error) {
	if len(s) < 1 || len(s) > 12 {
		return 0, fmt.Errorf("orbauth: X-Orb-Time is %d characters", len(s))
	}
	for i := 0; i < len(s); i++ {
		if s[i] < '0' || s[i] > '9' {
			return 0, fmt.Errorf("orbauth: X-Orb-Time is not digits")
		}
	}
	return strconv.ParseInt(s, 10, 64)
}

// An Answer is one route's reply: the status, the body in the order the design writes it, and any
// header the row names — which is §7's Retry-After on the 429, and nothing else.
type Answer struct {
	Status int
	Body   []byte
	Header map[string]string
}

// RefusalBody is §8's refusal shape: the sentence under `error` because that is the field the page
// already reads, the name under `code`, and on the two stale codes the orb's epoch and boot id, so a
// client can re-sync off the answer it has in hand rather than by going and asking again (§4).
func RefusalBody(e *Err) []byte {
	var b strings.Builder
	b.WriteString(`{"error":`)
	b.WriteString(quote(e.Say))
	b.WriteString(`,"code":`)
	b.WriteString(quote(e.Code))
	if e.Stale() {
		fmt.Fprintf(&b, `,"epoch":%d,"boot":%s`, e.Epoch, quote(e.Boot))
	}
	b.WriteByte('}')
	return []byte(b.String())
}

// jsonError is a refusal by name, at the status its row gives.
func jsonError(name string) Answer {
	e := refuse(name, 0, "")
	return Answer{Status: e.Status, Body: RefusalBody(e)}
}

// Respond runs one of the routes §3, §5, §7 and §9 own — the K2 doors, as opposed to a device's own
// — and says whether it was one of them at all. The gate has already run: the verdict carries the
// caller that got through, or none for an open door.
//
// The answers are written in the order the design writes them, which is the order the C's little
// string builder emits them in. A map and encoding/json would give the same object and a different
// string, and the third copy of this protocol is a diff a person reads.
func (v *Verifier) Respond(d Verdict, r *Request) (Answer, bool) {
	p := pathOf(r.Target)
	switch d.Class {
	case ClassPairing:
		return v.pair(p, r), true
	case ClassPairAdmin:
		return v.pairadmin(d.Caller, p, r), true
	case ClassControl:
		return v.control(d, p, r), true
	case ClassReset:
		return v.reset(d.Caller, p, r), true
	case ClassPageOpen:
		return v.pageOpen(d.Caller, r), true
	}
	return Answer{}, false
}

// bodyPre is §3's front door, in the order the routes want it: JSON or nothing, at most a control
// body's worth, and never empty. An empty body is not a body of no keys: the design's hostile case
// is a no-cors form post that sends a type and nothing else, and a route that parsed one would be a
// route that ran on a request nobody signed.
func bodyPre(r *Request) *Err {
	if !strings.Contains(strings.ToLower(r.ContentType), "application/json") {
		return refuse("json_only", 0, "")
	}
	if int64(len(r.Body)) > BodyMax || r.ContentLen > BodyMax {
		return refuse("too_large", 0, "")
	}
	if len(r.Body) == 0 {
		return refuse("bad_request", 0, "")
	}
	return nil
}

func (v *Verifier) pair(p string, r *Request) Answer {
	if e := bodyPre(r); e != nil {
		return Answer{Status: e.Status, Body: RefusalBody(e)}
	}
	switch p {
	case "/api/v1/pair/begin":
		f, e := ParseBody(r.Body, "name", "kind", "commit")
		if e != nil {
			return answerOf(e)
		}
		name, _ := f.Str("name")
		kind, _ := f.Str("kind")
		commit, _ := f.Str("commit")
		id, pub, ttl, e := v.S.PairBegin(name, kind, commit)
		if e != nil {
			return answerOf(e)
		}
		return Answer{Status: 200, Body: []byte(`{"pair":` + quote(id) + `,"orb_pub":` +
			quote(hex.EncodeToString(pub)) + `,"expires":` + strconv.Itoa(ttl) + `}`)}
	case "/api/v1/pair/reveal":
		// wm-design §2.2: one optional third key, and the two shapes a body may have are
		// exactly K2's and K2's-plus-proof — so the strict parse tries both, and a body that
		// is neither (an extra key, a duplicated one) is a bad request by either reading.
		f, e := ParseBody(r.Body, "pair", "pub")
		proof, hasProof := "", false
		if e != nil {
			f3, e3 := ParseBody(r.Body, "pair", "pub", "proof")
			if e3 != nil {
				return answerOf(e)
			}
			pv, ok := f3.Str("proof")
			if !ok {
				return answerOf(refuse("bad_request", 0, ""))
			}
			f, proof, hasProof = f3, pv, true
		}
		id, _ := f.Str("pair")
		pub, _ := f.Str("pub")
		if hasProof {
			cid, e := v.S.PairRevealInvite(id, pub, proof)
			if e != nil {
				return answerOf(e)
			}
			return Answer{Status: 200, Body: []byte(`{"state":"paired","id":` + quote(cid) + `}`)}
		}
		if e := v.S.PairReveal(id, pub); e != nil {
			return answerOf(e)
		}
		return Answer{Status: 200, Body: []byte(`{"state":"confirm"}`)}
	case "/api/v1/pair/wait":
		f, e := ParseBody(r.Body, "pair")
		if e != nil {
			return answerOf(e)
		}
		id, _ := f.Str("pair")
		state, cid, e := v.S.PairWait(id)
		if e != nil {
			return answerOf(e)
		}
		if state == "paired" {
			return Answer{Status: 200, Body: []byte(`{"state":"paired","id":` + quote(cid) + `}`)}
		}
		return Answer{Status: 200, Body: []byte(`{"state":"confirm"}`)}
	}
	return Answer{Status: 400, Body: RefusalBody(refuse("bad_request", 0, ""))}
}

// pairadmin is §9's list, §9's removal and §5's key, three routes that share only the class.
func (v *Verifier) pairadmin(you *Caller, p string, r *Request) Answer {
	switch p {
	case "/api/v1/paired":
		return Answer{Status: 200, Body: v.S.pairedJSON(you.ID)}
	case "/api/v1/paired/remove":
		if e := bodyPre(r); e != nil {
			return answerOf(e)
		}
		f, e := ParseBody(r.Body, "id")
		if e != nil {
			return answerOf(e)
		}
		id, _ := f.Str("id")
		if e := v.S.Remove(id); e != nil {
			return answerOf(e)
		}
		return Answer{Status: 200, Body: []byte(`{"removed":` + quote(id) + `}`)}
	case "/api/v1/keys":
		if e := bodyPre(r); e != nil {
			return answerOf(e)
		}
		f, e := ParseBody(r.Body, "name", "type", "scopes")
		if e != nil {
			return answerOf(e)
		}
		name, _ := f.Str("name")
		ctype, _ := f.Str("type")
		scopes, ok := f.Strs("scopes")
		if !ok {
			return answerOf(refuse("bad_request", 0, ""))
		}
		nonce := r.Headers.Get(Names[3])
		id, typ, list, wrapped, e := v.S.Keys(you, nonce, name, ctype, scopes)
		if e != nil {
			return answerOf(e)
		}
		var b strings.Builder
		b.WriteString(`{"id":`)
		b.WriteString(quote(id))
		b.WriteString(`,"type":`)
		b.WriteString(quote(typ))
		b.WriteString(`,"scopes":[`)
		for i, s := range list {
			if i > 0 {
				b.WriteByte(',')
			}
			b.WriteString(quote(s))
		}
		b.WriteString(`],"wrapped":`)
		b.WriteString(quote(hex.EncodeToString(wrapped)))
		b.WriteByte('}')
		return Answer{Status: 200, Body: []byte(b.String())}
	case "/api/v1/pair/invite":
		// wm-design §2.1: the door's own order — front door, nonce, the person wall the class
		// already said twice, the empty object — and the wrap echoed back the nonce it used.
		if e := bodyPre(r); e != nil {
			return answerOf(e)
		}
		nonce := r.Headers.Get(Names[3])
		if _, ok := Hex(nonce, NonceHex); !ok {
			return answerOf(refuse("bad_request", 0, ""))
		}
		if you == nil || you.Kind == "key" {
			return jsonError("forbidden")
		}
		if _, e := ParseBody(r.Body); e != nil { // an object with nothing in it, exactly
			return answerOf(e)
		}
		id, wrapped, e := v.S.InviteMint(you, nonce)
		if e != nil {
			return answerOf(e)
		}
		return Answer{Status: 200, Body: []byte(`{"id":` + quote(id) + `,"wrapped":` +
			quote(hex.EncodeToString(wrapped)) + `,"expires":` +
			strconv.Itoa(int(InviteTTL.Seconds())) + `}`),
			Header: map[string]string{Names[3]: nonce}}
	case "/api/v1/pair/invite/wait":
		if e := inviteIDBody(you, r); e != nil {
			return answerOf(e)
		}
		f, _ := ParseBody(r.Body, "id") // inviteIDBody parsed it already
		id, _ := f.Str("id")
		state, name, e := v.S.InviteWait(you, id)
		if e != nil {
			return answerOf(e)
		}
		if state == "used" {
			return Answer{Status: 200, Body: []byte(`{"state":"used","name":` + quote(name) + `}`)}
		}
		return Answer{Status: 200, Body: []byte(`{"state":"waiting"}`)}
	case "/api/v1/pair/invite/cancel":
		if e := inviteIDBody(you, r); e != nil {
			return answerOf(e)
		}
		f, _ := ParseBody(r.Body, "id")
		id, _ := f.Str("id")
		if e := v.S.InviteCancel(you, id); e != nil {
			return answerOf(e)
		}
		return Answer{Status: 200, Body: []byte(`{"state":"cancelled"}`)}
	}
	return answerOf(refuse("forbidden", 0, ""))
}

// inviteIDBody is the wait and cancel front door in §2.1's order: the door's rules, then the
// person wall the class already said, then the exact-key body and the id's shape. The Session
// methods check all of it again; this is the route's ordering, which is what the answers depend
// on when two rules would say different things.
func inviteIDBody(you *Caller, r *Request) *Err {
	if e := bodyPre(r); e != nil {
		return e
	}
	if you == nil || you.Kind == "key" {
		return refuse("forbidden", 0, "")
	}
	f, e := ParseBody(r.Body, "id")
	if e != nil {
		return e
	}
	id, ok := f.Str("id")
	if !ok {
		return refuse("bad_request", 0, "")
	}
	if _, ok := Hex(id, IDHex); !ok {
		return refuse("bad_request", 0, "")
	}
	return nil
}

// reset is K2b §3.1's three routes, in the C's own check order: the front door (415, 413, the
// empty-body 400) first, then the second wall against a key caller, then the exact-key body and
// the field's own shape. The query string is ignored: an old Orb Manager's `?confirm=ALL` is
// harmless next to a body that does not carry the word.
func (v *Verifier) reset(you *Caller, p string, r *Request) Answer {
	if e := bodyPre(r); e != nil {
		return answerOf(e)
	}
	if you == nil || you.Kind == "key" { // §3.1: a person asked, or this is the second wall
		return jsonError("forbidden")
	}
	switch p {
	case "/api/v1/factory":
		f, e := ParseBody(r.Body, "confirm")
		if e != nil {
			return answerOf(e)
		}
		confirm, ok := f.Str("confirm")
		if !ok || confirm != "ALL" { // the serial verb's word, exactly
			return answerOf(refuse("bad_request", 0, ""))
		}
		id, e := v.S.ResetRequest(you)
		if e != nil {
			return answerOf(e)
		}
		return Answer{Status: 200, Body: []byte(`{"state":"confirm","reset":` + quote(id) +
			`,"expires":` + strconv.Itoa(ResetTTLS) + `}`)}
	case "/api/v1/factory/wait":
		id, e := resetID(r)
		if e != nil {
			return answerOf(e)
		}
		state, e := v.S.ResetWait(you, id)
		if e != nil {
			return answerOf(e)
		}
		return Answer{Status: 200, Body: []byte(`{"state":` + quote(state) + `}`)}
	case "/api/v1/factory/cancel":
		id, e := resetID(r)
		if e != nil {
			return answerOf(e)
		}
		if e := v.S.ResetCancel(you, id); e != nil {
			return answerOf(e)
		}
		return Answer{Status: 200, Body: []byte(`{"state":"cancelled"}`)}
	}
	return answerOf(refuse("forbidden", 0, ""))
}

// resetID is the wait and cancel body: exactly one key, and the 16 lowercase hex of the id the
// request route gave back.
func resetID(r *Request) (string, *Err) {
	f, e := ParseBody(r.Body, "reset")
	if e != nil {
		return "", e
	}
	id, ok := f.Str("reset")
	if !ok {
		return "", refuse("bad_request", 0, "")
	}
	if _, ok := Hex(id, IDHex); !ok {
		return "", refuse("bad_request", 0, "")
	}
	return id, nil
}

// pairedJSON is §9's body, in the field order the design writes it and with the scopes back in their
// five names. A key's row carries its type and scopes; a person's carries neither, because neither
// means anything for a person.
func (s *Session) pairedJSON(you string) []byte {
	s.mu.Lock()
	defer s.mu.Unlock()
	var b strings.Builder
	fmt.Fprintf(&b, `{"max":%d,"you":%s,"callers":[`, MaxCallers, quote(you))
	for i, c := range s.callers {
		if i > 0 {
			b.WriteByte(',')
		}
		c.row(&b)
	}
	b.WriteByte(']')
	b.WriteByte('}')
	return []byte(b.String())
}

// row is one §9 entry.
func (c *Caller) row(b *strings.Builder) {
	b.WriteString(`{"id":`)
	b.WriteString(quote(c.ID))
	b.WriteString(`,"name":`)
	b.WriteString(quote(c.Name))
	b.WriteString(`,"kind":`)
	b.WriteString(quote(c.Kind))
	if c.Kind == "key" {
		b.WriteString(`,"type":`)
		b.WriteString(quote(c.Type))
		b.WriteString(`,"scopes":[`)
		first := true
		for _, n := range ScopeNames {
			if c.Scopes&ScopeOf[n] != 0 {
				if !first {
					b.WriteByte(',')
				}
				b.WriteString(quote(n))
				first = false
			}
		}
		b.WriteByte(']')
	}
	fmt.Fprintf(b, `,"created":%d,"last_use":%d}`, c.Created, c.LastUse)
}

// answerOf is an *Err as the Answer it is, with the one header the design asks a refusal to carry:
// §7's knob refusal says when to come back.
func answerOf(e *Err) Answer {
	a := Answer{Status: e.Status, Body: RefusalBody(e)}
	if e.Code == "slow_down" {
		a.Header = map[string]string{"Retry-After": "1"}
	}
	return a
}

// AnswerFor is answerOf for a device that has a refusal in hand and an http.ResponseWriter in the
// other: a gate verdict, or the answer to a route this package does not own.
func AnswerFor(e *Err) Answer { return answerOf(e) }

// A KnobEvent is §7's one body: exactly one of a turn, a press or a hold.
type KnobEvent struct {
	Turn  int
	Press bool
	Hold  bool
}

// String is the event as a test and a fake's log both want it: the sign on a turn, since +2 and -2
// are different gestures and the same word.
func (k KnobEvent) String() string {
	switch {
	case k.Press:
		return "press"
	case k.Hold:
		return "hold"
	}
	if k.Turn < 0 {
		return "turn " + strconv.Itoa(k.Turn)
	}
	return "turn +" + strconv.Itoa(k.Turn)
}

// ParseShow is §7's `show` body: one key, one slug, and the slug is the character set a manifest's id
// may hold, 1 to 31 of them. Which slugs exist is the device's question, not this parser's.
func ParseShow(r *Request) (string, *Err) {
	if e := bodyPre(r); e != nil {
		return "", e
	}
	f, e := ParseBody(r.Body, "slug")
	if e != nil {
		return "", e
	}
	slug, ok := f.Str("slug")
	if !ok || len(slug) < 1 || len(slug) > 31 {
		return "", refuse("bad_request", 0, "")
	}
	for i := 0; i < len(slug); i++ {
		c := slug[i]
		if !((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_') {
			return "", refuse("bad_request", 0, "")
		}
	}
	return slug, nil
}

// ParseKnob is §7's `knob` body: exactly one of the three keys, and a turn that is a whole number,
// not zero, and no farther than ten from it. The bound is what stops one signed request spinning the
// carousel to the end of the SD list; the shape test before it is also what rejects a fraction, an
// exponent and a string of digits, all of which are §11's bad_request row.
func ParseKnob(r *Request) (KnobEvent, *Err) {
	var k KnobEvent
	if e := bodyPre(r); e != nil {
		return k, e
	}
	if f, e := ParseBody(r.Body, "turn"); e == nil {
		n, ok := f.Int("turn")
		if !ok || n == 0 || n > int64(TurnBounds) || n < -int64(TurnBounds) {
			return k, refuse("bad_request", 0, "")
		}
		k.Turn = int(n)
		return k, nil
	}
	if f, e := ParseBody(r.Body, "press"); e == nil {
		if !f.IsTrue("press") {
			return k, refuse("bad_request", 0, "") // only `true` presses
		}
		k.Press = true
		return k, nil
	}
	if f, e := ParseBody(r.Body, "hold"); e == nil {
		if !f.IsTrue("hold") {
			return k, refuse("bad_request", 0, "")
		}
		k.Hold = true
		return k, nil
	}
	return k, refuse("bad_request", 0, "") // two keys, or none of the three
}

// control is §7's two routes, in the order the design lists their refusals and with one difference it
// names: a pairing on the glass outranks everything, because §3 says the pairing card is forced over
// any page, and a synthetic event that got past it would be a way to pair without looking.
func (v *Verifier) control(d Verdict, p string, r *Request) Answer {
	switch p {
	case "/api/v1/control/show":
		slug, e := ParseShow(r)
		if e != nil {
			return answerOf(e)
		}
		if code, _, ok := v.S.PairOnGlass(); ok {
			_ = code
			return jsonError("pairing_on_glass")
		}
		if _, _, _, ok := v.S.ResetOnGlass(); ok { // K2b §3.5: either card shuts this door
			return jsonError("reset_on_glass")
		}
		if _, _, ok := v.S.ConfirmOnGlass(); ok { // ki-1 contract 11: as does K1's confirm card
			return jsonError("confirm_on_glass")
		}
		if v.Glass == nil {
			return jsonError("no_such_app")
		}
		exists, walkable := v.Glass.App(slug)
		if !exists {
			return jsonError("no_such_app")
		}
		if !walkable {
			return jsonError("not_walkable")
		}
		v.Glass.Show(slug)
		return Answer{Status: 200, Body: []byte(`{"state":"accepted","slug":` + quote(slug) + `}`)}
	case "/api/v1/control/knob":
		k, e := ParseKnob(r)
		if e != nil {
			return answerOf(e)
		}
		if _, _, ok := v.S.PairOnGlass(); ok {
			return jsonError("pairing_on_glass")
		}
		if _, _, _, ok := v.S.ResetOnGlass(); ok { // K2b §3.5: the card owns the dial
			return jsonError("reset_on_glass")
		}
		if _, _, ok := v.S.ConfirmOnGlass(); ok { // ki-1 contract 11: the confirm card owns it too
			return jsonError("confirm_on_glass")
		}
		if v.Glass == nil {
			return jsonError("not_app_on_glass")
		}
		on := v.Glass.OnGlass()
		if exists, walkable := v.Glass.App(on); on == "" || !exists || !walkable {
			return jsonError("not_app_on_glass")
		}
		if k.Turn != 0 && !v.Glass.Armed() {
			return jsonError("not_armed")
		}
		v.Glass.Knob(k)
		return Answer{Status: 200, Body: []byte(`{"state":"accepted"}`)}
	}
	return answerOf(refuse("forbidden", 0, ""))
}

// The five things an orb's own code asks the gate about, in the words the device already uses for
// them. internal/orbfake's exported methods are these, and nothing more: pairing on the glass, the
// knob, the list, and the reset that empties it.

// PairOnGlass is what §3 step 3 says is on the display: the six digits, the name they are for, and
// whether there is anything to compare at all.
func (v *Verifier) PairOnGlass() (string, string, bool) { return v.S.PairOnGlass() }

// LastPairing is the code and name the glass last showed, kept after the pairing is gone so a flag
// that prints what it pressed, and a test of one run, can both say what a person was asked.
func (v *Verifier) LastPairing() (string, string, bool) { return v.S.LastPairing() }

// PairKnob is §3 step 3's physical knob: a press pairs, a turn or a long press cancels.
func (v *Verifier) PairKnob(press bool) *Err { return v.S.PairKnob(press) }

// ResetOnGlass is K2b §3.3's question: the requester's name and kind, whether the card says
// confirm or resetting, and whether there is a card at all.
func (v *Verifier) ResetOnGlass() (name, kind, state string, ok bool) { return v.S.ResetOnGlass() }

// ConfirmOnGlass gives the holder of a K1 confirm card the same look the reset card's holder gets,
// and it is what orbfake's OTA route reads to decide a refusal from a hold.
func (v *Verifier) ConfirmOnGlass() (title, body string, ok bool) { return v.S.ConfirmOnGlass() }

// ResetKnob is K2b §3.2's physical knob: true exactly once, for the press that confirmed.
func (v *Verifier) ResetKnob(press bool) bool { return v.S.ResetKnob(press) }

// Paired is §9's list, in the order it was made.
func (v *Verifier) Paired() []PairedCaller { return v.S.Paired() }

// FactoryReset is §11's last row: the list empty, the pairing gone, the bucket full again.
func (v *Verifier) FactoryReset() { v.S.FactoryReset() }

// PairCancel is a turn on the orb's own control surface ending a pairing that is waiting — the fake's
// `-knob` path and a device's own screen both arrive here, and §3's cancel is the same event either
// way. A pairing that is not waiting any more is not an error, which is what §3's 410 is for.
func (v *Verifier) PairCancel() *Err { return v.S.PairKnob(false) }

// A SavedCaller is one §2 row with its secret: the only shape that survives a reboot, since §4's
// boot id changes every boot and the pairings must not. A device that keeps its list on disk writes
// these rows and reads them back; the replay store and the pairing in flight are RAM's and do not
// appear here at all.
type SavedCaller struct {
	ID      string `json:"id"`
	Name    string `json:"name"`
	Kind    string `json:"kind"`
	Type    string `json:"type,omitempty"`
	Scopes  uint8  `json:"scopes"`
	Secret  []byte `json:"secret"`
	Created int64  `json:"created"`
	LastUse int64  `json:"last_use"`
}

// Save is the list in order, secrets included, for the caller that stores it. §9's list is the same
// rows with the secret left out; this is the row the orb itself needs.
func (s *Session) Save() []SavedCaller {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := make([]SavedCaller, 0, len(s.callers))
	for _, c := range s.callers {
		out = append(out, SavedCaller{ID: c.ID, Name: c.Name, Kind: c.Kind, Type: c.Type,
			Scopes: c.Scopes, Secret: append([]byte(nil), c.Secret...),
			Created: c.Created, LastUse: c.LastUse})
	}
	return out
}

// Restore puts a stored list back, in the order it was stored, and keeps at most MaxCallers of it:
// a file that names more callers than an orb has room for gets the same `full` answer a ninth
// pairing would, and rows that are not rows — a short id, a secret that is not 32 bytes, a kind the
// protocol does not name — are dropped rather than half-trusted.
func (s *Session) Restore(cs []SavedCaller) int {
	s.mu.Lock()
	defer s.mu.Unlock()
	n := 0
	for _, c := range cs {
		if len(s.callers) >= MaxCallers {
			break
		}
		if _, ok := Hex(c.ID, IDHex); !ok || len(c.Secret) != 32 {
			continue
		}
		known := false
		for _, k := range Kinds {
			if k == c.Kind {
				known = true
			}
		}
		if !known || (c.Kind == "key" && !validKey(c.Type, c.Scopes)) {
			continue
		}
		s.callers = append(s.callers, &Caller{ID: c.ID, Name: c.Name, Kind: c.Kind, Type: c.Type,
			Scopes: c.Scopes, Secret: append([]byte(nil), c.Secret...),
			Created: c.Created, LastUse: c.LastUse})
		n++
	}
	return n
}

// validKey is a stored key row that can be honoured: one of the two types, and at least one scope
// (a key that may do nothing is a row nobody could mint).
func validKey(ctype string, scopes uint8) bool {
	for _, t := range KeyTypes {
		if t == ctype {
			return scopes != 0
		}
	}
	return false
}

// Refuse is §8's table row as an *Err, for a device that must answer one of the gate's own refusals
// without going through the gate: an orb whose body read failed is §8 step 11's 413, and a double that
// invented its own sentence for it would be teaching clients a word the firmware never says.
func Refuse(name string) *Err { return refuse(name, 0, "") }

// KnownPath says whether the table names this path at all, whatever method it names it with. The
// distinction is the firmware's and not the gate's: httpd has no handler for a path its uri table does
// not register, so that request never reaches h_gate and the 404 is older than the signature check. A
// path the table does name, served by a method it does not name, is the gate's business and gets §8
// step 4's 403.
func KnownPath(path string) bool {
	for _, r := range Routes {
		if r.Path == path {
			return true
		}
	}
	return false
}
