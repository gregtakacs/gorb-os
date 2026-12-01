package orbauth

import (
	"context"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"runtime"
	"strconv"
	"strings"
	"testing"
)

// vectorsPath is the one vector file the design names, the file apps/sdk/orbauth.py writes and the
// C, the page's JS, this Go and the fake all read. It is four directories up because the fixtures
// belong to the repo and not to a Go module: tools/orb-manager/internal/orbauth to tests/fixtures.
const vectorsPath = "../../../../tests/fixtures/k2-auth-vectors.json"

type vectors struct {
	SHA256 []struct {
		Msg string `json:"msg"`
		Out string `json:"out"`
	} `json:"sha256"`
	HMAC []struct {
		Key string `json:"key"`
		Msg string `json:"msg"`
		Out string `json:"out"`
	} `json:"hmac"`
	X25519 []struct {
		Scalar string `json:"scalar"`
		U      string `json:"u"`
		Out    string `json:"out"`
	} `json:"x25519"`
	Pairing struct {
		SKCaller string `json:"sk_caller"`
		SKOrb    string `json:"sk_orb"`
		PKCaller string `json:"pk_caller"`
		PKOrb    string `json:"pk_orb"`
		Commit   string `json:"commit"`
		Shared   string `json:"shared"`
		Secret   string `json:"secret"`
		Code     string `json:"code"`
	} `json:"pairing"`
	Sign struct {
		Method    string `json:"method"`
		Target    string `json:"target"`
		Body      string `json:"body"`
		BodySHA   string `json:"body_sha"`
		Time      int64  `json:"time"`
		Nonce     string `json:"nonce"`
		Boot      string `json:"boot"`
		Caller    string `json:"caller"`
		Secret    string `json:"secret"`
		Canonical string `json:"canonical"`
		Sig       string `json:"sig"`
	} `json:"sign"`
	Wrap struct {
		CreatorSecret string `json:"creator_secret"`
		KeyID         string `json:"key_id"`
		Nonce         string `json:"nonce"`
		KeySecret     string `json:"key_secret"`
		Wrapped       string `json:"wrapped"`
	} `json:"wrap"`
	Bearer struct {
		KeyID  string `json:"key_id"`
		Secret string `json:"secret"`
		Header string `json:"header"`
	} `json:"bearer"`
}

// loadVectors reads the fixture file. A missing file is a failure, not a skip: the vectors are the
// contract, and a test suite that passes when the contract cannot be read proves nothing.
func loadVectors(t *testing.T) *vectors {
	t.Helper()
	raw, err := os.ReadFile(vectorsPath)
	if err != nil {
		t.Fatalf("read %s: %v", vectorsPath, err)
	}
	v := new(vectors)
	if err := json.Unmarshal(raw, v); err != nil {
		t.Fatalf("parse %s: %v", vectorsPath, err)
	}
	if len(v.SHA256) == 0 || len(v.HMAC) == 0 || len(v.X25519) == 0 {
		t.Fatalf("%s has no primitive vectors in it", vectorsPath)
	}
	return v
}

func unhex(t *testing.T, s string) []byte {
	t.Helper()
	b, err := hex.DecodeString(s)
	if err != nil {
		t.Fatalf("%q is not hex: %v", s, err)
	}
	return b
}

// TestVectors is every answer in the one vector file, reproduced by this package's own code. It is
// the case that says the Go side is the Python side: the pairing's six digits, the canonical string,
// the wrap, the bearer line, and the primitives underneath all of them.
func TestVectors(t *testing.T) {
	v := loadVectors(t)

	for i, c := range v.SHA256 {
		if got := hex.EncodeToString(Sum(unhex(t, c.Msg))); got != c.Out {
			t.Errorf("sha256[%d]: got %s, want %s", i, got, c.Out)
		}
	}
	for i, c := range v.HMAC {
		if got := hex.EncodeToString(MAC(unhex(t, c.Key), unhex(t, c.Msg))); got != c.Out {
			t.Errorf("hmac[%d]: got %s, want %s", i, got, c.Out)
		}
	}
	for i, c := range v.X25519 {
		got, err := Shared(unhex(t, c.Scalar), unhex(t, c.U))
		if err != nil {
			t.Errorf("x25519[%d]: %v", i, err)
			continue
		}
		if hex.EncodeToString(got) != c.Out {
			t.Errorf("x25519[%d]: got %s, want %s", i, hex.EncodeToString(got), c.Out)
		}
	}

	p := v.Pairing
	if sk, err := KeyPairFromPrivate(unhex(t, p.SKCaller)); err != nil || hex.EncodeToString(sk.Public) != p.PKCaller {
		t.Errorf("pairing: pk_caller from its sk: got %x, want %s", sk.Public, p.PKCaller)
	}
	if sk, err := KeyPairFromPrivate(unhex(t, p.SKOrb)); err != nil || hex.EncodeToString(sk.Public) != p.PKOrb {
		t.Errorf("pairing: pk_orb from its sk: got %x, want %s", sk.Public, p.PKOrb)
	}
	if got := CommitHex(unhex(t, p.PKCaller)); got != p.Commit {
		t.Errorf("commit: got %s, want %s", got, p.Commit)
	}
	shared, err := Shared(unhex(t, p.SKOrb), unhex(t, p.PKCaller))
	if err != nil {
		t.Fatalf("pairing shared: %v", err)
	}
	if hex.EncodeToString(shared) != p.Shared {
		t.Errorf("shared: got %x, want %s", shared, p.Shared)
	}
	if got := hex.EncodeToString(Secret(shared, unhex(t, p.PKCaller), unhex(t, p.PKOrb))); got != p.Secret {
		t.Errorf("secret: got %s, want %s", got, p.Secret)
	}
	if got := Code(unhex(t, p.PKCaller), unhex(t, p.PKOrb)); got != p.Code {
		t.Errorf("code: got %s, want %s", got, p.Code)
	}

	s := v.Sign
	if got := Canonical(s.Method, s.Target, s.BodySHA, s.Time, s.Nonce, s.Boot, s.Caller); got != s.Canonical {
		t.Errorf("canonical:\n got %q\nwant %q", got, s.Canonical)
	}
	h := Sign(unhex(t, s.Secret), s.Method, s.Target, unhex(t, s.Body), s.Time, s.Nonce, s.Boot, s.Caller)
	if h.Body != s.BodySHA {
		t.Errorf("sign: body hash %s, want %s", h.Body, s.BodySHA)
	}
	if h.Sig != s.Sig {
		t.Errorf("sign: %s, want %s", h.Sig, s.Sig)
	}
	if h.Nonce != s.Nonce || h.Boot != s.Boot || h.Caller != s.Caller || h.Time != s.Time {
		t.Errorf("sign: the headers are the values that were signed: %+v", h)
	}

	w := v.Wrap
	creator, keySecret := unhex(t, w.CreatorSecret), unhex(t, w.KeySecret)
	id, _ := Hex(w.KeyID, IDHex)
	nonce := []byte(w.Nonce)
	if got := hex.EncodeToString(Wrap(keySecret, creator, id, nonce)); got != w.Wrapped {
		t.Errorf("wrap: got %s, want %s", got, w.Wrapped)
	}
	if got := hex.EncodeToString(Unwrap(unhex(t, w.Wrapped), creator, id, nonce)); got != w.KeySecret {
		t.Errorf("unwrap: got %s, want %s", got, w.KeySecret)
	}

	if got := BearerHeader(v.Bearer.KeyID, unhex(t, v.Bearer.Secret)); got != v.Bearer.Header {
		t.Errorf("bearer: got %q, want %q", got, v.Bearer.Header)
	}
	idHex, secret, ok := ParseBearer(v.Bearer.Header)
	if !ok || idHex != v.Bearer.KeyID || hex.EncodeToString(secret) != v.Bearer.Secret {
		t.Errorf("ParseBearer(%q) = %q, %x, %v", v.Bearer.Header, idHex, secret, ok)
	}
}

// testBoot is a boot id, and testHost the name the fake in these tests answers to.
const (
	testBoot = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"
	testHost = "127.0.0.1"
	testPort = 8080
)

// newTestVerifier makes an orb whose clock the test turns by hand.
func newTestVerifier(t *testing.T, at int64) (*Verifier, *int64) {
	t.Helper()
	v, err := NewVerifier(testBoot, []string{testHost, "10.42.0.33", "orb-abcdef.local"}, testPort)
	if err != nil {
		t.Fatalf("NewVerifier: %v", err)
	}
	now := at
	v.S.SetClock(func() int64 { return now })
	return v, &now
}

// pairCaller runs §3 over the session's own API and returns the caller record the press left behind,
// the way a paired phone has one. The press comes from PairKnob(true), which is the physical knob.
func pairCaller(t *testing.T, v *Verifier, name, kind string, secret []byte) *Caller {
	t.Helper()
	pk, err := NewKeyPair()
	if err != nil {
		t.Fatalf("NewKeyPair: %v", err)
	}
	id, orbPub, _, e := v.S.PairBegin(name, kind, CommitHex(pk.Public))
	if e != nil {
		t.Fatalf("PairBegin: %v", e)
	}
	if e := v.S.PairReveal(id, hex.EncodeToString(pk.Public)); e != nil {
		t.Fatalf("PairReveal: %v", e)
	}
	if e := v.S.PairKnob(true); e != nil {
		t.Fatalf("PairKnob: %v", e)
	}
	state, cid, e := v.S.PairWait(id)
	if e != nil || state != "paired" {
		t.Fatalf("PairWait = %q, %q, %v", state, cid, e)
	}
	c := v.S.Caller(cid)
	if c == nil {
		t.Fatalf("the press left no caller behind with id %s", cid)
	}
	if got := hex.EncodeToString(Secret(mustShared(t, pk.Private, orbPub), pk.Public, orbPub)); got != hex.EncodeToString(c.Secret) {
		t.Errorf("the caller's secret is not what the key agreement derives: %s", got)
	}
	if len(secret) == 32 { // the test's own secret, for a signature it can compute
		copy(c.Secret, secret)
	}
	v.S.drop() // the press is over: 30 s on, the pairing is forgotten, §3 step 4
	return c
}

func mustShared(t *testing.T, sk, pk []byte) []byte {
	t.Helper()
	s, err := Shared(sk, pk)
	if err != nil {
		t.Fatalf("Shared: %v", err)
	}
	return s
}

// signed is the request a well-behaved caller sends: the six headers, the body's hash, and the orb's
// own clock and boot id in it.
func signed(v *Verifier, c *Caller, method, target string, body []byte) *Request {
	nonce, err := NewNonce()
	if err != nil {
		panic(err)
	}
	return signedAt(v, c, method, target, body, v.S.now(), nonce)
}

func signedAt(v *Verifier, c *Caller, method, target string, body []byte, at int64, nonce string) *Request {
	h := Sign(c.Secret, method, target, body, at, nonce, v.Boot(), c.ID)
	req := &http.Request{Method: method, Header: http.Header{}, Host: testHost + ":" + strconv.Itoa(testPort),
		RequestURI: target}
	for k, val := range h.Map() {
		req.Header.Set(k, val)
	}
	if len(body) > 0 {
		req.Header.Set("Content-Type", "application/json")
	}
	return &Request{Method: method, Target: target, Host: req.Host, Headers: req.Header, Body: body,
		ContentType: req.Header.Get("Content-Type"), ContentLen: int64(len(body))}
}

// TestGateRoundTrip is the signed path end to end, and the four hostile cases §11 names for it: a
// replay, a clock 301 s off, another boot, and one byte of a good signature flipped.
func TestGateRoundTrip(t *testing.T) {
	v, _ := newTestVerifier(t, 1763450000)
	c := pairCaller(t, v, "phone", "phone", unhex(t, "22da99c9f7ef0469ed7b66b880d064a37dee994839ee2a6d54b387e8c318f7c4"))
	body := []byte(`{"tz":"UTC"}`)

	if d := v.Gate(signed(v, c, http.MethodPost, "/api/v1/config", body)); d.Err != nil {
		t.Fatalf("a good signature: %v", d.Err)
	} else if d.Caller != c || d.Class != ClassSettings {
		t.Errorf("verdict = %+v", d)
	}

	// §4: a nonce is good once, and the second time the answer says which.
	nonce, _ := NewNonce()
	good := signedAt(v, c, http.MethodPost, "/api/v1/config", body, 1763450000, nonce)
	if d := v.Gate(good); d.Err != nil {
		t.Fatalf("first use of a fresh nonce: %v", d.Err)
	}
	if d := v.Gate(good); d.Err == nil || d.Err.Code != "replayed" || d.Err.Status != 401 {
		t.Errorf("replay: %+v, want 401 replayed", d.Err)
	}

	// §4's window, from both ends, and the answer carries what a client re-syncs from.
	for _, off := range []int64{WindowS + 1, -(WindowS + 1)} {
		d := v.Gate(signed(v, c, http.MethodGet, "/api/v1/apps", nil))
		if d.Err != nil {
			t.Fatalf("a plain GET: %v", d.Err)
		}
		r := signedAt(v, c, http.MethodGet, "/api/v1/apps", nil, 1763450000+off, freshNonce(t))
		d = v.Gate(r)
		if d.Err == nil || d.Err.Code != "stale_time" {
			t.Fatalf("%+ds: %+v, want stale_time", off, d.Err)
		}
		if d.Err.Epoch != 1763450000 || d.Err.Boot != testBoot {
			t.Errorf("stale_time without the orb's epoch and boot: %+v", d.Err)
		}
		if !d.Err.Stale() {
			t.Errorf("stale_time must read as the recoverable pair it is")
		}
	}
	// The edge of the window is inside it, which is what "more than 300 s off" means.
	if d := v.Gate(signedAt(v, c, http.MethodGet, "/api/v1/apps", nil, 1763450000+WindowS, freshNonce(t))); d.Err != nil {
		t.Errorf("exactly 300 s off: %v", d.Err)
	}

	// §8 step 7: the same signature under another boot, which is a reboot.
	other := *c
	rogue := signed(v, c, http.MethodGet, "/api/v1/apps", nil)
	rogue.Headers.Set("X-Orb-Boot", "00112233445566778899aabbccddeeff")
	if d := v.Gate(rogue); d.Err == nil || d.Err.Code != "stale_boot" {
		t.Errorf("another boot: %+v, want stale_boot", d.Err)
	}
	_ = other

	// §11's bad signature, three ways: one byte of the signature flipped, another secret, and a body
	// swapped after signing.
	flip := signed(v, c, http.MethodPost, "/api/v1/config", body)
	sig := flip.Headers.Get("X-Orb-Sig")
	flip.Headers.Set("X-Orb-Sig", flipByte(sig))
	if d := v.Gate(flip); d.Err == nil || d.Err.Code != "bad_signature" {
		t.Errorf("one byte flipped: %+v, want bad_signature", d.Err)
	}
	swapped := signed(v, c, http.MethodPost, "/api/v1/config", body)
	swapped.Body = []byte(`{"tz":"UTC"` + `,"x":1}`)
	swapped.ContentLen = int64(len(swapped.Body))
	if d := v.Gate(swapped); d.Err == nil || d.Err.Code != "bad_signature" {
		t.Errorf("body swapped after signing: %+v, want bad_signature", d.Err)
	}
	wrong := signed(v, c, http.MethodPost, "/api/v1/config", body)
	wrong.Headers.Set("X-Orb-Caller", strings.Repeat("0", IDHex))
	if d := v.Gate(wrong); d.Err == nil || d.Err.Code != "unpaired" {
		t.Errorf("another caller id: %+v, want unpaired", d.Err)
	}

	// §4's empty-body rule: a request that declares nothing and names another hash signed something
	// else, and the gate must not read a body to find out.
	declare := signed(v, c, http.MethodPost, "/api/v1/config", body)
	declare.ContentLen = 0
	if d := v.Gate(declare); d.Err == nil || d.Err.Code != "bad_signature" {
		t.Errorf("Content-Length 0 with a named hash: %+v, want bad_signature", d.Err)
	}
}

// flipByte changes the last nibble of a hex string, which is one bit of the signature and nothing
// else: the canonical it signs is still the request's own.
func flipByte(hex string) string {
	b := []byte(hex)
	last := b[len(b)-1]
	if last >= 'a' {
		b[len(b)-1] = last - 1
	} else {
		b[len(b)-1] = last + 1
	}
	return string(b)
}

// freshNonce is NewNonce with the test's failure in it, so a case reads as one expression.
func freshNonce(t *testing.T) string {
	t.Helper()
	s, err := NewNonce()
	if err != nil {
		t.Fatalf("NewNonce: %v", err)
	}
	return s
}

// TestPairing is §3's conversation in the order the design writes it, including the three ways a
// pairing ends without a press and the one way it ends with one.
func TestPairing(t *testing.T) {
	v, now := newTestVerifier(t, 1763450000)
	pk, err := NewKeyPair()
	if err != nil {
		t.Fatal(err)
	}
	commit := CommitHex(pk.Public)

	// A name the design disallows, and a kind that does not pair, are both bad_request: nothing is
	// waiting on the glass afterwards.
	if _, _, _, e := v.S.PairBegin("", "phone", commit); e == nil || e.Code != "bad_request" {
		t.Errorf("an empty name: %+v", e)
	}
	if _, _, _, e := v.S.PairBegin("ok", "key", commit); e == nil || e.Code != "bad_request" {
		t.Errorf("a key does not pair: %+v", e)
	}
	if _, _, _, e := v.S.PairBegin("ok", "phone", "zz"); e == nil || e.Code != "bad_request" {
		t.Errorf("a commitment that is not hex: %+v", e)
	}

	id, orbPub, ttl, e := v.S.PairBegin("Phone", "phone", commit)
	if e != nil {
		t.Fatalf("PairBegin: %v", e)
	}
	if ttl != PairTTLS {
		t.Errorf("expires = %d, want %d", ttl, PairTTLS)
	}
	if _, ok := Hex(id, IDHex); !ok {
		t.Errorf("pairing id %q", id)
	}
	// The reveal's other half is the key; until then there is nothing to confirm and no code.
	if _, _, ok := v.S.PairOnGlass(); ok {
		t.Errorf("the glass lit before the reveal")
	}
	if _, _, e := v.S.PairWait(id); e == nil || e.Code != "no_pairing" {
		t.Errorf("wait before the reveal: %+v, want no_pairing", e)
	}
	// A second pairing while one waits.
	if _, _, _, e := v.S.PairBegin("Other", "manager", commit); e == nil || e.Code != "pairing_busy" {
		t.Errorf("a second pairing: %+v, want pairing_busy", e)
	}
	// The commitment is what makes 6 digits enough: the wrong key is refused and the pairing is
	// dropped, so the same commitment cannot be tried again.
	other, _ := NewKeyPair()
	if e := v.S.PairReveal(id, hex.EncodeToString(other.Public)); e == nil || e.Code != "bad_commit" {
		t.Fatalf("a key that is not the one committed: %+v", e)
	}
	id, _, _, e = v.S.PairBegin("Phone", "phone", commit)
	if e != nil {
		t.Fatalf("the orb must be ready again after a bad_commit: %v", e)
	}
	if e := v.S.PairReveal(id, hex.EncodeToString(pk.Public)); e != nil {
		t.Fatalf("a pairing begun after a bad_commit: %v", e)
	}
	// A turn on the glass while the code is up cancels the pairing (§3 step 3), quietly: the
	// caller's own poll is what reports it, and it reports no_pairing.
	if err := v.S.PairKnob(false); err != nil {
		t.Fatalf("PairKnob(false): %v; want a quiet cancel", err)
	}
	if _, _, e := v.S.PairWait(id); e == nil || e.Code != "no_pairing" {
		t.Errorf("a poll after the cancel: %+v, want no_pairing", e)
	}
	if _, _, _, e := v.S.PairBegin("Soon", "phone", commit); e == nil || e.Code != "pairing_busy" {
		t.Errorf("a begin inside the answer window: %+v, want pairing_busy", e)
	}
	// The answer lives for PairedKeepS, and after that the orb is ready for the next pairing.
	*now += PairedKeepS + 1
	if sid, _, _, e := v.S.PairBegin("Soon", "phone", commit); e != nil {
		t.Fatalf("a begin after the answer window: %v", e)
	} else if e := v.S.PairReveal(sid, hex.EncodeToString(pk.Public)); e != nil {
		t.Fatalf("the reveal of that pairing: %v", e)
	} else if err := v.S.PairKnob(false); err != nil {
		t.Fatalf("PairKnob(false): %v", err)
	}
	*now += PairedKeepS + 1

	// A low-order key gives the all-zero shared secret, which §1 refuses and §3 drops the pairing
	// over. Go's X25519 hands that answer back as an answer, so the check is this package's.
	zeros := strings.Repeat("0", IDHex*4)
	id, _, _, e = v.S.PairBegin("Low", "phone", CommitHex(unhex(t, zeros)))
	if e != nil {
		t.Fatalf("a begin that commits to a low-order key: %v", e)
	}
	if e := v.S.PairReveal(id, zeros); e == nil || e.Code != "bad_key" {
		t.Fatalf("a low-order public key: %+v, want bad_key", e)
	}
	nextID, _, _, e := v.S.PairBegin("Next", "manager", commit)
	if e != nil {
		t.Fatalf("bad_key drops the pairing, the way bad_commit does: %v", e)
	}
	// A begin that never gets its reveal is the other way a pairing dies: RevealS is all it gets.
	*now += RevealS + 1
	if _, _, e := v.S.PairWait(nextID); e == nil || e.Code != "no_pairing" {
		t.Errorf("a poll after the reveal window: %+v, want no_pairing", e)
	}

	id, orbPub, _, e = v.S.PairBegin("Phone", "phone", commit)
	if e != nil {
		t.Fatalf("PairBegin after a cancel: %v", e)
	}
	if e := v.S.PairReveal(id, hex.EncodeToString(pk.Public)); e != nil {
		t.Fatalf("PairReveal: %v", e)
	}
	code, name, ok := v.S.PairOnGlass()
	if !ok || name != "Phone" {
		t.Fatalf("PairOnGlass = %q, %q, %v", code, name, ok)
	}
	if want := Code(pk.Public, orbPub); code != want {
		t.Errorf("the glass shows %q, the caller computes %q", code, want)
	}
	if strings.TrimLeft(code, "0123456789") != "" || len(code) != 6 {
		t.Errorf("the code is six digits: %q", code)
	}
	// A turn cancels, and the caller's own poll is what finds out.
	if e := v.S.PairKnob(false); e != nil {
		t.Fatalf("a turn: %v", e)
	}
	if _, _, e := v.S.PairWait(id); e == nil || e.Code != "no_pairing" {
		t.Errorf("after a cancel: %+v, want no_pairing", e)
	}

	// A press, and the caller id the design says the poll answers with. The record stays answerable
	// for PairedKeepS and no longer.
	*now += PairedKeepS + 1 // the cancel's answer first has to leave the window
	id, _, _, _ = v.S.PairBegin("Phone", "phone", commit)
	if e := v.S.PairReveal(id, hex.EncodeToString(pk.Public)); e != nil {
		t.Fatalf("the reveal before the press: %v", e)
	}
	if e := v.S.PairKnob(true); e != nil {
		t.Fatalf("the press: %v", e)
	}
	state, cid, e := v.S.PairWait(id)
	if e != nil || state != "paired" {
		t.Fatalf("after the press: %q, %v", state, e)
	}
	c := v.S.Caller(cid)
	if c == nil || c.Name != "Phone" || c.Kind != "phone" {
		t.Fatalf("the press left no caller: %+v", c)
	}
	// Phones carry the manager's rights, ruling 55 as amended: the install right is one of them.
	if c.Scopes&ScopeApps == 0 {
		t.Errorf("a phone carries every person right: scopes %d", c.Scopes)
	}
	*now += PairedKeepS + 1
	if _, _, e := v.S.PairWait(id); e == nil || e.Code != "no_pairing" {
		t.Errorf("paired is answerable for %d s: %+v", PairedKeepS, e)
	}

	// The two windows: an unrevealed pairing has RevealS, and a revealed one dies PairTTLS after its
	// begin — which is the `expires` the design says the begin answer names.
	id, _, _, _ = v.S.PairBegin("Late", "manager", commit)
	*now += RevealS + 1
	if _, _, _, e := v.S.PairBegin("Next", "manager", commit); e != nil {
		t.Errorf("an expired begin must not hold the orb: %v", e)
	} else {
		_ = v.S.PairReveal(id, hex.EncodeToString(pk.Public)) // a dead pairing's reveal
		if _, _, e := v.S.PairWait(id); e == nil || e.Code != "no_pairing" {
			t.Errorf("revealing a pairing that expired: %+v", e)
		}
	}
}

// TestPairingFull is §3 step 4's race and §11's 9th caller, both of which are the same nine lines of
// code as each other: the press finds no room.
func TestPairingFull(t *testing.T) {
	v, _ := newTestVerifier(t, 1763450000)
	for i := 0; i < MaxCallers; i++ {
		pairCaller(t, v, "c"+strconv.Itoa(i), "manager", nil)
	}
	if got := len(v.Paired()); got != MaxCallers {
		t.Fatalf("%d callers, want %d", got, MaxCallers)
	}
	pk, _ := NewKeyPair()
	if _, _, _, e := v.S.PairBegin("ninth", "phone", CommitHex(pk.Public)); e == nil || e.Code != "full" {
		t.Errorf("a begin on a full orb: %+v, want full", e)
	}
	// The race the design names, which is a cable pairing racing the network's own: eight callers,
	// a pairing already waiting on the glass, and a press that finds no room. The press is not the
	// refusal — the caller's own poll is, at 410, because that is where the design put the answer.
	v.S.FactoryReset()
	pairCaller(t, v, "one", "manager", nil)
	pk2, _ := NewKeyPair()
	id, _, _, e := v.S.PairBegin("race", "phone", CommitHex(pk2.Public))
	if e != nil {
		t.Fatalf("PairBegin: %v", e)
	}
	if e := v.S.PairReveal(id, hex.EncodeToString(pk2.Public)); e != nil {
		t.Fatalf("PairReveal: %v", e)
	}
	// The cable takes the last seven slots while the network's pairing waits: §3 step 4's race, and
	// the only way it can happen, since a begin on a full orb is a 409 before anything waits.
	v.S.mu.Lock()
	for i := 1; i < MaxCallers; i++ {
		if _, e := v.S.add("manager", "", PersonScopes("manager"), "cable", nil); e != nil {
			t.Fatalf("a cable pairing: %v", e)
		}
	}
	v.S.mu.Unlock()
	if e := v.S.PairKnob(true); e != nil {
		t.Fatalf("the press: %v", e)
	}
	if _, _, e := v.S.PairWait(id); e == nil || e.Code != "full" || e.Status != 410 {
		t.Errorf("the press race: %+v, want 410 full", e)
	}
}

// TestKeys is §5 in both directions: what a person may mint, the one answer that carries a secret,
// and the wrap that only the creator can undo.
func TestKeys(t *testing.T) {
	v, _ := newTestVerifier(t, 1763450000)
	creator := pairCaller(t, v, "manager", "manager", nil)
	phone := pairCaller(t, v, "phone", "phone", nil)
	nonce := strings.Repeat("a", NonceHex)

	id, typ, scopes, wrapped, e := v.S.Keys(creator, nonce, "kiosk", "signed", []string{"read", "settings"})
	if e != nil {
		t.Fatalf("a plain signed key: %v", e)
	}
	if typ != "signed" || strings.Join(scopes, ",") != "read,settings" {
		t.Errorf("key = %q %v", typ, scopes)
	}
	k := v.S.Caller(id)
	if k == nil || k.Kind != "key" {
		t.Fatalf("the new key is not in the list")
	}
	if hex.EncodeToString(Unwrap(wrapped, creator.Secret, mustHex(id), []byte(nonce))) != hex.EncodeToString(k.Secret) {
		t.Errorf("the wrap does not undo to the key's own secret")
	}
	if hex.EncodeToString(Unwrap(wrapped, phone.Secret, mustHex(id), []byte(nonce))) == hex.EncodeToString(k.Secret) {
		t.Errorf("another caller unwrapped a key it was not issued")
	}
	// §5's list: non-empty, no duplicates, every one the creator itself holds.
	for _, tc := range []struct {
		what   string
		by     *Caller
		ctype  string
		scopes []string
	}{
		{"an empty list", creator, "signed", nil},
		{"a duplicate", creator, "signed", []string{"read", "read"}},
		{"an unknown name", creator, "signed", []string{"everything"}},
		{"a bearer with two scopes", creator, "bearer", []string{"read", "control"}},
		{"another type", creator, "opaque", []string{"read"}},
	} {
		if _, _, _, _, e := v.S.Keys(tc.by, nonce, "n", tc.ctype, tc.scopes); e == nil || e.Code != "bad_request" {
			t.Errorf("%s: %+v, want bad_request", tc.what, e)
		}
	}
	if _, _, _, _, e := v.S.Keys(phone, nonce, "n", "signed", []string{"control"}); e != nil {
		t.Errorf("a phone may mint what it holds: %v", e)
	}
	// §6 kept `apps` from a phone and ruling 55 as amended gives it back: the mint takes the one
	// scope the caller asked for, and the caller behind it now holds all five.
	if _, _, list, _, e := v.S.Keys(phone, nonce, "n", "signed", []string{"apps"}); e != nil {
		t.Errorf("a phone may mint the apps scope now: %v", e)
	} else if strings.Join(list, ",") != "apps" {
		t.Errorf("what a phone minted: %v, want the one scope it asked for", list)
	}
	if c := v.S.Caller(phone.ID); c == nil || c.Scopes != PersonScopes("phone") {
		t.Errorf("what a phone holds: %+v, want the five person rights", c)
	}
	if _, _, _, _, e := v.S.Keys(k, nonce, "n", "signed", []string{"read"}); e == nil || e.Code != "forbidden" {
		t.Errorf("a key minting a key: %+v, want forbidden", e)
	}
	if _, _, _, _, e := v.S.Keys(creator, "nonsense", "n", "signed", []string{"read"}); e == nil || e.Code != "bad_request" {
		t.Errorf("a nonce that is not the wrap's ingredient: %+v", e)
	}
	// A bearer key is CONTROL and nothing else, and the token is the shape §5 writes.
	bid, btyp, bscopes, bw, e := v.S.Keys(creator, nonce, "remote", "bearer", []string{"control"})
	if e != nil || btyp != "bearer" || strings.Join(bscopes, ",") != "control" {
		t.Fatalf("a bearer key: %q %v %v", btyp, bscopes, e)
	}
	if _, _, ok := ParseBearer(BearerHeader(bid, Unwrap(bw, creator.Secret, mustHex(bid), []byte(nonce)))); !ok {
		t.Errorf("the unwrapped bearer token does not parse")
	}
}

// TestPairedListAndRemoval is §9 both ways: what the list says, and that a removal is the last thing
// that caller ever gets to do.
func TestPairedListAndRemoval(t *testing.T) {
	v, _ := newTestVerifier(t, 1763450000)
	c := pairCaller(t, v, "phone", "phone", nil)
	k := pairCaller(t, v, "kiosk", "manager", nil)
	if e := v.S.Remove(k.ID); e != nil {
		t.Fatalf("removing a caller: %v", e)
	}
	if _, _, _, _, e := v.S.Keys(c, strings.Repeat("b", NonceHex), "key", "signed", []string{"read"}); e != nil {
		t.Fatalf("mint: %v", e)
	}
	list := v.Paired()
	if len(list) != 2 {
		t.Fatalf("the list is %d rows, want 2", len(list))
	}
	body := v.S.pairedJSON(c.ID)
	want := `{"max":8,"you":"` + c.ID + `","callers":[{"id":"` + list[0].ID + `","name":"phone","kind":"phone","created":1763450000,"last_use":0},{"id":"` +
		list[1].ID + `","name":"key","kind":"key","type":"signed","scopes":["read"],"created":1763450000,"last_use":0}]}`
	if string(body) != want {
		t.Errorf("§9's body:\n got %s\nwant %s", body, want)
	}
	if e := v.S.Remove(strings.Repeat("0", IDHex)); e == nil || e.Code != "no_such_caller" {
		t.Errorf("an unknown id: %+v, want no_such_caller", e)
	}
	if e := v.S.Remove(c.ID); e != nil {
		t.Errorf("a caller may remove itself: %v", e)
	}
	if d := v.Gate(signed(v, c, http.MethodGet, "/api/v1/apps", nil)); d.Err == nil || d.Err.Code != "unpaired" {
		t.Errorf("the removed caller's next request: %+v, want unpaired", d.Err)
	}
	v.FactoryReset()
	if got := len(v.Paired()); got != 0 {
		t.Errorf("after a factory reset: %d callers", got)
	}
	if _, _, ok := v.PairOnGlass(); ok {
		t.Errorf("a factory reset left a pairing on the glass")
	}
}

// pairKey is §5's bearer key: minted by a real caller, unwrapped the way its creator would, and
// handed back as the caller record the gate looks up by id.
func pairKey(t *testing.T, v *Verifier, creator *Caller, scopes ...string) *Caller {
	t.Helper()
	nonce := freshNonce(t)
	id, _, _, wrapped, e := v.S.Keys(creator, nonce, "kiosk", "bearer", scopes)
	if e != nil {
		t.Fatalf("Keys: %v", e)
	}
	k := v.S.Caller(id)
	if k == nil {
		t.Fatalf("the new key is not in the list")
	}
	want := Unwrap(wrapped, creator.Secret, mustHex(id), []byte(nonce))
	if hex.EncodeToString(k.Secret) != hex.EncodeToString(want) {
		t.Fatalf("the key's secret is not the one that was wrapped")
	}
	return k
}

// at is a request the gate reads and no route answers: the shape of the four things the gate looks
// at before it looks at a signature at all.
func at(method, target, host string) *Request {
	return &Request{Method: method, Target: target, Host: host, Headers: http.Header{}}
}

// TestGatePortalIsSetupOnly is F16: a phone's sign-in browser on the setup hotspot asks under the
// probe's own name, so a setup boot with the hotspot up sends a foreign-Host GET to the hotspot's page
// instead of a 421 — and nothing else moves: a non-GET, a missing Host, no hotspot, or a boot that is
// not a setup boot all get step 1's wrong_host exactly as before.
func TestGatePortalIsSetupOnly(t *testing.T) {
	v, _ := newTestVerifier(t, 1763450000)
	v.Hotspot = "192.168.4.1"
	if got := PortalURL("192.168.4.1", 80); got != "http://192.168.4.1/" {
		t.Errorf("PortalURL on 80: %q", got)
	}
	if got := PortalURL("192.168.4.1", 8080); got != "http://192.168.4.1:8080/" {
		t.Errorf("PortalURL on 8080: %q", got)
	}
	if got := PortalURL("", 80); got != "" {
		t.Errorf("PortalURL with no hotspot: %q", got)
	}
	setup := func(method, target, host string) *Request {
		r := at(method, target, host)
		r.SetupBoot = true
		return r
	}
	want := "http://192.168.4.1:" + strconv.Itoa(testPort) + "/"
	for _, host := range []string{"connectivitycheck.gstatic.com", "captive.apple.com", "evil.example"} {
		for _, target := range []string{"/", "/api/v1/status", "/api/v1/wifi/scan", "/api/v1/paired"} {
			d := v.Gate(setup(http.MethodGet, target, host))
			if d.Portal != want || d.Err != nil {
				t.Errorf("setup GET %s under %q: portal %q err %+v, want the portal", target, host, d.Portal, d.Err)
			}
		}
	}
	// The hotspot is one of the orb's own names: its page is served, not redirected.
	if d := v.Gate(setup(http.MethodGet, "/", "192.168.4.1:"+strconv.Itoa(testPort))); d.Portal != "" || d.Err != nil {
		t.Errorf("setup GET / under the hotspot: portal %q err %+v", d.Portal, d.Err)
	}
	refused := func(what string, r *Request) {
		t.Helper()
		d := v.Gate(r)
		if d.Portal != "" || d.Err == nil || d.Err.Code != "wrong_host" {
			t.Errorf("%s: portal %q err %+v, want wrong_host", what, d.Portal, d.Err)
		}
	}
	for _, target := range []string{"/api/v1/wifi/join", "/api/v1/wifi/ap", "/api/v1/pair/begin", "/api/v1/factory"} {
		refused("setup POST "+target+" under a foreign Host", setup(http.MethodPost, target, "evil.example"))
	}
	refused("setup GET / with no Host", setup(http.MethodGet, "/", ""))
	refused("normal GET / under a foreign Host", at(http.MethodGet, "/", "evil.example"))
	refused("normal GET /api/v1/paired under a foreign Host", at(http.MethodGet, "/api/v1/paired", "evil.example"))
	v.Hotspot = ""
	refused("setup GET / with no hotspot up", setup(http.MethodGet, "/", "evil.example"))
}

// TestGateOrder is §8's steps in the order the design writes them, because the order is the answer:
// the code a request gets is its first failure, and a step that moved would change what a client
// sees for the same mistake.
func TestGateOrder(t *testing.T) {
	v, _ := newTestVerifier(t, 1763450000)
	phone := pairCaller(t, v, "phone", "phone", nil)
	mgr := pairCaller(t, v, "mgr", "manager", nil)

	// Step 1, with the name rules that come with it: the port may be said, one dot may hang off the
	// end, the case does not matter, and a second port or a second dot does.
	hosts := []struct {
		host string
		ok   bool
	}{
		{testHost, true},
		{testHost + ":" + strconv.Itoa(testPort), true},
		{strings.ToUpper(testHost), true},
		{testHost + ".", true},
		{"orb-abcdef.local", true},
		{"orb-ABCDEF.local", true},
		{"10.42.0.33", true},
		{"evil.example", false},
		{"evil.example:80", false},
		{testHost + ":80", false},
		{testHost + ".evil.example", false},
		{testHost + "..", false},
		{"", false},
		{"192.168.1.1", false},
		{"orb-abcdef.local.evil.example", false},
	}
	for _, tc := range hosts {
		d := v.Gate(at(http.MethodGet, "/api/v1/config", tc.host))
		if tc.ok && d.Err != nil && d.Err.Code == "wrong_host" {
			t.Errorf("the host %q was refused as wrong", tc.host)
		}
		if !tc.ok && (d.Err == nil || d.Err.Code != "wrong_host") {
			t.Errorf("the host %q: %+v, want wrong_host", tc.host, d.Err)
		}
		if !tc.ok && d.Err != nil && d.Err.Status != http.StatusMisdirectedRequest {
			t.Errorf("the host %q: status %d, want 421", tc.host, d.Err.Status)
		}
	}
	// A captive probe comes with whatever Host its device guessed, and step 1 has to let it by.
	for _, target := range []string{"/generate_204", "/hotspot-detect.html", "/gen_204",
		"/connect/test.php", "/favicon.ico", "/connecttest.txt", "/redirect"} {
		if d := v.Gate(at(http.MethodGet, target, "everythingtest.example")); d.Err != nil {
			t.Errorf("the probe %s: %v", target, d.Err)
		}
	}
	// Step 2: a request-target that is not a path.
	if d := v.Gate(at(http.MethodGet, "http://evil.example/api/v1/config", testHost)); d.Err == nil ||
		d.Err.Code != "bad_request" {
		t.Errorf("an absolute target: %+v, want bad_request", d.Err)
	}
	// Step 3: the open doors need nothing, and set-up's Wi-Fi doors are open only on the hotspot.
	for _, target := range []string{"/", "/api/v1/status", "/manifest.webmanifest"} {
		if d := v.Gate(at(http.MethodGet, target, testHost)); d.Err != nil {
			t.Errorf("the open door %s: %v", target, d.Err)
		}
	}
	// v1.9.15 (owner 2026-11-30): the SD preview is READ, not OPEN. Unsigned, a theme's picture is
	// refused like any read; signed by a paired phone or by the manager, it answers.
	if d := v.Gate(at(http.MethodGet, "/api/v1/sd/preview?id=t1", testHost)); d.Err == nil || d.Err.Code != "unpaired" {
		t.Errorf("an unsigned SD preview: %+v, want unpaired", d.Err)
	}
	for _, c := range []*Caller{phone, mgr} {
		if d := v.Gate(signed(v, c, http.MethodGet, "/api/v1/sd/preview?thumb=4&id=t1", nil)); d.Err != nil {
			t.Errorf("a signed SD preview from %s: %v", c.Kind, d.Err)
		}
	}
	for _, tc := range []struct{ method, target string }{
		{http.MethodGet, "/api/v1/wifi/scan"},
		{http.MethodPost, "/api/v1/wifi/join"},
		{http.MethodPost, "/api/v1/wifi/ap"},
	} {
		r := at(tc.method, tc.target, testHost)
		r.SetupBoot = true // the hotspot is the only way in, so anybody may use these three
		if d := v.Gate(r); d.Err != nil {
			t.Errorf("%s over the hotspot: %v", tc.target, d.Err)
		}
		if d := v.Gate(at(tc.method, tc.target, testHost)); d.Err == nil || d.Err.Code != "unpaired" {
			t.Errorf("%s on the station network: %+v, want unpaired", tc.target, d.Err)
		}
	}
	// Step 4: the NEVER doors answer forbidden to everyone, and the factory's three doors are
	// reachable people-only doors like any other (§8's step 4 as ruling 55 as amended rewrites it).
	for _, tc := range []struct{ method, target, code string }{
		{http.MethodPost, "/api/v1/factory", "unpaired"},
		{http.MethodPost, "/api/v1/factory/wait", "unpaired"},
		{http.MethodPost, "/api/v1/factory/cancel", "unpaired"},
		{http.MethodGet, "/api/v1/screen", "forbidden"},
		{http.MethodGet, "/api/v1/never", "forbidden"},
		{http.MethodGet, "/etc/passwd", "forbidden"},
		{http.MethodPost, "/api/v1/paired", "forbidden"}, // in the table, but as a GET
		{http.MethodPost, "/api/v1/config", "unpaired"},  // SETTINGS, and nobody has signed
		{http.MethodPost, "/api/v1/ota", "unpaired"},     // FIRMWARE: a person's, not the LAN's
		{http.MethodPost, "/api/v1/wifi/mode", "unpaired"},
	} {
		r := at(tc.method, tc.target, testHost)
		r.SetupBoot = true // the hotspot does not open any of these
		d := v.Gate(r)
		if d.Err == nil || d.Err.Code != tc.code {
			t.Errorf("%s: %+v, want %s", tc.target, d.Err, tc.code)
		}
	}
	// The class answers with the status it always answers with: 403 for a door nothing reaches, and
	// the ordinary 401 for a factory door nobody has signed at (§8's step 6).
	for _, tc := range []struct {
		method, target string
		want           int
	}{
		{http.MethodGet, "/api/v1/screen", http.StatusForbidden},
		{http.MethodGet, "/api/v1/never", http.StatusForbidden},
		{http.MethodPost, "/api/v1/factory", http.StatusUnauthorized},
	} {
		if d := v.Gate(at(tc.method, tc.target, testHost)); d.Err == nil || d.Err.Status != tc.want {
			t.Errorf("%s: %+v, want status %d", tc.target, d.Err, tc.want)
		}
	}
	// Step 4b: the debug doors exist only when the build says so.
	v.Debug = true
	if d := v.Gate(at(http.MethodGet, "/api/v1/log", testHost)); d.Err == nil || d.Err.Code != "unpaired" {
		t.Errorf("a debug door with the door open: %+v, want unpaired", d.Err)
	}
	v.Debug = false

	// Step 5: a bearer key opens the control door and nothing else, and a token this package cannot
	// read is the same answer as no key, which is what §8 step 5's row says.
	key := pairKey(t, v, mgr, "control")
	// bearer sends the Authorization value exactly as a client would, so the rows below are the
	// strings a real request carries — BearerHeader's own answer is already the whole value.
	bearer := func(method, target string, hdr string) *Request {
		r := at(method, target, testHost)
		r.Headers.Set("Authorization", hdr)
		return r
	}
	own := BearerHeader(key.ID, key.Secret)
	if d := v.Gate(bearer(http.MethodPost, "/api/v1/control/show", own)); d.Err != nil || d.Caller != key {
		t.Errorf("a bearer key at the control door: %+v", d.Err)
	}
	for _, tc := range []struct{ method, target string }{
		{http.MethodPost, "/api/v1/config"},
		{http.MethodPost, "/api/v1/apps/install"},
		{http.MethodGet, "/api/v1/paired"},
	} {
		if d := v.Gate(bearer(tc.method, tc.target, own)); d.Err == nil || d.Err.Code != "forbidden" {
			t.Errorf("a bearer key at %s: %+v, want forbidden", tc.target, d.Err)
		}
	}
	for _, tok := range []string{"", "not-a-token", "Bearer", "orbk_",
		"Bearer 0123456789abcdef_" + strings.Repeat("0", SigHex),
		"Bearer orbk_" + strings.Repeat("0", IDHex) + "_" + strings.Repeat("0", SigHex),
		"Bearer orbk_" + strings.Repeat("f", IDHex) + "_" + own[len(own)-SigHex:]} {
		if d := v.Gate(bearer(http.MethodPost, "/api/v1/control/show", tok)); d.Err == nil ||
			d.Err.Code != "unpaired" {
			t.Errorf("the token %q: %+v, want unpaired", tok, d.Err)
		}
	}
	// A signed request from a bearer key is not a thing either: §8 step 6 says the id has to name a
	// caller that is not a bearer, whoever the id belongs to.
	r := signed(v, key, http.MethodPost, "/api/v1/control/show", []byte(`{"slug":"wave"}`))
	if d := v.Gate(r); d.Err == nil || d.Err.Code != "unpaired" {
		t.Errorf("a bearer key signing: %+v, want unpaired", d.Err)
	}

	// Step 10: a person's rights are their kind's, and since ruling 55 as amended every person kind
	// holds every person right — the four rows §6 wrote as phones' have nothing left to refuse.
	for _, tc := range []struct {
		method, target string
		by             *Caller
		want           string
	}{
		{http.MethodPost, "/api/v1/apps/install", phone, ""},
		{http.MethodPost, "/api/v1/apps/uninstall", phone, ""},
		{http.MethodPost, "/api/v1/sd/app", phone, ""},
		{http.MethodPost, "/api/v1/sd/theme", phone, ""},
		{http.MethodPost, "/api/v1/sd/write", phone, ""},
		{http.MethodPost, "/api/v1/ota", phone, ""},
		{http.MethodPost, "/api/v1/wifi/mode", phone, ""},
		{http.MethodGet, "/api/v1/apps", phone, ""},
		{http.MethodPost, "/api/v1/config", phone, ""},
		{http.MethodPost, "/api/v1/name", phone, ""},
		{http.MethodPost, "/api/v1/control/show", phone, ""},
		{http.MethodPost, "/api/v1/factory", phone, ""}, // the door RESET opens for a person (§3.1)
		{http.MethodPost, "/api/v1/apps/install", mgr, ""},
		{http.MethodGet, "/api/v1/paired", phone, ""},
	} {
		d := v.Gate(signed(v, tc.by, tc.method, tc.target, nil))
		switch {
		case tc.want == "" && d.Err != nil:
			t.Errorf("%s by %s: %v", tc.target, tc.by.Name, d.Err)
		case tc.want != "" && (d.Err == nil || d.Err.Code != tc.want):
			t.Errorf("%s by %s: %+v, want %s", tc.target, tc.by.Name, d.Err, tc.want)
		}
	}
	// §1's second wall, from the bearer side: RESET is not CONTROL, so step 5 is where a key's road
	// to the factory door ends, and it ends with the word forbidden.
	if d := v.Gate(bearer(http.MethodPost, "/api/v1/factory", own)); d.Err == nil ||
		d.Err.Code != "forbidden" || d.Err.Status != http.StatusForbidden {
		t.Errorf("a bearer key at the factory door: %+v, want forbidden 403", d.Err)
	}

	// Step 10b: the knob's one bucket, five deep, one back every 250 ms, and the answer that says
	// come back in a second. §7.
	var knobMs int64 = 1000
	v.S.SetKnobClock(func() int64 { return knobMs })
	knobber := pairCaller(t, v, "key", "manager", nil)
	for i := 0; i < KnobTokens; i++ {
		knobMs += 1 // a millisecond apart is inside the burst, and the bucket is what says so
		if d := v.Gate(signed(v, knobber, http.MethodPost, "/api/v1/control/knob",
			[]byte(`{"press":true}`))); d.Err != nil {
			t.Fatalf("knob event %d: %v", i, d.Err)
		}
	}
	d := v.Gate(signed(v, knobber, http.MethodPost, "/api/v1/control/knob", []byte(`{"press":true}`)))
	if d.Err == nil || d.Err.Code != "slow_down" || d.Err.Status != http.StatusTooManyRequests {
		t.Errorf("the 6th event in a burst: %+v, want 429 slow_down", d.Err)
	}
	if a := AnswerFor(d.Err); a.Header["Retry-After"] != "1" {
		t.Errorf("the answer without its Retry-After: %+v", a.Header)
	}
	// The bucket refills, and only one token at a time.
	knobMs += KnobRefillMs
	if d := v.Gate(signed(v, knobber, http.MethodPost, "/api/v1/control/knob",
		[]byte(`{"press":true}`))); d.Err != nil {
		t.Errorf("after one refill: %v", d.Err)
	}
	if d := v.Gate(signed(v, knobber, http.MethodPost, "/api/v1/control/knob",
		[]byte(`{"press":true}`))); d.Err == nil || d.Err.Code != "slow_down" {
		t.Errorf("a second event on one token: %+v, want slow_down", d.Err)
	}
	// A burst this deep is the bucket's problem, not a door's: a non-knob route pays nothing, and a
	// route that is not CONTROL never asks.
	if d := v.Gate(signed(v, knobber, http.MethodGet, "/api/v1/apps", nil)); d.Err != nil {
		t.Errorf("a GET while the knob bucket is empty: %v", d.Err)
	}
	v.FactoryReset()
	if d := v.Gate(signed(v, knobber, http.MethodPost, "/api/v1/control/knob",
		[]byte(`{"press":true}`))); d.Err == nil || d.Err.Code != "unpaired" {
		t.Errorf("a reset list still letting the caller in: %+v, want unpaired", d.Err)
	}
}

// aGlass is §7's device side of the control routes: one app that is installed and walkable, one
// installed row that is not (the menu), and a record of what got through.
type aGlass struct {
	on    string
	armed bool
	shown []string
	knobs []KnobEvent
}

func (g *aGlass) OnGlass() string { return g.on }
func (g *aGlass) Armed() bool     { return g.armed }
func (g *aGlass) App(slug string) (bool, bool) {
	switch slug {
	case "pomodoro":
		return true, true
	case "menu", "settings":
		return true, false
	}
	return false, false
}
func (g *aGlass) Show(slug string) { g.shown = append(g.shown, slug) }
func (g *aGlass) Knob(k KnobEvent) { g.knobs = append(g.knobs, k) }

// respond runs a request through the gate and the routes this package owns, which is what a device
// does: a verdict that is not a refusal, and then the answer or "not mine".
func respond(t *testing.T, v *Verifier, r *Request) Answer {
	t.Helper()
	d := v.Gate(r)
	if d.Err != nil {
		return AnswerFor(d.Err)
	}
	a, ok := v.Respond(d, r)
	if !ok {
		return Answer{Status: http.StatusNotFound, Body: []byte(`{"error":"no such route"}`)}
	}
	return a
}

// TestControlRoutes is §7: the two bodies, the three refusals in front of them, the walkable rule,
// and the bucket. The requests are signed by a phone, which §6 gives CONTROL.
func TestControlRoutes(t *testing.T) {
	v, _ := newTestVerifier(t, 1763450000)
	g := &aGlass{}
	v.Glass = g
	phone := pairCaller(t, v, "phone", "phone", nil)
	// The bucket is TestGateOrder's subject; here every knob request starts with a full one.
	var knobMs int64 = 1000
	v.S.SetKnobClock(func() int64 { return knobMs })

	ask := func(body string) Answer {
		req := signed(v, phone, http.MethodPost, "/api/v1/control/show", []byte(body))
		return respond(t, v, req)
	}
	knobAsk := func(body string) Answer {
		knobMs += KnobRefillMs * KnobTokens
		req := signed(v, phone, http.MethodPost, "/api/v1/control/knob", []byte(body))
		return respond(t, v, req)
	}
	show := func(body, want string, status int) {
		t.Helper()
		a := ask(body)
		if a.Status != status || string(a.Body) != want {
			t.Errorf("show %s = %d %s, want %d %s", body, a.Status, a.Body, status, want)
		}
	}
	knob := func(body, want string, status int) {
		t.Helper()
		a := knobAsk(body)
		if a.Status != status || string(a.Body) != want {
			t.Errorf("knob %s = %d %s, want %d %s", body, a.Status, a.Body, status, want)
		}
	}

	// The design's one sentence for an app row and for each of the three doors in front of it.
	show(`{"slug":"pomodoro"}`, `{"state":"accepted","slug":"pomodoro"}`, 200)
	if strings.Join(g.shown, ",") != "pomodoro" {
		t.Errorf("the glass shows %v", g.shown)
	}
	show(`{"slug":"menu"}`, `{"error":"that app can't be put on the display","code":"not_walkable"}`, 409)
	show(`{"slug":"nowhere"}`, `{"error":"no installed app by that name","code":"no_such_app"}`, 404)
	show(`{"slug":""}`, `{"error":"the request is not valid","code":"bad_request"}`, 400)
	show(`{"slug":"Pomodoro"}`, `{"error":"the request is not valid","code":"bad_request"}`, 400)
	show(`{"slug":"a/../b"}`, `{"error":"the request is not valid","code":"bad_request"}`, 400)
	show(`{"slug":"x","extra":1}`, `{"error":"the request is not valid","code":"bad_request"}`, 400)

	// §7's knob: a press goes to what is on the glass, a turn only to an app that owns the knob.
	knob(`{"press":true}`, `{"error":"knob input goes to an app; show one first","code":"not_app_on_glass"}`, 409)
	g.on = "pomodoro"
	knob(`{"turn":1}`, `{"error":"a turn goes to an app that owns the knob; press first","code":"not_armed"}`, 409)
	g.armed = true
	knob(`{"turn":-2}`, `{"state":"accepted"}`, 200)
	knob(`{"hold":true}`, `{"state":"accepted"}`, 200)
	if len(g.knobs) != 2 || g.knobs[0].String() != "turn -2" || g.knobs[1].String() != "hold" {
		t.Errorf("recorded %v", g.knobs)
	}
	for _, bad := range []string{`{"turn":0}`, `{"turn":11}`, `{"turn":-11}`, `{"turn":1.5}`,
		`{"turn":"2"}`, `{"turn":null}`, `{"turn":1,"press":true}`, `{}`, `{"press":false}`,
		`{"hold":0}`, `{"turn":1e999}`} {
		knob(bad, `{"error":"the request is not valid","code":"bad_request"}`, 400)
	}

	// The three front-door shapes, in the order §7 writes them: type, size, then the body itself.
	// The type case is the one a no-cors form post makes, and §11's host test asks for it on a
	// route the gate lets through unsigned, because a CONTROL route's signature comes first.
	a := respond(t, v, &Request{Method: http.MethodPost, Target: "/api/v1/pair/begin",
		Host: testHost + ":" + strconv.Itoa(testPort), Headers: http.Header{},
		Body: []byte(`name=Phone`), ContentType: "application/x-www-form-urlencoded", ContentLen: 10})
	if a.Status != 415 || string(a.Body) != `{"error":"send this as application/json","code":"json_only"}` {
		t.Errorf("a form post at an open door: %d %s", a.Status, a.Body)
	}
	big := []byte(`{"slug":"` + strings.Repeat("a", 600) + `"}`)
	r := signed(v, phone, http.MethodPost, "/api/v1/control/show", big)
	if a := respond(t, v, r); a.Status != 413 || !strings.Contains(string(a.Body), "too_large") {
		t.Errorf("a 600-byte body: %d %s, want 413 too_large", a.Status, a.Body)
	}
	empty := signed(v, phone, http.MethodPost, "/api/v1/control/show", nil)
	empty.Headers.Set("Content-Type", "application/json") // the type is there, the bytes are not
	empty.ContentType = "application/json"
	if a := respond(t, v, empty); a.Status != 400 || !strings.Contains(string(a.Body), "bad_request") {
		t.Errorf("an empty body: %d %s, want 400 bad_request", a.Status, a.Body)
	}

	// A pairing on the glass outranks a synthetic show, because the card is over any page (§3).
	pk, _ := NewKeyPair()
	pid, _, _, e := v.S.PairBegin("Phone", "phone", CommitHex(pk.Public))
	if e != nil {
		t.Fatalf("PairBegin: %v", e)
	}
	if e := v.S.PairReveal(pid, hex.EncodeToString(pk.Public)); e != nil {
		t.Fatalf("PairReveal: %v", e)
	}
	show(`{"slug":"pomodoro"}`, `{"error":"a pairing is waiting on the orb's screen","code":"pairing_on_glass"}`, 409)
	knob(`{"press":true}`, `{"error":"a pairing is waiting on the orb's screen","code":"pairing_on_glass"}`, 409)
}

// TestResponderRoutes is §3's three routes, §9's two and §5's one, as answers: the bodies the
// design writes, at the statuses it writes, and 404 for a target the table does not name.
func TestResponderRoutes(t *testing.T) {
	v, _ := newTestVerifier(t, 1763450000)
	mgr := pairCaller(t, v, "mgr", "manager", nil)

	// A route of the table's, at the class the gate says: the paired list, verbatim §9.
	ask := func(c *Caller, method, target string, body []byte) Answer {
		t.Helper()
		if c == nil {
			// the same request with nothing on it, which is what §3's routes and the refusal
			// table's first signed-class row are about
			h := http.Header{}
			if body != nil {
				h.Set("Content-Type", "application/json")
			}
			return respond(t, v, &Request{Method: method, Target: target,
				Host: testHost + ":" + strconv.Itoa(testPort), Headers: h, Body: body,
				ContentType: h.Get("Content-Type"), ContentLen: int64(len(body))})
		}
		return respond(t, v, signed(v, c, method, target, body))
	}
	if a := ask(nil, http.MethodGet, "/api/v1/paired", nil); a.Status != 401 {
		t.Errorf("an unsigned list: %d %s", a.Status, a.Body)
	}

	// The pairing's three routes, in the order §3 writes them, with the shapes a caller parses.
	pk, _ := NewKeyPair()
	a := ask(nil, http.MethodPost, "/api/v1/pair/begin",
		[]byte(`{"name":"Phone","kind":"phone","commit":"`+CommitHex(pk.Public)+`"}`))
	if a.Status != 200 {
		t.Fatalf("begin: %d %s", a.Status, a.Body)
	}
	var began map[string]any
	if err := json.Unmarshal(a.Body, &began); err != nil {
		t.Fatalf("begin's body is not JSON: %s", a.Body)
	}
	pid, _ := began["pair"].(string)
	orbPub, _ := began["orb_pub"].(string)
	if len(pid) != IDHex || began["expires"] != float64(PairTTLS) {
		t.Errorf("begin = %s", a.Body)
	}
	if _, ok := Hex(orbPub, SigHex); !ok {
		t.Errorf("begin's orb_pub = %q, want 64 hex", orbPub)
	}
	if _, _, ok := v.S.PairOnGlass(); ok {
		t.Errorf("the glass lit before the reveal")
	}
	a = ask(nil, http.MethodPost, "/api/v1/pair/reveal",
		[]byte(`{"pair":"`+pid+`","pub":"`+hex.EncodeToString(pk.Public)+`"}`))
	if a.Status != 200 || string(a.Body) != `{"state":"confirm"}` {
		t.Errorf("reveal: %d %s", a.Status, a.Body)
	}
	if shown, _, ok := v.S.PairOnGlass(); !ok || shown != Code(pk.Public, mustHex(orbPub)) {
		t.Errorf("the glass shows %q, the caller computes %q", shown, Code(pk.Public, mustHex(orbPub)))
	}
	if a := ask(nil, http.MethodPost, "/api/v1/pair/wait", []byte(`{"pair":"`+pid+`"}`)); string(a.Body) != `{"state":"confirm"}` {
		t.Errorf("the poll before the press: %s", a.Body)
	}
	if e := v.S.PairKnob(true); e != nil {
		t.Fatalf("PairKnob: %v", e)
	}
	a = ask(nil, http.MethodPost, "/api/v1/pair/wait", []byte(`{"pair":"`+pid+`"}`))
	var paired map[string]any
	if err := json.Unmarshal(a.Body, &paired); err != nil || paired["state"] != "paired" {
		t.Fatalf("the poll after the press: %s", a.Body)
	}
	cid, _ := paired["id"].(string)
	if c := v.S.Caller(cid); c == nil || c.Name != "Phone" || c.Kind != "phone" {
		t.Fatalf("the press left no caller behind: %q", cid)
	}
	v.S.drop()

	// §9's list, with the caller that asked named as `you`, and §9's removal.
	if a := ask(mgr, http.MethodGet, "/api/v1/paired", nil); a.Status != 200 ||
		!strings.HasPrefix(string(a.Body), `{"max":8,"you":"`+mgr.ID+`","callers":[{"id":"`+mgr.ID+`"`) ||
		!strings.Contains(string(a.Body), `"id":"`+cid+`"`) {
		t.Errorf("the list: %d %s", a.Status, a.Body)
	}
	if a := ask(mgr, http.MethodPost, "/api/v1/paired/remove", []byte(`{"id":"`+cid+`"}`)); string(a.Body) !=
		`{"removed":"`+cid+`"}` {
		t.Errorf("removal: %d %s", a.Status, a.Body)
	}
	if a := ask(mgr, http.MethodPost, "/api/v1/paired/remove", []byte(`{"id":"`+cid+`"}`)); a.Status != 404 ||
		!strings.Contains(string(a.Body), "no_such_caller") {
		t.Errorf("removing it twice: %d %s, want 404 no_such_caller", a.Status, a.Body)
	}

	// §5's key, as one answer: the id, the type, the scopes back in their names, and a wrap that
	// unwraps to the secret the session holds.
	a = ask(mgr, http.MethodPost, "/api/v1/keys",
		[]byte(`{"name":"kiosk","type":"signed","scopes":["read","settings"]}`))
	if a.Status != 200 {
		t.Fatalf("keys: %d %s", a.Status, a.Body)
	}
	var minted map[string]any
	if err := json.Unmarshal(a.Body, &minted); err != nil {
		t.Fatalf("keys' body is not JSON: %s", a.Body)
	}
	if minted["type"] != "signed" || strings.Join(anyStrings(minted["scopes"]), ",") != "read,settings" {
		t.Errorf("keys = %s", a.Body)
	}
	k := v.S.Caller(minted["id"].(string))
	if k == nil || k.Kind != "key" {
		t.Fatalf("the minted key is not in the list")
	}

	// A target the table does not name is not this package's route, and a route of another class is
	// the device's own to answer.
	for _, tc := range []struct{ method, target string }{
		{http.MethodGet, "/api/v1/nothing"},
		{http.MethodPost, "/api/v1/status"},
		{http.MethodGet, "/api/v1/control/show"},
	} {
		d := v.Gate(signed(v, mgr, tc.method, tc.target, nil))
		if d.Err == nil || d.Err.Code != "forbidden" || d.Class != ClassNever {
			t.Errorf("%s %s: %+v, want the fail-closed class and its refusal", tc.method, tc.target, d)
		}
		if _, ok := v.Respond(d, signed(v, mgr, tc.method, tc.target, nil)); ok {
			t.Errorf("%s %s: Respond took a NEVER route", tc.method, tc.target)
		}
	}
}

// anyStrings is a JSON array of names as a slice, for the one assertion that reads better with it.
func anyStrings(v any) []string {
	out := []string{}
	if l, ok := v.([]any); ok {
		for _, s := range l {
			if str, ok := s.(string); ok {
				out = append(out, str)
			}
		}
	}
	return out
}

// served is an orb made of this package's two halves: the gate in front of the routes it owns, and
// the device's own answers behind it. internal/orbfake's ServeHTTP is the same three lines.
func served(v *Verifier, own func(http.ResponseWriter, *http.Request)) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var body []byte
		if r.Body != nil {
			body, _ = io.ReadAll(io.LimitReader(r.Body, BodyMax+1))
		}
		q := RequestOf(r, body, false, false)
		d := v.Gate(q)
		if d.Err != nil {
			a := AnswerFor(d.Err)
			w.Header().Set("Cache-Control", "no-store")
			for k, val := range a.Header {
				w.Header().Set(k, val)
			}
			w.WriteHeader(a.Status)
			w.Write(a.Body)
			return
		}
		if a, ok := v.Respond(d, q); ok {
			w.Header().Set("Cache-Control", "no-store")
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(a.Status)
			w.Write(a.Body)
			return
		}
		own(w, r)
	})
}

// TestPairOverLAN is §3 end to end through a socket: PairOverLAN against a server made of this
// package, with the glass answered by the same hooks a fake's flag uses. It is also the only test
// of the client half, and of §4's one retry on an orb whose clock is 600 s behind.
func TestPairOverLAN(t *testing.T) {
	v, now := newTestVerifier(t, 1763450000)
	g := &aGlass{}
	v.Glass = g
	logged := make(chan string, 8)
	own := func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/api/v1/status" {
			w.Header().Set("Content-Type", "application/json")
			fmt.Fprintf(w, `{"mac":"AABBCCDDEEFF","fw":"2.5.0","auth":1,"boot":%q,"epoch":%d}`,
				v.Boot(), *now)
			return
		}
		if r.URL.Path == "/api/v1/config" {
			w.Header().Set("Content-Type", "application/json")
			io.WriteString(w, `{"tz":"UTC"}`)
			return
		}
		http.NotFound(w, r)
	}
	srv := httptest.NewServer(http.NotFoundHandler())
	defer srv.Close()
	base := srv.URL
	// The name check is about the address the orb listens on, and a test server gets its own port.
	host, port, _ := strings.Cut(strings.TrimPrefix(base, "http://"), ":")
	v.Hosts = []string{host}
	v.Port, _ = strconv.Atoi(port)
	srv.Config.Handler = served(v, own)

	// The glass hook: the code appears, the test reads it off the orb's own API and presses.
	done := make(chan struct{})
	go func() {
		defer close(done)
		for {
			if code, name, ok := v.PairOnGlass(); ok {
				if !strings.HasPrefix(name, "Test") {
					t.Errorf("the card is for %q", name)
				}
				select {
				case logged <- code:
				default:
				}
				if e := v.PairKnob(true); e != nil {
					t.Errorf("the press: %v", e)
				}
				return
			}
			runtime.Gosched()
		}
	}()

	onCode := make(chan string, 1)
	p, err := PairOverLAN(context.Background(), base, "Test Phone", "phone", func(code string) {
		onCode <- code
	})
	if err != nil {
		t.Fatalf("PairOverLAN: %v", err)
	}
	<-done
	if len(p.ID) != IDHex || len(p.CallerID) != IDHex || len(p.Secret) != 32 ||
		p.Kind != "phone" || p.Name != "Test Phone" {
		t.Fatalf("the pairing is not what §3 hands back: %+v", p)
	}
	shown, seen := <-logged, <-onCode
	if shown != seen {
		t.Errorf("the caller saw %s, the glass showed %s", seen, shown)
	}
	if _, _, ok := v.LastPairing(); !ok {
		t.Errorf("the fake has no record of what its glass showed")
	}

	c := NewClient(base)
	c.ID = p.CallerID
	c.Secret = p.Secret
	if _, err := c.Status(); err != nil {
		t.Fatalf("Status: %v", err)
	}
	if c.Clock.Boot != v.Boot() {
		t.Errorf("the client synced %q, the orb is %q", c.Clock.Boot, v.Boot())
	}
	code, out, err := c.Signed(http.MethodGet, "/api/v1/config", nil)
	if err != nil || code != 200 || out["tz"] != "UTC" {
		t.Fatalf("a signed GET: %d %v %v", code, out, err)
	}
	// The second send reuses nothing: a client that kept its nonce would answer itself 401.
	if code, _, err := c.Signed(http.MethodGet, "/api/v1/config", nil); err != nil || code != 200 {
		t.Fatalf("the second signed GET: %d %v", code, err)
	}
	// §4's retry: the orb's clock jumps ahead of the client's by more than the window, and the
	// stale answer is what tells the client the second it is. The route runs once, not twice.
	*now += WindowS + 120
	hits := 0
	own2 := func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/api/v1/home" {
			hits++
			w.Header().Set("Content-Type", "application/json")
			io.WriteString(w, `{"apps":["menu"]}`)
			return
		}
		own(w, r)
	}
	srv.Config.Handler = served(v, own2)
	c2 := &Client{Base: base, ID: p.CallerID, Secret: p.Secret, Clock: c.Clock}
	if code, out, err := c2.Signed(http.MethodGet, "/api/v1/home", nil); err != nil || code != 200 {
		t.Fatalf("a signed GET after the orb's clock moved: %d %v %v", code, out, err)
	}
	if hits != 1 {
		t.Errorf("the retry ran the route %d times, want once", hits)
	}
	// A caller this orb has never met is §11's first hostile case, and the answer is the table's.
	ghost := NewClient(base)
	ghost.ID = strings.Repeat("0", IDHex)
	ghost.Secret = make([]byte, 32)
	ghost.Clock = c.Clock
	if _, _, err := ghost.Signed(http.MethodPost, "/api/v1/config", []byte(`{}`)); err == nil {
		t.Errorf("an unknown caller got through")
	} else if e, ok := err.(*Err); !ok || e.Code != "unpaired" {
		t.Errorf("an unknown caller: %v, want the unpaired *Err", err)
	}
	v.FactoryReset()
	if _, _, err := c.Signed(http.MethodGet, "/api/v1/config", nil); err == nil {
		t.Errorf("a caller outliving a factory reset")
	}
}

// TestTables is the two tables against themselves: every class a route names is a class this package
// names, every row of the refusal table is reachable by name, and the lookup answers the same way the
// list does, route for route and method for method.
func TestTables(t *testing.T) {
	known := map[Class]bool{}
	for _, c := range []Class{ClassOpen, ClassCaptive, ClassPairing, ClassWifiSetup, ClassWifi,
		ClassFirmware, ClassPairAdmin, ClassControl, ClassFiles, ClassThemes, ClassApps,
		ClassSettings, ClassRead, ClassDebug, ClassNever, ClassReset, ClassPageOpen} {
		known[c] = true
	}
	seen := map[string]bool{}
	for _, r := range Routes {
		if !known[r.Class] {
			t.Errorf("the route %s %s names the class %q, which is not one", r.Method, r.Path, r.Class)
		}
		if r.Class == ClassNever {
			t.Errorf("the route %s %s is in the table and never reachable, which is what a route "+
				"the table does not name is for", r.Method, r.Path)
		}
		key := r.Method + " " + r.Path
		if seen[key] {
			t.Errorf("the table has %s twice", key)
		}
		seen[key] = true
		if got := ClassOf(r.Path, r.Method); got != r.Class {
			t.Errorf("ClassOf(%q, %q) = %q, the table says %q", r.Path, r.Method, got, r.Class)
		}
		// The query string is part of the target a caller signs and not part of the route.
		if got := ClassOf(r.Path+"?a=1&b=2", r.Method); got != r.Class {
			t.Errorf("ClassOf with a query = %q for %s", got, key)
		}
		if got := ClassOf(r.Path, strings.ToLower(r.Method)); got != r.Class {
			t.Errorf("ClassOf(%q, %q) = %q, want a method's case not to matter", r.Path, r.Method, got)
		}
	}
	// Fail closed: a target or a method the table does not name.
	for _, tc := range []struct{ method, target string }{
		{http.MethodGet, "/api/v1/nothing"},
		{http.MethodPost, "/api/v1/status"},
		{http.MethodPut, "/api/v1/config"},
		{http.MethodGet, "/api/v1/config/"},
		{http.MethodGet, "/api/v1/../factory"},
	} {
		if got := ClassOf(tc.target, tc.method); got != ClassNever {
			t.Errorf("ClassOf(%q, %q) = %q, want %q", tc.target, tc.method, got, ClassNever)
		}
	}
	codes := map[string]bool{}
	for _, r := range Refusals {
		if r.Status < 400 || r.Status > 599 {
			t.Errorf("the row %q answers %d", r.Code, r.Status)
		}
		if r.Sentence == "" || r.Sentence == r.Code || strings.ContainsAny(r.Sentence, "\"{}") {
			t.Errorf("the row %q says %q, which is not the sentence the design writes", r.Code, r.Sentence)
		}
		if codes[r.Code] {
			t.Errorf("the table has the code %q twice", r.Code)
		}
		codes[r.Code] = true
		if got := refusal(r.Code); got.Status != r.Status || got.Sentence != r.Sentence {
			t.Errorf("refusal(%q) = %+v, the table says %+v", r.Code, got, r)
		}
	}
	// The one row with two statuses, and the pair a client re-syncs on.
	if got := refusal("full"); got.Status != 409 {
		t.Errorf("`full` is a 409 where the table is asked, and %d there", got.Status)
	}
	if got := refusalStatus("full", http.StatusGone); got != 410 {
		t.Errorf("§3 step 4's race answers %d", got)
	}
	for _, name := range []string{"stale_time", "stale_boot"} {
		if !refuse(name, 1, "b").Stale() {
			t.Errorf("%q is the recoverable pair", name)
		}
	}
	for _, name := range []string{"unpaired", "bad_signature", "replayed"} {
		if refuse(name, 0, "").Stale() {
			t.Errorf("%q is not recoverable by syncing", name)
		}
	}
}

// TestReset is §3.1 and §4's factory card as the Session's machine and as the route's answer: a
// person may ask and a key may not, the one-card rule is what card_busy is, the id and the two
// minutes and the arm delay and the cancel and the erase are the five things a client can watch, and
// removing the caller that asked takes the card down with it. The clock is a knob the test turns, so
// the 1500 ms and the 120 s are measured rather than slept, and every body row goes through Gate and
// Respond so that the hostile bodies are refused by the responder that ships.
func TestReset(t *testing.T) {
	v, now := newTestVerifier(t, 1763450000)
	var ms int64 = 1763450000_000
	v.S.SetKnobClock(func() int64 { return ms })
	advance := func(d int64) { ms += d; *now += d / 1000 }
	mgr := pairCaller(t, v, "Mgr", "manager", nil)
	phone := pairCaller(t, v, "Phone", "phone", nil)
	sdk := pairCaller(t, v, "Sdk", "sdk", nil)
	key := pairKey(t, v, mgr, "control")

	// askErr and askOK are the two halves of the door a caller can stand at, and beginErr is the
	// same wall read from the pairing's side.
	askErr := func(c *Caller, code string) {
		t.Helper()
		if _, e := v.S.ResetRequest(c); e == nil || e.Code != code {
			t.Fatalf("%+v, want %s", e, code)
		}
	}
	askOK := func(c *Caller) string {
		t.Helper()
		id, e := v.S.ResetRequest(c)
		if e != nil {
			t.Fatalf("a %s asks: %v", c.Kind, e)
		}
		if _, ok := Hex(id, IDHex); !ok {
			t.Fatalf("the card id %q is not the 16 lowercase hex §3.1 says", id)
		}
		return id
	}
	beginErr := func(name, commit, code string) {
		t.Helper()
		if _, _, _, e := v.S.PairBegin(name, "phone", commit); e == nil || e.Code != code {
			t.Fatalf("PairBegin(%s): %+v, want %s", name, e, code)
		}
	}
	waitErr := func(c *Caller, id, code string) {
		t.Helper()
		if _, e := v.S.ResetWait(c, id); e == nil || e.Code != code {
			t.Fatalf("%+v, want %s", e, code)
		}
	}
	cancelErr := func(c *Caller, id, code string) {
		t.Helper()
		if e := v.S.ResetCancel(c, id); e == nil || e.Code != code {
			t.Fatalf("%+v, want %s", e, code)
		}
	}
	blank := func(what string) {
		t.Helper()
		if _, _, _, ok := v.S.ResetOnGlass(); ok {
			t.Errorf("%s leaves a card on the glass", what)
		}
	}

	// Row 1: every person kind holds the five rights §1 gives a person and may ask, and the answer
	// is the id and the two minutes §3.1 writes. §6's old list, which ruling 55 as amended rewrote,
	// excludes no kind any more.
	for _, kind := range []string{"manager", "phone", "sdk"} {
		c := pairCaller(t, v, "Extra-"+kind, kind, nil)
		if c.Scopes != PersonScopes(kind) {
			t.Errorf("%s holds %d, want the five person rights", kind, c.Scopes)
		}
		st, _, body := rst(v, c, "/api/v1/factory", []byte(`{"confirm":"ALL"}`))
		if st != 200 {
			t.Fatalf("%s asking: %d %s", kind, st, body)
		}
		id := rstField(body, "reset")
		if !rstCard(t, string(body), id) {
			t.Fatalf("%s asking: %s", kind, body)
		}
		if _, _, body := rstAt(v, c, "/api/v1/factory/cancel", id); !strings.Contains(string(body),
			`"state":"cancelled"`) {
			t.Errorf("%s cancelling: %s", kind, body)
		}
	}

	// §3.1's second wall, and it is a refusal and not an absence: a key caller is forbidden at 403,
	// the Session's own door says the same, and an unsigned request is the ordinary 401.
	// A bearer key authenticates by its header and not by a signature, so that is how the row sends
	// it: §8's step 5 is where a key's road to the factory door ends.
	bear := at(http.MethodPost, "/api/v1/factory", testHost)
	bear.Body = []byte(`{"confirm":"ALL"}`)
	bear.ContentType = "application/json"
	bear.ContentLen = int64(len(bear.Body))
	bear.Headers.Set("Authorization", BearerHeader(key.ID, key.Secret))
	if st, _, body := rstOf(v, bear); st != 403 || !strings.Contains(string(body), `"code":"forbidden"`) {
		t.Errorf("a bearer key at the factory door: %d %s, want forbidden", st, body)
	}
	// The responder keeps the same wall the gate does, and the test says so at the responder: §3.1's
	// second half is about the door, not only about the road to it.
	if a, _ := v.Respond(Verdict{Caller: key, Class: ClassReset}, signed(v, key, http.MethodPost,
		"/api/v1/factory", []byte(`{"confirm":"ALL"}`))); a.Status != 403 ||
		!strings.Contains(string(a.Body), `"code":"forbidden"`) {
		t.Errorf("a key at the responder's factory door: %d %s, want forbidden", a.Status, a.Body)
	}
	askErr(key, "forbidden")
	askErr(nil, "forbidden")
	if st, _, body := rst(v, nil, "/api/v1/factory", []byte(`{"confirm":"ALL"}`)); st != 401 ||
		!strings.Contains(string(body), `"code":"unpaired"`) {
		t.Errorf("nobody at the factory door: %d %s, want unpaired", st, body)
	}

	// Row 1, at the door itself: the wait answers confirm, the glass says who asked, and §4's by-id
	// rule means a second caller's wait for the first caller's card is no_reset and not a lie.
	card1 := askOK(phone)
	if st, e := v.S.ResetWait(phone, card1); e != nil || st != "confirm" {
		t.Errorf("the requester's own wait: %q %v, want confirm", st, e)
	}
	if name, kind, st, ok := v.S.ResetOnGlass(); !ok || st != "confirm" || name != "Phone" || kind != "phone" {
		t.Errorf("the glass names the caller that asked: %q %q %q %v", name, kind, st, ok)
	}
	waitErr(mgr, card1, "no_reset")
	waitErr(phone, strings.Repeat("0", IDHex), "no_reset")

	// Row 2 and row 5, the two halves of one card on the glass: a second request is card_busy, a
	// pairing is card_busy too, and the dead reveal below is the no_pairing §8's table says because a
	// pairing that was never begun is not a card of either kind.
	askErr(mgr, "card_busy")
	beginErr("Later", CommitHex([]byte("later")), "card_busy")
	if e := v.S.PairReveal("0123456789abcdef", strings.Repeat("ab", 32)); e == nil || e.Code != "no_pairing" {
		t.Fatalf("the dead reveal: %+v, want no_pairing", e)
	}
	// Row 5: the wall is the same from the pairing's side, so the reset card comes down first and the
	// only thing left standing is a pairing at the confirm stage the knob answers.
	if e := v.S.ResetCancel(phone, card1); e != nil {
		t.Fatalf("the requester's cancel: %v", e)
	}
	blank("the cancel")
	pkLate, lperr := NewKeyPair()
	if lperr != nil {
		t.Fatalf("NewKeyPair: %v", lperr)
	}
	pid, _, _, berr := v.S.PairBegin("Late", "phone", CommitHex(pkLate.Public))
	if berr != nil {
		t.Fatalf("the pairing begins: %v", berr)
	}
	if e := v.S.PairReveal(pid, hex.EncodeToString(pkLate.Public)); e != nil {
		t.Fatalf("the pairing reveals: %v", e)
	}
	askErr(mgr, "card_busy")
	// Over a pairing card the refusal keeps its old name, which is the pair's own §8 row and not the
	// new one: one glass, and the answer says which card is on it.
	beginErr("Later", CommitHex([]byte("later")), "pairing_busy")
	if e := v.S.PairKnob(false); e != nil {
		t.Fatalf("a turn cancels the pairing card: %v", e)
	}
	card2 := askOK(mgr) // and the wall came down with the card that raised it

	// Row 6: the two routes the id is good for, over the wire, from the requester's own hand.
	if st, state, body := rstAt(v, mgr, "/api/v1/factory/wait", card2); st != 200 || state != "confirm" {
		t.Errorf("the wait: %d %s, want confirm", st, body)
	}
	// Those routes take exactly the one body, whatever the card's own state is.
	for _, body := range []string{`{}`, `{"reset":"zzzzzzzzzzzzzzzz"}`, `{"reset":"0123456789abcdef","x":1}`,
		`{"reset":"0123456789ABCDEF"}`} {
		if st, _, out := rst(v, mgr, "/api/v1/factory/wait", []byte(body)); st != 400 ||
			!strings.Contains(string(out), `"code":"bad_request"`) {
			t.Errorf("the wait's body %s: %d %s, want bad_request", body, st, out)
		}
		if st, _, out := rst(v, mgr, "/api/v1/factory/cancel", []byte(body)); st != 400 ||
			!strings.Contains(string(out), `"code":"bad_request"`) {
			t.Errorf("the cancel's body %s: %d %s, want bad_request", body, st, out)
		}
	}
	// A well-formed id that is not this caller's card is no_reset, which is §4's other half; and the
	// cancel is the end of the card, so a second cancel of the same id is the same answer.
	cancelErr(mgr, strings.Repeat("f", IDHex), "no_reset")
	if st, state, body := rstAt(v, mgr, "/api/v1/factory/cancel", card2); st != 200 || state != "cancelled" {
		t.Errorf("the cancel over the wire: %d %s, want cancelled", st, body)
	}
	if st, _, body := rstAt(v, mgr, "/api/v1/factory/cancel", card2); st != 410 ||
		!strings.Contains(string(body), `"code":"no_reset"`) {
		t.Errorf("the second cancel: %d %s, want no_reset", st, body)
	}
	blank("the cancel")

	// Row 4: the two minutes are the card's and not the caller's, and the removal of the caller that
	// asked takes the card down with it — by id, and so not by luck of the list's order.
	card3 := askOK(sdk)
	advance(int64(ResetTTLS+1) * 1000)
	waitErr(sdk, card3, "no_reset")
	blank("the expiry")
	card4 := askOK(sdk) // the expiry is the card's and not the caller's
	if e := v.S.Remove(sdk.ID); e != nil {
		t.Fatalf("Remove: %v", e)
	}
	blank("the requester's removal")
	waitErr(sdk, card4, "no_reset")
	// The last row of the waiting state: a cancel for an id that is nobody's card is no_reset, and the
	// cancel of the caller's own card leaves the glass blank for whoever asks next.
	cardP := askOK(phone)
	cancelErr(phone, strings.Repeat("e", IDHex), "no_reset")
	if e := v.S.ResetCancel(phone, cardP); e != nil {
		t.Fatalf("the cancel of the card that is up: %v", e)
	}

	// Row 3, the part the glass is for: the press before the arm delay is neither a yes nor a no,
	// the press at the delay is the yes, and from there the card is the point of no return — the
	// wait says resetting, the cancel is too_late, and nothing else may ask for anything.
	card5 := askOK(mgr)
	advance(ResetArmMs - 1)
	if v.S.ResetKnob(true) {
		t.Errorf("the press at %d ms is neither a yes nor a no", ResetArmMs-1)
	}
	if name, kind, st, ok := v.S.ResetOnGlass(); !ok || st != "confirm" || name != "Mgr" || kind != "manager" {
		t.Errorf("the ignored press left %q %q %q %v", name, kind, st, ok)
	}
	advance(1)
	if !v.S.ResetKnob(true) {
		t.Errorf("the press at exactly %d ms confirms", ResetArmMs)
	}
	if st, e := v.S.ResetWait(mgr, card5); e != nil || st != "resetting" {
		t.Errorf("the wait after the press: %q %v, want resetting", st, e)
	}
	if _, _, body := rstAt(v, mgr, "/api/v1/factory/cancel", card5); !strings.Contains(string(body),
		`"code":"too_late"`) {
		t.Errorf("the cancel after the press: %s, want too_late", body)
	}
	askErr(phone, "card_busy")
	if _, _, _, e := v.S.PairBegin("Late", "phone", CommitHex([]byte("late4"))); e == nil ||
		e.Code != "card_busy" {
		t.Errorf("a pairing over a confirming card: %+v, want card_busy", e)
	}
	// A confirming card is final: the two minutes are a waiting card's life and not this one's, and
	// the card the design says the boot ends with is the only thing that takes it off the glass.
	advance(2 * 60 * 1000)
	if st, e := v.S.ResetWait(mgr, card5); e != nil || st != "resetting" {
		t.Errorf("the wait after the TTL on a confirming card: %q %v, want resetting", st, e)
	}
	// The wipe is the end of the card and of every caller, and the door is the same door after it.
	v.S.FactoryReset()
	if _, _, _, ok := v.S.ResetOnGlass(); ok {
		t.Errorf("the wipe leaves a card on the glass")
	}
	// The gate is what knows the caller list, and the wipe took the list with it: the very request
	// mgr made a moment ago is the 401 unpaired §8's step 6 answers with.
	if st, _, body := rst(v, mgr, "/api/v1/factory", []byte(`{"confirm":"ALL"}`)); st != 401 ||
		!strings.Contains(string(body), `"code":"unpaired"`) {
		t.Errorf("a caller outliving the wipe: %d %s, want unpaired", st, body)
	}
	again := pairCaller(t, v, "Again", "manager", nil)
	if _, e := v.S.ResetRequest(again); e != nil {
		t.Errorf("the factory is not changed by a wipe: %v", e)
	}

	// §4's four new rows, at the statuses the table gives them and in the order the C table keeps
	// them, and the row §8 loses is gone from the table — which the full order below pins: an
	// order check that passes is a row-set check, and it cannot be written without naming what
	// the amendment deleted.
	order := []string{"wrong_host", "unpaired", "stale_boot", "stale_time", "bad_signature", "replayed",
		"forbidden", "card_busy", "no_reset", "too_late", "reset_on_glass", "confirm_on_glass",
		"busy", "slow_down",
		"too_large", "bad_request", "json_only", "full", "pairing_busy", "no_pairing", "bad_commit",
		"bad_key", "no_such_caller", "no_such_app", "not_walkable", "pairing_on_glass",
		"not_app_on_glass", "not_armed",
		"page_closed", "no_page", "sd_busy", "no_address", // page-auth §3.3, appended
		"paired_before_owner_change", // BF §12.1 (bf-v191-bench-fixes-firmware.md), appended
		"keys_off",                   // v1.9.8: the API-key switch off, appended
		"no_invite", "bad_proof"}     // wm-design §2.4 (W4's invites), appended
	if len(Refusals) != len(order) {
		t.Fatalf("the table has %d rows, K2b's, ki-1's, page-auth's and BF §12's leave %d", len(Refusals), len(order))
	}
	byName := map[string]Refusal{}
	for i, r := range Refusals {
		byName[r.Code] = r
		if r.Code != order[i] {
			t.Errorf("row %d is %q, K2b's table says %q", i, r.Code, order[i])
		}
	}
	for _, tc := range []struct {
		name   string
		status int
		say    string
	}{
		{"card_busy", 409, "another request is waiting on the orb's screen"},
		{"no_reset", 410, "that factory reset is not waiting any more"},
		{"too_late", 409, "the orb is already erasing itself"},
		{"reset_on_glass", 409, "a factory reset is waiting on the orb's screen"},
		{"confirm_on_glass", 409, "a confirmation is waiting on the orb's screen"},
	} {
		got := refuse(tc.name, 0, "")
		if got.Status != tc.status || got.Say != tc.say {
			t.Errorf("%s: %d %q, want %d %q", tc.name, got.Status, got.Say, tc.status, tc.say)
		}
		if in, ok := byName[tc.name]; !ok || in.Status != tc.status || in.Sentence != tc.say {
			t.Errorf("%s is not the row §4 writes: %+v", tc.name, in)
		}
	}
	// The three factory routes are RESET, and RESET is a class the tables know.
	for _, path := range []string{"/api/v1/factory", "/api/v1/factory/wait", "/api/v1/factory/cancel"} {
		if got := ClassOf(path, http.MethodPost); got != ClassReset {
			t.Errorf("ClassOf(%q, POST) = %q, want RESET", path, got)
		}
		if got := ClassOf(path, http.MethodGet); got != ClassNever {
			t.Errorf("%s by GET is not the route's method: %q", path, got)
		}
	}
	// The class is the wall and the kind is the key to it: a person passes, and the phone is a person
	// the way ruling 55 as amended writes it. The key is the second wall §1 raises.
	for _, c := range []*Caller{mgr, phone, again} {
		if !Allowed(c, ClassReset) {
			t.Errorf("Allowed(%s, RESET) = false, and a person is a person", c.Kind)
		}
	}
	if Allowed(key, ClassReset) {
		t.Errorf("a key at the RESET door: want the wall §1's second half is")
	}
}

// rstOf is the wire's whole exchange for one request: the gate's verdict, and the responder's
// answer for the door that verdict says the request reached.
func rstOf(v *Verifier, r *Request) (int, string, []byte) {
	d := v.Gate(r)
	if d.Err != nil {
		return d.Err.Status, "", RefusalBody(d.Err)
	}
	a, _ := v.Respond(d, r)
	return a.Status, rstField(a.Body, "state"), a.Body
}

// rst is one route over the wire, signature and all. A nil caller is an unsigned request, which the
// gate answers before the responder ever sees a body.
func rst(v *Verifier, c *Caller, path string, body []byte) (int, string, []byte) {
	if c == nil {
		r := at(http.MethodPost, path, testHost)
		r.Body = body
		r.ContentType = "application/json"
		r.ContentLen = int64(len(body))
		return rstOf(v, r)
	}
	return rstOf(v, signed(v, c, http.MethodPost, path, body))
}

// rstPlain is the same request with a Content-Type that is not JSON, which is the form post's shape.
func rstPlain(v *Verifier, c *Caller, path string, body []byte) (int, string, []byte) {
	r := signed(v, c, http.MethodPost, path, body)
	r.ContentType = "text/plain"
	return rstOf(v, r)
}

// rstAt is the wait or the cancel with the one body those routes take.
func rstAt(v *Verifier, c *Caller, path, id string) (int, string, []byte) {
	body := []byte(`{}`)
	if id != "" {
		body = []byte(`{"reset":"` + id + `"}`)
	}
	return rst(v, c, path, body)
}

// rstCard is §3.1's answer for the request route: the confirming state, the id and the two minutes.
func rstCard(t *testing.T, body, id string) bool {
	t.Helper()
	if !strings.Contains(body, `"state":"confirm"`) || !strings.Contains(body, `"expires":120`) {
		t.Errorf("%s, want the confirm state and the 120 s", body)
		return false
	}
	if _, ok := Hex(id, IDHex); !ok { // Hex is the lowercase check as much as the length one
		t.Errorf("reset %q is not the 16 lowercase hex §3.1 says", id)
		return false
	}
	return true
}

// rstField is the little JSON reader the rows need: one top-level key's value, as a string.
func rstField(body []byte, key string) string {
	var m map[string]json.RawMessage
	if err := json.Unmarshal(body, &m); err != nil {
		return ""
	}
	raw, ok := m[key]
	if !ok {
		return ""
	}
	var s string
	if err := json.Unmarshal(raw, &s); err == nil {
		return s
	}
	return string(raw)
}

// TestConfirmSlot is ki-1's contract read at the Session: the one card, the guards that refuse a second
// question while it stands, and the two orderings the firmware's own guards keep — a reset that
// outranks an ask, and a dead pairing that stops blocking one.
func TestConfirmSlot(t *testing.T) {
	v, clk := newTestVerifier(t, 1763450000)
	s := v.S
	const body = "Install firmware v1.9.0 over v1.8.3? Press the knob to allow. Turn it to cancel."
	commit := strings.Repeat("ab", 32) // 64 hex: a commitment this route cannot tell from a real one
	if _, _, ok := s.ConfirmOnGlass(); ok {
		t.Fatal("a fresh session has no card on the glass")
	}
	if !s.ConfirmBegin("OLDER FIRMWARE", body) {
		t.Fatal("an empty slot, an empty orb: the ask is refused")
	}
	title, got, ok := s.ConfirmOnGlass()
	if !ok || title != "OLDER FIRMWARE" || got != body {
		t.Errorf("the getter lost the card's words: %q %q", title, got)
	}
	if s.ConfirmBegin("SAME RELEASE", body) {
		t.Error("a second card went up on top of the first")
	}
	s.ConfirmEnd()
	if _, _, ok := s.ConfirmOnGlass(); ok {
		t.Error("ConfirmEnd left a card up")
	}
	s.ConfirmEnd() // twice is the same no the C's hide gives twice
	if !s.ConfirmBegin("SAME RELEASE", body) {
		t.Fatal("the slot is not reusable after the first card came down")
	}
	s.ConfirmEnd()

	// The words a card can carry: both lines, at the exact ceilings the firmware's arrays
	// measure, and nothing at all outside them. A blank line would render as a knob owning an
	// empty screen.
	for _, tc := range []struct {
		title, body string
		ok          bool
		why         string
	}{
		{"", body, false, "no title"},
		{"T", "", false, "no body"},
		{strings.Repeat("A", 15), body, true, "ORB_CONFIRM_TITLE_MAX, 15"},
		{strings.Repeat("A", 16), body, false, "one over"},
		{"T", strings.Repeat("b", 160), true, "ORB_CONFIRM_BODY_MAX, 160"},
		{"T", strings.Repeat("b", 161), false, "one byte over"},
		// The firmware's longest sentence, with both stamps at their 20-character clamp, fits.
		{"FIRMWARE", "Install firmware " + strings.Repeat("9", 20) + "? This orb can't tell if it is newer than " +
			strings.Repeat("8", 20) + ". Press the knob to allow. Turn it to cancel.", true, "the longest card the fake raises"},
	} {
		if got := s.ConfirmBegin(tc.title, tc.body); got != tc.ok {
			t.Errorf("ConfirmBegin(%q, %d of body) = %v, want %v (%s)",
				tc.title, len(tc.body), got, tc.ok, tc.why)
		}
		s.ConfirmEnd()
	}

	// A stamp with a NUL in it is the C's snprintf stopping there, and the card is the prefix.
	if !s.ConfirmBegin("OLDER\x00FIRMWARE", body+"\x00more") {
		t.Fatal("the ask that carries a NUL is refused outright")
	}
	if title, got, _ = s.ConfirmOnGlass(); title != "OLDER" || got != body {
		t.Errorf("the NUL cut to the wrong place: %q %q", title, got)
	}
	s.ConfirmEnd()

	// A pairing in flight is glass in use.
	if _, _, _, e := s.PairBegin("desk", "manager", commit); e != nil {
		t.Fatalf("PairBegin: %v", e)
	}
	if s.ConfirmBegin("OLDER FIRMWARE", body) {
		t.Error("the confirm card went up over a pairing that has not been revealed")
	}
	*clk += RevealS + 1 // the pairing dies, and the ask goes up in its place
	if !s.ConfirmBegin("OLDER FIRMWARE", body) {
		t.Fatal("a dead pairing still refused the card")
	}
	if _, _, ok := s.ConfirmOnGlass(); !ok {
		t.Fatal("the card that replaced a dead pairing is not on the glass")
	}
	s.ConfirmEnd()

	// An answered pairing is glass let go: the card is off the screen the moment the press lands,
	// so the ask goes up over the record the pairing left behind. Handshake by hand, because the
	// helper reads the pair record out of the session and so ends the state this looks at.
	pk, err := NewKeyPair()
	if err != nil {
		t.Fatalf("NewKeyPair: %v", err)
	}
	pid, _, _, e := s.PairBegin("phone", "phone", CommitHex(pk.Public))
	if e != nil {
		t.Fatalf("PairBegin: %v", e)
	}
	if e := s.PairReveal(pid, hex.EncodeToString(pk.Public)); e != nil {
		t.Fatalf("PairReveal: %v", e)
	}
	if s.ConfirmBegin("OLDER FIRMWARE", body) { // pConfirm: the code is on the glass
		t.Error("the confirm card went up over a pairing the knob has not answered")
	}
	if e := s.PairKnob(true); e != nil {
		t.Fatalf("PairKnob: %v", e)
	}
	if _, _, ok := s.PairOnGlass(); ok {
		t.Fatal("the press left the pairing card on the glass")
	}
	if !s.ConfirmBegin("OLDER FIRMWARE", body) {
		t.Error("a finished pairing still refused the confirm card")
	}
	if _, _, ok := s.ConfirmOnGlass(); !ok {
		t.Fatal("the card that replaced a finished pairing is not on the glass")
	}
	s.ConfirmEnd()

	// The caller that handshake made is what §3.2's reset door asks for: read off the list, since
	// the helper that pairs and waits would take the pair record out of the session as it goes.
	var phone *Caller
	for _, p := range s.Paired() {
		if p.Name == "phone" {
			phone = s.Caller(p.ID)
		}
	}
	if phone == nil {
		t.Fatal("the handshake left no phone on the list")
	}
	// The reset's three shapes: waiting, armed, gone. And the one-card rule as item 4 writes it:
	// the reset that arrives second is the one refused, and the card it lost to stays up — a route
	// that hid a card it never raised would answer this caller's next request with a different
	// wall than the glass shows.
	if !s.ConfirmBegin("OLDER FIRMWARE", body) {
		t.Fatal("the ask under the reset did not go up")
	}
	if _, e := s.ResetRequest(phone); e == nil || e.Code != "card_busy" {
		t.Errorf("a reset under the confirm card: %v, want card_busy", e)
	}
	if _, _, ok := s.ConfirmOnGlass(); !ok {
		t.Error("the refused reset took the confirm card down, which is not its slot to clear")
	}
	if _, _, _, ok := s.ResetOnGlass(); ok {
		t.Error("the refused reset raised a reset card of its own")
	}
	// The key wall is still the first wall: ki-1's card did not give a key a seat at the reset
	// door, whatever the glass is doing. The card from a moment ago is still the one standing.
	if _, _, _, _, ke := s.Keys(phone, strings.Repeat("b", NonceHex), "bench", "signed",
		[]string{"read"}); ke != nil {
		t.Fatalf("Keys: %v", ke)
	}
	var key *Caller
	for _, p := range s.Paired() {
		if c := s.Caller(p.ID); c != nil && c.Kind == "key" {
			key = c
		}
	}
	if key == nil {
		t.Fatal("the key mint is not on the list")
	}
	if s.ConfirmBegin("SAME RELEASE", body) {
		t.Fatal("a second ask went up over the card the reset just lost to")
	}
	if _, e := s.ResetRequest(key); e == nil || e.Code != "forbidden" {
		t.Errorf("a key asking for a reset under a confirm card: %v, want forbidden", e)
	}
	if _, _, ok := s.ConfirmOnGlass(); !ok {
		t.Error("the forbidden request took the confirm card down, which is not its to take")
	}
	s.ConfirmEnd()
	if _, e := s.ResetRequest(phone); e != nil {
		t.Fatalf("the confirm card out of the way, the reset is refused too: %v", e)
	}
	if s.ConfirmBegin("OLDER FIRMWARE", body) {
		t.Error("the confirm card went up over a reset that is waiting")
	}
	if s.ResetKnob(true) { // too soon: the arm delay ignores it, the card waits on
		t.Fatal("the press landed inside the arm delay")
	}
	if s.ConfirmBegin("OLDER FIRMWARE", body) {
		t.Error("an armed reset let the confirm card up")
	}
	// A turned-down reset is the third way the glass frees: the card is gone, so the ask is back.
	if s.ResetKnob(false) {
		t.Fatal("the turn reported a confirmation")
	}
	if !s.ConfirmBegin("OLDER FIRMWARE", body) {
		t.Error("a cancelled reset still refused the confirm card")
	}
	s.ConfirmEnd()
	if _, e := s.ResetRequest(phone); e != nil {
		t.Fatalf("the second reset request: %v", e)
	}
	*clk += ResetArmMs/1000 + 1
	if !s.ResetKnob(true) {
		t.Fatal("the press after the arm delay did not confirm")
	}
	if s.ConfirmBegin("OLDER FIRMWARE", body) {
		t.Error("the confirm card went up over a reset that is erasing")
	}
	// Item 7 is the point of the whole shape: the card is not the factory reset's to clear, because
	// the wipe holds the lock the card's own guard takes. A confirmed reset is the wipe's own to
	// finish, and once it has, the ask that was refused under it goes up — and a second wipe
	// arriving under that ask leaves it standing. A FactoryReset that reached for the confirm slot
	// would self-deadlock right here rather than return.
	s.FactoryReset()
	if _, _, _, ok := s.ResetOnGlass(); ok {
		t.Error("the wipe left its own reset card standing")
	}
	if !s.ConfirmBegin("FIRMWARE", body) {
		t.Error("the wipe left the reset card's slot occupied as well")
	}
	s.FactoryReset()
	if title, _, ok := s.ConfirmOnGlass(); !ok || title != "FIRMWARE" {
		t.Error("FactoryReset cleared the confirm card, which is §2.3's whole rule")
	}
	if len(s.Paired()) != 0 {
		t.Error("the wipe left callers behind")
	}

	// Item 3 and its position: PairBegin answers card_busy over a confirm card — the same row a
	// reset card answers, and checked at the same place, ahead of pairing_busy — and pairs once the
	// card is down. (A confirm card and a live pairing never co-exist in this mirror, which is the
	// guard's own point: the second ask of the two is the one refused.)
	if _, _, _, e := s.PairBegin("guest", "sdk", commit); e == nil || e.Code != "card_busy" {
		t.Errorf("a begin over the card the second wipe lost to: %v, want card_busy", e)
	}
	s.ConfirmEnd()
	if _, _, _, e := s.PairBegin("desk", "manager", commit); e != nil {
		t.Errorf("after ConfirmEnd the pairing is refused too: %v", e)
	}
}

// TestControlRefusesConfirmCard is ki-1's contract item 11: the two control doors K2b built for the
// pairing and reset cards read the confirm card too, and answer it with the row item 5 adds for it.
func TestControlRefusesConfirmCard(t *testing.T) {
	v, _ := newTestVerifier(t, 1763450000)
	g := &aGlass{}
	v.Glass = g
	phone := pairCaller(t, v, "phone", "phone", nil)
	const body = "Install firmware v1.9.0 over v1.8.3? Press the knob to allow. Turn it to cancel."

	ask := func(path, body string) Answer {
		return respond(t, v, signed(v, phone, http.MethodPost, path, []byte(body)))
	}
	if a := ask("/api/v1/control/show", `{"slug":"pomodoro"}`); a.Status != 200 {
		t.Fatalf("the door is shut before any card: %d %s", a.Status, a.Body)
	}
	if !v.S.ConfirmBegin("OLDER FIRMWARE", body) {
		t.Fatal("the card did not go up")
	}
	for _, tc := range []struct{ path, body string }{
		{"/api/v1/control/show", `{"slug":"carousel"}`},
		{"/api/v1/control/knob", `{"press":true}`},
	} {
		a := ask(tc.path, tc.body)
		_, _, tok := v.S.ConfirmOnGlass()
		t.Logf("after %s: status=%d body=%s slot ok=%t", tc.path, a.Status, a.Body, tok)
		if a.Status != 409 || !strings.Contains(string(a.Body), `"confirm_on_glass"`) ||
			!strings.Contains(string(a.Body), "a confirmation is waiting on the orb's screen") {
			t.Errorf("%s under the confirm card = %d %s", tc.path, a.Status, a.Body)
		}
	}
	if len(g.shown) != 1 {
		t.Errorf("the show that was refused reached the glass: %v", g.shown)
	}
	v.S.ConfirmEnd()
	if a := ask("/api/v1/control/show", `{"slug":"pomodoro"}`); a.Status != 200 {
		t.Errorf("with the card down the door sticks shut: %d %s", a.Status, a.Body)
	}

	// The order the two cards reach the door in, which is the order they reach the glass in: the
	// confirm card is standing, so the reset that arrives second is the one refused and the door
	// still answers with the card that is actually up.
	v.S.ConfirmBegin("OLDER FIRMWARE", body)
	if _, e := v.S.ResetRequest(phone); e == nil || e.Code != "card_busy" {
		t.Fatalf("a reset under the confirm card: %v, want card_busy", e)
	}
	if a := ask("/api/v1/control/knob", `{"press":true}`); a.Status != 409 ||
		!strings.Contains(string(a.Body), `"confirm_on_glass"`) {
		t.Errorf("the door read the wrong card: %d %s", a.Status, a.Body)
	}
	// And the other way round: with the reset card up, the ask that arrives second never goes up,
	// so the door's answer is the reset card's own sentence rather than the new row's.
	v.S.ConfirmEnd()
	if _, e := v.S.ResetRequest(phone); e != nil {
		t.Fatalf("ResetRequest: %v", e)
	}
	if v.S.ConfirmBegin("OLDER FIRMWARE", body) {
		t.Fatal("the ask that lost to a reset went up anyway")
	}
	a := ask("/api/v1/control/knob", `{"press":true}`)
	if a.Status != 409 || !strings.Contains(string(a.Body), `"reset_on_glass"`) {
		t.Errorf("the reset card's own refusal came back as: %d %s", a.Status, a.Body)
	}
}

// TestReplayStorePerCaller is F17 (bench integration-7): one 96-slot store for the whole orb, live
// for the 300 s window, filled under ordinary polling and then refused every signed caller with 429
// busy. The store is now per caller and evicts under a floor: 8 callers at 1 request a second for
// two windows are never refused, every replay inside the window still is (stored or evicted), and
// one caller's flood leaves the others alone.
func TestReplayStorePerCaller(t *testing.T) {
	const t0 = 1763450000
	v, now := newTestVerifier(t, t0)
	var cs []*Caller
	for i := 0; i < MaxCallers; i++ {
		cs = append(cs, pairCaller(t, v, fmt.Sprintf("Caller %d", i), "manager", nil))
	}
	type sent struct {
		at    int64
		nonce string
	}
	log := map[int][]sent{}
	for s := int64(0); s < 2*WindowS+30; s++ {
		*now = t0 + s
		for i, c := range cs {
			n := freshNonce(t)
			if d := v.Gate(signedAt(v, c, http.MethodGet, "/api/v1/apps", nil, *now, n)); d.Err != nil {
				t.Fatalf("second %d, caller %d: %v", s, i, d.Err)
			}
			log[i] = append(log[i], sent{*now, n})
		}
	}
	for _, age := range []int64{2, 31, 120, 250, 299} {
		for _, i := range []int{0, 3, 7} {
			x := log[i][len(log[i])-1-int(age)]
			d := v.Gate(signedAt(v, cs[i], http.MethodGet, "/api/v1/apps", nil, x.at, x.nonce))
			if d.Err == nil || d.Err.Code != "replayed" {
				t.Errorf("caller %d's request from %d s ago, sent again: %+v, want replayed", i, age, d.Err)
			}
		}
	}
	// A flood: caller 1 sends 200 a second for 10 s; the rest keep their one a second.
	var flood []sent
	busy := 0
	for s := int64(0); s < 10; s++ {
		*now = t0 + 2*WindowS + 30 + s
		for k := 0; k < 200; k++ {
			n := freshNonce(t)
			d := v.Gate(signedAt(v, cs[1], http.MethodGet, "/api/v1/apps", nil, *now, n))
			switch {
			case d.Err == nil:
				flood = append(flood, sent{*now, n})
			case d.Err.Code == "busy" && d.Err.Status == 429:
				busy++
			default:
				t.Fatalf("the flood got %v", d.Err)
			}
		}
		for i, c := range cs {
			if i == 1 {
				continue
			}
			if d := v.Gate(signed(v, c, http.MethodGet, "/api/v1/apps", nil)); d.Err != nil {
				t.Fatalf("caller %d under caller 1's flood: %v", i, d.Err)
			}
		}
	}
	if busy == 0 || len(flood) != 10*NonceSlots {
		t.Errorf("the flooder kept %d (want %d) and was busy %d times", len(flood), 10*NonceSlots, busy)
	}
	*now++
	if d := v.Gate(signed(v, cs[1], http.MethodGet, "/api/v1/apps", nil)); d.Err != nil {
		t.Fatalf("the flooder a second later: %v", d.Err)
	}
	for _, x := range flood {
		if d := v.Gate(signedAt(v, cs[1], http.MethodGet, "/api/v1/apps", nil, x.at, x.nonce)); d.Err == nil {
			t.Fatalf("a flood request from %d was accepted twice", x.at)
		}
	}
}
