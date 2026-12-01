package main

// orbcmd_wifi_test.go — the two serial verbs wm-6 gave the wired door (wm-design
// §4.1, §6). The verb table is the wire contract with the orb's console; the
// result frame's "try" field is what lets the Wi-Fi panel read a TRY-STATE from
// a streamed command the same way it reads one from a captured console line.
// The end-to-end pair here speaks to a python pty playing the board: the line
// that leaves the hub must be the byte-for-byte PROV line the firmware parses,
// and the state the board prints must arrive in the result frame.

import (
	"encoding/hex"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestSerialCmdTryIsProvsLine(t *testing.T) {
	line, ack, err := serialCmd(orbCmdRequest{Command: "try", SSID: "TestNet", Pass: "secretpass"})
	if err != nil {
		t.Fatal(err)
	}
	if ack != "PROV-ACK,PROV-NAK" {
		t.Errorf("try awaits %q, want both verdicts: a board mid-try answers PROV-NAK trying", ack)
	}
	want := "PROV " + hex.EncodeToString([]byte("TestNet")) + " " + hex.EncodeToString([]byte("secretpass"))
	if strings.TrimSpace(line) != want {
		t.Errorf("try built %q, want the byte-for-byte prov line %q", line, want)
	}
	// The empty password is legal: an open network has nothing else to carry.
	line, _, err = serialCmd(orbCmdRequest{Command: "try", SSID: "Open", Pass: ""})
	if err != nil || !strings.HasPrefix(line, "PROV ") {
		t.Errorf("try with an empty password: %q %v", line, err)
	}
	// And the ssid guard is prov's, kept identical on purpose.
	if _, _, err := serialCmd(orbCmdRequest{Command: "try"}); err == nil {
		t.Error("try built a line with no ssid")
	}
	if _, _, err := serialCmd(orbCmdRequest{Command: "try", SSID: "  "}); err == nil {
		t.Error("try built a line with a blank ssid")
	}
}

func TestSerialCmdTrystateAsksAndOnlyAwaitsTheStateLine(t *testing.T) {
	line, ack, err := serialCmd(orbCmdRequest{Command: "trystate"})
	if err != nil {
		t.Fatal(err)
	}
	if strings.TrimSpace(line) != "TRY" {
		t.Errorf("trystate built %q, want a bare TRY", line)
	}
	if ack != "TRY-STATE" {
		t.Errorf("trystate awaits %q, want TRY-STATE", ack)
	}
	if got := strings.Split(ack, ","); len(got) != 1 || got[0] != "TRY-STATE" {
		t.Errorf("the ack must split to the one token RunCommand matches: %q", got)
	}
}

func TestTryStateFromReadsTheOneLine(t *testing.T) {
	cases := []struct {
		line string
		ok   bool
	}{
		{`TRY-STATE {"state":"joined","ssid":"x","ip":"192.0.2.9"}`, true},
		{`I1234 (567) app_trace: chatter`, false},
		{`{"ack":"PROV-ACK"}`, false},
		{`TRY-STATE not json`, false},
		{`TRY-STATE`, false},
		{``, false},
		// The console interleaves: a banner line carrying the state behind it is
		// still the state line, and it is the only line the frame reads.
		{`rebooting TRY-STATE {"state":"back","why":"NO_LEASE"}`, true},
	}
	for _, tc := range cases {
		got, ok := tryStateFrom(tc.line)
		if ok != tc.ok {
			t.Errorf("tryStateFrom(%q) = %v, %v", tc.line, got, ok)
			continue
		}
		if ok && got == nil {
			t.Errorf("tryStateFrom(%q) said yes and carried nothing", tc.line)
		}
	}
}

// orbConsolePy is a python3 script playing an orb's console on a pty: it answers
// a TRY with a joined state and a PROV with an ack, and prints the slave's path
// on its first line so the test can hand it to the hub as a port.
const orbConsolePy = `
import os, pty, sys, time
m, s = pty.openpty()
print(os.ttyname(s), flush=True)
buf = b""
end = time.time() + 20
while time.time() < end:
    os.set_blocking(m, False)
    try:
        d = os.read(m, 256)
    except BlockingIOError:
        time.sleep(0.05)
        continue
    except OSError:
        break
    if d == b"":
        time.sleep(0.05)
        continue
    buf += d
    while b"\n" in buf:
        line, buf = buf.split(b"\n", 1)
        t = line.decode(errors="replace").strip()
        if t.startswith("TRY"):
            os.write(m, b'TRY-STATE {"state":"joined","ssid":"TestNet","ip":"192.0.2.9"}\r\n')
        elif t.startswith("PROV "):
            os.write(m, b'PROV-ACK\r\n')
        elif t.startswith("PING"):
            os.write(m, b'ORB-PING state=1\n')
`

// TestOrbCmdTryEndToEndDrivesAPtyBoard runs handleOrbCmd over the pty board for
// both new verbs and reads the streamed frames: the try's ack, and the trystate
// answer landing in the result frame's "try" field, decoded as JSON.
func TestOrbCmdTryEndToEndDrivesAPtyBoard(t *testing.T) {
	py, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("python3 is not installed")
	}
	dir := t.TempDir()
	file := filepath.Join(dir, "orb_console.py")
	if err := os.WriteFile(file, []byte(orbConsolePy), 0o600); err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(py, "-u", file)
	cmd.Env = []string{}
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_ = cmd.Process.Kill()
		_, _ = cmd.Process.Wait()
	})
	port := readFirstLine(t, stdout)
	if !strings.HasPrefix(port, "/dev/") {
		t.Fatalf("the board announced port %q", port)
	}
	s := newHub()

	send := func(body string) []map[string]any {
		req := httptest.NewRequest(http.MethodPost, "/api/orb/cmd", strings.NewReader(body))
		rec := httptest.NewRecorder()
		s.handleOrbCmd(rec, req)
		var frames []map[string]any
		for _, line := range strings.Split(rec.Body.String(), "\n") {
			if strings.TrimSpace(line) == "" {
				continue
			}
			var f map[string]any
			if err := json.Unmarshal([]byte(line), &f); err != nil {
				t.Fatalf("frame %q: %v", line, err)
			}
			frames = append(frames, f)
		}
		return frames
	}

	// The try: the PROV line goes out, the board acks, the frame says ack.
	frames := send(`{"port":"` + port + `","command":"try","ssid":"TestNet","pass":"secretpass"}`)
	res := resultFrame(t, frames)
	if res["ack"] != true {
		t.Errorf("the board's PROV-ACK did not reach the frame: %v", frames)
	}
	// The trystate: the bare TRY goes out, the board prints its state, and the
	// state arrives decoded under "try".
	frames = send(`{"port":"` + port + `","command":"trystate"}`)
	res = resultFrame(t, frames)
	try, ok := res["try"].(map[string]any)
	if !ok {
		t.Fatalf("the result frame carries no decoded try: %v", res)
	}
	if try["state"] != "joined" || try["ip"] != "192.0.2.9" {
		t.Errorf("the board said joined at 192.0.2.9, the frame says %v", try)
	}
}

func readFirstLine(t *testing.T, r interface{ Read([]byte) (int, error) }) string {
	t.Helper()
	buf := make([]byte, 0, 64)
	one := make([]byte, 1)
	deadline := time.Now().Add(10 * time.Second)
	for time.Now().Before(deadline) {
		n, err := r.Read(one)
		if err != nil {
			t.Fatalf("the board never spoke: %v", err)
		}
		if n == 1 {
			if one[0] == '\n' {
				break
			}
			buf = append(buf, one[0])
		}
	}
	return string(buf)
}

func resultFrame(t *testing.T, frames []map[string]any) map[string]any {
	t.Helper()
	for _, f := range frames {
		if e, _ := f["error"].(string); e != "" {
			t.Fatalf("the door streamed an error: %v", f)
		}
		if r, ok := f["result"].(map[string]any); ok {
			return r
		}
	}
	t.Fatalf("no result frame among %v", frames)
	return nil
}
