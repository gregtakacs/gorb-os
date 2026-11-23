package main

// Forgetting an orb is the operator saying "this is not my orb any more", and the
// pairing is part of what the hub kept about it. The Forget button takes this hub's
// own caller off the orb when it can reach it, and drops the row from pairings.json
// whether it can or not; the lonely write, which erases the firmware the secret
// lived in, drops the row without asking. An automatic forget — a paid probe that
// read the chip as running something else — is housekeeping, not the operator's
// decision, and leaves the row for the next pairing to replace.

import (
	"encoding/json"
	"net/http"
	"os"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/esprom"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
)

// pairedForgetHub is a hub on its own config dir that has paired the fake over the
// LAN and holds a fleet row for it, last heard well outside the announce grace so
// the Forget gate opens. It answers the hub, the caller id and the store's path.
func pairedForgetHub(t *testing.T, f *orbfake.Orb) (*Server, string, string) {
	t.Helper()
	ts := pairFake(t, f)
	s := restartHub(t, ts, t.TempDir())
	id := pairOnce(t, s, f)
	if _, err := s.fleet.Observe(obsAt(pairMAC, "127.0.0.1", time.Now().Add(-3*time.Minute))); err != nil {
		t.Fatal(err)
	}
	path := s.pairingsPathFor()
	if !storedPairing(t, path, pairMAC) {
		t.Fatalf("setup: pairings.json at %s holds no row for %s after the press", path, pairMAC)
	}
	return s, id, path
}

// storedPairing reads pairings.json from disk, the way the next launch would.
func storedPairing(t *testing.T, path, mac string) bool {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("reading %s: %v", path, err)
	}
	var f pairingsFile
	if err := json.Unmarshal(raw, &f); err != nil {
		t.Fatalf("pairings.json does not parse: %v", err)
	}
	_, ok := f.Orbs[mac]
	return ok
}

func forgetFromFleet(t *testing.T, s *Server) {
	t.Helper()
	rec := postFleet(t, s, "/api/fleet/forget", map[string]string{"mac": pairMAC},
		map[string]string{"X-Orb-Token": s.token})
	if rec.Code != http.StatusOK {
		t.Fatalf("forget refused: %d %s", rec.Code, rec.Body.String())
	}
}

func TestForgettingAPairedOrbUnpairsIt(t *testing.T) {
	f := orbfake.New()
	s, id, path := pairedForgetHub(t, f)

	forgetFromFleet(t, s)

	for _, c := range f.Paired() {
		if c.ID == id {
			t.Errorf("the orb still lists this hub's caller %s after Forget", id)
		}
	}
	if storedPairing(t, path, pairMAC) {
		t.Error("pairings.json still holds the forgotten orb's row")
	}
	s.pairMu.Lock()
	_, inRAM := s.pairOrbs[pairMAC]
	s.pairMu.Unlock()
	if inRAM {
		t.Error("the hub's in-memory store still holds the forgotten orb's row")
	}
}

func TestForgettingAnUnreachablePairedOrbStillDropsTheRow(t *testing.T) {
	f := orbfake.New()
	ts := pairFake(t, f)
	s := restartHub(t, ts, t.TempDir())
	id := pairOnce(t, s, f)
	if _, err := s.fleet.Observe(obsAt(pairMAC, "127.0.0.1", time.Now().Add(-3*time.Minute))); err != nil {
		t.Fatal(err)
	}
	path := s.pairingsPathFor()
	ts.Close() // the orb is off the network: nothing answers at its address

	start := time.Now()
	forgetFromFleet(t, s)
	if took := time.Since(start); took > 6*time.Second {
		t.Errorf("Forget waited %s on an unreachable orb", took)
	}
	if storedPairing(t, path, pairMAC) {
		t.Error("pairings.json still holds the row of an orb forgotten while unreachable")
	}
	found := false
	for _, c := range f.Paired() {
		found = found || c.ID == id
	}
	if !found {
		t.Error("setup: the unreachable fake lost the caller anyway, so this test proves nothing")
	}
}

// The lonely write erases the firmware the orb's half of the pairing lived in: the
// row goes, and the hub does not dial the board it just blanked.
func TestALonelyWriteDropsThePairing(t *testing.T) {
	f := orbfake.New()
	s, id, path := pairedForgetHub(t, f)

	s.endAsLonely("/dev/ttyUSB9", pairMAC)

	if storedPairing(t, path, pairMAC) {
		t.Error("pairings.json still holds the row of an orb whose firmware was erased")
	}
	found := false
	for _, c := range f.Paired() {
		found = found || c.ID == id
	}
	if !found {
		t.Error("the lonely write dialled the orb to remove a caller; the erase already took it")
	}
}

// A paid probe that reads the chip as running no gorb-os forgets the row by itself.
// That is not the operator's decision and the probe proves nothing about the NVS the
// secret lives in, so the pairing stays for the next press to replace.
func TestAnAutomaticForgetKeepsThePairing(t *testing.T) {
	f := orbfake.New()
	s, id, path := pairedForgetHub(t, f)

	s.endProvenNotOrb(esprom.OrbInfo{ChipAnswered: true, MAC: pairMAC, Port: "/dev/ttyUSB9", Reason: "test"})

	if _, ok := s.fleet.Look(pairMAC); ok {
		t.Fatal("setup: the proven-not-orb path did not forget the fleet row")
	}
	if !storedPairing(t, path, pairMAC) {
		t.Error("an automatic forget burned the stored pairing")
	}
	found := false
	for _, c := range f.Paired() {
		found = found || c.ID == id
	}
	if !found {
		t.Error("an automatic forget took this hub's caller off the orb")
	}
}

// The Forget gate opens on a dead dial more often than on anything else, and the hub
// then already knows the address answers nothing: the button must not spend a second
// dial on it, and the row still goes.
func TestForgettingAnOrbDialledDeadSpendsNoDial(t *testing.T) {
	f := orbfake.New()
	s, id, path := pairedForgetHub(t, f)
	s.live.probe = func(string) (bool, bool) { return false, true }

	forgetFromFleet(t, s)

	if storedPairing(t, path, pairMAC) {
		t.Error("pairings.json still holds the row of an orb forgotten as dead")
	}
	found := false
	for _, c := range f.Paired() {
		found = found || c.ID == id
	}
	if !found {
		t.Error("the hub dialled an address it had just priced dead to remove its caller")
	}
}
