package main

// Bench v1.9.16d (M2): the firmware bar sat at 0% for the whole 76 s Wi-Fi upload and then
// jumped to 100%. The page now reads the update POST as a stream: the hub answers progress
// lines as the orb takes the bytes, and the reply a plain POST gives as the last line. This
// drives the real door against an orbfake that reads its OTA body slowly, through a socket
// with a small receive buffer, as an orb's Wi-Fi intake is.

import (
	"bufio"
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
)

// slowBody hands its reader at most 4 KB per call, a little late each time.
type slowBody struct{ r io.ReadCloser }

func (b slowBody) Read(p []byte) (int, error) {
	time.Sleep(time.Millisecond)
	if len(p) > 4<<10 {
		p = p[:4<<10]
	}
	return b.r.Read(p)
}
func (b slowBody) Close() error { return b.r.Close() }

// smallReadBuf is a listener whose connections take little into the kernel at a time.
type smallReadBuf struct{ net.Listener }

func (l smallReadBuf) Accept() (net.Conn, error) {
	c, err := l.Listener.Accept()
	if tc, ok := c.(*net.TCPConn); ok && err == nil {
		_ = tc.SetReadBuffer(8 << 10)
	}
	return c, err
}

func TestWifiUpdateStreamsTheBytesTheOrbTook(t *testing.T) {
	was := updStreamEvery
	updStreamEvery = 15 * time.Millisecond
	t.Cleanup(func() { updStreamEvery = was })

	s := newHub()
	s.adoptFirmware(stampedBundleSized(t, "v1.0.13+aaaaaaa", 3<<20))
	o := orbfake.New()
	o.SetAddress("44bd8d782618", "127.0.0.1")
	o.SetFirmware("v1.0.0+aaaaaaa")
	o.SetOTANextFW("v1.0.13+aaaaaaa")
	srv := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/api/v1/ota" {
			r.Body = slowBody{r.Body}
		}
		o.ServeHTTP(w, r)
	}))
	srv.Listener = smallReadBuf{srv.Listener}
	srv.Start()
	t.Cleanup(srv.Close)
	_, port, _ := strings.Cut(strings.TrimPrefix(srv.URL, "http://"), ":")
	s.orb.DevicePort, s.device.DevicePort, s.ota.DevicePort = port, port, port
	ip := "127.0.0.1"
	s.grants.learnAs(ip, "44:bd:8d:78:26:18")

	req := httptest.NewRequest(http.MethodPost, "/api/orb/update", strings.NewReader(fmt.Sprintf(`{"ip":%q}`, ip)))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", "application/x-ndjson")
	rec := httptest.NewRecorder()
	s.handleOrbUpdate(rec, req)

	if ct := rec.Header().Get("Content-Type"); !strings.Contains(ct, "application/x-ndjson") {
		t.Fatalf("the streamed update answered %q", ct)
	}
	var pcts []int
	var final map[string]any
	var status float64
	sc := bufio.NewScanner(bytes.NewReader(rec.Body.Bytes()))
	sc.Buffer(make([]byte, 64<<10), 1<<20)
	for sc.Scan() {
		var ev map[string]any
		if err := json.Unmarshal(sc.Bytes(), &ev); err != nil {
			t.Fatalf("a line that is not JSON: %q", sc.Text())
		}
		if p, ok := ev["progress"].(map[string]any); ok {
			if p["phase"] == "uploading" {
				pcts = append(pcts, int(p["pct"].(float64)))
			}
			continue
		}
		final, _ = ev["final"].(map[string]any)
		status, _ = ev["status"].(float64)
	}
	if status != 200 || final == nil || final["ok"] != true {
		t.Fatalf("the last line is status %v final %v; want the plain POST's 200 ok", status, final)
	}
	mid := map[int]bool{}
	for i, p := range pcts {
		if i > 0 && p < pcts[i-1] {
			t.Errorf("the bar went back: %v", pcts)
		}
		if p > 0 && p < 100 {
			mid[p] = true
		}
	}
	if len(mid) < 3 {
		t.Errorf("the upload reported %d figures between 0 and 100 (%v); the bar must rise with the bytes", len(mid), pcts)
	}
	// The plain POST is unchanged for any caller that did not ask for the stream.
	o.SetFirmware("v1.0.0+aaaaaaa")
	code, env := postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q}`, ip))
	if code != http.StatusOK || env["ok"] != true {
		t.Errorf("the plain update answered %d %v", code, env)
	}
}

// The page asks for the stream, reads its lines, and no longer polls beside the POST.
func TestFlashDialogReadsTheUpdateStream(t *testing.T) {
	app := readWebFileRaw(t, "app.js")
	fn := webFn(t, app, "async function wifiUpdate()")
	for _, want := range []string{`Accept: "application/x-ndjson"`, `await ffReadUpdate(r)`} {
		if !strings.Contains(fn, want) {
			t.Errorf("wifiUpdate lost %s", want)
		}
	}
	rd := webFn(t, app, "async function ffReadUpdate(r)")
	if !strings.Contains(rd, "ffShowProgress(ev.progress)") {
		t.Error("ffReadUpdate does not paint the progress lines")
	}
	if strings.Contains(app, "document.hidden) return;                    // a background tab") {
		t.Error("the bar still skips its figures while the tab is in the background")
	}
}

// Bench v1.9.16e (M2): no percent bar for the Wi-Fi update. The page sweeps an indeterminate
// bar and reads only the phase of the stream's lines, never its figures.
func TestWifiUpdateBarSweepsAndShowsNoFigure(t *testing.T) {
	b, err := os.ReadFile("web/app.js")
	if err != nil {
		t.Fatal(err)
	}
	src := string(b)
	i := strings.Index(src, "function ffWatchStart()")
	j := strings.Index(src, "async function ffReadUpdate")
	if i < 0 || j < i {
		t.Fatal("ffWatchStart / ffReadUpdate not found")
	}
	seg := src[i:j]
	if !strings.Contains(seg, `classList.add("sweep")`) {
		t.Error("the update bar does not sweep")
	}
	for _, bad := range []string{".style.width", "p.pct", "p.sent", "p.total"} {
		if strings.Contains(seg, bad) {
			t.Errorf("the update bar still reads a figure: %s", bad)
		}
	}
	if !strings.Contains(seg, "waiting-for-the-knob-press") {
		t.Error("the knob wait is not said")
	}
}
