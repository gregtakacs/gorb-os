package orbnet

import (
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

// F7 (i6-1 §4): the install door answers with the job's first decision. These rows hold
// the client to those replies over a real round trip — the 200 states parsed, every
// refusal read back as its code and sentence, and none of them mistaken for the busy
// worker the install step waits out.

// installReplies is one server that answers the install door with whatever the test filed
// for the stem it is asked about.
func installReplies(t *testing.T, replies map[string]struct {
	status int
	body   string
}) (*Client, string) {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		rep, ok := replies[r.URL.Query().Get("id")]
		if r.URL.Path != "/api/v1/apps/install" || !ok {
			w.WriteHeader(http.StatusTeapot)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(rep.status)
		w.Write([]byte(rep.body))
	}))
	t.Cleanup(srv.Close)
	host := strings.TrimPrefix(srv.URL, "http://")
	c := NewClient(5 * time.Second)
	c.DevicePort = host[strings.LastIndex(host, ":")+1:]
	return c, host[:strings.LastIndex(host, ":")]
}

func TestInstallAnswerParsesTheTwoHundredStates(t *testing.T) {
	yes, no := true, false
	for _, c := range []struct {
		name, body string
		want       InstallAnswer
	}{
		{"checked", `{"state":"installing","stem":"clock","checked":true}`,
			InstallAnswer{State: "installing", Stem: "clock", Checked: &yes}},
		{"undecided", `{"state":"installing","stem":"clock","checked":false}`,
			InstallAnswer{State: "installing", Stem: "clock", Checked: &no}},
		{"knob", `{"state":"confirming","stem":"clock","from":"v1.2.0+aaaaaaa","to":"v1.1.0+bbbbbbb"}`,
			InstallAnswer{State: "confirming", Stem: "clock", From: "v1.2.0+aaaaaaa", To: "v1.1.0+bbbbbbb"}},
		{"pre-F7", `{"state":"installing","stem":"clock"}`,
			InstallAnswer{State: "installing", Stem: "clock"}},
	} {
		c := c
		t.Run(c.name, func(t *testing.T) {
			cl, ip := installReplies(t, map[string]struct {
				status int
				body   string
			}{"clock": {200, c.body}})
			for _, deferred := range []bool{false, true} {
				var raw json.RawMessage
				var err error
				if deferred {
					raw, err = cl.AppInstallCardDeferred(ip, "clock")
				} else {
					raw, err = cl.AppInstallCard(ip, "clock")
				}
				if err != nil {
					t.Fatalf("a 200 came back an error: %v", err)
				}
				got, err := ParseInstallAnswer(raw)
				if err != nil {
					t.Fatalf("parse: %v", err)
				}
				if got.State != c.want.State || got.Stem != c.want.Stem || got.From != c.want.From ||
					got.To != c.want.To || (got.Checked == nil) != (c.want.Checked == nil) ||
					(got.Checked != nil && *got.Checked != *c.want.Checked) {
					t.Errorf("parsed %+v, want %+v", got, c.want)
				}
				if got.Confirming() != (c.want.State == "confirming") {
					t.Errorf("Confirming() = %v for %s", got.Confirming(), c.body)
				}
			}
		})
	}
}

func TestInstallAnswerOfNoBodyIsTheOldInstalling(t *testing.T) {
	for _, raw := range []json.RawMessage{nil, json.RawMessage(""), json.RawMessage("  "), json.RawMessage("null")} {
		got, err := ParseInstallAnswer(raw)
		if err != nil || got.State != "" || got.Checked != nil || got.Confirming() {
			t.Errorf("ParseInstallAnswer(%q) = %+v, %v; want the zero answer", raw, got, err)
		}
	}
	if _, err := ParseInstallAnswer(json.RawMessage(`{"state":`)); err == nil {
		t.Error("a truncated body parsed")
	}
}

// Every refusal the door answers, over the wire: AppRefusal names the code and the
// sentence, the error text still carries both (deviceError's shape), and CardJobBusy is
// false for each — a refusal is final, never a wait.
func TestAppRefusalReadsEveryInstallRefusal(t *testing.T) {
	replies := map[string]struct {
		status int
		body   string
	}{
		"unsigned":  {403, `{"error":"signature","stem":"unsigned","verdict":"unsigned","detail":"this app is not signed by a key this orb trusts; turn on developer mode in Settings to install it"}`},
		"damaged":   {403, `{"error":"signature","stem":"damaged","verdict":"damaged","detail":"the app's signature block is damaged: x"}`},
		"missing":   {404, `{"error":"not_found","stem":"missing","detail":"no such app on the card"}`},
		"same":      {409, `{"error":"same_version","stem":"same","version":"v1.0.0+1111111","detail":"Hue v1.0.0+1111111 is already installed"}`},
		"sametitle": {409, `{"error":"same_version","stem":"sametitle","version":"v1","detail":"a card job is already running v1 is already installed"}`},
		"crc":       {422, `{"error":"bad_file","stem":"crc","detail":"the file does not match its checksum: re-copy it"}`},
		"fault":     {500, `{"error":"install_failed","stem":"fault","detail":"something the ladder did not name"}`},
		"nopart":    {503, `{"error":"no_app_storage","stem":"nopart","detail":"this board has no app storage"}`},
		"oom":       {503, `{"error":"no_memory","stem":"oom","detail":"out of memory for the settings table"}`},
		"full":      {507, `{"error":"no_room","stem":"full","detail":"no free app slot"}`},
	}
	cl, ip := installReplies(t, replies)
	for stem, rep := range replies {
		var want struct{ Error, Detail string }
		if err := json.Unmarshal([]byte(rep.body), &want); err != nil {
			t.Fatal(err)
		}
		_, err := cl.AppInstallCard(ip, stem)
		var de *DeviceError
		if !errors.As(err, &de) {
			t.Fatalf("%s: a %d came back %v, not a *DeviceError", stem, rep.status, err)
		}
		code, detail, ok := de.AppRefusal()
		if !ok || code != want.Error || detail != want.Detail {
			t.Errorf("%s: AppRefusal() = %q, %q, %v; want %q, %q", stem, code, detail, ok, want.Error, want.Detail)
		}
		if de.CardJobBusy() {
			t.Errorf("%s: a %d %s refusal read as a busy worker", stem, rep.status, code)
		}
		if !strings.Contains(err.Error(), want.Error) || !strings.Contains(err.Error(), want.Detail) {
			t.Errorf("%s: the error text %q lost the code or the sentence", stem, err)
		}
	}
}

// What AppRefusal must not read: the door's other answers, which are sentences and not
// codes, and the codes from any other door.
func TestAppRefusalLeavesEverythingElseAlone(t *testing.T) {
	install := "/api/v1/apps/install"
	for _, c := range []struct {
		name   string
		status int
		path   string
		body   string
		busy   bool
	}{
		{"busy worker", 409, install, `{"error":"a card job is already running"}`, true},
		{"queue full", 503, install, `{"error":"the install queue is full"}`, false},
		{"job refused", 500, install, `{"error":"job refused: ESP_FAIL"}`, false},
		{"bad id", 400, install, `{"error":"id is missing or not a usable app name"}`, false},
		{"a code at 400", 400, install, `{"error":"not_found","detail":"no such app on the card"}`, false},
		{"a code at 200-ish 202", 202, install, `{"error":"not_found","detail":"x"}`, false},
		{"no sentence", 404, install, `{"error":"not_found","stem":"x"}`, false},
		{"empty sentence", 404, install, `{"error":"not_found","detail":""}`, false},
		{"unknown code", 409, install, `{"error":"gremlins","detail":"x"}`, false},
		{"not JSON", 404, install, `<html>captive portal</html>`, false},
		{"the OTA door", 403, "/api/v1/ota", `{"error":"signature","verdict":"untrusted","detail":"the release key on this image is not one this orb trusts"}`, false},
		{"the OTA same version", 409, "/api/v1/ota", `{"error":"same_version","detail":"x"}`, false},
	} {
		de := &DeviceError{Status: c.status, Path: c.path, Body: json.RawMessage(c.body), err: errors.New("x")}
		if code, detail, ok := de.AppRefusal(); ok {
			t.Errorf("%s: AppRefusal() read %q / %q out of %d %s", c.name, code, detail, c.status, c.body)
		}
		if de.CardJobBusy() != c.busy {
			t.Errorf("%s: CardJobBusy() = %v, want %v", c.name, !c.busy, c.busy)
		}
	}
	var nilErr *DeviceError
	if _, _, ok := nilErr.AppRefusal(); ok {
		t.Error("a nil DeviceError read as a refusal")
	}
}

// Every code the firmware records is accepted — the async ones too, which reach a caller
// only as try_error, so a reply and a ledger line read alike — at every refusal status,
// and with a hand-built DeviceError that names no path.
func TestAppRefusalAcceptsEveryCodeAtEveryRefusalStatus(t *testing.T) {
	codes := AppRefusalCodes()
	if len(codes) != 13 { // i6-1 §2's 11, plus F13's changed_while_asking, plus M1f's licence
		t.Fatalf("AppRefusalCodes() = %v, want the 13 codes of i6-1 §2, F13 and M1f", codes)
	}
	for _, code := range codes {
		for _, st := range []int{403, 404, 409, 422, 500, 503, 507} {
			body, _ := json.Marshal(map[string]string{"error": code, "stem": "s", "detail": "why " + code})
			de := &DeviceError{Status: st, Body: body, err: errors.New("x")}
			if got, detail, ok := de.AppRefusal(); !ok || got != code || detail != "why "+code {
				t.Errorf("%d %s: AppRefusal() = %q, %q, %v", st, code, got, detail, ok)
			}
			if de.CardJobBusy() {
				t.Errorf("%d %s: read as a busy worker", st, code)
			}
		}
	}
}

func TestAppListCarriesTryError(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.Write([]byte(`{"mounted":true,"count":0,"apps":[],"installed":[],"restart_owed":[],` +
			`"try_stem":"clock","try_why":"the older version was not allowed on the orb","try_error":"downgrade_not_confirmed"}`))
	}))
	defer srv.Close()
	host := strings.TrimPrefix(srv.URL, "http://")
	c := NewClient(5 * time.Second)
	c.DevicePort = host[strings.LastIndex(host, ":")+1:]
	l, err := c.AppsList(host[:strings.LastIndex(host, ":")])
	if err != nil {
		t.Fatal(err)
	}
	if l.TryStem != "clock" || l.TryWhy != "the older version was not allowed on the orb" ||
		l.TryError != "downgrade_not_confirmed" {
		t.Errorf("the try triple read %q / %q / %q", l.TryStem, l.TryWhy, l.TryError)
	}
	// Older firmware sends no key: the field is empty and nothing else moves.
	var old AppList
	if err := json.Unmarshal([]byte(`{"try_stem":"clock","try_why":"x"}`), &old); err != nil || old.TryError != "" || old.TryWhy != "x" {
		t.Errorf("a pre-F7 list read %+v, %v", old, err)
	}
}
