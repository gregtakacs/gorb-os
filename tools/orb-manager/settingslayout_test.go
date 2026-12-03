//go:build linux || darwin

package main

// v1.9.17 bench round 4 (M8, greg asked three times; F8): the orb's own settings page, measured
// the way the bench measured it, in a real headless Chromium.
//
// M8: the Orb settings face must wear exactly one vertical scroll bar at every window size and no
// horizontal one. Round 3 fitted the frame to the window under Orb Manager's own header, tabs
// and card (about 345 px) with a 280 px floor, so below a window about 625 px tall the floor
// pushed Orb Manager's page into scrolling around a frame that still scrolled itself: two bars
// (bench: 952 in 520 outside, a 607 px frame with its own bar inside). The frame now takes the
// orb page's own height, which the page reports, and Orb Manager's window is the one scroller.
//
// F8: on a reload, Wi-Fi, Orb Studio and Paired devices came in 0.2-0.4 s after the rest (they
// waited for the status answer) and pushed Storage and Orb down by 66-131 px. Every section's
// top is sampled on every animation frame from the first paint, on the orb's own address and
// hosted, with the orb answering as slowly as a real one; no section may move after it is first
// drawn.
//
// The page is the real main/net/settings.html with its words filled in by the build's own step
// (tools/orb_page_words.py), served by settingsFake, relayed by the real settings door, framed by
// the real index.html, app.css, app.js and tabs.js. A small probe is added to the page's head
// (the test's, not the product's): it samples the section tops and answers the face's measure
// requests, since the frame is cross-origin and only the page can read its own scroll box.
// It needs a Chromium and python3 and skips without either.

import (
	"bufio"
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"
)

// layoutProbe runs inside the orb page from the head on. Section tops are page coordinates
// (top + scrollY), keyed by the fold's title; the log keeps one entry per change. A measure
// request opens the named folds, waits, and answers with the page's own scroll box.
const layoutProbe = `<script>(function(){
var t0=performance.now(),log=[],last="",first=-1;
function snap(){var o=[],ss=document.querySelectorAll("#p-settings > details.sec > summary");
 for(var i=0;i<ss.length;i++){var s=ss[i];if(!s.offsetParent)continue;var t=s.querySelector(".t");
  o.push((t?t.textContent:"?")+"@"+Math.round(s.getBoundingClientRect().top+scrollY));}
 return o.join("|");}
var stop=false;
function tick(){if(stop)return;var v=snap();if(v!==last){if(first<0&&v)first=Math.round(performance.now()-t0);log.push([Math.round(performance.now()-t0),v]);last=v;}
 if(performance.now()-t0<7000)requestAnimationFrame(tick);}
requestAnimationFrame(tick);
function box(){var d=document.documentElement,a=document.querySelector("#askmask:not(.hidden) .dlg");
 var r=a?a.getBoundingClientRect():null;
 var o=document.getElementById("ordrow"),rl=document.getElementById("streachst");
 return {sh:d.scrollHeight,ch:d.clientHeight,sw:d.scrollWidth,cw:d.clientWidth,vh:innerHeight,ord:o?!o.hidden:null,reach:rl?rl.textContent:null,
  fitted:d.classList.contains("fitted"),dlg:r?{top:Math.round(r.top),bottom:Math.round(r.bottom)}:null};}
function answer(m,reply){
 if(m.hidden!==undefined){Object.defineProperty(document,"hidden",{configurable:true,get:function(){return !!m.hidden;}});document.dispatchEvent(new Event("visibilitychange"));}
 if(m.open){m.open.forEach(function(id){var e=document.getElementById(id);if(e)e.open=true;});}
 if(m.close){m.close.forEach(function(id){var e=document.getElementById(id);if(e)e.open=false;});}
 if(m.ask){var b=document.getElementById("rb");if(b)b.click();}
 if(m.click){m.click.forEach(function(c){var e=document.querySelectorAll("#"+c[0]+" button")[c[1]];if(e)e.click();});}
 stop=true;
 setTimeout(function(){var r=box();r.log=log;r.first=first;r.id=m.id;reply(r);},m.wait||400);}
window.__layoutAnswer=answer;
addEventListener("message",function(e){var m=e.data;if(!m||!m.orbLayout||e.source!==parent)return;
 answer(m,function(r){parent.postMessage({orbLayoutBack:r},"*");});});
})();</script>`

// layoutDriver runs in Orb Manager's own page: it opens the fake board's view and shows the Orb
// settings face; the test then measures through window.__layout.shot, which asks the page inside
// for its own box and reads Orb Manager's window around it.
const layoutDriver = `(function(){
var L=window.__layout={ready:false,errors:[]};
window.addEventListener("error",function(e){L.errors.push(String(e.message));});
function sleep(ms){return new Promise(function(r){setTimeout(r,ms);});}
var waiting={},seq=0;
addEventListener("message",function(e){var m=e.data&&e.data.orbLayoutBack;if(!m)return;var f=waiting[m.id];if(f){delete waiting[m.id];f(m);}});
function ask(q){var fr=document.getElementById("mn-settings-frame");q.orbLayout=1;q.id=++seq;
 return new Promise(function(ok){waiting[q.id]=ok;fr.contentWindow.postMessage(q,"*");setTimeout(function(){ok(null);},4000);});}
function outer(){var se=document.scrollingElement,f=document.getElementById("mn-settings-frame"),r=f.getBoundingClientRect(),anc=[];
 var all=document.querySelectorAll("*");for(var i=0;i<all.length;i++){var e=all[i],s=getComputedStyle(e);
  if(e!==se&&e!==document.body&&(s.overflowY=="auto"||s.overflowY=="scroll")&&e.scrollHeight>e.clientHeight+1&&e.clientHeight>0)anc.push(e.tagName+"#"+e.id);}
 return {sh:se.scrollHeight,ch:se.clientHeight,sw:se.scrollWidth,cw:se.clientWidth,frameTop:Math.round(r.top),frameH:Math.round(r.height),scrollers:anc};}
L.shot=async function(label,q,bottom){if(bottom){scrollTo(0,document.scrollingElement.scrollHeight);await sleep(300);}
 var i=await ask(q||{});return JSON.stringify({label:label,outer:outer(),inner:i});};
(async function(){
 try{
  for(var w=0;w<100&&typeof openOrbByIP!=="function";w++)await sleep(100);
  openOrbByIP(%q,%q,null);
  var tab=null;for(var w=0;w<100;w++){tab=document.querySelector('#orb-tabs .tab[data-tab="settings"]');if(tab)break;await sleep(100);}
  if(!tab){L.errors.push("no settings tab");return;}
  tab.click();
  var got=null;for(var w=0;w<40&&!got;w++){got=await ask({wait:50});if(!got)await sleep(250);}
  if(!got){L.errors.push("the page inside never answered");return;}
  L.ready=true;
 }catch(e){L.errors.push(String(e&&e.stack||e));}
})();
})();`

// layoutAnswers are a paired, linked orb's answers, two apps installed.
var layoutAnswers = map[string]string{
	"/api/v1/status":        `{"name":"Bronze","fw":"v1.9.17+test","ip":"192.168.2.32","rssi":-58,"state":"connected","ssid":"GTROUTER2","mac":"aabbccddeeff","auth":0,"epoch":1764770000,"boot":"b1"}`,
	"/api/v1/studio":        `{"linked":true,"checkin":1,"reach_on":1,"reach":"asleep"}`,
	"/api/v1/paired":        `{"you":"c1","callers":[{"id":"c1","name":"Greg's phone","type":"phone","device":"phone","last_use":1764770000},{"id":"c2","name":"Laptop","type":"phone","device":"computer","last_use":0}]}`,
	"/api/v1/display":       `{"brightness":70,"dim":1,"dim_pct":20,"timeout_min":5}`,
	"/api/v1/units":         `{"temp":"c","dist":"km","clock":"24"}`,
	"/api/v1/sound":         `{"volume":50,"quiet_on":0,"quiet_from_m":1320,"quiet_to_m":420}`,
	"/api/v1/home":          `{"home":{"set":true,"lat":41.9,"lon":-87.6,"name":"Home","zone":"America/Chicago"}}`,
	"/api/v1/places":        `{"places":[{"i":0,"set":true,"name":"Cabin","lat":45.0,"lon":-89.0}]}`,
	"/api/v1/maps/source":   `{"tilejson":""}`,
	"/api/v1/carousel":      `{"idle":"","rotate":{"on":false,"every_s":30},"apps":[{"slug":"clock","title":"Clock","rotate":true},{"slug":"weather","title":"Weather","rotate":false}]}`,
	"/api/v1/apps":          `{"installed":[{"slug":"clock","title":"Clock","version":"1.0.0","caps":""},{"slug":"weather","title":"Weather","version":"1.9.7","caps":"net, location"}],"apps":[],"mounted":true}`,
	"/api/v1/sd":            `{"mounted":true,"themes":[{"id":"t1","app":"clock","name":"Skeleton","chosen":true},{"id":"t2","app":"clock","name":"Paper","chosen":false}]}`,
	"/api/v1/apps/settings": `{}`,
}

// layoutDelays are a real orb's: the status answer a few hundred ms in, the rest close behind.
var layoutDelays = map[string]time.Duration{
	"/api/v1/status": 350 * time.Millisecond,
	"/api/v1/studio": 250 * time.Millisecond,
	"/api/v1/paired": 300 * time.Millisecond,
}

func layoutProgram(f *settingsFake) {
	for p, body := range layoutAnswers {
		d := layoutDelays[p]
		if d == 0 {
			d = 40 * time.Millisecond
		}
		f.program(p, settingsAnswer{body: []byte(body), delay: d})
	}
}

// layoutPage is settings.html as the build fills it, with the probe first in its head.
func layoutPage(t *testing.T) []byte {
	t.Helper()
	py, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("no python3: the settings page's words are filled by tools/orb_page_words.py")
	}
	out := filepath.Join(t.TempDir(), "settings.html")
	cmd := exec.Command(py, "../orb_page_words.py", "inline", "../../main/net/settings.html",
		"../../main/net/words.en.json", out)
	if b, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("orb_page_words.py: %v\n%s", err, b)
	}
	b, err := os.ReadFile(out)
	if err != nil {
		t.Fatal(err)
	}
	at := bytes.Index(b, []byte("<head>"))
	if at < 0 {
		t.Fatal("the built settings page has no <head>")
	}
	at += len("<head>")
	return append(append(append([]byte{}, b[:at]...), []byte(layoutProbe)...), b[at:]...)
}

type layoutBox struct {
	SH, CH, SW, CW, VH int
	Fitted             bool
	Ord                *bool
	Reach              *string
	Dlg                *struct{ Top, Bottom int }
	Log                [][2]any
	First              int
}

type layoutShot struct {
	Label string
	Outer struct {
		SH, CH, SW, CW   int
		FrameTop, FrameH int
		Scrollers        []string
	}
	Inner *layoutBox
}

// layoutCDP is one headless Chromium driven over --remote-debugging-pipe (fd 3 in, fd 4 out,
// NUL-framed JSON): the window's size is set the way the bench's own script set it
// (Emulation.setDeviceMetricsOverride), live, on the open page, so a resize is measured too.
type layoutCDP struct {
	t       *testing.T
	in      *os.File
	out     *bufio.Reader
	id      int
	session string
	cmd     *exec.Cmd
	log     *bytes.Buffer
}

func layoutLaunch(t *testing.T, chrome string) *layoutCDP {
	t.Helper()
	cr, pw, err := os.Pipe() // we write, Chromium reads fd 3
	if err != nil {
		t.Fatal(err)
	}
	pr, cw, err := os.Pipe() // Chromium writes fd 4, we read
	if err != nil {
		t.Fatal(err)
	}
	profile := t.TempDir()
	cmd := exec.Command(chrome, "--headless=new", "--no-sandbox", "--disable-gpu",
		"--disable-dev-shm-usage", "--disable-background-networking", "--disable-component-update",
		"--no-first-run", "--disable-extensions", "--mute-audio", "--remote-debugging-pipe",
		"--user-data-dir="+profile, "about:blank")
	var out bytes.Buffer
	cmd.Stdout, cmd.Stderr = &out, &out
	cmd.ExtraFiles = []*os.File{cr, cw}
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	if err := cmd.Start(); err != nil {
		t.Fatalf("starting %s: %v", chrome, err)
	}
	_ = cr.Close()
	_ = cw.Close()
	c := &layoutCDP{t: t, in: pw, out: bufio.NewReader(pr), cmd: cmd, log: &out}
	t.Cleanup(func() {
		_ = syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL)
		_ = cmd.Wait()
		_ = pw.Close()
		_ = pr.Close()
	})
	var tg struct {
		TargetInfos []struct{ TargetID, Type string } `json:"targetInfos"`
	}
	c.call("Target.getTargets", map[string]any{}, false, &tg)
	for _, ti := range tg.TargetInfos {
		if ti.Type == "page" {
			var at struct {
				SessionID string `json:"sessionId"`
			}
			c.call("Target.attachToTarget", map[string]any{"targetId": ti.TargetID, "flatten": true}, false, &at)
			c.session = at.SessionID
			break
		}
	}
	if c.session == "" {
		t.Fatalf("no page target in Chromium: %+v\n%.2000s", tg, out.String())
	}
	c.call("Page.enable", map[string]any{}, true, nil)
	return c
}

// call sends one command and waits for its answer (events in between are dropped).
func (c *layoutCDP) call(method string, params any, onPage bool, into any) {
	c.t.Helper()
	c.id++
	msg := map[string]any{"id": c.id, "method": method, "params": params}
	if onPage {
		msg["sessionId"] = c.session
	}
	b, _ := json.Marshal(msg)
	if _, err := c.in.Write(append(b, 0)); err != nil {
		c.t.Fatalf("cdp %s: %v", method, err)
	}
	done := make(chan error, 1)
	var res json.RawMessage
	go func() {
		for {
			raw, err := c.out.ReadBytes(0)
			if err != nil {
				done <- err
				return
			}
			var m struct {
				ID     int             `json:"id"`
				Result json.RawMessage `json:"result"`
				Error  json.RawMessage `json:"error"`
			}
			if json.Unmarshal(raw[:len(raw)-1], &m) != nil || m.ID != c.id {
				continue
			}
			if len(m.Error) > 0 {
				done <- fmt.Errorf("%s", m.Error)
				return
			}
			res = m.Result
			done <- nil
			return
		}
	}()
	select {
	case err := <-done:
		if err != nil {
			c.t.Fatalf("cdp %s: %v\nchromium:\n%.2000s", method, err, c.log.String())
		}
	case <-time.After(30 * time.Second):
		c.t.Fatalf("cdp %s: no answer in 30 s\nchromium:\n%.2000s", method, c.log.String())
	}
	if into != nil {
		if err := json.Unmarshal(res, into); err != nil {
			c.t.Fatalf("cdp %s answer %s: %v", method, res, err)
		}
	}
}

func (c *layoutCDP) size(w, h int) {
	c.call("Emulation.setDeviceMetricsOverride", map[string]any{"width": w, "height": h,
		"deviceScaleFactor": 1, "mobile": false}, true, nil)
}

func (c *layoutCDP) open(url string) { c.call("Page.navigate", map[string]any{"url": url}, true, nil) }

// eval runs expr on the page (a promise is awaited) and returns its value as JSON.
func (c *layoutCDP) eval(expr string) json.RawMessage {
	var r struct {
		Result struct {
			Value json.RawMessage `json:"value"`
		} `json:"result"`
		ExceptionDetails json.RawMessage `json:"exceptionDetails"`
	}
	c.call("Runtime.evaluate", map[string]any{"expression": expr, "awaitPromise": true, "returnByValue": true}, true, &r)
	if len(r.ExceptionDetails) > 0 {
		c.t.Fatalf("eval %.200s: %s", expr, r.ExceptionDetails)
	}
	return r.Result.Value
}

func (c *layoutCDP) key(k string, code int) {
	for _, ty := range []string{"keyDown", "keyUp"} {
		c.call("Input.dispatchKeyEvent", map[string]any{"type": ty, "key": k, "code": k,
			"windowsVirtualKeyCode": code, "nativeVirtualKeyCode": code}, true, nil)
	}
}

// layoutMoves reads a probe log: the first non-empty snapshot is the first paint of the
// sections; every later one must keep each section that was drawn at the top it was drawn at.
// A section that arrives below the last one moves nothing and is allowed (API keys).
func layoutMoves(log [][2]any) (first string, moves []string) {
	seen := map[string]string{}
	for _, e := range log {
		snap, _ := e[1].(string)
		if snap == "" {
			continue
		}
		if first == "" {
			first = fmt.Sprintf("%vms %s", e[0], snap)
		}
		for _, part := range strings.Split(snap, "|") {
			i := strings.LastIndex(part, "@")
			if i < 0 {
				continue
			}
			name, top := part[:i], part[i+1:]
			if was, ok := seen[name]; ok && was != top {
				moves = append(moves, fmt.Sprintf("%vms %s %s -> %s", e[0], name, was, top))
			}
			seen[name] = top
		}
	}
	return first, moves
}

func TestSettingsLayoutLive(t *testing.T) {
	chrome := pageLiveChrome()
	if chrome == "" {
		t.Skip("no Chromium on PATH (set $CHROME): the settings layout check needs one")
	}
	page := layoutPage(t)

	// ---- F8 and OM-c on the orb's own address: the fake is the orb, the page its root ----
	t.Run("F8-orb-page", func(t *testing.T) {
		f := newSettingsFake()
		f.doc = page
		layoutProgram(f)
		// OM-c: this orb holds one app, so there is no order to arrange
		f.program("/api/v1/apps", settingsAnswer{body: []byte(`{"installed":[{"slug":"weather","title":"Weather","version":"1.9.7","caps":"net, location"}],"apps":[],"mounted":true}`), delay: 40 * time.Millisecond})
		srv := httptest.NewServer(f)
		defer srv.Close()
		c := layoutLaunch(t, chrome)
		for _, sz := range [][2]int{{390, 844}, {1280, 800}} {
			c.size(sz[0], sz[1])
			c.open(srv.URL + "/?r=" + fmt.Sprint(sz[0]) + "#settings")
			time.Sleep(4500 * time.Millisecond)
			raw := c.eval(`new Promise(function(r){window.__layoutAnswer({wait:10},function(b){r(JSON.stringify(b));});})`)
			var s string
			_ = json.Unmarshal(raw, &s)
			var box layoutBox
			if err := json.Unmarshal([]byte(s), &box); err != nil {
				t.Fatalf("report %s: %v", raw, err)
			}
			first, moves := layoutMoves(box.Log)
			t.Logf("orb page %dx%d: first paint of the sections %s", sz[0], sz[1], first)
			for _, e := range box.Log {
				t.Logf("  %v", e)
			}
			for _, want := range []string{"Wi-Fi@", "Orb Studio@", "Paired devices@", "Storage@"} {
				if !strings.Contains(first, want) {
					t.Errorf("%dx%d: the first paint lacks %q: %s", sz[0], sz[1], strings.TrimSuffix(want, "@"), first)
				}
			}
			if len(moves) > 0 {
				t.Errorf("%dx%d: sections moved after the first paint (F8):\n%s", sz[0], sz[1], strings.Join(moves, "\n"))
			}
			if box.Ord == nil || *box.Ord {
				t.Errorf("OM-c: one app installed and the Apps fold shows Order / Arrange (the row is drawn: %v)", box.Ord != nil)
			}
			if box.SW > box.CW {
				t.Errorf("the orb page scrolls sideways at %d px: %d in %d", sz[0], box.SW, box.CW)
			}
		}
	})

	// ---- M8 and F8 hosted: the real Orb settings face around the relayed page ----
	f := newSettingsFake()
	f.doc = page
	layoutProgram(f)
	h := settingsHubWith(t, f, true)
	edLn, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	ctlLn, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	h.s.editorPort = edLn.Addr().(*net.TCPAddr).Port
	h.s.controlPort = ctlLn.Addr().(*net.TCPAddr).Port
	var hubLog pageLiveLog
	log.SetOutput(&hubLog)
	t.Cleanup(func() { log.SetOutput(os.Stderr) })
	edSrv := &http.Server{Handler: h.s.editorHandler()}
	go func() { _ = edSrv.Serve(edLn) }()
	t.Cleanup(func() { _ = edSrv.Close() })
	mux := http.NewServeMux()
	h.s.routes(mux)
	driver := fmt.Sprintf(layoutDriver, h.ip, settingsTestMAC)
	front := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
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
			_, _ = io.WriteString(w, driver)
			return
		}
		mux.ServeHTTP(w, r)
	})
	ctlSrv := &http.Server{Handler: front}
	go func() { _ = ctlSrv.Serve(ctlLn) }()
	t.Cleanup(func() { _ = ctlSrv.Close() })

	c := layoutLaunch(t, chrome)
	c.size(1500, 953) // the bench's normal window, then resized live as the bench did
	c.open(fmt.Sprintf("http://127.0.0.1:%d/", h.s.controlPort))
	ready := false
	for end := time.Now().Add(40 * time.Second); time.Now().Before(end) && !ready; time.Sleep(300 * time.Millisecond) {
		var st struct {
			Ready  bool
			Errors []string
		}
		var sj string
		_ = json.Unmarshal(c.eval(`JSON.stringify(window.__layout?{ready:window.__layout.ready,errors:window.__layout.errors}:{ready:false,errors:[]})`), &sj)
		_ = json.Unmarshal([]byte(sj), &st)
		if len(st.Errors) > 0 {
			t.Fatalf("the face's driver: %v\nhub log:\n%.3000s", st.Errors, hubLog.String())
		}
		ready = st.Ready
	}
	if !ready {
		t.Fatalf("the Orb settings face never showed the page in 40 s\nhub log:\n%.3000s", hubLog.String())
	}
	time.Sleep(2500 * time.Millisecond)
	shot := func(label, q string, bottom bool) layoutShot {
		var sj string
		_ = json.Unmarshal(c.eval(fmt.Sprintf("window.__layout.shot(%q,%s,%v)", label, q, bottom)), &sj)
		var s layoutShot
		if err := json.Unmarshal([]byte(sj), &s); err != nil {
			t.Fatalf("shot %s: %q: %v", label, sj, err)
		}
		return s
	}

	// F8 hosted: the probe's log covers the reload from the first paint
	first := shot("loaded", "{wait:50}", false)
	if first.Inner == nil {
		t.Fatal("the page inside never answered")
	}
	fp, moves := layoutMoves(first.Inner.Log)
	t.Logf("hosted: first paint of the sections %s", fp)
	for _, e := range first.Inner.Log {
		t.Logf("  %v", e)
	}
	for _, want := range []string{"Orb Studio@", "Paired devices@", "Storage@"} {
		if !strings.Contains(fp, want) {
			t.Errorf("hosted, the first paint lacks %q: %s", strings.TrimSuffix(want, "@"), fp)
		}
	}
	if strings.Contains(fp, "Wi-Fi@") {
		t.Errorf("hosted, the Wi-Fi fold is drawn (Orb Manager's Firmware tab owns it): %s", fp)
	}
	if len(moves) > 0 {
		t.Errorf("hosted, sections moved after the first paint (F8):\n%s", strings.Join(moves, "\n"))
	}
	if o := first.Inner.Ord; o == nil || !*o {
		t.Errorf("OM-c: two apps installed and the hosted Apps fold has no Order row (read: %v)", o != nil)
	}

	// M8: one vertical bar, no sideways one, at every size, resized live on the open page
	sizes := [][2]int{{1500, 953}, {1500, 520}, {400, 480}, {400, 1200}, {800, 520}, {1024, 700}, {1600, 1200}, {1600, 480}, {1500, 953}}
	for _, sz := range sizes {
		w, hh := sz[0], sz[1]
		c.size(w, hh)
		time.Sleep(700 * time.Millisecond)
		c.eval("scrollTo(0,0)")
		shots := []layoutShot{
			shot("short", `{close:["studioSec","pairedSec","storage"],wait:500}`, false),
			shot("long", `{open:["studioSec","pairedSec","storage"],wait:600}`, false),
			shot("long-bottom", `{wait:300}`, true),
		}
		c.eval("scrollTo(0,0)")
		time.Sleep(300 * time.Millisecond)
		shots = append(shots, shot("ask", `{ask:true,wait:700}`, false))
		c.key("Escape", 27)
		time.Sleep(300 * time.Millisecond)
		for _, s := range shots {
			o, in := s.Outer, s.Inner
			if in == nil {
				t.Errorf("%dx%d %s: the page inside never answered", w, hh, s.Label)
				continue
			}
			bars := len(o.Scrollers)
			if o.SH > o.CH {
				bars++
			}
			if in.SH > in.CH {
				bars++
			}
			t.Logf("%4dx%-4d %-11s window %4d in %4d (w %4d in %4d), frame at %5d h %4d, page inside %4d in %4d (w %4d in %4d) fitted=%v",
				w, hh, s.Label, o.SH, o.CH, o.SW, o.CW, o.FrameTop, o.FrameH, in.SH, in.CH, in.SW, in.CW, in.Fitted)
			if bars > 1 {
				t.Errorf("%dx%d %s: %d vertical scroll bars (window %d in %d, page inside %d in %d, others %v); want one", w, hh, s.Label, bars, o.SH, o.CH, in.SH, in.CH, o.Scrollers)
			}
			if o.SW > o.CW || in.SW > in.CW {
				t.Errorf("%dx%d %s: a horizontal scroll (window %d in %d, page inside %d in %d)", w, hh, s.Label, o.SW, o.CW, in.SW, in.CW)
			}
			if s.Label == "ask" {
				if in.Dlg == nil {
					t.Errorf("%dx%d: the Restart question box never came up", w, hh)
				} else if top, bot := o.FrameTop+in.Dlg.Top, o.FrameTop+in.Dlg.Bottom; top < 0 || bot > o.CH {
					t.Errorf("%dx%d: the question box is out of the window: %d..%d in a %d px window (frame at %d)", w, hh, top, bot, o.CH, o.FrameTop)
				} else {
					t.Logf("%4dx%-4d the question box at %d..%d of the window", w, hh, top, bot)
				}
			}
		}
	}
	// F7: the reachable-remotely line follows the orb while the Studio fold is open (the orb's
	// "now" can come a minute after a flip's check-in), and the page stops asking once it closes
	words := map[string]struct{ Text any }{}
	wb, err := os.ReadFile("../../main/net/words.en.json")
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(wb, &words); err != nil {
		t.Fatal(err)
	}
	reach := func(q string) string {
		s := shot("reach", q, false)
		if s.Inner == nil || s.Inner.Reach == nil {
			t.Fatalf("the page inside never said its reach line")
		}
		return *s.Inner.Reach
	}
	// the page is in the back (a window behind another), as the bench's was: the line must still follow
	if got, want := reach(`{hidden:true,open:["studioSec"],wait:300}`), fmt.Sprint(words["orb.settings.reach-sleep"].Text); got != want {
		t.Errorf("F7: the line before the orb's change reads %q, want %q", got, want)
	}
	// bench 16e E4: the same, after a flip. Off, then On, as a person does; the orb's answer to the
	// On is asleep (its check-in has not told the site yet), and a minute later it is holding.
	f.program("/api/v1/studio", settingsAnswer{body: []byte(`{"linked":true,"checkin":1,"reach_on":0,"reach":"off"}`), delay: 40 * time.Millisecond})
	reach(`{click:[["streach",0]],wait:300}`)
	f.program("/api/v1/studio", settingsAnswer{body: []byte(`{"linked":true,"checkin":1,"reach_on":1,"reach":"asleep"}`), delay: 40 * time.Millisecond})
	if got, want := reach(`{click:[["streach",1]],wait:300}`), fmt.Sprint(words["orb.settings.reach-sleep"].Text); got != want {
		t.Errorf("E4: after the flip the line reads %q, want %q", got, want)
	}
	time.Sleep(5 * time.Second) // past the flip's own two re-reads (now and 4 s): only the poll can tell
	f.program("/api/v1/studio", settingsAnswer{body: []byte(`{"linked":true,"checkin":1,"reach_on":1,"reach":"now"}`), delay: 40 * time.Millisecond})
	time.Sleep(16500 * time.Millisecond)
	if got, want := reach(`{wait:50}`), fmt.Sprint(words["orb.settings.reach-now"].Text); got != want {
		t.Errorf("F7: 16 s after the orb's reach turned to now, the open fold's line reads %q, want %q", got, want)
	}
	reach(`{close:["studioSec"],wait:50}`)
	studioReads := func() int {
		f.mu.Lock()
		defer f.mu.Unlock()
		n := 0
		for _, a := range f.api {
			if a.path == "/api/v1/studio" && a.method == http.MethodGet {
				n++
			}
		}
		return n
	}
	before := studioReads()
	time.Sleep(16500 * time.Millisecond)
	if after := studioReads(); after != before {
		t.Errorf("F7: the closed fold still reads /api/v1/studio (%d reads in 16 s)", after-before)
	}
}

// TestSettingsPageUnpairedAnswerShowsPairCard: bench 16e E2. The orb's own page, a signed orb, a
// stored pairing the orb no longer knows (a factory reset since): the first read it refuses as
// unpaired drops the pairing and shows the pair card at once, and nothing flips the view back to
// "paired" under it. Before the fix every section sat under "pair with this orb first" with no
// pair button until a reload.
func TestSettingsPageUnpairedAnswerShowsPairCard(t *testing.T) {
	chrome := pageLiveChrome()
	if chrome == "" {
		t.Skip("no Chromium on PATH (set $CHROME): the settings page check needs one")
	}
	f := newSettingsFake()
	f.doc = layoutPage(t)
	layoutProgram(f)
	f.program("/api/v1/status", settingsAnswer{body: []byte(`{"name":"Bronze","fw":"v1.9.17+test","ip":"192.168.2.32","rssi":-58,"state":"connected","ssid":"GTROUTER2","mac":"aabbccddeeff","auth":1,"epoch":1764770000,"boot":"b1"}`), delay: 40 * time.Millisecond})
	for p := range layoutAnswers {
		if p != "/api/v1/status" {
			f.program(p, settingsAnswer{status: http.StatusUnauthorized, body: []byte(`{"error":"pair with this orb first","code":"unpaired"}`), delay: 40 * time.Millisecond})
		}
	}
	srv := httptest.NewServer(f)
	defer srv.Close()
	c := layoutLaunch(t, chrome)
	c.size(1280, 800)
	c.open(srv.URL + "/?seed=1#settings")
	time.Sleep(1500 * time.Millisecond)
	c.eval(`localStorage.setItem("orbpair:v1", JSON.stringify({id:"ee8288b90ae0be51",secret:"` + strings.Repeat("ab", 32) + `",mac:"aabbccddeeff",name:"old"})); 1`)
	c.open(srv.URL + "/?r=2#settings")
	time.Sleep(4 * time.Second)
	raw := c.eval(`JSON.stringify({pairHidden:document.getElementById("pairSec").hidden,btn:!!document.getElementById("pairBtn").offsetParent,
 tabs:document.getElementById("tabs").hidden,kept:localStorage.getItem("orbpair:v1"),sub:document.getElementById("sub").textContent})`)
	var s string
	_ = json.Unmarshal(raw, &s)
	var got struct {
		PairHidden, Btn, Tabs bool
		Kept                  *string
		Sub                   string
	}
	if err := json.Unmarshal([]byte(s), &got); err != nil {
		t.Fatalf("report %s: %v", raw, err)
	}
	if got.PairHidden || !got.Btn || !got.Tabs {
		t.Errorf("E2: after the orb refused the old pairing the pair card is hidden=%v, its button shown=%v, the sections hidden=%v: %+v", got.PairHidden, got.Btn, got.Tabs, got)
	}
	if got.Kept != nil {
		t.Errorf("E2: the refused pairing is still stored")
	}
	if strings.Contains(got.Sub, "pair with this orb first") {
		t.Errorf("E2: the header still says %q", got.Sub)
	}
}
