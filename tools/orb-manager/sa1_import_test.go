package main

// SA1 step 5: the two paths a design or an app downloaded from orb-os-net takes from an
// operator's laptop into this hub, now that every online feature is gone — carried in by
// hand and posted at a hub door. Both are tested on the real routes through s.routes, with
// internal/orbfake as the orb: the editor's Import a file (`POST /api/library/keep`), the
// Themes tab's Import a theme (`POST /api/theme/upload`), and the Apps tab's Import an app
// (`POST /api/apps/import`) followed by that row's Install (`POST /api/library/install`).
//
// A site design's Download is a `.orbtheme` the editor baked, named "<name> by @<handle>",
// with the design document riding after the banks; an app's Download is the developer's
// signed `.orbapp`, container plus K1 trailer, byte for byte. The first the hub parses and
// re-files; the second the hub must not touch — see testdata/sa1/README.

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// siteDesignName is what the site calls every design download, and the name the shelf row,
// the card row and the editor's tab all have to agree on afterwards.
const siteDesignName = "Aurora by @zion"

// sa1SiteFile is one `.orbtheme` as the site's Download writes it: a clock container baked
// with this name and the design document after its banks, in the layout
// /api/theme/design reads. It returns the file and the document inside it, because a test
// that only kept the file could not say which bytes came back out.
func sa1SiteFile(name string) (file, design []byte) {
	design = designDoc(name, "v1.2.16", 64)
	return withDesign(orbfake.Container(name), string(design)), design
}

// sa1Writes records every request the hub dialed, in order, with its body: the byte-for-byte
// claims below are checked on what the device was actually handed, and orbfake keeps an
// upload's length rather than its bytes, so the recorder is the only witness there is.
type sa1Writes struct {
	mu   sync.Mutex
	list []orbCall
}

func (w *sa1Writes) add(c orbCall) {
	w.mu.Lock()
	defer w.mu.Unlock()
	w.list = append(w.list, c)
}

func (w *sa1Writes) all() []orbCall {
	w.mu.Lock()
	defer w.mu.Unlock()
	return append([]orbCall{}, w.list...)
}

// bodies names the bodies of every call to one door, oldest first.
func (w *sa1Writes) bodies(method, path string) [][]byte {
	var out [][]byte
	for _, c := range w.all() {
		if c.method == method && c.path == path {
			out = append(out, []byte(c.body))
		}
	}
	return out
}

// sa1Hub wires a hub to a fake orb the way fakeOrbHubWith does — same five clients, same
// gate, the address already LEARNED — and adds what that helper does not offer: every call's
// body, a library in a temp dir, and a HOME the host's config cannot leak into. The caller
// keeps the orb it passed in, so it can read the device's own ledger afterwards.
func sa1Hub(t *testing.T, f *orbfake.Orb) (*Server, string, *sa1Writes, string) {
	t.Helper()
	// A store is followed through its reboot (followStore) and the fake never reboots, so
	// do not spend the live grace waiting for a silence that will not come.
	qg := cycleQuietGrace
	cycleQuietGrace = 30 * time.Millisecond
	t.Cleanup(func() { cycleQuietGrace = qg })

	rec := &sa1Writes{}
	orb := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		b, _ := io.ReadAll(r.Body)
		rec.add(orbCall{method: r.Method, path: r.URL.Path, query: r.URL.RawQuery, body: string(b)})
		// Hand the bytes back: reading the body to record it would leave the double
		// looking at an empty upload and refusing a file the hub sent whole.
		r.Body = io.NopCloser(bytes.NewReader(b))
		r.ContentLength = int64(len(b))
		f.ServeHTTP(w, r)
	}))
	t.Cleanup(orb.Close)
	host, port, _ := strings.Cut(strings.TrimPrefix(orb.URL, "http://"), ":")

	root := t.TempDir()
	// The host's XDG_CONFIG_HOME is not trusted: the library resolves out of HOME when a
	// hub is handed no directory, and a test that wrote the real one would be a test that
	// changed an operator's shelf.
	t.Setenv("HOME", root)
	t.Setenv("XDG_CONFIG_HOME", filepath.Join(root, "config"))
	// A dial that does not name a versioned firmware is a dial the install ladder refuses
	// before it plans a step, so the orb under test reports a release: v1.8.0 is the floor
	// the shipped pomodoro's own stamp asks for, which is the version an operator standing
	// in front of this import would have to be running.
	f.SetFirmware("v1.8.0")

	s := newHub()
	s.device = orbnet.NewClient(deviceTimeout)
	s.device.DevicePort = port
	s.ota = orbnet.NewClient(otaTimeout)
	s.ota.DevicePort = port
	s.preview = orbnet.NewClient(2 * time.Second)
	s.preview.DevicePort = port
	s.orb = orbnet.NewClient(2 * time.Second)
	s.orb.DevicePort = port
	s.gate = orbnet.NewDialGate()
	s.warm = orbnet.NewGatedStreamClient(specListBudget, 2*time.Second, s.gate, orbnet.ClassBackground)
	s.warm.DevicePort = port
	s.grants.learn(host)
	s.lib = &Library{AppsDir: filepath.Join(root, "apps"), ThemesDir: filepath.Join(root, "themes")}
	for _, dir := range []string{s.lib.AppsDir, s.lib.ThemesDir} {
		if err := os.MkdirAll(dir, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	return s, host, rec, root
}

// sa1Routes builds the hub's mux, so every call below crosses the token gate the shipped
// hub's routes stand behind.
func sa1Routes(t *testing.T, s *Server) *http.ServeMux {
	t.Helper()
	mux := http.NewServeMux()
	s.routes(mux)
	return mux
}

// sa1ShelfThemes is GET /api/library's theme rows, keyed by filename: what the Themes tab
// shows the operator after an import.
func sa1ShelfThemes(t *testing.T, s *Server) map[string]map[string]any {
	t.Helper()
	rec := rawCall(t, s, http.MethodGet, "/api/library", nil)
	var env struct {
		OK   bool `json:"ok"`
		Data struct {
			Themes []map[string]any `json:"themes"`
		} `json:"data"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &env); err != nil || !env.OK {
		t.Fatalf("GET /api/library: %d %s", rec.Code, rec.Body)
	}
	out := map[string]map[string]any{}
	for _, th := range env.Data.Themes {
		file, _ := th["file"].(string)
		if file == "" {
			t.Fatalf("a theme row carries no file name: %v", th)
		}
		out[file] = th
	}
	return out
}

// sa1ShelfApps is the same answer for the Apps tab's rows: what an import filed, or proof it
// filed nothing.
func sa1ShelfApps(t *testing.T, s *Server) []map[string]any {
	t.Helper()
	rec := rawCall(t, s, http.MethodGet, "/api/library", nil)
	var env struct {
		OK   bool `json:"ok"`
		Data struct {
			Apps []map[string]any `json:"apps"`
		} `json:"data"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &env); err != nil || !env.OK {
		t.Fatalf("GET /api/library: %d %s", rec.Code, rec.Body)
	}
	return env.Data.Apps
}

// sa1CardThemes asks the double its own ledger question — the same /api/v1/sd the hub dials —
// and returns the theme names on the card. Read off the device, not from what the hub said.
func sa1CardThemes(t *testing.T, f *orbfake.Orb) []string {
	t.Helper()
	rec := httptest.NewRecorder()
	f.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/api/v1/sd", nil))
	var sd struct {
		Themes []struct {
			Name string `json:"name"`
		} `json:"themes"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &sd); err != nil {
		t.Fatalf("the fake's card answer is not the ledger: %v (%s)", err, rec.Body)
	}
	out := make([]string, 0, len(sd.Themes))
	for _, th := range sd.Themes {
		out = append(out, th.Name)
	}
	return out
}

func sa1Has(hay []string, needle string) bool {
	for _, h := range hay {
		if h == needle {
			return true
		}
	}
	return false
}

// TestASiteDesignDownloadImportsIntoTheLibraryWithNoOrb is the editor's Import a file: the
// bytes go to /api/library/keep, the hub parses the container, files it under the name the
// container itself carries, and the design inside comes back out for the editor. No orb is
// asked anything at all — this is the path a designer with no orb in the room takes.
func TestASiteDesignDownloadImportsIntoTheLibraryWithNoOrb(t *testing.T) {
	f := orbfake.New()
	s, _, _, _ := sa1Hub(t, f)
	file, design := sa1SiteFile(siteDesignName)

	env := designCall(t, s, http.MethodPost, "/api/library/keep?app=clock", file)
	if env["ok"] != true {
		t.Fatalf("the keep was refused: %v", env["error"])
	}
	data, _ := env["data"].(map[string]any)
	if data["name"] != siteDesignName {
		t.Errorf("keep named %v, want the name the container carries", data["name"])
	}
	shelfFile, _ := data["file"].(string)
	if shelfFile == "" {
		t.Fatalf("keep filed nothing on the shelf: %v", env["data"])
	}

	// The Themes tab's own listing says the same thing the keep did.
	row, ok := sa1ShelfThemes(t, s)[shelfFile]
	if !ok {
		t.Fatalf("GET /api/library does not list %s: %v", shelfFile, sa1ShelfThemes(t, s))
	}
	if row["title"] != siteDesignName {
		t.Errorf("the shelf row is titled %v, want the site's name verbatim", row["title"])
	}
	if row["app"] != "clock" {
		t.Errorf("the shelf row themes %v, want clock", row["app"])
	}

	// The design document is what /api/theme/design answers for that row: the bytes the
	// site baked, which is the whole reason the editor can reopen a carried-in design.
	stem := strings.TrimSuffix(shelfFile, ".orbtheme")
	rec := rawCall(t, s, http.MethodGet, "/api/theme/design?name="+stem, nil)
	if rec.Code != http.StatusOK {
		t.Fatalf("GET /api/theme/design?name=%s: %d %s", stem, rec.Code, rec.Body)
	}
	if !bytes.Equal(bytes.TrimSpace(rec.Body.Bytes()), design) {
		t.Errorf("the design came back %d bytes, want the %d that went in", rec.Body.Len(), len(design))
	}

	// And the orb was never asked. Not refused by a gate mid-dial: not dialled.
	if calls := f.Calls(); len(calls) != 0 {
		t.Errorf("the import dialed the orb %d times: %v", len(calls), calls)
	}
}

// TestASiteDesignDownloadImportsThroughAnOrbsThemesTab is the other half of the same file:
// the Themes tab's Import a theme posts the bytes at /api/theme/upload, the card takes the
// copy, and the hub keeps one on its own shelf so the theme is still there when the orb is
// out of the room. The verdict is the store's, read after the door's ack — an ack is a
// queue, not a write (§32).
func TestASiteDesignDownloadImportsThroughAnOrbsThemesTab(t *testing.T) {
	// The card starts with the face the orb is wearing, because that is the state an
	// import arrives on: a theme that lands must add a row, not clear the one in use.
	f := orbfake.New(orbfake.Theme{Name: "aurora", Bytes: 99, Serial: 1, OK: true, Active: true, Stored: true})
	s, ip, _, root := sa1Hub(t, f)
	file, _ := sa1SiteFile(siteDesignName)

	rec := postThemeRaw(t, s, sa1Routes(t, s), "/api/theme/upload?ip="+ip, file)
	env := decodeEnv(t, rec)
	if env["ok"] != true {
		t.Fatalf("the upload was refused: %v", env)
	}
	data, _ := env["data"].(map[string]any)
	if data["store"] != "stored" {
		t.Errorf("store verdict = %v (note %v), want stored", data["store"], data["store_note"])
	}
	if data["name"] != siteDesignName {
		t.Errorf("the answer named %v, want the name off the container", data["name"])
	}

	// The device's own ledger, not the hub's report of it. The seeded card theme is still
	// there too: an import adds a row, it does not clear the shelf it landed on.
	names := sa1CardThemes(t, f)
	if !sa1Has(names, siteDesignName) {
		t.Errorf("the card lists %v, want %q among them", names, siteDesignName)
	}
	if !sa1Has(names, "aurora") {
		t.Errorf("the import took the card's own theme away: %v", names)
	}

	// And the hub kept a copy of exactly these bytes under that name.
	rows := sa1ShelfThemes(t, s)
	var stem string
	for file, row := range rows {
		if row["title"] == siteDesignName {
			stem = file
		}
	}
	if stem == "" {
		t.Fatalf("the shelf holds no %q row after a stored upload: %v", siteDesignName, rows)
	}
	if rows[stem]["app"] != "clock" {
		t.Errorf("the shelf row themes %v, want clock", rows[stem]["app"])
	}
	body, err := os.ReadFile(filepath.Join(root, "themes", stem))
	if err != nil {
		t.Fatalf("the shelf row names a file the library cannot show: %v", err)
	}
	if !bytes.Equal(body, file) {
		t.Errorf("the shelf copy is %d bytes, want the %d that were uploaded", len(body), len(file))
	}
}

// TestASiteDesignDownloadWithANameTooLongIsRefusedWithASentence is the same file one letter
// over the orb's ceiling: the header's name field is 56 bytes and the 56th is the NUL, so a
// 56-byte name cannot be a theme name, and neither door takes it on the site's say-so. The
// answer is a sentence the operator can act on, and nothing is filed — a hub that halved the
// name would file a theme its owner could never find again.
func TestASiteDesignDownloadWithANameTooLongIsRefusedWithASentence(t *testing.T) {
	f := orbfake.New()
	s, ip, _, _ := sa1Hub(t, f)
	// Packed to exactly the field's width: "Aurora" padded with o's, then the site's
	// " by @<handle>" tail, so the tail the site adds is what pushes it over.
	long := "Aurora" + strings.Repeat("o", 41) + sharedNameSep + "zion"
	if len(long) != orbnet.ThemeNameMax+1 {
		t.Fatalf("the fixture name is %d bytes, want %d", len(long), orbnet.ThemeNameMax+1)
	}
	file, _ := sa1SiteFile(long)

	// Both doors, the editor's and the Themes tab's, in one pass: the refusal must be the
	// container's own, not one door's extra rule the other lacks.
	for _, path := range []string{"/api/library/keep?app=clock", "/api/theme/upload?ip=" + ip} {
		env := designCall(t, s, http.MethodPost, path, file)
		if env["ok"] == true {
			t.Errorf("%s took a %d-byte name", path, len(long))
			continue
		}
		msg, _ := env["error"].(string)
		if !strings.Contains(msg, "55") {
			t.Errorf("%s answered %q, want the sentence that names the 55-byte ceiling", path, msg)
		}
	}

	// Nothing filed, on either surface, and no byte crossed the room.
	if rows := sa1ShelfThemes(t, s); len(rows) != 0 {
		t.Errorf("the shelf holds %v, want nothing filed", rows)
	}
	if names := sa1CardThemes(t, f); sa1Has(names, long) {
		t.Errorf("the card holds the over-long name: %v", names)
	}
	for _, c := range f.Calls() {
		if strings.HasPrefix(c, "POST ") {
			t.Errorf("the refusal still wrote to the orb: %s", c)
		}
	}
}

// sa1InstalledSlugs reads the double's own apps ledger — the same GET /api/v1/apps the hub's
// ladder reads — and names every slug the device reports as installed.
func sa1InstalledSlugs(t *testing.T, f *orbfake.Orb) []string {
	t.Helper()
	rec := httptest.NewRecorder()
	f.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/api/v1/apps", nil))
	var body struct {
		Installed []struct {
			Slug string `json:"slug"`
		} `json:"installed"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &body); err != nil {
		t.Fatalf("the fake's apps answer is not a ledger: %v (%s)", err, rec.Body)
	}
	out := make([]string, 0, len(body.Installed))
	for _, a := range body.Installed {
		out = append(out, a.Slug)
	}
	return out
}

// sa1Hex is what a claim about bytes is checked against: the sha256 of a file, in the same
// spelling the hub's catalog and the site's page print.
func sa1Hex(b []byte) string {
	sum := sha256.Sum256(b)
	return hex.EncodeToString(sum[:])
}

// TestASignedAppFromTheSiteInstallsThroughImport is an app's Download (`/a/<slug>/<version>/
// orbapp`) carried to the Apps tab: the file picker's press keeps the bytes as they arrived,
// the row's Install press puts them on a card, and the device's own install door is what the
// press ends on. The fixture is pomodoro with a K1 trailer over it, signed with a TEST-ONLY
// key (testdata/sa1/README), so the trailer is the thing under test as much as the install is:
// a hub that re-signed, re-stamped or stripped it would break the developer's claim, and every
// byte-level assertion below is against the fixture's own digest.
func TestASignedAppFromTheSiteInstallsThroughImport(t *testing.T) {
	op, ow, oh := installPoll, installRebootWait, installHard
	installPoll, installRebootWait, installHard = 10*time.Millisecond, 300*time.Millisecond, 2*time.Second
	defer func() { installPoll, installRebootWait, installHard = op, ow, oh }()

	f := orbfake.New()
	s, ip, sent, root := sa1Hub(t, f)
	blob, err := os.ReadFile(filepath.Join("testdata", "sa1", "pomodoro-signed.orbapp"))
	if err != nil {
		t.Fatalf("the signed fixture is missing (see testdata/sa1/README): %v", err)
	}
	want := sa1Hex(blob)
	mux := sa1Routes(t, s)

	// Press one, the picker's: `?keep=1`, the body the file's bytes, exactly as
	// wireLibraryImport posts it. The hub keeps it and names the slug its header states.
	env := decodeEnv(t, postThemeRaw(t, s, mux, "/api/apps/import?keep=1", blob))
	if env["ok"] != true {
		t.Fatalf("the import was refused: %v", env["error"])
	}
	data, _ := env["data"].(map[string]any)
	if data["slug"] != "pomodoro" {
		t.Errorf("the import read slug %v, want pomodoro off the header", data["slug"])
	}
	if kept, _ := data["kept"].(string); kept == "" {
		t.Fatalf("the import kept nothing: %v", data)
	}
	shelf, err := os.ReadFile(filepath.Join(root, "apps", "pomodoro.orbapp"))
	if err != nil {
		t.Fatalf("the shelf holds no pomodoro.orbapp: %v", err)
	}
	if sa1Hex(shelf) != want {
		t.Errorf("the shelf copy is %s, want the fixture's %s — the trailer must ride byte for byte", sa1Hex(shelf), want)
	}
	if !bytes.Equal(shelf, blob) {
		t.Error("the shelf copy differs from the fixture although the digests agree")
	}

	// Press two, the spec's own: the same body at the same door with install=1 on an
	// address the hub learned. The container crosses the room and the answer says what
	// landed in the slot. Press three is the row's Install button, which is the step that
	// actually presses the device's install door — bytes filed on a card are not yet a
	// runnable app.
	env = decodeEnv(t, postThemeRaw(t, s, mux, "/api/apps/import?ip="+ip+"&install=1", blob))
	if env["ok"] != true {
		t.Fatalf("the install press was refused: %v", env["error"])
	}
	data, _ = env["data"].(map[string]any)
	if data["installed"] != true {
		t.Errorf("the answer says installed=%v, want true: %v", data["installed"], data)
	}
	uploads := sent.bodies(http.MethodPost, "/api/v1/sd/app")
	if len(uploads) == 0 {
		t.Fatalf("no app upload reached the device: %v", sent.all())
	}
	if got := sa1Hex(uploads[len(uploads)-1]); got != want {
		t.Errorf("the card was handed %s, want the fixture's %s", got, want)
	}

	// The row's Install press runs the streamed ladder, and the ladder is what presses the
	// device's install door: bytes on a card are not a runnable app until the device says so.
	rec := postThemeRaw(t, s, mux, "/api/library/install?ip="+ip+"&only=pomodoro", nil)
	if rec.Code != http.StatusOK {
		t.Fatalf("POST /api/library/install: %d %s", rec.Code, rec.Body)
	}
	var steps []installStep
	dec := json.NewDecoder(bytes.NewReader(rec.Body.Bytes()))
	for dec.More() {
		var st installStep
		if err := dec.Decode(&st); err != nil {
			t.Fatalf("the ladder is not the step stream the page parses: %v (%s)", err, rec.Body)
		}
		steps = append(steps, st)
	}
	for _, st := range steps {
		if st.Action == "refused" {
			t.Fatalf("the ladder refused the run: %+v", st)
		}
	}
	var done, installed bool
	for _, st := range steps {
		done = done || st.Action == "done"
		installed = installed || (st.Action == "installed" && st.Step == "pomodoro")
	}
	if !done || !installed {
		t.Errorf("the ladder said %+v, want an installed row for pomodoro and a done", steps)
	}

	// The device's own account, read off the double: the door moved for this stem, and its
	// ledger now lists the app as installed.
	dialed := false
	for _, c := range f.Calls() {
		if strings.HasPrefix(c, "POST /api/v1/apps/install") && strings.Contains(c, "pomodoro") {
			dialed = true
		}
	}
	if !dialed {
		t.Errorf("the install door was never dialed for pomodoro: %v", f.Calls())
	}
	if got := sa1InstalledSlugs(t, f); !sa1Has(got, "pomodoro") {
		t.Errorf("the orb reports %v installed, want pomodoro among them", got)
	}
}

// TestAnAppImportThatIsNotAnOrbappIsRefused is the same door with the wrong file in hand: a
// `.orbtheme` (the other thing on the page, and the one shape an operator can mix up with an
// app), and a kilobyte of zeros. Both come back a sentence, and neither reaches the shelf or
// the card — a theme container filed as an app would show a row that cannot run, and the card
// door would take the same bytes the hub should have stopped.
func TestAnAppImportThatIsNotAnOrbappIsRefused(t *testing.T) {
	f := orbfake.New()
	s, ip, sent, root := sa1Hub(t, f)
	theme, _ := sa1SiteFile(siteDesignName)
	mux := sa1Routes(t, s)
	// The dial's own ledger before either file arrives: the built-in rows are the device's
	// and always answer, so the claim is that this press changed nothing, not that the card
	// is empty.
	ledger := sa1InstalledSlugs(t, f)

	for _, c := range []struct {
		what string
		body []byte
	}{
		{"a site theme posted at the app door", theme},
		{"a kilobyte of zeros", make([]byte, 1024)},
	} {
		env := decodeEnv(t, postThemeRaw(t, s, mux, "/api/apps/import?keep=1&ip="+ip, c.body))
		if env["ok"] == true {
			t.Errorf("%s: the import took it", c.what)
			continue
		}
		msg, _ := env["error"].(string)
		if strings.TrimSpace(msg) == "" {
			t.Errorf("%s: the refusal carried no sentence: %v", c.what, env)
		}
	}

	// Nothing filed, nothing dialed: the parse is the first thing the handler does, and it
	// happens on this side of the room.
	if _, err := os.Stat(filepath.Join(root, "apps", "pomodoro.orbapp")); !os.IsNotExist(err) {
		t.Errorf("a refused import still left a file on the shelf: %v", err)
	}
	if rows := sa1ShelfApps(t, s); len(rows) != 0 {
		t.Errorf("the Apps tab lists %v after two refusals, want an empty shelf", rows)
	}
	if got := sa1CardThemes(t, f); len(got) != 0 {
		t.Errorf("a refused import reached the card: %v", got)
	}
	if got := sa1InstalledSlugs(t, f); !slices.Equal(got, ledger) {
		t.Errorf("a refused import changed the orb's ledger: was %v, now %v", ledger, got)
	}
	if len(sent.all()) != 0 {
		t.Errorf("a refused import still dialed the orb: %v", sent.all())
	}
}

// sa1OffLAN is the test's own door onto the internet: it refuses every dial that is not
// loopback and remembers the host that asked, and it forwards loopback dials to the
// transport it replaced, untouched and unrecorded. It is a test's claim about one flow,
// not a rule about the hub's socket: what these flows import comes from a file the owner
// downloaded by hand, so an import that put a byte on the wire to a board would have
// skipped the door it is supposed to go through, and a dial arriving here is the failure
// itself. The loopback pass-through is what keeps the swap honest about its own blast
// radius: this package's watcher tests leave a detached browser-watch goroutine polling
// the loopback hub it last knew, and a guard that refused or recorded that poll would
// judge THIS test on another test's housekeeping — the poll never leaves the machine,
// which is exactly the line the claim draws.
type sa1OffLAN struct {
	mu    sync.Mutex
	hosts []string
	prior http.RoundTripper // what DefaultTransport was; loopback dials go to it
}

func (g *sa1OffLAN) RoundTrip(r *http.Request) (*http.Response, error) {
	if ip := net.ParseIP(r.URL.Hostname()); ip != nil && ip.IsLoopback() {
		if g.prior != nil {
			return g.prior.RoundTrip(r)
		}
		return nil, errors.New("loopback dial before the guard knew its prior")
	}
	g.mu.Lock()
	defer g.mu.Unlock()
	g.hosts = append(g.hosts, r.URL.Host)
	return nil, errors.New("this import flow dials nothing off this machine")
}

func (g *sa1OffLAN) asked() []string {
	g.mu.Lock()
	defer g.mu.Unlock()
	return append([]string{}, g.hosts...)
}

// reset clears the ledger after the guard's own proof, so the number the flows are judged on
// is only theirs.
func (g *sa1OffLAN) reset() {
	g.mu.Lock()
	defer g.mu.Unlock()
	g.hosts = nil
}

// TestTheManualImportsNeverLeaveTheLAN runs the three flows above on one hub with the
// process-wide transport replaced by a door that fails: the hand-carried imports are hub-local
// work and a loopback dial, and nothing in them may reach for the site that once served these
// files. The guard is proved live before the run is read as a pass, so the assertion is not
// the vacuous one that a transport nobody wired was never called.
func TestTheManualImportsNeverLeaveTheLAN(t *testing.T) {
	op, ow, oh := installPoll, installRebootWait, installHard
	installPoll, installRebootWait, installHard = 10*time.Millisecond, 300*time.Millisecond, 2*time.Second
	defer func() { installPoll, installRebootWait, installHard = op, ow, oh }()

	f := orbfake.New(orbfake.Theme{Name: "aurora", Bytes: 99, Serial: 1, OK: true, Active: true, Stored: true})
	s, ip, _, root := sa1Hub(t, f)

	guard := &sa1OffLAN{}
	saved := http.DefaultTransport
	guard.prior = saved // loopback dials are forwarded to what this test replaced
	http.DefaultTransport = guard
	t.Cleanup(func() { http.DefaultTransport = saved })

	// The guard first: a plain GET through the replaced transport must fail and must be
	// written down. A test that only ever asserted a counter of zero would pass with a
	// no-op transport spliced in.
	blocked := "203.0.113.9" // TEST-NET-3: documentation address, and the neighbour tests' stand-in for the wider net
	if resp, err := http.Get("http://" + blocked + "/"); err == nil {
		resp.Body.Close()
		t.Fatalf("the replaced transport let %s through", blocked)
	}
	if got := guard.asked(); !sa1Has(got, blocked) {
		t.Fatalf("the guard did not even write the call down: %v", got)
	}
	guard.reset()

	mux := sa1Routes(t, s)
	file, _ := sa1SiteFile(siteDesignName)
	blob, err := os.ReadFile(filepath.Join("testdata", "sa1", "pomodoro-signed.orbapp"))
	if err != nil {
		t.Fatalf("the signed fixture is missing (see testdata/sa1/README): %v", err)
	}

	// Flow 1: the editor's Import a file.
	if env := designCall(t, s, http.MethodPost, "/api/library/keep?app=clock", file); env["ok"] != true {
		t.Fatalf("the keep failed with the guard in place: %v", env["error"])
	}
	// Flow 2: the Themes tab's Import a theme.
	env := decodeEnv(t, postThemeRaw(t, s, mux, "/api/theme/upload?ip="+ip, file))
	if env["ok"] != true {
		t.Fatalf("the theme upload failed with the guard in place: %v", env["error"])
	}
	if data, _ := env["data"].(map[string]any); data["store"] != "stored" {
		t.Errorf("the theme's store verdict = %v, want stored", data["store"])
	}
	// Flow 4: the Apps tab's Import an app, and that row's Install.
	if env = decodeEnv(t, postThemeRaw(t, s, mux, "/api/apps/import?keep=1", blob)); env["ok"] != true {
		t.Fatalf("the app import failed with the guard in place: %v", env["error"])
	}
	rec := postThemeRaw(t, s, mux, "/api/library/install?ip="+ip+"&only=pomodoro", nil)
	if !strings.Contains(rec.Body.String(), `"action":"installed"`) {
		t.Fatalf("the install ladder did not install under the guard: %s", rec.Body)
	}
	if got := sa1InstalledSlugs(t, f); !sa1Has(got, "pomodoro") {
		t.Errorf("the orb reports %v installed, want pomodoro among them", got)
	}
	// And the shelf is still the temp dir the test handed it: the flows wrote the operator's
	// real config directory under the guard's nose would be the loudest failure here.
	if _, err := os.Stat(filepath.Join(root, "apps", "pomodoro.orbapp")); err != nil {
		t.Errorf("the import did not file into the test's library: %v", err)
	}

	if got := guard.asked(); len(got) != 0 {
		t.Errorf("the hand-carried imports asked for %d off-machine destinations: %v", len(got), got)
	}
}
