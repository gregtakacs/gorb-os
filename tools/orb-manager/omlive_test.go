//go:build linux || darwin

package main

// omlive_test.go: a small live rig for the n18 Orb Manager fixes. A real headless Chromium
// drives the hub's own page against an orbfake behind a handler the test shapes (a join
// whose reply dies, a try door that never answers, a slow firmware intake), and a driver
// script posts what the page said, and when. It skips without a Chromium.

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
	"strconv"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfleet"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// omLiveHub builds a hub whose every orb client dials the handler h on 127.0.0.1, with a
// fleet row for mac there, so the landing screen shows one tile the driver can open.
func omLiveHub(t *testing.T, h http.Handler, mac, fw string) (*Server, string) {
	t.Helper()
	osrv := httptest.NewServer(h)
	t.Cleanup(osrv.Close)
	hp := strings.TrimPrefix(osrv.URL, "http://")
	i := strings.LastIndex(hp, ":")
	host, port := hp[:i], hp[i+1:]
	s := newHub()
	s.gate = orbnet.NewDialGate()
	s.device = orbnet.NewGatedClient(3*time.Second, s.gate, orbnet.ClassControl)
	s.device.DevicePort = port
	s.ota = orbnet.NewGatedClient(60*time.Second, s.gate, orbnet.ClassBulk)
	s.ota.DevicePort = port
	s.preview = orbnet.NewClient(2 * time.Second)
	s.preview.DevicePort = port
	s.orb = orbnet.NewGatedClient(2*time.Second, s.gate, orbnet.ClassControl)
	s.orb.DevicePort = port
	s.warm = orbnet.NewGatedStreamClient(specListBudget, 2*time.Second, s.gate, orbnet.ClassBackground)
	s.warm.DevicePort = port
	s.grants.learnAs(host, mac)
	prt, err := strconv.Atoi(port)
	if err != nil {
		t.Fatalf("test orb port %q: %v", port, err)
	}
	if _, err := s.fleet.Observe(orbfleet.Observation{MAC: mac, Instance: "orb-" + mac[6:],
		IP: host, Port: uint16(prt), FW: fw, State: "associated", At: time.Now()}); err != nil {
		t.Fatalf("planting the announcement: %v", err)
	}
	return s, host
}

// omLiveRun serves the hub's page with driver injected, opens it in Chromium, and returns
// the driver's last report once it carries "done" (or the budget runs out).
func omLiveRun(t *testing.T, s *Server, driver string, scenario any, budget time.Duration) map[string]any {
	t.Helper()
	chrome := pageLiveChrome()
	if chrome == "" {
		t.Skip("no Chromium on PATH (set $CHROME): this live check needs one")
	}
	var rmu sync.Mutex
	var latest []byte
	mux := http.NewServeMux()
	s.routes(mux)
	scJSON, _ := json.Marshal(scenario)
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
		case "/__scenario":
			w.Header().Set("Content-Type", "application/json")
			_, _ = w.Write(scJSON)
			return
		case "/__report":
			b, _ := io.ReadAll(r.Body)
			rmu.Lock()
			latest = b
			rmu.Unlock()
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
	deadline := time.Now().Add(budget)
	var rep map[string]any
	for time.Now().Before(deadline) {
		time.Sleep(300 * time.Millisecond)
		rmu.Lock()
		raw := append([]byte(nil), latest...)
		rmu.Unlock()
		var peek map[string]any
		if len(raw) == 0 || json.Unmarshal(raw, &peek) != nil {
			continue
		}
		rep = peek
		if peek["done"] == true {
			break
		}
	}
	if rep == nil {
		t.Fatalf("the driver never reported.\nchromium:\n%.2000s\nhub:\n%.3000s", chromeOut.String(), hubLog.String())
	}
	if rep["done"] != true {
		t.Logf("hub log:\n%.4000s", hubLog.String())
	}
	if errs, _ := rep["errors"].([]any); len(errs) != 0 {
		t.Errorf("the page threw: %v", errs)
	}
	return rep
}

// omDriverHead is the part every driver shares: report, sleep, and taking the one fleet
// tile in hand the way an owner does.
const omDriverHead = `
var $=function(s){return document.querySelector(s);};
var rep={steps:[],errors:[],lines:[]};
var t0=Date.now();
window.onerror=function(m){rep.errors.push(String(m));};
function sleep(ms){return new Promise(function(r){setTimeout(r,ms);});}
function say(){return fetch("/__report",{method:"POST",body:JSON.stringify(rep)}).catch(function(){});}
function step(s){rep.steps.push(s+"@"+(Date.now()-t0));say();}
async function until(f,ms){var end=Date.now()+ms;while(Date.now()<end){try{var v=f();if(v)return v;}catch(e){}await sleep(100);}return null;}
async function pick(){
  var p=await until(function(){return document.querySelector(".fleet li.found .found-pick");},15000);
  if(!p){step("no-tile");return false;}
  p.click();
  if(!await until(function(){return current.ip&&current.answered;},15000)){step("no-current");return false;}
  step("in-hand");
  return true;
}
async function tab(name){
  var b=await until(function(){return $(".tab[data-tab="+name+"]");},10000);
  if(!b){step("no-tab-"+name);return false;}
  b.click();step("tab-"+name);return true;
}
`
