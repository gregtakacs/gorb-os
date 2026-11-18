// Tests for the enforcing mode (auth.go): design §3 through §11 as a caller meets them on the wire,
// the two tables compared against the C that owns them, and §10's status additions in both modes.
//
// One thing the file cannot do is press a knob over HTTP: §3 step 3's press is a person's, and the
// route that fakes it is closed at the gate on purpose (design §7: a synthetic press while a pairing
// waits is 409). So the tests that need a confirmed pairing use the same exported hook the -autopress
// flag drives — Orb.Knob — and every answer they check is still read off the wire.

package orbfake

import (
	"bufio"
	"bytes"
	"context"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net"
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

// probe is one request against a live double, with the answer's shape already split up: the status,
// the body as the text a test compares against, the field the §8 table names under `code`, and the
// `error` sentence that goes with it.
type probe struct {
	status int
	body   string
	code   string
	say    string
	hdr    http.Header
}

func (p probe) refusal(t *testing.T, status int, code, say string) {
	t.Helper()
	if p.status != status || p.code != code || p.say != say {
		t.Errorf("answered %d code=%q error=%q, want %d %q %q (%s)",
			p.status, p.code, p.say, status, code, say, p.body)
	}
}

// refusalCodeOf and refusalErrorOf read the two fields §8's shape puts in every refusal. A body that
// is not a refusal at all answers "" for both, which is how a test says "the gate let this through".
func refusalCodeOf(body string) string { return refusalField(body, "code") }

func refusalErrorOf(body string) string { return refusalField(body, "error") }

func refusalField(body, key string) string {
	var m map[string]any
	if json.Unmarshal([]byte(body), &m) != nil {
		return ""
	}
	if s, ok := m[key].(string); ok {
		return s
	}
	return ""
}

func fieldOf(body, key string) any {
	var m map[string]any
	if json.Unmarshal([]byte(body), &m) != nil {
		return nil
	}
	return m[key]
}

// enforced is the double the gate is up on, on a listener of its own. The address is loopback and the
// mac is the fake's own default spelled out, so the mDNS name §8 step 1 admits is orb-aa11bb.local.
func enforced(t *testing.T, opts ...func(*Orb)) (*Orb, *httptest.Server) {
	t.Helper()
	f := New()
	f.SetAddress("a4cf12aa11bb", "127.0.0.1")
	for _, opt := range opts {
		opt(f)
	}
	f.Enforce(true)
	srv := httptest.NewServer(f)
	// The listener is one of the double's own names for §8 step 1, and the test's port is only
	// knowable after Serve picked it — same order a device has: the IP exists before the request.
	f.SetListener(strings.TrimPrefix(srv.URL, "http://"))
	t.Cleanup(srv.Close)
	return f, srv
}

// dial is one request as a caller sends it: the Host header is the listener's own unless the test is
// about the Host header, and the body is what it signs.
func dial(t *testing.T, srv *httptest.Server, method, path string, body []byte, hdr map[string]string) probe {
	t.Helper()
	var rd io.Reader
	if len(body) > 0 {
		rd = strings.NewReader(string(body))
	}
	req, err := http.NewRequest(method, srv.URL+path, rd)
	if err != nil {
		t.Fatal(err)
	}
	if len(body) > 0 {
		req.Header.Set("Content-Type", "application/json")
	}
	// A Host the test names is the request's own Host, not a header: net/http overrules a Host
	// header on the wire, and the §8 host check is about the wire.
	for k, v := range hdr {
		if k == "Host" {
			req.Host = v
			continue
		}
		req.Header.Set(k, v)
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	b, _ := io.ReadAll(resp.Body)
	return probe{status: resp.StatusCode, body: string(b),
		code: refusalCodeOf(string(b)), say: refusalErrorOf(string(b)), hdr: resp.Header}
}

// signedBy is one signed request: the caller's secret, this boot, and a fresh nonce every time, which
// is what makes the second call with the same headers the replay test rather than the same test twice.
func signedBy(t *testing.T, srv *httptest.Server, id string, secret []byte, method, path string, body []byte) probe {
	t.Helper()
	return signedAt(t, srv, id, secret, method, path, body, statusEpoch, orbauth.NewNonce)
}

func signedAt(t *testing.T, srv *httptest.Server, id string, secret []byte, method, path string,
	body []byte, at int64, nonce func() (string, error)) probe {
	t.Helper()
	n, err := nonce()
	if err != nil {
		t.Fatal(err)
	}
	h := orbauth.Sign(secret, method, path, body, at, n, bootOf(t, srv), id)
	hdr := h.Map()
	hdr["Content-Type"] = "application/json"
	return dial(t, srv, method, path, body, hdr)
}

func bootOf(t *testing.T, srv *httptest.Server) string {
	t.Helper()
	p := dial(t, srv, http.MethodGet, "/api/v1/status?full=1", nil, nil)
	b := fieldOf(p.body, "boot")
	s, _ := b.(string)
	if s == "" {
		t.Fatalf("status carries no boot id: %s", p.body)
	}
	return s
}

// pair is design §3 over the wire with the press arriving from the hook a hand would move. It goes
// through the exported client — orbauth.PairOverLAN — because that path is what the SDK imitates and
// what the fake must answer byte for byte; the code the callback sees is checked against the caller's
// own arithmetic, and the press is the same Orb.Knob the -autopress flag calls.
func pair(t *testing.T, srv *httptest.Server, f *Orb, name, kind string) (string, []byte) {
	t.Helper()
	var shown string
	p, err := orbauth.PairOverLAN(context.Background(), srv.URL, name, kind, func(code string) {
		shown = code
		f.Knob(true) // §3 step 3's press, from the one door a test and a flag can both open
	})
	if err != nil {
		t.Fatalf("pair %s/%s: %v", name, kind, err)
	}
	if shown != p.Code() || len(shown) != 6 {
		t.Fatalf("the glass showed %q and the caller computed %q", shown, p.Code())
	}
	if len(p.Secret) != 32 {
		t.Fatalf("the pairing left a %d-byte secret", len(p.Secret))
	}
	return p.CallerID, p.Secret
}

func TestEnforceFalseLeavesEveryK2DoorShut(t *testing.T) {
	f := New()
	f.SetAddress("a4cf12aa11bb", "127.0.0.1")
	srv := httptest.NewServer(f)
	defer srv.Close()
	method := map[string]string{"/api/v1/paired": http.MethodGet,
		"/api/v1/paired/remove": http.MethodPost, "/api/v1/control/show": http.MethodPost}
	for path, m := range method {
		p := dial(t, srv, m, path, []byte(`{"id":"0000000000000000"}`), nil)
		p.refusal(t, 401, "unpaired", "pair with this orb first")
	}
	p := dial(t, srv, http.MethodGet, "/api/v1/status", nil, nil)
	if p.status != 200 {
		t.Fatalf("status: %d %s", p.status, p.body)
	}
	if !strings.Contains(p.body, `"auth":0`) ||
		!strings.Contains(p.body, `"boot":"00000000000000000000000000000000"`) {
		t.Errorf("a double with the gate down reports %s", p.body)
	}
}

func TestPairedStatusFlagsAuthenticating(t *testing.T) {
	_, srv := enforced(t)
	p := dial(t, srv, http.MethodGet, "/api/v1/status", nil, nil)
	if p.status != 200 {
		t.Fatalf("status: %d %s", p.status, p.body)
	}
	if !strings.Contains(p.body, `"auth":1`) {
		t.Errorf("a -paired double reports %s", p.body)
	}
	boot, _ := fieldOf(p.body, "boot").(string)
	if len(boot) != 32 || strings.Trim(boot, "0123456789abcdef") != "" {
		t.Errorf("boot id = %q, want 32 lowercase hex", boot)
	}
	if got, want := fieldOf(p.body, "epoch"), float64(1760000000); got != want {
		t.Errorf("epoch = %v, want the same %v the double always said", got, want)
	}
}

// TestEnforcedStatusEpochIsTheGateClock: a client syncs X-Orb-Time from status's epoch, so the
// number status prints must be the clock the gate judges by (h_status prints time(NULL) on the
// device). A frozen epoch drifted from the gate by the double's uptime: after five minutes every
// honest client's first request was stale_time.
func TestEnforcedStatusEpochIsTheGateClock(t *testing.T) {
	f, srv := enforced(t)
	f.mu.Lock()
	f.k2.v.S.SetClock(func() int64 { return statusEpoch + 400 })
	f.mu.Unlock()
	p := dial(t, srv, http.MethodGet, "/api/v1/status", nil, nil)
	if got, want := fieldOf(p.body, "epoch"), float64(statusEpoch+400); got != want {
		t.Errorf("enforced status epoch = %v, want the gate's clock %v", got, want)
	}
}

// TestBootIsOncePerBootAndGatesEverything: §4's reason for the field. Two enforced doubles are two
// boots, and a signature made for one is answered at step 7 with the boot the orb is on.
func TestBootIsOncePerBootAndGatesEverything(t *testing.T) {
	f1, s1 := enforced(t)
	f2, s2 := enforced(t)
	if f1.Boot() == "" || f1.Boot() == f2.Boot() {
		t.Fatalf("two boots share an id: %q and %q", f1.Boot(), f2.Boot())
	}
	if f1.Boot() != bootOf(t, s1) {
		t.Errorf("the first double's status says %q, not %q", bootOf(t, s1), f1.Boot())
	}
	if f2.Boot() == bootOf(t, s1) || bootOf(t, s2) != f2.Boot() {
		t.Errorf("the two doubles' boots are not each other's own: %q and %q against %q and %q",
			f1.Boot(), f2.Boot(), bootOf(t, s1), bootOf(t, s2))
	}
	id, secret := pair(t, s1, f1, "op", "manager")
	// The same caller id and the same secret, signed over the second double's boot: step 7 is about
	// the boot and nothing else, so this is the one difference that must answer 401.
	n, err := orbauth.NewNonce()
	if err != nil {
		t.Fatal(err)
	}
	h := orbauth.Sign(secret, http.MethodGet, "/api/v1/paired", nil, statusEpoch, n, f2.Boot(), id)
	p := dial(t, s1, http.MethodGet, "/api/v1/paired", nil, h.Map())
	p.refusal(t, 401, "stale_boot", "the orb restarted since this was signed")
	if !strings.Contains(p.body, `"boot":"`+f1.Boot()+`"`) {
		t.Errorf("stale_boot answered %q, want it to carry the boot a client can re-sync to", p.body)
	}
	if got := fieldOf(p.body, "epoch"); got == nil {
		t.Errorf("stale_boot answered without the epoch §4 re-syncs from: %s", p.body)
	}
	// And the same signature over its own boot still works, which is what makes the row above about
	// the boot rather than about a caller the double has forgotten.
	if ok := signedBy(t, s1, id, secret, http.MethodGet, "/api/v1/paired", nil); ok.status != 200 {
		t.Errorf("the caller's own signed read answered %d %s", ok.status, ok.body)
	}
}

// --- §3: the handshake, route by route -------------------------------------------

// TestPairingHandshakeAnswers walks §3's four steps over the wire and reads each answer's exact
// shape, because the four bodies are what a client that is not this package parses. The press comes
// from Orb.Knob, and the cancel path turns the knob instead of pressing it.
func TestPairingHandshakeAnswers(t *testing.T) {
	f, srv := enforced(t)
	p, err := orbauth.NewPairing("Kitchen Hub", "manager")
	if err != nil {
		t.Fatal(err)
	}
	b := dial(t, srv, http.MethodPost, "/api/v1/pair/begin", []byte(p.BeginBody()), nil)
	if b.status != 200 {
		t.Fatalf("begin: %d %s", b.status, b.body)
	}
	if keys := jsonKeys(b.body); len(keys) != 3 || keys[0] != "pair" || keys[1] != "orb_pub" || keys[2] != "expires" {
		t.Errorf("begin body = %s, want pair, orb_pub, expires in that order", b.body)
	}
	id, _ := fieldOf(b.body, "pair").(string)
	pub, _ := fieldOf(b.body, "orb_pub").(string)
	if len(id) != 16 || len(pub) != 64 || fieldOf(b.body, "expires") != float64(orbauth.PairTTLS) {
		t.Errorf("begin body = %s", b.body)
	}
	if code, _, ok := f.PairOnGlass(); ok || code != "" {
		t.Errorf("begin put %q on the glass before anything was revealed", code)
	}

	p.ID = id
	p.OrbPub, _ = orbauth.Hex(pub, 64)
	p.Expires = int(fieldOf(b.body, "expires").(float64))
	r := dial(t, srv, http.MethodPost, "/api/v1/pair/reveal", []byte(p.RevealBody()), nil)
	if r.status != 200 || r.body != `{"state":"confirm"}` {
		t.Fatalf("reveal: %d %s", r.status, r.body)
	}
	code, name, ok := f.PairOnGlass()
	if !ok || code != p.Code() || name != "Kitchen Hub" {
		t.Fatalf("the glass shows %q for %q, ok=%v; the caller computed %q", code, name, ok, p.Code())
	}
	if w := dial(t, srv, http.MethodPost, "/api/v1/pair/wait", []byte(p.WaitBody()), nil); w.status != 200 ||
		w.body != `{"state":"confirm"}` {
		t.Fatalf("wait before the press: %d %s", w.status, w.body)
	}
	// §3 step 3's cancel is a turn, not a press, and the press that follows is the race's answer.
	f.Knob(false)
	w := dial(t, srv, http.MethodPost, "/api/v1/pair/wait", []byte(p.WaitBody()), nil)
	w.refusal(t, 410, "no_pairing", "that pairing is not waiting any more")

	if r := dial(t, srv, http.MethodPost, "/api/v1/pair/reveal", []byte(p.RevealBody()), nil); r.status != 410 {
		t.Errorf("revealing into a pairing that is gone answered %d %s, want 410", r.status, r.body)
	}
	if code, _, ok := f.PairOnGlass(); ok || code != "" {
		t.Errorf("PairOnGlass after the cancel = %q, %v: nothing is up to compare", code, ok)
	}
	if code, name, ok := f.LastPairing(); !ok || code == "" || name != "Kitchen Hub" {
		t.Errorf("LastPairing after the cancel = %q, %q, %v: what a person was asked to read is kept", code, name, ok)
	}
}

// TestPairBeginValidatesTheWayTheProtocolDoes: §2's name rule, §3's commit shape, and the two bodies
// §11's hostile row about a no-cors form post is written for.
func TestPairBeginValidatesTheWayTheProtocolDoes(t *testing.T) {
	f, srv := enforced(t)
	for _, tc := range []struct{ body, code string }{
		{`{"name":"","kind":"manager","commit":"` + strings.Repeat("a", 64) + `"}`, "bad_request"},
		{`{"name":"x","kind":"key","commit":"` + strings.Repeat("a", 64) + `"}`, "bad_request"},
		{`{"name":"x","kind":"manager","commit":"nothex"}`, "bad_request"},
		{`{"name":"x","kind":"manager","commit":"` + strings.Repeat("a", 63) + `"}`, "bad_request"},
		{`{"name":"x","kind":"manager"}`, "bad_request"},
		{`{"name":"x","kind":"manager","commit":"` + strings.Repeat("a", 64) + `","extra":true}`, "bad_request"},
		{`{"name":"` + strings.Repeat("x", 33) + `","kind":"sdk","commit":"` + strings.Repeat("a", 64) + `"}`, "bad_request"},
	} {
		p := dial(t, srv, http.MethodPost, "/api/v1/pair/begin", []byte(tc.body), nil)
		if p.code != tc.code {
			t.Errorf("begin %s answered %d %s, want %s", tc.body, p.status, p.body, tc.code)
		}
	}
	// A no-cors form post: a type and no body. §11's row says 415 and no code on the glass.
	p := dial(t, srv, http.MethodPost, "/api/v1/pair/begin", nil,
		map[string]string{"Content-Type": "text/plain;charset=UTF-8"})
	p.refusal(t, 415, "json_only", "send this as application/json")
	if _, _, ok := f.PairOnGlass(); ok {
		t.Errorf("a refused begin put a pairing on the glass")
	}
	// §11's other half: an unpaired write is 401 with nothing changed. The door it dials is an app's,
	// which is the one this fake refuses for a caller that has not been named.
	u := dial(t, srv, http.MethodPost, "/api/v1/apps/install", []byte(`{"slug":"x"}`), nil)
	u.refusal(t, 401, "unpaired", "pair with this orb first")
	if got := len(f.Paired()); got != 0 {
		t.Errorf("the refused calls left %d callers", got)
	}
}

// --- the helpers the §5 and §7 tests read as obvious --------------------------------

// callerID is the first row of the list the orb itself keeps, which is how a test names the caller it
// just paired without reaching inside the double for it.
func callerID(t *testing.T, f *Orb) string {
	t.Helper()
	rows := f.Paired()
	if len(rows) == 0 {
		t.Fatal("the double has no paired callers to sign as")
	}
	return rows[0].ID
}

// minted is one §5 answer with the secret unwrapped, which is the only moment it exists outside the
// orb: the answer's `wrapped` is the key, and Unwrap is what the design says a caller does with it.
type minted struct {
	id, typ string
	scopes  []string
	secret  []byte
	nonce   string
}

func mustMint(t *testing.T, srv *httptest.Server, f *Orb, creator string, secret []byte,
	name, typ string, scopes []string) minted {
	t.Helper()
	nonce, err := orbauth.NewNonce()
	if err != nil {
		t.Fatal(err)
	}
	list := make([]string, 0, len(scopes))
	for _, sc := range scopes {
		list = append(list, `"`+sc+`"`)
	}
	body := []byte(`{"name":"` + name + `","type":"` + typ + `","scopes":[` + strings.Join(list, ",") + `]}`)
	h := orbauth.Sign(secret, http.MethodPost, "/api/v1/keys", body, statusEpoch, nonce, f.Boot(), creator)
	hdr := h.Map()
	hdr["Content-Type"] = "application/json"
	p := dial(t, srv, http.MethodPost, "/api/v1/keys", body, hdr)
	if p.status != 200 {
		t.Fatalf("keys %s/%s: %d %s", name, typ, p.status, p.body)
	}
	wh, _ := fieldOf(p.body, "wrapped").(string)
	wrapped, ok := orbauth.Hex(wh, 64)
	if !ok {
		t.Fatalf("keys answer = %s", p.body)
	}
	id, _ := fieldOf(p.body, "id").(string)
	out := minted{id: id, typ: typ, nonce: nonce,
		scopes: append([]string(nil), scopes...)}
	raw, ok := orbauth.Hex(id, orbauth.IDHex)
	if !ok {
		t.Fatalf("the key answer carries an id that is not 16 hex: %q", id)
	}
	out.secret = orbauth.Unwrap(wrapped, secret, raw, []byte(nonce))
	if len(out.secret) != 32 {
		t.Fatalf("the unwrapped key is %d bytes", len(out.secret))
	}
	return out
}

// keyedRow finds one §9 row by id, as the map a test picks fields out of.
func keyedRow(t *testing.T, body, id string) (map[string]any, bool) {
	t.Helper()
	var lst struct {
		Callers []map[string]any `json:"callers"`
	}
	if json.Unmarshal([]byte(body), &lst) != nil {
		t.Fatalf("paired list is not the shape §9 writes: %s", body)
	}
	for _, r := range lst.Callers {
		if r["id"] == id {
			return r, true
		}
	}
	return nil, false
}

// jsonKeys is a flat body's keys in the order it writes them, which is the only way to pin an order
// encoding/json will not preserve. The bodies it runs on are §3's and §9's, both flat.
func jsonKeys(body string) []string {
	var out []string
	for _, m := range regexp.MustCompile(`"([a-z_0-9]+)":`).FindAllStringSubmatch(body, -1) {
		out = append(out, m[1])
	}
	return out
}

// TestPairedListIsNinesShapeVerbatim compares the bytes but for the two clock fields, which are the
// orb's seconds and not the test's: the order, the quoting and the two fields a person's row does not
// carry are what §9 says, and `created` and `last_use` are the same second because the pairing is what
// set both.
func TestPairedListIsNinesShapeVerbatim(t *testing.T) {
	f, srv := enforced(t)
	id, secret := pair(t, srv, f, "op", "manager")
	p := signedBy(t, srv, id, secret, http.MethodGet, "/api/v1/paired", nil)
	if p.status != 200 {
		t.Fatalf("paired: %d %s", p.status, p.body)
	}
	want := `^\{"max":8,"you":"` + id + `","callers":\[\{"id":"` + id +
		`","name":"op","kind":"manager","created":(\d+),"last_use":(\d+)\}\]\}$`
	m := regexp.MustCompile(want).FindStringSubmatch(p.body)
	if m == nil {
		t.Fatalf("paired list =\n%s\nwant %s", p.body, want)
	}
	if m[1] != m[2] {
		t.Errorf("a freshly paired caller must say last_use equals created, said %s then %s", m[1], m[2])
	}
	n, _ := strconv.ParseInt(m[1], 10, 64)
	if d := n - statusEpoch; d < 0 || d > 120 {
		t.Errorf("the row says created %d, which is %ds off the clock the status advertises", n, d)
	}
}

// TestKeysMintListAndRemove is design §5 and §9 on the wire: the one look the secret gets, the bearer
// token's shape, the ceiling that is the creator's own rather than the orb's, and the removal whose
// cost the next request pays.
func TestKeysMintListAndRemove(t *testing.T) {
	f, srv := enforced(t)
	id, secret := pair(t, srv, f, "op", "manager")
	p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/keys",
		[]byte(`{"name":"kiosk","type":"signed"}`))
	p.refusal(t, 400, "bad_request", "the request is not valid")

	k := mustMint(t, srv, f, id, secret, "kiosk", "bearer", []string{"control"})
	token := strings.TrimPrefix(orbauth.BearerHeader(k.id, k.secret), "Bearer ")
	// §5's shape, in one line: the literal prefix, the id as its 16 hex characters, an underscore,
	// and the secret as its 64. Three underscores and 86 characters, or a client is guessing.
	if !strings.HasPrefix(token, orbauth.BearerPrefix) ||
		strings.Count(token, "_") != 2 || len(token) != 86 {
		t.Fatalf("token = %q, want orbk_<16 hex>_<64 hex>", token)
	}
	// §11's row: a bearer token on any door but control's, whatever rights its row names.
	for _, tc := range []struct{ method, path string }{
		{http.MethodPost, "/api/v1/paired/remove"},
		{http.MethodPost, "/api/v1/config"},
		{http.MethodPost, "/api/v1/keys"},
		{http.MethodGet, "/api/v1/paired"},
	} {
		p := dial(t, srv, tc.method, tc.path, []byte(`{"id":"0000000000000000"}`),
			map[string]string{"Authorization": "Bearer " + token})
		p.refusal(t, 403, "forbidden", "this caller is not allowed to do that")
	}

	// The token does reach the two control doors, and §11's pomodoro row means the app starts rather
	// than that the door nodded.
	f.WithCardApps(CardApp{Stem: "pomodoro", Slug: "pomodoro", Title: "Pomodoro", Installed: true})
	p = dial(t, srv, http.MethodPost, "/api/v1/control/show", []byte(`{"slug":"pomodoro"}`),
		map[string]string{"Authorization": "Bearer " + token})
	if p.status != 200 || p.body != `{"state":"accepted","slug":"pomodoro"}` {
		t.Fatalf("bearer show: %d %s", p.status, p.body)
	}
	if got := f.Shown(); len(got) != 1 || got[0] != "pomodoro" {
		t.Errorf("Shown() = %v", got)
	}
	// Five events in one second is §7's burst; the sixth is the refusal that says when to come back.
	for i := 0; i < orbauth.KnobTokens; i++ {
		p = dial(t, srv, http.MethodPost, "/api/v1/control/knob", []byte(`{"press":true}`),
			map[string]string{"Authorization": "Bearer " + token})
		if p.status != 200 {
			t.Fatalf("event %d: %d %s", i, p.status, p.body)
		}
	}
	p = dial(t, srv, http.MethodPost, "/api/v1/control/knob", []byte(`{"press":true}`),
		map[string]string{"Authorization": "Bearer " + token})
	p.refusal(t, 429, "slow_down", "too many knob events; slow down")
	if p.hdr.Get("Retry-After") != "1" {
		t.Errorf("the 429 carries Retry-After %q", p.hdr.Get("Retry-After"))
	}
	if got := f.KnobEvents(); len(got) != orbauth.KnobTokens {
		t.Errorf("KnobEvents() = %v, want the %d that got through", got, orbauth.KnobTokens)
	}

	// §9's list, signed by the person: the key is a row with its type and its scopes, and its secret is
	// nowhere in the body.
	p = signedBy(t, srv, id, secret, http.MethodGet, "/api/v1/paired", nil)
	if strings.Contains(p.body, hex.EncodeToString(k.secret)) {
		t.Errorf("the list leaked a key: %s", p.body)
	}
	row, ok := keyedRow(t, p.body, k.id)
	if !ok {
		t.Fatalf("no row for the minted key in %s", p.body)
	}
	if row["kind"] != "key" || row["type"] != "bearer" || row["name"] != "kiosk" {
		t.Errorf("the key's row = %v", row)
	}
	if fmt.Sprint(row["scopes"]) != "[control]" {
		t.Errorf("the key's scopes = %v, want [control]", row["scopes"])
	}
	if _, ok := row["you"]; ok {
		t.Errorf("a caller's row carries `you`, which §9 puts on the envelope: %v", row)
	}

	// §9's removal, by the person that minted it — a bearer key cannot remove itself because §8's
	// step 5 will not let its token near the paired list at all, which the loop above pins — and
	// §11's row about what the removal costs: the key's next request is a stranger's.
	p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/paired/remove",
		[]byte(`{"id":"`+k.id+`"}`))
	if p.status != 200 || p.body != `{"removed":"`+k.id+`"}` {
		t.Fatalf("remove: %d %s", p.status, p.body)
	}
	p = dial(t, srv, http.MethodPost, "/api/v1/control/show", []byte(`{"slug":"pomodoro"}`),
		map[string]string{"Authorization": "Bearer " + token})
	p.refusal(t, 401, "unpaired", "pair with this orb first")
	p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/paired/remove",
		[]byte(`{"id":"`+k.id+`"}`))
	p.refusal(t, 404, "no_such_caller", "no paired caller with that id")
	if got := len(f.Paired()); got != 1 {
		t.Errorf("Paired() has %d rows after the removal, want the person alone", got)
	}
}

// TestKeysCeilingIsTheCreators is §5's two real ceilings: a key never wider than the caller that
// minted it — the design's own example is a phone's `apps` key, which cannot exist — and the orb's
// eight rows, which the next mint finds already full.
func TestKeysCeilingIsTheCreators(t *testing.T) {
	f, srv := enforced(t)
	id, secret := pair(t, srv, f, "Phone", "phone")
	mustMint(t, srv, f, id, secret, "one", "signed", []string{"read"})
	p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/keys",
		[]byte(`{"name":"wide","type":"signed","scopes":["apps"]}`))
	p.refusal(t, 400, "bad_request", "the request is not valid")

	// Seven more keys fill the list to eight rows, and the phone's next mint finds no room — the
	// ceiling is the orb's, and it is a refusal rather than a quiet no.
	for i := 2; i <= 7; i++ {
		mustMint(t, srv, f, id, secret, fmt.Sprintf("key%d", i), "signed", []string{"read"})
	}
	if got := len(f.Paired()); got != 8 {
		t.Fatalf("Paired() has %d rows, want the orb full", got)
	}
	p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/keys",
		[]byte(`{"name":"eight","type":"signed","scopes":["read"]}`))
	p.refusal(t, 409, "full", "this orb already has 8 paired callers; remove one first")

	// A refusal at the ceiling is not a row: the list is the same eight it was, so the orb said no
	// rather than quietly replacing something.
	if got := len(f.Paired()); got != 8 {
		t.Errorf("a key the orb refused still changed the list: %d rows", got)
	}
}

// TestRightsComeFromTheKindNotTheList is design §6's one difference between a phone and everyone
// else, and the scope rule that says a read key may read and may not set: the door a caller may open
// comes from its kind, and a key's row narrows it further rather than widening it.
func TestRightsComeFromTheKindNotTheList(t *testing.T) {
	f, srv := enforced(t)
	phone, psecret := pair(t, srv, f, "Phone", "phone")

	// §14.9's list, one request per class: a phone sets, themes, files and pairs; it does not
	// install, push firmware, or walk the debug doors.
	rows := []struct {
		method, path, body, want string
	}{
		{http.MethodPost, "/api/v1/config", `{"tz":"UTC"}`, ""},
		{http.MethodPost, "/api/v1/sd/theme", `{"slug":"x"}`, "422"},
		{http.MethodPost, "/api/v1/sd/rm", `{"path":"/sdcard/x"}`, ""},
		{http.MethodPost, "/api/v1/wifi/join", `{"ssid":"x","psk":"yyyyyyyy"}`, ""},
		{http.MethodGet, "/api/v1/paired", "", ""},
		{http.MethodPost, "/api/v1/control/show", `{"slug":"pomodoro"}`, "404"},
		{http.MethodPost, "/api/v1/apps/install", `{"slug":"x"}`, "403"},
		{http.MethodPost, "/api/v1/ota", `{"url":"http://x"}`, "403"},
		{http.MethodGet, "/api/v1/screen", "", "403"},
		{http.MethodGet, "/api/v1/debug/anything", "", "403"},
		{http.MethodPost, "/api/v1/factory", `{}`, "not_over_lan"},
	}
	for _, r := range rows {
		p := signedBy(t, srv, phone, psecret, r.method, r.path, []byte(r.body))
		switch r.want {
		case "":
			if p.status >= 400 && p.status != 404 && p.status != 400 {
				t.Errorf("a phone at %s %s: %d %s", r.method, r.path, p.status, p.body)
			}
		case "not_over_lan":
			p.refusal(t, 403, "not_over_lan",
				"a factory reset is done on the orb itself or over the USB cable")
		case "403":
			p.refusal(t, 403, "forbidden", "this caller is not allowed to do that")
			if p.hdr.Get("Cache-Control") != "no-store" {
				t.Errorf("a refusal is cacheable: %q", p.hdr.Get("Cache-Control"))
			}
		case "422":
			if p.status != 422 {
				t.Errorf("a phone at %s %s: %d %s, want the route's own answer to a body it cannot use",
					r.method, r.path, p.status, p.body)
			}
		case "404":
			if p.status != 404 {
				t.Errorf("a phone showing a missing app: %d %s, want the route's own 404", p.status, p.body)
			}
		}
	}
	if len(f.Paired()) != 1 {
		t.Fatal("the phone grew a caller it did not pair")
	}

	// A key with one scope is that scope and nothing else, including the door its creator walked in
	// through: §5's rule that a key cannot widen itself, and §6's that FILES is a person's door.
	r := mustMint(t, srv, f, phone, psecret, "reader", "signed", []string{"read"})
	p := signedBy(t, srv, r.id, r.secret, http.MethodGet, "/api/v1/config", nil)
	if p.status != 200 {
		t.Errorf("a read key reading config: %d %s", p.status, p.body)
	}
	for _, tc := range []struct{ method, path, body string }{
		{http.MethodPost, "/api/v1/config", `{"tz":"UTC"}`},
		{http.MethodPost, "/api/v1/sd/rm", `{"path":"/sdcard/x"}`},
		{http.MethodPost, "/api/v1/control/show", `{"slug":"pomodoro"}`},
		{http.MethodGet, "/api/v1/paired", ""},
	} {
		p = signedBy(t, srv, r.id, r.secret, tc.method, tc.path, []byte(tc.body))
		p.refusal(t, 403, "forbidden", "this caller is not allowed to do that")
	}

	// A manager is every class but NEVER — which the phone's two 403 rows above show from one side and
	// this shows from the other, on its own orb because §3 keeps one pairing on the glass at a time.
	mgr, msec, fsrv := pairOnNewOrb(t, "room", "manager")
	p = signedBy(t, fsrv, mgr, msec, http.MethodGet, "/api/v1/paired", nil)
	if p.status != 200 {
		t.Errorf("a manager's paired list: %d %s", p.status, p.body)
	}
	p = signedBy(t, fsrv, mgr, msec, http.MethodPost, "/api/v1/apps/install", []byte(`{"slug":"x"}`))
	if p.status < 400 || p.status == 403 {
		t.Errorf("a manager installing: %d %s, want the route's own answer rather than the gate's", p.status, p.body)
	}
	p = signedBy(t, fsrv, mgr, msec, http.MethodPost, "/api/v1/ota", []byte(`{"url":"http://x"}`))
	if p.status == 403 {
		t.Errorf("a manager pushing firmware: %d %s, want the firmware door's own answer", p.status, p.body)
	}
}

// pairOnNewOrb is pair on an orb of its own, which is what a second person on the same orb is not
// until the first pairing's answer has been read for thirty seconds.
func pairOnNewOrb(t *testing.T, name, kind string) (string, []byte, *httptest.Server) {
	t.Helper()
	f, srv := enforced(t)
	id, secret := pair(t, srv, f, name, kind)
	return id, secret, srv
}

// --- §11: the class table, against the firmware's own rows -------------------------

// repoFile walks up from the package directory to the repository's main/net, which is the one way a
// test in tools/orb-manager reaches the firmware source without assuming where the worktree lives.
func repoFile(t *testing.T, parts ...string) string {
	t.Helper()
	dir, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 8; i++ {
		p := filepath.Join(append([]string{dir, "..", "..", "..", "main", "net"}, parts...)...)
		if st, err := os.Stat(p); err == nil && !st.IsDir() {
			return p
		}
		dir = filepath.Join(dir, "..")
	}
	t.Fatal("the firmware's main/net is not in this tree")
	return ""
}

type fwRoute struct {
	path   string
	method string
	cls    string
}

// firmwareRoutes reads ROUTES[] out of orb_auth.c the way it is written: one row per path and
// method, with the class as the third field. The parse is deliberately literal — a row it cannot
// read is a failure, not a skipped row, because a silent skip is how a parity test stops meaning
// anything.
func firmwareRoutes(t *testing.T) []fwRoute {
	t.Helper()
	src, err := os.ReadFile(repoFile(t, "orb_auth.c"))
	if err != nil {
		t.Fatal(err)
	}
	_, body, found := strings.Cut(string(src), "ROUTES[] = {")
	if !found {
		t.Fatal("orb_auth.c has no ROUTES[] table to compare against")
	}
	body, _, found = strings.Cut(body, "\n};")
	if !found {
		t.Fatal("orb_auth.c's ROUTES[] table never ends")
	}
	row := regexp.MustCompile(`\{\s*"([^"]+)",\s*(ORB_AUTH_M_[A-Z]+),\s*ORB_AUTH_([A-Z_]+)\s*\}`)
	var out []fwRoute
	for _, ln := range strings.Split(body, "\n") {
		m := row.FindStringSubmatch(ln)
		if m == nil {
			if strings.Contains(ln, "{ \"") {
				t.Fatalf("a ROUTES[] row the parity test cannot read: %s", ln)
			}
			continue
		}
		out = append(out, fwRoute{m[1], methodOf(strings.TrimPrefix(m[2], "ORB_AUTH_M_")), strings.ToLower(m[3])})
	}
	if len(out) < 40 {
		t.Fatalf("the firmware's table has %d rows, which is too few to be the whole door list", len(out))
	}
	return out
}

func methodOf(m string) string {
	switch m {
	case "GET":
		return http.MethodGet
	case "POST":
		return http.MethodPost
	}
	panic("orb_auth.c names a method this test does not know: " + m)
}

// TestRouteClassesMatchTheFirmwareTable is design §11's first line, run against the table rather
// than against a copy of it: every row of the firmware's ROUTES[] gets the same class from
// orbauth.ClassOf, and the debug prefix rule is checked with it.
func TestRouteClassesMatchTheFirmwareTable(t *testing.T) {
	for _, r := range firmwareRoutes(t) {
		want, err := classOfFirmwareName(r.cls)
		if err != nil {
			t.Fatalf("the firmware names a class this package does not have: %s", r.cls)
		}
		if got := orbauth.ClassOf(r.path, r.method); got != want {
			t.Errorf("orb_auth.c says %s %s is %s, the Go table says %s", r.method, r.path, r.cls, got)
		}
	}
	// The prefix row: anything under /api/v1/debug/ is DEBUG whatever the table says about paths,
	// because the firmware answers that with a prefix compare after the table scan fails. The exact
	// path /api/v1/debug is 13 bytes and the firmware's prefix is 14, so it stays NEVER.
	for _, p := range []string{"/api/v1/debug/anything", "/api/v1/debug/screen/rows", "/api/v1/debug/log"} {
		if got := orbauth.ClassOf(p, http.MethodGet); got != orbauth.ClassDebug {
			t.Errorf("ClassOf(%s) = %s, want DEBUG", p, got)
		}
	}
	if got := orbauth.ClassOf("/api/v1/debug", http.MethodGet); got != orbauth.ClassNever {
		t.Errorf("the bare /api/v1/debug is %s, want NEVER: the prefix rule is one directory deep", got)
	}
	// And fail closed: a path nobody registered is NEVER, which is the answer a rebinding gets.
	for _, p := range []string{"/api/v1/nope", "/api/v1/config/", "/proxy", "/api/v1/pairedx"} {
		if got := orbauth.ClassOf(p, http.MethodGet); got != orbauth.ClassNever {
			t.Errorf("ClassOf(%s) = %s, want NEVER", p, got)
		}
	}
}

// --- §8: the gate's order, seen as the order of the answers -----------------------

// TestHostGateAnswersFirstBecauseItIsFirst is §8's step 1: the host is checked before the route,
// the credentials or the body, and the answer names the address the orb will answer to.
func TestHostGateAnswersFirstBecauseItIsFirst(t *testing.T) {
	_, srv := enforced(t)
	port := srv.URL[strings.LastIndex(srv.URL, ":")+1:]

	// A foreign host, an IP the orb was not told about, a port that is not the listener's, and mDNS
	// spelled wrong are one row of one table.
	for _, h := range []string{"evil.example", "10.0.0.1", "localhost",
		"orb-bb11bb.local", "a4cf12aa11bb", "127.0.0.1:" + port + "x"} {
		p := dial(t, srv, http.MethodGet, "/api/v1/config", nil, map[string]string{"Host": h})
		p.refusal(t, 421, "wrong_host", "this orb answers only to its own address")
	}
	// The three names the orb does answer to, and the same with a port suffix: all the same request.
	for _, h := range []string{"127.0.0.1", "orb-aa11bb.local", "127.0.0.1:" + port} {
		p := dial(t, srv, http.MethodGet, "/api/v1/status", nil, map[string]string{"Host": h})
		if p.status != 200 {
			t.Errorf("Host %q: %d %s", h, p.status, p.body)
		}
	}
	// The host row beats the route's own rights: an unpaired caller at a person's door with a foreign
	// host is told about the host, which is the fact an attacker cannot choose.
	p := dial(t, srv, http.MethodPost, "/api/v1/factory", []byte(`{}`), map[string]string{"Host": "evil.example"})
	p.refusal(t, 421, "wrong_host", "this orb answers only to its own address")
}

// TestFactoryIsRefusedWhateverTheCredentialsSay is §6's NEVER row and §8's step 3, which runs before
// step 5's bearer check and before the caller lookup: no combination of key and kind opens it, and
// the answer is never the old one — a factory reset over the LAN is not a thing that is allowed and
// then declined.
func TestFactoryIsRefusedWhateverTheCredentialsSay(t *testing.T) {
	f, srv := enforced(t)
	id, secret := pair(t, srv, f, "op", "manager")
	k := mustMint(t, srv, f, id, secret, "all", "signed",
		[]string{"read", "settings", "themes", "apps", "control"})
	token := strings.TrimPrefix(orbauth.BearerHeader(k.id, k.secret), "Bearer ")

	// The manager's signed POST, the key's signed POST, and a bearer token: three ways to ask, one
	// answer, and it is the LAN row rather than the rights row.
	h := orbauth.Sign(secret, http.MethodPost, "/api/v1/factory", []byte(`{}`),
		statusEpoch, mustNonce(t), f.Boot(), id)
	p := dial(t, srv, http.MethodPost, "/api/v1/factory", []byte(`{}`), h.Map())
	p.refusal(t, 403, "not_over_lan",
		"a factory reset is done on the orb itself or over the USB cable")
	kh := orbauth.Sign(k.secret, http.MethodPost, "/api/v1/factory", []byte(`{}`),
		statusEpoch, mustNonce(t), f.Boot(), k.id)
	p = dial(t, srv, http.MethodPost, "/api/v1/factory", []byte(`{}`), kh.Map())
	p.refusal(t, 403, "not_over_lan",
		"a factory reset is done on the orb itself or over the USB cable")
	p = dial(t, srv, http.MethodPost, "/api/v1/factory", []byte(`{}`),
		map[string]string{"Authorization": "Bearer " + token})
	p.refusal(t, 403, "not_over_lan",
		"a factory reset is done on the orb itself or over the USB cable")

	// §9's factory reset does the same thing to the same list, from the side a person can reach.
	if got := len(f.Paired()); got != 2 {
		t.Fatalf("Paired() = %d rows before the reset, want the person and its key", got)
	}
	f.FactoryReset()
	if got := f.Paired(); len(got) != 0 {
		t.Errorf("FactoryReset left %d rows", len(got))
	}
	// The caller that was there is now a stranger.
	p = signedBy(t, srv, id, secret, http.MethodGet, "/api/v1/paired", nil)
	p.refusal(t, 401, "unpaired", "pair with this orb first")
}

func mustNonce(t *testing.T) string {
	t.Helper()
	n, err := orbauth.NewNonce()
	if err != nil {
		t.Fatal(err)
	}
	return n
}

// TestBodyChecksComeAfterTheGateIs §8's order and §11's two body rows read together: the caller is
// checked before the body is looked at, and a body that is too large is refused by whoever owns that
// route's cap — the protocol's own 413 for a key or a control body, and the device's unchanged 413
// for a config body, which is the answer the double gave before K2 and still gives.
func TestBodyChecksComeAfterTheGateIs(t *testing.T) {
	f, srv := enforced(t)
	id, secret := pair(t, srv, f, "op", "manager")

	// §11's hostile-page row: a no-cors POST from a page on the internet arrives as text/plain with no
	// headers at all, and the answer is about the caller, not about the body's type.
	p := dial(t, srv, http.MethodPost, "/api/v1/config", []byte(`tz=UTC`),
		map[string]string{"Content-Type": "text/plain"})
	p.refusal(t, 401, "unpaired", "pair with this orb first")

	// The same shape at the pairing door, which is OPEN to the LAN by class: there the first thing
	// that fails is the type, and nothing appears on the glass because no code was ever made.
	p = dial(t, srv, http.MethodPost, "/api/v1/pair/begin", []byte(`name=x`),
		map[string]string{"Content-Type": "text/plain"})
	p.refusal(t, 415, "json_only", "send this as application/json")
	if _, _, ok := f.PairOnGlass(); ok {
		t.Error("a request that was refused for its type put a code on the glass")
	}

	// A paired caller and a body over the protocol's cap: §8's own 413, with the table's sentence.
	big := append([]byte(`{"name":"`), bytes.Repeat([]byte("k"), orbauth.BodyMax+16)...)
	big = append(big, []byte(`","type":"signed","scopes":["read"]}`)...)
	p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/keys", big)
	p.refusal(t, 413, "too_large", "the request body is too large")

	// The device's own cap stays the device's: /api/v1/config is 4 KiB on this double and that refusal
	// is the same bytes it was before K2, because the gate stepped aside for the route that owns it.
	huge := append([]byte(nil), make([]byte, 1<<20)...)
	for i := range huge {
		huge[i] = ' '
	}
	p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/config", huge)
	if p.status != 413 {
		t.Errorf("an oversized config body: %d %s, want the route's own 413", p.status, p.body)
	}

	// Malformed JSON on a protocol route is §8's 400 with the table's sentence; on a device route it is
	// that route's own answer, which the contract test already pins.
	p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/paired/remove", []byte(`[1,2]`))
	p.refusal(t, 400, "bad_request", "the request is not valid")
	p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/paired/remove", []byte(`{"id":`))
	p.refusal(t, 400, "bad_request", "the request is not valid")
	p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/paired/remove", nil)
	p.refusal(t, 400, "bad_request", "the request is not valid")
}

// TestReplayIsRefusedAndReplayOfAnotherCallerIsToo is §8's step 8 and §4's store: a nonce is one
// request, and whose it was is not a second factor — a window shared by two callers is a window
// where one caller's nonce is spent for everyone.
func TestReplayIsRefusedAndReplayOfAnotherCallerIsToo(t *testing.T) {
	f, srv := enforced(t)
	a, asecret := pair(t, srv, f, "one", "manager")
	// The other caller is a key its creator minted: §3 lets one pairing wait on the glass at a
	// time, so the second identity on an orb is always a minted one.
	k := mustMint(t, srv, f, a, asecret, "settings-key", "signed", []string{"settings"})

	nonce := mustNonce(t)
	fixed := func() (string, error) { return nonce, nil }
	p := signedAt(t, srv, a, asecret, http.MethodPost, "/api/v1/wifi/mode",
		[]byte(`{"mode":"sta"}`), statusEpoch, fixed)
	if p.status != 200 {
		t.Fatalf("the first request: %d %s", p.status, p.body)
	}
	// The same request, byte for byte, twice more.
	for i := 0; i < 2; i++ {
		p = signedAt(t, srv, a, asecret, http.MethodPost, "/api/v1/wifi/mode",
			[]byte(`{"mode":"sta"}`), statusEpoch, fixed)
		p.refusal(t, 401, "replayed", "this request was already used")
	}
	// The other caller, same nonce, same second, at a door its own scope opens: spent is spent, and
	// the answer is about the nonce rather than about the key.
	p = signedAt(t, srv, k.id, k.secret, http.MethodPost, "/api/v1/display",
		[]byte(`{"wake":true}`), statusEpoch, fixed)
	p.refusal(t, 401, "replayed", "this request was already used")
	// And the caller may ask again with a fresh nonce, which is what §4 means by a spent nonce.
	p = signedBy(t, srv, a, asecret, http.MethodPost, "/api/v1/wifi/mode", []byte(`{"mode":"sta"}`))
	if p.status != 200 {
		t.Errorf("the next request after a replay: %d %s", p.status, p.body)
	}
}

// signedBody is signedBy with the Content-Type chosen by the test, which is the only way to ask the
// gate's step-2 question — a signed request that is not JSON — without the signature lying about the
// body it covers.
func signedBody(t *testing.T, srv *httptest.Server, f *Orb, id string, secret []byte,
	method, path string, body []byte, ctype string) probe {
	t.Helper()
	h := orbauth.Sign(secret, method, path, body, statusEpoch, mustNonce(t), bootOf(t, srv), id)
	hdr := h.Map()
	if ctype != "" {
		hdr["Content-Type"] = ctype
	}
	return dial(t, srv, method, path, body, hdr)
}

// classOfFirmwareName is the C's ORB_AUTH_* suffix as this package's Class, and an error for a word
// the Go table does not have: the parity test would rather fail than guess.
func classOfFirmwareName(name string) (orbauth.Class, error) {
	for _, r := range orbauth.Routes {
		if string(r.Class) == strings.ToUpper(name) {
			return r.Class, nil
		}
	}
	if strings.ToUpper(name) == "NEVER" {
		return orbauth.ClassNever, nil
	}
	return "", fmt.Errorf("no class named %q", name)
}

// rawRequest is one request written to the socket by hand. It exists because a client library fixes
// things a hostile caller would not: net/http replaces an empty Host with the URL's, and it will not
// send a request-target that is an absolute URI. The §8 rows about those two shapes can only be
// pinned through a pipe, and this is that pipe. Returns the status line and the whole body.
func rawRequest(t *testing.T, srv *httptest.Server, line string, hdrs ...string) (int, string) {
	t.Helper()
	conn, err := net.Dial("tcp", strings.TrimPrefix(srv.URL, "http://"))
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	fmt.Fprintf(conn, "%s HTTP/1.1\r\n%s\r\n\r\n", line, strings.Join(hdrs, "\r\n"))
	br := bufio.NewReader(conn)
	status, err := br.ReadString('\n')
	if err != nil {
		t.Fatal(err)
	}
	code, _ := strconv.Atoi(strings.Fields(status)[1])
	var length int
	var chunked bool
	for {
		kv, err := br.ReadString('\n')
		if err != nil {
			t.Fatal(err)
		}
		kv = strings.TrimRight(kv, "\r\n")
		if kv == "" {
			break
		}
		if v := strings.TrimPrefix(strings.ToLower(kv), "content-length:"); v != strings.ToLower(kv) {
			length, _ = strconv.Atoi(strings.TrimSpace(v))
		}
		if strings.EqualFold(strings.TrimSpace(kv), "Transfer-Encoding: chunked") {
			chunked = true
		}
	}
	body := make([]byte, length)
	if chunked {
		for {
			nline, err := br.ReadString('\n')
			if err != nil {
				t.Fatal(err)
			}
			n, err := strconv.ParseInt(strings.TrimSpace(nline), 16, 32)
			if err != nil {
				t.Fatal(err)
			}
			if n == 0 {
				br.ReadString('\n')
				break
			}
			chunk := make([]byte, int(n)+2)
			if _, err := io.ReadFull(br, chunk); err != nil {
				t.Fatal(err)
			}
			body = append(body, chunk[:n]...)
		}
	} else if length > 0 {
		if _, err := io.ReadFull(br, body); err != nil {
			t.Fatal(err)
		}
	}
	return code, string(body)
}

// TestGateAnswersInOrderIs walks §8 one step at a time against one enforced double, each row the
// answer the step before it would have gotten: the host first because a captive probe cannot get it
// right, the method before the credentials, the shape before the caller, the caller before the
// clock, the clock before the boot, the boot before the nonce, the nonce before the signature. A
// reshuffle inside Gate is the bug this test exists to catch.
func TestGateAnswersInOrderIs(t *testing.T) {
	f, srv := enforced(t)
	id, secret := pair(t, srv, f, "op", "manager")

	// Step 1 overrules everything, even a fully valid signed request.
	h := orbauth.Sign(secret, http.MethodGet, "/api/v1/paired", nil, statusEpoch, mustNonce(t),
		f.Boot(), id)
	p := dial(t, srv, http.MethodGet, "/api/v1/paired", nil, h.Map())
	if p.status != 200 {
		t.Fatalf("the honest request must work before its fakes are judged: %d %s", p.status, p.body)
	}
	p = dial(t, srv, http.MethodGet, "/api/v1/paired", nil,
		map[string]string{"Host": "evil.example", "X-Orb-Caller": h.Map()["X-Orb-Caller"]})
	p.refusal(t, 421, "wrong_host", "this orb answers only to its own address")

	// Step 2: a request-target that is not a path. A Go client will not write one, so this goes
	// through the pipe — an absolute URI is not ours to answer at all.
	// Both shapes below die in Go's request reader — an absolute-URI target is refused by
	// net/http before the handler is consulted, and a request with no Host is not a request.
	// The double answers 400, the firmware answers its own refusal, and every caller is told
	// the same single word about both: not going through. §8's Gate-level rules for them are
	// pinned one row below, on the Verifier itself, where no transport is in the way.
	code, _ := rawRequest(t, srv, "GET http://evil.example/api/v1/status")
	if code != 400 {
		t.Errorf("absolute-form target answered %d, want 400", code)
	}
	code, _ = rawRequest(t, srv, "GET /api/v1/config HTTP/1.1", "Host:")
	if code != 400 {
		t.Errorf("empty Host answered %d, want 400", code)
	}
	v := &orbauth.Verifier{Hosts: []string{"192.168.2.34"}, Port: 80}
	for _, h := range []string{"", "evil.example", "localhost", "192.168.2.34:8080", ":"} {
		if v.HostOK(h) {
			t.Errorf("HostOK(%q) = true, want false", h)
		}
	}
	for _, h := range []string{"192.168.2.34", "192.168.2.34:80", "192.168.2.34."} {
		if !v.HostOK(h) {
			t.Errorf("HostOK(%q) = false, want true", h)
		}
	}

	// Step 4b beats step 6: a table path with the wrong method is the method's answer, not the
	// credentials'.
	p = dial(t, srv, http.MethodGet, "/api/v1/keys", nil, nil)
	p.refusal(t, 403, "forbidden", "this caller is not allowed to do that")

	// Step 6 before step 7: an unknown caller at the right path with an out-of-window time is
	// still nobody-paired, and only a known caller ever reaches the clock rows.
	foreign := orbauth.Sign([]byte(strings.Repeat("11", 32)), http.MethodPost, "/api/v1/config",
		[]byte(`{"tz":"UTC"}`), statusEpoch-301, mustNonce(t), f.Boot(), strings.Repeat("ab", 8))
	p = dial(t, srv, http.MethodPost, "/api/v1/config", []byte(`{"tz":"UTC"}`), foreign.Map())
	p.refusal(t, 401, "unpaired", "pair with this orb first")

	// Step 7: this caller, one second past the window on the clock the status advertises. The
	// refusal carries the orb's own epoch, which is the resync hint §4 sells it for.
	late := orbauth.Sign(secret, http.MethodPost, "/api/v1/config", []byte(`{"tz":"UTC"}`),
		statusEpoch-301, mustNonce(t), f.Boot(), id)
	p = dial(t, srv, http.MethodPost, "/api/v1/config", []byte(`{"tz":"UTC"}`), late.Map())
	p.refusal(t, 401, "stale_time",
		"the request's time is more than five minutes from the orb's clock")
	if got, want := fieldOf(p.body, "epoch"), float64(statusEpoch); got != want {
		t.Errorf("the stale_time hint said epoch %v, want the %v the double claims", got, want)
	}
	early := orbauth.Sign(secret, http.MethodPost, "/api/v1/config", []byte(`{"tz":"UTC"}`),
		statusEpoch+301, mustNonce(t), f.Boot(), id)
	dial(t, srv, http.MethodPost, "/api/v1/config", []byte(`{"tz":"UTC"}`), early.Map()).
		refusal(t, 401, "stale_time",
			"the request's time is more than five minutes from the orb's clock")

	// Step 8: in window, wrong boot — the answer that names what changed.
	crossBoot := orbauth.Sign(secret, http.MethodPost, "/api/v1/config", []byte(`{"tz":"UTC"}`),
		statusEpoch, mustNonce(t), strings.Repeat("0", 32), id)
	dial(t, srv, http.MethodPost, "/api/v1/config", []byte(`{"tz":"UTC"}`), crossBoot.Map()).
		refusal(t, 401, "stale_boot", "the orb restarted since this was signed")

	// Step 9's nonce shape before the HMAC: a nonce that is not 32 hex is a bad signature, and a
	// duplicate nonce is a replay, and the two answers must not trade places.
	badNonce := orbauth.Sign(secret, http.MethodPost, "/api/v1/config", []byte(`{"tz":"UTC"}`),
		statusEpoch, "nosuenonce", f.Boot(), id)
	dial(t, srv, http.MethodPost, "/api/v1/config", []byte(`{"tz":"UTC"}`), badNonce.Map()).
		refusal(t, 401, "bad_signature", "the request's signature did not check out")
	once := orbauth.Sign(secret, http.MethodPost, "/api/v1/config", []byte(`{"tz":"UTC"}`),
		statusEpoch, mustNonce(t), f.Boot(), id)
	nonce := once.Map()["X-Orb-Nonce"]
	replayer := func() (string, error) { return nonce, nil }
	if p := signedAt(t, srv, id, secret, http.MethodPost, "/api/v1/config",
		[]byte(`{"tz":"UTC"}`), statusEpoch, replayer); p.status != 200 {
		t.Fatalf("the first send of the replayed request must be accepted: %d %s", p.status, p.body)
	}
	again := orbauth.Sign(secret, http.MethodPost, "/api/v1/config", []byte(`{"tz":"UTC"}`),
		statusEpoch, nonce, f.Boot(), id)
	dial(t, srv, http.MethodPost, "/api/v1/config", []byte(`{"tz":"UTC"}`), again.Map()).
		refusal(t, 401, "replayed", "this request was already used")
}

// --- §7: the two control doors' refusals, one per rule --------------------------------

// TestShowBodiesFollowTheFirmwaresGrammar is §7's `show` table: a name the orb has never heard of, a
// name it has but cannot put on the display, and the slug grammar a hostile caller would trip over.
// The rule that decides 404 from 409 is the registry's, which is why the same orb answers both.
func TestShowBodiesFollowTheFirmwaresGrammar(t *testing.T) {
	f, srv := enforced(t)
	id, secret := pair(t, srv, f, "Phone", "phone")
	f.WithCardApps(CardApp{Stem: "pomodoro", Slug: "pomodoro", Title: "Pomodoro", Installed: true})

	for _, tc := range []struct {
		body, code, say string
	}{
		// A name the registry has no row for. The charset is a manifest id's, so a hyphen
		// is a bad_request and a name nobody registered is the 404.
		{`{"slug":"nosuchapp"}`, "no_such_app", "no installed app by that name"},
		{`{"slug":"no-such-app"}`, "bad_request", "the request is not valid"},
		// The orb's own screens exist and are not something a signed request walks to.
		{`{"slug":"menu"}`, "not_walkable", "that app can't be put on the display"},
		{`{"slug":"settings"}`, "not_walkable", "that app can't be put on the display"},
		{`{"slug":"paired"}`, "not_walkable", "that app can't be put on the display"},
		// The grammar, which is a manifest id's charset and length and nothing else.
		{`{}`, "bad_request", "the request is not valid"},
		{`{"app":"pomodoro"}`, "bad_request", "the request is not valid"},
		{`{"slug":""}`, "bad_request", "the request is not valid"},
		{`{"slug":"Pomodoro"}`, "bad_request", "the request is not valid"},
		{`{"slug":"a-b"}`, "bad_request", "the request is not valid"},
		{`{"slug":"` + strings.Repeat("x", 32) + `"}`, "bad_request", "the request is not valid"},
		{`{"slug":"pomodoro","extra":true}`, "bad_request", "the request is not valid"},
		{`{"slug":4}`, "bad_request", "the request is not valid"},
	} {
		p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/control/show", []byte(tc.body))
		p.refusal(t, statusOfRefusal(t, tc.code), tc.code, tc.say)
	}

	// The one answer that is not a refusal, and the recorder that proves the app
	// came up rather than that the door nodded.
	p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/control/show", []byte(`{"slug":"pomodoro"}`))
	if p.status != 200 || p.body != `{"state":"accepted","slug":"pomodoro"}` {
		t.Fatalf("show: %d %s", p.status, p.body)
	}
	if got := f.Shown(); len(got) != 1 || got[0] != "pomodoro" {
		t.Errorf("Shown() = %v, want the pomodoro that got through", got)
	}
}

// TestKnobBodiesFollowTheFirmwaresGrammar is §7's `knob` body rules and the two glass
// states that outrank them. The bucket is why this test spends its five tokens on the
// grammar first and waits for the refill before the state rows: 250 ms a token, five of
// them, and the double's clock ticks whole seconds.
func TestKnobBodiesFollowTheFirmwaresGrammar(t *testing.T) {
	f, srv := enforced(t)
	id, secret := pair(t, srv, f, "Phone", "phone")
	f.WithCardApps(CardApp{Stem: "pomodoro", Slug: "pomodoro", Title: "Pomodoro", Installed: true})

	// Exactly one of three keys, and a turn that is a whole number, not zero, and
	// within ten. Each row is the one rule the design names, broken.
	for _, body := range []string{
		`{}`,                        // none of the three
		`{"turn":0}`,                // zero is not a turn
		`{"turn":11}`,               // out of bounds on one side
		`{"turn":-11}`,              // or the other
		`{"turn":1.5,"press":true}`, // two keys, and a fraction
		`{"turn":"2"}`,              // a string of digits
		`{"turn":2,"hold":true}`,    // two keys again
		`{"press":"yes"}`,           // press is true or nothing
		`{"hold":1}`,                // hold likewise
	} {
		p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/control/knob", []byte(body))
		if p.status == 429 { // the bucket, which the rows below get after the refill
			break
		}
		p.refusal(t, 400, "bad_request", "the request is not valid")
	}

	// The bucket again: the double's clock is the one its status claims, which counts
	// whole seconds, so a refill needs a whole second's worth of ticks and this waits
	// two. The rows below spend the five tokens that come back.
	time.Sleep(2 * time.Second)
	p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/control/knob", []byte(`{"turn":1}`))
	p.refusal(t, 409, "not_app_on_glass", "knob input goes to an app; show one first")

	if p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/control/show",
		[]byte(`{"slug":"pomodoro"}`)); p.status != 200 {
		t.Fatalf("show: %d %s", p.status, p.body)
	}
	p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/control/knob", []byte(`{"turn":2}`))
	p.refusal(t, 409, "not_armed", "a turn goes to an app that owns the knob; press first")

	// Press, then the turn the press just armed, and both land in the recorder in
	// the order they arrived and with the sign a carousel needs.
	if p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/control/knob",
		[]byte(`{"press":true}`)); p.status != 200 {
		t.Fatalf("press: %d %s", p.status, p.body)
	}
	if p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/control/knob",
		[]byte(`{"turn":-3}`)); p.status != 200 {
		t.Fatalf("turn: %d %s", p.status, p.body)
	}
	if got := f.KnobEvents(); len(got) != 2 || got[0] != "press" || got[1] != "turn -3" {
		t.Errorf("KnobEvents() = %v, want [press] [turn -3]", got)
	}
	// A hold is a third gesture, and the one the design lists without a turn rule.
	if p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/control/knob",
		[]byte(`{"hold":true}`)); p.status != 200 {
		t.Fatalf("hold: %d %s", p.status, p.body)
	}
	if got := f.KnobEvents(); len(got) != 3 || got[2] != "hold" {
		t.Errorf("KnobEvents() = %v, want the hold last", got)
	}
}

// TestAPairingOnTheGlassOwnsTheGlass is §7's one precedence rule with a name on it: while §3's card is
// up, a synthetic event is refused rather than queued, because an event that reached the app behind the
// card would be a knob press that skipped the reading of the code.
func TestAPairingOnTheGlassOwnsTheGlass(t *testing.T) {
	// The signing caller arrives through -paired-file rather than a second pairing on
	// the same orb, which is the honest way to get one: §3 keeps one pairing on the
	// glass at a time and §11 answers a second begin with pairing_busy for half a minute
	// after an answer. A restored double has the caller and no card up.
	path := filepath.Join(t.TempDir(), "paired.json")
	f1, srv1 := enforced(t, func(o *Orb) { o.SetPairedFile(path) })
	id, secret := pair(t, srv1, f1, "Phone", "phone")

	f, srv := enforced(t, func(o *Orb) { o.SetPairedFile(path) })
	if len(f.Paired()) != 1 {
		t.Fatalf("the restored double knows %d callers", len(f.Paired()))
	}
	f.WithCardApps(CardApp{Stem: "pomodoro", Slug: "pomodoro", Title: "Pomodoro", Installed: true})
	if p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/control/show",
		[]byte(`{"slug":"pomodoro"}`)); p.status != 200 {
		t.Fatalf("show: %d %s", p.status, p.body)
	}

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
	say := "a pairing is waiting on the orb's screen"
	for _, tc := range []struct{ path, body string }{
		{"/api/v1/control/show", `{"slug":"pomodoro"}`},
		{"/api/v1/control/knob", `{"press":true}`},
	} {
		p := signedBy(t, srv, id, secret, http.MethodPost, tc.path, []byte(tc.body))
		p.refusal(t, 409, "pairing_on_glass", say)
	}
	// The hand cancels, and the glass is the app's again.
	f.Knob(false)
	if p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/control/show",
		[]byte(`{"slug":"pomodoro"}`)); p.status != 200 {
		t.Errorf("show after the cancel: %d %s", p.status, p.body)
	}
}

// statusOfRefusal is the status the table says a code carries, so a table row in a test names the code
// and not a number the package already owns.
func statusOfRefusal(t *testing.T, code string) int {
	t.Helper()
	for _, r := range orbauth.Refusals {
		if r.Code == code {
			return r.Status
		}
	}
	t.Fatalf("the table has no refusal named %q", code)
	return 0
}

// --- §9/§10: the list across a boot --------------------------------------------------

// TestPairedFileIsTheListAcrossABoot is -paired-file's whole reason to exist: §4's boot id changes
// every boot and the pairings must not, so the file is what a rebooted double still answers to. It
// pins the file's shape and its mode, the restore into a fresh orb, and that the keys a caller unwrapped
// still open the same doors when the boot id in every signature is a new one.
func TestPairedFileIsTheListAcrossABoot(t *testing.T) {
	path := filepath.Join(t.TempDir(), "k2", "paired.json")

	f, srv := enforced(t, func(o *Orb) { o.SetPairedFile(path) })
	id1, sec1 := pair(t, srv, f, "Phone", "phone")
	// A second row by the way a second row is really added: §3 keeps one pairing on the
	// glass and holds the slot for half a minute after it, so the key is minted from the
	// phone. It is also the row that proves the file carries §5's keys and not just §3's.
	m := mustMint(t, srv, f, id1, sec1, "kiosk", "bearer", []string{"control"})

	type row struct {
		ID, Name, Kind, Type string
		Created, LastUse     int64
		Secret               []byte
	}
	var pf struct {
		Boot    string `json:"boot"`
		Callers []row  `json:"callers"`
	}
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("the flag names a file and the pairing did not write it: %v", err)
	}
	if err := json.Unmarshal(b, &pf); err != nil {
		t.Fatalf("paired file is not the JSON the flag writes: %v\n%s", err, b)
	}
	if pf.Boot != f.Boot() {
		t.Errorf("the file says boot %q, the orb says %q", pf.Boot, f.Boot())
	}
	if len(pf.Callers) != 2 {
		t.Fatalf("the file holds %d rows, want the two that paired", len(pf.Callers))
	}
	if st, err := os.Stat(path); err != nil || st.Mode().Perm() != 0o600 {
		t.Errorf("paired file mode = %v, %v, want 0600", st.Mode(), err)
	}
	if st, err := os.Stat(filepath.Dir(path)); err != nil || st.Mode().Perm() != 0o700 {
		t.Errorf("its directory mode = %v, %v, want 0700", st.Mode(), err)
	}
	// Every row is a key to the door, which is why the file is 0600: the secret has to be in it for
	// the next boot to check a signature with, and it has to be the same key the caller was handed.
	secrets := map[string][]byte{id1: sec1, m.id: m.secret}
	for _, c := range pf.Callers {
		want, ok := secrets[c.ID]
		if !ok {
			t.Errorf("the file holds a caller this test never paired: %+v", c)
			continue
		}
		if !bytes.Equal(c.Secret, want) || len(want) != 32 {
			t.Errorf("the row for %s holds a different key than the caller got", c.ID)
		}
		// A caller that has never signed says last_use 0; one that has says the second
		// it last stood at the door. Either way the row is complete enough to boot with.
		if c.Name == "" || c.Created == 0 || (c.LastUse != 0 && c.LastUse < c.Created) {
			t.Errorf("an incomplete row: %+v", c)
		}
	}

	// A new Enforce is a new boot, and the file is the list it starts with.
	f2, srv2 := enforced(t, func(o *Orb) { o.SetPairedFile(path) })
	if f2.Boot() == f.Boot() {
		t.Fatal("the second double has the first one's boot id, so this tests nothing")
	}
	if got := len(f2.Paired()); got != 2 {
		t.Fatalf("the restored orb knows %d callers, want 2", got)
	}
	// The phone's own key still opens its door, signed against the boot this orb
	// now advertises - which is the request a rebooted device would otherwise
	// answer stale_boot to forever.
	p := signedBy(t, srv2, id1, sec1, http.MethodGet, "/api/v1/paired", nil)
	if p.status != 200 {
		t.Fatalf("a restored caller signing with the new boot: %d %s", p.status, p.body)
	}
	key, ok := keyedRow(t, p.body, m.id)
	if !ok {
		t.Fatalf("the restored list lost the minted key: %s", p.body)
	}
	if key["type"] != "bearer" || fmt.Sprint(key["scopes"]) != "[control]" {
		t.Errorf("the restored key's row = %v, want the bearer and its one scope", key)
	}
	// The key works on the new boot, which is the point: §5's answer handed out a
	// secret once, and nothing but this file is left to check it with.
	bearer := orbauth.BearerHeader(m.id, m.secret)
	if p = dial(t, srv2, http.MethodPost, "/api/v1/control/show", []byte(`{"slug":"nosuchapp"}`),
		map[string]string{"Authorization": bearer}); p.code != "no_such_app" {
		t.Errorf("the restored key over bearer: %d %s, want the route's own 404", p.status, p.body)
	}
	// And the signed transport is not a bearer token's door: §8 step 5 lets a minted key
	// in by its token and nowhere else, so its id in a signature is an unknown caller.
	if p = signedBy(t, srv2, m.id, m.secret, http.MethodPost, "/api/v1/control/show",
		[]byte(`{"slug":"nosuchapp"}`)); p.code != "unpaired" {
		t.Errorf("the restored key signing: %d %s, want unpaired", p.status, p.body)
	}

	// Removal goes back out the same way it came in, and the rewrite carries the
	// boot that is current now rather than the one that wrote it first.
	p = signedBy(t, srv2, id1, sec1, http.MethodPost, "/api/v1/paired/remove", []byte(`{"id":"`+m.id+`"}`))
	if p.status != 200 {
		t.Fatalf("remove on the restored orb: %d %s", p.status, p.body)
	}
	b, _ = os.ReadFile(path)
	if err := json.Unmarshal(b, &pf); err != nil {
		t.Fatal(err)
	}
	if pf.Boot != f2.Boot() {
		t.Errorf("the rewrite kept the old boot: %q vs %q", pf.Boot, f2.Boot())
	}
	if len(pf.Callers) != 1 || pf.Callers[0].ID != id1 {
		t.Errorf("the rewrite kept %d rows: %+v", len(pf.Callers), pf.Callers)
	}

	// And a third boot sees the removal, not the original pair.
	f3, _ := enforced(t, func(o *Orb) { o.SetPairedFile(path) })
	if got := len(f3.Paired()); got != 1 {
		t.Errorf("the third boot restored %d rows, want 1", got)
	}
}

// TestPairedFileIsNotWrittenWhenNothingChanged keeps -paired-file from being a sync loop: the orb's
// own boot writes the file when the list is the one on disk and the boot in it is stale, and after that
// a request that changes nothing leaves the bytes alone.
func TestPairedFileIsNotWrittenWhenNothingChanged(t *testing.T) {
	path := filepath.Join(t.TempDir(), "paired.json")
	f, srv := enforced(t, func(o *Orb) { o.SetPairedFile(path) })
	id, secret := pair(t, srv, f, "Phone", "phone")
	before, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}

	for _, r := range []struct{ method, path, body string }{
		{http.MethodGet, "/api/v1/status", ""},
		{http.MethodPost, "/api/v1/control/show", `{"slug":"no-such-app"}`},
		{http.MethodPost, "/api/v1/config", `{"tz":"UTC"}`},
	} {
		if p := signedBy(t, srv, id, secret, r.method, r.path, []byte(r.body)); p.status >= 500 {
			t.Fatalf("%s: %d %s", r.path, p.status, p.body)
		}
	}
	after, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(before, after) {
		t.Errorf("requests that paired nothing rewrote the list:\n%s\n%s", before, after)
	}
}

// --- §11: the refusal table, against both owners of it -------------------------------

// designSpec walks up from the package directory to the design document, the same way repoFile reaches
// the firmware: the one way a test inside tools/orb-manager knows a path without assuming the worktree.
func designSpec(t *testing.T) string {
	t.Helper()
	dir, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 8; i++ {
		p := filepath.Join(dir, "..", "..", "..", "docs", "specs", "k2-design.md")
		if st, err := os.Stat(p); err == nil && !st.IsDir() {
			return p
		}
		dir = filepath.Join(dir, "..")
	}
	t.Fatal("docs/specs/k2-design.md is not in this tree")
	return ""
}

// firmwareSentences is MSGS[] read the way firmwareRoutes reads ROUTES[]: one regex, and a row that
// does not match it is a failure rather than a skipped row, because a parity test that silently skips
// is how a parity test stops meaning anything.
func firmwareSentences(t *testing.T) []orbauth.Refusal {
	t.Helper()
	src, err := os.ReadFile(repoFile(t, "orb_auth.c"))
	if err != nil {
		t.Fatal(err)
	}
	_, body, found := strings.Cut(string(src), "MSGS[] = {")
	if !found {
		t.Fatal("orb_auth.c has no MSGS[] table to compare against")
	}
	body, _, found = strings.Cut(body, "\n};")
	if !found {
		t.Fatal("orb_auth.c's MSGS[] table never ends")
	}
	row := regexp.MustCompile(`^\s*\{ "([a-z_]+)",\s*(\d+), "([^"]*)"\s*\},$`)
	var out []orbauth.Refusal
	for _, ln := range strings.Split(body, "\n") {
		m := row.FindStringSubmatch(ln)
		if m == nil {
			if strings.Contains(ln, `"`) {
				t.Fatalf("a MSGS[] row the parity test cannot read: %s", ln)
			}
			continue
		}
		n, err := strconv.Atoi(m[2])
		if err != nil {
			t.Fatal(err)
		}
		out = append(out, orbauth.Refusal{Status: n, Code: m[1], Sentence: m[3]})
	}
	if len(out) < 20 {
		t.Fatalf("the firmware's table has %d rows, too few to be the whole refusal list", len(out))
	}
	return out
}

// TestRefusalTableIsTheFirmwareSentenceForSentence is §11's line about the table: the Go package and
// the firmware answer the same code at the same status with the same words, in the same order, because
// a client that has seen one orb's answer has to be able to print the other's.
func TestRefusalTableIsTheFirmwareSentenceForSentence(t *testing.T) {
	c := firmwareSentences(t)
	g := orbauth.Refusals
	if len(c) != len(g) {
		t.Fatalf("the firmware has %d refusal rows, the Go table has %d", len(c), len(g))
	}
	for i := range c {
		if c[i] != g[i] {
			t.Errorf("row %d: firmware %+v, Go %+v", i, c[i], g[i])
		}
	}
}

// TestRefusalTableIsTheDesignTableVerbatim is the same comparison against the document that binds both
// implementations. `full` is the one row the design writes with two statuses, because §3 step 4's
// press race refuses a full list at a 410 while every caller that could still be added hears a 409;
// the table carries the 409 and refusalStatus is the one place the 410 comes from.
func TestRefusalTableIsTheDesignTableVerbatim(t *testing.T) {
	src, err := os.ReadFile(designSpec(t))
	if err != nil {
		t.Fatal(err)
	}
	_, body, found := strings.Cut(string(src), "| code | status | error |")
	if !found {
		t.Fatal("k2-design.md has no refusal table to compare against")
	}
	body, _, _ = strings.Cut(body, "\n\n")
	row := regexp.MustCompile("(?m)^\\| `([a-z_]+)` \\| ([^|]+) \\| `(.+)` \\|$")
	rows := row.FindAllStringSubmatch(body, -1)
	if len(rows) != len(orbauth.Refusals) {
		t.Fatalf("the design's table has %d rows, the Go table has %d", len(rows), len(orbauth.Refusals))
	}
	for i, m := range rows {
		want := orbauth.Refusals[i]
		if m[1] != want.Code || m[3] != want.Sentence {
			t.Errorf("row %d: the design says %q / %q, the table says %q / %q",
				i, m[1], m[3], want.Code, want.Sentence)
		}
		field := strings.TrimSpace(m[2])
		if !strings.Contains(field, strconv.Itoa(want.Status)) {
			t.Errorf("%s: the design says status %q, the table says %d", want.Code, field, want.Status)
		}
		if strings.Contains(field, "/") && want.Code != "full" {
			t.Errorf("%s: a two-status row that is not the design's one exception", want.Code)
		}
	}
}

// TestPairedRemoveForgetsTheCaller is §9's envelope and the removals it sells: the answer names
// the id, the next request from that id is a stranger's, and a person's own row is removable by the
// person whose row it is — which is "forget this phone", and the row's own caller is the one who finds
// out the door is shut.
func TestPairedRemoveForgetsTheCaller(t *testing.T) {
	f, srv := enforced(t)
	id1, sec1 := pair(t, srv, f, "Phone", "phone")

	p := signedBy(t, srv, id1, sec1, http.MethodGet, "/api/v1/paired", nil)
	if p.status != 200 {
		t.Fatalf("paired: %d %s", p.status, p.body)
	}
	if got := fmt.Sprint(fieldOf(p.body, "max")); got != "8" {
		t.Errorf("the list's ceiling = %v, want 8", fieldOf(p.body, "max"))
	}
	if got := fieldOf(p.body, "you"); got != id1 {
		t.Errorf("the list says you=%v, want the caller that asked", got)
	}
	if _, ok := keyedRow(t, p.body, id1); !ok {
		t.Fatalf("the list lost the row that paired: %s", p.body)
	}

	m := mustMint(t, srv, f, id1, sec1, "kiosk", "signed", []string{"read"})
	p = signedBy(t, srv, id1, sec1, http.MethodPost, "/api/v1/paired/remove", []byte(`{"id":"`+m.id+`"}`))
	if p.status != 200 || p.body != `{"removed":"`+m.id+`"}` {
		t.Fatalf("remove: %d %s", p.status, p.body)
	}
	p = signedBy(t, srv, m.id, m.secret, http.MethodGet, "/api/v1/paired", nil)
	p.refusal(t, 401, "unpaired", "pair with this orb first")
	p = signedBy(t, srv, id1, sec1, http.MethodPost, "/api/v1/paired/remove", []byte(`{"id":"`+m.id+`"}`))
	p.refusal(t, 404, "no_such_caller", "no paired caller with that id")

	// Forgetting the phone itself leaves the orb with no callers at all, which is
	// the state §3's begin is written for: the first pairing on an empty orb.
	p = signedBy(t, srv, id1, sec1, http.MethodPost, "/api/v1/paired/remove", []byte(`{"id":"`+id1+`"}`))
	if p.status != 200 {
		t.Fatalf("self-removal: %d %s", p.status, p.body)
	}
	if got := len(f.Paired()); got != 0 {
		t.Errorf("Paired() = %d rows after the orb forgot everyone", got)
	}
	p = signedBy(t, srv, id1, sec1, http.MethodGet, "/api/v1/paired", nil)
	p.refusal(t, 401, "unpaired", "pair with this orb first")
	// The status a caller reads before it signs anything is unaffected: an orb that
	// forgot its callers is still an orb that authenticates.
	if p = dial(t, srv, http.MethodGet, "/api/v1/status", nil, nil); p.status != 200 ||
		fieldOf(p.body, "auth") != float64(1) || fieldOf(p.body, "boot") != f.Boot() {
		t.Errorf("status on an emptied orb: %d %s", p.status, p.body)
	}
}
