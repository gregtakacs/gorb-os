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
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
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
var r={script:true,violations:[],search:location.search,hash:location.hash,framed:window.parent!==window};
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
	Hash       string   `json:"hash"`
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

// pageFrameURLSource is app.js's own pageFrameURL, read out of the shipped file, so the
// stand-in pane builds the frame's address with the code the real pane runs (owner B7: the
// look rides as #look=, the way hosted pages read it).
func pageFrameURLSource(t *testing.T) string {
	t.Helper()
	b, err := os.ReadFile(filepath.Join("web", "app.js"))
	if err != nil {
		t.Fatal(err)
	}
	m := regexp.MustCompile(`(?s)\nfunction pageFrameURL\(.*?\n}\n`).Find(b)
	if m == nil {
		t.Fatal("web/app.js has no pageFrameURL: the pane's frame address is built elsewhere now")
	}
	return string(m)
}

// pageLiveOpen puts a real headless Chromium in front of a real editor listener and a stand-in
// pane on the control origin, frames slug's page the way openThemePage does (pageFrameSrc's
// address from app.js's pageFrameURL, wearing look) and waits for the page's first report
// through its relay. flags go to Chromium as they are.
func pageLiveOpen(t *testing.T, f *pageFake, slug, look string, flags ...string) []byte {
	t.Helper()
	chrome := pageLiveChrome()
	if chrome == "" {
		t.Skip("no Chromium on PATH (set $CHROME): the hosted page's live check needs one")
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
	// The stand-in pane: a document on the control origin framing the page, its address
	// made by app.js's pageFrameURL from the hub's origin, the page's path and the token.
	args, _ := json.Marshal([]string{h.s.editorOrigin(slug), "/apps/" + h.ip + "/" + slug + "/", h.s.editorToken(slug), look})
	paneDoc := `<!doctype html><title>pane</title><iframe style="width:800px;height:600px"></iframe><script>` +
		pageFrameURLSource(t) + `var a=` + string(args) + `;document.querySelector("iframe").src=pageFrameURL(a[0],a[1],a[2],a[3]);</script>`
	pane := http.NewServeMux()
	pane.HandleFunc("/pane", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		_, _ = w.Write([]byte(paneDoc))
	})
	ctlSrv := &http.Server{Handler: pane}
	go func() { _ = ctlSrv.Serve(ctlLn) }()
	t.Cleanup(func() { _ = ctlSrv.Close() })
	paneURL := fmt.Sprintf("http://127.0.0.1:%d/pane", h.s.controlPort)

	profile := t.TempDir()
	cmdArgs := append([]string{"--headless=new", "--no-sandbox", "--disable-gpu",
		"--disable-dev-shm-usage", "--disable-background-networking", "--disable-component-update",
		"--no-first-run", "--disable-extensions", "--mute-audio",
		"--host-resolver-rules=MAP *.localhost 127.0.0.1",
		"--user-data-dir=" + profile}, flags...)
	cmd := exec.Command(chrome, append(cmdArgs, paneURL)...)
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
	if strings.Contains(string(raw), f.token) {
		t.Errorf("the orb's page session reached the browser")
	}
	t.Logf("the page reported: %s", raw)
	return raw
}

func TestHostedPageLiveInChromium(t *testing.T) {
	f := newPageFake(t)
	for k, v := range pageLiveMembers {
		f.member["pagefix/"+k] = []byte(v)
	}
	raw := pageLiveOpen(t, f, "pagefix", "dark")
	var rep pageLiveReport
	if err := json.Unmarshal(raw, &rep); err != nil {
		t.Fatalf("report %q: %v", raw, err)
	}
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
		t.Errorf("the page's own routes through the relay: GET %v, JSON POST %v, want 200 and 200",
			rep.Get, rep.Post)
	}
	// the look outlives the hub's redirect off the ?et= entry, in the fragment a hosted page
	// reads (owner B7), and the credential is gone from the document's address
	if rep.Hash != "#look=dark" || strings.Contains(rep.Search, "et=") {
		t.Errorf("the document's address: query %q fragment %q; want #look=dark and no credential", rep.Search, rep.Hash)
	}
	if len(rep.Violations) != 0 {
		t.Errorf("CSP violations in the hosted page: %v", rep.Violations)
	}
}

// galleryLiveReport is what the reporter added to the real Gallery page sees.
type galleryLiveReport struct {
	Theme      string   `json:"theme"`
	Bg         string   `json:"bg"`
	Hash       string   `json:"hash"`
	SystemDark bool     `json:"systemDark"`
	Violations []string `json:"violations"`
}

// TestGalleryPageWearsThePanesLook is owner B7 (2026-11-23) on the real Gallery page: the
// pane passes the look the way the orb's own page does (#look=), and Gallery wears it over
// the system's scheme, both ways round. Gallery is closed source (orb-apps), so its page/
// directory comes from $GALLERY_PAGE (orb-apps' apps/gallery/page) and the test skips
// without it; the real members are served unchanged, with one reporter script added in
// front of </body>. Against the editors' ?ui= look the page never read, Gallery followed the
// system: data-theme unset, dark under a dark system whatever the pane wore.
func TestGalleryPageWearsThePanesLook(t *testing.T) {
	dir := os.Getenv("GALLERY_PAGE")
	if dir == "" {
		t.Skip("$GALLERY_PAGE unset: point it at orb-apps' apps/gallery/page to run the real Gallery page")
	}
	reporter := `(function(){var v=[];
document.addEventListener("securitypolicyviolation",function(e){v.push(e.violatedDirective+" "+e.blockedURI);});
window.addEventListener("load",function(){setTimeout(function(){
orbPage.fetch("report",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({
theme:document.documentElement.getAttribute("data-theme")||"",bg:getComputedStyle(document.body).backgroundColor,
hash:location.hash,systemDark:matchMedia("(prefers-color-scheme: dark)").matches,violations:v})});},300);});})();`
	for _, c := range []struct {
		look, bg string
		flags    []string
	}{
		{"dark", "rgb(20, 18, 16)", nil},                               // under a light system
		{"light", "rgb(245, 245, 244)", []string{"--force-dark-mode"}}, // under a dark system
	} {
		t.Run(c.look, func(t *testing.T) {
			f := newPageFake(t)
			for _, name := range []string{"index.html", "gallery.js", "gallery.css"} {
				b, err := os.ReadFile(filepath.Join(dir, name))
				if err != nil {
					t.Fatalf("the real Gallery page: %v", err)
				}
				if name == "index.html" {
					if !bytes.Contains(b, []byte("</body>")) {
						t.Fatal("Gallery's index.html has no </body> to add the reporter in front of")
					}
					b = bytes.Replace(b, []byte("</body>"), []byte(`<script src="zz-report.js"></script></body>`), 1)
				}
				f.member["gallery/"+name] = b
			}
			f.member["gallery/zz-report.js"] = []byte(reporter)
			raw := pageLiveOpen(t, f, "gallery", c.look, c.flags...)
			var rep galleryLiveReport
			if err := json.Unmarshal(raw, &rep); err != nil {
				t.Fatalf("report %q: %v", raw, err)
			}
			if rep.SystemDark != (c.look == "light") {
				t.Fatalf("the system scheme was not the opposite of the pane's look (systemDark=%v): the case proves nothing", rep.SystemDark)
			}
			if rep.Theme != c.look || rep.Bg != c.bg {
				t.Errorf("Gallery under a pane wearing %s: data-theme %q, background %s, fragment %q; want %q and %s",
					c.look, rep.Theme, rep.Bg, rep.Hash, c.look, c.bg)
			}
			if len(rep.Violations) != 0 {
				t.Errorf("CSP violations in the Gallery page: %v", rep.Violations)
			}
		})
	}
}
