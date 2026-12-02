package esprom

import (
	"os"
	"regexp"
	"runtime"
	"testing"
)

// v1.9.16 bench round 2 (R3 over USB): opening the orb's port must never reset it.
// go.bug.st/serial raises DTR and RTS when InitialStatusBits is nil, which on Windows
// reset the S3 at every open: each "Change network over USB" press rebooted the orb
// and the try's 2 s state poll boot-looped it. These pin the released lines.
func TestPortModeReleasesBothLines(t *testing.T) {
	w := openBits("windows")
	if w == nil {
		t.Fatal("on Windows the open leaves InitialStatusBits nil: go.bug.st/serial then raises DTR and RTS (a reset)")
	}
	if w.RTS {
		t.Error("on Windows the open raises RTS: RTS up is the USB-Serial-JTAG reset line")
	}
	if w.DTR {
		t.Error("on Windows the open raises DTR: a caller asserts DTR itself once the port is open")
	}
	for _, goos := range []string{"linux", "darwin"} {
		if openBits(goos) != nil {
			t.Errorf("%s: the open sets modem bits, which a tty without modem lines refuses (TIOCMGET)", goos)
		}
	}
	m := portMode()
	if m.BaudRate != romBaud || m.DataBits != 8 {
		t.Errorf("portMode framing changed: %d baud, %d bits", m.BaudRate, m.DataBits)
	}
	if (m.InitialStatusBits == nil) != (openBits(runtime.GOOS) == nil) {
		t.Error("portMode does not use openBits for this OS")
	}
}

// Every open goes through portMode: a second serial.Open with its own Mode would bring
// the reset back for whatever path used it.
func TestEveryOpenUsesPortMode(t *testing.T) {
	src, err := os.ReadFile("serial.go")
	if err != nil {
		t.Fatal(err)
	}
	all := regexp.MustCompile(`\bserial\.Open\(`).FindAllIndex(src, -1)
	good := regexp.MustCompile(`\bserial\.Open\(name, portMode\(\)\)`).FindAllIndex(src, -1)
	if len(all) != 1 || len(good) != 1 {
		t.Fatalf("serial.go opens a port other than with portMode(): %d opens, %d through portMode", len(all), len(good))
	}
	entries, err := os.ReadDir(".")
	if err != nil {
		t.Fatal(err)
	}
	for _, e := range entries {
		n := e.Name()
		if n == "serial.go" || len(n) < 3 || n[len(n)-3:] != ".go" {
			continue
		}
		b, _ := os.ReadFile(n)
		if regexp.MustCompile(`\bserial\.Open\(`).Match(b) {
			t.Errorf("%s calls serial.Open directly; use OpenPort", n)
		}
	}
}
