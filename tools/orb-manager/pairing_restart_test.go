package main

// F12 (Bronze bench 2026-11-20): a hub stopped and started again on the same
// config dir must go on signing with the pairing its pairings.json holds, and a
// hub that pairs an orb again must not leave its old caller on the orb's list.
//
// The bench shape is reproduced step for step: the hub pairs over the LAN, the
// page then does what every card read does — POST /api/orb/allow with the address
// and no MAC (web/app.js readOrb) — and the hub is replaced by a new process state
// built from the same state.json and pairings.json, as main builds it. The fake
// enforces the K2 gate, so an unsigned call answers 401 exactly as the orb's
// "auth: refused GET … unpaired" does.

import (
	"bytes"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfleet"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// restartHub is one launch of the hub on a config dir: newHub as main builds it,
// the dial port pointed at the fake, the state and pairing files under dir, the
// remembered addresses loaded, and the signer wired the way main wires it.
func restartHub(t *testing.T, ts *httptest.Server, dir string) *Server {
	t.Helper()
	u, err := url.Parse(ts.URL)
	if err != nil {
		t.Fatal(err)
	}
	s := newHub()
	for _, c := range []*orbnet.Client{s.orb, s.device, s.ota, s.preview} {
		c.DevicePort = u.Port()
	}
	s.token = "restart-test-token"
	s.statePath = filepath.Join(dir, "state.json")
	s.loadState()
	orbnet.SetSigner(s.pairingFor)
	t.Cleanup(func() { orbnet.SetSigner(nil) })
	return s
}

// pairOnce runs the LAN handshake through the hub's own door with the fake's hand
// on the knob, and answers the caller id the orb added.
func pairOnce(t *testing.T, s *Server, f *orbfake.Orb) string {
	t.Helper()
	before := map[string]bool{}
	for _, c := range f.Paired() {
		before[c.ID] = true
	}
	f.SetAutoPress(true)
	if code, _, raw := pairCall(t, s, http.MethodPost, "/api/orb/pair", map[string]any{"ip": "127.0.0.1"}); code != http.StatusOK {
		t.Fatalf("POST /api/orb/pair answered %d %s", code, raw)
	}
	deadline := time.Now().Add(20 * time.Second)
	for {
		_, sm, _ := pairCall(t, s, http.MethodGet, "/api/orb/pair/status?ip=127.0.0.1", nil)
		if fmt.Sprint(sm["state"]) == "paired" {
			break
		}
		if fmt.Sprint(sm["state"]) == "ended" || time.Now().After(deadline) {
			t.Fatalf("the pairing did not finish: %v", sm)
		}
		time.Sleep(50 * time.Millisecond)
	}
	for _, c := range f.Paired() {
		if !before[c.ID] {
			return c.ID
		}
	}
	t.Fatal("the orb added no caller for the press")
	return ""
}

// pageAllow is the card read's first call: the address, and no MAC.
func pageAllow(t *testing.T, s *Server) {
	t.Helper()
	req := httptest.NewRequest(http.MethodPost, "/api/orb/allow", bytes.NewReader([]byte(`{"ip":"127.0.0.1"}`)))
	rec := httptest.NewRecorder()
	s.handleAllowIP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("POST /api/orb/allow answered %d %s", rec.Code, rec.Body.String())
	}
}

func TestPairingSurvivesARestart(t *testing.T) {
	f := orbfake.New()
	ts := pairFake(t, f)
	dir := t.TempDir()

	first := restartHub(t, ts, dir)
	// The bench hub heard the orb's mDNS check-ins, so a live fleet row claimed the
	// address; that claim is what kept the first process signing after the card read
	// unbound its grant, and it is exactly what a restart does not bring back
	// (orbfleet.Restore never restores presence).
	if _, err := first.fleet.Observe(orbfleet.Observation{MAC: pairMAC, Instance: "orb-aa11bb", IP: "127.0.0.1", Port: 80, At: time.Now()}); err != nil {
		t.Fatal(err)
	}
	id := pairOnce(t, first, f)
	pageAllow(t, first)
	first.saveState()
	if code, m, raw := pairCall(t, first, http.MethodGet, "/api/orb/paired?ip=127.0.0.1", nil); code != http.StatusOK || fmt.Sprint(m["hub"]) != id {
		t.Fatalf("the hub that paired could not read the list signed: %d %s", code, raw)
	}

	// Stop, start: nothing of the first process survives but its files.
	second := restartHub(t, ts, dir)
	if _, e, ok := second.pairEntry("127.0.0.1"); !ok || e.ID != id {
		t.Fatalf("the restarted hub finds no stored pairing for the orb's address (row %+v, ok %v); "+
			"its grant is bound to %q", e, ok, second.grants.bound("127.0.0.1"))
	}
	code, m, raw := pairCall(t, second, http.MethodGet, "/api/orb/paired?ip=127.0.0.1", nil)
	if code != http.StatusOK {
		t.Fatalf("after a restart the signed list read answered %d %s, want 200 signed as %s", code, raw, id)
	}
	if fmt.Sprint(m["you"]) != id || fmt.Sprint(m["hub"]) != id {
		t.Errorf("after a restart the orb heard caller %v and the hub claims %v, want %s", m["you"], m["hub"], id)
	}
	if n := len(f.Paired()); n != 1 {
		t.Errorf("the orb lists %d callers after one pairing and a restart, want 1", n)
	}
}

// rebootableFake is one orb on one listener whose double can be replaced by a fresh
// one restored from the same -paired-file: the orb after a reboot, which is how a
// second pairing gets past the first one's PairedKeepS window without a clock seam.
type rebootableFake struct {
	cur  atomic.Pointer[orbfake.Orb]
	file string
	ts   *httptest.Server
}

func newRebootableFake(t *testing.T) *rebootableFake {
	t.Helper()
	rf := &rebootableFake{file: filepath.Join(t.TempDir(), "paired.json")}
	rf.ts = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		rf.cur.Load().ServeHTTP(w, r)
	}))
	t.Cleanup(rf.ts.Close)
	rf.reboot()
	return rf
}

func (rf *rebootableFake) reboot() *orbfake.Orb {
	f := orbfake.New()
	f.Enforce(true)
	f.SetAddress(pairMAC, "127.0.0.1")
	f.SetListener(rf.ts.URL[strings.LastIndex(rf.ts.URL, "/")+1:])
	f.SetPairedFile(rf.file)
	rf.cur.Store(f)
	return f
}

// A second press for an orb the hub already holds a row for replaces the row and
// takes the old caller off the orb, so re-pairing never fills the orb's slots.
func TestRepairRetiresTheOldCaller(t *testing.T) {
	rf := newRebootableFake(t)
	s := restartHub(t, rf.ts, t.TempDir())

	first := pairOnce(t, s, rf.cur.Load())
	f := rf.reboot()
	if n := len(f.Paired()); n != 1 {
		t.Fatalf("the rebooted double restored %d callers, want the first pairing's 1", n)
	}
	second := pairOnce(t, s, f)
	if first == second {
		t.Fatalf("the orb handed the same caller id twice: %s", first)
	}
	if _, e, ok := s.pairEntry("127.0.0.1"); !ok || e.ID != second {
		t.Fatalf("the store holds %+v after the re-pair, want the new caller %s", e, second)
	}
	deadline := time.Now().Add(5 * time.Second)
	for {
		ids := []string{}
		for _, c := range f.Paired() {
			ids = append(ids, c.ID)
		}
		if len(ids) == 1 && ids[0] == second {
			break
		}
		if time.Now().After(deadline) {
			t.Fatalf("the orb lists %v after a re-pair, want only the new caller %s (old %s retired)", ids, second, first)
		}
		time.Sleep(50 * time.Millisecond)
	}
	// And the new pairing still signs.
	if code, _, raw := pairCall(t, s, http.MethodGet, "/api/orb/paired?ip=127.0.0.1", nil); code != http.StatusOK {
		t.Fatalf("after the re-pair the signed list read answered %d %s", code, raw)
	}
}

// The grant rule under F12: a learn with no MAC keeps the board a live grant is
// bound to, another MAC replaces it, and a forgotten grant starts unbound.
func TestUnboundLearnKeepsTheBinding(t *testing.T) {
	g := newIPGrants(ipGrantTTL)
	g.learnAs("192.168.2.32", "44bd8d608088")
	g.learn("192.168.2.32")
	if got := g.bound("192.168.2.32"); got != "44bd8d608088" {
		t.Errorf("an unbound learn left the grant bound to %q, want 44bd8d608088", got)
	}
	g.learnAs("192.168.2.32", "not-a-mac")
	if got := g.bound("192.168.2.32"); got != "44bd8d608088" {
		t.Errorf("a garbage MAC left the grant bound to %q, want the binding kept", got)
	}
	g.learnAs("192.168.2.32", "44bd8d782618")
	if got := g.bound("192.168.2.32"); got != "44bd8d782618" {
		t.Errorf("another board's MAC left the grant bound to %q, want 44bd8d782618", got)
	}
	g.revoke("192.168.2.32")
	g.learn("192.168.2.32")
	if got := g.bound("192.168.2.32"); got != "" {
		t.Errorf("a forgotten address came back bound to %q, want unbound", got)
	}
}
