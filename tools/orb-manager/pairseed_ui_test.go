package main

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

// raw0 is the pair seed's words: every hub.pair.* sentence about the seed.
func raw0(t *testing.T) string {
	t.Helper()
	words := readWebFileRaw(t, "words.en.js")
	var out []string
	for _, line := range strings.Split(words, "\n") {
		if strings.Contains(line, `"hub.pair.the-sd-card`) || strings.Contains(line, `"hub.pair.the-clock-`) {
			out = append(out, line)
		}
	}
	return strings.Join(out, "\n")
}

// i8 bench note (owner, 2026-11-21: "if sd card is wiped, seed it"; "only the clock and the
// skeleton"). A Pair that lands on an orb whose setup erase just emptied its card runs the
// join's own seed — exactly only=clock, auto — and nothing else: no other app, no full
// library run, and only when the orb itself says sd.wipe is "erased".
func TestPairSeedsAWipedCardWithTheClockOnly(t *testing.T) {
	tabs := readWebFile(t, "tabs.js")
	i := strings.Index(tabs, "async function pairLanded()")
	if i < 0 {
		t.Fatal("tabs.js has no pairLanded")
	}
	landed := tabs[i:]
	if j := strings.Index(landed[1:], "\nasync function "); j > 0 {
		landed = landed[:j+1]
	}
	if !strings.Contains(landed, "await pairSeedWiped(current.ip)") {
		t.Error("a landed Pair no longer checks for a wiped card")
	}
	k := strings.Index(tabs, "async function pairSeedWiped(ip)")
	if k < 0 {
		t.Fatal("tabs.js has no pairSeedWiped")
	}
	seed := tabs[k:]
	if j := strings.Index(seed[1:], "\nasync function "); j > 0 {
		seed = seed[:j+1]
	}
	if !strings.Contains(seed, `st.sd.wipe !== "erased"`) {
		t.Error(`the Pair seed must run only when the orb reports sd.wipe "erased"`)
	}
	if n := strings.Count(seed, "streamInstall("); n != 1 {
		t.Errorf("the Pair seed calls streamInstall %d times; want exactly once", n)
	}
	// Bench v1.9.16c (M4): the automatic arm (auto=true) ignores only= and sends the whole
	// starter set with second faces and a parking reboot. The Pair seed is the hand install
	// of exactly the clock, which brings the clock's own face onto an empty card.
	if !strings.Contains(seed, `streamInstall(ip, "clock", false, null, false, false)`) {
		t.Error("the Pair seed must be the hand install of only the clock, not the join's automatic arm")
	}
	if !strings.Contains(seed, "cardReallyErased(st, sd, apps)") {
		t.Error("the Pair seed must check the card is really empty, not only the orb's boot-scoped sd.wipe word")
	}
	if strings.Contains(raw0(t), "Skeleton") {
		t.Error("the Pair seed's words name a face the run never checked; the closing line reads the card instead")
	}
	// Bench integration-9b F29: a seed that did not go on says the run's own reason, in
	// words, not only "press Install on Clock".
	// the sentence is a words key carrying the reason (P1-11): read the file as written
	raw := readWebFileRaw(t, "tabs.js")
	if !strings.Contains(seed, "why = gLastRefusal") || !strings.Contains(raw, `W("hub.pair.the-clock-didn-t-go-back-on-why", { why })`) {
		t.Error("a failed Pair seed does not say why: it must show the run's refusal (gLastRefusal)")
	}
}

// Bench v1.9.16c (M4): right after a Pair the seed said "The SD card was just erased" on a card
// that kept 4 of 4 themes, then uploaded News Paper and Flights Paper and rebooted the orb. The
// gate and the closing line run here under node, cut out of tabs.js as shipped.
func TestPairSeedRunsOnlyOnAReallyEmptyCard(t *testing.T) {
	node, err := exec.LookPath("node")
	if err != nil {
		t.Skip("node is not installed")
	}
	tabs := readWebFileRaw(t, "tabs.js")
	src := webFn(t, tabs, "function cardReallyErased(") + "\n" + webFn(t, tabs, "function clockFaceOn(") + `
var cases = JSON.parse(process.argv[2]), out = [];
for (var i = 0; i < cases.length; i++) {
  var c = cases[i];
  out.push(c.face !== undefined ? clockFaceOn(c.sd) : cardReallyErased(c.st, c.sd, c.apps));
}
console.log(JSON.stringify(out));
`
	erased := map[string]any{"sd": map[string]any{"wipe": "erased"}}
	empty := map[string]any{"themes": []any{}}
	noApps := map[string]any{"mounted": true, "apps": []any{}}
	cases := []map[string]any{
		{"st": erased, "sd": empty, "apps": noApps, "want": true},
		// the bench: the orb said erased, the card held four themes
		{"st": erased, "sd": map[string]any{"themes": []any{map[string]any{"name": "Skeleton", "app": "clock"},
			map[string]any{"name": "Scope", "app": "news"}}}, "apps": noApps, "want": false},
		{"st": erased, "sd": empty, "apps": map[string]any{"mounted": true, "apps": []any{map[string]any{"stem": "clock"}}}, "want": false},
		{"st": map[string]any{"sd": map[string]any{"wipe": ""}}, "sd": empty, "apps": noApps, "want": false},
		{"st": erased, "sd": empty, "apps": map[string]any{"mounted": false, "apps": []any{}}, "want": false},
		{"st": erased, "sd": nil, "apps": noApps, "want": false},
		{"st": nil, "sd": empty, "apps": noApps, "want": false},
		{"face": true, "sd": map[string]any{"themes": []any{map[string]any{"name": "Paper", "app": "news", "chosen": true},
			map[string]any{"name": "Skeleton", "app": "clock", "chosen": true}}}, "want": "Skeleton"},
		{"face": true, "sd": empty, "want": ""},
	}
	raw, _ := json.Marshal(cases)
	dir := t.TempDir()
	file := filepath.Join(dir, "seed.js")
	if err := os.WriteFile(file, []byte(src), 0o600); err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(node, file, string(raw))
	cmd.Env = []string{}
	got, err := cmd.Output()
	if err != nil {
		t.Fatalf("node: %v", err)
	}
	var verdicts []any
	if err := json.Unmarshal(got, &verdicts); err != nil || len(verdicts) != len(cases) {
		t.Fatalf("node answered %q", got)
	}
	for i, c := range cases {
		if verdicts[i] != c["want"] {
			t.Errorf("case %d (%v): got %v, want %v", i, c, verdicts[i], c["want"])
		}
	}
}
