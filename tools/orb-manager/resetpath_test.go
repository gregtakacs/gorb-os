package main

// F15 (Bronze bench 2026-11-20): with the orb on the USB cable, Orb Manager's
// "Reset this orb" sent serial RESET ALL — no card, no knob — so K2b's
// knob-confirmed reset could not be reached from Orb Manager on a USB orb. The
// hub now chooses the path (resetpath.go): the LAN ask whenever the orb answers
// and accepts this hub's pairing, the cable for what only it can do.

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
)

func TestResetPathChoice(t *testing.T) {
	const ip, port = "192.168.2.32", "/dev/ttyACM1"
	for _, c := range []struct {
		name     string
		f        resetFacts
		path     string
		firmware bool
		why      string
	}{
		{"LAN only, paired", resetFacts{IP: ip, LAN: resetLANPaired}, "lan", false, ""},
		{"LAN and cable, paired: the knob path wins", resetFacts{IP: ip, Port: port, LAN: resetLANPaired}, "lan", true, ""},
		{"cable only", resetFacts{Port: port, LAN: resetLANNone}, "cable", true, ""},
		{"LAN and cable, hub not paired", resetFacts{IP: ip, Port: port, LAN: resetLANUnpaired}, "cable", true, "unpaired"},
		{"LAN and cable, orb not answering", resetFacts{IP: ip, Port: port, LAN: resetLANNone}, "cable", true, "unreachable"},
		{"LAN and cable, older firmware", resetFacts{IP: ip, Port: port, LAN: resetLANOld}, "cable", true, "no_lan_door"},
		{"LAN only, hub not paired: the orb's own refusal speaks", resetFacts{IP: ip, LAN: resetLANUnpaired}, "lan", false, ""},
		{"LAN only, v1.1.18 door", resetFacts{IP: ip, LAN: resetLANOld}, "lan-old", false, ""},
		{"LAN only, no reset door", resetFacts{IP: ip, LAN: resetLANNoDoor}, "none", false, ""},
		{"LAN only, not answering", resetFacts{IP: ip, LAN: resetLANNone}, "none", false, ""},
		{"nothing", resetFacts{LAN: resetLANNone}, "none", false, ""},
	} {
		got := resetPath(c.f)
		if got.Path != c.path || got.Firmware != c.firmware || got.Why != c.why {
			t.Errorf("%s: plan %+v, want path %q firmware %v why %q", c.name, got, c.path, c.firmware, c.why)
		}
	}
}

func TestResetFwAtLeast(t *testing.T) {
	for fw, want := range map[string]bool{
		"v1.1.18+abc": true, "v1.1.17": false, "v1.2.0": true, "v2.0.0-rc1": true,
		"v1.0.99": false, "": false, "garbage": false,
	} {
		if got := resetFwAtLeast(fw, [3]int{1, 1, 18}); got != want {
			t.Errorf("resetFwAtLeast(%q) = %v, want %v", fw, got, want)
		}
	}
}

// resetPathGet is the dialog's open: the hub's door, answered as raw JSON.
func resetPathGet(t *testing.T, s *Server, ip, port string) resetPlan {
	t.Helper()
	q := url.Values{"ip": {ip}, "port": {port}}
	rec := httptest.NewRecorder()
	s.h_orbResetPath(rec, httptest.NewRequest(http.MethodGet, "/api/orb/reset/path?"+q.Encode(), nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("GET /api/orb/reset/path answered %d %s", rec.Code, rec.Body.String())
	}
	var p resetPlan
	if err := json.Unmarshal(rec.Body.Bytes(), &p); err != nil {
		t.Fatalf("the reset path is not JSON: %s", rec.Body.String())
	}
	return p
}

// The bench case end to end: a paired K2 orb that is also on the cable. The door
// picks the LAN ask, and the ask it picked reaches the orb's glass as a RESET card
// that only the knob settles — nothing travels over the cable.
func TestResetPathOnACabledPairedOrbIsTheKnob(t *testing.T) {
	h := resetPairedHub(t)
	plan := resetPathGet(t, h.s, testOrbIP, "/dev/ttyACM1")
	if plan.Path != "lan" || !plan.Firmware || plan.Port != "/dev/ttyACM1" || plan.IP != testOrbIP {
		t.Fatalf("a paired orb on the cable got plan %+v, want the LAN ask with the firmware erase still on offer", plan)
	}
	code, j := lanPost(t, h, "/orb/"+testOrbIP+"/api/v1/factory", `{"confirm":"ALL"}`)
	if code != http.StatusOK || j["state"] != "confirm" {
		t.Fatalf("the LAN ask answered %d %v, want 200 confirm", code, j)
	}
	waitResetGlass(t, h)
	if _, kind, state, ok := h.fake.ResetOnGlass(); !ok || kind != "manager" || state != "confirm" {
		t.Errorf("the glass shows kind %q state %q (card %v), want this hub's manager card waiting", kind, state, ok)
	}
	// LAN only, same orb: the same path, no firmware erase on offer.
	h.fake.Knob(false) // a turn cancels the card the first ask left standing
	if p := resetPathGet(t, h.s, testOrbIP, ""); p.Path != "lan" || p.Firmware {
		t.Errorf("a paired orb with no cable got plan %+v, want the LAN ask and no firmware erase", p)
	}
}

// An orb this hub holds no pairing for, on the cable: the LAN ask would only be
// refused, so the cable resets it, and the plan says why the LAN was passed over.
func TestResetPathOnACabledUnpairedOrbIsTheCable(t *testing.T) {
	h := resetPairedHub(t)
	h.s.pairMu.Lock()
	h.s.pairOrbs = map[string]pairedOrb{}
	h.s.pairMu.Unlock()
	if p := resetPathGet(t, h.s, testOrbIP, "/dev/ttyACM1"); p.Path != "cable" || p.Why != "unpaired" || !p.Firmware {
		t.Errorf("an unpaired orb on the cable got plan %+v, want cable (why unpaired)", p)
	}
	if p := resetPathGet(t, h.s, testOrbIP, ""); p.Path != "lan" {
		t.Errorf("an unpaired K2 orb with no cable got plan %+v, want the LAN ask (the orb asks to pair)", p)
	}
}

// An address that does not answer, on the cable: the cable.
func TestResetPathOnACabledDeadAddressIsTheCable(t *testing.T) {
	dead := httptest.NewServer(http.NotFoundHandler())
	u, _ := url.Parse(dead.URL)
	dead.Close()
	s := newHub()
	s.orb.DevicePort, s.device.DevicePort = u.Port(), u.Port()
	if p := resetPathGet(t, s, "127.0.0.1", "/dev/ttyACM1"); p.Path != "cable" || p.Why != "unreachable" {
		t.Errorf("a dead address on the cable got plan %+v, want cable (why unreachable)", p)
	}
	if p := resetPathGet(t, s, "127.0.0.1", ""); p.Path != "none" {
		t.Errorf("a dead address with no cable got plan %+v, want none", p)
	}
	if p := resetPathGet(t, s, "fe80::1", "/dev/ttyACM1"); p.Path != "cable" || p.IP != "" {
		t.Errorf("an IPv6 address on the cable got plan %+v, want cable and no LAN address", p)
	}
}

// The page half: the dialog asks the hub for the path instead of letting any held
// cable win, says which way the reset goes without contradicting itself, and has
// one Firmware row. On 4d62736b every pin below fails.
func TestResetDialogSaysOnePath(t *testing.T) {
	js := readTabsJS(t)
	page, err := readPage("web/index.html")
	if err != nil {
		t.Fatal(err)
	}
	html := string(page)
	if !strings.Contains(js, `"/api/orb/reset/path?ip="`) {
		t.Error("the reset dialog no longer asks the hub which path the reset takes")
	}
	if strings.Contains(js, "const ask = !port") {
		t.Error("the reset dialog lets a held cable win over a paired LAN orb again")
	}
	if strings.Contains(js, "the firmware erase needs the cable") {
		t.Error("tabs.js still says the firmware erase needs the cable, on a card that may be on the cable")
	}
	for _, want := range []string{
		"Over the LAN at ", "Over the cable ", "Then the orb asks for a press of its knob.",
		"No knob press.", "erases the firmware and every setting",
	} {
		if !strings.Contains(js, want) {
			t.Errorf("the reset dialog lost the path line %q", want)
		}
	}
	if n := strings.Count(html, "Firmware:"); n != 1 {
		t.Errorf("the reset dialog shows %d Firmware rows, want one", n)
	}
	if !strings.Contains(html, `<input type="checkbox" id="rt-firmware" hidden>`) {
		t.Error("#rt-firmware must stay as the press's hidden state, not a second visible row")
	}
}

// The door is on the real mux, behind the control gate like every pairing door.
func TestResetPathDoorIsRouted(t *testing.T) {
	s := newHub()
	mux := http.NewServeMux()
	s.routes(mux)
	req := httptest.NewRequest(http.MethodGet, "/api/orb/reset/path?port=%2Fdev%2FttyACM1", nil)
	req.Host = "127.0.0.1:3779"
	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, req)
	if rec.Code != http.StatusForbidden && rec.Code != http.StatusUnauthorized {
		t.Errorf("an untokened reset path read answered %d, want the control gate's refusal", rec.Code)
	}
	req = httptest.NewRequest(http.MethodGet, "/api/orb/reset/path?port=%2Fdev%2FttyACM1", nil)
	req.Host = "127.0.0.1:3779"
	req.Header.Set(tokenHeader, s.token)
	rec = httptest.NewRecorder()
	mux.ServeHTTP(rec, req)
	var p resetPlan
	if rec.Code != http.StatusOK || json.Unmarshal(rec.Body.Bytes(), &p) != nil || p.Path != "cable" {
		t.Errorf("the tokened reset path read answered %d %s, want 200 path cable", rec.Code, rec.Body.String())
	}
}

// Bench v1.9.16e (OM-a): over the network the firmware erase is not offered, and the dialog
// says why in one line from the words file: it needs the USB cable on this computer.
func TestResetOverTheNetworkSaysWhyNoErase(t *testing.T) {
	tabs := readWebFileRaw(t, "tabs.js")
	fn := webFn(t, tabs, "function rtSay()")
	for _, want := range []string{`hub.reset.erase-firmware-needs-the-cable`, `p.path === "lan"`, `p.path === "lan-old"`, `!p.firmware`} {
		if !strings.Contains(fn, want) {
			t.Errorf("rtSay lacks %s", want)
		}
	}
	w := hubWords(t)["hub.reset.erase-firmware-needs-the-cable"]
	txt := wordValue(w.Text)
	if !strings.Contains(txt, "USB cable on this computer") || strings.ContainsAny(txt, "—–") {
		t.Errorf("the line reads %q", txt)
	}
}
