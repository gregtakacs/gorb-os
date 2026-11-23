//go:build linux || darwin

package main

// The hosted page, live (v1.9.0 owner ruling 7, 2026-11-23: the Gallery in Orb Manager's
// pane must work). pageproxy_test.go drives the two page doors with hand-made requests, and
// every one of those requests was dressed the way the tests believed a browser dresses a
// sandboxed page's loads. A real Chromium dresses them otherwise, and the pane never worked:
// this test puts a real headless Chromium in front of a real editor listener and a real
// stand-in pane on the control origin, the board being pageproxy_test.go's double (the
// orb's CSP and generated orb-page.js read out of the C), and lets the page itself say what
// it got. The page is served under the device's own sandbox CSP, framed by the control
// origin the way app.js's openThemePage frames it, and it reports through its own relay:
// a report that arrives proves the frame loaded, its scripts ran and the relay answered.
//
// It needs a Chromium (chromium, chromium-browser or google-chrome on PATH, or $CHROME) and
// skips without one; the gate image carries one.

import (
	"bytes"
	"encoding/json"
	"fmt"
	"log"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"
)

// pageLiveChrome finds a Chromium the way the node live gates do.
func pageLiveChrome() string {
	if c := os.Getenv("CHROME"); c != "" {
		return c
	}
	for _, c := range []string{"chromium", "chromium-browser", "google-chrome", "chrome"} {
		if p, err := exec.LookPath(c); err == nil {
			return p
		}
	}
	return ""
}

// pageLiveMembers is the fixture page: a stylesheet, a nested image, the generated
// orb-page.js (already in the double) and a script that checks each and then reports
// through orbPage.fetch — a GET, a JSON POST (which costs a preflight), and the report
// itself. Every CSP violation the document sees goes into the report.
var pageLiveMembers = map[string]string{
	"index.html": `<!doctype html><html><head><meta charset="utf-8"><title>live</title>
<link rel="stylesheet" href="style.css"></head><body>
<img id="dot" src="img/dot.svg" alt="">
<script src="big.js"></script><script src="orb-page.js"></script><script src="app.js"></script>
</body></html>`,
	"style.css": `body{color:rgb(1, 2, 3)}`,
	// past the orb's 32 KB page piece, as the gallery's own gallery.js (67 KB) is
	"big.js":      "window.__big=1;/*" + strings.Repeat("x", 40000) + "*/",
	"img/dot.svg": `<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><circle cx="4" cy="4" r="4"/></svg>`,
	"app.js": `(function(){
var r={script:true,violations:[],search:location.search,framed:window.parent!==window};
document.addEventListener("securitypolicyviolation",function(e){r.violations.push(e.violatedDirective+" "+e.blockedURI);});
function st(p){return p.then(function(a){return a.status;},function(e){return "ERR "+e;});}
window.addEventListener("load",function(){
  r.css=getComputedStyle(document.body).color;
  r.img=document.getElementById("dot").naturalWidth;
  r.orbPage=!!window.orbPage;
  r.big=window.__big===1;
  if(!window.orbPage){return;}
  st(orbPage.fetch("echo")).then(function(g){r.get=g;
    return st(orbPage.fetch("echo",{method:"POST",headers:{"Content-Type":"application/json"},body:"{\"x\":1}"}));
  }).then(function(p){r.post=p;
    setTimeout(function(){orbPage.fetch("report",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(r)});},300);
  });
});
})();`,
}

type pageLiveReport struct {
	Script     bool     `json:"script"`
	Framed     bool     `json:"framed"`
	Search     string   `json:"search"`
	CSS        string   `json:"css"`
	Img        int      `json:"img"`
	OrbPage    bool     `json:"orbPage"`
	Big        bool     `json:"big"`
	Get        any      `json:"get"`
	Post       any      `json:"post"`
	Violations []string `json:"violations"`
}

// pageLiveLog collects the hub's log lines for the failure message: the refusals are the
// story when the page never reports.
type pageLiveLog struct {
	mu sync.Mutex
	b  bytes.Buffer
}

func (l *pageLiveLog) Write(p []byte) (int, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.b.Write(p)
}

func (l *pageLiveLog) String() string {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.b.String()
}

// pageLiveStatus remembers the status line a handler wrote.
type pageLiveStatus struct {
	http.ResponseWriter
	code int
}

func (p *pageLiveStatus) WriteHeader(c int) { p.code = c; p.ResponseWriter.WriteHeader(c) }

func TestHostedPageLiveInChromium(t *testing.T) {
	chrome := pageLiveChrome()
	if chrome == "" {
		t.Skip("no Chromium on PATH (set $CHROME): the hosted page's live check needs one")
	}
	f := newPageFake(t)
	for k, v := range pageLiveMembers {
		f.member["pagefix/"+k] = []byte(v)
	}
	h := pageHubWith(t, f)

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

	// Every request the browser made, with its fetch metadata and the hub's status, goes
	// into the same log: what the failure message prints is the browser's side and the
	// hub's side of each load.
	ed := h.s.editorHandler()
	edSrv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		sw := &pageLiveStatus{ResponseWriter: w, code: http.StatusOK}
		ed.ServeHTTP(sw, r)
		log.Printf("live: %s %s site=%q mode=%q dest=%q origin=%q -> %d", r.Method, r.URL.Path,
			r.Header.Get("Sec-Fetch-Site"), r.Header.Get("Sec-Fetch-Mode"), r.Header.Get("Sec-Fetch-Dest"),
			r.Header.Get("Origin"), sw.code)
	})}
	go func() { _ = edSrv.Serve(edLn) }()
	t.Cleanup(func() { _ = edSrv.Close() })
	// The stand-in pane: a document on the control origin framing the page, as app.js's
	// openThemePage does (frame.src = origin + page_url + ?et=<token>&ui=<look>).
	pane := http.NewServeMux()
	pane.HandleFunc("/pane", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		fmt.Fprintf(w, `<!doctype html><title>pane</title><iframe style="width:800px;height:600px" src="%s"></iframe>`,
			strings.ReplaceAll(r.URL.Query().Get("src"), `"`, "&quot;"))
	})
	ctlSrv := &http.Server{Handler: pane}
	go func() { _ = ctlSrv.Serve(ctlLn) }()
	t.Cleanup(func() { _ = ctlSrv.Close() })

	src := h.s.editorOrigin("pagefix") + "/apps/" + h.ip + "/pagefix/?et=" +
		url.QueryEscape(h.s.editorToken("pagefix")) + "&ui=dark"
	paneURL := fmt.Sprintf("http://127.0.0.1:%d/pane?src=%s", h.s.controlPort, url.QueryEscape(src))

	profile := t.TempDir()
	cmd := exec.Command(chrome, "--headless=new", "--no-sandbox", "--disable-gpu",
		"--disable-dev-shm-usage", "--disable-background-networking", "--disable-component-update",
		"--no-first-run", "--disable-extensions", "--mute-audio",
		"--host-resolver-rules=MAP *.localhost 127.0.0.1",
		"--user-data-dir="+profile, paneURL)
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
	deadline := time.Now().Add(45 * time.Second)
	for time.Now().Before(deadline) && raw == nil {
		time.Sleep(200 * time.Millisecond)
		f.mu.Lock()
		if len(f.reports) > 0 {
			raw = f.reports[0]
		}
		f.mu.Unlock()
	}
	if raw == nil {
		t.Fatalf("the hosted page never reported through its relay in 45 s: the frame, its members "+
			"or the relay failed.\nhub log:\n%s", hubLog.String())
	}
	var rep pageLiveReport
	if err := json.Unmarshal(raw, &rep); err != nil {
		t.Fatalf("report %q: %v", raw, err)
	}
	t.Logf("the page reported: %s", raw)
	if !rep.Script || !rep.Framed {
		t.Errorf("the page's script did not run inside the pane's frame: %s", raw)
	}
	if rep.CSS != "rgb(1, 2, 3)" {
		t.Errorf("the page's stylesheet did not load: body colour %q", rep.CSS)
	}
	if rep.Img <= 0 {
		t.Errorf("the page's nested image did not load")
	}
	if !rep.OrbPage {
		t.Errorf("orb-page.js did not load")
	}
	if !rep.Big {
		t.Errorf("a 40 KB script, past the orb's page piece, did not load")
	}
	if fmt.Sprint(rep.Get) != "200" || fmt.Sprint(rep.Post) != "200" {
		t.Errorf("the page's own routes through the relay: GET %v, JSON POST %v, want 200 and 200\nhub log:\n%s",
			rep.Get, rep.Post, hubLog.String())
	}
	if !strings.Contains(rep.Search, "ui=dark") || strings.Contains(rep.Search, "et=") {
		t.Errorf("the document's query %q: want the pane's look kept and no credential in it", rep.Search)
	}
	if len(rep.Violations) != 0 {
		t.Errorf("CSP violations in the hosted page: %v", rep.Violations)
	}
	if strings.Contains(string(raw), f.token) {
		t.Errorf("the orb's page session reached the browser")
	}
}
