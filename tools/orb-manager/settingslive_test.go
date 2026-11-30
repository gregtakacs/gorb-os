//go:build linux || darwin

package main

// om-settings step 2, live (design §2, §8 H10, §11 risks 2 and 3): a real headless Chromium
// in front of a real editor listener, a stand-in Orb settings face on the control origin
// framing the orb's page the way design §6.2 frames it (the same sandbox attribute), and the
// page itself saying what it got. It proves what no hand-made request can: that Chromium
// resolves the two-label <mac>.orb-settings.localhost to this machine WITHOUT a resolver
// rule (pagelive_test.go maps *.localhost by flag; this test deliberately does not), that
// the framed page renders and runs under the settings CSP with no violation, that the shim
// ran first, that a same-origin static loads, and that the page cannot navigate the hub's
// window away.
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
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"
)

// settingsLiveDoc is the fake orb's page: the marker, a static by tag, and a reporter that
// runs inside the frame and posts what it saw to the face.
const settingsLiveDoc = `<!doctype html><html lang="en"><head>
<meta name="orb-hosted" content="1">
<meta charset="utf-8"><title>orb</title>
<link rel="icon" href="/icon.png">
<script>
(function(){
var r={host:location.host,origin:location.origin,hosted:!!(window.orbHosted&&window.orbHosted.v===1),
  frozen:Object.isFrozen(window.orbHosted),theme:document.documentElement.getAttribute("data-theme")||"",
  violations:[],framed:window.parent!==window};
document.addEventListener("securitypolicyviolation",function(e){r.violations.push(e.violatedDirective+" "+e.blockedURI);});
window.addEventListener("load",function(){
  r.maps=window.orbMaps===1;
  r.body=document.body.textContent;
  fetch("/icon.png").then(function(p){r.icon=p.status;},function(e){r.icon="ERR "+e;}).then(function(){
    try{top.location="about:blank";r.topThrew=false;}catch(e){r.topThrew=true;r.topErr=String(e);}
    setTimeout(function(){parent.postMessage({orbLive:r},"*");},600);
  });
});
})();
</script>
<script src="/maps.js"></script>
</head><body>the orb's own settings page</body></html>`

type settingsLiveReport struct {
	Frame struct {
		Host       string   `json:"host"`
		Origin     string   `json:"origin"`
		Hosted     bool     `json:"hosted"`
		Frozen     bool     `json:"frozen"`
		Theme      string   `json:"theme"`
		Violations []string `json:"violations"`
		Framed     bool     `json:"framed"`
		Maps       bool     `json:"maps"`
		Body       string   `json:"body"`
		Icon       any      `json:"icon"`
		TopThrew   bool     `json:"topThrew"`
		TopErr     string   `json:"topErr"`
	} `json:"frame"`
	MsgOrigin string `json:"msgOrigin"`
	PaneHref  string `json:"paneHref"`
}

func TestSettingsLiveInChromium(t *testing.T) {
	chrome := pageLiveChrome()
	if chrome == "" {
		t.Skip("no Chromium on PATH (set $CHROME): the settings origin's live check needs one")
	}
	f := newSettingsFake()
	f.doc = []byte(settingsLiveDoc)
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

	ed := h.s.editorHandler()
	edSrv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		sw := &pageLiveStatus{ResponseWriter: w, code: http.StatusOK}
		ed.ServeHTTP(sw, r)
		log.Printf("live: %s %s host=%q site=%q dest=%q -> %d", r.Method, r.URL.Path, r.Host,
			r.Header.Get("Sec-Fetch-Site"), r.Header.Get("Sec-Fetch-Dest"), sw.code)
	})}
	go func() { _ = edSrv.Serve(edLn) }()
	t.Cleanup(func() { _ = edSrv.Close() })

	// The stand-in face: design §6.2's iframe, its src as §4.6 builds it, and a listener that
	// forwards the frame's report to this test only when it comes from the frame.
	origin := h.s.settingsOrigin(settingsTestMAC)
	src := origin + "/?st=" + h.s.settingsToken(settingsTestMAC) + "&look=dark#settings"
	srcLit, _ := json.Marshal(src)
	paneDoc := `<!doctype html><title>face</title>` +
		`<iframe id="f" sandbox="allow-scripts allow-same-origin allow-forms allow-modals" referrerpolicy="no-referrer" style="width:800px;height:600px"></iframe>` +
		`<script>var f=document.getElementById("f");addEventListener("message",function(e){` +
		`if(e.source!==f.contentWindow||!e.data||!e.data.orbLive)return;` +
		`fetch("/report",{method:"POST",body:JSON.stringify({frame:e.data.orbLive,msgOrigin:e.origin,paneHref:location.href})});});` +
		`f.src=` + string(srcLit) + `;</script>`
	reports := make(chan []byte, 4)
	pane := http.NewServeMux()
	pane.HandleFunc("/pane", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		_, _ = w.Write([]byte(paneDoc))
	})
	pane.HandleFunc("/report", func(w http.ResponseWriter, r *http.Request) {
		b, _ := io.ReadAll(io.LimitReader(r.Body, 1<<16))
		select {
		case reports <- b:
		default:
		}
	})
	ctlSrv := &http.Server{Handler: pane}
	go func() { _ = ctlSrv.Serve(ctlLn) }()
	t.Cleanup(func() { _ = ctlSrv.Close() })
	paneURL := fmt.Sprintf("http://127.0.0.1:%d/pane", h.s.controlPort)

	profile := t.TempDir()
	// No --host-resolver-rules: the name must resolve the way Orb Manager's own window
	// resolves it, or this proves nothing about design §11 risk 2.
	cmd := exec.Command(chrome, "--headless=new", "--no-sandbox", "--disable-gpu",
		"--disable-dev-shm-usage", "--disable-background-networking", "--disable-component-update",
		"--no-first-run", "--disable-extensions", "--mute-audio",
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
	select {
	case raw = <-reports:
	case <-time.After(45 * time.Second):
		if !strings.Contains(hubLog.String(), settingsHostSuffix) {
			t.Fatalf("Chromium never reached %s: it did not resolve the two-label *.orb-settings.localhost "+
				"host to this machine, so the settings origin (design §2) cannot work in this browser; do not fall back "+
				"to a single label (design §11 risk 2).\nhub log:\n%s\nchromium:\n%.3000s", origin, hubLog.String(), chromeOut.String())
		}
		t.Fatalf("the framed settings page never reported in 45 s.\nhub log:\n%s\nchromium:\n%.3000s", hubLog.String(), chromeOut.String())
	}
	t.Logf("the frame reported: %s", raw)
	var rep settingsLiveReport
	if err := json.Unmarshal(raw, &rep); err != nil {
		t.Fatalf("report %q: %v", raw, err)
	}
	fr := rep.Frame
	if fr.Host != strings.TrimPrefix(origin, "http://") || fr.Origin != origin || rep.MsgOrigin != origin {
		t.Errorf("the frame ran at host %q origin %q (message origin %q), want %s", fr.Host, fr.Origin, rep.MsgOrigin, origin)
	}
	if !fr.Framed || fr.Body != "the orb's own settings page" {
		t.Errorf("the page did not render inside the face's frame: framed %v body %q", fr.Framed, fr.Body)
	}
	if !fr.Hosted || !fr.Frozen {
		t.Errorf("window.orbHosted: v===1 %v, frozen %v; want the shim to have run first", fr.Hosted, fr.Frozen)
	}
	if fr.Theme != "dark" {
		t.Errorf("data-theme %q, want the face's look (dark)", fr.Theme)
	}
	if fmt.Sprint(fr.Icon) != "200" || !fr.Maps {
		t.Errorf("same-origin statics: fetch(/icon.png) %v, <script src=/maps.js> ran %v; want 200 and true", fr.Icon, fr.Maps)
	}
	if len(fr.Violations) != 0 {
		t.Errorf("CSP violations in the framed settings page: %v", fr.Violations)
	}
	// H10: the top navigation did not happen (the face is still the page that forwarded the
	// report, at its own address), and the frame was told so.
	if rep.PaneHref != paneURL {
		t.Errorf("the face's address after the frame's top navigation: %q, want %q", rep.PaneHref, paneURL)
	}
	if !fr.TopThrew {
		t.Errorf("top.location = ... did not throw inside the sandboxed frame (topErr %q)", fr.TopErr)
	}
	// the document's load and the statics were the browser's, through the door
	for _, want := range []string{"live: GET / host=\"" + settingsTestMAC, "GET /maps.js", "GET /icon.png"} {
		if !strings.Contains(hubLog.String(), want) {
			t.Errorf("the hub log lacks %q:\n%s", want, hubLog.String())
		}
	}
	if strings.Contains(hubLog.String(), "-> 403") {
		t.Errorf("the door refused one of the page's own loads:\n%s", hubLog.String())
	}
}
