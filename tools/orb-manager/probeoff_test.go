package main

// -probe-cables=false, held to what its help text and the README promise: the hub opens
// no serial lead on its own. The 2026-11-19 bench (finding F5) started a hub with the
// flag off and -only-orb naming Bronze, clicked nothing, and the hub still PINGed
// Bronze's lead eight seconds in ("cable proof /dev/ttyACM1: esprom: cancelled by the
// operator"). On USB-Serial-JTAG that open is a DTR/RTS edge, and Bronze was left in ROM
// download mode. The launch sweep was the only thing the flag switched off; the watcher
// tick still ran the PING and the paid bootloader probe, and the post-update re-read and
// the silence escalation never asked.
//
// The serial layer here is the hub's own seams, each one a lead opened for real in a
// release: prover.ping (cableConsolePing: open, DTR, PING, HardReset), probeOrb
// (esprom.ProbeOrb: open, DTR/RTS into the ROM, reset) and pairCable (pairOverCable:
// open, PAIR). serialRig counts every call and the port it named, so "zero calls" is
// "zero opens and zero line changes", and the bench is a fake sweep the test re-seats
// boards on. Nothing here opens a device.

import (
	"context"
	"encoding/hex"
	"errors"
	"net/http/httptest"
	"path/filepath"
	"sync"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/esprom"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfleet"
)

const (
	handsOffGoldPort  = "/dev/ttyACM0"
	handsOffFreshPort = "/dev/ttyACM1"
	handsOffFreshMAC  = "44bd8d608088" // Bronze, the F5 board
	handsOffIdle      = 400 * time.Millisecond
)

// serialRig is every door the hub opens a lead through, faked and counted.
type serialRig struct {
	mu    sync.Mutex
	pings []string
	probe []string
	pairs []string
	// probeMAC answers the paid probe per port; a port missing from it reaches no chip.
	probeMAC map[string]string
}

func (r *serialRig) ping(_ context.Context, port string) (cableVerdict, error) {
	r.mu.Lock()
	r.pings = append(r.pings, port)
	r.mu.Unlock()
	return cableVerdict{ack: true, sent: true, state: "b", fw: "v1.8.5+6687c47"}, nil
}

func (r *serialRig) probeOrb(_ context.Context, port string) (esprom.OrbInfo, error) {
	r.mu.Lock()
	r.probe = append(r.probe, port)
	mac := r.probeMAC[port]
	r.mu.Unlock()
	if mac == "" {
		return esprom.OrbInfo{Port: port}, errors.New("esprom: no answer")
	}
	return esprom.OrbInfo{Port: port, MAC: mac, IsOrb: true, Project: "gorb-os",
		Version: "v1.8.5", State: "b"}, nil
}

func (r *serialRig) pair(_ context.Context, port, _ string) (string, string, string, error) {
	r.mu.Lock()
	r.pairs = append(r.pairs, port)
	r.mu.Unlock()
	return "0de2c0ffee15b00c", hex.EncodeToString(make([]byte, 32)), "", nil
}

// touches is how many times any door opened port.
func (r *serialRig) touches(port string) int {
	n := 0
	for _, p := range r.touched() {
		if p == port {
			n++
		}
	}
	return n
}

// touched is every port any door opened, in call order.
func (r *serialRig) touched() []string {
	r.mu.Lock()
	defer r.mu.Unlock()
	out := append([]string(nil), r.pings...)
	out = append(out, r.probe...)
	return append(out, r.pairs...)
}

func (r *serialRig) count(which *[]string, port string) int {
	r.mu.Lock()
	defer r.mu.Unlock()
	n := 0
	for _, p := range *which {
		if p == port {
			n++
		}
	}
	return n
}

// handsOffHub is a hub wired the way main wires one — the sweep behind scopedSweep and
// enableCables, every serial seam pointed at the rig — on a bench of two orbs: Gold, an
// onboarded board the address book knows by address, and Bronze, fresh off a flash with
// no row and no Wi-Fi. Gold is the target of the silence and the re-read, Bronze of the
// free PING, and both are owed the paid probe, so a hub that may touch a lead on its own
// has a reason to touch each of them.
func handsOffHub(t *testing.T, onlyOrb string) (*Server, *bench, *serialRig) {
	t.Helper()
	s := newHub()
	s.statePath = filepath.Join(t.TempDir(), "state.json")
	s.pairPath = filepath.Join(t.TempDir(), "pairings.json")
	s.fleet = orbfleet.New(orbfleet.Config{})
	s.browse = filled(t)
	s.onlyOrb = onlyOrb
	if _, err := s.fleet.Observe(orbfleet.Observation{
		MAC: macHall, Instance: "orb-782618", IP: goldIP,
		FW: "v1.8.4", State: "ready", Port: 80, At: time.Now(),
	}); err != nil {
		t.Fatalf("seed Gold: %v", err)
	}
	if _, _, err := s.fleet.NoteDeviceName(macHall, "Gold"); err != nil {
		t.Fatalf("name Gold: %v", err)
	}
	rig := &serialRig{probeMAC: map[string]string{
		handsOffGoldPort: "44:bd:8d:78:26:18", handsOffFreshPort: "44:bd:8d:60:80:88"}}
	s.prover.ping = rig.ping
	s.probeOrb = rig.probeOrb
	s.pairCable = rig.pair
	s.rereadPause = time.Millisecond

	b := &bench{}
	b.set(handsOffBench())
	s.enableCables(s.scopedSweep(b.list), s.wakeOrbs)
	s.cables.mu.Lock()
	s.cables.ttl = 0
	s.cables.mu.Unlock()
	return s, b, rig
}

func handsOffBench() []cableSighting {
	return []cableSighting{
		{port: handsOffGoldPort, isOrb: true, espressif: true, mac: macHall},
		{port: handsOffFreshPort, isOrb: true, espressif: true, mac: handsOffFreshMAC},
	}
}

// runLoops starts the hub's cable loops as main does, on a shrunk tick, and stops them
// with the test.
func runLoops(t *testing.T, s *Server, probe bool) {
	t.Helper()
	saved := cableSweepTTL
	cableSweepTTL = 20 * time.Millisecond
	ctx, cancel := context.WithCancel(context.Background())
	s.startCableLoops(ctx, probe)
	t.Cleanup(func() {
		cancel()
		// The loops read the tick once, at start; give a stopping one its exit before
		// the next test reads the variable.
		time.Sleep(50 * time.Millisecond)
		cableSweepTTL = saved
	})
}

// waitFor polls cond for up to two seconds.
func waitFor(t *testing.T, what string, cond func() bool) {
	t.Helper()
	deadline := time.Now().Add(2 * time.Second)
	for !cond() {
		if time.Now().After(deadline) {
			t.Fatalf("timed out waiting for %s", what)
		}
		time.Sleep(10 * time.Millisecond)
	}
}

// The F5 bench, in a test: start, a re-plug, a board going quiet, an update, and many
// ticks of the watcher in between, with the flag off. Not one lead is opened, nobody is
// paired, and the cables are still drawn — the sweep reads sysfs, not the chip.
func TestProbeCablesOffOpensNoLeadUnasked(t *testing.T) {
	s, b, rig := handsOffHub(t, "")
	runLoops(t, s, false)
	time.Sleep(handsOffIdle) // launch, the first free read, and a score of ticks

	// Hotplug: both boards out, past the sweep's notice, and back in. A re-plug is the
	// strongest "ask again" the flag-on hub knows.
	b.unplugged()
	time.Sleep(100 * time.Millisecond)
	b.set(handsOffBench())
	time.Sleep(100 * time.Millisecond)

	// The background doors that do not ride the tick: the liveness sweeper's silence on
	// a wired board, and the serial re-read a Wi-Fi update earns.
	s.noteWiredSilence(goldIP)
	s.rereadCableAfterUpdate(macHall)
	s.rereadCableAfterUpdate(handsOffFreshMAC)
	time.Sleep(handsOffIdle)

	if got := rig.touched(); len(got) != 0 {
		t.Fatalf("-probe-cables=false still opened %d lead(s) unasked: %v (pings+probes+pairs)", len(got), got)
	}
	s.pairMu.Lock()
	s.loadPairings()
	paired := len(s.pairOrbs)
	s.pairMu.Unlock()
	if paired != 0 {
		t.Errorf("a hub nobody pressed holds %d pairing(s)", paired)
	}
	if ops := s.ops.running(); len(ops) != 0 {
		t.Errorf("a hub with the flag off claimed a lead: %+v", ops)
	}
	seen, cerr := s.cables.refresh(time.Now())
	if cerr != "" || len(seen) != 2 {
		t.Errorf("the sysfs sweep stopped with the probes: %d sighting(s), %q", len(seen), cerr)
	}
}

// The flag is about unattended opens, not about the operator. A cable pairing pressed on
// the card still goes down the wire with the flag off.
func TestProbeCablesOffStillPairsOnAPress(t *testing.T) {
	s, _, rig := handsOffHub(t, "")
	runLoops(t, s, false)
	w := httptest.NewRecorder()
	s.pairCableDoor(w, "", handsOffFreshPort)
	if w.Code != 200 {
		t.Fatalf("a pressed cable pairing answered %d %s", w.Code, w.Body.String())
	}
	if n := rig.count(&rig.pairs, handsOffFreshPort); n != 1 {
		t.Fatalf("the pressed pairing reached the lead %d times", n)
	}
	if got := rig.touched(); len(got) != 1 {
		t.Errorf("the press opened more than its own lead: %v", got)
	}
}

// With the flag on (every double-click, every release) the same start still asks the
// bench, unchanged: the paid probe reaches Gold, Bronze is asked by the PING or the
// probe, a silence buys Gold its reset, and an update buys its re-read.
func TestProbeCablesOnStillAsksTheBench(t *testing.T) {
	s, _, rig := handsOffHub(t, "")
	runLoops(t, s, true)
	// Asked, and finished: the probe re-arms its courtesy window as it lets go of the
	// lead, so the silence below must come after that, as a real one would.
	waitFor(t, "the launch probe of Gold", func() bool {
		_, busy := s.ops.busy(handsOffGoldPort)
		return rig.count(&rig.probe, handsOffGoldPort) >= 1 && !busy
	})
	// Bronze is asked by whichever door reaches it first: the PING, or the probe, whose
	// orb answer then makes the PING unnecessary.
	waitFor(t, "a question to Bronze", func() bool { return rig.touches(handsOffFreshPort) >= 1 })

	before := rig.count(&rig.probe, handsOffGoldPort)
	// The probe's own courtesy window excuses the reboot it caused; a silence after the
	// board came back (the dial that would clear it) is a new one.
	s.clearSelfReboot(macHall)
	s.noteWiredSilence(goldIP)
	waitFor(t, "the reset a wired silence buys", func() bool {
		return rig.count(&rig.probe, handsOffGoldPort) > before
	})

	pings := rig.count(&rig.pings, handsOffGoldPort)
	// Paused past the probe's release of the lead, as a real update's boot is.
	s.rereadPause = 100 * time.Millisecond
	s.rereadCableAfterUpdate(macHall)
	if rig.count(&rig.pings, handsOffGoldPort) <= pings {
		t.Error("an update no longer earns its serial re-read with the flag on")
	}
	if len(rig.pairs) != 0 {
		t.Errorf("the loops paired on their own: %v", rig.pairs)
	}
}

// -only-orb names one board, and every automatic door is limited to it: the other
// clone's orb sits on the same bench, owed every question the hub knows, and its lead is
// never opened. A press naming its port is refused before the wire too.
func TestOnlyOrbTouchesNoOtherOrbsLead(t *testing.T) {
	s, b, rig := handsOffHub(t, handsOffFreshMAC)
	runLoops(t, s, true)
	waitFor(t, "a question to the admitted board", func() bool { return rig.touches(handsOffFreshPort) >= 1 })

	b.unplugged()
	time.Sleep(100 * time.Millisecond)
	b.set(handsOffBench())
	s.noteWiredSilence(goldIP)
	s.rereadCableAfterUpdate(macHall)
	time.Sleep(handsOffIdle)

	w := httptest.NewRecorder()
	s.pairCableDoor(w, "", handsOffGoldPort)
	if w.Code == 200 {
		t.Errorf("a cable pairing down another hub's orb answered 200: %s", w.Body.String())
	}

	for _, p := range rig.touched() {
		if p != handsOffFreshPort {
			t.Fatalf("-only-orb %s opened %s, the other orb's lead (all: %v)", handsOffFreshMAC, p, rig.touched())
		}
	}
	if p := s.cables.cablePortFor(macHall, time.Now()); p != "" {
		t.Errorf("the other orb's lead %s is still in this hub's sweep", p)
	}
}
