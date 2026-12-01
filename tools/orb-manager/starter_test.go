package main

// Starter-set tests for the automatic arm (docs/plans/v1916-shelf.md §72). The join-time seed
// clothes a new orb in Clock, News and Flights, each wearing the one theme the set designates,
// and files a second theme for each beside it on the card. The table lives in seed.go, the
// wearing choice in library.go, the filing in installflow.go, and these tests hold the three to
// the rebake script's answer and to the two rules the plan states: the set is the contract, and
// a spare face is a courtesy that never fails a run.

import (
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"hash/crc32"
	"io"
	"io/fs"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// starterMAC is the board every test in this file dials: the address is loopback, because the
// hub's client is pointed at the fixture, and the MAC is the adoption's handle on it.
const starterMAC = "44:bd:8d:78:26:18"

// TestStarterWearsMatchRebakeDefaults is the contract between two files that never read each
// other: tools/rebake_shelf.py names the theme it bakes as each starter app's default, and
// seed.go names the theme the hub puts on the glass. If those two disagree, a re-baked shelf and
// a hub-seeded board dress a new orb differently, which is the drift §72 exists to stop. The
// parse reads the script's literal rather than a copy of its values, so this test cannot go
// stale the way a second table would, and it accepts both the dict form the script carries today
// and a list form it may grow into.
func TestStarterWearsMatchRebakeDefaults(t *testing.T) {
	src, err := os.ReadFile(filepath.Join("..", "rebake_shelf.py"))
	if err != nil {
		t.Skipf("no tools/rebake_shelf.py to read the shelf's defaults from: %v", err)
	}
	got := rebakeDefaults(t, src)
	if len(got) == 0 {
		t.Fatal("rebake_shelf.py's DEFAULTS did not parse, so this test would prove nothing")
	}
	for _, a := range starterApps {
		files, ok := got[a.slug]
		if !ok || len(files) == 0 {
			t.Errorf("rebake_shelf.py names no default for %s, which the hub's starter set carries", a.slug)
			continue
		}
		if stem := strings.TrimSuffix(files[0], ".orbtheme"); stem != a.wears {
			t.Errorf("%s wears %s here and %s on the shelf: a re-baked board and a hub-seeded one "+
				"have to arrive dressed the same", a.slug, a.wears, stem)
		}
	}
	for slug := range got {
		if starterWears(slug) == "" {
			t.Errorf("rebake_shelf.py gives %s a default that the hub's starter set does not carry", slug)
		}
	}
}

// rebakeDefaults pulls DEFAULTS out of the script's text: every slug with its theme files, in
// either shape the script holds them in: one file (`"clock": "skeleton.orbtheme"`) or a list of
// the app's files with the worn one FIRST (`"clock": ["skeleton.orbtheme", "clock-phase.orbtheme"]`,
// app-platform-plan §72). Order across apps is not read: the hub's plan is its table's.
func rebakeDefaults(t *testing.T, src []byte) map[string][]string {
	t.Helper()
	return parseRebakeDefaults(rebakeBlock(t, src, "DEFAULTS"))
}

func parseRebakeDefaults(body string) map[string][]string {
	out := map[string][]string{}
	for _, m := range regexp.MustCompile(`["']([a-z_]+)["']\s*:\s*["']([^"']+\.orbtheme)["']`).
		FindAllStringSubmatch(body, -1) {
		out[m[1]] = []string{m[2]}
	}
	file := regexp.MustCompile(`["']([^"']+\.orbtheme)["']`)
	for _, m := range regexp.MustCompile(`["']([a-z_]+)["']\s*:\s*\[([^\]]*)\]`).FindAllStringSubmatch(body, -1) {
		for _, f := range file.FindAllStringSubmatch(m[2], -1) {
			out[m[1]] = append(out[m[1]], f[1])
		}
	}
	return out
}

// rebakeBlock returns the text of a top-level assignment's literal, read with a bracket counter
// rather than a parser: one file, one statement per literal.
func rebakeBlock(t *testing.T, src []byte, name string) string {
	t.Helper()
	at := bytes.Index(src, append([]byte(name), '='))
	if at < 0 {
		if at = bytes.Index(src, append([]byte(name), ' ', '=')); at < 0 {
			t.Fatalf("rebake_shelf.py has no %s literal to read", name)
		}
	}
	rest := src[at:]
	open, close := byte('{'), byte('}')
	if i := bytes.IndexByte(rest, '['); i >= 0 && (bytes.IndexByte(rest, open) < 0 || i < bytes.IndexByte(rest, open)) {
		open, close = '[', ']'
	}
	i := bytes.IndexByte(rest, open)
	if i < 0 {
		t.Fatalf("%s is neither a dict nor a list", name)
	}
	for j, depth := i, 0; j < len(rest); j++ {
		switch rest[j] {
		case open:
			depth++
		case close:
			if depth--; depth == 0 {
				return string(rest[i : j+1])
			}
		}
	}
	t.Fatalf("%s never closes", name)
	return ""
}

// TestTheStarterSetIsClockNewsFlights pins the set, its order and its faces. The order is what
// the operator watches arrive line by line, so it is part of the promise rather than an accident
// of how three rows were typed.
func TestTheStarterSetIsClockNewsFlights(t *testing.T) {
	want := []struct{ slug, wears string }{
		{"clock", "skeleton"},
		{"news", "news-scope"},
		{"flights", "flights-scope"},
	}
	if len(starterApps) != len(want) {
		t.Fatalf("the starter set carries %d apps, want %d", len(starterApps), len(want))
	}
	for i, w := range want {
		if starterApps[i].slug != w.slug || starterApps[i].wears != w.wears {
			t.Errorf("starterApps[%d] is %s/%s, want %s/%s", i, starterApps[i].slug,
				starterApps[i].wears, w.slug, w.wears)
		}
	}
	if starterWears("weather") != "" {
		t.Error("a set that grew past three apps needs the plan's ruling, not a quiet edit to a test")
	}
}

// TestTheStarterSetIsOnTheShelf keeps the table honest about the bytes this hub ships: every
// designated theme is a file the built-in layer carries, reads, and themes the app that wears
// it, and every app has a container to install. A designated file missing from the shelf would
// have the arm stand down in silence on every new orb, which is a table bug rather than a device
// condition, and only a test that reads the table can tell them apart.
func TestTheStarterSetIsOnTheShelf(t *testing.T) {
	lib := &Library{Builtin: shippedLib}
	for _, a := range starterApps {
		blob, ok := lib.starterThemeBytes(a.wears)
		if !ok {
			t.Errorf("%s: the shelf carries no %s.orbtheme for the arm to wear", a.slug, a.wears)
			continue
		}
		th, err := orbnet.ShelfTheme(blob)
		if err != nil {
			t.Errorf("%s: %s.orbtheme does not read: %v", a.slug, a.wears, err)
			continue
		}
		if th.Stale != "" {
			t.Errorf("%s: the designated %s.orbtheme is stale: %s", a.slug, a.wears, th.Stale)
		}
		if got := shelfApp(th); got != a.slug {
			t.Errorf("%s.orbtheme themes %s, not the app it is designated for", a.wears, got)
		}
		if b, err := lib.Container(a.slug); err != nil || len(b) == 0 {
			t.Errorf("the shipped shelf carries no container to install for %s: %v", a.slug, err)
		}
	}
}

// starterThemeFile reads one shipped theme's bytes, so a fixture can lay the real container into
// a temporary shelf rather than restating it.
func starterThemeFile(t *testing.T, stem string) []byte {
	t.Helper()
	b, err := fs.ReadFile(shippedLib, libThemesSubdir+"/"+stem+".orbtheme")
	if err != nil {
		t.Fatalf("the shipped shelf carries no %s.orbtheme: %v", stem, err)
	}
	return b
}

// restyled returns a shipped theme under another name. The name rides in the fixed-size header,
// so a retitle moves the identity the card files the theme under and leaves the section, the
// geometry and the art exactly as they were: which is how a second theme for the same app looks
// to the hub, and the only way a test gets a spare whose container ID is not the worn one's.
func restyled(t *testing.T, stem, name string) []byte {
	t.Helper()
	blob := append([]byte(nil), starterThemeFile(t, stem)...)
	field := blob[14*4 : 14*4+56] // wName, themeNameBytes: 55 usable bytes and the NUL
	clear(field)
	copy(field, name)
	span := append([]byte(nil), blob[:128]...) // the header, with the checksum word zeroed
	for i := 28 * 4; i < 28*4+4; i++ {
		span[i] = 0
	}
	binary.LittleEndian.PutUint32(blob[28*4:], crc32.ChecksumIEEE(span))
	if _, err := orbnet.ContainerName(blob); err != nil {
		t.Fatalf("restyled %s does not read: %v", stem, err)
	}
	return blob
}

// starterThemeDir lays a themes directory the arm can read. Each name is written as
// <stem>=<source>: the shipped theme named <source>, laid down under the stem the test names,
// restyled when the two differ so its container carries the stem's identity. "skeleton=skeleton"
// is therefore a byte-for-byte copy of the shipped file, and "aaa-clock=skeleton" is a clock
// theme named aaa-clock, which is what a decoy that sorts first has to be.
func starterThemeDir(t *testing.T, names ...string) string {
	t.Helper()
	dir := t.TempDir()
	for _, spec := range names {
		stem, source := spec, spec
		if at := strings.Index(spec, "="); at > 0 {
			stem, source = spec[:at], spec[at+1:]
		}
		blob := starterThemeFile(t, source)
		if stem != source {
			blob = restyled(t, source, stem)
		}
		if err := os.WriteFile(filepath.Join(dir, stem+".orbtheme"), blob, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	return dir
}

// TestAppThemeWearsTheDesignatedFileIsNotTheFirstByName is the alphabetical trap: a shelf that
// carries a clock theme named aaa-clock would have an arm that took the app's first theme by
// name dress a new orb in the wrong face, while every step line still reported it dressed.
func TestAppThemeWearsTheDesignatedFileIsNotTheFirstByName(t *testing.T) {
	dir := starterThemeDir(t, "aaa-clock=skeleton", "clock-phase=skeleton", "skeleton=skeleton")
	name, blob, err := (&Library{ThemesDir: dir}).appTheme("clock")
	if err != nil {
		t.Fatalf("a shelf holding the designated theme refused: %v", err)
	}
	if !strings.EqualFold(name, "Skeleton") {
		t.Errorf("the clock was seeded with %q, want the designated skeleton", name)
	}
	if want := starterThemeFile(t, "skeleton"); !bytes.Equal(blob, want) {
		t.Error("the bytes dialed were not the designated file's")
	}
}

// TestAppThemeFallsBackWhenTheDesignatedFileIsGone is the designation as a preference rather
// than a gate: a library that lost the designated file still clothes the dial in the app's first
// good theme. A bare dial is the worse outcome, and an operator's shelf is allowed to be
// incomplete without the join's seed refusing to run at all.
func TestAppThemeFallsBackWhenTheDesignatedFileIsGone(t *testing.T) {
	dir := starterThemeDir(t, "aaa-clock=skeleton")
	name, _, err := (&Library{ThemesDir: dir}).appTheme("clock")
	if err != nil {
		t.Fatalf("a library with one good clock theme refused the seed: %v", err)
	}
	if !strings.EqualFold(name, "aaa-clock") {
		t.Errorf("the clock wore %q, want the shelf's first theme by name", name)
	}
}

// TestSecondThemeIsTheSecondStockThemeByName pins the spare: name order, the app's own section,
// and the designated file excluded even when it sorts first. A shelf holding three themes for
// one app files one and says so once: the rest of the owner's collection waits for a press.
func TestSecondThemeIsTheSecondStockThemeByName(t *testing.T) {
	dir := starterThemeDir(t, "skeleton=skeleton", "aaa-spare=skeleton", "zzz-spare=skeleton")
	logged := captureHubLog(t, func() {
		if got := (&Library{ThemesDir: dir}).secondTheme("clock", starterWears("clock")); got != "aaa-spare" {
			t.Errorf("the clock's spare is %q, want aaa-spare, the first theme by name after the designated one", got)
		}
	})
	if !strings.Contains(logged, "aaa-spare") {
		t.Errorf("three clock themes filed without naming the one kept: %q", logged)
	}
	// Two files, one of them the designated: there is no spare, and the arm says nothing at all.
	one := starterThemeDir(t, "skeleton=skeleton", "aaa-spare=skeleton")
	quiet := captureHubLog(t, func() {
		if got := (&Library{ThemesDir: one}).secondTheme("news", "news-scope"); got != "" {
			t.Errorf("a shelf holding no news theme answered %q", got)
		}
	})
	if quiet != "" {
		t.Errorf("a shelf with no spare logged %q", quiet)
	}
}

// TestSecondThemeIsOnlyForTheStarterSetAndItsOwnApp: the themes directory is one shelf for every
// app, so a theme that themes the news cannot become the clock's spare, and an app the table
// does not name has no spare at all. A hub that filed a theme for every app it happened to see
// would write over an owner's shelf on the strength of a filename.
func TestSecondThemeIsOnlyForTheStarterSetAndItsOwnApp(t *testing.T) {
	dir := starterThemeDir(t, "skeleton=skeleton", "aaa-spare=skeleton", "aaa-news=news-scope")
	lib := &Library{ThemesDir: dir}
	if got := lib.secondTheme("news", "news-scope"); got != "aaa-news" {
		t.Errorf("news' spare came back as %q, want its own theme by name", got)
	}
	if got := lib.secondTheme("weather", "weather-scope"); got != "" {
		t.Errorf("an app outside the set was handed %q", got)
	}
	if got := lib.secondTheme("clock", ""); got != "" {
		t.Errorf("with no designated face the walk still answered %q", got)
	}
}

// TestTheShippedSecondThemeIsTheShelfsOwnPick pins what the arm does with the bytes this build
// ships: for each starter app, the spare it files is the second file rebake_shelf.py's DEFAULTS
// lists for that app (clock-phase, news-paper, flights-paper since §72), or nothing when the
// shelf ships no second theme for it. A shelf that grows or loses a spare fails here first.
func TestTheShippedSecondThemeIsTheShelfsOwnPick(t *testing.T) {
	src, err := os.ReadFile(filepath.Join("..", "rebake_shelf.py"))
	if err != nil {
		t.Skipf("no tools/rebake_shelf.py to read the shelf's defaults from: %v", err)
	}
	defaults := rebakeDefaults(t, src)
	lib := &Library{Builtin: shippedLib}
	for _, a := range starterApps {
		want := ""
		if files := defaults[a.slug]; len(files) > 1 {
			if _, err := fs.Stat(shippedLib, "themes/"+files[1]); err == nil {
				want = strings.TrimSuffix(files[1], ".orbtheme")
			}
		}
		if got := lib.secondTheme(a.slug, a.wears); got != want {
			t.Errorf("%s files %q as its spare from the built-in shelf; rebake_shelf.py's DEFAULTS "+
				"and the shipped stock say %q", a.slug, got, want)
		}
	}
}

// TestRebakeDefaultsReadsBothShapes: one file per app, and a list per app with the worn file first.
func TestRebakeDefaultsReadsBothShapes(t *testing.T) {
	one := parseRebakeDefaults(`{"clock": "skeleton.orbtheme", "news": "news-scope.orbtheme"}`)
	if fmt.Sprint(one) != "map[clock:[skeleton.orbtheme] news:[news-scope.orbtheme]]" {
		t.Errorf("the one-file shape read as %v", one)
	}
	two := parseRebakeDefaults(`{"clock": ["skeleton.orbtheme", "clock-phase.orbtheme"], ` +
		`"flights": ["flights-scope.orbtheme", "flights-paper.orbtheme"]}`)
	if fmt.Sprint(two) != "map[clock:[skeleton.orbtheme clock-phase.orbtheme] flights:[flights-scope.orbtheme flights-paper.orbtheme]]" {
		t.Errorf("the list shape read as %v", two)
	}
}

// TestTheRunMinutesAreTheArmsOwnLeash: the join's run carries three apps, three faces, a park
// and a verify, where 12 minutes was measured for one app. A hand press keeps the old number
// because it never runs more than the batch the operator asked for.
func TestTheRunMinutesAreTheArmsOwnLeash(t *testing.T) {
	if got := runMinutesFor(true); got != 25 {
		t.Errorf("the automatic arm's run timeout is %d minutes, want 25", got)
	}
	if got := runMinutesFor(false); got != 12 {
		t.Errorf("a hand press runs %d minutes, want the 12 it always had", got)
	}
}

// captureHubLog returns what the hub logged while fn ran, so a test can insist that a quiet path
// is quiet and a talkative one says the thing it owes the log.
func captureHubLog(t *testing.T, fn func()) string {
	t.Helper()
	var buf strings.Builder
	restore := swapLogOutput(&buf)
	defer restore()
	fn()
	return buf.String()
}

// --- the dial ----------------------------------------------------------------------

// fakeWearable is the board the starter arm talks to. It is a hand-rolled handler rather than
// the package's orbfake because the starter set needs the three things that double does not
// keep: installs that land in the order they were dialed, a card that gains a row per theme
// upload, and a ledger that answers with only the rows the run has actually put there.
type fakeWearable struct {
	fw string

	mu         sync.Mutex
	mac        string          // the chip the dial reports itself by
	order      []string        // slugs, in the order the install door was dialed
	uploads    []fakeUpload    // every theme the card was handed, in order
	worn       map[string]bool // container ID -> the card is wearing it
	glass      string          // the app the dial is showing, "" while it shows the menu
	dir        string          // the hub library directory the fake is dressed from
	rebooted   int
	blocked    map[string]string // slug -> the sentence the dial answers its install door with
	rejectKeep bool              // the card turns away every theme it is only asked to file

	versions map[string]string // slug -> the version the ledger will report back
}

// fakeUpload is one theme the card took: which file, whether it was chosen or filed beside the
// face, and which app the container names.
type fakeUpload struct {
	name   string
	id     string
	app    string
	keep   bool
	chosen bool
	blob   []byte // the exact container the card was handed
}

// newFakeWearable is a freshly flashed board: no apps, no themes on the card, the menu on the
// glass, and the firmware the starter set needs to choose a face rather than store one.
func newFakeWearable(fw string) *fakeWearable {
	if fw == "" {
		fw = "v1.9.15+1a2b3c4"
	}
	versions := map[string]string{}
	lib := &Library{Builtin: shippedLib}
	for _, a := range starterApps {
		b, err := lib.Container(a.slug)
		if err != nil {
			continue
		}
		if c, err := orbnet.ParseApp(b); err == nil {
			versions[a.slug] = c.Version
		}
	}
	return &fakeWearable{fw: fw, mac: starterMAC, worn: map[string]bool{}, blocked: map[string]string{}, versions: versions}
}

func (f *fakeWearable) handler() http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		f.mu.Lock()
		defer f.mu.Unlock()
		w.Header().Set("Content-Type", "application/json")
		switch {
		case r.URL.Path == "/api/v1/status":
			w.Write([]byte(`{"state":"connected","ip":"127.0.0.1","fw":"` + f.fw + `","mac":"` + f.mac + `"}`))
		case r.URL.Path == "/api/v1/sd" && r.Method == http.MethodGet:
			f.serveCard(w)
		case r.URL.Path == "/api/v1/themes" && r.Method == http.MethodGet:
			f.serveCard(w)
		case r.URL.Path == "/api/v1/sd/theme" && r.Method == http.MethodPost:
			f.serveTheme(w, r)
		case r.URL.Path == "/api/v1/sd/app" && r.Method == http.MethodPost:
			f.serveCardApp(w, r)
		case r.URL.Path == "/api/v1/apps" && r.Method == http.MethodGet:
			f.serveLedger(w)
		case r.URL.Path == "/api/v1/apps/install" && r.Method == http.MethodPost:
			f.serveInstall(w, r)
		case r.URL.Path == "/api/v1/apps/face" && r.Method == http.MethodPost:
			f.glass = "clock"
			w.Write([]byte(`{"state":"parked"}`))
		case r.URL.Path == "/api/v1/reboot" && r.Method == http.MethodPost:
			f.rebooted++
			w.Write([]byte(`{"state":"rebooting"}`))
		default:
			w.Write([]byte(`{}`))
		}
	}
}

// serveCard answers the theme walk with the rows the uploads put there. A filed theme reports
// itself stored and unworn, which is the state the arm leaves the card in on purpose.
func (f *fakeWearable) serveCard(w io.Writer) {
	rows := []string{}
	for _, u := range f.uploads {
		rows = append(rows, fmt.Sprintf(`{"name":%q,"app":%q,"id":%q,"ok":true,"chosen":%v,"stored":%v}`,
			u.name, u.app, u.id, u.chosen, !u.chosen))
	}
	w.Write([]byte(fmt.Sprintf(`{"mounted":true,"card_count":%d,"active":%q,"themes":[%s]}`,
		len(rows), f.activeLocked(), strings.Join(rows, ","))))
}

// activeLocked is the dial's answer to which face it wears: the ID of the chosen row for the app
// on the glass, which is what the hub's card walk reads.
func (f *fakeWearable) activeLocked() string {
	if f.glass == "" {
		return ""
	}
	for _, u := range f.uploads {
		if f.worn[u.id] && u.app == f.glass {
			return u.id
		}
	}
	return ""
}

// serveTheme is the one theme door both ways: the choose door dresses the app the container
// themes, and the upgrade door with keep files the theme beside the face. The same container
// twice is the device's duplicate refusal, which the arm's own check exists never to dial.
func (f *fakeWearable) serveTheme(w http.ResponseWriter, r *http.Request) {
	body, err := io.ReadAll(r.Body)
	if err != nil {
		http.Error(w, `{"error":"short body"}`, http.StatusBadRequest)
		return
	}
	c, err := orbnet.ContainerName(body)
	if err != nil {
		http.Error(w, `{"error":"the card refused the container"}`, http.StatusBadRequest)
		return
	}
	for _, u := range f.uploads {
		if u.id == c.ID {
			http.Error(w, `{"error":"that theme is already on the card"}`, http.StatusConflict)
			return
		}
	}
	keep := r.URL.Query().Get("keep") == "1"
	if keep && f.rejectKeep {
		http.Error(w, `{"error":"the card has no room for another theme"}`, http.StatusInsufficientStorage)
		return
	}
	u := fakeUpload{name: c.Name, id: c.ID, app: themeAppOf(body), keep: keep, chosen: !keep, blob: body}
	f.uploads = append(f.uploads, u)
	if !keep {
		f.worn[c.ID] = true
	}
	state := "staged"
	if keep {
		state = "filed"
	}
	w.Write([]byte(`{"state":"` + state + `","id":"` + c.ID + `","reboot":"none"}`))
}

// serveLedger answers with only the rows the run has put on the dial, each one card-backed and
// at the version the shelf shipped, and with the glass showing the app the face door parked.
func (f *fakeWearable) serveLedger(w io.Writer) {
	apps, rows := []string{}, []string{}
	for _, slug := range f.order {
		ver := f.versions[slug]
		if ver == "" {
			ver = "v1.0.0"
		}
		apps = append(apps, fmt.Sprintf(`{"stem":%q,"ok":true,"built":false,"version":%q}`, slug, ver))
		rows = append(rows, fmt.Sprintf(`{"slug":%q,"version":%q,"on_glass":%v}`, slug, ver, f.glass == slug))
	}
	w.Write([]byte(fmt.Sprintf(`{"mounted":true,"apps":[%s],"installed":[%s]}`,
		strings.Join(apps, ","), strings.Join(rows, ","))))
}

// serveInstall is the install door. A blocked slug answers with the dial's own sentence, which
// is the shape of a board that will not take one of the three.
// serveCardApp is the card door for an app container: the bytes land in the slot, and the dial
// remembers the version they name, which is the answer the ledger has to give back for a run to
// call the row landed.
func (f *fakeWearable) serveCardApp(w http.ResponseWriter, r *http.Request) {
	body, _ := io.ReadAll(r.Body)
	if c, err := orbnet.ParseApp(body); err == nil {
		f.versions[c.Slug] = c.Version
	}
	w.Write([]byte(`{"state":"stored"}`))
}

func (f *fakeWearable) serveInstall(w http.ResponseWriter, r *http.Request) {
	// The door names the stem in its query string: the container crossed the room a call earlier,
	// and what arrives here is the order to load what is on the card.
	slug := r.URL.Query().Get("id")
	if why := f.blocked[slug]; why != "" {
		http.Error(w, `{"error":`+strconv.Quote(why)+`}`, http.StatusBadRequest)
		return
	}
	if slug == "" {
		http.Error(w, `{"error":"no stem at the install door"}`, http.StatusBadRequest)
		return
	}
	found := false
	for _, have := range f.order {
		found = found || have == slug
	}
	if !found {
		f.order = append(f.order, slug)
	}
	w.Write([]byte(`{"state":"installing"}`))
}

// themeAppOf is which app a container themes, answered without a testing.T to fail with: the
// dial does not refuse a theme over a bad section index, it files what it is handed, and the
// fake only needs the answer to report rows back the way the firmware names them.
func themeAppOf(blob []byte) string {
	th, err := orbnet.ShelfTheme(blob)
	if err != nil || len(th.Sections) == 0 {
		return "clock"
	}
	return th.Sections[0]
}

// hub points a hub at the dial with a library of the shipped apps and the themes named. Every
// app the set carries is on the shelf unless a test builds its own directory, which is how the
// arm's list gate is tested rather than assumed.
func (f *fakeWearable) hub(t *testing.T, themes ...string) (*Server, string) {
	t.Helper()
	dir := t.TempDir()
	if len(themes) == 0 {
		for _, a := range starterApps {
			themes = append(themes, a.wears+"="+a.wears)
		}
	}
	for _, spec := range strings.Split(strings.Join(themes, ","), ",") {
		stem, source := spec, spec
		if at := strings.Index(spec, "="); at > 0 {
			stem, source = spec[:at], spec[at+1:]
		}
		blob := starterThemeFile(t, source)
		if stem != source {
			blob = restyled(t, source, stem)
		}
		if err := os.WriteFile(filepath.Join(dir, stem+".orbtheme"), blob, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	f.dir = dir
	srv := httptest.NewServer(f.handler())
	t.Cleanup(srv.Close)
	s := newHub()
	s.lib = &Library{AppsDir: dir, ThemesDir: dir, Builtin: shippedLib}
	s.token = "tk"
	for _, c := range []*orbnet.Client{s.device, s.ota, s.orb} {
		c.DevicePort = portOf(srv.URL)
	}
	return s, "127.0.0.1"
}

// press runs the automatic arm over its own route, which is the only way to test that the arm
// answers for the set rather than for the query string, and returns the steps it streamed.
func (f *fakeWearable) press(t *testing.T, s *Server, query string) []installStep {
	t.Helper()
	mux := http.NewServeMux()
	s.routes(mux)
	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, installReq("/api/library/install?ip=127.0.0.1&auto=1"+query))
	if rec.Code != http.StatusOK {
		t.Fatalf("the join-time seed answered %d: %s", rec.Code, rec.Body)
	}
	steps := []installStep{}
	dec := json.NewDecoder(bytes.NewReader(rec.Body.Bytes()))
	for dec.More() {
		var st installStep
		if err := dec.Decode(&st); err != nil {
			t.Fatalf("the run is not the step stream the page parses: %v (%s)", err, rec.Body)
		}
		steps = append(steps, st)
	}
	return steps
}

func (f *fakeWearable) installed() []string {
	f.mu.Lock()
	defer f.mu.Unlock()
	return slices.Clone(f.order)
}

// themePresses counts the theme door's visits, by which query string it came with: the choose
// door that dresses a face and the upgrade door that files one beside it are different promises,
// and a run that filed the spare by choosing it would leave the orb wearing it.
func (f *fakeWearable) themePresses(keep bool) []fakeUpload {
	f.mu.Lock()
	defer f.mu.Unlock()
	out := []fakeUpload{}
	for _, u := range f.uploads {
		if u.keep == keep {
			out = append(out, u)
		}
	}
	return out
}

// shortWaits pulls the run's clocks down to test scale, the way installflow_test.go does for the
// seeding arm: the waits are vars for exactly this.
func shortWaits(t *testing.T) {
	t.Helper()
	op, ow, og, oh := installPoll, installRebootWait, cycleQuietGrace, installHard
	tp, tb := themeStorePoll, themeStoreBudget
	installPoll, installRebootWait, cycleQuietGrace, installHard = 10*time.Millisecond, 300*time.Millisecond, 50*time.Millisecond, 2*time.Second
	themeStorePoll, themeStoreBudget = 10*time.Millisecond, 2*time.Second
	t.Cleanup(func() {
		installPoll, installRebootWait, cycleQuietGrace, installHard = op, ow, og, oh
		themeStorePoll, themeStoreBudget = tp, tb
	})
}

// --- the arm's behaviour ------------------------------------------------------------

// TestTheJoinSeedsTheStarterSetInOrder is the whole promise on a freshly flashed board: three
// apps in the table's order, each wearing the theme the set designates rather than whichever
// file sorts first, and a second theme for each filed beside the face it did not choose. The
// glass ends on the clock, the verify says the words, and the adoption's mark is spent.
func TestTheJoinSeedsTheStarterSetInOrder(t *testing.T) {
	shortWaits(t)
	f := newFakeWearable("")
	s, _ := f.hub(t, "skeleton=skeleton", "aaa-spare=skeleton",
		"aaa-news-spare=news-scope", "news-scope=news-scope",
		"aaa-flights-spare=flights-scope", "flights-scope=flights-scope")
	s.grants.learnAs("127.0.0.1", starterMAC)
	s.slate.mark(starterMAC)
	steps := f.press(t, s, "&only=weather")

	if got := strings.Join(f.installed(), ","); got != "clock,news,flights" {
		t.Errorf("the board was dressed in %q, want clock,news,flights in the table's order", got)
	}
	for _, u := range f.themePresses(false) {
		want := starterWears(u.app)
		if want == "" {
			t.Fatalf("%s carries no designated face to wear", u.app)
		}
		// The check is the bytes, not the name: news-scope and flights-scope are both titled
		// Scope by the shelf, so only the file itself says which face the dial was dressed in.
		want_, err := os.ReadFile(filepath.Join(f.dir, want+".orbtheme"))
		if err != nil || !bytes.Equal(u.blob, want_) {
			t.Errorf("the dial was dressed in %q for %s, want the designated file %s byte for byte", u.name, u.app, want)
		}
	}
	if got := len(f.themePresses(false)); got != 3 {
		t.Errorf("the card was handed %d faces, want one per starter app", got)
	}
	filed := map[string]string{}
	for _, u := range f.themePresses(true) {
		filed[u.app] = u.name
	}
	for _, a := range starterApps {
		if filed[a.slug] == "" {
			t.Errorf("%s filed no second theme, although the shelf held one", a.slug)
		}
		if strings.EqualFold(filed[a.slug], a.wears) {
			t.Errorf("%s filed %s, the theme it is already wearing", a.slug, filed[a.slug])
		}
	}
	if len(filed) != 3 {
		t.Errorf("the run filed %d spare faces, want one per app", len(filed))
	}
	// The filing never chooses: a run that dressed the orb in a spare would be a join-time seed
	// that overwrote the set's own designation with a filename.
	for _, u := range f.uploads {
		if u.keep && u.chosen {
			t.Errorf("%s was filed and worn at once, which is not a thing the keep door does", u.name)
		}
	}
	if got := f.glassApp(); got != "clock" {
		t.Errorf("the glass ended on %q, want the clock parked on it", got)
	}
	if last := steps[len(steps)-1]; last.Action != "done" {
		t.Errorf("the run's last line was %+v, want the done that clears the slate", last)
	}
	if s.slate.pending(starterMAC) {
		t.Error("the adoption's mark outlived a run that verified, so the next join would erase the shelf")
	}
	if !sawStep(steps, "verify", "verified") {
		t.Error("the run never reported a verified baseline, which is the gate on its done")
	}
}

// TestTheJoinSeedsStandsDownOnAnOrbTheOwnerEmptied is the other half of the set being a
// courtesy: a board whose dial shows one app the owner chose is an owner's shelf, and the
// starter set does not arrive uninvited to cover it. This is the case the clock's row alone used
// to answer for, and the one a naive reading of "check every starter app" would break.
func TestTheJoinSeedsStandsDownOnAnOrbTheOwnerEmptied(t *testing.T) {
	shortWaits(t)
	f := newFakeWearable("")
	f.seededWith("clock")
	f.wearDesignated(t, "clock")
	s, _ := f.hub(t)
	s.grants.learnAs("127.0.0.1", starterMAC)
	steps := f.press(t, s, "")
	if got := strings.Join(f.installed(), ","); got != "clock" {
		t.Errorf("the arm installed %q over a shelf the owner had thinned, want nothing", got)
	}
	if !sawStep(steps, "install", "skipped") {
		t.Error("a standing shelf was not skipped, so the run's ending is not the shelf's answer")
	}
	if !sawStepNoteHolding(steps, "owner") {
		t.Error("the skip did not say the shelf stands, which is the sentence the operator needs")
	}
}

// TestTheJoinSeedsRefillsAShelfThatIsOnlyHalfThere is the failure §72 buys: a board that took
// the clock and lost the news is not a seeded board, and a run that reported done would let the
// adoption close on a dial missing two of its three apps. The slate stays armed, which is what
// makes the next announce try again rather than this one the last word.
func TestTheJoinSeedsRefillsAShelfThatIsOnlyHalfThere(t *testing.T) {
	shortWaits(t)
	f := newFakeWearable("")
	f.block("news", "the card has no room for another app")
	s, _ := f.hub(t, "skeleton=skeleton", "news-scope=news-scope", "flights-scope=flights-scope")
	s.grants.learnAs("127.0.0.1", starterMAC)
	s.slate.mark(starterMAC)
	steps := f.press(t, s, "")
	if sawStep(steps, "install", "done") {
		t.Error("a run that lost the news reported done, and the adoption closed on two apps of three")
	}
	if !sawStepNoteHolding(steps, "news") {
		t.Errorf("the run never named which app it lost: %v", stepLines(steps))
	}
	if !s.slate.pending(starterMAC) {
		t.Error("a run that did not verify spent the adoption's mark, so no later announce will retry it")
	}
	if got := strings.Join(f.installed(), ","); !strings.Contains(got, "clock") {
		t.Errorf("the apps that did land were not left in place: %q", got)
	}
}

// TestTheJoinSeedsSkipsAnAppTheLibraryDoesNotCarry: a hub whose shelf lost News still clothes a
// new orb's clock and flights. The skip line names the app that did not go out, and the verify
// does not refuse a row the run never could have dialed.
func TestTheJoinSeedsSkipsAnAppTheLibraryDoesNotCarry(t *testing.T) {
	shortWaits(t)
	f := newFakeWearable("")
	s, _ := f.hubWithApps(t, []string{"clock", "flights"}, "skeleton=skeleton", "flights-scope=flights-scope")
	s.grants.learnAs("127.0.0.1", starterMAC)
	s.slate.mark(starterMAC)
	steps := f.press(t, s, "")
	if got := strings.Join(f.installed(), ","); got != "clock,flights" {
		t.Errorf("the board was dressed in %q, want the two apps the shelf had", got)
	}
	if !sawStepNoteHolding(steps, "news") {
		t.Errorf("the run said nothing about the app it left out: %v", stepLines(steps))
	}
	if !sawStep(steps, "install", "done") {
		t.Error("a run that skipped an app it does not carry refused the board it seeded")
	}
}

// TestTheJoinSeedsRefusesLoudlyWhenTheShelfHasNoneOfTheSet: three skip lines is a hub that
// cannot seed anything at all, and a run that ended done would report a green board wearing no
// face. The refusal is the one ending the skip lines may not add up to.
func TestTheJoinSeedsRefusesLoudlyWhenTheShelfHasNoneOfTheSet(t *testing.T) {
	shortWaits(t)
	f := newFakeWearable("")
	s, _ := f.hubWithApps(t, nil)
	s.grants.learnAs("127.0.0.1", starterMAC)
	s.slate.mark(starterMAC)
	steps := f.press(t, s, "")
	if sawStep(steps, "install", "done") {
		t.Error("an empty shelf reported done")
	}
	if !sawStep(steps, "install", "refused") {
		t.Errorf("nothing loadable was not refused: %v", stepLines(steps))
	}
	if !sawStepNoteHolding(steps, "load") {
		t.Errorf("the refusal did not say there was nothing loadable: %v", stepLines(steps))
	}
	if len(f.installed()) != 0 {
		t.Errorf("the run dialed %q off a shelf it had just called empty", f.installed())
	}
	if !s.slate.pending(starterMAC) {
		t.Error("a refused seed spent the adoption's mark, so the board is never tried again")
	}
}

// TestAHandPressFilesNoSecondTheme: the spare faces belong to the join's run. A row's Install
// press asks for one app and gets one app, and a hub that filed a theme it was never asked for
// would be writing on the operator's card from a button that said something else.
func TestAHandPressFilesNoSecondTheme(t *testing.T) {
	shortWaits(t)
	f := newFakeWearable("")
	s, _ := f.hub(t, "skeleton=skeleton", "aaa-spare=skeleton")
	s.grants.learnAs("127.0.0.1", starterMAC)
	mux := http.NewServeMux()
	s.routes(mux)
	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, installReq("/api/library/install?ip=127.0.0.1&only=clock"))
	if rec.Code != http.StatusOK {
		t.Fatalf("a hand press refused: %d %s", rec.Code, rec.Body)
	}
	if got := strings.Join(f.installed(), ","); got != "clock" {
		t.Errorf("the press installed %q, want the clock it was asked for", got)
	}
	if got := len(f.themePresses(true)); got != 0 {
		t.Errorf("the press filed %d spare themes", got)
	}
	if got := len(f.themePresses(false)); got != 1 {
		t.Errorf("the press dressed %d faces, want the one it was asked for", got)
	}
}

// TestTheSecondThemeIsNotFiledOnFirmwareThatCannotFileIt: filing a theme over one the dial is
// wearing without a reboot is what v1.6.4 brought, and on an older board the door brings no
// theme rather than a face left stale. There the spare waits, the apps and the worn faces all
// land, and the run says nothing about it because an operator cannot act on a firmware floor the
// hub could not raise.
func TestTheSecondThemeIsNotFiledOnFirmwareThatCannotFileIt(t *testing.T) {
	shortWaits(t)
	f := newFakeWearable("v1.6.3+1a2b3c4")
	s, _ := f.hub(t, "skeleton=skeleton", "aaa-spare=skeleton")
	f.wearDesignated(t, "clock")
	// The filing is asked on its own here: an orb this old is refused by the app ladder's own
	// floor before any theme is discussed, and the floor that matters for a spare face is the
	// one the filing gates on.
	steps := []installStep{}
	s.fileSecondTheme(context.Background(), "127.0.0.1", "clock", func(st installStep) { steps = append(steps, st) })
	if got := len(f.themePresses(true)); got != 0 {
		t.Errorf("the spare was filed %d times on firmware that can only file by rebooting", got)
	}
	if len(steps) != 0 {
		t.Errorf("a filing the firmware forbids said %v, want silence", stepLines(steps))
	}
	f.wearVersion("v1.9.15+1a2b3c4")
	s.fileSecondTheme(context.Background(), "127.0.0.1", "clock", func(st installStep) { steps = append(steps, st) })
	if got := len(f.themePresses(true)); got != 1 {
		t.Errorf("the same spare on current firmware filed %d times, want once", got)
	}
}

// TestTheSecondThemeIsNotFiledTwice: a card that already carries the exact file is dressed, and
// posting it again would take the device's duplicate refusal as a failure of a run that had
// already done its work.
func TestTheSecondThemeIsNotFiledTwice(t *testing.T) {
	shortWaits(t)
	f := newFakeWearable("")
	s, _ := f.hub(t, "skeleton=skeleton", "aaa-spare=skeleton")
	// The spare is already on the card, worn or not: the run's filing owes it a look and no post.
	f.preFile("aaa-spare=skeleton")
	s.grants.learnAs("127.0.0.1", starterMAC)
	s.slate.mark(starterMAC)
	steps := f.press(t, s, "")
	if got := len(f.themePresses(true)); got != 0 {
		t.Errorf("a card already holding the spare was sent it again %d times", got)
	}
	if !sawStep(steps, "install", "done") {
		t.Errorf("a theme that needed no filing failed the run: %v", stepLines(steps))
	}
}

// TestARefusedSecondThemeLeavesTheRunGreen is the filing's whole standing: it is a courtesy. A
// card that turns the spare away is said on its own line and logged, and a join whose apps,
// faces, glass and ledger all agree still closes, because the spare face is not one of the facts
// the verify gate was written to insist on.
func TestARefusedSecondThemeLeavesTheRunGreen(t *testing.T) {
	shortWaits(t)
	f := newFakeWearable("")
	f.refuseFiledThemes()
	s, _ := f.hub(t, "skeleton=skeleton", "aaa-spare=skeleton",
		"news-scope=news-scope", "aaa-news-spare=news-scope")
	s.grants.learnAs("127.0.0.1", starterMAC)
	s.slate.mark(starterMAC)
	steps := f.press(t, s, "")
	if !sawStep(steps, "install", "done") {
		t.Errorf("a turned-away spare failed a run that seeded the board: %v", stepLines(steps))
	}
	if !sawStep(steps, "verify", "verified") {
		t.Error("the verify did not report what it saw, refused filing or no")
	}
	var refused int
	for _, st := range steps {
		if st.Step == "theme" && st.Action == "refused" {
			refused++
		}
	}
	if refused != 2 {
		t.Errorf("%d spare themes were said on their own lines, want one per app the run dressed", refused)
	}
	if got := len(f.themePresses(false)); got != 2 {
		t.Errorf("the worn faces were refused too (%d), which is the run's business, not the spare's", got)
	}
}

// TestTheSecondThemeStandsDownOnACardTheRunNeverDressed keeps the filing inside the run: an orb
// that already wore the set answered the join with skips, and a hub that filed spares into a
// shelf it did not lay would be editing an operator's card on the strength of a join.
func TestTheSecondThemeStandsDownOnACardTheRunNeverDressed(t *testing.T) {
	shortWaits(t)
	f := newFakeWearable("")
	f.seededWith("clock", "news", "flights")
	f.wearAllDesignated()
	s, _ := f.hub(t, "skeleton=skeleton", "aaa-spare=skeleton")
	s.grants.learnAs("127.0.0.1", starterMAC)
	steps := f.press(t, s, "")
	if got := len(f.themePresses(true)); got != 0 {
		t.Errorf("the join filed %d spares onto a shelf it never dressed", got)
	}
	if !sawStep(steps, "install", "done") {
		t.Errorf("a board that needed nothing was refused: %v", stepLines(steps))
	}
}

// --- the gate's own sentences -------------------------------------------------------

// TestVerifySeedNamesAStarterAppThatNeverReachedTheDial is the ledger check on its own: the
// clock's four facts all pass, and the refusal is the missing row rather than anything the clock
// did or did not do.
func TestVerifySeedNamesAStarterAppThatNeverReachedTheDial(t *testing.T) {
	s, _ := deviceHub(t, `{"mounted":true,"apps":[{"stem":"clock","ok":true},{"stem":"flights","ok":true}],`+
		`"installed":[{"slug":"clock"},{"slug":"flights"}]}`, goodSD)
	s.lib = &Library{Builtin: shippedLib}
	err := s.verifySeedRun(context.Background(), "127.0.0.1", func(installStep) {})
	if err == nil {
		t.Fatal("a ledger with no news row verified while the hub's shelf carries News")
	}
	if !strings.Contains(err.Error(), "news") {
		t.Errorf("the refusal did not name the app it missed: %v", err)
	}
}

// TestVerifySeedNamesAStarterAppTheDialRefused: a row that answers failed is the dial's own word
// that it will not wear the app, and a run that reported it as dressed is the false green the
// gate exists for.
func TestVerifySeedNamesAStarterAppTheDialRefused(t *testing.T) {
	s, _ := deviceHub(t, `{"mounted":true,"apps":[{"stem":"clock","ok":true},{"stem":"news","ok":true}],`+
		`"installed":[{"slug":"clock"},{"slug":"news","failed":true}]}`, goodSD)
	s.lib = &Library{Builtin: shippedLib}
	err := s.verifySeedRun(context.Background(), "127.0.0.1", func(installStep) {})
	if err == nil {
		t.Fatal("a failed news row verified")
	}
	if !strings.Contains(err.Error(), "news") {
		t.Errorf("the refusal did not name the app the dial refused: %v", err)
	}
}

// TestVerifySeedLeavesTheClocksOwnLedgerAlone is the skip arm's promise: an orb whose dial shows
// a clock and nothing else is an owner's board, and a hub that started refusing those would turn
// the skip arm's green against every shelf in the fleet.
func TestVerifySeedLeavesTheClocksOwnLedgerAlone(t *testing.T) {
	s, _ := deviceHub(t, goodApps, goodSD)
	s.lib = &Library{Builtin: shippedLib}
	if err := s.verifySeedRun(context.Background(), "127.0.0.1", func(installStep) {}); err != nil {
		t.Errorf("a clock-only ledger was refused, which is the owner's shelf rather than a half-set: %v", err)
	}
}

// --- the fixture's remaining answers --------------------------------------------------

// glassApp is which app the dial says it is showing, "" while it shows the menu.
func (f *fakeWearable) glassApp() string {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.glass
}

// seedWith puts slugs on the dial before a press, with card copies behind them: the board an
// owner left behind rather than the one the arm is about to make.
func (f *fakeWearable) seededWith(slugs ...string) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.order = append(f.order, slugs...)
}

// wearDesignated dresses the fake's card in the face the shelf designates for each named app,
// without walking any door: the state of a card that already holds rows before the run starts,
// which is what a hub reads as card_count above zero and a theme question already asked.
func (f *fakeWearable) wearDesignated(t *testing.T, slugs ...string) {
	t.Helper()
	lib := &Library{Builtin: shippedLib}
	f.mu.Lock()
	defer f.mu.Unlock()
	for _, slug := range slugs {
		wears := starterWears(slug)
		if wears == "" {
			t.Fatalf("%s wears no designated face", slug)
		}
		blob, ok := lib.starterThemeBytes(wears)
		if !ok {
			t.Fatalf("the shelf holds no %s theme", wears)
		}
		id := ""
		if c, cerr := orbnet.ContainerName(blob); cerr == nil {
			id = c.ID
		}
		f.uploads = append(f.uploads, fakeUpload{name: wears, id: id, app: slug, chosen: true})
		f.worn[id] = true
		if f.glass == "" {
			f.glass = slug
		}
	}
}

// block is the dial's refusal of one app, in the dial's own words.
func (f *fakeWearable) block(slug, why string) {
	f.mu.Lock()
	f.blocked[slug] = why
	f.mu.Unlock()
}

// wear is the board taking a firmware: the dial's status answer changes, which is the only
// thing a firmware upgrade is to a hub that never sees the flash.
func (f *fakeWearable) wearVersion(v string) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.fw = v
}

// refuseFiledThemes makes the card turn away every theme the run only wants filed, which is the
// keep door refusing while the choose door works: a card short on room, a file the device will
// not overwrite, a store lane that will not take a second job.
func (f *fakeWearable) refuseFiledThemes() {
	f.mu.Lock()
	f.rejectKeep = true
	f.mu.Unlock()
}

// preFile lays a theme on the card unworn, as a previous run's filing would have left it.
func (f *fakeWearable) preFile(spec string) {
	t_PanicOnBadSpec(spec)
	blob := t_ThemeFile(strings.Split(spec, "=")[0], strings.Split(spec, "=")[1])
	c, err := orbnet.ContainerName(blob)
	if err != nil {
		panic("preFile: " + err.Error())
	}
	f.mu.Lock()
	defer f.mu.Unlock()
	f.uploads = append(f.uploads, fakeUpload{name: c.Name, id: c.ID, app: themeAppOf(blob)})
}

// wearAllDesignated dresses every app the set carries in the face the table names, which is the
// state a completed join leaves the card in.
func (f *fakeWearable) wearAllDesignated() {
	f.mu.Lock()
	defer f.mu.Unlock()
	for _, a := range starterApps {
		blob, err := fs.ReadFile(shippedLib, libThemesSubdir+"/"+a.wears+".orbtheme")
		if err != nil {
			panic("wearAllDesignated: " + err.Error())
		}
		c, err := orbnet.ContainerName(blob)
		if err != nil {
			panic("wearAllDesignated: " + err.Error())
		}
		f.uploads = append(f.uploads, fakeUpload{name: c.Name, id: c.ID, app: a.slug, chosen: true})
		f.worn[c.ID] = true
	}
	f.glass = "clock"
}

// hubWithApps points a hub at a shelf carrying only the apps and themes named, with no built-in
// layer behind it: the state of a hub whose binary was built without an app on the shelf, which
// is the only way the arm's list gate can be seen working.
func (f *fakeWearable) hubWithApps(t *testing.T, apps []string, themes ...string) (*Server, string) {
	t.Helper()
	appDir, themeDir := t.TempDir(), t.TempDir()
	for _, slug := range apps {
		b, err := fs.ReadFile(shippedLib, libAppsSubdir+"/"+slug+".orbapp")
		if err != nil {
			t.Fatalf("the shipped shelf carries no %s.orbapp: %v", slug, err)
		}
		if err := os.WriteFile(filepath.Join(appDir, slug+".orbapp"), b, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	if len(themes) == 0 {
		for _, a := range starterApps {
			themes = append(themes, a.wears+"="+a.wears)
		}
	}
	for _, spec := range themes {
		stem, source := spec, spec
		if at := strings.Index(spec, "="); at > 0 {
			stem, source = spec[:at], spec[at+1:]
		}
		blob := starterThemeFile(t, source)
		if stem != source {
			blob = restyled(t, source, stem)
		}
		if err := os.WriteFile(filepath.Join(themeDir, stem+".orbtheme"), blob, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	f.dir = themeDir
	srv := httptest.NewServer(f.handler())
	t.Cleanup(srv.Close)
	s := newHub()
	s.lib = &Library{AppsDir: appDir, ThemesDir: themeDir}
	s.token = "tk"
	for _, c := range []*orbnet.Client{s.device, s.ota, s.orb} {
		c.DevicePort = portOf(srv.URL)
	}
	return s, "127.0.0.1"
}

// t_PanicOnBadSpec keeps a fixture typo loud: preFile's argument is a spec this file writes.
func t_PanicOnBadSpec(spec string) {
	if !strings.Contains(spec, "=") {
		panic("preFile needs a stem=source spec")
	}
}

// t_ThemeFile is preFile's read without a testing.T, which the fixture's setters do not carry: it
// panics where the test helper would fail, and every caller is a test that would fail anyway.
func t_ThemeFile(stem, source string) []byte {
	b, err := fs.ReadFile(shippedLib, libThemesSubdir+"/"+source+".orbtheme")
	if err != nil {
		panic("no shipped theme " + source + ": " + err.Error())
	}
	if stem == source {
		return b
	}
	return restyledNoT(b, stem)
}

// restyledNoT is restyled without a testing.T to report to. A container that fails to read back
// after a retitle is a bug in this file rather than a test outcome, so it panics.
func restyledNoT(blob []byte, name string) []byte {
	out := append([]byte(nil), blob...)
	clear(out[14*4 : 14*4+56])
	copy(out[14*4:], name)
	span := append([]byte(nil), out[:128]...)
	for i := 28 * 4; i < 28*4+4; i++ {
		span[i] = 0
	}
	binary.LittleEndian.PutUint32(out[28*4:], crc32.ChecksumIEEE(span))
	if _, err := orbnet.ContainerName(out); err != nil {
		panic("restyled theme does not read back: " + err.Error())
	}
	return out
}

// sawStep reports whether the run said a step with this step name and action.
func sawStep(steps []installStep, step, action string) bool {
	return slices.ContainsFunc(steps, func(st installStep) bool {
		return st.Step == step && st.Action == action
	})
}

// sawStepNoteHolding reports whether any line of the run carried the word, in its note or in the
// sentence it was said with: the tests ask whether the run named a thing, not which field it put
// the name in.
func sawStepNoteHolding(steps []installStep, word string) bool {
	for _, st := range steps {
		if strings.Contains(strings.ToLower(st.Note), word) || strings.Contains(strings.ToLower(st.Code), word) {
			return true
		}
		for _, v := range st.Vars {
			if s, ok := v.(string); ok && strings.Contains(strings.ToLower(s), word) {
				return true
			}
		}
	}
	return false
}

// stepLines renders a run for a failure message, one line each.
func stepLines(steps []installStep) []string {
	out := []string{}
	for _, st := range steps {
		out = append(out, fmt.Sprintf("%s/%s %s [%s]", st.Step, st.Action, st.Note, st.Code))
	}
	return out
}
