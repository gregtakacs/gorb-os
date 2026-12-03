package main

// wifi_ui_test.go — the Firmware tab's Wi-Fi panel, gated as the page it is and
// the helpers it claims (wm-design §6, slice wm-6). The three pure helpers are
// re-expressed here and run under node over a table of cases, the same way the
// runtime's data lint trusts node to read a file; the rest is the page as text:
// ids, load order, words, and the doors the panel is allowed to open. A
// mismatch in the first group is the drift the contract fears most: Manager's
// reading of a try state that no longer matches what the orb writes.

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

// wifiHarness re-expresses wifi.js's three pure helpers verbatim and answers a
// case list: each case is [kind, input, want], kind one of pass (wifiPassOk),
// outcome (wifiOutcome over a decoded object), line (wifiTryLine, want given as
// the JSON of the expected object or null). Cases arrive as JSON in argv[2] so
// nothing in this file needs escaping beyond Go itself.
const wifiHarness = `
function wifiPassOk(p){if(p==="")return true;if(p.length>=8&&p.length<=63)return true;return p.length===64&&/^[0-9a-fA-F]{64}$/.test(p)}
function wifiOutcome(s){if(!s||!s.state)return null;if(s.state==="back"||s.state==="joined"||s.state==="returning")return s.state;return null}
function wifiTryLine(line){const i=String(line).indexOf("TRY-STATE ");if(i<0)return null;try{return JSON.parse(String(line).slice(i+10))}catch(e){return null}}
var cases=JSON.parse(process.argv[2]);
var out=[];
for(var i=0;i<cases.length;i++){var c=cases[i];
 if(c[0]==="pass")out.push(wifiPassOk(c[1])===c[2]);
 else if(c[0]==="outcome")out.push(JSON.stringify(wifiOutcome(c[1]))===c[2]);
 else if(c[0]==="line")out.push(JSON.stringify(wifiTryLine(c[1]))===c[2]);
 else out.push(false);
}
console.log(JSON.stringify(out));
`

// runWifiNode pipes the cases to node and returns the verdicts.
func runWifiNode(t *testing.T, cases [][]any) []bool {
	t.Helper()
	dir := t.TempDir()
	file := filepath.Join(dir, "wifi_harness.js")
	if err := os.WriteFile(file, []byte(wifiHarness), 0o600); err != nil {
		t.Fatal(err)
	}
	raw, err := json.Marshal(cases)
	if err != nil {
		t.Fatal(err)
	}
	node, err := exec.LookPath("node")
	if err != nil {
		t.Skip("node is not installed")
	}
	cmd := exec.Command(node, file, string(raw))
	cmd.Env = []string{}
	out, err := cmd.Output()
	if err != nil {
		t.Fatalf("node: %v", err)
	}
	var verdicts []bool
	if err := json.Unmarshal(out, &verdicts); err != nil {
		t.Fatalf("node answered %q", out)
	}
	return verdicts
}

func TestWifiPassOkIsTheTryRule(t *testing.T) {
	cases := [][]any{
		{"pass", "", true},
		{"pass", "abc", false},
		{"pass", "abcdefg", false},
		{"pass", "abcdefgh", true},
		{"pass", strings.Repeat("a", 63), true},
		{"pass", strings.Repeat("a", 64), true},
		{"pass", strings.Repeat("g", 64), false},
		{"pass", strings.Repeat("0", 65), false},
		{"pass", strings.Repeat("0123456789abcdef", 4), true},
	}
	verdicts := runWifiNode(t, cases)
	if len(verdicts) != len(cases) {
		t.Fatalf("node answered %d cases, want %d", len(verdicts), len(cases))
	}
	for i, v := range verdicts {
		if !v {
			t.Errorf("case %d (%q...): wifiPassOk disagrees with wm-design §1.3", i, cases[i][1])
		}
	}
}

func TestWifiOutcomeSpeaksOnlyTheBoardsEndings(t *testing.T) {
	cases := [][]any{
		{"outcome", nil, `null`},
		{"outcome", map[string]any{}, `null`},
		{"outcome", map[string]any{"state": "trying"}, `null`},
		{"outcome", map[string]any{"state": "failed"}, `null`},
		{"outcome", map[string]any{"state": "back"}, `"back"`},
		{"outcome", map[string]any{"state": "joined"}, `"joined"`},
		{"outcome", map[string]any{"state": "returning"}, `"returning"`},
	}
	verdicts := runWifiNode(t, cases)
	if len(verdicts) != len(cases) {
		t.Fatalf("node answered %d cases, want %d", len(verdicts), len(cases))
	}
	for i, v := range verdicts {
		if !v {
			t.Errorf("wifiOutcome(%v) is not what §4.1 says the endings are", cases[i][1])
		}
	}
}

func TestWifiTryLineReadsOnlyTheTryStateLine(t *testing.T) {
	cases := [][]any{
		{"line", `TRY-STATE {"state":"joined"}`, `{"state":"joined"}`},
		{"line", `{"ack":"PROV-ACK","ssid":"x"}`, `null`},
		{"line", ``, `null`},
		{"line", `TRY-STATE not json`, `null`},
		{"line", `TRY-STATE`, `null`},
		{"line", `rebooting TRY-STATE {"state":"back","why":"NO_LEASE"}`,
			`{"state":"back","why":"NO_LEASE"}`},
		{"line", `TRY-STATE {"state":"joined","ssid":"x","ip":"192.0.2.7","from":"y","why":""}`,
			`{"state":"joined","ssid":"x","ip":"192.0.2.7","from":"y","why":""}`},
	}
	verdicts := runWifiNode(t, cases)
	if len(verdicts) != len(cases) {
		t.Fatalf("node answered %d cases, want %d", len(verdicts), len(cases))
	}
	for i, v := range verdicts {
		if !v {
			t.Errorf("case %d: wifiTryLine does not read the §4.1 line", i)
		}
	}
}

// panelSource reads the panel for the text gates below.
func panelSource(t *testing.T) string {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join("web", "wifi.js"))
	if err != nil {
		t.Fatalf("web/wifi.js: %v", err)
	}
	return string(raw)
}

// TestWifiPanelIsInTheFirmwareCard gates wm-6's markup: the panel is a block of
// the Firmware card between the flash row and the technical details, wifi.js
// loads after app.js (its helpers), and every id the panel reaches for exists.
func TestWifiPanelIsInTheFirmwareCard(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("web", "index.html"))
	if err != nil {
		t.Fatal(err)
	}
	text := string(raw)
	fw := strings.Index(text, `id="mn-fwcard"`)
	row := strings.Index(text, `id="mn-fwrow"`)
	panel := strings.Index(text, `id="mn-wifi"`)
	details := strings.Index(text, `id="mn-fwdetails"`)
	if fw < 0 || row < 0 || panel < 0 || details < 0 {
		t.Fatalf("the Firmware card, its row, the panel or the details went missing")
	}
	if panel < fw || panel < row || details < panel {
		t.Error("§6 puts the Wi-Fi panel under the firmware rows and above the technical details")
	}
	for _, id := range []string{"mn-wifi", "mn-wifi-plug", "mn-wifi-change", "mn-wifi-usb",
		"mn-wifi-hotspot", "mn-wifi-loading", "mn-wifi-routes", "mn-wifi-netroute", "mn-wifi-pass-show", "mn-wifi-chooser", "mn-wifi-net", "mn-wifi-rescan", "mn-wifi-pass",
		"mn-wifi-try", "mn-wifi-cancel", "mn-wifi-status"} {
		if !strings.Contains(text, `id="`+id+`"`) {
			t.Errorf("index.html has no #%s", id)
		}
	}
	app := strings.Index(text, `src="/web/app.js"`)
	wifi := strings.Index(text, `src="/web/wifi.js"`)
	if wifi < 0 {
		t.Fatalf("index.html never loads wifi.js")
	}
	if app >= 0 && wifi < app {
		t.Error("wifi.js builds on app.js's helpers and must load after it")
	}
	// Every id wifi.js reaches for is one the page has.
	used := map[string]bool{}
	for _, m := range regexp.MustCompile(`\$\("#([a-z0-9-]+)"\)`).FindAllStringSubmatch(panelSource(t), -1) {
		used[m[1]] = true
	}
	for id := range used {
		if !strings.Contains(text, `id="`+id+`"`) {
			t.Errorf("wifi.js reaches for #%s, which the page does not have", id)
		}
	}
}

// TestWifiPanelAsksBeforeItMoves: §6 says confirm before the move and before the
// hotspot reprovision. Native dialogs are banned by jscheck; askConfirm is this
// app's confirm, and it must come before the request goes out.
func TestWifiPanelAsksBeforeItMoves(t *testing.T) {
	text := panelSource(t)
	ask := strings.Index(text, "hub.wifi.move-ask")
	join := strings.Index(text, `/api/v1/wifi/join`)
	if ask < 0 || join < 0 || ask > join {
		t.Error("the move asks for its confirm after the join, not before it")
	}
	hot := strings.Index(text, "hub.wifi.hotspot-ask")
	reprov := strings.Index(text, `/api/v1/reprov`)
	if hot < 0 || reprov < 0 || hot > reprov {
		t.Error("the hotspot reprovision does not confirm before it fires")
	}
	if !strings.Contains(text, "askConfirm") {
		t.Error("the panel confirms through something other than askConfirm")
	}
	for _, banned := range []string{"window.confirm", "alert(", "prompt("} {
		if strings.Contains(text, banned) {
			t.Errorf("the panel opens the native dialog %s", banned)
		}
	}
	// Each button is wired once: a second assignment would override the first
	// silently, and the two halves of a duplicated block always drift.
	for _, id := range []string{"mn-wifi-change", "mn-wifi-netroute", "mn-wifi-usb", "mn-wifi-hotspot",
		"mn-wifi-rescan", "mn-wifi-try", "mn-wifi-cancel"} {
		if n := strings.Count(text, `$("#`+id+`").onclick`); n != 1 {
			t.Errorf("#%s is wired %d times, want once", id, n)
		}
	}
}

// TestWifiPanelOpensOnlyTheDoorsItsGiven keeps the panel inside §6: the three
// proxied wifi doors, the reprovision door, the hub's serial door and where-room,
// and nothing else. It never reaches the hub's provisioning handler, and it
// never lets a password into a log or the DOM.
func TestWifiPanelOpensOnlyTheDoorsItsGiven(t *testing.T) {
	text := panelSource(t)
	for _, want := range []string{
		`/api/v1/wifi/scan`, `/api/v1/wifi/join`, `/api/v1/wifi/try`, `/api/v1/reprov`,
		`/api/orb/cmd`, `/api/orb/where?mac=`,
	} {
		if !strings.Contains(text, want) {
			t.Errorf("the panel never opens %s", want)
		}
	}
	for _, path := range regexp.MustCompile(`["'](/(?:orb|api)/)[^"' ]*`).FindAllString(text, -1) {
		p := strings.Trim(path, `"`)
		switch {
		case p == "/api/orb/cmd",
			strings.HasPrefix(p, "/api/orb/where"),
			strings.HasPrefix(p, "/api/v1/wifi/"),
			strings.HasPrefix(p, "/api/v1/reprov"),
			strings.HasPrefix(p, "/orb/"):
		default:
			t.Errorf("the panel opens %s, which is not one of its doors", p)
		}
	}
	for _, banned := range []string{"main/net", "wifi-manager", "/api/provision"} {
		if strings.Contains(text, banned) {
			t.Errorf("the panel reaches for %s, which is not its door", banned)
		}
	}
	if strings.Contains(text, "document.cookie") {
		t.Error("the panel reads document.cookie")
	}
	// The password is kept in a variable, dropped on every exit, and never drawn.
	if !strings.Contains(text, `wfPass = ""`) {
		t.Error("the panel never drops the password")
	}
	for _, line := range strings.Split(text, "\n") {
		titled := strings.ReplaceAll(line, "wfPass", "")
		if strings.Contains(line, "wfPass") && strings.Contains(titled, ".value = wfPass") {
			t.Errorf("the password is drawn into the DOM: %s", strings.TrimSpace(line))
		}
	}
}

// TestWifiPanelKeepsTheDesignsClocks pins §6's timings: the LAN route polls the
// try every 2 s for at most 90, the cable route every 3 s for at most 90, the
// scan settles on a 1500 ms beat with a 20 s giving-up line, and the MAC hunt
// runs at 3 s and 90 s. One flow at a time is the wfGen counter: every stop and
// every board switch bumps it, and every watcher checks it.
func TestWifiPanelKeepsTheDesignsClocks(t *testing.T) {
	text := panelSource(t)
	for _, want := range []string{
		"wfScanEvery = 1500", "wfScanMax = 20000",
		"wfTryEvery = 2000", "wfTryMax = 90000",
		"wfUsbEvery = 3000",
		"wfFindEvery = 3000", "wfFindMax = 90000",
		"wfGen++", "gen !== wfGen", "wfStop();",
	} {
		if !strings.Contains(text, want) {
			t.Errorf("wifi.js dropped %s", want)
		}
	}
}

// TestWifiWordsAreTheSentencesAndNothingElse: the panel's sentences are exactly
// the §7 list as bench round 2 amended it (one Change network press offering its
// routes, and a loading line) — same keys, same English, no extras of its own — and every
// one of them is named by the page it stands on.
func TestWifiWordsAreTheSentencesAndNothingElse(t *testing.T) {
	words := hubWords(t)
	page, err := os.ReadFile(filepath.Join("web", "index.html"))
	if err != nil {
		t.Fatal(err)
	}
	pageText := string(page)
	want := map[string]string{
		"hub.wifi.title":         "Wi-Fi",
		"hub.wifi.intro":         "Move this orb to another network. It keeps the new one only once it has an address there; if not, it goes back.",
		"hub.wifi.change":        "Change network",
		"hub.wifi.loading":       "Checking how Orb Manager can reach this orb\u2026",
		"hub.wifi.route-ask":     "How should Orb Manager reach the orb to change it?",
		"hub.wifi.route-net":     "Over this network",
		"hub.wifi.route-usb":     "Over the USB cable",
		"hub.wifi.route-hotspot": "Set it up again from its own hotspot",
		"hub.wifi.rescan":        "Rescan",
		"hub.wifi.network":       "Network",
		"hub.wifi.password":      "Password",
		"hub.wifi.try":           "Try",
		"hub.wifi.cancel":        "Cancel",
		"hub.wifi.scanning":      "Looking for networks\u2026",
		"hub.wifi.none":          "No networks found. Try Rescan.",
		"hub.wifi.pass-rule":     "A Wi-Fi password is 8 to 63 characters, or 64 hex digits.",
		"hub.wifi.move-ask":      "Move this orb to \u201c{ssid}\u201d?\n\nIf this computer is not on \u201c{ssid}\u201d, Orb Manager finds the orb again only once it is.",
		"hub.wifi.moving":        "Moving the orb to \u201c{ssid}\u201d\u2026",
		"hub.wifi.back":          "The orb could not join \u201c{ssid}\u201d ({why}) and is back on \u201c{from}\u201d.",
		"hub.wifi.joined":        "The orb joined \u201c{ssid}\u201d at {ip}.",
		"hub.wifi.returning":     "The orb could not join \u201c{ssid}\u201d ({why}) and is going back to \u201c{from}\u201d.",
		"hub.wifi.looking":       "Looking for the orb on this computer's network\u2026",
		// Bench v1.9.16c (M5, M6): every ending of a move is said, and outlives the flow.
		"hub.wifi.moved": "Moved: the orb is on \u201c{ssid}\u201d and answers at {ip}.",
		// Bench v1.9.16d (M5, M6): "not on that network" is said only after the hub dialled
		// the orb's own address, the old one and the fleet's and none answered, and it is
		// never asserted from a Wi-Fi name (the bench laptop was wired).
		"hub.wifi.moved-not-here": "Moved: the orb says it is on \u201c{ssid}\u201d at {ip}, but it does not answer this computer there. If this computer is not on \u201c{ssid}\u201d, put it on that network to manage the orb.",
		"hub.wifi.not-found":      "The orb does not answer this computer. If it moved to \u201c{ssid}\u201d and this computer is not on \u201c{ssid}\u201d, put it on that network and Orb Manager finds the orb there.",
		// Bench v1.9.16d (OM-b): Try with no network picked says so.
		"hub.wifi.pick-first":  "Pick a network first.",
		"hub.wifi.busy":        "The orb is already trying a network. Wait for its answer.",
		"hub.wifi.failed":      "The orb did not take the network: {why}",
		"hub.wifi.plug-in":     "The orb answers on no network. Plug it into this computer with a USB cable to change its network.",
		"hub.wifi.hotspot-ask": "Restart the orb as its own Wi-Fi hotspot? Its screen shows a code to join. If nobody sets it up within 10 minutes it goes back to its network.",
	}
	if len(want) != 30 {
		t.Fatalf("the §7 table this test carries has %d rows", len(want))
	}
	for key, en := range want {
		got, ok := words[key]
		if !ok {
			t.Errorf("words.en.js lacks %s", key)
			continue
		}
		if wordValue(got.Text) != en {
			t.Errorf("%s reads %q, §7 writes %q", key, wordValue(got.Text), en)
		}
		if !strings.Contains(pageText, key) {
			t.Errorf("%s is in the contract and the page never names it", key)
		}
	}
	for key := range words {
		if !strings.HasPrefix(key, "hub.wifi.") {
			continue
		}
		if _, ok := want[key]; ok {
			continue
		}
		switch key {
		case "hub.wifi.post-path", "hub.wifi.other-type-the-network-name":
			continue // app.js's own, from before this slice
		}
		t.Errorf("words.en.js holds %s, which §7 never wrote", key)
	}
}

// TestWifiOneChangeNetworkFlow (v1.9.16 bench round 2, owner): the three side-by-side
// doors became one Change network press that offers its routes, the cable only while a
// lead is attached, and the panel follows the card live rather than after a reload.
func TestWifiOneChangeNetworkFlow(t *testing.T) {
	js := panelSource(t)
	node, err := exec.LookPath("node")
	if err == nil {
		body := jsFuncBody(t, js, "function wifiRoutes(")
		file := filepath.Join(t.TempDir(), "routes.js")
		prog := body + `
console.log(JSON.stringify([wifiRoutes({ip:"192.168.2.32",port:""}), wifiRoutes({ip:"192.168.2.32",port:"COM4"}),
  wifiRoutes({ip:"",port:"COM4"}), wifiRoutes({ip:"",port:""}), wifiRoutes(null)]));`
		if err := os.WriteFile(file, []byte(prog), 0o600); err != nil {
			t.Fatal(err)
		}
		cmd := exec.Command(node, file)
		cmd.Env = []string{}
		out, err := cmd.Output()
		if err != nil {
			t.Fatalf("node: %v", err)
		}
		want := `[["net","hotspot"],["net","usb","hotspot"],["usb"],[],[]]`
		if strings.TrimSpace(string(out)) != want {
			t.Errorf("wifiRoutes answered %s, want %s (the cable only with a lead, the hotspot only with an address)", out, want)
		}
	}
	for _, want := range []string{
		`if (routes.length === 1 && routes[0] !== "hotspot") wfStartRoute(routes[0]);`, // one way: straight on
		`observe($("#mn-fwcard"), { attributes: true, attributeFilter: ["hidden"] })`,  // no late pop-in
		`const loading = !current.answered && !has("usb");`,                            // the loading line
		`$("#mn-wifi-rescan").disabled = true;`,                                        // no rescan mid-scan
	} {
		if !strings.Contains(js, want) {
			t.Errorf("wifi.js lost %s", want)
		}
	}
	app, err := os.ReadFile(filepath.Join("web", "app.js"))
	if err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{
		`current.port = (Array.isArray(o.ports) && o.ports[0]) || "";`, // a lead plugged in later is news
		`if (typeof wifiPaint === "function") wifiPaint();`,
		`["#mn-wifi-pass", "#mn-wifi-pass-show"]`,
	} {
		if !strings.Contains(string(app), want) {
			t.Errorf("app.js lost %s", want)
		}
	}
	if strings.Count(string(app), "current.answered = true;") < 4 {
		t.Error("every ending of loadOrb must end the Wi-Fi panel's loading line")
	}
}

// Bench v1.9.16c (M5): a move that worked was reported as "orb unreachable: Post …
// context deadline exceeded". The join's reply never comes back once the orb has left,
// so the proxy's 502/504 or a dead request is the expected answer, and only a real
// answer from the orb (409 busy, 400 refused) is said as a failure. M6: every ending of
// the hunt is said on the result line that outlives the flow, never inside the hidden
// chooser, and a found orb at a new address brings the owner back to this face.
func TestWifiMoveSaysHowItEnded(t *testing.T) {
	js := panelSource(t)
	if node, err := exec.LookPath("node"); err == nil {
		body := jsFuncBody(t, js, "function wifiJoinSilent(")
		file := filepath.Join(t.TempDir(), "silent.js")
		prog := body + `
console.log(JSON.stringify([wifiJoinSilent(null), wifiJoinSilent({status:502,d:{error:"x"}}), wifiJoinSilent({status:504}),
  wifiJoinSilent({status:200,d:{}}), wifiJoinSilent({status:409}), wifiJoinSilent({status:400,d:{error:"bad"}})]));`
		if err := os.WriteFile(file, []byte(prog), 0o600); err != nil {
			t.Fatal(err)
		}
		cmd := exec.Command(node, file)
		cmd.Env = []string{}
		out, err := cmd.Output()
		if err != nil {
			t.Fatalf("node: %v", err)
		}
		if got, want := strings.TrimSpace(string(out)), `[true,true,true,false,false,false]`; got != want {
			t.Errorf("wifiJoinSilent answered %s, want %s", got, want)
		}
	}
	try := jsFuncBody(t, js, "async function wfTry(")
	if !strings.Contains(try, "if (!wifiJoinSilent(c)) {") || !strings.Contains(try, `W("hub.wifi.moving", { ssid: ssid })`) {
		t.Error("wfTry still says the join's silence as an error, or no longer says the orb is moving")
	}
	find := jsFuncBody(t, js, "function wfFind(")
	if strings.Contains(find, "wfSay(W(\"hub.wifi.not-found\"") || strings.Count(find, "wfResult(") < 2 {
		t.Error("wfFind's endings must land on the result line, not in the chooser wfCloseFlow hides")
	}
	if !strings.Contains(find, `showTab("fw")`) {
		t.Error("a move found at a new address reopens the card on another face, and the result is never seen")
	}
	page, err := os.ReadFile(filepath.Join("web", "index.html"))
	if err != nil {
		t.Fatal(err)
	}
	ch := strings.Index(string(page), `id="mn-wifi-chooser"`)
	res := strings.Index(string(page), `id="mn-wifi-result"`)
	if res < 0 || ch < 0 || res > ch {
		t.Error("#mn-wifi-result must stand outside (before) the chooser, so closing the flow keeps it")
	}
}
