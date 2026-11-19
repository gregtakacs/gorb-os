package main

import (
	"bytes"
	"log"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestAppArgsCarriesAppModeFlags(t *testing.T) {
	args := appArgs("http://127.0.0.1:3779", "/cfg/orb-manager/browser-profile")
	want := []string{
		"--app=http://127.0.0.1:3779",
		"--user-data-dir=/cfg/orb-manager/browser-profile",
		"--no-first-run",
		"--no-default-browser-check",
		"--remote-debugging-port=0",
		appWindowGeometry,
	}
	for _, w := range want {
		if !containsString(args, w) {
			t.Errorf("appArgs missing %q in %v", w, args)
		}
	}
	// --class is the Linux/WSLg window label; it must not reach the Windows build.
	if runtime.GOOS == "windows" {
		if containsString(args, "--class="+appWindowClass) {
			t.Error("Windows build must not be passed --class")
		}
		return
	}
	if !containsString(args, "--class="+appWindowClass) {
		t.Errorf("appArgs missing --class in %v", args)
	}
}

// SA1b (ruling 58, as the owner clarified it): the app window runs Chromium's own
// background networking. SA1-4 had turned it off as part of cutting the hub off from the
// internet, and that part of the cut is undone — the rule the hub keeps is that it never
// contacts the design site, which is a rule about this binary's own dials, not about what
// the browser the operator already has does on its own account. Pinned as a set going the
// other way, for the same reason the set was pinned coming: a flag list is exactly the kind
// of thing that silently grows back. This is the app window only — the plain-tab "browser"
// mode opens the operator's own browser and speaks for neither.
func TestAppArgsLeaveTheBrowserSOwnNetworkingAlone(t *testing.T) {
	args := appArgs("http://127.0.0.1:3779", "/cfg/orb-manager/browser-profile")
	for _, w := range []string{
		"--disable-background-networking",
		"--disable-component-update",
		"--disable-domain-reliability",
		"--disable-client-side-phishing-detection",
		"--no-pings",
	} {
		if containsString(args, w) {
			t.Errorf("appArgs carries %q: the hub's rule is the design site, not the internet", w)
		}
	}
}

func TestAppArgsOmitsEmptyProfile(t *testing.T) {
	if got := appArgs("http://x", ""); hasPrefixIn(got, "--user-data-dir") {
		t.Errorf("empty profile must omit the flag, got %v", got)
	}
}

func TestProfileDirForNonExeCreatesLinuxDir(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("the config-dir behaviour under test is the Unix one")
	}
	cfg := t.TempDir()
	t.Setenv("XDG_CONFIG_HOME", cfg)
	got, err := profileDirFor("/usr/bin/chromium")
	if err != nil {
		t.Fatalf("profileDirFor: %v", err)
	}
	if want := filepath.Join(cfg, "orb-manager", "browser-profile"); got != want {
		t.Errorf("profile dir = %q, want %q", got, want)
	}
	if st, err := os.Stat(got); err != nil || !st.IsDir() {
		t.Errorf("profile dir was not created: %v", err)
	}
}

func TestProfileDirForOneOrbHubIsItsOwn(t *testing.T) {
	// Two dev hubs on one profile hand the second one's window to the first one's
	// browser, and the second hub then outlives its window (2026-11-04).
	if runtime.GOOS == "windows" {
		t.Skip("the config-dir behaviour under test is the Unix one")
	}
	cfg := t.TempDir()
	t.Setenv("XDG_CONFIG_HOME", cfg)
	prev := browserProfileOrb
	t.Cleanup(func() { browserProfileOrb = prev })
	browserProfileOrb = "44bd8d608088"
	got, err := profileDirFor("/usr/bin/chromium")
	if err != nil {
		t.Fatalf("profileDirFor: %v", err)
	}
	if want := filepath.Join(cfg, "orb-manager", "browser-profile-44bd8d608088"); got != want {
		t.Errorf("profile dir = %q, want %q", got, want)
	}
	browserProfileOrb = ""
	if got, _ := profileDirFor("/usr/bin/chromium"); got != filepath.Join(cfg, "orb-manager", "browser-profile") {
		t.Errorf("an every-orb hub moved off the shared profile: %q", got)
	}
}

func TestProfileDirForExeUsesWindowsShell(t *testing.T) {
	// chrome.exe from WSL cannot open a Linux path, so the profile must come
	// from the Windows shell's %LOCALAPPDATA%, not from os.UserConfigDir().
	if _, err := exec.LookPath("cmd.exe"); err != nil {
		t.Skip("no cmd.exe: not a WSL host")
	}
	got, err := profileDirFor("/mnt/c/Program Files/Google/Chrome/Application/chrome.exe")
	if err != nil {
		t.Fatalf("profileDirFor(exe): %v", err)
	}
	if !strings.HasSuffix(got, `\orb-manager\browser-profile`) {
		t.Errorf("windows profile dir = %q, want the \\orb-manager\\browser-profile suffix", got)
	}
	if len(got) < 3 || got[1] != ':' {
		t.Errorf("windows profile dir = %q, want a drive-letter path from %%LOCALAPPDATA%%", got)
	}
	if strings.HasPrefix(got, "/") || strings.Contains(got, "wsl.localhost") {
		t.Errorf("windows profile dir = %q, must be neither a Linux path nor a WSL UNC share", got)
	}
}

func TestFindBrowserPrefersPathThenWSLMount(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("discovery order under test is the Linux one")
	}
	dir := t.TempDir()
	t.Setenv("PATH", dir) // nothing installed on PATH
	if got := findBrowser(); got != "" && !fileExists(got) {
		t.Errorf("findBrowser returned a path that does not exist: %q", got)
	}
	chrome := filepath.Join(dir, "google-chrome")
	if err := os.WriteFile(chrome, []byte("#!/bin/sh\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	if got := findBrowser(); got != chrome {
		t.Errorf("findBrowser = %q, want the google-chrome just installed at %q", got, chrome)
	}
}

func TestLaunchAppWindowRejectsMissingBrowser(t *testing.T) {
	missing := filepath.Join(t.TempDir(), "not-a-browser")
	if _, err := launchAppWindow("http://127.0.0.1:1", missing); err == nil {
		t.Fatal("expected an error for a browser path that does not exist")
	}
	if _, err := launchAppWindow("http://127.0.0.1:1", "/nonexistent/chromium-does-not-exist"); err == nil {
		t.Fatal("expected an error when no browser can be found")
	}
}

// The lifetime rule is the subtle part: closing the window must shut the hub
// down, but a launcher that hands the URL to an already-running instance and
// returns at once must not. Both look like an exited child, so only the
// duration it stayed alive tells them apart.
func TestLaunchAppWindowSignalsCloseWhenWindowOutlivesGrace(t *testing.T) {
	done, err := launchAppWindow("http://127.0.0.1:9", writeStubBrowser(t, "sleep 4"))
	if err != nil {
		t.Fatalf("launchAppWindow: %v", err)
	}
	select {
	case <-done:
	case <-time.After(9 * time.Second):
		t.Fatal("window close was never signalled")
	}
}

func TestLaunchAppWindowKeepsServingWhenLauncherDetaches(t *testing.T) {
	done, err := launchAppWindow("http://127.0.0.1:9", writeStubBrowser(t, "true"))
	if err != nil { // returns at once: a hand-off, not a close
		t.Fatalf("launchAppWindow: %v", err)
	}
	select {
	case <-done:
		t.Fatal("a detaching launcher must not close the hub")
	case <-time.After(500 * time.Millisecond):
	}
}

func TestLaunchAppWindowPassesTheURLToTheBrowser(t *testing.T) {
	requireShStub(t)
	isolateBrowserEnv(t)
	dir := t.TempDir()
	argsFile := filepath.Join(dir, "args")
	stub := filepath.Join(dir, "browser")
	body := "#!/bin/sh\nprintf '%s\\n' \"$@\" > " + argsFile + "\nsleep 3.4\n"
	if err := os.WriteFile(stub, []byte(body), 0o755); err != nil {
		t.Fatal(err)
	}
	if _, err := launchAppWindow("http://127.0.0.1:4321", stub); err != nil {
		t.Fatalf("launchAppWindow: %v", err)
	}
	time.Sleep(700 * time.Millisecond)
	raw, err := os.ReadFile(argsFile)
	if err != nil {
		t.Fatalf("stub browser never recorded its args: %v", err)
	}
	got := string(raw)
	for _, want := range []string{"--app=http://127.0.0.1:4321", "--no-first-run", "--disable-sync"} {
		if !strings.Contains(got, want) {
			t.Errorf("browser args missing %q, got:\n%s", want, got)
		}
	}
}

// A stock Windows machine has Chrome in Program Files and nothing on PATH
// pointing at it, which is exactly the case the image-name LookPath misses.
// This runs on every OS: winBrowserCandidates is a pure function over the env
// table, so its Windows answer is checkable from Linux.
func TestWinBrowserCandidatesCoverTheStandardInstallRoots(t *testing.T) {
	env := map[string]string{
		"ProgramFiles": `C:\Program Files`,
		"LocalAppData": `C:\Users\greg\AppData\Local`,
	}
	got := winBrowserCandidates(func(k string) string { return env[k] })

	if len(got) != 4 {
		t.Fatalf("candidates = %v, want one Chrome and one Edge under each of the two roots", got)
	}
	// Each root contributes chrome.exe then msedge.exe, in the order the tables
	// are walked. The roots are matched as substrings because the separator the
	// joiner uses is the host's, and this check runs on Linux too.
	checks := []struct{ path, exe, root string }{
		{got[0], "chrome.exe", `C:\Program Files`},
		{got[1], "msedge.exe", `C:\Program Files`},
		{got[2], "chrome.exe", `AppData\Local`},
		{got[3], "msedge.exe", `AppData\Local`},
	}
	for _, c := range checks {
		if b := filepath.Base(c.path); b != c.exe {
			t.Errorf("candidate %q, want an executable named %s", c.path, c.exe)
		}
		if !strings.Contains(c.path, c.root) {
			t.Errorf("candidate %q does not sit under the %s install root", c.path, c.root)
		}
	}
	if c := winBrowserCandidates(func(string) string { return "" }); len(c) != 0 {
		t.Errorf("no install roots must yield no candidates, got %v", c)
	}
}

func TestIsWSLReadsItsEnv(t *testing.T) {
	t.Setenv("WSL_DISTRO_NAME", "Ubuntu")
	if !isWSL() {
		t.Error("WSL_DISTRO_NAME set must report WSL")
	}
}

// --- helpers ----------------------------------------------------------------

// requireShStub skips a test whose stand-in browser is a POSIX shell script.
// CreateProcess cannot exec a #!/bin/sh file, so on Windows the launch and
// lifetime behaviour these tests pin has no stub to drive. It is verified on the
// Linux/WSL side, which is where the hub launches Chrome from in practice; the
// Windows-only halves (install-dir discovery, the profile path, port locking)
// have their own tests that do run there.
func requireShStub(t *testing.T) {
	t.Helper()
	if runtime.GOOS == "windows" {
		t.Skip("stub browser is a /bin/sh script; Windows cannot exec it")
	}
}

// setTempDir points os.TempDir at a fresh dir so a test can inspect a file the
// hub writes there. Unix consults TMPDIR; Windows consults TMP then TEMP.
func setTempDir(t *testing.T) string {
	t.Helper()
	dir := t.TempDir()
	t.Setenv("TMPDIR", dir)
	t.Setenv("TMP", dir)
	t.Setenv("TEMP", dir)
	return dir
}

func writeStubBrowser(t *testing.T, scriptlet string) string {
	t.Helper()
	requireShStub(t)
	isolateBrowserEnv(t)
	p := filepath.Join(t.TempDir(), "stub-browser")
	if err := os.WriteFile(p, []byte("#!/bin/sh\n"+scriptlet+"\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	return p
}

// isolateBrowserEnv keeps a launch test out of the operator's real config dir
// (a non-.exe stub gets a profile path under UserConfigDir) and collapses the
// DevTools wait so the fallback path is exercised in milliseconds, not seconds.
func isolateBrowserEnv(t *testing.T) {
	t.Helper()
	t.Setenv("XDG_CONFIG_HOME", t.TempDir())
	d := time.Duration(2 * time.Millisecond)
	oldPoll, oldFirst := devtoolsPollEvery, devtoolsFirstWindow
	devtoolsPollEvery, devtoolsFirstWindow = d, 20*time.Millisecond
	t.Cleanup(func() { devtoolsPollEvery, devtoolsFirstWindow = oldPoll, oldFirst })
}

func containsString(hay []string, needle string) bool {
	for _, h := range hay {
		if h == needle {
			return true
		}
	}
	return false
}

func hasPrefixIn(hay []string, prefix string) bool {
	for _, h := range hay {
		if strings.HasPrefix(h, prefix) {
			return true
		}
	}
	return false
}

// --- DevTools window tracking -------------------------------------------------

func stubDevTools(t *testing.T, open func() bool) *httptest.Server {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/json/version":
			_, _ = w.Write([]byte(`{"Browser":"Stub"}`))
		case "/json/list":
			if !open() {
				_, _ = w.Write([]byte(`[{"type":"page","url":"http://elsewhere/"}]`))
				return
			}
			_, _ = w.Write([]byte(`[{"type":"page","url":"http://127.0.0.1:3779/web/"},` +
				`{"type":"service_worker","url":"http://127.0.0.1:3779/sw.js"}]`))
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	t.Cleanup(srv.Close)
	return srv
}

// An app's theme editor opens on the hub's own origin (/editor/<ip>/<app>/, D37; the
// hub-hosted /composer/ retired in D43). That page target must still count as our
// window being open, or the hub would shut down while the operator is mid-design and
// the editor's pushes would have nothing to talk to.
func TestWindowTrackerCountsTheEditorPageAsOurWindow(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/json/list" {
			_, _ = w.Write([]byte(`[{"type":"page","url":"http://127.0.0.1:3779/editor/192.168.2.34/clock/"}]`))
			return
		}
		_, _ = w.Write([]byte(`{"Browser":"Stub"}`))
	}))
	t.Cleanup(srv.Close)
	w := &windowTracker{c: srv.Client(), base: srv.URL, url: "http://127.0.0.1:3779"}
	open, err := w.windowOpen()
	if err != nil {
		t.Fatalf("windowOpen: %v", err)
	}
	if !open {
		t.Error("the editor page on the hub's own origin must keep the window alive")
	}
}

func TestWindowTrackerMatchesOnlyOurPageTarget(t *testing.T) {
	srv := stubDevTools(t, func() bool { return true })
	w := &windowTracker{c: srv.Client(), base: srv.URL, url: "http://127.0.0.1:3779"}
	open, err := w.windowOpen()
	if err != nil {
		t.Fatalf("windowOpen: %v", err)
	}
	if !open {
		t.Error("our page target must read as an open window")
	}
	// A different hub URL must not match, or one hub would watch another's window.
	other := &windowTracker{c: srv.Client(), base: srv.URL, url: "http://127.0.0.1:9999"}
	if open, _ := other.windowOpen(); open {
		t.Error("a target for another URL must not read as our window")
	}
}

func TestWaitForCloseReturnsWhenThePageTargetVanishes(t *testing.T) {
	var open atomic.Bool
	open.Store(true)
	srv := stubDevTools(t, open.Load)
	w := &windowTracker{c: srv.Client(), base: srv.URL, url: "http://127.0.0.1:3779"}
	done := make(chan error, 1)
	go func() { done <- waitForClose(w, 2*time.Millisecond) }()
	time.Sleep(30 * time.Millisecond)
	open.Store(false) // the operator closes the window
	select {
	case err := <-done:
		if err != nil {
			t.Fatalf("waitForClose = %v, want nil (a closed window)", err)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("waitForClose never returned after the target disappeared")
	}
}

func TestNewWindowTrackerReadsChromesPortFile(t *testing.T) {
	srv := stubDevTools(t, func() bool { return true })
	dir := t.TempDir()
	port := strings.TrimPrefix(srv.URL, "http://127.0.0.1:")
	if err := os.WriteFile(filepath.Join(dir, devtoolsPortFile), []byte(port+"\n/devtools/browser/abc\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	w := newWindowTracker(dir, "http://127.0.0.1:3779")
	if w == nil {
		t.Fatal("newWindowTracker = nil, want a tracker for the published port")
	}
	if !w.alive() {
		t.Error("an answering endpoint must report alive")
	}
	if open, err := w.windowOpen(); err != nil || !open {
		t.Errorf("windowOpen = %v, %v; want true, nil", open, err)
	}
}

func TestNewWindowTrackerRejectsUnusablePortFiles(t *testing.T) {
	for _, body := range []string{"", "not-a-port\n", "0\n", "99999\n"} {
		dir := t.TempDir()
		if err := os.WriteFile(filepath.Join(dir, devtoolsPortFile), []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
		if w := newWindowTracker(dir, "http://x"); w != nil {
			t.Errorf("newWindowTracker for %q = non-nil, want nil", body)
		}
	}
	if w := newWindowTracker("", "http://x"); w != nil {
		t.Error("no profile dir must yield no tracker")
	}
}

func TestAwaitOpenReadsChromesPortFile(t *testing.T) {
	srv := stubDevTools(t, func() bool { return true })
	dir := t.TempDir()
	port := strings.TrimPrefix(srv.URL, "http://127.0.0.1:")
	if err := os.WriteFile(filepath.Join(dir, devtoolsPortFile), []byte(port+"\n/devtools/browser/abc\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	w := awaitOpen(dir, "http://127.0.0.1:3779", 2*time.Second, 2*time.Millisecond)
	if w == nil {
		t.Fatal("awaitOpen = nil, want a tracker for the published port and page")
	}
	if !w.alive() {
		t.Error("an answering endpoint must report alive")
	}
	if open, err := w.windowOpen(); err != nil || !open {
		t.Errorf("windowOpen = %v, %v; want true, nil", open, err)
	}
}

func TestAwaitOpenDiscardsAStalePortFile(t *testing.T) {
	dir := t.TempDir()
	// A port nothing listens on: the browser that wrote it is long gone.
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	port := strconv.Itoa(ln.Addr().(*net.TCPAddr).Port)
	_ = ln.Close()
	file := filepath.Join(dir, devtoolsPortFile)
	if err := os.WriteFile(file, []byte(port+"\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if w := awaitOpen(dir, "http://127.0.0.1:3779", 30*time.Millisecond, 2*time.Millisecond); w != nil {
		t.Fatal("a dead browser's port must not be trusted")
	}
	if _, err := os.Stat(file); err == nil {
		t.Error("the stale port file must be removed so a live browser can republish")
	}
}

func TestAwaitOpenTimesOutWhenThePageNeverAppears(t *testing.T) {
	dir := t.TempDir()
	srv := stubDevTools(t, func() bool { return false }) // endpoint answers, no page for us
	port := strings.TrimPrefix(srv.URL, "http://127.0.0.1:")
	if err := os.WriteFile(filepath.Join(dir, devtoolsPortFile), []byte(port+"\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if w := awaitOpen(dir, "http://127.0.0.1:3779", 30*time.Millisecond, 2*time.Millisecond); w != nil {
		t.Fatal("awaitOpen must not return a tracker for a URL with no page target")
	}
}

// The WSL reality: chrome.exe hands the URL to a running browser, the launcher
// dies at once, and the window lives in a process we never started. The DevTools
// page target is the only handle on it — and closing that window must still
// shut the hub down, which is exactly what the old child-only design missed.
func TestLaunchAppWindowWatchesTheHandedOffWindow(t *testing.T) {
	isolateBrowserEnv(t)
	var open atomic.Bool
	open.Store(true)
	srv := stubDevTools(t, open.Load)

	// Chrome would publish into the profile dir; plant the port file there
	// BEFORE the launch so awaitOpen finds the endpoint the moment it starts.
	cfg, _ := os.UserConfigDir()
	profile := filepath.Join(cfg, filepath.FromSlash(browserProfileRel))
	if err := os.MkdirAll(profile, 0o700); err != nil {
		t.Fatal(err)
	}
	port := strings.TrimPrefix(srv.URL, "http://127.0.0.1:")
	if err := os.WriteFile(filepath.Join(profile, devtoolsPortFile), []byte(port+"\n"), 0o600); err != nil {
		t.Fatalf("plant port file: %v", err)
	}

	// Child exits immediately (a hand-off), so only the page target can decide.
	done, err := launchAppWindow("http://127.0.0.1:3779", writeStubBrowserNoIsolate(t, "true"))
	if err != nil {
		t.Fatalf("launchAppWindow: %v", err)
	}
	select {
	case <-done:
		t.Fatal("hub closed while the page target was still open")
	case <-time.After(150 * time.Millisecond):
	}

	open.Store(false) // the operator closes the handed-off window
	select {
	case <-done:
	case <-time.After(5 * time.Second):
		t.Fatal("hub never shut down after the watched page target vanished")
	}
}

// A detached launcher with NOTHING to watch (no endpoint, no page) must keep
// the hub serving — shutting down on a guess would kill a working hub.
func TestLaunchAppWindowDetachedAndUnwatchableKeepsServing(t *testing.T) {
	isolateBrowserEnv(t)
	done, err := launchAppWindow("http://127.0.0.1:3779", writeStubBrowserNoIsolate(t, "true"))
	if err != nil {
		t.Fatalf("launchAppWindow: %v", err)
	}
	select {
	case <-done:
		t.Fatal("an unwatchable detach must not close the hub")
	case <-time.After(2 * time.Second):
	}
}

// A Chromium-family browser narrates its own startup: under WSL a chrome.exe
// prints dozens of named-pipe "Access is denied" and GCM lines unrelated to the
// hub. Inheriting the hub's stderr buried the hub's own one-line story under
// them, so a healthy run looked broken. The narration belongs in a file.
func TestAppWindowKeepsBrowserNoiseOutOfTheHubLog(t *testing.T) {
	dir := setTempDir(t)

	var hubLog bytes.Buffer
	old := log.Writer()
	log.SetOutput(&hubLog)
	t.Cleanup(func() { log.SetOutput(old) })

	const noise = "Failed to open named pipe server process 20688: Access is denied. (0x5)"
	// sleep 4 so the child outlives detachGrace: an early exit would read as a
	// hand-off to a running browser and the hub would keep serving forever.
	stub := writeStubBrowser(t, "echo '"+noise+"' >&2; sleep 4")
	done, err := launchAppWindow("http://127.0.0.1:3779", stub)
	if err != nil {
		t.Fatalf("launchAppWindow: %v", err)
	}
	select {
	case <-done:
	case <-time.After(9 * time.Second):
		t.Fatal("window close was never signalled")
	}

	raw, err := os.ReadFile(filepath.Join(dir, browserLogName))
	if err != nil {
		t.Fatalf("browser log: %v", err)
	}
	if !strings.Contains(string(raw), noise) {
		t.Errorf("browser stderr missing from %s: %q", browserLogName, raw)
	}
	if strings.Contains(hubLog.String(), noise) {
		t.Errorf("browser chatter leaked into the hub log:\n%s", hubLog.String())
	}
	if !strings.Contains(hubLog.String(), browserLogName) {
		t.Errorf("startup line does not tell the operator where the browser log is:\n%s", hubLog.String())
	}
}

func writeStubBrowserNoIsolate(t *testing.T, scriptlet string) string {
	t.Helper()
	requireShStub(t)
	p := filepath.Join(t.TempDir(), "stub-browser")
	if err := os.WriteFile(p, []byte("#!/bin/sh\n"+scriptlet+"\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	return p
}

// The lost-prompt regression (bench, 2026-10-15). The window appeared LATE, and a watcher
// that had already given up on its first probe never noticed. The hub kept serving a window
// it could not see close, so closing that window left an orphan holding the terminal. An
// empty first round is one round, not a verdict: a window that shows up afterwards must
// still be watched, and must still be able to shut the hub down.
func TestLaunchAppWindowFollowsAWindowThatAppearsLate(t *testing.T) {
	isolateBrowserEnv(t)
	var open atomic.Bool // no page target yet: chrome is up, the window is not
	srv := stubDevTools(t, open.Load)

	cfg, _ := os.UserConfigDir()
	profile := filepath.Join(cfg, filepath.FromSlash(browserProfileRel))
	if err := os.MkdirAll(profile, 0o700); err != nil {
		t.Fatal(err)
	}
	port := strings.TrimPrefix(srv.URL, "http://127.0.0.1:")

	// Launch with the endpoint unpublished: the first rounds come up empty, and the
	// launcher exits at once (a hand-off), so only a later round can save this hub.
	done, err := launchAppWindow("http://127.0.0.1:3779", writeStubBrowserNoIsolate(t, "true"))
	if err != nil {
		t.Fatalf("launchAppWindow: %v", err)
	}
	select {
	case <-done:
		t.Fatal("the hub shut down while it had only failed to find the window")
	case <-time.After(300 * time.Millisecond):
	}

	// Chrome finally publishes the endpoint, and the window appears.
	if err := os.WriteFile(filepath.Join(profile, devtoolsPortFile), []byte(port+"\n"), 0o600); err != nil {
		t.Fatalf("plant late port file: %v", err)
	}
	open.Store(true)
	time.Sleep(200 * time.Millisecond) // let a round attach

	// The operator closes that window. Only an attached watcher can now close the hub.
	open.Store(false)
	select {
	case <-done:
	case <-time.After(5 * time.Second):
		t.Fatal("a late window was never watched: the hub outlived it and orphaned the terminal")
	}
}

// --- the belt: a blind watcher must not keep the hub alive forever ---------
//
// The unwatchable branch is deliberate: a hub that cannot see its window must
// not guess it closed. But "cannot see it" has a terminus nobody wrote down
// until a hub ran for a week after its window was closed — the hand-off case,
// where the browser process we spawned died at once and the real window lives
// somewhere DevTools never published. The page is the last witness: while it is
// open it asks the hub for something every 10 s, and it stops the moment the
// window goes away. These tests drive that witness by hand.

func TestBlindWatchShutsDownOnceThePageGoesQuiet(t *testing.T) {
	isolateBrowserEnv(t)
	oldProbe, oldAfter, oldPoll := pageGoneProbe, blindQuitAfter, blindQuitPoll
	oldFirst, oldEvery := devtoolsFirstWindow, devtoolsPollEvery
	t.Cleanup(func() {
		pageGoneProbe, blindQuitAfter, blindQuitPoll = oldProbe, oldAfter, oldPoll
		devtoolsFirstWindow, devtoolsPollEvery = oldFirst, oldEvery
	})
	devtoolsFirstWindow, devtoolsPollEvery = 60*time.Millisecond, 10*time.Millisecond
	blindQuitAfter, blindQuitPoll = 40*time.Millisecond, 20*time.Millisecond

	// The window was never watchable and the page has stopped asking.
	var n int64
	pageGoneProbe = func() time.Duration {
		return time.Duration(atomic.AddInt64(&n, 1)) * time.Second
	}
	done, err := launchAppWindow("http://127.0.0.1:3779", writeStubBrowserNoIsolate(t, "true"))
	if err != nil {
		t.Fatalf("launchAppWindow: %v", err)
	}
	select {
	case <-done:
	case <-time.After(5 * time.Second):
		t.Fatal("a hub blind to its window over a silent page must shut down")
	}
}

// A lively page — any browser at all, on any machine — keeps the hub serving.
// This is the test that keeps the belt from becoming a timeout on a healthy
// hub, and it is why the belt reads the page rather than the clock alone.
func TestBlindWatchKeepsServingWhileThePageStillAsks(t *testing.T) {
	isolateBrowserEnv(t)
	oldProbe, oldAfter, oldPoll := pageGoneProbe, blindQuitAfter, blindQuitPoll
	oldFirst, oldEvery := devtoolsFirstWindow, devtoolsPollEvery
	t.Cleanup(func() {
		pageGoneProbe, blindQuitAfter, blindQuitPoll = oldProbe, oldAfter, oldPoll
		devtoolsFirstWindow, devtoolsPollEvery = oldFirst, oldEvery
	})
	devtoolsFirstWindow, devtoolsPollEvery = 60*time.Millisecond, 10*time.Millisecond
	blindQuitAfter, blindQuitPoll = 40*time.Millisecond, 20*time.Millisecond
	pageGoneProbe = func() time.Duration { return 0 }

	done, err := launchAppWindow("http://127.0.0.1:3779", writeStubBrowserNoIsolate(t, "true"))
	if err != nil {
		t.Fatalf("launchAppWindow: %v", err)
	}
	select {
	case <-done:
		t.Fatal("a page that is still asking must keep the hub up")
	case <-time.After(600 * time.Millisecond):
	}
}

// A sleep/resume reads as one long silence followed by fresh beats. The belt
// counts a streak of confirmed-silent polls and restarts it at the first fresh
// reading, so the wake's heartbeat lands well inside the streak and the hub
// survives its own laptop. The stale phase must be SHORTER than the streak the
// belt needs — that is the whole defence, and the test says it in numbers.
func TestBlindWatchWakesWithThePageInsteadOfKillingIt(t *testing.T) {
	isolateBrowserEnv(t)
	oldProbe, oldAfter, oldPoll, oldStreak := pageGoneProbe, blindQuitAfter, blindQuitPoll, blindQuitStreak
	oldFirst, oldEvery := devtoolsFirstWindow, devtoolsPollEvery
	t.Cleanup(func() {
		pageGoneProbe, blindQuitAfter, blindQuitPoll, blindQuitStreak = oldProbe, oldAfter, oldPoll, oldStreak
		devtoolsFirstWindow, devtoolsPollEvery = oldFirst, oldEvery
	})
	devtoolsFirstWindow, devtoolsPollEvery = 60*time.Millisecond, 10*time.Millisecond
	blindQuitAfter, blindQuitPoll = 40*time.Millisecond, 20*time.Millisecond
	blindQuitStreak = 8

	var beats int64
	pageGoneProbe = func() time.Duration {
		if atomic.AddInt64(&beats, 1) <= 3 {
			return time.Hour // the long sleep, seen three times
		}
		return 0 // woke up: the heartbeat is back, and stays back
	}
	done, err := launchAppWindow("http://127.0.0.1:3779", writeStubBrowserNoIsolate(t, "true"))
	if err != nil {
		t.Fatalf("launchAppWindow: %v", err)
	}
	select {
	case <-done:
		t.Fatal("the hub died while its page was asking again")
	case <-time.After(time.Second):
	}
}

// No probe wired (the headless and plain-tab paths, and every test that never
// sets one): the belt must stay out of the way entirely.
func TestBlindWatchInactiveWithoutProbe(t *testing.T) {
	isolateBrowserEnv(t)
	oldProbe, oldAfter, oldPoll := pageGoneProbe, blindQuitAfter, blindQuitPoll
	oldFirst, oldEvery := devtoolsFirstWindow, devtoolsPollEvery
	t.Cleanup(func() {
		pageGoneProbe, blindQuitAfter, blindQuitPoll = oldProbe, oldAfter, oldPoll
		devtoolsFirstWindow, devtoolsPollEvery = oldFirst, oldEvery
	})
	pageGoneProbe = nil
	devtoolsFirstWindow, devtoolsPollEvery = 60*time.Millisecond, 10*time.Millisecond
	blindQuitAfter, blindQuitPoll = 20*time.Millisecond, 10*time.Millisecond
	done, err := launchAppWindow("http://127.0.0.1:3779", writeStubBrowserNoIsolate(t, "true"))
	if err != nil {
		t.Fatalf("launchAppWindow: %v", err)
	}
	select {
	case <-done:
		t.Fatal("an unwired belt must never fire")
	case <-time.After(400 * time.Millisecond):
	}
}

// The page-traffic belt reads the server's own clock: how long since anything
// arrived from a browser. Two rules the tests pin, because both directions have
// a failure behind them.
func TestAnInboundRequestIsTheWitnessTheBlindWatcherLacks(t *testing.T) {
	s := newHub()
	// Nothing has arrived yet: that is not silence, it is no evidence, and the
	// belt must not fire on an absence it never saw begin. A hub whose browser
	// never loaded (offline Wi-Fi, a laptop mid-sleep) has no closed window to
	// honour, and the old behaviour — serve forever — is the safe one.
	if s.pageQuiet() != 0 {
		t.Fatalf("a hub with no inbound traffic reports quiet %v, want unwitnessed", s.pageQuiet())
	}
	hit := false
	inner := http.HandlerFunc(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { hit = true }))
	rec := httptest.NewRecorder()
	s.log(inner).ServeHTTP(rec, httptest.NewRequest("GET", "/api/v1/status", nil))
	if !hit {
		t.Fatal("the middleware stopped passing requests through")
	}
	q := s.pageQuiet()
	if q <= 0 || q > time.Second {
		t.Fatalf("an inbound request did not register as the page asking: %v", q)
	}
}
