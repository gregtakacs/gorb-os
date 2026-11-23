package main

import (
	"strings"
	"testing"
)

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
	if !strings.Contains(seed, `streamInstall(ip, "clock", true, null, false, false)`) {
		t.Error("the Pair seed must be the join's only=clock automatic run: the clock and its Skeleton face, nothing else")
	}
	// Bench integration-9b F29: a seed that did not go on says the run's own reason, in
	// words, not only "press Install on Clock".
	// the sentence is a words key carrying the reason (P1-11): read the file as written
	raw := readWebFileRaw(t, "tabs.js")
	if !strings.Contains(seed, "why = gLastRefusal") || !strings.Contains(raw, `W("hub.pair.the-clock-didn-t-go-back-on-why", { why })`) {
		t.Error("a failed Pair seed does not say why: it must show the run's refusal (gLastRefusal)")
	}
}
