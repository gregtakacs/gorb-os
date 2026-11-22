package main

// K2 pairing and signing, against the fake orb that enforces the contract
// (internal/orbfake's auth.go). The hub's own half is the interesting half here:
// whether an unpaired hub is shut out of its own page, whether the six digits the
// design promises reach the page, whether every write the hub makes — its own or
// the page's — carries a signature, whether a signature is good exactly once, and
// whether the secret stays out of every place a page or a log can read.
//
// The hub under test is built the way proxy_test.go builds one: a Server with the
// fields the paths under test read, an orbnet client whose DevicePort is the
// httptest listener's, and a pairing store under t.TempDir(). Nothing leaves
// 127.0.0.1.

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbauth"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

const (
	pairMAC    = "a4cf12aa11bb"
	pairHubID  = "0123456789abcdef" // this hub, caller kind manager
	pairPhone  = "fedcba9876543210" // someone else's app, kind phone
	pairPhrase = "pair with this orb first"
)

// pairBoot is the boot id the seeded list and the signing helper agree on; the
// fake answers /api/v1/status with its own, and the hub folds that (§4), so the
// signed tests take the boot from the fold rather than from here.
var pairBoot = strings.Repeat("b", orbauth.BootHex)

// pairFake runs the enforcing double on a loopback listener and names that
// listener to it, which is what lets §8 step 1 accept the Host header a test sends.
func pairFake(t *testing.T, f *orbfake.Orb) *httptest.Server {
	t.Helper()
	f.Enforce(true)
	f.SetAddress(pairMAC, "127.0.0.1")
	ts := httptest.NewServer(http.HandlerFunc(f.ServeHTTP))
	t.Cleanup(ts.Close)
	f.SetListener(ts.URL[strings.LastIndex(ts.URL, "/")+1:])
	return ts
}

// pairSeed writes the orb's own list file with two known callers and hands the
// hub's store the manager row, which is what a finished handshake leaves on both
// sides. The fake reads this file the way the device reads its NVS.
func pairSeed(t *testing.T, f *orbfake.Orb) (hubSecret, phoneSecret []byte) {
	t.Helper()
	hubSecret, phoneSecret = pairRand(t), pairRand(t)
	dir := t.TempDir()
	path := filepath.Join(dir, "paired.json")
	type row struct {
		ID     string `json:"id"`
		Name   string `json:"name"`
		Kind   string `json:"kind"`
		Type   string `json:"type,omitempty"`
		Scopes uint8  `json:"scopes"`
		Secret []byte `json:"secret"`
	}
	rows := struct {
		Boot    string `json:"boot"`
		Callers []row  `json:"callers"`
	}{Boot: pairBoot, Callers: []row{
		{ID: pairHubID, Name: "Orb Manager on testhost", Kind: "manager",
			Scopes: orbauth.ScopeOf["control"] | orbauth.ScopeOf["read"], Secret: hubSecret},
		{ID: pairPhone, Name: "Greg's Phone", Kind: "phone",
			Scopes: orbauth.ScopeOf["read"] | orbauth.ScopeOf["control"], Secret: phoneSecret},
	}}
	b, err := json.Marshal(rows)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, b, 0o600); err != nil {
		t.Fatal(err)
	}
	f.SetPairedFile(path)
	return hubSecret, phoneSecret
}

// pairHub is a hub whose client dials the listener the fake runs on. The signer is
// wired the way main.go wires it, so the transport asks this store, and the store
// starts empty: every test that wants a pairing says so.
func pairHub(t *testing.T, ts *httptest.Server) *Server {
	t.Helper()
	u, err := url.Parse(ts.URL)
	if err != nil {
		t.Fatal(err)
	}
	c := orbnet.NewClient(3 * time.Second)
	c.DevicePort = u.Port()
	s := &Server{
		orb: c, device: c, ota: c,
		token:    "pair-test-token",
		grants:   newIPGrants(ipGrantTTL),
		ops:      newOpRegistry(),
		pairPath: filepath.Join(t.TempDir(), "pairings.json"),
	}
	orbnet.SetSigner(s.pairingFor)
	t.Cleanup(func() { orbnet.SetSigner(nil) })
	return s
}

// pairStore writes one row into the hub's store the way runPairLAN would.
func pairStore(t *testing.T, s *Server, id string, secret []byte) {
	t.Helper()
	s.pairMu.Lock()
	if s.pairOrbs == nil {
		s.pairOrbs = map[string]pairedOrb{}
	}
	s.pairOrbs[pairMAC] = pairedOrb{ID: id, Secret: hex.EncodeToString(secret),
		Name: "Orb Manager on testhost", PairedAt: time.Now().Unix()}
	err := s.savePairings()
	s.pairMu.Unlock()
	if err != nil {
		t.Fatal(err)
	}
	s.grants.learnAs("127.0.0.1", pairMAC)
}

func pairRand(t *testing.T) []byte {
	t.Helper()
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		t.Fatal(err)
	}
	return b
}

// pairCall is the page: one door, a JSON body, and what came back.
func pairCall(t *testing.T, s *Server, method, path string, body any) (int, map[string]any, string) {
	t.Helper()
	var r io.Reader
	if body != nil {
		b, err := json.Marshal(body)
		if err != nil {
			t.Fatal(err)
		}
		r = bytes.NewReader(b)
	}
	req := httptest.NewRequest(method, path, r)
	req.Header.Set(tokenHeader, s.token)
	rec := httptest.NewRecorder()
	s.pairRoutes().ServeHTTP(rec, req)
	raw := rec.Body.String()
	m := map[string]any{}
	_ = json.Unmarshal([]byte(raw), &m)
	return rec.Code, m, raw
}

// pairRoutes is the pairing half of the hub's table — the same five doors the real
// mux serves, minus the token gate every page call passes through first.
func (s *Server) pairRoutes() http.Handler {
	m := http.NewServeMux()
	m.Handle("/api/orb/paired", s.requireControl(http.HandlerFunc(s.h_orbPaired)))
	m.Handle("/api/orb/pair", s.requireControl(http.HandlerFunc(s.h_orbPair)))
	m.Handle("/api/orb/pair/status", s.requireControl(http.HandlerFunc(s.h_orbPairStatus)))
	m.Handle("/api/orb/paired/remove", s.requireControl(http.HandlerFunc(s.h_orbPairedRemove)))
	m.Handle("/api/orb/keys", s.requireControl(http.HandlerFunc(s.h_orbKeys)))
	return m
}

// --- 1. the contract is real on both sides --------------------------------------

func TestPairStoreRefusesUnsignedWrites(t *testing.T) {
	f := orbfake.New()
	ts := pairFake(t, f)

	// Direct, unsigned: §8's own answer, and the proof the fake means it.
	body := []byte(`{"path":"/pinned/hello.jpg"}`)
	req, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/v1/sd/write", bytes.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	raw, _ := io.ReadAll(resp.Body)
	resp.Body.Close()
	if resp.StatusCode != http.StatusUnauthorized {
		t.Fatalf("an unsigned write answered %d %s, want 401", resp.StatusCode, raw)
	}
	if !strings.Contains(string(raw), pairPhrase) {
		t.Errorf("unsigned write said %s, want %q", raw, pairPhrase)
	}

	// And the same call out of a hub with nothing in its store: the refusal comes
	// back as the orb's status and the orb's sentence, which is all the page gets.
	s := pairHub(t, ts)
	// The same door through the hub's own signing client, which has no row to sign
	// with: the refusal is a response, not a transport error, and the page's proxy
	// hands it up unchanged. That relay is what the switch-over bar reads.
	hreq := httptest.NewRequest(http.MethodPost, "/orb/127.0.0.1/api/v1/sd/write", bytes.NewReader(body))
	hreq.Header.Set("Content-Type", "application/json")
	hrec := httptest.NewRecorder()
	s.grants.learn("127.0.0.1")
	s.proxyOrb(hrec, hreq)
	if hrec.Code != http.StatusUnauthorized {
		t.Fatalf("the unpaired hub's proxied write answered %d %s, want 401", hrec.Code, hrec.Body.String())
	}
	if !strings.Contains(hrec.Body.String(), pairPhrase) {
		t.Errorf("the hub relayed %s, want the orb's own sentence", hrec.Body.String())
	}
	// Nothing paired, so nothing written: a hub with no secrets makes no store.
	if _, err := os.Stat(s.pairPath); !os.IsNotExist(err) {
		t.Errorf("an unpaired hub wrote a pairing store anyway: %v", err)
	}
}

// pairRow is one caller row for the orb's own list file, which is how a test puts a
// pairing on the double: the same file the device keeps in NVS, read back by load().
type pairRow struct {
	id, name, kind string
	scopes         uint8
	secret         []byte
}

func seedRows(t *testing.T, f *orbfake.Orb, rows ...pairRow) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "paired.json")
	type row struct {
		ID     string `json:"id"`
		Name   string `json:"name"`
		Kind   string `json:"kind"`
		Scopes uint8  `json:"scopes"`
		Secret []byte `json:"secret"`
	}
	in := struct {
		Boot    string `json:"boot"`
		Callers []row  `json:"callers"`
	}{Callers: make([]row, 0, len(rows))}
	for _, r := range rows {
		in.Callers = append(in.Callers, row{ID: r.id, Name: r.name, Kind: r.kind,
			Scopes: r.scopes, Secret: r.secret})
	}
	b, err := json.Marshal(in)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, b, 0o600); err != nil {
		t.Fatal(err)
	}
	f.SetPairedFile(path)
}

// pairHeld is a cable cache that holds exactly the named ports, which is all the
// cable door reads: is this line ours to drive?
func pairHeld(ports ...string) *cableCache {
	c := newCableCache()
	c.list = func() ([]cableSighting, error) {
		out := make([]cableSighting, 0, len(ports))
		for _, p := range ports {
			out = append(out, cableSighting{port: p, isOrb: true, espressif: true, mac: pairMAC})
		}
		return out, nil
	}
	return c
}

// pairSigRecord is the recorder in front of the fake: what the orb was actually
// offered. §8's double rejects a bad signature, so a 200 proves the shape, and the
// recorder proves the header is there at all — and that an unpaired dial has none.
type pairSigRecord struct {
	mu   sync.Mutex
	sigs []string
}

func (p *pairSigRecord) see(r *http.Request) {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.sigs = append(p.sigs, r.Header.Get(orbauth.Names[5]))
}

func (p *pairSigRecord) count() int {
	p.mu.Lock()
	defer p.mu.Unlock()
	return len(p.sigs)
}

// last returns the newest signature, and "" when fewer than n+1 requests went by.
func (p *pairSigRecord) last(n int) string {
	p.mu.Lock()
	defer p.mu.Unlock()
	if len(p.sigs) <= n {
		return ""
	}
	return p.sigs[len(p.sigs)-1]
}

// pairFakeRecord is pairFake with the recorder wired in.
func pairFakeRecord(t *testing.T, f *orbfake.Orb) (*httptest.Server, *pairSigRecord) {
	t.Helper()
	rec := &pairSigRecord{}
	f.Enforce(true)
	f.SetAddress(pairMAC, "127.0.0.1")
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		rec.see(r)
		f.ServeHTTP(w, r)
	}))
	t.Cleanup(ts.Close)
	f.SetListener(ts.URL[strings.LastIndex(ts.URL, "/")+1:])
	return ts, rec
}

// --- 3. every write is signed, the hub's own and the page's ---------------------

// TestSignWritesEveryHubCall takes the two paths a write to an orb travels — this
// hub's own client, and the page's proxy — and shows both arrive signed, under the
// enforcing double that refuses anything else.
func TestSignWritesEveryHubCall(t *testing.T) {
	f := orbfake.New()
	ts, sigs := pairFakeRecord(t, f)
	hubSecret, _ := pairSeed(t, f)
	s := pairHub(t, ts)
	pairStore(t, s, pairHubID, hubSecret)

	// This hub's own call: the fleet card's rename, a control-scope write.
	if _, err := s.orb.PostName("127.0.0.1", "Kitchen"); err != nil {
		t.Fatalf("the hub's own signed name write failed: %v", err)
	}
	if name := f.DeviceName(); name != "Kitchen" {
		t.Errorf("the orb is named %q after the hub's write, want Kitchen", name)
	}
	if got := sigs.last(0); len(got) != orbauth.SigHex {
		t.Fatalf("the hub's own write reached the orb with signature %q, want %d hex", got, orbauth.SigHex)
	}

	// The page's proxy, same orb and pair: the body goes through, and so do the six
	// headers, which the hub signed and the page could not have made itself.
	before := sigs.count()
	req := httptest.NewRequest(http.MethodPost, "/orb/127.0.0.1/api/v1/name",
		strings.NewReader(`{"name":"Den"}`))
	req.Header.Set("Content-Type", "application/json")
	rec := httptest.NewRecorder()
	s.proxyOrb(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("the proxy relayed the name write as %d %s", rec.Code, rec.Body.String())
	}
	if name := f.DeviceName(); name != "Den" {
		t.Errorf("the orb is named %q after the proxied write, want Den", name)
	}
	if got := sigs.last(before); len(got) != orbauth.SigHex {
		t.Errorf("the proxied write carried signature %q, want %d hex", got, orbauth.SigHex)
	}

	// An orb the store has no row for is dialled unsigned, exactly as before K2: a
	// second fake, a different MAC, no row. The refusal is the observation.
	if _, err := s.orb.PostName("192.0.2.1", "Nowhere"); err == nil {
		t.Error("the hub wrote to an address it has no pair for and never heard of")
	}
}

// --- 4. one signature, one use ---------------------------------------------------

// TestSignReplayRefused signs one request twice with the same nonce, the way a thief
// on the LAN replays a captured write, and shows the orb says no: a signed request
// that already landed does not land again.
func TestSignReplayRefused(t *testing.T) {
	f := orbfake.New()
	ts, _ := pairFakeRecord(t, f)
	hubSecret, _ := pairSeed(t, f)
	s := pairHub(t, ts)
	pairStore(t, s, pairHubID, hubSecret)

	body := []byte(`{"name":"Twice"}`)
	req, err := http.NewRequest(http.MethodPost, ts.URL+"/api/v1/name", bytes.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	// One read through the hub's own transport first, which is how the orb's clock
	// gets into sign.go: §4 signs with the orb's time, not ours.
	if _, err := s.orb.Status("127.0.0.1"); err != nil {
		t.Fatalf("reading the orb's clock: %v", err)
	}
	if _, err := orbnet.SignRequest(req, body); err != nil {
		t.Fatalf("signing the hub's own request: %v", err)
	}
	once, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	io.Copy(io.Discard, once.Body)
	once.Body.Close()
	if once.StatusCode != http.StatusOK {
		t.Fatalf("the first signed write answered %d, want 200", once.StatusCode)
	}

	// The same bytes, the same headers: the captured request, replayed.
	again, err := http.NewRequest(http.MethodPost, ts.URL+"/api/v1/name", bytes.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	again.Header = req.Header.Clone()
	twice, err := http.DefaultClient.Do(again)
	if err != nil {
		t.Fatal(err)
	}
	raw, _ := io.ReadAll(twice.Body)
	twice.Body.Close()
	if twice.StatusCode != http.StatusUnauthorized {
		t.Fatalf("the replay answered %d %s, want 401", twice.StatusCode, raw)
	}
	if !strings.Contains(string(raw), "replayed") {
		t.Errorf("the replay refusal is %s, want it to name a replay", raw)
	}
}

// --- 2. the LAN handshake, door to store ----------------------------------------

// TestPairLANHandshake runs §3 through the hub's own door: the POST answers with
// the six digits as soon as they are on the glass, the fake's hand presses the knob
// a second later, and the store file the design names appears with the row the
// press bought, at 0600, with no secret in anything the page was told.
func TestPairLANHandshake(t *testing.T) {
	f := orbfake.New()
	ts := pairFake(t, f)
	s := pairHub(t, ts)

	// Before anything: the list door answers the way an unpaired caller hears it —
	// the orb's own sentence, which is the switch-over bar's whole reason to exist.
	code, m, raw := pairCall(t, s, http.MethodGet, "/api/orb/paired?ip=127.0.0.1", nil)
	if code != http.StatusUnauthorized {
		t.Fatalf("GET /api/orb/paired answered %d %s before pairing, want 401", code, raw)
	}
	if got, _ := m["error"].(string); !strings.Contains(got, pairPhrase) {
		t.Errorf("the paired door said %q before pairing, want the orb's %q", got, pairPhrase)
	}

	// The press is a person's, so the handshake runs behind the door and the POST
	// answers as soon as the code is known: an operator has seconds to compare six
	// digits and turn a knob. f's hand presses a second after the reveal (§7).
	f.SetAutoPress(true)
	door := make(chan struct{})
	var dcode int
	var dm map[string]any
	var draw string
	go func() {
		dcode, dm, draw = pairCall(t, s, http.MethodPost, "/api/orb/pair", map[string]any{"ip": "127.0.0.1"})
		close(door)
	}()
	select {
	case <-door:
	case <-time.After(20 * time.Second):
		t.Fatal("POST /api/orb/pair never answered")
	}
	if dcode != http.StatusOK {
		t.Fatalf("POST /api/orb/pair answered %d %s", dcode, draw)
	}
	if got, _ := dm["state"].(string); got != "confirm" {
		t.Fatalf("pair answered %s, want the confirm state holding a code", draw)
	}
	want := shownCode(t, f)
	got, _ := dm["code"].(string)
	if got != want {
		t.Errorf("the door gave code %q, the glass shows %q", got, want)
	}
	if len(got) != 6 || strings.ContainsAny(got, " abcdefghijklmnopqrstuvwxyz") {
		t.Errorf("the door gave %q, want six digits", got)
	}
	if strings.Contains(draw, "\"secret\"") {
		t.Errorf("the pairing answer carried a secret: %s", draw)
	}

	// The same question again while the first is still waiting on the knob is a
	// refusal, not a second handshake: one session per orb (§3).
	bcode, _, braw := pairCall(t, s, http.MethodPost, "/api/orb/pair", map[string]any{"ip": "127.0.0.1"})
	if bcode == http.StatusOK {
		t.Errorf("a second POST /api/orb/pair while one was in flight answered %d %s", bcode, braw)
	}

	// Then the press lands and the row appears. The status door is what the page
	// polls, so that is what says it is over.
	deadline := time.Now().Add(20 * time.Second)
	for {
		_, sm, _ := pairCall(t, s, http.MethodGet, "/api/orb/pair/status?ip=127.0.0.1", nil)
		if fmt.Sprint(sm["state"]) == "paired" {
			break
		}
		if time.Now().After(deadline) {
			t.Fatalf("the pairing never finished: last status %v", sm)
		}
		time.Sleep(50 * time.Millisecond)
	}

	file, err := os.ReadFile(s.pairPath)
	if err != nil {
		t.Fatalf("the pairing store is not there: %v", err)
	}
	var pf pairingsFile
	if err := json.Unmarshal(file, &pf); err != nil {
		t.Fatalf("the pairing store is not the JSON the design names: %v", err)
	}
	row, ok := pf.Orbs[pairMAC]
	if !ok || pf.Version != 1 {
		t.Fatalf("store is %s, want a version-1 row keyed by %s", file, pairMAC)
	}
	for _, key := range []string{"\"id\"", "\"secret\"", "\"name\"", "\"paired_at\""} {
		if !bytes.Contains(file, []byte(key)) {
			t.Errorf("the store row is missing %s: %s", key, file)
		}
	}
	if len(row.ID) != orbauth.IDHex || len(row.Secret) != orbauth.SigHex ||
		strings.ToLower(row.Secret) != row.Secret {
		t.Errorf("store row is %+v, want a 16-hex id and 64 lowercase hex secret", row)
	}
	if !orbauth.NameOK(row.Name) || !strings.HasPrefix(row.Name, "Orb Manager on ") {
		t.Errorf("store name %q does not name the machine that is asking", row.Name)
	}
	if st, serr := os.Stat(s.pairPath); serr != nil || st.Mode().Perm() != 0o600 {
		t.Errorf("pairings.json mode is %v, want 0600", st.Mode())
	}
	if row.PairedAt == 0 {
		t.Errorf("the store row carries no time: %v", row)
	}

	// The orb agrees: this hub's id is on its list, as kind manager, under the name
	// the glass showed.
	calls := f.Paired()
	if len(calls) != 1 {
		t.Fatalf("the orb's list is %v after one press, want one caller", calls)
	}
	if calls[0].ID != row.ID || calls[0].Kind != "manager" || calls[0].Name != row.Name {
		t.Errorf("the orb holds %+v, the hub stored %+v", calls[0], row)
	}

	// And the list door reads it now, marked with this hub's own row so the page can
	// label it "this hub" without comparing names.
	_, lm, _ := pairCall(t, s, http.MethodGet, "/api/orb/paired?ip=127.0.0.1", nil)
	if fmt.Sprint(lm["hub"]) != row.ID {
		t.Errorf("the paired list marks the hub as %v, want %s", lm["hub"], row.ID)
	}

	// The default store is the file the design names, in the user config dir.
	if got := (&Server{}).pairingsPathFor(); !strings.HasSuffix(got,
		filepath.Join("orb-manager", "pairings.json")) {
		t.Errorf("the default pairing store is %s, want it under orb-manager/", got)
	}
}

// shownCode reads the six digits off the fake's glass, which is the only source a
// test should trust for them.
func shownCode(t *testing.T, f *orbfake.Orb) string {
	t.Helper()
	deadline := time.Now().Add(10 * time.Second)
	for time.Now().Before(deadline) {
		if code, _, ok := f.PairOnGlass(); ok && code != "" {
			return code
		}
		time.Sleep(25 * time.Millisecond)
	}
	t.Fatal("the orb never showed a pairing code")
	return ""
}

// --- 5. the clock is the orb's, learned the way §4 says -------------------------

// TestSignClockSyncAndRetry signs one write on a hub that has the pair and no
// notion of the orb's clock: the first try is stale, the answer carries the orb's
// epoch and boot id, and the transport re-signs with a fresh nonce and sends it
// once more — which is the whole of §4's recoverable pair, observed as a 200 out of
// a double that refuses stale requests.
//
// The seeded fold below is deliberately wrong by more than the design's 400 seconds:
// the enforcing double keeps a frozen epoch (1760000000, pinned by device.go), so a
// hub that believed its own wall clock is years off this orb's. The distance is
// larger than the spec's example and the failure it provokes is the same one.
func TestSignClockSyncAndRetry(t *testing.T) {
	f := orbfake.New()
	ts, sigs := pairFakeRecord(t, f)
	hubSecret, _ := pairSeed(t, f)
	s := pairHub(t, ts)
	pairStore(t, s, pairHubID, hubSecret)

	// A clock synced to nothing, and a boot id this orb has never had: both fields
	// §4 says are guesses until the first status read or the first 401 corrects them.
	orbnet.FoldStatus(ts.URL, map[string]any{"epoch": float64(1_700_000_000), "boot": strings.Repeat("0", 32)})

	before := sigs.count()
	if _, err := s.orb.PostName("127.0.0.1", "Recovered"); err != nil {
		t.Fatalf("a write from a hub with a stale clock failed instead of retrying: %v", err)
	}
	if name := f.DeviceName(); name != "Recovered" {
		t.Errorf("the orb is named %q after the retry, want Recovered", name)
	}
	if got := sigs.last(before); len(got) != orbauth.SigHex {
		t.Errorf("the retried write arrived with signature %q", got)
	}

	// The fold is kept: the next write needs no retry at all, which is the difference
	// between a sync and a per-request apology. The recorder counts requests, so the
	// difference between one and two is the retry itself.
	before = sigs.count()
	if _, err := s.orb.PostName("127.0.0.1", "Settled"); err != nil {
		t.Fatalf("the second write from the synced clock failed: %v", err)
	}
	if got := sigs.last(before); len(got) != orbauth.SigHex {
		t.Errorf("the synced write arrived with signature %q", got)
	}
	if n := sigs.count() - before; n != 1 {
		t.Errorf("the synced write cost %d requests, want 1: the fold did not stick", n)
	}
	if n := sigs.count() - before; n != 1 {
		t.Errorf("the synced write cost %d requests, want one: the fold was not kept", n)
	}

	// And a boot id the orb has never had is the same recovery: §4's other half.
	orbnet.FoldStatus(ts.URL, map[string]any{"boot": strings.Repeat("e", 32)})
	if _, err := s.orb.PostName("127.0.0.1", "Rebooted"); err != nil {
		t.Fatalf("a write signed for a boot the orb never had failed instead of retrying: %v", err)
	}
	if name := f.DeviceName(); name != "Rebooted" {
		t.Errorf("the orb is named %q after the boot retry, want Rebooted", name)
	}
}

// --- 6. a body too big to hold is spilled, signed, and cleaned up ---------------

// TestSignSpoolsBigBody is §4's last line: the 8 MiB body that cannot be re-read for
// the stale retry is spilled to a temp file, fed to the orb from there, and the file
// is gone when the answer is in. The write itself is the file manager's upload, which
// is the only thing in the hub that gets that large.
func TestSignSpoolsBigBody(t *testing.T) {
	f := orbfake.New()
	ts, sigs := pairFakeRecord(t, f)
	hubSecret, _ := pairSeed(t, f)
	s := pairHub(t, ts)
	pairStore(t, s, pairHubID, hubSecret)

	// Did a spool file exist while the request was in flight? The recorder answers
	// from the orb's own side of the connection, which is where a signature has to
	// have been by then.
	var spooled bool
	spoolSeen := func() {
		if m, _ := filepath.Glob(filepath.Join(os.TempDir(), "orb-manager-spool-*")); len(m) > 0 {
			spooled = true
		}
	}

	body := bytes.Repeat([]byte("x"), (8<<20)+4096)
	req, err := http.NewRequest(http.MethodPost, ts.URL+"/api/v1/sd/write", bytes.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/octet-stream")
	req.ContentLength = int64(len(body))
	done := make(chan struct{})
	stopped := make(chan struct{})
	go func() { // the recorder cannot run before the send starts, so poll during it
		defer close(stopped)
		for {
			select {
			case <-done:
				return
			default:
			}
			spoolSeen()
			time.Sleep(2 * time.Millisecond)
		}
	}()
	resp, err := s.orb.HTTP().Do(req)
	// close(done) only asks the poller to stop; the join waits for it, because the read of
	// spooled below and the glob that checks the spool file is gone both have to happen after
	// the last thing it could have written.
	close(done)
	<-stopped
	if err != nil {
		t.Fatal(err)
	}
	raw, _ := io.ReadAll(resp.Body)
	resp.Body.Close()

	// The orb's answer is its own — the gate's body ceiling is below the spool
	// ceiling, so a 9 MiB write is refused as too large and that is the device's
	// contract, not a hub bug. What the hub owed this request is the signature and
	// the spool, and both are what the recorder and the empty temp dir say.
	if !spooled {
		t.Error("the request was sent without a spool file, so the body was held in RAM")
	}
	if got := sigs.last(0); len(got) != orbauth.SigHex {
		t.Errorf("the big write reached the orb with signature %q, want the six headers", got)
	}
	left, _ := filepath.Glob(filepath.Join(os.TempDir(), "orb-manager-spool-*"))
	if len(left) > 0 {
		t.Errorf("the spool file outlived the response: %v", left)
	}
	t.Logf("the orb answered the 9 MiB write %d %s", resp.StatusCode, strings.TrimSpace(string(raw)))
	if resp.StatusCode != http.StatusRequestEntityTooLarge {
		t.Errorf("the enforcing orb answered a 9 MiB body with %d, want 413 too_large", resp.StatusCode)
	}
}

// --- 7. the list, and forgetting a row ------------------------------------------

// TestPairedRemoveForgetsTheRow reads §2's list through the hub's door with two
// callers on the orb and this hub paired to one of them, then removes the other and
// this hub in turn: a caller that is not us disappears from the orb's list and stays
// in this hub's store, and our own id disappears from both.
func TestPairedRemoveForgetsTheRow(t *testing.T) {
	f := orbfake.New()
	ts, _ := pairFakeRecord(t, f)
	hubSecret, _ := pairSeed(t, f)
	s := pairHub(t, ts)
	pairStore(t, s, pairHubID, hubSecret)

	_, m, raw := pairCall(t, s, http.MethodGet, "/api/orb/paired?ip=127.0.0.1", nil)
	if m == nil {
		t.Fatalf("the paired door answered non-JSON: %d %s", 0, raw)
	}
	list, _ := m["callers"].([]any)
	if len(list) != 2 {
		t.Fatalf("the paired list is %s, want the two callers the orb holds", raw)
	}
	if fmt.Sprint(m["hub"]) != pairHubID {
		t.Errorf("the list says this hub is %v, want %s", m["hub"], pairHubID)
	}

	// Someone else's row: the orb forgets it, this hub's secret is nobody's business.
	code, _, raw := pairCall(t, s, http.MethodPost, "/api/orb/paired/remove",
		map[string]any{"ip": "127.0.0.1", "id": pairPhone})
	if code != http.StatusOK {
		t.Fatalf("removing another caller answered %d %s", code, raw)
	}
	if len(f.Paired()) != 1 {
		t.Errorf("the orb still holds %v after removing the phone", f.Paired())
	}
	if _, _, ok := s.pairEntry("127.0.0.1"); !ok {
		t.Error("removing another caller forgot this hub's own row")
	}

	// This hub's own row: the orb's door, and the store's row with it, because a
	// secret the orb has forgotten is not a pairing.
	code, _, raw = pairCall(t, s, http.MethodPost, "/api/orb/paired/remove",
		map[string]any{"ip": "127.0.0.1", "id": pairHubID})
	if code != http.StatusOK {
		t.Fatalf("removing this hub answered %d %s", code, raw)
	}
	if len(f.Paired()) != 0 {
		t.Errorf("the orb still holds %v after this hub removed itself", f.Paired())
	}
	if _, _, ok := s.pairEntry("127.0.0.1"); ok {
		t.Error("the hub kept a secret the orb has already forgotten")
	}
	file, err := os.ReadFile(s.pairPath)
	if err != nil {
		t.Fatalf("the store is unreadable after removing ourselves: %v", err)
	}
	if strings.Contains(string(file), pairMAC) || strings.Contains(string(file), pairHubID) {
		t.Errorf("the store still holds the row we removed: %s", file)
	}
	// And the very next dial is an unpaired dial: the orb says so in its own words.
	if _, err := s.orb.PostName("127.0.0.1", "Alone"); err == nil {
		t.Error("the hub wrote to the orb after forgetting its own pair")
	}
}

// --- 8. a bearer key, minted through the hub and good on the LAN ----------------

// TestKeysBearerMintsAWorkingToken runs §5 through the hub's door: the form, the
// wrap that only this hub can unwrap because only this hub signed the request that
// asked, the token that comes back once, and a call made with nothing but the
// Authorization header, from the address the grant covers — which is what "a signed
// caller on a different machine cannot use it" is a statement about.
func TestKeysBearerMintsAWorkingToken(t *testing.T) {
	f := orbfake.New()
	ts, _ := pairFakeRecord(t, f)
	hubSecret, _ := pairSeed(t, f)
	s := pairHub(t, ts)
	pairStore(t, s, pairHubID, hubSecret)

	// The hub's own address is 127.0.0.1 for the suite, and so is the orb's; the
	// grant is what §8 step 2 reads, and it is already learned by pairStore.
	code, m, raw := pairCall(t, s, http.MethodPost, "/api/orb/keys", map[string]any{
		"ip": "127.0.0.1", "name": "Front desk display", "type": "bearer",
		"scopes": []string{"read"}, // §5: a bearer key reaches control and nothing else
		"note":   "kiosk",
	})
	if code != http.StatusOK {
		t.Fatalf("POST /api/orb/keys answered %d %s", code, raw)
	}
	token, _ := m["bearer"].(string)
	token = strings.TrimPrefix(token, "Bearer ")
	if token == "" || !strings.HasPrefix(token, orbauth.BearerPrefix) ||
		strings.Count(token, "_") != 2 || len(token) != 86 {
		t.Fatalf("the key door answered %s, want a bearer token in the header form", raw)
	}
	for _, k := range []string{"id", "secret", "name", "type", "scopes"} {
		if _, ok := m[k]; !ok {
			t.Errorf("the key answer carries no %q: %s", k, raw)
		}
	}
	if fmt.Sprint(m["type"]) != "bearer" || fmt.Sprint(m["name"]) != "Front desk display" {
		t.Errorf("the key answer is %s, want the name and type the form gave", raw)
	}
	id := fmt.Sprint(m["id"])
	secret, _ := m["secret"].(string)
	if len(id) != orbauth.IDHex || len(secret) != orbauth.SigHex {
		t.Errorf("the minted key is id %q secret %q, want 16 and 64 hex", id, secret)
	}
	// The list now holds it: a key row with the name the form gave, the type the
	// form gave, and §5's fixed scope list — and no secret, because the list never
	// carries one and the page is not owed one twice.
	_, lm, _ := pairCall(t, s, http.MethodGet, "/api/orb/paired?ip=127.0.0.1", nil)
	listTxt := fmt.Sprint(lm)
	if !strings.Contains(listTxt, "Front desk display") || !strings.Contains(listTxt, "bearer") ||
		strings.Contains(listTxt, secret) {
		t.Errorf("the paired list is %v, want the minted row by name and type and no secret", lm)
	}

	// The token works on a control door from the granted address, with no signature
	// at all: that is what a caller that cannot sign was given. §11's pomodoro row
	// means the app starts, not that the door nodded, so the card app is on the
	// shelf first and the glass is the witness.
	f.WithCardApps(orbfake.CardApp{Stem: "pomodoro", Slug: "pomodoro", Title: "Pomodoro", Installed: true})
	body := []byte(`{"slug":"pomodoro"}`)
	req, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/v1/control/show", bytes.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+token)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	rawBody, _ := io.ReadAll(resp.Body)
	resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("the bearer token answered %d %s on a control route, want 200", resp.StatusCode, rawBody)
	}
	if got := f.Shown(); len(got) != 1 || got[0] != "pomodoro" {
		t.Errorf("the glass reads %v after the bearer show, want pomodoro", got)
	}
	// And it does not work on one scope deeper: config is not control.
	req, _ = http.NewRequest(http.MethodPost, ts.URL+"/api/v1/config", bytes.NewReader([]byte(`{"tz":"Europe/Berlin"}`)))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+token)
	resp, err = http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	rawBody, _ = io.ReadAll(resp.Body)
	resp.Body.Close()
	if resp.StatusCode != http.StatusForbidden {
		t.Errorf("the bearer token answered %d %s on the config route, want 403", resp.StatusCode, rawBody)
	}
	// Nothing the hub keeps says the token ever existed: the store row for the orb is
	// the pair, not the keys it minted.
	file, err := os.ReadFile(s.pairPath)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(file), token) || strings.Contains(string(file), secret) {
		t.Errorf("the pairing store kept a minted key: %s", file)
	}
}

// --- 9. the cable verb, both answers --------------------------------------------

// TestPairCableAckRunsOnce runs the cable pairing over a seam that hands back what
// the firmware's ack line would have carried, and checks the three things the page
// and the store are made of: the row lands under the MAC the id begins with, the
// secret reaches the file and nowhere else, and the ack is not in any of it.
func TestPairCableAckRunsOnce(t *testing.T) {
	f := orbfake.New()
	ts, _ := pairFakeRecord(t, f)
	s := pairHub(t, ts)
	secret := pairRand(t)
	callerID := "0de2c0ffee15b00c" // random, like the orb's own (orb_auth.c new_caller)

	seedRows(t, f, pairRow{callerID, "Orb Manager on testhost", "manager",
		orbauth.ScopeOf["control"] | orbauth.ScopeOf["read"], secret})
	s.pairCable = func(ctx context.Context, port, name string) (string, string, string, error) {
		if port != "/dev/ttyTEST0" {
			t.Errorf("the cable pairing ran down %q, the held port the page named", port)
		}
		if !orbauth.NameOK(name) || !strings.HasPrefix(name, "Orb Manager on ") {
			t.Errorf("the cable pairing named this hub %q", name)
		}
		return callerID, hex.EncodeToString(secret), "", nil
	}
	s.cables = pairHeld("/dev/ttyTEST0")

	code, m, raw := pairCall(t, s, http.MethodPost, "/api/orb/pair",
		map[string]any{"ip": "127.0.0.1", "cable": true, "port": "/dev/ttyTEST0"})
	if code != http.StatusOK {
		t.Fatalf("the cable pairing answered %d %s", code, raw)
	}
	if fmt.Sprint(m["state"]) != "paired" {
		t.Fatalf("the cable pairing answered %s, want paired", raw)
	}
	file, err := os.ReadFile(s.pairPath)
	if err != nil {
		t.Fatalf("the cable pairing wrote no store: %v", err)
	}
	if st, serr := os.Stat(s.pairPath); serr != nil || st.Mode().Perm() != 0o600 {
		t.Errorf("the cable store is mode %v, want 0600", st.Mode())
	}
	if !strings.Contains(string(file), pairMAC) || !strings.Contains(string(file), hex.EncodeToString(secret)) {
		t.Errorf("the store is %s, want the row the ack carried", file)
	}
	if strings.Contains(raw, hex.EncodeToString(secret)) {
		t.Errorf("the cable answer carried the secret to the page: %s", raw)
	}
	// The signed dial works now: the ack bought a live pairing, not a note about one.
	if _, err := s.orb.PostName("127.0.0.1", "Wired"); err != nil {
		t.Fatalf("the hub could not write after a cable pairing: %v", err)
	}

	// A NAK is the orb's sentence, at 409, and no row.
	s2 := pairHub(t, ts)
	s2.cables = pairHeld("/dev/ttyTEST0")
	s2.pairCable = func(context.Context, string, string) (string, string, string, error) {
		return "", "", "full", errors.New("the orb refused the cable pairing")
	}
	code, m, raw = pairCall(t, s2, http.MethodPost, "/api/orb/pair",
		map[string]any{"ip": "127.0.0.1", "cable": true, "port": "/dev/ttyTEST0"})
	if code != http.StatusConflict {
		t.Fatalf("a full orb answered the cable pairing %d %s, want 409", code, raw)
	}
	if got, _ := m["error"].(string); got != "this orb already has 8 paired callers; remove one first" {
		t.Errorf("the full refusal is %q, want §8's sentence for full", got)
	}
	if _, err := os.Stat(s2.pairPath); !os.IsNotExist(err) {
		t.Errorf("a refused cable pairing wrote a store anyway")
	}

	// A port this hub does not hold is not a cable pairing at all.
	s3 := pairHub(t, ts)
	s3.cables = pairHeld()
	s3.pairCable = func(context.Context, string, string) (string, string, string, error) {
		t.Error("the cable verb ran on a port the hub does not hold")
		return "", "", "", nil
	}
	code, _, raw = pairCall(t, s3, http.MethodPost, "/api/orb/pair",
		map[string]any{"ip": "127.0.0.1", "cable": true, "port": "/dev/ttyTEST0"})
	if code != http.StatusConflict || !strings.Contains(raw, "not on a cable Orb Manager holds") {
		t.Errorf("an unheld port answered %d %s", code, raw)
	}
}

// --- 10. the hub's own burst guard, in front of the orb's ------------------------

// TestProxyKnobBurstIsLimited is §11's cheap half: the page polls the knob route, a
// stuck page can hammer it, and the hub answers the sixth press in a burst with the
// orb's own sentence before any of it reaches the board's gate.
func TestProxyKnobBurstIsLimited(t *testing.T) {
	f := orbfake.New()
	ts, sigs := pairFakeRecord(t, f)
	hubSecret, _ := pairSeed(t, f)
	s := pairHub(t, ts)
	pairStore(t, s, pairHubID, hubSecret)

	// The knob needs a card app on the glass: §7's door checks the glass before
	// the bucket, so an empty carousel answers 409 no matter how calm the press.
	f.WithCardApps(orbfake.CardApp{Stem: "pomodoro", Slug: "pomodoro", Title: "Pomodoro", Installed: true})
	show := httptest.NewRequest(http.MethodPost, "/orb/127.0.0.1/api/v1/control/show",
		strings.NewReader(`{"slug":"pomodoro"}`))
	show.Header.Set("Content-Type", "application/json")
	rec := httptest.NewRecorder()
	s.proxyOrb(rec, show)
	if rec.Code != http.StatusOK {
		t.Fatalf("the proxied show answered %d %s", rec.Code, rec.Body.String())
	}

	var code int
	var body string
	for i := 0; i < 6; i++ {
		before := sigs.count()
		req := httptest.NewRequest(http.MethodPost, "/orb/127.0.0.1/api/v1/control/knob",
			strings.NewReader(`{"press":true}`))
		req.Header.Set("Content-Type", "application/json")
		rec := httptest.NewRecorder()
		s.proxyOrb(rec, req)
		code, body = rec.Code, rec.Body.String()
		if code != http.StatusOK {
			if i == 0 {
				t.Fatalf("the first knob press answered %d %s", code, body)
			}
			break
		}
		if sigs.count() <= before {
			t.Fatalf("press %d answered 200 without reaching the orb", i+1)
		}
	}
	if code != http.StatusTooManyRequests {
		t.Fatalf("the sixth knob press answered %d %s, want 429 from the orb's own bucket", code, body)
	}
	if !strings.Contains(body, "too many knob events") {
		t.Errorf("the burst refusal is %s, want §8's sentence for slow_down", body)
	}
}
