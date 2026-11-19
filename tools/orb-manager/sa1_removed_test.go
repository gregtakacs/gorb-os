package main

// SA1 steps 2 and 3: the Go doors that reached a design site are gone.
//
// Step 2 took the store read and its add door (A1), the Updates list and its three refusals (G3),
// the release check's cached verdict, and the theme adoption doors. Step 3 takes the rest of the
// design-site surface with it: import by link, the bundle, keep, the inbox, the hub connect,
// the connect link-status, designs, disconnect, the asset doors, the upload door and the theme
// replace sidecar.
//
// This test is about the ABSENCE, written on the wire rather than in a comment: each dead path is
// sent to the same mux a browser reaches, with a valid control credential on the control port and
// a valid editor token on the editor port, so a 404 can mean only one thing — no route answers —
// and not the 401/403 a live door behind requireControl or requireToken would give. The state-file
// and legacy-sidecar consequences of the same removals live in state_test.go and library_test.go.

import (
	"flag"
	"io"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"
)

// deadControl is every path the removed handlers used to answer on the control port, with a
// method each one's old handler accepted — a revived route that answered only the other verb
// would still be caught here.
var deadControl = []struct {
	why    string
	method string
	path   string
}{
	{"the Get apps store read", http.MethodGet, "/api/site/apps"},
	{"the store read's add door", http.MethodPost, "/api/site/apps/add"},
	{"the Updates list", http.MethodGet, "/api/updates"},
	{"the Updates skip refusal", http.MethodPost, "/api/updates/skip"},
	{"the Updates keep refusal", http.MethodPost, "/api/updates/keep"},
	{"the Updates apply refusal", http.MethodPost, "/api/updates/apply"},
	{"the release check's cached verdict", http.MethodGet, "/api/release/latest"},
	{"the theme list", http.MethodGet, "/api/site/orb-themes"},
	{"the theme adoption", http.MethodPost, "/api/site/orb-themes/adopt"},
	{"the import-by-link door", http.MethodPost, "/api/site/import"},
	{"the full-bundle door", http.MethodGet, "/api/site/bundle"},
	{"the keep door", http.MethodPost, "/api/site/keep"},
	{"the hub connect door", http.MethodPost, "/api/site/connect"},
	{"the connect status read", http.MethodGet, "/api/site/connect/status"},
	{"the designs list", http.MethodGet, "/api/site/designs"},
	{"the hub disconnect", http.MethodPost, "/api/site/disconnect"},
	{"the Upload door", http.MethodPost, "/api/upload"},
	{"the local designs list", http.MethodGet, "/api/local/designs"},
	{"the inbox list", http.MethodGet, "/api/site/inbox"},
	{"the inbox add door", http.MethodPost, "/api/site/inbox/add"},
	{"the inbox dismiss door", http.MethodPost, "/api/site/inbox/dismiss"},
}

// deadEditor is the same surface on the editor port, where the Open and Keep doors of the old
// asset path used to answer an authenticated editor.
var deadEditor = []struct {
	why    string
	method string
	path   string
}{
	{"the editor bundle door", http.MethodGet, "/api/site/bundle"},
	{"the editor keep door", http.MethodPost, "/api/site/keep"},
	{"the editor asset list", http.MethodGet, "/api/assets"},
	{"the editor single asset", http.MethodGet, "/api/asset"},
}

// driveDeadPaths sends every case at a hub whose library resolves to a temp dir, so nothing here
// could reach a network: a dead route never gets that far, but a revived one must fail on the mux,
// not the wire. gateEditorCall sends a valid editor token and Origin for the slug itself;
// gateControlCall is handed a valid control credential. Either way a live door would answer
// something other than a bare 404.
func driveDeadPaths(t *testing.T, dead []struct {
	why    string
	method string
	path   string
}, onEditorPort bool) {
	t.Helper()
	s := newHub()
	s.statePath = filepath.Join(t.TempDir(), "state.json")
	for _, d := range dead {
		var rec *httptest.ResponseRecorder
		if onEditorPort {
			rec = gateEditorCall(t, s, "clock", d.method, d.path, nil, nil)
		} else {
			rec = gateControlCall(t, s, d.method, d.path, nil,
				map[string]string{tokenHeader: s.token})
		}
		// A valid credential means a live door would answer 2xx, or a 4xx that is not a
		// missing-route; the only way to see a bare 404 is that no pattern claims the path.
		if rec.Code != http.StatusNotFound {
			t.Errorf("%s %s answered %d; %s is supposed to be gone (body %.160s)",
				d.method, d.path, rec.Code, d.why, rec.Body.String())
		}
	}
}

// TestStoreAndUpdatesDoorsAreGone is step 2's table: the store, Updates, release-check and theme
// adoption doors, driven through routes() exactly as the live hub registers them.
func TestStoreAndUpdatesDoorsAreGone(t *testing.T) {
	driveDeadPaths(t, deadControl[:9], false)
}

// TestTheSiteDoorsAreGone is step 3's addition: the link import, bundle, keep, connect, designs,
// disconnect, upload and inbox doors answer nothing at all now.
func TestTheSiteDoorsAreGone(t *testing.T) {
	driveDeadPaths(t, deadControl, false)
}

// TestTheSiteDoorsAreGoneOnTheEditorPort holds the editor port to the same test. Step 3's whole
// point is that a hub with an open editor no longer reads or writes a design site at all, and the
// two doors that used to answer an authenticated editor — the bundle and keep — are the loudest
// way to find out whether they came back.
func TestTheSiteDoorsAreGoneOnTheEditorPort(t *testing.T) {
	driveDeadPaths(t, deadEditor, true)
}

// TestTheSiteFlagIsUnknown is acceptance criterion 5 from inside the package: -site is not in the
// flag set main() builds, so the command line refuses it. The shell form of the same criterion
// builds the binary and greps the identical first line off `/tmp/sa1-om -site -no-window`'s output.
func TestTheSiteFlagIsUnknown(t *testing.T) {
	fs := flag.NewFlagSet("orb-manager", flag.ContinueOnError)
	fs.SetOutput(io.Discard)
	newFlagSet(fs)
	if err := fs.Parse([]string{"-site", "-no-window"}); err == nil {
		t.Fatalf("-site parsed; the flag is supposed to be unknown")
	} else if !strings.Contains(err.Error(), "flag provided but not defined: -site") {
		t.Fatalf("-site failed as %q; want the missing-flag line", err)
	}
}

// TestTheSurvivingFlagsStillParse is the other half of the same cut: the flag was removed and
// nothing else in the set moved.
func TestTheSurvivingFlagsStillParse(t *testing.T) {
	fs := flag.NewFlagSet("orb-manager", flag.ContinueOnError)
	fs.SetOutput(io.Discard)
	v := newFlagSet(fs)
	args := []string{
		"-addr", "127.0.0.1:1", "-editor-addr", "127.0.0.1:2", "-repo", ".",
		"-library", t.TempDir(), "-library-apps", t.TempDir(), "-library-themes", t.TempDir(),
		"-browser", "browser", "-no-window", "-trace-orb", "-allow-remote", "-orb-port", "80",
		"-only-orb", "", "-no-autoinstall", "-no-autoseed", "-probe-cables=false",
	}
	if err := fs.Parse(args); err != nil {
		t.Fatalf("the surviving flags do not parse: %v", err)
	}
	if fs.Lookup("site") != nil {
		t.Fatalf("the flag set still defines -site")
	}
	if v.noWindow != true {
		t.Fatalf("-no-window did not reach the parsed flags: %+v", v)
	}
}
