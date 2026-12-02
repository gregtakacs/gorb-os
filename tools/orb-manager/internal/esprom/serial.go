package esprom

import (
	"errors"
	"fmt"
	"runtime"
	"syscall"
	"time"

	"go.bug.st/serial"
)

// Port is an open serial connection to the orb's native USB-Serial-JTAG
// CDC-ACM endpoint. It satisfies ReadWriter (for Device) and LineCtl (for the
// reset sequences). Baud is nominal only: over CDC-ACM the host link is
// full-speed USB and the ESP ROM ignores it.
type Port struct {
	p    serial.Port
	name string
}

// OpenPort opens name (e.g. /dev/ttyACM1 or a /dev/serial/by-id path) at the
// ROM's 115200 8N1 and arms a short read timeout so Device's deadline loop
// still observes its own bounds while a ROM erase blocks silently.
func OpenPort(name string) (*Port, error) {
	p, err := serial.Open(name, portMode())
	if err != nil {
		return nil, fmt.Errorf("esprom: open %s: %w", name, err)
	}
	if err := p.SetReadTimeout(500 * time.Millisecond); err != nil {
		p.Close()
		return nil, fmt.Errorf("esprom: read timeout: %w", err)
	}
	return &Port{p: p, name: name}, nil
}

// portMode is the line every open asks for.
//
// go.bug.st/serial raises BOTH lines on open when InitialStatusBits is nil, and on
// Windows it does that through the DCB, which usbser.sys turns into control-line
// changes the ESP32-S3's USB-Serial-JTAG reads as a reset (RTS up while DTR is
// still down is its EN pulse). v1.9.16 bench round 2 (R3 over USB): every press of
// "Change network over USB" rebooted the orb, and the try's state poll (one open
// every 2 s) held it in a boot loop until Orb Manager let go of COM4. An open must
// never reset a board: a reset is something only EnterDownloadMode and HardReset
// do, on purpose. Callers that read the console assert DTR themselves afterwards
// (DTR up with RTS down is the console's "terminal ready", not a reset).
func portMode() *serial.Mode {
	return &serial.Mode{
		BaudRate:          romBaud,
		DataBits:          8,
		Parity:            serial.NoParity,
		StopBits:          serial.OneStopBit,
		InitialStatusBits: openBits(runtime.GOOS),
	}
}

// openBits is the line state an open sets, by OS. Windows: both released, in the one
// DCB write the open makes. Elsewhere nil, which leaves the lines to the kernel: Linux
// and macOS raise DTR and RTS together in one control request at open (the bench's
// WSL lead never reset on it), and a non-nil value there costs a TIOCMGET that a tty
// without modem lines (a pty, some adapters) refuses, failing the open itself.
func openBits(goos string) *serial.ModemOutputBits {
	if goos == "windows" {
		return &serial.ModemOutputBits{DTR: false, RTS: false}
	}
	return nil
}

func (pt *Port) Read(b []byte) (int, error) { return pt.p.Read(b) }

// Write sends all of b. The serial library hands the buffer to one write(2) and
// returns its count, and a blocking write to a macOS tty can come back short — a
// signal (Go's runtime preempts with SIGURG) or the tty's output limit ends it part
// way — leaving a flash packet's tail unsent and the ROM waiting for it until the
// hub gives up with "no response from target" (a Mac flash, 2026-11-07, three
// images in). So the rest is sent, and an interrupted call is simply made again.
func (pt *Port) Write(b []byte) (int, error) {
	sent := 0
	for sent < len(b) {
		n, err := pt.p.Write(b[sent:])
		if n > 0 {
			sent += n
		}
		if err != nil {
			if errors.Is(err, syscall.EINTR) || errors.Is(err, syscall.EAGAIN) {
				continue
			}
			return sent, err
		}
		if n == 0 {
			time.Sleep(time.Millisecond) // a full output queue: let it drain
		}
	}
	return sent, nil
}

func (pt *Port) Close() error { return pt.p.Close() }

func (pt *Port) SetDTR(on bool) error { return pt.p.SetDTR(on) }
func (pt *Port) SetRTS(on bool) error { return pt.p.SetRTS(on) }

// Name returns the path the port was opened as, for logs and UI.
func (pt *Port) Name() string { return pt.name }

// ListPorts returns the OS serial device paths, sorted, for the UI's picker.
func ListPorts() ([]string, error) {
	return serial.GetPortsList()
}

const romBaud = 115200
