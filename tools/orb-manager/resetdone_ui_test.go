package main

import (
	"strings"
	"testing"
)

// Bench integration-9b note: the LAN reset modal "has no way of knowing it succeeded so it just
// stays". The knob's yes answers `resetting` and the orb restarts into its setup hotspot, which
// leaves this LAN; the panel now watches for that, ends with the result in words and Close in
// place of Cancel, and says so too when the orb still answers after the budget.
func TestTheLANResetModalEndsInWords(t *testing.T) {
	tabs := readWebFile(t, "tabs.js")
	watch := webFn(t, tabs, "function rtWatch(gen, state, btn)")
	r := strings.Index(watch, `if (st === "resetting") {`)
	if r < 0 || !strings.Contains(watch[r:r+400], "rtGone(gen, state, Date.now())") {
		t.Fatal("a confirmed reset does not go on to watch the orb leave")
	}
	gone := webFn(t, tabs, "function rtGone(gen, state, since)")
	for _, want := range []string{
		"/api/v1/status", "if (gen !== rtGen) return;", // a dismissed panel stops watching
		"Done: the orb erased its settings", `$("#rt-cancel").textContent = "Close"`,
		"RT_GONE_MS", "still answers on this network",
	} {
		if !strings.Contains(gone, want) {
			t.Errorf("rtGone lacks %q", want)
		}
	}
	if strings.Count(gone, `$("#rt-cancel").textContent = "Close"`) != 2 {
		t.Error("both of rtGone's endings must hand the panel a Close")
	}
	if !strings.Contains(tabs, `$("#rt-cancel").textContent = "Cancel";`) {
		t.Error("reopening the reset panel after a settled reset still reads Close")
	}
}
