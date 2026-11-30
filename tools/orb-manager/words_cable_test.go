package main

// The cable's streams and doors answer in words (owner, 2026-11-23: "all of it in 1.9.0"):
// each line or refusal the flash, lonely, console, command, watch, ops, firmware and fleet
// doors write is an entry of web/words.en.js, carried as {code, vars} beside the English a
// non-page reader still reads word for word. One provoked answer per area, checked whole.

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

// spoken is one coded answer as the page receives it: the English field, its code and vars
func spoken(t *testing.T, frame map[string]any, field, code, english string) map[string]any {
	t.Helper()
	if frame[field] != english {
		t.Errorf("%s reads %q, want %q", field, frame[field], english)
	}
	if frame["code"] != code {
		t.Errorf("the %q answer carries code %v, want %s", english, frame["code"], code)
	}
	vars, _ := frame["vars"].(map[string]any)
	if vars == nil {
		t.Errorf("the %q answer carries no vars object: %v", english, frame)
	}
	return vars
}

func ndjson(t *testing.T, body string) []map[string]any {
	t.Helper()
	var out []map[string]any
	for _, line := range strings.Split(strings.TrimSpace(body), "\n") {
		if line == "" {
			continue
		}
		var ev map[string]any
		if err := json.Unmarshal([]byte(line), &ev); err != nil {
			t.Fatalf("a non-JSON line %q", line)
		}
		out = append(out, ev)
	}
	return out
}

func TestTheFlashStreamSpeaksInWords(t *testing.T) {
	s := newHub()
	run := func(body string) []map[string]any {
		rec := httptest.NewRecorder()
		s.handleFlash(rec, httptest.NewRequest(http.MethodPost, "/api/flash", strings.NewReader(body)))
		return ndjson(t, rec.Body.String())
	}
	ev := run(`{"port":""}`)
	if len(ev) != 1 {
		t.Fatalf("no port: %v", ev)
	}
	spoken(t, ev[0], "error", "hub.refuse.no-serial-port-selected", "no serial port selected")

	// a fresh flash carries no name (the wizard's Name step names it): a bad one is still refused
	ev = run(`{"port":"/dev/ttyACM9","fresh":true,"name":"Café"}`)
	if len(ev) == 0 || ev[0]["code"] != "hub.line.flash.name-refused" {
		t.Errorf("a fresh flash with a name the orb cannot hold: %v", ev)
	}

	// the same-version question: its versions ride as vars and as the page's fields
	ask := cableFlashAsk("v1.8.5+7ae576b", "v1.8.4+51652e0", false)
	vars := spoken(t, ask, "confirm", "hub.line.flash.ask-older",
		"This orb runs v1.8.5+7ae576b, and this flash would put v1.8.4+51652e0 on it. Flash it over the cable anyway?")
	if vars["running"] != "v1.8.5+7ae576b" || vars["incoming"] != "v1.8.4+51652e0" || ask["verdict"] != "ask" {
		t.Errorf("the question's vars %v / fields %v", vars, ask)
	}

	// a phrase chosen by code rides in a line's vars as a sentence of its own
	line := sayFrame("log", "hub.line.flash.name-missed", "name", "Moon", "why", refuse("hub.line.flash.orb-refused-name", "nak", "too-long"))
	raw, _ := json.Marshal(line)
	if !strings.Contains(string(raw), `"why":{"code":"hub.line.flash.orb-refused-name","vars":{"nak":"too-long"}}`) {
		t.Errorf("the nested reason marshals as %s", raw)
	}
	if line["log"] != `the name "Moon" did not reach the chip (the orb refused it: too-long); the orb will name it again as soon as it has an address` {
		t.Errorf("the missed-name line reads %q", line["log"])
	}
}

func TestTheLonelyStreamSpeaksInWords(t *testing.T) {
	s := newHub()
	ev, _ := postLonely(t, s, map[string]any{"port": "/dev/ttyACM9", "confirm": "nope"}, s.token)
	if len(ev) == 0 {
		t.Fatal("no refusal streamed")
	}
	vars := spoken(t, ev[0], "error", "hub.line.lonely.confirm-word",
		"erase refused: the request must confirm with the word LONELY — this erases the flash and writes over the orb's firmware, and it takes the fleet row and the name with it")
	if vars["word"] != lonelyConfirmWord {
		t.Errorf("vars %v", vars)
	}
}

func TestTheConsoleDoorRefusesInWords(t *testing.T) {
	s := newHub()
	rec := httptest.NewRecorder()
	s.handleConsole(rec, httptest.NewRequest(http.MethodPost, "/api/console", strings.NewReader(`{"port":""}`)))
	var j map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &j); err != nil {
		t.Fatal(err)
	}
	spoken(t, j, "error", "hub.refuse.no-serial-port-selected", "no serial port selected")
	if j["ok"] != false || rec.Code != http.StatusBadRequest {
		t.Errorf("the refusal's envelope changed: %d %v", rec.Code, j)
	}
	if got := hubSay("hub.line.console.lines-read", "n", 3, "port", "/dev/ttyACM0"); got != "3 line(s) read from /dev/ttyACM0" {
		t.Errorf("the console's done line reads %q", got)
	}
}

// the cable's claim is a coded refusal: a busy port names who holds it, and every
// stream hands it on with its code
func TestTheCableClaimRefusesInWords(t *testing.T) {
	s := newHub()
	job, _, err := s.ops.start(nil, "/dev/ttyACM7", opFlash, 0)
	if err != nil {
		t.Fatal(err)
	}
	defer s.ops.finish(job)
	_, _, err = s.ops.start(nil, "/dev/ttyACM7", opConsole, time.Second)
	if err == nil {
		t.Fatal("a second claim on a busy port was granted")
	}
	f := portErrFrame(err)
	vars := spoken(t, f, "error", "hub.refuse.port-busy", err.Error())
	if vars["kind"] != "flash" || !strings.HasPrefix(err.Error(), "port /dev/ttyACM7 is busy: flash running since ") ||
		!strings.HasSuffix(err.Error(), " - cancel it or wait it out") {
		t.Errorf("the busy refusal reads %q, vars %v", err.Error(), vars)
	}
	if f := portErrFrame(errString("the port is gone")); f["error"] != "the port is gone" || f["code"] != nil {
		t.Errorf("a lower layer's error frame is %v", f)
	}

	rec := httptest.NewRecorder()
	s.handleCancel(rec, httptest.NewRequest(http.MethodPost, "/api/flash/cancel", strings.NewReader(`{"port":"/dev/ttyACM8"}`)))
	var j map[string]any
	_ = json.Unmarshal(rec.Body.Bytes(), &j)
	spoken(t, j, "error", "hub.refuse.nothing-running-on-port", "nothing is running on /dev/ttyACM8")
}

type errString string

func (e errString) Error() string { return string(e) }

func TestTheSerialCommandRefusesInWords(t *testing.T) {
	for verb, want := range map[string]string{
		"mode":  "mode must be ap or sta",
		"reset": "reset requires the guard operand ALL",
		"prov":  "prov requires an ssid",
		"dance": "unknown serial command",
	} {
		_, _, err := serialCmd(orbCmdRequest{Command: verb})
		r, ok := err.(*hubRefusal)
		if !ok || err.Error() != want || !strings.HasPrefix(r.Code, "hub.http.cmd-") {
			t.Errorf("%s: refused with %v (%T), want %q from the words", verb, err, err, want)
		}
	}
	// the plain page reads the same sentence
	s := newHub()
	rec := httptest.NewRecorder()
	s.handleOrbCmd(rec, httptest.NewRequest(http.MethodPost, "/api/orb/cmd", strings.NewReader(`{"port":"/dev/ttyACM9","command":"dance"}`)))
	if rec.Code != http.StatusBadRequest || strings.TrimSpace(rec.Body.String()) != "unknown serial command" {
		t.Errorf("the door answered %d %q", rec.Code, rec.Body.String())
	}
}

func TestTheWatchReasonsSpeakInWords(t *testing.T) {
	var got []map[string]any
	sendNoJoin(func(ev map[string]any) { got = append(got, ev) })
	if len(got) != 2 {
		t.Fatalf("sendNoJoin sent %v", got)
	}
	spoken(t, got[0], "log", "hub.line.watch.setup-mode-not-lease", "it announced setup mode, not a lease — the join did not land")
	res, _ := got[1]["result"].(map[string]any)
	spoken(t, res, "reason", "hub.line.watch.still-provisioning",
		"the board says it is still provisioning — the join did not land, and the passphrase is the suspect; the form re-writes it over the cable")
	if res["mode"] != "no_ip" {
		t.Errorf("mode %v", res["mode"])
	}
	// the address's source is a sentence of its own inside the reason
	r := watchReason("unknown", refuse("hub.line.watch.not-an-orb", "ip", "192.0.2.4", "source", refuse("hub.line.watch.source-boot-console")))
	if r["reason"] != "192.0.2.4 (read off the boot console during the flash) did not answer as an orb - re-check the IP, or the network it joined" {
		t.Errorf("the reason reads %q", r["reason"])
	}
}

func TestTheFirmwareAndFleetDoorsRefuseInWords(t *testing.T) {
	s := bundledServer(t)
	_, resp := uploadBundle(t, s, "empty.zip", []byte{})
	vars := spoken(t, resp, "error", "hub.refuse.firmware-file-empty", "empty.zip is empty")
	if vars["name"] != "empty.zip" {
		t.Errorf("vars %v", vars)
	}

	h := newHub()
	rec := postFleet(t, h, "/api/fleet/set", map[string]string{"mac": "a4:cf:12:00:00:01", "name": "Ghost"},
		map[string]string{"X-Orb-Token": h.token})
	var j map[string]any
	_ = json.Unmarshal(rec.Body.Bytes(), &j)
	if h.fleet == nil {
		spoken(t, j, "error", "hub.refuse.no-fleet", "no fleet is configured on this hub")
		return
	}
	vars = spoken(t, j, "error", "hub.refuse.fleet-name-unknown",
		"no orb a4:cf:12:00:00:01 to name: it has never announced and no cable carries it now")
	if vars["mac"] != "a4:cf:12:00:00:01" {
		t.Errorf("vars %v", vars)
	}
}
