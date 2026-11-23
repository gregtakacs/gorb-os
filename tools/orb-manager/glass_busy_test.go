package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// TestGlassBusyShowsTheOrbsSentence is F18 (owner ruling, 2026-11-21) from the hub's side: while a
// question card is on the orb's glass, uninstall, the theme store and the firmware update are
// refused 409 confirm_busy, and each surface says the orb's sentence the way F14's install refusal
// does ("the dial refused …: <detail>") instead of the bare code or the transport's text.
func TestGlassBusyShowsTheOrbsSentence(t *testing.T) {
	const sent = "another question is on the orb's glass; try again"
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusConflict)
		stem := "null"
		if id := r.URL.Query().Get("id"); id != "" {
			stem = `"` + id + `"`
		}
		_, _ = w.Write([]byte(`{"error":"confirm_busy","stem":` + stem + `,"detail":"` + sent + `"}`))
	}))
	defer srv.Close()
	ip := strings.TrimPrefix(srv.URL, "http://")
	c := orbnet.NewClient(2 * time.Second)

	_, err := c.AppUninstall(ip, "clock")
	if err == nil {
		t.Fatal("the uninstall under a card was not refused")
	}
	want := "the dial refused it: " + sent
	if got := plainDeviceErr(err, 0).Error(); got != want {
		t.Errorf("uninstall under a card reads %q, want %q", got, want)
	}
	_, err = c.ThemeStore(ip, "radar-scope-3cbb2800c018")
	if got := deviceSentence(err).Error(); got != want {
		t.Errorf("the theme store under a card reads %q, want %q", got, want)
	}
	rec := httptest.NewRecorder()
	(&Server{}).themeReply(rec, nil, err)
	var j map[string]any
	if json.Unmarshal(rec.Body.Bytes(), &j) != nil || !strings.Contains(rec.Body.String(), want) {
		t.Errorf("the Themes face's reply under a card: %s", rec.Body.String())
	}
	// the firmware update reads the OTA door's body
	if got := deviceReason(json.RawMessage(`{"error":"confirm_busy","stem":null,"detail":"` + sent + `"}`)); got != " — "+want {
		t.Errorf("the firmware update under a card reads %q", got)
	}
	// an older orb's bare confirm_busy keeps the hub's own sentence
	if got := deviceReason(json.RawMessage(`{"error":"confirm_busy"}`)); !strings.Contains(got, "already asking") {
		t.Errorf("a bare confirm_busy reads %q", got)
	}
	// not every 409 is the glass: the card worker's busy answer is still the worker's
	busy := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusConflict)
		_, _ = w.Write([]byte(`{"error":"a card job is already running"}`))
	}))
	defer busy.Close()
	_, err = c.AppUninstall(strings.TrimPrefix(busy.URL, "http://"), "clock")
	if _, ok := glassBusySentence(err); ok {
		t.Errorf("a card-job 409 was read as the glass: %v", err)
	}
}
