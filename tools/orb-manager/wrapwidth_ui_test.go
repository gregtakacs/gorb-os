//go:build linux || darwin

package main

// Bench v1.9.16c (M1, greg flagged it twice): the Flash firmware dialog's Cancel wrapped
// as "Can / cel" beside the long forced-push button. A button label never breaks inside a
// word at any width: the row wraps, not the word. This drives the real page in headless
// Chromium with every flow's longest words in place (the forced push, the upload's
// progress and its last line, the Wi-Fi move and its result) and measures every visible
// button word by word at 360, 390, 800, 1400 and 1600 px. Each width is an iframe of that
// width inside one window, because headless Chromium will not make a window under 500 px.
//
// ORB_UI_SHOTS=<dir> also writes one screenshot per scenario and width there, for a person
// to look at; the suite itself needs none. It skips without a Chromium.

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"
)

var wrapWidths = []int{360, 390, 800, 1400, 1600}

var wrapScenarios = []string{"flash-ask", "flash-rebuild", "flash-progress", "flash-done", "wifi-moving", "wifi-result"}

// wrapDriver runs inside each framed copy of the page. It stages one scenario with the
// page's own words (W) and markup, then reports every visible button whose words split
// across lines, any button outside the frame, and horizontal scroll.
const wrapDriver = `(function(){
var q = new URLSearchParams(location.search), sc = q.get("__sc");
if (!sc) return;
function sleep(ms){return new Promise(function(r){setTimeout(r,ms)})}
async function main(){
  var rep = {sc: sc, width: window.innerWidth, split: [], outside: [], errors: []};
  try {
    for (var i = 0; i < 200 && typeof W !== "function"; i++) await sleep(25);
    var $ = function(s){return document.querySelector(s)};
    await sleep(600);           // the page's own start-up runs first; the stage goes on top
    if (sc.indexOf("flash") === 0) {
      $("#ff-mask").hidden = false;
      $("#ff-choices").hidden = false;
      $("#ff-none").hidden = true;
      $("#ff-sub").textContent = W("hub.orb.at-ip", {ip: "192.168.2.32"});
      $("#ff-hub-label").textContent = W("hub.flash.this-hub-project", {project: "gorb-os v1.9.16+c7e2df0"});
      $("#ff-note").textContent = W("hub.flash.pushed-to-the-spare-slot-over-wi-fi");
      $("#ff-cancel").textContent = W("hub.page.cancel");
      $("#ff-go").disabled = false;
      if (sc === "flash-ask") {
        $("#ff-go").textContent = W("hub.orb.push-it-anyway");
        $("#ff-state").textContent = W("hub.refuse.pushing-it-needs-a-knob-press", {ip: "192.168.2.32", fw: "v1.9.16+11cfd01", version: "v1.9.16+c7e2df0"});
      } else if (sc === "flash-rebuild") {
        $("#ff-go").textContent = W("hub.flash.update-over-wi-fi");
        $("#ff-state").textContent = W("hub.flash.rebuild-asks-the-knob", {release: "v1.9.16", version: "v1.9.16+c7e2df0"});
      } else if (sc === "flash-progress") {
        $("#ff-go").textContent = W("hub.orb.push-it-anyway"); $("#ff-go").disabled = true;
        $("#ff-cancel").textContent = W("hub.page.close");
        $("#ff-bar").hidden = false; $("#ff-bar > div").style.width = "42%";
        $("#ff-state").textContent = W("hub.orb.sending-sent-of-total-kb-pct", {sent: 1211, total: 2884, pct: 42});
      } else {
        $("#ff-go").textContent = W("hub.flash.update-over-wi-fi"); $("#ff-go").disabled = true;
        $("#ff-cancel").textContent = W("hub.page.close");
        $("#ff-state").textContent = W("hub.orb.now-runs-to", {to: "v1.9.16+c7e2df0"});
      }
    } else {
      // The views by hand: show() writes the hash, and the page's router sends an
      // orb-less page back to the fleet list.
      document.querySelectorAll(".view").forEach(function(v){v.hidden = v.id !== "orb"});
      document.querySelectorAll("#orb .tabpane").forEach(function(p){p.hidden = p.dataset.tab !== "fw"});
      $("#mn-wifi").hidden = false; $("#mn-wifi-loading").hidden = true;
      $("#mn-wifi-change").hidden = sc !== "wifi-result";
      if (sc === "wifi-moving") {
        $("#mn-wifi-routes").hidden = false;
        ["#mn-wifi-netroute", "#mn-wifi-usb", "#mn-wifi-hotspot"].forEach(function(s){$(s).hidden = false});
        $("#mn-wifi-chooser").hidden = false;
        var o = document.createElement("option"); o.textContent = "GTROUTER2-IoT"; $("#mn-wifi-net").appendChild(o);
        $("#mn-wifi-status").textContent = W("hub.wifi.moving", {ssid: "GTROUTER2-IoT"});
      } else {
        $("#mn-wifi-result").hidden = false;
        $("#mn-wifi-result").textContent = W("hub.wifi.moved-not-here", {ssid: "GTROUTER2-IoT", ip: "192.168.2.32"});
      }
    }
    await sleep(150);
    if (sc.indexOf("wifi") === 0 && $("#orb").hidden) rep.errors.push("the orb view did not stay up");
    var buttons = Array.prototype.slice.call(document.querySelectorAll("button")).filter(function(b){
      var r = b.getBoundingClientRect(); return r.width > 0 && r.height > 0 && b.offsetParent !== null;
    });
    rep.buttons = buttons.length;
    buttons.forEach(function(b){
      var r = b.getBoundingClientRect();
      if (r.left < 0 || r.right > window.innerWidth + 0.5) rep.outside.push(b.id + ":" + b.textContent);
      var tn = b.firstChild; if (!tn || tn.nodeType !== 3) return;
      var text = tn.textContent, re = /\S+/g, m;
      while ((m = re.exec(text))) {
        var range = document.createRange(); range.setStart(tn, m.index); range.setEnd(tn, m.index + m[0].length);
        var tops = {}; Array.prototype.forEach.call(range.getClientRects(), function(c){ if (c.width > 0) tops[Math.round(c.top)] = 1; });
        if (Object.keys(tops).length > 1) rep.split.push((b.id || "?") + ": " + m[0]);
      }
    });
    rep.hscroll = document.documentElement.scrollWidth > window.innerWidth;
  } catch (e) { rep.errors.push(String(e && e.stack || e)); }
  window.__wrapDone = true;
  fetch("/__report", {method: "POST", body: JSON.stringify(rep)});
}
main();
})();`

type wrapReport struct {
	Sc      string   `json:"sc"`
	Width   int      `json:"width"`
	Buttons int      `json:"buttons"`
	Split   []string `json:"split"`
	Outside []string `json:"outside"`
	HScroll bool     `json:"hscroll"`
	Errors  []string `json:"errors"`
}

func TestButtonsNeverBreakInsideAWord(t *testing.T) {
	chrome := pageLiveChrome()
	if chrome == "" {
		t.Skip("no Chromium on PATH (set $CHROME): the wrap check needs one")
	}
	s := newHub()
	mux := http.NewServeMux()
	s.routes(mux)
	var mu sync.Mutex
	reports := map[string]wrapReport{}
	front := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/api/orbs/stream":
			// The card's long-lived stream would hold Chromium's virtual clock still (a
			// pending request pauses it) and fill the six connections a host gets. The
			// layout under test needs no orb, so the stream answers empty here.
			w.WriteHeader(http.StatusNoContent)
			return
		case "/":
			rec := httptest.NewRecorder()
			mux.ServeHTTP(rec, r)
			for k, v := range rec.Header() {
				w.Header()[k] = v
			}
			w.WriteHeader(rec.Code)
			_, _ = io.WriteString(w, strings.Replace(rec.Body.String(), "</body>", `<script src="/__drive.js"></script></body>`, 1))
			return
		case "/__drive.js":
			w.Header().Set("Content-Type", "text/javascript")
			_, _ = io.WriteString(w, wrapDriver)
			return
		case "/__frames":
			// One iframe per width for one scenario, side by side.
			sc := r.URL.Query().Get("sc")
			var b strings.Builder
			b.WriteString(`<!doctype html><meta charset="utf-8"><body style="margin:0;display:flex;gap:4px;align-items:flex-start;background:#888">`)
			for _, wd := range wrapWidths {
				if only := r.URL.Query().Get("w"); only != "" && only != fmt.Sprint(wd) {
					continue
				}
				fmt.Fprintf(&b, `<iframe src="/?__sc=%s" style="border:0;flex:none;width:%dpx;height:900px"></iframe>`, sc, wd)
			}
			w.Header().Set("Content-Type", "text/html")
			_, _ = io.WriteString(w, b.String())
			return
		case "/__report":
			raw, _ := io.ReadAll(r.Body)
			var rep wrapReport
			if json.Unmarshal(raw, &rep) == nil {
				mu.Lock()
				reports[fmt.Sprintf("%s@%d", rep.Sc, rep.Width)] = rep
				mu.Unlock()
			}
			return
		}
		mux.ServeHTTP(w, r)
	})
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	s.controlPort = ln.Addr().(*net.TCPAddr).Port
	srv := &http.Server{Handler: front}
	go func() { _ = srv.Serve(ln) }()
	t.Cleanup(func() { _ = srv.Close() })
	base := fmt.Sprintf("http://127.0.0.1:%d", s.controlPort)

	run := func(args ...string) {
		profile := t.TempDir()
		all := append([]string{"--headless=new", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage",
			"--disable-background-networking", "--disable-component-update", "--no-first-run",
			"--disable-extensions", "--mute-audio", "--hide-scrollbars", "--user-data-dir=" + profile}, args...)
		cmd := exec.Command(chrome, all...)
		var out bytes.Buffer
		cmd.Stdout, cmd.Stderr = &out, &out
		cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
		if err := cmd.Start(); err != nil {
			t.Fatalf("starting %s: %v", chrome, err)
		}
		done := make(chan struct{})
		go func() { _ = cmd.Wait(); close(done) }()
		select {
		case <-done:
		case <-time.After(30 * time.Second):
			t.Logf("chromium did not exit in 30 s for %v; stopped it", args[len(args)-1])
			_ = syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL)
			<-done
		}
	}
	for _, sc := range wrapScenarios {
		// --virtual-time-budget lets the page settle and the driver report before exit.
		run("--window-size=1800,950", "--virtual-time-budget=8000", "--dump-dom", base+"/__frames?sc="+sc)
	}
	// The reports land over the loopback while Chromium settles; give stragglers a beat.
	deadline := time.Now().Add(10 * time.Second)
	for time.Now().Before(deadline) {
		mu.Lock()
		n := len(reports)
		mu.Unlock()
		if n >= len(wrapScenarios)*len(wrapWidths) {
			break
		}
		time.Sleep(100 * time.Millisecond)
	}
	mu.Lock()
	got := map[string]wrapReport{}
	for k, v := range reports {
		got[k] = v
	}
	mu.Unlock()
	for _, sc := range wrapScenarios {
		for _, wd := range wrapWidths {
			rep, ok := got[fmt.Sprintf("%s@%d", sc, wd)]
			if !ok {
				t.Errorf("%s at %d px: the driver never reported", sc, wd)
				continue
			}
			if len(rep.Errors) > 0 {
				t.Errorf("%s at %d px: the page threw: %v", sc, wd, rep.Errors)
			}
			if rep.Buttons == 0 {
				t.Errorf("%s at %d px: no visible button was measured", sc, wd)
			}
			if len(rep.Split) > 0 {
				t.Errorf("%s at %d px: a button breaks inside a word: %v", sc, wd, rep.Split)
			}
			if len(rep.Outside) > 0 {
				t.Errorf("%s at %d px: a button sits outside the window: %v", sc, wd, rep.Outside)
			}
			if rep.HScroll {
				t.Errorf("%s at %d px: the page scrolls sideways", sc, wd)
			}
		}
	}
	if dir := os.Getenv("ORB_UI_SHOTS"); dir != "" {
		for _, sc := range wrapScenarios {
			for _, wd := range []int{390, 800, 1400} {
				shot := filepath.Join(dir, fmt.Sprintf("%s-%d.png", sc, wd))
				run(fmt.Sprintf("--window-size=%d,920", wd+20), "--virtual-time-budget=8000",
					"--screenshot="+shot, fmt.Sprintf("%s/__frames?sc=%s&w=%d", base, sc, wd))
			}
		}
	}
}
