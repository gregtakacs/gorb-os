package orbnet

// Tests for the signed transport (K2 design §4 as the hub lives it): the signer
// hook, the six headers on every paired dial, the one stale retry, and the
// temp-file spool for an over-ceiling body. These run against a real
// orbauth.Verifier standing in for the device — the gate that decides replay,
// staleness and scopes is the protocol's own, not a mock of it.

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"strconv"
	"strings"
	"testing"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbauth"
)

// signDev is the gate-in-a-handler: it answers exactly as a K2-enforcing orb
// would for the routes these tests use, and remembers the headers it saw.
type signDev struct {
	v       *orbauth.Verifier
	seen    []http.Header
	nCalls  int
	nameSet string
}

func signDevice(t *testing.T, bootHex, id string, secret []byte) (*signDev, *httptest.Server) {
	t.Helper()
	v, err := orbauth.NewVerifier(bootHex, []string{"127.0.0.1", "localhost"}, 0)
	if err != nil {
		t.Fatal(err)
	}
	if n := v.S.Restore([]orbauth.SavedCaller{{ID: id, Name: "hub", Kind: "manager",
		Scopes: orbauth.PersonScopes("manager"), Secret: secret, Created: 1}}); n != 1 {
		t.Fatalf("Restore kept %d rows", n)
	}
	d := &signDev{v: v}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(io.LimitReader(r.Body, 16<<20))
		d.seen = append(d.seen, r.Header.Clone())
		d.nCalls++
		_, port, _ := strings.Cut(r.Host, ":")
		v.Port, _ = strconv.Atoi(port)
		req := orbauth.RequestOf(r, body, false, false)
		dv := v.Gate(req)
		w.Header().Set("Content-Type", "application/json")
		if dv.Err != nil {
			a := orbauth.AnswerFor(dv.Err)
			w.WriteHeader(a.Status)
			w.Write(a.Body)
			return
		}
		switch req.Target {
		case "/api/v1/status":
			fmt.Fprintf(w, `{"epoch":%d,"boot":%q,"auth":1}`, v.S.Now(), v.Boot())
		case "/api/v1/name":
			var m map[string]any
			json.Unmarshal(body, &m)
			d.nameSet, _ = m["name"].(string)
			w.Write([]byte(`{"ok":true}`))
		default:
			http.NotFound(w, r)
		}
	}))
	return d, srv
}

func signHost(srv *httptest.Server) string { return strings.TrimPrefix(srv.URL, "http://") }

func signSecret() []byte { return bytes.Repeat([]byte{7}, 32) }

// TestSignTransportSignsEveryPairedCall is §4 at the one place every hub dial
// passes: a host the signer knows gets the six headers, and the gate's own
// verdict — not a hub-side guess — decides the answer. A host it does not is
// sent unsigned, which is what an unpaired or pre-K2 orb reads correctly.
func TestSignTransportSignsEveryPairedCall(t *testing.T) {
	boot := strings.Repeat("a", 32)
	id, secret := "0123456789abcdef", signSecret()
	d, srv := signDevice(t, boot, id, secret)
	defer srv.Close()
	SetSigner(func(host string) (orbauth.Pairing, bool) {
		if host == signHost(srv) {
			return orbauth.Pairing{CallerID: id, Secret: secret}, true
		}
		return orbauth.Pairing{}, false
	})
	defer SetSigner(nil)

	c := NewClient(0)
	// The hub's first read of any orb is its status; the transport folds the
	// orb's epoch and boot off that answer, and every later signature names it.
	if r, err := c.h.Get(srv.URL + "/api/v1/status"); err == nil {
		io.Copy(io.Discard, r.Body)
		r.Body.Close()
	}
	if _, err := c.postJSON(signHost(srv), "/api/v1/name", map[string]any{"name": "Signed"}); err != nil {
		t.Fatalf("paired write: %v", err)
	}
	if d.nameSet != "Signed" {
		t.Fatalf("the orb is named %q", d.nameSet)
	}
	for _, n := range orbauth.Names {
		if d.seen[d.nCalls-1].Get(n) == "" {
			t.Errorf("the paired dial arrived without %s", n)
		}
	}
	// An unpaired host is a different URL the signer says nothing about: the
	// request that leaves this transport carries no X-Orb-Sig at all. A closed
	// port proves the call was attempted, and the capture below proves it went
	// unsigned by trying the same client against this server from a signer that
	// only knows a different host.
	d.seen = nil
	SetSigner(func(string) (orbauth.Pairing, bool) { return orbauth.Pairing{}, false })
	if _, err := c.postJSON(signHost(srv), "/api/v1/name", map[string]any{"name": "Bare"}); err == nil {
		t.Fatal("an unsigned write passed a gate that enforces")
	}
	if h := d.seen[len(d.seen)-1]; h.Get(orbauth.Names[5]) != "" {
		t.Error("the unpaired dial arrived signed anyway")
	}
}

// TestSignTransportReplayRefused is §4's nonce doing its job at the transport:
// the same signed request sent twice is refused the second time by the gate.
func TestSignTransportReplayRefused(t *testing.T) {
	boot := strings.Repeat("b", 32)
	id, secret := "0123456789abcdef", signSecret()
	d, srv := signDevice(t, boot, id, secret)
	defer srv.Close()
	SetSigner(func(string) (orbauth.Pairing, bool) {
		return orbauth.Pairing{CallerID: id, Secret: secret}, true
	})
	defer SetSigner(nil)

	c := NewClient(0)
	if r, err := c.h.Get(srv.URL + "/api/v1/status"); err == nil {
		io.Copy(io.Discard, r.Body)
		r.Body.Close()
	}
	if _, err := c.postJSON(signHost(srv), "/api/v1/name", map[string]any{"name": "Once"}); err != nil {
		t.Fatalf("first write: %v", err)
	}
	// Replay the first request's exact headers by hand: same nonce, same time.
	// (seen[0] is the open status read; the signed write is the last call.)
	first := d.seen[d.nCalls-1]
	req, _ := http.NewRequest(http.MethodPost, srv.URL+"/api/v1/name",
		strings.NewReader(`{"name":"Once"}`))
	req.Header.Set("Content-Type", "application/json")
	for _, n := range orbauth.Names {
		req.Header.Set(n, first.Get(n))
	}
	resp, err := c.h.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	body, _ := io.ReadAll(resp.Body)
	resp.Body.Close()
	if resp.StatusCode != http.StatusUnauthorized || !strings.Contains(string(body), "replayed") {
		t.Fatalf("the replay answered %d %s, want 401 replayed", resp.StatusCode, body)
	}
}

// TestSignTransportSyncsFromAStaleAnswer is §4's "sync from the answer you got"
// at the transport: the clock starts wrong (a boot id the orb outlived), the
// first dial comes back stale_boot with the orb's epoch and boot in the refusal,
// and the transport retries once — new nonce, right boot — without the caller
// ever seeing the stale no.
func TestSignTransportSyncsFromAStaleAnswer(t *testing.T) {
	boot := strings.Repeat("c", 32)
	id, secret := "0123456789abcdef", signSecret()
	d, srv := signDevice(t, boot, id, secret)
	defer srv.Close()
	SetSigner(func(string) (orbauth.Pairing, bool) {
		return orbauth.Pairing{CallerID: id, Secret: secret}, true
	})
	defer SetSigner(nil)

	// A boot id from a life this orb already lived: last round's clock.
	FoldStatus(signHost(srv), map[string]any{"epoch": 1_700_000_000, "boot": strings.Repeat("0", 32)})
	c := NewClient(0)
	if _, err := c.postJSON(signHost(srv), "/api/v1/name", map[string]any{"name": "Stale"}); err != nil {
		t.Fatalf("the stale write did not retry its way to yes: %v (calls=%d)", err, d.nCalls)
	}
	if d.nCalls != 2 {
		t.Fatalf("the transport made %d requests, want exactly the stale one and its retry", d.nCalls)
	}
	if d.seen[0].Get(orbauth.Names[3]) == d.seen[1].Get(orbauth.Names[3]) {
		t.Error("the retry re-sent the first attempt's nonce")
	}
	if d.seen[1].Get(orbauth.Names[1]) != boot {
		t.Errorf("the retry carried boot %q, want the orb's own %q", d.seen[1].Get(orbauth.Names[1]), boot)
	}
}

// TestSignTransportSpoolsAnOverCeilingBody is §4's re-read promise at the size
// line: a body too big to hold and sign twice rides a temp file, the file is
// there while the request is in flight, and it is gone once the answer is read.
func TestSignTransportSpoolsAnOverCeilingBody(t *testing.T) {
	id, secret := "0123456789abcdef", signSecret()
	var sawSpool bool
	var gotLen int
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(io.LimitReader(r.Body, 16<<20))
		gotLen = len(body)
		for _, e := range mustReadDir(os.TempDir()) {
			if strings.HasPrefix(e, "orb-manager-spool-") {
				sawSpool = true
			}
		}
		w.Header().Set("Content-Type", "application/json")
		w.Write([]byte(`{"ok":true}`))
	}))
	defer srv.Close()
	SetSigner(func(string) (orbauth.Pairing, bool) {
		return orbauth.Pairing{CallerID: id, Secret: secret}, true
	})
	defer SetSigner(nil)

	blob := bytes.Repeat([]byte("x"), (8<<20)+1024)
	c := NewClient(0)
	resp, err := c.h.Post(srv.URL+"/api/v1/name", "application/octet-stream", bytes.NewReader(blob))
	if err != nil {
		t.Fatal(err)
	}
	io.Copy(io.Discard, resp.Body)
	resp.Body.Close()
	if !sawSpool {
		t.Fatal("the over-ceiling body did not ride a temp file while it was in flight")
	}
	if gotLen != len(blob) {
		t.Errorf("the orb read %d bytes, want %d", gotLen, len(blob))
	}
	for _, e := range mustReadDir(os.TempDir()) {
		if strings.HasPrefix(e, "orb-manager-spool-") {
			t.Fatalf("the spool %s outlived the answer", e)
		}
	}
}

func mustReadDir(dir string) []string {
	ents, _ := os.ReadDir(dir)
	names := make([]string, 0, len(ents))
	for _, e := range ents {
		names = append(names, e.Name())
	}
	return names
}

// TestSignTransportFirstSignedCallAfterPairingIsFresh is the bench's first-call stale_boot
// (integration-7, om-hub-01 08:32:37): the hub reads the orb's status while it is still unpaired,
// pairs, and its first signed request must already carry the orb's boot id — one request, no
// stale_boot and retry.
func TestSignTransportFirstSignedCallAfterPairingIsFresh(t *testing.T) {
	boot := strings.Repeat("d", 32)
	id, secret := "0123456789abcdef", signSecret()
	d, srv := signDevice(t, boot, id, secret)
	defer srv.Close()
	paired := false
	SetSigner(func(host string) (orbauth.Pairing, bool) {
		if paired && host == signHost(srv) {
			return orbauth.Pairing{CallerID: id, Secret: secret}, true
		}
		return orbauth.Pairing{}, false
	})
	defer SetSigner(nil)
	c := NewClient(0)
	if r, err := c.h.Get(srv.URL + "/api/v1/status"); err == nil { // unpaired: unsigned
		io.Copy(io.Discard, r.Body)
		r.Body.Close()
	}
	if d.seen[0].Get(orbauth.Names[5]) != "" {
		t.Fatal("the unpaired status read was signed")
	}
	paired = true
	d.nCalls = 0
	if _, err := c.postJSON(signHost(srv), "/api/v1/name", map[string]any{"name": "Fresh"}); err != nil {
		t.Fatalf("the first signed write: %v", err)
	}
	if d.nCalls != 1 {
		t.Errorf("the first signed write took %d requests (a stale_boot and its retry?), want 1", d.nCalls)
	}
	if got := d.seen[len(d.seen)-1].Get(orbauth.Names[1]); got != boot {
		t.Errorf("the first signed write carried boot %q, want %q", got, boot)
	}
}
