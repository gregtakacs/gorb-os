package main

import (
	"strings"
	"testing"
)

// Bench v1.9.16c (M3): Bronze ran v1.9.16+11cfd01, the hub carried v1.9.16+c7e2df0, and the
// tile stayed plain with "Up to date: this hub carries the same release". The comparison
// read the release only, so a newer build of one release was never offered. A different
// build stamp of the same release is an update to offer (amber, flagged as a rebuild so the
// page can say the orb asks for its knob); the identical stamp and an older release never are.
func TestAnnotateUpdateOffersAnotherBuildOfTheSameRelease(t *testing.T) {
	s := newHub()
	s.adoptFirmware(stampedBundle(t, "v1.9.16+c7e2df0"))
	cases := []struct {
		fw               string
		update, rebuild  bool
		why              string
	}{
		{"v1.9.16+11cfd01", true, true, "another build of the release the hub carries"},
		{"v1.9.16+c7e2df0-dirty", true, true, "a dirty build of the same commit is another build"},
		{"v1.9.16+c7e2df0", false, false, "the exact stamp the hub carries"},
		{"v1.9.15+aaaaaaa", true, false, "an older release takes the plain upgrade"},
		{"v1.9.17+bbbbbbb", false, false, "a newer release on the orb is never offered the older one"},
	}
	for _, c := range cases {
		rows := []orbRow{{FW: c.fw}}
		s.annotateUpdate(rows)
		if rows[0].Update != c.update || rows[0].Rebuild != c.rebuild {
			t.Errorf("%s (%s): update=%v rebuild=%v, want update=%v rebuild=%v",
				c.fw, c.why, rows[0].Update, rows[0].Rebuild, c.update, c.rebuild)
		}
	}
}

// The page half of M3: the Firmware face's verdict compares whole stamps, so "Up to date"
// is said only for the identical build, and the flash dialog of a rebuild says the knob
// press once, up front, instead of waiting for the hub's refusal to say it.
func TestFirmwareFaceComparesWholeStamps(t *testing.T) {
	app := readWebFileRaw(t, "app.js")
	due := webFn(t, app, "function fwUpdateDue")
	if strings.Contains(due, "fwRelease") {
		t.Error("fwUpdateDue still compares releases, so a newer build of one release reads as up to date")
	}
	gate := webFn(t, app, "function gateFwButtons")
	if !strings.Contains(gate, "hubFirmware.version === current.fw") && !strings.Contains(gate, "current.fw === hubFirmware.version") {
		t.Error("gateFwButtons does not say Up to date on the identical stamp alone")
	}
	open := webFn(t, app, "function openFlashModal")
	if !strings.Contains(open, "current.row.rebuild") || !strings.Contains(open, "hub.flash.rebuild-asks-the-knob") {
		t.Error("the flash dialog of a same-release rebuild does not say the knob press up front")
	}
}
