package main

// joinhome_ui_test.go — v1.9.16 bench, step 1 ("Add new orb"): the home write met "orb busy:
// another transfer is on its lane" (a transfer of this hub's own), gave up after three quick
// tries, and the "Set its home" row still ticked. The page's own setJoinHome and
// readDeviceJSON run here under node, lifted verbatim out of web/app.js, against a door that
// answers the hub's real lane-busy refusal (the code proxyError writes) before it stores the
// home; and the step list's fail() is driven to show the row a failed home leaves.

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

const joinHomeLift = `
var clock = 0;
Date.now = function () { return clock; };
function setTimeout(fn, ms) { clock += ms || 0; Promise.resolve().then(fn); return 1; }
function W(k, v) { return k + (v ? " " + JSON.stringify(v) : ""); }
function said(d) { return d && d.code ? d.code : (d && d.error) || ""; }
var pairNoticed = undefined;
var script = JSON.parse(process.argv[2]), posts = 0, notes = [];
var journey = { note: function (t) { notes.push(t); } };
var joinHome = script.home;
async function hubFetch(url, opts) {
  posts++;
  var a = script.answers.length ? script.answers.shift() : script.last;
  return { ok: a.status >= 200 && a.status < 300, status: a.status, text: async function () { return JSON.stringify(a.body); } };
}
%s
(async () => {
  var r = await setJoinHome("192.168.2.32");
  console.log(JSON.stringify({ state: r.state, line: r.line, posts: posts, waited: clock, notes: notes.length }));
})();
`

type homeEnd struct {
	State  string `json:"state"`
	Line   string `json:"line"`
	Posts  int    `json:"posts"`
	Waited int    `json:"waited"`
	Notes  int    `json:"notes"`
}

func runJoinHome(t *testing.T, script map[string]any) homeEnd {
	t.Helper()
	node, err := exec.LookPath("node")
	if err != nil {
		t.Skip("node is not installed")
	}
	src, err := os.ReadFile(filepath.Join("web", "app.js"))
	if err != nil {
		t.Fatal(err)
	}
	js := string(src)
	lifted := jsFuncBody(t, js, "async function readDeviceJSON(") + "\n"
	for _, c := range []string{"const joinHomeBusyMs", "const joinHomeLaneBusy"} {
		i := strings.Index(js, c)
		if i < 0 {
			t.Fatalf("app.js has no %s", c)
		}
		lifted += js[i:i+strings.Index(js[i:], "\n")] + "\n"
	}
	lifted += jsFuncBody(t, js, "async function setJoinHome(")
	file := filepath.Join(t.TempDir(), "home.js")
	if err := os.WriteFile(file, []byte(strings.Replace(joinHomeLift, "%s", lifted, 1)), 0o600); err != nil {
		t.Fatal(err)
	}
	raw, _ := json.Marshal(script)
	cmd := exec.Command(node, file, string(raw))
	cmd.Env = []string{}
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("node: %v\n%s", err, out)
	}
	var end homeEnd
	if err := json.Unmarshal(out, &end); err != nil {
		t.Fatalf("node answered %q", out)
	}
	return end
}

// busyAnswer is the hub's lane refusal as proxyError writes it (proxy.go): 503, the word's code.
func busyAnswer() map[string]any {
	return map[string]any{"status": 503, "body": map[string]any{"error": "orb busy", "code": "hub.refuse.proxy-orb-busy"}}
}

var homeStored = map[string]any{"status": 200, "body": map[string]any{
	"home": map[string]any{"set": true, "place": "Fort Worth"}, "tz": "America/Chicago", "zone_label": "America/Chicago"}}

func TestJoinHomeRidesOutTheHubsOwnTransfer(t *testing.T) {
	answers := []any{}
	for i := 0; i < 20; i++ { // a minute of a theme copy on the lane: 20 refusals 3 s apart
		answers = append(answers, busyAnswer())
	}
	answers = append(answers, homeStored)
	end := runJoinHome(t, map[string]any{"home": map[string]any{"lat": 32.9, "lon": -97.2}, "answers": answers, "last": homeStored})
	if end.State != "done" || end.Posts != 21 {
		t.Fatalf("a home behind a minute of the hub's own transfer: %+v; want done after 21 posts", end)
	}
	if end.Notes == 0 {
		t.Error("while it waits, the row says it is waiting for a transfer")
	}
}

func TestJoinHomeFailsOnlyWithAReasonAndNeverTicks(t *testing.T) {
	end := runJoinHome(t, map[string]any{"home": map[string]any{"lat": 32.9, "lon": -97.2}, "answers": []any{}, "last": busyAnswer()})
	if end.State != "failed" || !strings.Contains(end.Line, "the-orb-did-not-take-its-home-last") {
		t.Fatalf("a lane that never frees: %+v; want failed with the did-not-take sentence", end)
	}
	if end.Waited < 180000 || end.Waited > 190000 {
		t.Errorf("a busy lane is ridden out for its bound (180 s), no more: waited %d ms", end.Waited)
	}
	refused := map[string]any{"status": 400, "body": map[string]any{"error": "bad point"}}
	end = runJoinHome(t, map[string]any{"home": map[string]any{"lat": 32.9, "lon": -97.2}, "answers": []any{}, "last": refused})
	if end.State != "failed" || end.Posts != 3 {
		t.Errorf("the orb's own refusal: %+v; want failed after three tries", end)
	}
	end = runJoinHome(t, map[string]any{"home": nil, "answers": []any{}, "last": homeStored})
	if end.State != "skipped" || end.Posts != 0 {
		t.Errorf("no home chosen: %+v; want skipped with nothing sent", end)
	}
}

// The run's caller marks the row by the answer, and the step list has the verb it uses.
func TestJoinHomeRowFollowsTheAnswer(t *testing.T) {
	src, err := os.ReadFile(filepath.Join("web", "app.js"))
	if err != nil {
		t.Fatal(err)
	}
	js := string(src)
	for _, want := range []string{
		`if (journey && home.state === "failed") journey.fail(line);`,
		`sl.fail = function (note) {`,
	} {
		if !strings.Contains(js, want) {
			t.Errorf("app.js lost %q", want)
		}
	}
}

// The plan lists the spare theme each starter app files, on its own row, and the filing
// speaks on that row (plan §72; bench: one copy listed per app while two landed).
func TestInstallPlanListsTheSpareThemeCopies(t *testing.T) {
	plan := installPlan(&Library{}, []string{"clock", "news", "flights"}, true, true, true, nil, nil, nil,
		map[string]bool{"news": true, "flights": true})
	var spares []string
	for _, p := range plan {
		if strings.HasPrefix(p.ID, "theme-spare:") {
			spares = append(spares, p.ID)
			if p.Code != "hub.line.install.plan-copying-the-second-theme" || p.Kind != "bytes" {
				t.Errorf("spare row %+v: want the second-theme words and a byte bar", p)
			}
		}
	}
	if strings.Join(spares, ",") != "theme-spare:news,theme-spare:flights" {
		t.Errorf("spare rows %v; want news and flights, in run order", spares)
	}
	if plan[len(plan)-1].ID != "theme-spare:flights" {
		t.Errorf("the spare rows close the plan (they are filed behind the run): last row %s", plan[len(plan)-1].ID)
	}
	none := installPlan(&Library{}, []string{"clock"}, true, true, true, nil, nil, nil, nil)
	for _, p := range none {
		if strings.HasPrefix(p.ID, "theme-spare:") {
			t.Errorf("a press that files no spare lists none: %+v", p)
		}
	}
	src, err := os.ReadFile("installflow.go")
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(src), "st.Phase = spareThemePhase(slug)") {
		t.Error("fileSecondTheme no longer speaks on its own row")
	}
}
