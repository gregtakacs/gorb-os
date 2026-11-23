package orbfake

import (
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// TestSetupSdwipeDoor is sdw-design §4.2 on the wire, gate on: the setup page's SD card erase ask
// is a card, opened unsigned only in a setup boot and only under the orb's own Host, and its
// answers are orb_sdw_core's.
func TestSetupSdwipeDoor(t *testing.T) {
	f, srv := enforced(t)
	post := func(host, ct, body string) (int, string) {
		t.Helper()
		req, err := http.NewRequest(http.MethodPost, srv.URL+"/api/v1/setup/sdwipe", strings.NewReader(body))
		if err != nil {
			t.Fatal(err)
		}
		if host != "" {
			req.Host = host
		}
		if ct != "" {
			req.Header.Set("Content-Type", ct)
		}
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer resp.Body.Close()
		b, _ := io.ReadAll(resp.Body)
		return resp.StatusCode, string(b)
	}
	const ask = `{"confirm":"ERASE"}`
	const js = "application/json"

	// A normal boot: the gate wants a signature, so an unsigned ask never reaches the handler.
	if st, _ := post("", js, ask); st != http.StatusUnauthorized {
		t.Errorf("unsigned ask outside a setup boot: %d, want 401", st)
	}

	f.SetSoftAP(true, "192.168.4.1")
	f.SetProvisioning(true)
	if st, _ := post("evil.example", js, ask); st != http.StatusMisdirectedRequest {
		t.Errorf("setup ask under a foreign Host: %d, want 421", st)
	}
	if st, b := post("", "text/plain", ask); st != http.StatusUnsupportedMediaType || !strings.Contains(b, "json_only") {
		t.Errorf("setup ask without a JSON type: %d %s, want 415 json_only", st, b)
	}
	if st, b := post("", js, `{"confirm":"erase"}`); st != http.StatusBadRequest || !strings.Contains(b, `"confirm"`) {
		t.Errorf("setup ask without the confirm word: %d %s, want 400 confirm", st, b)
	}
	if st, b := post("", js, ask); st != http.StatusOK || !strings.Contains(b, "waiting") {
		t.Errorf("setup ask: %d %s, want 200 waiting", st, b)
	}
	if st, b := post("", js, ask); st != http.StatusConflict || !strings.Contains(b, "busy") {
		t.Errorf("second setup ask: %d %s, want 409 busy", st, b)
	}
}

// TestSetupSdwipeRefusedOutsideSetup is the handler's own rule with the gate down (a signed caller
// in the firmware): outside a setup boot the door is 409 not_setup and raises no card.
func TestSetupSdwipeRefusedOutsideSetup(t *testing.T) {
	f := New()
	srv := httptest.NewServer(f)
	t.Cleanup(srv.Close)
	req, _ := http.NewRequest(http.MethodPost, srv.URL+"/api/v1/setup/sdwipe", strings.NewReader(`{"confirm":"ERASE"}`))
	req.Header.Set("Content-Type", "application/json")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	b, _ := io.ReadAll(resp.Body)
	resp.Body.Close()
	if resp.StatusCode != http.StatusConflict || !strings.Contains(string(b), "not_setup") {
		t.Errorf("ask outside a setup boot: %d %s, want 409 not_setup", resp.StatusCode, b)
	}
	f.mu.Lock()
	card := f.sdwCard
	f.mu.Unlock()
	if card != "" {
		t.Errorf("the not-setup refusal raised a card: %q", card)
	}
}
