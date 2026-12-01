// wifitry_test.go — §1.1's try on the wire and §5.2's fake machine behind it:
// the guards that answer before the busy wall, the one at a time, the scan
// that stands still while a try runs, the settle at the map's SSID, and the
// provisioning join that never hears the word try.

package orbfake

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func tryCaller(t *testing.T, f *Orb, srv *httptest.Server) (string, []byte) {
	t.Helper()
	return pair(t, srv, f, "hub", "phone")
}

func TestWifiTryIdleUntilAsked(t *testing.T) {
	f, srv := enforced(t)
	id, secret := tryCaller(t, f, srv)
	p := signedBy(t, srv, id, secret, http.MethodGet, "/api/v1/wifi/try", nil)
	if p.status != 200 || p.body != `{"state":"idle"}` {
		t.Fatalf("an untouched try = %d %s, want idle", p.status, p.body)
	}
}

func TestWifiTryGuardsAnswerFirst(t *testing.T) {
	f, srv := enforced(t)
	id, secret := tryCaller(t, f, srv)
	f.SetWifiTry(map[string]string{}, "", time.Hour)

	// A password the network could never hold is the orb's sentence, whatever
	// else is true about the orb at the time.
	for _, pass := range []string{"1234567", strings.Repeat("p", 65)} {
		p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/wifi/join",
			[]byte(`{"ssid":"OpCo-Guests","pass":"`+pass+`"}`))
		p.refusal(t, 400, "pass_rejected", "password rejected")
	}
	p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/wifi/join",
		[]byte(`{"ssid":"","pass":"test-password-1"}`))
	p.refusal(t, 400, "ssid_required", "ssid required or too long")
	// The guard did not start a try: the state is still the untouched idle.
	p = signedBy(t, srv, id, secret, http.MethodGet, "/api/v1/wifi/try", nil)
	if p.body != `{"state":"idle"}` {
		t.Errorf("after a guarded join: %s, want the idle it was", p.body)
	}
}

func TestWifiTryOneAtATimeAndScanWaits(t *testing.T) {
	f, srv := enforced(t)
	id, secret := tryCaller(t, f, srv)
	f.SetWifiTry(map[string]string{}, "10.0.0.9", time.Hour) // no settle while we look

	p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/wifi/join",
		[]byte(`{"ssid":"Cafe345678","pass":"test-password-1"}`))
	if p.status != 200 || fieldOf(p.body, "state") != "trying" || fieldOf(p.body, "limit_s") != float64(30) {
		t.Fatalf("join = %d %s, want trying with the 30 s ceiling", p.status, p.body)
	}
	if fieldOf(p.body, "ssid") != "Cafe345678" {
		t.Errorf("join answers the ssid it took: %s", p.body)
	}
	// A second join while it runs is the 409, and so is the scan.
	p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/wifi/join",
		[]byte(`{"ssid":"HomeNet-5G","pass":"another-password"}`))
	p.refusal(t, 409, "wifi_trying", "the orb is already trying a network; wait for its answer")
	p = signedBy(t, srv, id, secret, http.MethodGet, "/api/v1/wifi/scan", nil)
	p.refusal(t, 409, "wifi_trying", "the orb is already trying a network; wait for its answer")
	// The first try keeps its own ssid while the second was turned away.
	p = signedBy(t, srv, id, secret, http.MethodGet, "/api/v1/wifi/try", nil)
	if fieldOf(p.body, "ssid") != "Cafe345678" {
		t.Errorf("the running try reads %s", p.body)
	}
}

func TestWifiTryBackAndJoined(t *testing.T) {
	f, srv := enforced(t)
	id, secret := tryCaller(t, f, srv)

	// The refused SSID: back at the old pair's address, with the map's why, and
	// the pair it came back to is the one that was there before — told by the
	// next join's from, which is the pair's own SSID.
	f.SetWifiTry(map[string]string{"NopeNet": "could not join that network"}, "10.0.0.9", 0)
	p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/wifi/join",
		[]byte(`{"ssid":"Cafe345678","pass":"test-password-1"}`))
	if p.status != 200 {
		t.Fatalf("join = %d %s", p.status, p.body)
	}
	p = signedBy(t, srv, id, secret, http.MethodGet, "/api/v1/wifi/try", nil)
	if fieldOf(p.body, "state") != "joined" || fieldOf(p.body, "ip") != "10.0.0.9" {
		t.Fatalf("the settle read %s, want joined at 10.0.0.9", p.body)
	}
	p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/wifi/join",
		[]byte(`{"ssid":"NopeNet","pass":"test-password-1"}`))
	if fieldOf(p.body, "from") != "Cafe345678" {
		t.Fatalf("the try did not start from the pair it joined: %s", p.body)
	}
	p = signedBy(t, srv, id, secret, http.MethodGet, "/api/v1/wifi/try", nil)
	if fieldOf(p.body, "state") != "back" || fieldOf(p.body, "why") != "could not join that network" ||
		fieldOf(p.body, "ip") != "127.0.0.1" {
		t.Fatalf("the settle read %s, want back at the old address with the why", p.body)
	}
	// Nothing moved: the next join starts from the same pair, and the tz the
	// refused join carried never landed.
	p = signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/wifi/join",
		[]byte(`{"ssid":"HomeNet-5G","pass":"test-password-1","tz":"Europe/Rome"}`))
	if fieldOf(p.body, "from") != "Cafe345678" {
		t.Errorf("a refused try moved the pair: %s", p.body)
	}
	p = signedBy(t, srv, id, secret, http.MethodGet, "/api/v1/wifi/try", nil)
	if fieldOf(p.body, "state") != "joined" {
		t.Fatalf("the next join settled as %s", p.body)
	}
}

func TestWifiTrySettlesAfterTheDelay(t *testing.T) {
	f, srv := enforced(t)
	id, secret := tryCaller(t, f, srv)
	f.SetWifiTry(map[string]string{}, "", 10*time.Millisecond)
	p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/wifi/join",
		[]byte(`{"ssid":"Cafe345678","pass":"test-password-1"}`))
	if p.status != 200 {
		t.Fatalf("join = %d %s", p.status, p.body)
	}
	// Inside the delay the try still reads trying; past it, the first read ends it.
	p = signedBy(t, srv, id, secret, http.MethodGet, "/api/v1/wifi/try", nil)
	if fieldOf(p.body, "state") != "trying" {
		t.Fatalf("inside the delay: %s, want trying", p.body)
	}
	time.Sleep(20 * time.Millisecond)
	p = signedBy(t, srv, id, secret, http.MethodGet, "/api/v1/wifi/try", nil)
	if fieldOf(p.body, "state") != "joined" {
		t.Fatalf("past the delay: %s, want joined at the orb's own address", p.body)
	}
	if fieldOf(p.body, "ip") != "127.0.0.1" {
		t.Errorf("with no TryIP named the lease is at the orb's own address: %s", p.body)
	}
}

// The provisioning join is the old door: same body, same answer, try switches or
// no try switches — first setup never hears the word.
func TestWifiTrySetupJoinUntouched(t *testing.T) {
	f, srv := enforced(t)
	id, secret := tryCaller(t, f, srv)
	f.SetWifiTry(map[string]string{"Cafe345678": "could not join that network"}, "", 0)
	f.SetProvisioning(true)
	p := signedBy(t, srv, id, secret, http.MethodPost, "/api/v1/wifi/join",
		[]byte(`{"ssid":"Cafe345678","pass":"test-password-1"}`))
	if p.status != 200 || p.body != `{"state":"joining"}` {
		t.Fatalf("the setup join = %d %s, want the joining it always said", p.status, p.body)
	}
}
