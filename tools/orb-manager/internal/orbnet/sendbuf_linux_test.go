//go:build linux

package orbnet

import (
	"context"
	"net"
	"syscall"
	"testing"
)

// sndbuf reads SO_SNDBUF off a dialled connection, unwrapping the lane's wrapper.
func sndbuf(t *testing.T, c net.Conn) int {
	t.Helper()
	if lc, ok := c.(*laneConn); ok {
		c = lc.Conn
	}
	tc, ok := c.(*net.TCPConn)
	if !ok {
		t.Fatalf("dialled %T, not a TCP connection", c)
	}
	raw, err := tc.SyscallConn()
	if err != nil {
		t.Fatal(err)
	}
	var n int
	var gerr error
	if err := raw.Control(func(fd uintptr) { n, gerr = syscall.GetsockoptInt(int(fd), syscall.SOL_SOCKET, syscall.SO_SNDBUF) }); err != nil {
		t.Fatal(err)
	}
	if gerr != nil {
		t.Fatal(gerr)
	}
	return n
}

// Bench v1.9.16c (M2): the OTA's byte counter is only the orb's progress when the
// socket cannot swallow the image. An upload dial asks for UploadSendBuffer (Linux
// reports twice the asked size and stops auto-tuning it); a plain dial keeps the
// system's own buffer. Both the gated and the bare dialer honour it.
func TestUploadDialSizesTheSendBuffer(t *testing.T) {
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			defer c.Close()
		}
	}()
	for _, lane := range []Lane{nil, NewDialGate()} {
		dial := gatedDialer(lane, ClassBulk)
		up, err := dial(withSendBuffer(context.Background(), UploadSendBuffer), "tcp", ln.Addr().String())
		if err != nil {
			t.Fatal(err)
		}
		if got := sndbuf(t, up); got != 2*UploadSendBuffer {
			t.Errorf("lane %T: an upload dial has SO_SNDBUF %d, want %d", lane, got, 2*UploadSendBuffer)
		}
		up.Close()
		plain, err := dial(context.Background(), "tcp", ln.Addr().String())
		if err != nil {
			t.Fatal(err)
		}
		if got := sndbuf(t, plain); got == 2*UploadSendBuffer {
			t.Errorf("lane %T: a plain dial was sized like an upload (%d)", lane, got)
		}
		plain.Close()
	}
}
