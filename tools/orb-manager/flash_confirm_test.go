package main

// F11 (Bronze bench 2026-11-20; greg's ruling "should probably prompt but allow
// over cable"): a cable flash of the firmware the board already runs, or of an
// older one, waits for the operator's yes. The hub refuses it without confirm,
// before any lock or wire, so a stale tab cannot skip the page's prompt.

import (
	"bufio"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfleet"
)

func TestCableFlashAskRule(t *testing.T) {
	const cur = "v1.8.5+7ae576b"
	for _, c := range []struct {
		name, running, incoming string
		confirm, asks           bool
	}{
		{"same version", cur, cur, false, true},
		{"same version, confirmed", cur, cur, true, false},
		{"older incoming", cur, "v1.8.4+51652e0", false, true},
		{"older incoming, confirmed", cur, "v1.8.4+51652e0", true, false},
		{"newer incoming", "v1.8.4+51652e0", cur, false, false},
		{"running unknown", "", cur, false, false},
	} {
		got := cableFlashAsk(c.running, c.incoming, c.confirm)
		if (got != nil) != c.asks {
			t.Errorf("%s: ask %v, want asks=%v", c.name, got, c.asks)
		}
	}
	if got := cableFlashAsk(cur, cur, false); got["confirm"] != "This orb already runs v1.8.5+7ae576b. Flash it again over the cable?" {
		t.Errorf("the same-version question reads %q", got["confirm"])
	}
}

// flashEvents posts one /api/flash body and answers the stream's events.
func flashEvents(t *testing.T, s *Server, body string) []map[string]string {
	t.Helper()
	rec := httptest.NewRecorder()
	done := make(chan struct{})
	go func() {
		s.handleFlash(rec, httptest.NewRequest(http.MethodPost, "/api/flash", strings.NewReader(body)))
		close(done)
	}()
	select {
	case <-done:
	case <-time.After(60 * time.Second):
		t.Fatal("/api/flash did not answer")
	}
	// A frame whose sentence is words carries vars (an object) beside its strings, so
	// each frame is read whole and its string fields kept: the English is what is asserted.
	var out []map[string]string
	sc := bufio.NewScanner(strings.NewReader(rec.Body.String()))
	for sc.Scan() {
		raw := map[string]any{}
		if json.Unmarshal(sc.Bytes(), &raw) == nil {
			m := map[string]string{}
			for k, v := range raw {
				if str, ok := v.(string); ok {
					m[k] = str
				}
			}
			out = append(out, m)
		}
	}
	return out
}

func hasKey(evs []map[string]string, k string) (string, bool) {
	for _, e := range evs {
		if v, ok := e[k]; ok {
			return v, true
		}
	}
	return "", false
}

func TestCableFlashSameVersionNeedsConfirm(t *testing.T) {
	const mac, ver = "a4cf12aa11bb", "v1.0.13+aaaaaaa"
	// A port path nothing can open: a flash that passes the gate fails at the
	// port, which is the proof it got past the gate without touching hardware.
	port := filepath.Join(t.TempDir(), "ttyFAKE0")
	s := newHub()
	s.adoptFirmware(stampedBundle(t, ver))
	s.cables = newCableCache()
	s.cables.list = func() ([]cableSighting, error) {
		return []cableSighting{{port: port, isOrb: true, espressif: true, mac: mac}}, nil
	}
	setFW := func(fw string) {
		if _, err := s.fleet.Observe(orbfleet.Observation{MAC: mac, Instance: "orb-aa11bb", IP: "192.0.2.9",
			FW: fw, State: "connected", Port: 80, At: time.Now()}); err != nil {
			t.Fatal(err)
		}
	}
	body := func(extra string) string { return `{"port":` + jsonString(port) + extra + `}` }

	setFW(ver)
	evs := flashEvents(t, s, body(""))
	if q, ok := hasKey(evs, "confirm"); !ok || q != "This orb already runs "+ver+". Flash it again over the cable?" {
		t.Fatalf("a same-version cable flash without confirm streamed %v, want the question", evs)
	}
	if _, ok := hasKey(evs, "progress"); ok {
		t.Fatalf("the refused flash wrote: %v", evs)
	}
	if e, ok := hasKey(evs, "running"); !ok || e != ver {
		t.Errorf("the question does not name the running version: %v", evs)
	}

	evs = flashEvents(t, s, body(`,"confirm":true`))
	if _, ok := hasKey(evs, "confirm"); ok {
		t.Fatalf("a confirmed same-version flash was asked again: %v", evs)
	}
	if _, ok := hasKey(evs, "error"); !ok {
		t.Fatalf("a confirmed flash did not reach the port (want the port's own error): %v", evs)
	}

	setFW("v1.0.12+bbbbbbb") // older on the board: the incoming one is newer
	evs = flashEvents(t, s, body(""))
	if _, ok := hasKey(evs, "confirm"); ok {
		t.Errorf("a newer-version cable flash was asked about: %v", evs)
	}

	setFW(ver)
	evs = flashEvents(t, s, body(`,"fresh":true,"name":"Bench"`))
	if _, ok := hasKey(evs, "confirm"); ok {
		t.Errorf("a blank board's first flash was asked about: %v", evs)
	}
}

// The page asks and resends with confirm; it never sends confirm unasked.
func TestCableFlashPagePrompts(t *testing.T) {
	b, err := readPage("web/app.js")
	if err != nil {
		t.Fatal(err)
	}
	app := string(b)
	body := jsFuncBody(t, app, "async function cableFlash(wipe)")
	// the hub's question is drawn through the words: said(ask, "confirm") draws its code
	for _, want := range []string{"askConfirm(", `said(ask, "confirm")`, "confirm: true", "if (!yes) return;"} {
		if !strings.Contains(body, want) {
			t.Errorf("cableFlash lost %q", want)
		}
	}
	if strings.Index(body, "confirm: true") < strings.Index(body, "askConfirm(") {
		t.Error("cableFlash sends confirm before it asks")
	}
	if !strings.Contains(app, "else if (ev.confirm) ask = ev;") {
		t.Error("streamFlash no longer hands the hub's question back")
	}
}
