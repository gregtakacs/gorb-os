//go:build linux || darwin

package main

// The setup wizard, live (owner report on v1.9.15, 2026-11-30: "That flow immediately asked
// me for a name then the regular install flow opened where I put in wifi, and name once again
// then it went back and asked for wifi and name one more time"). A real headless Chromium
// drives the hub's own page through each road a board takes into the wizard, the way an owner
// would: it answers whatever question the page puts up, and only that, and the page's answers
// land on orbfake through the hub's real proxy. The cable is the one thing a test has no
// hardware for, so the serial doors (/api/ports, /api/flash, /api/watch, /api/provision,
// /api/orb/cmd, /api/orb/pair) are a scripted board beside the real mux; the automatic install
// and the map tiles are counted stand-ins too (their own suites hold what they write), so this
// test is about the ORDER of the questions and how many times each runs.
//
// The contract (owner 2026-11-30): new orb and a firmware write with a wipe ask Connect,
// Install, Wi-Fi, Location, Name, each once, then run pair, home, name and install once; a
// firmware write that keeps the settings asks nothing. A reboot after the Wi-Fi write, a second
// LAN answer, or a late watch never re-asks an answered question nor runs the install twice.
//
// It needs a Chromium (pagelive_test.go's discovery) and skips without one.

import (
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
	"sync"
	"syscall"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
)

const (
	setupTestPort = "/dev/ttyACM7"
	setupTestMAC  = "a1b2c3d4e5f6"
)

// setupScenario is one road into the wizard.
type setupScenario struct {
	Kind string `json:"kind"` // "new": the New Orb button; "keep" / "wipe": the Firmware tab's cable write
	Home string `json:"home"` // typed on the Location step; "" presses Not now
	Name string `json:"name"` // typed on the Name step when it is empty
	// The board's behaviour on the wire.
	RebootAfterWiFi bool `json:"-"` // the first LAN confirm after the Wi-Fi write finds the orb mid-reboot
	SecondAnswer    bool `json:"-"` // the confirm watch answers twice, the second while the owner is on Name
	KeepMissed      bool `json:"-"` // a keep write's own confirm finds nothing; the next watch finds it joined
}

// setupBoard is the scripted cable: what a board on it answers, and every door the page used.
type setupBoard struct {
	sc   setupScenario
	mu   sync.Mutex
	hits map[string]int
	// state
	provisioned bool
	confirms    int // LAN confirms after a Wi-Fi write
	skipWatches int // skip_ap watches
	paired      bool
	flashBodies []map[string]any
	marks       chan string
	connected   int // connected answers sent
}

func (b *setupBoard) hit(k string) {
	b.mu.Lock()
	b.hits[k]++
	b.mu.Unlock()
}

func (b *setupBoard) count(k string) int {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.hits[k]
}

func setupNDJSON(w http.ResponseWriter) func(any) {
	w.Header().Set("Content-Type", "application/x-ndjson")
	fl, _ := w.(http.Flusher)
	return func(v any) {
		_ = json.NewEncoder(w).Encode(v)
		if fl != nil {
			fl.Flush()
		}
	}
}

func (b *setupBoard) lanAnswer() map[string]any {
	b.mu.Lock()
	b.connected++
	b.mu.Unlock()
	return map[string]any{"result": map[string]any{"mode": "lan", "ip": "127.0.0.1",
		"status": map[string]any{"state": "connected", "mac": setupTestMAC, "rssi": -48, "fw": "v1.9.16"}}}
}

// serve answers the cable's doors; false hands the request to the real hub.
func (b *setupBoard) serve(w http.ResponseWriter, r *http.Request) bool {
	switch r.URL.Path {
	case "/api/ports":
		e := map[string]any{"port": setupTestPort, "espressif": true, "usbMac": "a1:b2:c3:d4:e5:f6"}
		if b.sc.Kind == "new" {
			e["lonely"] = true // the owner's board: erased with lonely, then New Orb
		} else {
			e["orbSeen"] = true
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{"ok": true, "data": map[string]any{"ports": []any{e}}})
		return true
	case "/api/flash":
		var body map[string]any
		_ = json.NewDecoder(r.Body).Decode(&body)
		b.mu.Lock()
		b.hits["flash"]++
		b.flashBodies = append(b.flashBodies, body)
		b.mu.Unlock()
		say := setupNDJSON(w)
		say(map[string]any{"log": "writing the firmware"})
		say(map[string]any{"mac": setupTestMAC})
		say(map[string]any{"progress": `{"pct":100,"image":0,"of":1,"offset":0,"written":1,"total":1,"bytes":1}`})
		say(map[string]any{"done": "flash complete"})
		return true
	case "/api/watch":
		var req watchRequest
		_ = json.NewDecoder(r.Body).Decode(&req)
		b.hit("watch")
		say := setupNDJSON(w)
		fresh := b.sc.Kind != "keep"
		b.mu.Lock()
		prov := b.provisioned
		b.mu.Unlock()
		if !req.SkipAp {
			if fresh && !prov {
				// Erased NVS: the provisioning AP and the boot scan are the whole story.
				say(map[string]any{"result": map[string]any{"mode": "ap", "ap_ssid": "orb-setup",
					"networks": []any{map[string]any{"ssid": "HomeNet", "ch": 6, "rssi": -50}}}})
				return true
			}
			say(b.lanAnswer())
			return true
		}
		b.mu.Lock()
		b.skipWatches++
		first := b.skipWatches == 1
		if prov {
			b.confirms++
		}
		confirm := b.confirms
		b.mu.Unlock()
		if b.sc.Kind == "keep" && b.sc.KeepMissed && first {
			say(map[string]any{"result": watchReason("no_ip", refuse("hub.line.watch.no-lease"))})
			return true
		}
		if prov && b.sc.RebootAfterWiFi && confirm == 1 {
			// The board took the credentials and rebooted: the lease the console read does not
			// answer inside this watch. The write landed; nothing about Wi-Fi is the owner's to redo.
			res := watchReason("unknown", refuse("hub.line.watch.joined-no-answer", "ip", "127.0.0.1"))
			res["ip"] = "127.0.0.1"
			say(map[string]any{"result": res})
			return true
		}
		say(b.lanAnswer())
		if prov && b.sc.SecondAnswer && confirm == 1+boolInt(b.sc.RebootAfterWiFi) {
			// The same board answers again (a re-announce after its reboot), while the owner is
			// already standing on a later question.
			select {
			case <-b.marks:
			case <-time.After(15 * time.Second):
			}
			time.Sleep(300 * time.Millisecond)
			say(b.lanAnswer())
		}
		return true
	case "/api/provision":
		b.hit("provision")
		b.mu.Lock()
		b.provisioned = true
		b.mu.Unlock()
		say := setupNDJSON(w)
		say(map[string]any{"log": "PROV-ACK"})
		say(map[string]any{"result": map[string]any{"ack": true, "ip": "127.0.0.1", "sent": true, "networks": []any{}}})
		return true
	case "/api/orb/cmd":
		b.hit("scan")
		say := setupNDJSON(w)
		say(map[string]any{"result": map[string]any{"networks": []any{map[string]any{"ssid": "HomeNet", "ch": 6, "rssi": -50}}}})
		return true
	case "/api/orb/paired":
		b.mu.Lock()
		p := b.paired || b.sc.Kind == "keep"
		b.mu.Unlock()
		if p {
			w.Header().Set("Content-Type", "application/json")
			_, _ = io.WriteString(w, `{"ok":true}`)
		} else {
			http.Error(w, `{"ok":false}`, http.StatusNotFound)
		}
		return true
	case "/api/orb/pair":
		b.hit("pair")
		b.mu.Lock()
		b.paired = true
		b.mu.Unlock()
		w.Header().Set("Content-Type", "application/json")
		_, _ = io.WriteString(w, `{"state":"paired"}`)
		return true
	case "/api/library/install":
		b.hit("install")
		say := setupNDJSON(w)
		say(map[string]any{"step": "clock", "action": "installed"})
		say(map[string]any{"step": "verify", "action": "verified", "note": "the starter apps answer clean"})
		say(map[string]any{"action": "done"})
		return true
	case "/api/maps/fetch":
		b.hit("maps")
		http.Error(w, "no tiles in a test", http.StatusBadGateway)
		return true
	case "/__mark":
		var m map[string]string
		_ = json.NewDecoder(r.Body).Decode(&m)
		if m["step"] == "name" {
			select {
			case b.marks <- "name":
			default:
			}
		}
		return true
	case "/__state":
		b.mu.Lock()
		n := b.connected
		b.mu.Unlock()
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{"connected": n})
		return true
	}
	return false
}

func boolInt(b bool) int {
	if b {
		return 1
	}
	return 0
}

// setupReport is what the page saw, in the driver's words.
type setupReport struct {
	Reason string         `json:"reason"`
	Steps  []string       `json:"steps"`
	Asked  map[string]int `json:"asked"`
	// The Name field's value each time the Name step came up.
	NamePrefill []string `json:"namePrefill"`
	WjOpens     int      `json:"wjOpens"`
	Errors      []string `json:"errors"`
	Ready       bool     `json:"ready"`
	Diag        struct {
		SetupList bool `json:"setupList"`
	} `json:"diag"`
	Title       string   `json:"title"`
	Watch       string   `json:"watch"`
	Current     struct {
		Name string `json:"name"`
		MAC  string `json:"mac"`
		IP   string `json:"ip"`
	} `json:"current"`
}

// setupDriver is the owner's hands, injected into the hub's page. It answers each question the
// page puts up once per time the page asks it, records every step the wizard enters, and stops
// when the run is released (or when the page has asked a dozen questions: a loop is a finding).
const setupDriver = `(function(){
"use strict";
var $=function(s){return document.querySelector(s);};
var rec={steps:[],asked:{connect:0,preflashName:0,wifi:0,location:0,name:0},namePrefill:[],wjOpens:0,errors:[]};
window.addEventListener("error",function(e){rec.errors.push(String(e.message||e));});
window.addEventListener("unhandledrejection",function(e){rec.errors.push("rejection: "+String((e.reason&&e.reason.message)||e.reason));});
var sc=null,entry=0,answered=-1,wifiAt=0,t0=Date.now(),finished=false,started=false,keptAt=0;
function post(p,b){return fetch(p,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b||{})});}
function dlg(){return $("#wj-mask").firstElementChild;}
function step(){return dlg().getAttribute("data-step");}
function shown(el){return !!el&&!el.hidden&&el.offsetParent!==null;}
function observe(){
  new MutationObserver(function(){var s=step();if(rec.steps[rec.steps.length-1]!==s){rec.steps.push(s);entry++;post("/__mark",{step:s}).catch(function(){});}})
    .observe(dlg(),{attributes:true,attributeFilter:["data-step"]});
  var was=$("#wj-mask").hidden;
  new MutationObserver(function(){var h=$("#wj-mask").hidden;if(was&&!h)rec.wjOpens++;was=h;})
    .observe($("#wj-mask"),{attributes:true,attributeFilter:["hidden"]});
}
function finish(why){
  if(finished)return;finished=true;
  setTimeout(function(){
    rec.reason=why;rec.ready=!$("#wj-ready").hidden;rec.title=$("#wj-title").textContent;rec.watch=$("#ob-watch").textContent;
    rec.diag={ffState:$("#ff-state").textContent,ffGo:$("#ff-go").disabled,curfw:$("#mn-curfw").textContent,port:current.port,setupList:!$("#ob-setupsteps").hidden,doing:$("#ob-doing").textContent};
    try{rec.current={name:current.name,mac:current.mac,ip:current.ip};}catch(e){rec.errors.push("current: "+e);}
    post("/__report",rec);
  },3000);
}
async function start(){
  if(sc.kind==="new"){
    if($("#mn-add").hidden)return;
    started=true;
    $("#mn-add").click();
    await new Promise(function(r){setTimeout(r,300);});
    var nm=$("#ob-name");
    if(shown(nm)){rec.asked.preflashName++;nm.value=sc.name||"Kitchen";nm.dispatchEvent(new Event("input"));}
    for(var i=0;i<50&&$("#ob-go").disabled;i++)await new Promise(function(r){setTimeout(r,100);});
    rec.asked.connect++;
    $("#ob-go").click();
    return;
  }
  started=true;
  openOrbByIP("127.0.0.1","`+setupTestMAC+`",{name:"Kitchen",ports:["`+setupTestPort+`"],fw:"v1.9.15"});
  await new Promise(function(r){setTimeout(r,1500);});
  $("#mn-flashbtn").click();
  for(var j=0;j<50&&$("#ff-choices").hidden;j++)await new Promise(function(r){setTimeout(r,100);});
  if(sc.kind==="wipe"){$("#ff-wipe").checked=true;$("#ff-wipe").dispatchEvent(new Event("change"));}
  for(var k=0;k<50&&$("#ff-go").disabled;k++)await new Promise(function(r){setTimeout(r,100);});
  rec.asked.connect++;
  $("#ff-go").click();
}
async function tick(){
  if(finished)return;
  if(Date.now()-t0>75000)return finish("timeout");
  if(rec.asked.wifi+rec.asked.location+rec.asked.name>12)return finish("runaway");
  if(!started){await start();return;}
  if(!$("#wj-mask").hidden){
    var s=step();
    if(s==="wifi"&&!$("#sp-go").disabled&&$("#sp-ssid").options.length&&Date.now()-wifiAt>2500){
      wifiAt=Date.now();answered=entry;rec.asked.wifi++;
      var sel=$("#sp-ssid");sel.value="HomeNet";sel.dispatchEvent(new Event("change"));
      $("#sp-pass").value="secret-pass";
      $("#sp-go").click();
    }else if(s==="location"&&answered!==entry){
      answered=entry;rec.asked.location++;
      if(sc.home){var w=$("#sp-where");w.value=sc.home;w.dispatchEvent(new KeyboardEvent("keydown",{key:"Enter",bubbles:true}));$("#wj-loccont").click();}
      else $("#wj-locskip").click();
    }else if(s==="name"&&answered!==entry){
      answered=entry;rec.asked.name++;rec.namePrefill.push($("#sp-name").value);
      if(sc.name&&!$("#sp-name").value)$("#sp-name").value=sc.name;
      $("#wj-namecont").click();
    }else if(s==="done"&&!$("#ob-close").disabled&&!$("#wj-ready").hidden){
      return finish("ready");
    }
  }
  if(sc.kind==="keep"&&$("#wj-mask").hidden){
    var st=await (await fetch("/__state")).json();
    if(st.connected>0){if(!keptAt)keptAt=Date.now();else if(Date.now()-keptAt>2000)return finish("kept");}
  }
}
window.addEventListener("load",async function(){
  sc=await (await fetch("/__scenario")).json();
  observe();
  setTimeout(function loop(){tick().catch(function(e){rec.errors.push("driver: "+e);}).then(function(){if(!finished)setTimeout(loop,200);});},1500);
});
})();`

// runSetupScenario puts the hub's page in front of the scripted cable and orbfake, lets the
// driver walk it, and answers what the page saw, the cable's door counts, and the orb.
func runSetupScenario(t *testing.T, sc setupScenario) (setupReport, *setupBoard, *orbfake.Orb) {
	t.Helper()
	chrome := pageLiveChrome()
	if chrome == "" {
		t.Skip("no Chromium on PATH (set $CHROME): the setup wizard's live check needs one")
	}
	orb := orbfake.New()
	orb.SetAddress(setupTestMAC, "127.0.0.1")
	orb.SetState("connected")
	if sc.Kind != "new" {
		orb.SetDeviceName("Kitchen")
	}
	var omu sync.Mutex
	orbPosts := map[string][]string{}
	counted := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodPost && (r.URL.Path == "/api/v1/name" || r.URL.Path == "/api/v1/home") {
			body, _ := io.ReadAll(r.Body)
			omu.Lock()
			orbPosts[r.URL.Path] = append(orbPosts[r.URL.Path], string(body))
			omu.Unlock()
			r.Body = io.NopCloser(bytes.NewReader(body))
			r.ContentLength = int64(len(body))
		}
		orb.ServeHTTP(w, r)
	})
	s, _, _, _ := fakeOrbHubWith(t, orbfake.New())
	// fakeOrbHubWith dials its own recording double; this test's orb is the counted one.
	osrv := httptest.NewServer(counted)
	t.Cleanup(osrv.Close)
	port := osrv.URL[strings.LastIndex(osrv.URL, ":")+1:]
	s.device.DevicePort, s.ota.DevicePort, s.preview.DevicePort, s.orb.DevicePort, s.warm.DevicePort = port, port, port, port, port

	// The built-in firmware a shipped hub carries: the Firmware tab's door is closed without one.
	s.adoptFirmware(stampedBundle(t, "v1.9.16+aaaaaaa"))
	board := &setupBoard{sc: sc, hits: map[string]int{}, marks: make(chan string, 1)}
	mux := http.NewServeMux()
	s.routes(mux)
	reports := make(chan []byte, 1)
	scJSON, _ := json.Marshal(sc)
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
			_, _ = io.WriteString(w, setupDriver)
			return
		case "/__scenario":
			w.Header().Set("Content-Type", "application/json")
			_, _ = w.Write(scJSON)
			return
		case "/__report":
			b, _ := io.ReadAll(r.Body)
			select {
			case reports <- b:
			default:
			}
			return
		}
		if board.serve(w, r) {
			return
		}
		mux.ServeHTTP(w, r)
	})
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	s.controlPort = ln.Addr().(*net.TCPAddr).Port
	var hubLog pageLiveLog
	log.SetOutput(&hubLog)
	t.Cleanup(func() { log.SetOutput(os.Stderr) })
	srv := &http.Server{Handler: front}
	go func() { _ = srv.Serve(ln) }()
	t.Cleanup(func() { _ = srv.Close() })

	profile := t.TempDir()
	cmd := exec.Command(chrome, "--headless=new", "--no-sandbox", "--disable-gpu",
		"--disable-dev-shm-usage", "--disable-background-networking", "--disable-component-update",
		"--no-first-run", "--disable-extensions", "--mute-audio", "--window-size=1280,900",
		"--user-data-dir="+profile, fmt.Sprintf("http://127.0.0.1:%d/", s.controlPort))
	var chromeOut bytes.Buffer
	cmd.Stdout, cmd.Stderr = &chromeOut, &chromeOut
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	if err := cmd.Start(); err != nil {
		t.Fatalf("starting %s: %v", chrome, err)
	}
	pgid := cmd.Process.Pid
	t.Cleanup(func() {
		_ = syscall.Kill(-pgid, syscall.SIGKILL)
		_ = cmd.Wait()
		_ = os.RemoveAll(filepath.Clean(profile))
	})
	var raw []byte
	select {
	case raw = <-reports:
	case <-time.After(100 * time.Second):
		t.Fatalf("the driver never reported in 100 s.\ncable doors: %v\nchromium:\n%.3000s", board.hits, chromeOut.String())
	}
	var rep setupReport
	if err := json.Unmarshal(raw, &rep); err != nil {
		t.Fatalf("report %q: %v", raw, err)
	}
	t.Logf("%s: the page said %s\ncable doors: %v\norb posts: %v", sc.Kind, raw, board.hits, orbPosts)
	omu.Lock()
	board.mu.Lock()
	board.hits["orb-name"] = len(orbPosts["/api/v1/name"])
	board.hits["orb-home"] = len(orbPosts["/api/v1/home"])
	board.mu.Unlock()
	omu.Unlock()
	if len(rep.Errors) != 0 {
		t.Errorf("the page threw: %v", rep.Errors)
	}
	return rep, board, orb
}

// wantAsked checks every question the driver answered against want, by name.
func wantAsked(t *testing.T, rep setupReport, want map[string]int) {
	t.Helper()
	for _, k := range []string{"connect", "preflashName", "wifi", "location", "name"} {
		if rep.Asked[k] != want[k] {
			t.Errorf("question %q asked %d times, want %d (steps entered: %v)", k, rep.Asked[k], want[k], rep.Steps)
		}
	}
}

func wantDoors(t *testing.T, b *setupBoard, want map[string]int) {
	t.Helper()
	for k, n := range want {
		if got := b.count(k); got != n {
			t.Errorf("%s ran %d times, want %d (all doors: %v)", k, got, n, b.hits)
		}
	}
}

// The wizard's walk with each step entered once: the boot wait, then the three questions in
// the site's order, then the run.
var setupOnce = []string{"install", "wifi", "location", "name", "done"}

func wantSteps(t *testing.T, rep setupReport, want []string) {
	t.Helper()
	if strings.Join(rep.Steps, ",") != strings.Join(want, ",") {
		t.Errorf("the wizard entered %v, want %v", rep.Steps, want)
	}
}

// The owner's road: a board erased with lonely, added from New Orb.
func TestSetupNewOrbAsksEachQuestionOnce(t *testing.T) {
	rep, b, _ := runSetupScenario(t, setupScenario{Kind: "new", Home: "33.4484, -112.074", Name: "Kitchen"})
	wantAsked(t, rep, map[string]int{"connect": 1, "wifi": 1, "location": 1, "name": 1})
	wantSteps(t, rep, setupOnce)
	wantDoors(t, b, map[string]int{"flash": 1, "provision": 1, "pair": 1, "install": 1, "orb-name": 1, "orb-home": 1})
	if !rep.Ready || rep.Reason != "ready" {
		t.Errorf("the setup did not end ready: %s (%q)", rep.Reason, rep.Watch)
	}
	if len(b.flashBodies) == 1 && b.flashBodies[0]["name"] != nil && b.flashBodies[0]["name"] != "" {
		t.Errorf("the flash carried a name %v: the name is the wizard's Name step, asked once", b.flashBodies[0]["name"])
	}
}

// The board reboots after it takes the credentials, so the first LAN confirm misses; then it
// answers twice. The write landed: Wi-Fi is not asked again, and nothing runs twice.
func TestSetupRebootAfterWiFiDoesNotAskAgain(t *testing.T) {
	rep, b, _ := runSetupScenario(t, setupScenario{Kind: "new", Name: "Den", RebootAfterWiFi: true, SecondAnswer: true})
	wantAsked(t, rep, map[string]int{"connect": 1, "wifi": 1, "location": 1, "name": 1})
	wantSteps(t, rep, setupOnce)
	wantDoors(t, b, map[string]int{"flash": 1, "provision": 1, "pair": 1, "install": 1, "orb-name": 1, "orb-home": 0})
	if !rep.Ready {
		t.Errorf("the setup did not end ready: %s (%q)", rep.Reason, rep.Watch)
	}
}

// A firmware write that keeps the settings is not a setup: nothing is asked, nothing is
// re-sent, and the card is still the same orb.
func TestFirmwareKeepAsksNothing(t *testing.T) {
	for _, missed := range []bool{false, true} {
		t.Run(fmt.Sprintf("confirm-missed=%v", missed), func(t *testing.T) {
			rep, b, _ := runSetupScenario(t, setupScenario{Kind: "keep", KeepMissed: missed})
			wantAsked(t, rep, map[string]int{"connect": 1})
			wantDoors(t, b, map[string]int{"flash": 1, "provision": 0, "pair": 0, "install": 0, "orb-name": 0, "orb-home": 0})
			if rep.Reason != "kept" {
				t.Errorf("the write did not end back on Wi-Fi: %s (steps %v, %q)", rep.Reason, rep.Steps, rep.Watch)
			}
			for _, st := range rep.Steps {
				if st != "install" {
					t.Errorf("a keep write's join dialog left its boot wait for %q (steps %v): it asks nothing", st, rep.Steps)
				}
			}
			// A confirm that missed may show the boot wait while it looks again; it never asks.
			if (!missed && rep.WjOpens != 0) || rep.Diag.SetupList {
				t.Errorf("a keep write showed the setup wizard (dialog opened %d times, step list up %v)", rep.WjOpens, rep.Diag.SetupList)
			}
			if rep.Current.Name != "Kitchen" || rep.Current.MAC != setupTestMAC {
				t.Errorf("the card after the write is %+v, want the same orb (Kitchen, %s)", rep.Current, setupTestMAC)
			}
			if len(b.flashBodies) == 1 && b.flashBodies[0]["wipe"] == true {
				t.Errorf("a keep write asked the hub to wipe: %v", b.flashBodies[0])
			}
		})
	}
}

// A firmware write with a wipe is a new orb that the hub already knew: every question once,
// the Name step offering the name it had.
func TestFirmwareWipeAsksOnceWithItsOldName(t *testing.T) {
	rep, b, orb := runSetupScenario(t, setupScenario{Kind: "wipe"})
	wantAsked(t, rep, map[string]int{"connect": 1, "wifi": 1, "location": 1, "name": 1})
	wantSteps(t, rep, setupOnce)
	if len(rep.NamePrefill) != 1 || rep.NamePrefill[0] != "Kitchen" {
		t.Errorf("the Name step offered %q, want the orb's old name Kitchen", rep.NamePrefill)
	}
	wantDoors(t, b, map[string]int{"flash": 1, "provision": 1, "pair": 1, "install": 1, "orb-name": 1, "orb-home": 0})
	if len(b.flashBodies) == 1 && b.flashBodies[0]["wipe"] != true {
		t.Errorf("the wipe write did not ask the hub to wipe: %v", b.flashBodies[0])
	}
	_ = orb
	if !rep.Ready {
		t.Errorf("the setup did not end ready: %s (%q)", rep.Reason, rep.Watch)
	}
}
