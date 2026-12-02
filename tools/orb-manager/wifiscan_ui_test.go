package main

// wifiscan_ui_test.go — v1.9.16 bench, items 6 and 7: Orb Manager's Wi-Fi list was always
// empty ("No networks found. Try Rescan.") while the orb's own page listed six networks.
// The orb's scan door answers {"status":"scanning"} until the list is ready; wifi.js read
// `state`, so the first answer of every scan was drawn as the list. These tests run the
// panel's own functions, lifted verbatim out of web/wifi.js, under node against the answers
// the firmware writes (read out of orb_net.c, not retyped), and pin the fake orb to the
// same word.

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

// wifiScanLift is the stage the lifted functions run on: a select and a status line, the
// words table's two sentences, a timer that runs at once, and a door that answers from a
// script. It prints what the panel ended on.
const wifiScanLift = `
var sel = { children: [], textContent: "", appendChild(o) { this.children.push(o); } };
Object.defineProperty(sel, "textContent", { set(v) { this.children = []; }, get() { return ""; } });
var status = { textContent: "" };
function $(q) { return q === "#mn-wifi-net" ? sel : status; }
function W(k) { return k; }
var document = { createElement() { return { dataset: {} }; } };
var answers = JSON.parse(process.argv[2]), calls = [];
async function wfOrbCall(route) { calls.push(route); return answers.shift() || { status: 200, d: null }; }
function wfRefusal(c) { return c.status >= 200 && c.status < 300 ? null : "refused " + c.status; }
function said(d) { return null; }
var wfGen = 1, wfScanTimer = null, wfScanTime = 0;
const wfScanEvery = 0, wfScanMax = 20000;
var pending = 0;
function setTimeout(fn) { pending++; Promise.resolve().then(fn).then(() => pending--); return 1; }
%s
(async () => {
  await wfScan(1, true);
  for (let i = 0; i < 50 && pending; i++) await new Promise((r) => setImmediate(r));
  console.log(JSON.stringify({ nets: sel.children.map((o) => o.value), open: sel.children.map((o) => o.dataset.wifiOpen),
                               status: status.textContent, calls: calls }));
})();
`

type scanEnd struct {
	Nets   []string `json:"nets"`
	Open   []string `json:"open"`
	Status string   `json:"status"`
	Calls  []string `json:"calls"`
}

func runWifiScan(t *testing.T, answers []map[string]any) scanEnd {
	t.Helper()
	node, err := exec.LookPath("node")
	if err != nil {
		t.Skip("node is not installed")
	}
	src, err := os.ReadFile(filepath.Join("web", "wifi.js"))
	if err != nil {
		t.Fatal(err)
	}
	js := string(src)
	lifted := jsFuncBody(t, js, "function wifiScanStill(") + "\n" +
		jsFuncBody(t, js, "function wfSay(") + "\n" +
		jsFuncBody(t, js, "function wfDrawNets(") + "\n" +
		jsFuncBody(t, js, "async function wfScan(")
	file := filepath.Join(t.TempDir(), "scan.js")
	if err := os.WriteFile(file, []byte(strings.Replace(wifiScanLift, "%s", lifted, 1)), 0o600); err != nil {
		t.Fatal(err)
	}
	raw, _ := json.Marshal(answers)
	cmd := exec.Command(node, file, string(raw))
	cmd.Env = []string{}
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("node: %v\n%s", err, out)
	}
	var end scanEnd
	if err := json.Unmarshal(out, &end); err != nil {
		t.Fatalf("node answered %q", out)
	}
	return end
}

// orbScanAnswers reads the scan door's two JSON shapes out of the firmware: the "still
// looking" literal and the list's opening key.
func orbScanAnswers(t *testing.T) (still map[string]any, listKey string) {
	t.Helper()
	h := cFunction(t, firmwareFile(t, "main/net/orb_net.c"), "h_wifi_scan")
	m := regexp.MustCompile(`httpd_resp_sendstr\(req, "(\{\\"status\\":\\"scanning\\"\})"\)`).FindStringSubmatch(h)
	if m == nil {
		t.Fatalf("h_wifi_scan no longer answers {\"status\":\"scanning\"}; the panel reads that word:\n%s", h)
	}
	if err := json.Unmarshal([]byte(strings.ReplaceAll(m[1], `\"`, `"`)), &still); err != nil {
		t.Fatal(err)
	}
	src := firmwareFile(t, "main/net/orb_net.c")
	k := regexp.MustCompile(`snprintf\(s_scan_json, SCAN_JSON_CAP, "\{\\"(\w+)\\":\[`).FindStringSubmatch(src)
	if k == nil {
		t.Fatal("the scan list's opening key is not where it was in orb_net.c")
	}
	return still, k[1]
}

func TestWifiScanWaitsForTheOrbsListThenDrawsIt(t *testing.T) {
	still, key := orbScanAnswers(t)
	list := map[string]any{key: []map[string]any{
		{"ssid": "GTROUTER2", "rssi": -59, "open": false},
		{"ssid": "GTROUTER2-IoT", "rssi": -60, "open": false},
		{"ssid": "GTROUTER3", "rssi": -70, "open": true},
		{"ssid": "GTROUTER2", "rssi": -75, "open": false},
	}}
	end := runWifiScan(t, []map[string]any{
		{"status": 200, "d": still},
		{"status": 200, "d": still},
		{"status": 200, "d": list},
	})
	want := []string{"GTROUTER2", "GTROUTER2-IoT", "GTROUTER3"}
	if strings.Join(end.Nets, "|") != strings.Join(want, "|") {
		t.Fatalf("the panel drew %q after the orb said %v twice and then listed %v; want %q (calls %v)",
			end.Nets, still, want, want, end.Calls)
	}
	if end.Open[2] != "1" || end.Open[0] != "" {
		t.Errorf("open flags %q: the open network must say so and a closed one must not", end.Open)
	}
	if end.Status != "" {
		t.Errorf("status %q after a list; the panel says nothing once networks are drawn", end.Status)
	}
	if len(end.Calls) != 3 || end.Calls[0] != "/api/v1/wifi/scan?fresh=1" || end.Calls[1] != "/api/v1/wifi/scan" {
		t.Errorf("calls %v: a Rescan asks fresh once, then polls the plain door", end.Calls)
	}
}

func TestWifiScanSaysNoneOnlyForAnEmptyRoom(t *testing.T) {
	still, key := orbScanAnswers(t)
	end := runWifiScan(t, []map[string]any{{"status": 200, "d": still}, {"status": 200, "d": map[string]any{key: []any{}}}})
	if len(end.Nets) != 0 || end.Status != "hub.wifi.none" {
		t.Errorf("an empty room: nets %q, status %q; want none and hub.wifi.none", end.Nets, end.Status)
	}
	end = runWifiScan(t, []map[string]any{{"status": 409, "d": map[string]any{"code": "wifi_trying"}}})
	if end.Status != "refused 409" {
		t.Errorf("a refusal must be said, not drawn as an empty list: status %q", end.Status)
	}
}

// The fake orb the hub's own suites run against says the firmware's word too.
func TestOrbFakeScanSaysTheFirmwaresWord(t *testing.T) {
	still, _ := orbScanAnswers(t)
	b, err := os.ReadFile(filepath.Join("internal", "orbfake", "device.go"))
	if err != nil {
		t.Fatal(err)
	}
	lit, _ := json.Marshal(still)
	if !strings.Contains(string(b), "writeJSON(w, 200, `"+string(lit)+"`)") {
		t.Errorf("internal/orbfake/device.go no longer answers %s while scanning", lit)
	}
}
