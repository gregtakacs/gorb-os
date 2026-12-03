//go:build linux || darwin

package main

// D53: the owner approves an app install or update on the page that REQUESTS it,
// before this hub puts a byte on the wire. Every Install/Update press on the Apps
// face, and both editor install presses, raise the themed confirm with the caps
// disclosure of the exact file the run will move — the card's copy when the run
// installs from the card, the shelf copy otherwise — and an unknown source says
// it is unknown instead of going quiet, which is the blanking bug (caps[40]) this
// ruling also fixes on the device side.
//
// The static pins below hold the ORDER (askConfirm before fpOpen/streamInstall,
// so a refusal cannot leak a byte) and the WORDS pairing. The live checks drive a
// real headless Chromium against a hub whose device end is orbfake, and observe
// the dialog's actual sentences, the cancel's silence on the wire, the confirm's
// completed run, and the two dialog buttons inside the viewport at the narrowest window headless makes (500 px) and at
// 800 px with all nine caps named (the caps cell that used to blank is the point).
// It skips without a Chromium (pagelive_test.go's discovery).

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

	"strconv"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfleet"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// ---- static: the ask happens before any byte, and the words exist ----

// TestInstallRunAsksConfirmBeforeAnyByte pins installRun's shape: the owner's
// answer is awaited before fpOpen(), before streamInstall(), and before the
// button is even disabled; the cancel writes the not-started note and returns
// false; and the caps detail distinguishes unknown from empty. The run's own
// card-first choice and the dialog's must be the same rule (runCaps), so the
// caps source selection lives in that one function and not inline.
func TestInstallRunAsksConfirmBeforeAnyByte(t *testing.T) {
	tabs := readWebFileRaw(t, "tabs.js")
	fn := webFn(t, tabs, "async function installRun")
	ask := strings.Index(fn, "askConfirm")
	// Anchored on the CALL sites: installRun's own comment names fpOpen() and
	// streamInstall while explaining the gate, and an unanchored search finds
	// the prose, not the code.
	open := strings.Index(fn, "\n  fpOpen();")
	stream := strings.Index(fn, "await streamInstall(")
	disable := strings.Index(fn, "btn.disabled = true")
	if ask < 0 || open < 0 || stream < 0 {
		t.Fatalf("installRun lost its confirm, its panel or its stream: ask=%d open=%d stream=%d", ask, open, stream)
	}
	if !(ask < open && ask < stream && ask < disable) {
		t.Errorf("the confirm must be awaited BEFORE the panel opens, the button dims and the stream runs: ask=%d disable=%d open=%d stream=%d", ask, disable, open, stream)
	}
	if !strings.Contains(fn, "hub.apps.install-not-started") {
		t.Error(`the cancel path must write hub.apps.install-not-started, so the row says the press was declined and not that it failed`)
	}
	if !strings.Contains(fn, "hub.apps.caps-unknown") {
		t.Error(`the dialog must be able to say hub.apps.caps-unknown — a source the page cannot read is not a source that asks for nothing`)
	}
	if strings.Contains(fn, "return CAP_EMPTY_SENTENCE") {
		t.Error("installRun itself must not spell the empty sentence: only runCaps chooses the disclosure, and it reserves that sentence for a file that really declares nothing")
	}
	rc := webFn(t, tabs, "function runCaps")
	// Card file first when the run would take the card (not forced, card ok);
	// the shelf entry otherwise; and the two failure kinds stay distinguishable.
	for _, want := range []string{"e.card", "e.card.ok", `", "`, "e.lib", "null"} {
		if !strings.Contains(rc, want) {
			t.Errorf("runCaps lost %q: the dialog's caps must come from the file the run installs, and an unreadable source must answer null, not the empty list", want)
		}
	}
	if strings.Contains(rc, "CAP_EMPTY_SENTENCE") {
		t.Error("runCaps returns data, never a sentence: CAP_EMPTY_SENTENCE belongs to capSentence alone")
	}
}

// TestEditorInstallConfirmsQuoteCaps pins the two editor presses: each keeps its
// own title and body and gains the caps sentence from the shelf entry the press
// installs, ahead of the stream the accept starts.
func TestEditorInstallConfirmsQuoteCaps(t *testing.T) {
	app := readWebFileRaw(t, "app.js")
	themeBlk := blockOf(t, app, "inst.onclick = async () =>")
	at := strings.Index(themeBlk, "hub.editor.theme-install-confirm-body")
	if at < 0 {
		t.Fatal("the theme card's install press does not quote the caps detail")
	}
	if ss := strings.Index(themeBlk, "streamSteps("); ss >= 0 && !(at < ss) {
		t.Error("the theme press must ask before streamSteps starts the push")
	}
	it := strings.Index(app, "hub.editor.app-install-confirm-body")
	if it < 0 {
		t.Fatal("the app-missing offer does not quote the caps detail")
	}
	// The offer's own press writes its first byte in the installing line that
	// follows the accept; the ask must sit ahead of it.
	if ib := strings.Index(app, "hub.editor.installing-atitle-on-themeip"); !(it < ib) {
		t.Error("the app-missing confirm must quote caps before the install it approves starts")
	}
}

// TestD53ConfirmWordsExistAndCarryNoEmDash pins the seven new keys' existence,
// their argument names and the no-em-dash rule (chain D28), on the source file.
func TestD53ConfirmWordsExistAndCarryNoEmDash(t *testing.T) {
	src := readWebFileRaw(t, "words.en.js")
	args := map[string]string{
		"hub.apps.install-update-confirm-title": "{name}",
		"hub.apps.install-update-confirm-body":  "{orb}",
		"hub.apps.caps-confirm":                 "{caps}",
		"hub.apps.caps-unknown":                 "",
		"hub.apps.install-not-started":          "",
		"hub.editor.theme-install-confirm-body": "{caps}",
		"hub.editor.app-install-confirm-body":   "{caps}",
	}
	for _, k := range []string{"hub.apps.install-update-confirm-title", "hub.apps.install-update-confirm-body",
		"hub.apps.caps-confirm", "hub.apps.caps-unknown", "hub.apps.install-not-started",
		"hub.editor.theme-install-confirm-body", "hub.editor.app-install-confirm-body"} {
		line := blockOfLine(t, src, `"`+k+`"`)
		if a := args[k]; a != "" && !strings.Contains(line, a) {
			t.Errorf("%s must interpolate %s", k, a)
		}
		if strings.Contains(line, "\u2014") {
			t.Errorf("%s: no em dash in new word values (chain D28): %s", k, line)
		}
	}
}

// The driver: fetch its mission, open the Apps face, find the row's install
// button by its data-args spine, press, read the dialog while it is up, then
// either answer No and prove nothing moved, or answer Yes and ride the run to
// its end. One report, posted once, carrying everything the Go side asserts.
const confirmDriver = `(function(){
var $=function(s){return document.querySelector(s);};
var rep={steps:[],errors:[],dialogTitle:"",dialogBody:"",progressOpened:false,
         dialogGone:false,rowNote:"",boxOK:false,noScroll:false,width:window.innerWidth};
function rowWords(r){ // the run's completion line is the face's, not the row's: read both
  var st=document.querySelector("#mn-appstate");
  return (r?r.textContent:"(row gone)")+" | "+(st?st.textContent:"");
}
window.onerror=function(m){rep.errors.push(String(m));};
function step(s){rep.steps.push(s);say();}
function sleep(ms){return new Promise(function(r){setTimeout(r,ms);});}
function rowFor(slug){
  // The row's identity is its data-slug; hunting a button attribute loses the row
  // once the run ends and the Install face is gone from it.
  return document.querySelector('.applist .arow[data-slug="' + slug + '"]') || null;
}
function say(){
  rep.n=(rep.n||0)+1;
  return fetch("/__report",{method:"POST",body:JSON.stringify(rep)}).catch(function(e){rep.errors.push("say: "+e);});
}
async function main(){
 try{
  var sc=await (await fetch("/__scenario")).json();
  setInterval(say,2000); // heartbeat: a road that hangs still tells where it hung
  if(sc.pick){ // the fake is already LEARNED: open its fleet card and the page
               // dials it, reads it and makes it the orb in hand.
    step("pick");
    for(var w=0;w<100;w++){
      var pick=document.querySelector(".fleet li.found .found-pick");
      if(pick){ try{ pick.click(); }catch(e){ rep.errors.push("pick-click: "+String(e)); } break; }
      await sleep(150);
    }
    for(var w=0;w<200;w++){ if(current.ip){break;} await sleep(100); }
    step(current.ip ? "in-hand" : "no-current");
    if(!current.ip){
      var f=document.querySelector(".fleet");
      rep.rowNote="fleet:"+(f?f.className+"|"+f.innerHTML.slice(0,700):"none")+" pick:"+(document.querySelector(".found-pick")?"y":"n");
      await say(); return;
    }
  }
  var tab=null;
  for(var w=0;w<400;w++){ tab=$(".tab[data-tab=apps]"); if(tab) break; await sleep(100); }
  if(!tab){step("no-tab");await say();return;}
  tab.click(); step("tab");
  var btn=null;
  for(var w=0;w<600;w++){ var r=rowFor(sc.slug); if(r){btn=r.querySelector("[data-args]"); if(btn)break;} await sleep(100); }
  if(!btn){step("no-row");await say();return;}
  btn.click(); step("press");
  var mask=$("#cf-mask");
  for(var w=0;w<200;w++){ if(mask&&!mask.hidden) break; await sleep(50); }
  if(!mask||mask.hidden){step("no-dialog");await say();return;}
  rep.dialogTitle=$("#cf-title").textContent;
  rep.dialogBody=$("#cf-body").textContent+" | "+($("#cf-detail").hidden?"":$("#cf-detail").textContent);
  var e=(window.appList||[]).filter(function(x){return x.slug===sc.slug})[0]||null;
  rep.entry=JSON.stringify(e?{card:e.card,lib:e.lib?{caps:e.lib.caps}:null}:null).slice(0,600);
  var bo=$("#cf-ok").getBoundingClientRect(), bn=$("#cf-no").getBoundingClientRect();
  rep.boxOK=bo.right<=window.innerWidth&&bn.right<=window.innerWidth&&
            bo.left>=0&&bn.left>=0&&bo.top>=0&&bn.top>=0&&bo.width>0&&bn.width>0;
  rep.noScroll=document.documentElement.scrollWidth<=window.innerWidth;
  if(sc.deny){
    $("#cf-no").click(); step("deny");
    for(var w=0;w<100;w++){ if(mask.hidden) break; await sleep(50); }
    rep.dialogGone=!!mask.hidden;
    rep.progressOpened=!$("#ob-flashmask").hidden;
    await sleep(600);
    r=rowFor(sc.slug); rep.rowNote=rowWords(r);
    step("done"); await say(); return;
  }
  $("#cf-ok").click(); step("accept");
  var t0=Date.now(), opened=false, prev="", settled=0, r=null;
  for(var w=0;w<900;w++){ await sleep(200);
    if(!opened && !$("#ob-flashmask").hidden){ opened=true; step("panel"); }
    r=rowFor(sc.slug); var note=r?r.textContent:"";
    if(opened){ if(note===prev){ settled++; } else { settled=0; prev=note; }
      if(settled>25) break; }          // 5 s with the row unchanged: the run is done telling
    if(Date.now()-t0>150000) break;
  }
  rep.progressOpened=opened;
  r=rowFor(sc.slug); rep.rowNote=rowWords(r);
  step("finished"); await say();
 }catch(e){rep.errors.push(String(e&&e.stack||e)); await say();}
}
main();
})();`

// runConfirm drives one mission through a real Chromium (skips without one).
// width names the window width for the layout road; 0 means 1280.
func runConfirm(t *testing.T, s *Server, sc confirmScenario, width int) confirmReport {
	t.Helper()
	chrome := pageLiveChrome()
	if chrome == "" {
		t.Skip("no Chromium on PATH (set $CHROME): the install-confirm live check needs one")
	}
	var rmu sync.Mutex
	var latest []byte
	var posts int
	mux := http.NewServeMux()
	s.routes(mux)
	sc.Pick = true // every live road starts by taking the fake board in hand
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
			_, _ = io.WriteString(w, confirmDriver)
			return
		case "/__scenario":
			w.Header().Set("Content-Type", "application/json")
			_, _ = w.Write(scJSON)
			return
		case "/__report":
			b, _ := io.ReadAll(r.Body)
			rmu.Lock()
			latest = b
			posts++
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
	if width == 0 {
		width = 1280
	}
	var hubLog pageLiveLog
	log.SetOutput(&hubLog)
	t.Cleanup(func() { log.SetOutput(os.Stderr) })
	srv := &http.Server{Handler: front}
	go func() { _ = srv.Serve(ln) }()
	t.Cleanup(func() { _ = srv.Close() })
	profile := t.TempDir()
	cmd := exec.Command(chrome, "--headless=new", "--no-sandbox", "--disable-gpu",
		"--disable-dev-shm-usage", "--disable-background-networking", "--disable-component-update",
		"--no-first-run", "--disable-extensions", "--mute-audio",
		fmt.Sprintf("--window-size=%d,900", width),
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
	t.Cleanup(func() { t.Logf("hub log at close:\n%.6000s", hubLog.String()) })
	deadline := time.Now().Add(170 * time.Second)
	var raw []byte
	for time.Now().Before(deadline) {
		time.Sleep(500 * time.Millisecond)
		rmu.Lock()
		raw = append([]byte(nil), latest...)
		rmu.Unlock()
		if len(raw) == 0 {
			continue
		}
		var peek confirmReport
		if json.Unmarshal(raw, &peek) != nil {
			continue
		}
		for _, s := range peek.Steps {
			switch s {
			case "done", "finished", "no-row", "no-tab", "no-current", "no-dialog":
				deadline = time.Time{} // the terminal report has landed
			}
		}
	}
	if len(raw) == 0 {
		t.Fatalf("the driver never reported in 170 s.\nchromium:\n%.2000s\nhub:\n%.3000s", chromeOut.String(), hubLog.String())
	}
	t.Logf("driver posts: %d", posts)
	var rep confirmReport
	if err := json.Unmarshal(raw, &rep); err != nil {
		t.Fatalf("report %q: %v", raw, err)
	}

	t.Logf("mode %s: %s", sc.Mode, raw)
	if len(rep.Errs) != 0 {
		t.Errorf("the page threw: %v", rep.Errs)
	}
	return rep
}

// The shelf entry the live roads install: caps = all nine owner bits, the exact
// shape that blanked on the device (orb_net.c's caps[40]) and that must never
// read as silence on this dialog.
const (
	confirmSlug     = "probe"
	confirmMAC      = "a1b2c3d4e5f7" // the identity the fake's state reports and the row binds on
	confirmFW       = "v1.9.16"      // versioned firmware: the hub gates library installs below v1.2.30
	confirmShelfVer = "v9.9.9"       // the shelf copy's stamp; a card seed carries it too, so the row's
	// press stays Install — an older card copy would correctly offer
	// Update, and an Update runs the hub's bytes, not the card's file
	confirmAllCap = uint32(0x1FF0) // power, net, sd_read, themes, sound, location, ring, press, photos
)

// TestInstallConfirmDialogQuotesShelfCaps: the Apps face asks, the dialog names
// every cap of the shelf file, the Yes rides the run to its end, and the hub's
// own install door opened exactly for that slug.
func TestInstallConfirmDialogQuotesShelfCaps(t *testing.T) {
	orb := orbfake.New()
	orb.SetAddress("a1b2c3d4e5f7", "127.0.0.1")
	orb.SetState("connected")
	s, counts := confirmHub(t, orb, map[string]uint32{confirmSlug: confirmAllCap})
	rep := runConfirm(t, s, confirmScenario{Mode: "shelf-confirm", Slug: confirmSlug}, 0)
	if !strings.HasPrefix(rep.DialogTitle, "Confirm Install") || !strings.Contains(rep.DialogTitle, "Probe") {
		t.Errorf(`title = %q, want it to open "Confirm Install" and name the app`, rep.DialogTitle)
	}
	for _, want := range []string{"uses the network", "lights the ring around the glass", "shows your photos", ", and "} {
		if !strings.Contains(rep.DialogBody, want) {
			t.Errorf("the dialog must name every shelf cap (%q missing) — the run moves this file: %q", want, rep.DialogBody)
		}
	}
	if !rep.ProgressOpened {
		t.Error("the confirmed run must open the progress panel")
	}
	if !strings.Contains(rep.RowNote, "installed "+confirmShelfVer) {
		t.Errorf(`the run's row must end wearing the chip "installed %s", got %q`, confirmShelfVer, rep.RowNote)
	}
	if counts.postCount("/api/v1/apps/install") < 1 {
		t.Errorf("the confirmed press must reach the orb's install door; orb calls:\n%s", counts.log())
	}
}

// TestInstallConfirmCancelLeaksNoByte: No leaves the dialog closed, the panel
// shut, the row saying the press was declined, and the wire untouched — no POST
// to any orb door, from this hub or through it.
func TestInstallConfirmCancelLeaksNoByte(t *testing.T) {
	orb := orbfake.New()
	orb.SetAddress("a1b2c3d4e5f7", "127.0.0.1")
	orb.SetState("connected")
	s, counts := confirmHub(t, orb, map[string]uint32{confirmSlug: confirmAllCap})
	rep := runConfirm(t, s, confirmScenario{Mode: "shelf-cancel", Slug: confirmSlug, Deny: true}, 0)
	if !strings.HasPrefix(rep.DialogTitle, "Confirm Install") {
		t.Fatalf("the cancel road needs the dialog up to decline it; steps %v title %q", rep.Steps, rep.DialogTitle)
	}
	if !rep.DialogGone {
		t.Error("the decline must close the dialog")
	}
	if rep.ProgressOpened {
		t.Error("the cancel must not open the progress panel: the ask happens before fpOpen")
	}
	if n := counts.postCount("/api/v1/apps"); n != 0 {
		t.Errorf("a declined press wrote %d POST(s) to the orb:\n%s", n, counts.log())
	}
	if !strings.Contains(rep.RowNote, "install not started") {
		t.Errorf(`the row note must say "install not started" — declined, not failed — got %q`, rep.RowNote)
	}
}

// TestUpdatePressQuotesShelfCaps: the dial runs v1.0.0 asking only for the
// network; the shelf holds v9.9.9 asking for all nine. The Update press approves
// the SHELF file, and its dialog must quote the shelf, not the slot.
func TestUpdatePressQuotesShelfCaps(t *testing.T) {
	orb := orbfake.New().WithCardApps(orbfake.CardApp{
		Stem: confirmSlug, Slug: confirmSlug, Title: "Probe",
		Installed: true, Version: "v1.0.0", Caps: 0x10,
	})
	orb.SetAddress("a1b2c3d4e5f7", "127.0.0.1")
	orb.SetState("connected")
	s, counts := confirmHub(t, orb, map[string]uint32{confirmSlug: confirmAllCap})
	rep := runConfirm(t, s, confirmScenario{Mode: "update-press", Slug: confirmSlug}, 0)
	if !strings.HasPrefix(rep.DialogTitle, "Confirm Install") {
		t.Fatalf("steps %v title %q", rep.Steps, rep.DialogTitle)
	}
	for _, want := range []string{"lights the ring around the glass", "shows your photos", "reads files on the orb's card"} {
		if !strings.Contains(rep.DialogBody, want) {
			t.Errorf("the Update dialog must quote the shelf's caps (%q missing): %q", want, rep.DialogBody)
		}
	}
	if counts.postCount("/api/v1/apps/install") < 1 {
		t.Errorf("the confirmed Update must reach the install door; orb calls:\n%s", counts.log())
	}
}

// TestCardInstallDisclosureQuotesTheCardFile: with a readable card copy the run
// installs THAT file, so the dialog quotes the card's caps and not the shelf's —
// and a card file declaring nothing gets the empty sentence, which is the one
// time that sentence is honest.
func TestCardInstallDisclosureQuotesTheCardFile(t *testing.T) {
	t.Run("card-names-its-caps", func(t *testing.T) {
		orb := orbfake.New().WithCardApps(orbfake.CardApp{
			Stem: confirmSlug, Slug: confirmSlug, Title: "Probe", Caps: 0x30, Version: confirmShelfVer,
		})
		orb.SetAddress("a1b2c3d4e5f7", "127.0.0.1")
		orb.SetState("connected")
		s, _ := confirmHub(t, orb, map[string]uint32{confirmSlug: confirmAllCap})
		rep := runConfirm(t, s, confirmScenario{Mode: "card-caps", Slug: confirmSlug, Deny: true}, 0)
		if !strings.Contains(rep.DialogBody, "uses the network") {
			t.Errorf("the card's caps must show: %q", rep.DialogBody)
		}
		if strings.Contains(rep.DialogBody, "shows your photos") {
			t.Errorf(`the shelf's caps must NOT show for a card run ("shows your photos" is shelf-only): %q`, rep.DialogBody)
		}
	})
	t.Run("card-declares-nothing", func(t *testing.T) {
		orb := orbfake.New().WithCardApps(orbfake.CardApp{
			Stem: confirmSlug, Slug: confirmSlug, Title: "Probe", Caps: 0x0, Version: confirmShelfVer,
		})
		orb.SetAddress("a1b2c3d4e5f7", "127.0.0.1")
		orb.SetState("connected")
		s, _ := confirmHub(t, orb, map[string]uint32{confirmSlug: confirmAllCap})
		rep := runConfirm(t, s, confirmScenario{Mode: "card-empty", Slug: confirmSlug, Deny: true}, 0)
		if !strings.Contains(rep.DialogBody, "uses nothing beyond its own screen") {
			t.Errorf(`caps:"" is an honest empty disclosure and must read "%s": %q`,
				"uses nothing beyond its own screen", rep.DialogBody)
		}
	})
}

// TestConfirmDialogFitsNarrowAndWide: all nine caps named, the longest body this
// dialog can carry, measured with the two decision buttons inside the viewport
// and no horizontal scroll — at the narrowest phone width the hub serves and at
// a normal desktop width (v1.9.16's topbar-fit lesson: measure the content, not
// the chrome).
func TestConfirmDialogFitsNarrowAndWide(t *testing.T) {
	for _, width := range []int{500, 800} { // 500: the narrowest window headless Chromium makes, under the dialog's 340 px floor
		t.Run(fmt.Sprint(width), func(t *testing.T) {
			orb := orbfake.New()
			orb.SetAddress("a1b2c3d4e5f7", "127.0.0.1")
			orb.SetState("connected")
			orb.SetFirmware(confirmFW)
			orb.SetFirmware(confirmFW)
			s, _ := confirmHub(t, orb, map[string]uint32{confirmSlug: confirmAllCap})
			rep := runConfirm(t, s, confirmScenario{Mode: "shelf-cancel", Slug: confirmSlug, Deny: true}, width)
			if rep.Width != width {
				t.Fatalf("the window came up %d px wide, not %d", rep.Width, width)
			}
			if !strings.Contains(rep.DialogBody, "shows your photos") {
				t.Fatalf("this road must carry the all-caps dialog: %q", rep.DialogBody)
			}
			if !rep.BoxOK {
				t.Errorf("at %d px the Confirm and Cancel buttons must both sit inside the viewport", width)
			}
			if !rep.NoScroll {
				t.Errorf("at %d px an all-caps dialog must not push the page into horizontal scroll", width)
			}
		})
	}
}

// confirmScenario is one driver mission, fetched by the injected script.
type confirmScenario struct {
	Mode string `json:"mode"` // shelf-confirm | shelf-cancel | card-caps | card-empty | update-press
	Slug string `json:"slug"` // the row whose button is pressed
	Deny bool   `json:"deny"` // the cancel road answers the dialog No
	Pick bool   `json:"pick"` // open the fleet card first: the page needs an orb in hand
}

type confirmReport struct {
	Steps          []string `json:"steps"`
	Errs           []string `json:"errors"`
	DialogTitle    string   `json:"dialogTitle"`
	DialogBody     string   `json:"dialogBody"`
	ProgressOpened bool     `json:"progressOpened"`
	DialogGone     bool     `json:"dialogGone"`
	RowNote        string   `json:"rowNote"`
	BoxOK          bool     `json:"boxOK"`
	NoScroll       bool     `json:"noScroll"`
	Width          int      `json:"width"`
}

// confirmShelfApp writes one real .orbapp onto the hub's shelf through
// tools/orbapp.py's sanctioned writer, with the caps bits the test names.
// (unrequested: the live dialog quotes the SHELF file's caps, so the test hub
// needs a real parseable container on its shelf; the fake cannot fake itself.
// The writer's header CRC is the same one the hub's ParseApp checks.)
func confirmShelfApp(t *testing.T, dir, slug, title string, caps uint32, version string) {
	t.Helper()
	if _, err := exec.LookPath("python3"); err != nil {
		t.Skip("python3 writes the shelf container; not on the path")
	}
	script := `
import sys
sys.path.insert(0, "../../tools")
import orbapp
out, slug, title, caps, version = sys.argv[1:6]
orbapp.write_container(out, slug, title, caps=int(caps), version=version)
`
	cmd := exec.Command("python3", "-c", script,
		filepath.Join(dir, slug+".orbapp"), slug, title, fmt.Sprint(caps), version)
	if b, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("writing shelf %s: %v\n%s", slug, err, b)
	}
}

type countedOrb struct {
	mu    sync.Mutex
	posts map[string]int
	calls []string
}

func (c *countedOrb) hit(method, path string) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if method == http.MethodPost {
		c.posts[path]++
	}
	c.calls = append(c.calls, method+" "+path)
}

func (c *countedOrb) postCount(prefix string) int {
	c.mu.Lock()
	defer c.mu.Unlock()
	n := 0
	for p, k := range c.posts {
		if strings.HasPrefix(p, prefix) {
			n += k
		}
	}
	return n
}

func (c *countedOrb) log() string {
	c.mu.Lock()
	defer c.mu.Unlock()
	return strings.Join(c.calls, "\n")
}

// confirmHub wires a hub to a recording, counting orbfake exactly the way
// fakeOrbHubWith does (same client fan, same learned address) and adds the two
// things the cancel road needs: a per-path POST counter and the call log.
func confirmHub(t *testing.T, orb *orbfake.Orb, shelfApps map[string]uint32) (*Server, *countedOrb) {
	t.Helper()
	qg := cycleQuietGrace
	cycleQuietGrace = 30 * time.Millisecond
	t.Cleanup(func() { cycleQuietGrace = qg })
	// Every live road's board carries a versioned firmware — the hub gates a library
	// install below v1.2.30 — and developer mode, because the shelf container these
	// roads install is written by tools/orbapp.py under no trust list: an unsigned
	// file is exactly what a dev-mode boot accepts and a locked one refuses, and the
	// dialog's promise is about the ask, not about the hub's signing policy.
	orb.SetFirmware(confirmFW)
	orb.SetDevMode(true)
	counts := &countedOrb{posts: map[string]int{}}
	recording := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		b, _ := io.ReadAll(r.Body)
		counts.hit(r.Method, r.URL.Path)
		r.Body = io.NopCloser(bytes.NewReader(b))
		r.ContentLength = int64(len(b))
		orb.ServeHTTP(w, r)
	})
	osrv := httptest.NewServer(recording)
	t.Cleanup(osrv.Close)
	hp := strings.TrimPrefix(osrv.URL, "http://")
	i := strings.LastIndex(hp, ":")
	host, port := hp[:i], hp[i+1:]
	s := newHub()
	s.device = orbnet.NewClient(2 * time.Second)
	s.device.DevicePort = port
	s.ota = orbnet.NewClient(2 * time.Second)
	s.ota.DevicePort = port
	s.preview = orbnet.NewClient(2 * time.Second)
	s.preview.DevicePort = port
	s.orb = orbnet.NewClient(2 * time.Second)
	s.orb.DevicePort = port
	s.gate = orbnet.NewDialGate()
	s.warm = orbnet.NewGatedStreamClient(specListBudget, 2*time.Second, s.gate, orbnet.ClassBackground)
	s.warm.DevicePort = port
	s.grants.learn(host)
	// The grant makes the address dialable; the fleet's card only appears with an
	// announcement behind it, which is how a real board earns its row. Planting one is
	// what puts the fake on the landing screen, so the driver can take it in hand the
	// way an operator does — the same fold orbfleet's own tests drive.
	prt, err := strconv.Atoi(port)
	if err != nil {
		t.Fatalf("test orb port %q: %v", port, err)
	}
	if _, err := s.fleet.Observe(orbfleet.Observation{MAC: confirmMAC, Instance: "orb-d4e5f7",
		IP: host, Port: uint16(prt), FW: "094fa22", State: "associated", At: time.Now()}); err != nil {
		t.Fatalf("planting the announcement: %v", err)
	}
	apps := t.TempDir()
	for slug, bits := range shelfApps {
		confirmShelfApp(t, apps, slug, strings.ToUpper(slug[:1])+slug[1:], bits, confirmShelfVer)
	}
	s.lib = &Library{AppsDir: apps, ThemesDir: t.TempDir()}
	return s, counts
}
