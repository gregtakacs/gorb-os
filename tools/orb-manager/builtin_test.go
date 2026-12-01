package main

// The built-in layer (docs/specs/vendored-shelf-design.md §11): the apps the shelf closes ship
// inside this binary and nowhere else. These tests hold that claim at both ends - the hub lists
// and installs a closed app it never wrote to a disk, and no door hands its container out as a
// file anybody could keep.

import (
	"bytes"
	"io/fs"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"testing/fstest"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// realShelfApp reads one container out of the shelf this binary embeds, so a closed-app test
// exercises the bytes an operator's hub really carries rather than a made-up one. A checkout
// with an unbuilt shelf carries none, and the test says so.
func realShelfApp(t *testing.T, slug string) []byte {
	t.Helper()
	b, err := fs.ReadFile(shippedLib, filepath.Join(libAppsSubdir, slug+".orbapp"))
	if err != nil || len(b) == 0 {
		t.Skipf("this shelf carries no %s.orbapp to close: %v", slug, err)
	}
	if _, err := orbnet.ParseApp(b); err != nil {
		t.Fatalf("the shelf's %s.orbapp does not parse: %v", slug, err)
	}
	return b
}

// builtinFixture is a built-in layer holding two apps the shelf closes and one it leaves open,
// the manifest that says so, and the make note the real shelf carries beside it.
func builtinFixture(t *testing.T) fstest.MapFS {
	t.Helper()
	weather, radar := realShelfApp(t, "weather"), realShelfApp(t, "radar")
	return fstest.MapFS{
		"apps/weather.orbapp":      {Data: weather},
		"apps/radar.orbapp":        {Data: radar},
		"apps/clock.orbapp":        {Data: shippedClock(t)},
		"apps/vendored.json":       {Data: closedManifest(weather)},
		"apps/BUILD.vendored":      {Data: []byte("make vendored-apps built these\n")},
		"themes/skeleton.orbtheme": {Data: []byte("skeleton v1")},
	}
}

// closedFixtureLibrary is a hub whose app directory is appsDir and whose memory is the fixture.
func closedFixtureLibrary(t *testing.T, appsDir string) *Library {
	t.Helper()
	return &Library{AppsDir: appsDir, Builtin: builtinFixture(t)}
}

// listingOf answers /api/library for this hub, the way the face sees it.
func listingOf(t *testing.T, lib *Library) *LibraryPayload {
	t.Helper()
	out := &LibraryPayload{Apps: []LibraryFile{}, Themes: []LibraryFile{}, Refused: []LibraryRefusal{}}
	lib.listApps(out)
	return out
}

// A closed app is a row even though the hub wrote no file, and the row says what it is: built
// in, and shipped. An open shipped app beside it is shipped too, which is why shipped-ness is
// asked of the layer's directory rather than of its manifest.
func TestLibraryListsWhatItNeverWrote(t *testing.T) {
	lib := closedFixtureLibrary(t, t.TempDir())
	rows := map[string]LibraryFile{}
	for _, a := range listingOf(t, lib).Apps {
		rows[a.Slug] = a
	}
	for slug := range map[string]bool{"weather": true, "radar": true, "clock": true} {
		a, ok := rows[slug]
		if !ok {
			t.Errorf("the library lists no %s", slug)
			continue
		}
		if !a.Shipped {
			t.Errorf("the %s row is not marked shipped", slug)
		}
		// Every row here is a memory row: the directory is empty, and the built-in layer is the
		// only shelf this hub can read. The open app reads the same as the closed ones.
		if !a.BuiltIn {
			t.Errorf("the %s row says builtin=false while the library directory holds no file", slug)
		}
		if a.Version == "" || a.Bytes == 0 {
			t.Errorf("the %s row carries no version or size: %+v", slug, a)
		}
	}
	// The manifest and the make note are the hub's own metadata: neither becomes a row.
	for _, a := range rows {
		if a.Slug == "vendored" || strings.HasSuffix(a.File, "BUILD.vendored") {
			t.Errorf("shelf metadata turned into a library row: %+v", a)
		}
	}
	// and no row appeared because something was written to the directory
	for _, e := range mustReadDir(t, lib.AppsDir) {
		t.Errorf("listing the built-in layer wrote %s into the library", e.Name())
	}
}

func mustReadDir(t *testing.T, dir string) []os.DirEntry {
	t.Helper()
	ents, err := os.ReadDir(dir)
	if err != nil {
		t.Fatal(err)
	}
	return ents
}

// The one state a laptop with no library at all is in: the built-in layer alone is a whole
// library, rows and versions and all.
func TestBuiltInLayerIsAWholeLibrary(t *testing.T) {
	lib := closedFixtureLibrary(t, "")
	p := listingOf(t, lib)
	if len(p.Apps) != 3 {
		t.Errorf("a hub with no app directory lists %d apps, want the three it carries in memory: %+v",
			len(p.Apps), p.Apps)
	}
	if len(p.Refused) != 0 {
		t.Errorf("a memory-only library refused %+v, and the face has no way to say why", p.Refused)
	}
}

// Directory and memory hold one slug: the file the operator's library holds describes the row,
// and it is still marked shipped because the hub ships that app too.
func TestLibraryMergedRowsComeFromTheDirectoryAndSayShipped(t *testing.T) {
	dir := t.TempDir()
	weather := realShelfApp(t, "weather")
	// The library holds an older weather, as a seeded copy from the release before this one does.
	if err := os.WriteFile(filepath.Join(dir, "weather.orbapp"), weather, 0o644); err != nil {
		t.Fatal(err)
	}
	lib := closedFixtureLibrary(t, dir)
	p := listingOf(t, lib)
	var n int
	for _, a := range p.Apps {
		if a.Slug != "weather" {
			continue
		}
		n++
		if !a.Shipped {
			t.Error("the weather row is not marked shipped")
		}
		if a.BuiltIn {
			t.Error("the row describes the built-in copy while the directory holds the file")
		}
	}
	if n != 1 {
		t.Errorf("the library lists %d weather rows, want one merged row", n)
	}
	// Rows arrive sorted: the face draws them in the order they land.
	for i := 1; i < len(p.Apps); i++ {
		if p.Apps[i-1].Slug > p.Apps[i].Slug {
			t.Errorf("the listing is not sorted at %d: %s before %s", i, p.Apps[i-1].Slug, p.Apps[i].Slug)
		}
	}
}

// A closed app's bytes come out of memory for the callers that install them, and the door with
// a card in front of them answers nothing at all.
func TestAClosedAppInstallsFromMemoryAndIsNotAFile(t *testing.T) {
	lib := closedFixtureLibrary(t, t.TempDir())
	weather := realShelfApp(t, "weather")
	body, builtin, err := lib.appBytes("weather")
	if err != nil {
		t.Fatalf("appBytes(weather) = %v", err)
	}
	if !builtin {
		t.Error("the weather bytes did not come from the built-in layer")
	}
	if !bytes.Equal(body, weather) {
		t.Error("the hub served weather from somewhere other than the shelf it was built with")
	}
	got, err := lib.Container("weather")
	if err != nil || !bytes.Equal(got, weather) {
		t.Errorf("Container(weather) = %d bytes, %v; the install door must reach a closed app", len(got), err)
	}
	// The device door, which is the one that has a card and a caller on the other side, does not.
	if got, err := lib.diskContainer("weather"); err != nil || got != nil {
		t.Errorf("the device door answered %d bytes for a closed app, %v; want nothing", len(got), err)
	}
	// A slug the layer does not carry is still nothing, with no error to misread as a refusal.
	if got, err := lib.diskContainer("nosuch"); err != nil || got != nil {
		t.Errorf("the device door = %d bytes, %v for an app this hub has never heard of", len(got), err)
	}
}

// The editor's memo keys a library-served region on a stamp, and a memory file has no modification
// time to give it. The content hash is the form that cannot lie about a rebuild the binary already
// holds, and it is stable across calls.
func TestBuiltinContainerStampIsAContentHash(t *testing.T) {
	lib := closedFixtureLibrary(t, t.TempDir())
	stamp := lib.ContainerStamp("weather")
	if !strings.HasPrefix(stamp, "builtin@") || len(stamp) != len("builtin@")+12 {
		t.Errorf("ContainerStamp(weather) = %q, want builtin@ plus twelve hex digits", stamp)
	}
	if again := lib.ContainerStamp("weather"); again != stamp {
		t.Errorf("the built-in stamp moved between calls: %q then %q", stamp, again)
	}
	if got := lib.ContainerStamp("nosuch"); got != "" {
		t.Errorf("the stamp for an app this hub has not got = %q, want the empty answer", got)
	}
	// A name that is not a slug gets the same empty answer rather than a stat on a joined path.
	if got := lib.ContainerStamp("../clock"); got != "" {
		t.Errorf("ContainerStamp of a traversal name = %q", got)
	}
}

// Every app this hub ships is in its library for good, closed or open, and scripted calls agree
// with the face, which stopped offering the press (§11.5).
func TestLibraryDropRefusesEveryAppTheHubShips(t *testing.T) {
	dir := t.TempDir()
	weather := realShelfApp(t, "weather")
	clock := shippedClock(t)
	for _, f := range []struct {
		slug string
		body []byte
	}{{"weather", weather}, {"clock", clock}, {"stray", clock}} {
		if err := os.WriteFile(filepath.Join(dir, f.slug+".orbapp"), f.body, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	for _, c := range []struct{ slug, why string }{
		{"weather", "a closed app"},
		{"clock", "an open shipped app, whose file a released hub seeded"},
	} {
		_, err := closedFixtureLibrary(t, dir).Drop("app", c.slug)
		if err == nil {
			t.Errorf("Drop(app, %s) succeeded on %s", c.slug, c.why)
			continue
		}
		if !strings.Contains(err.Error(), hubSay("hub.refuse.drop-shipped-app", "name", strconv.Quote(c.slug))) {
			t.Errorf("Drop(app, %s) = %v, want the shipped-app refusal", c.slug, err)
		}
		if _, statErr := os.Stat(filepath.Join(dir, c.slug+".orbapp")); statErr != nil {
			t.Errorf("the refusal deleted %s.orbapp anyway: %v", c.slug, statErr)
		}
	}
	// A hub with nowhere writable still refuses on the shipped answer rather than on the
	// directory it was never given: the row is not removable either way.
	if _, err := closedFixtureLibrary(t, "").Drop("app", "clock"); err == nil ||
		!strings.Contains(err.Error(), "ships with Orb Manager") {
		t.Errorf("Drop on a read-only hub = %v, want the shipped-app refusal", err)
	}
	// An operator's own app, which the layer does not carry, is dropped exactly as before.
	lib := closedFixtureLibrary(t, dir)
	if _, err := lib.Drop("app", "stray"); err != nil {
		t.Errorf("Drop of an operator's app = %v, want it to go", err)
	}
	if _, statErr := os.Stat(filepath.Join(dir, "stray.orbapp")); !os.IsNotExist(statErr) {
		t.Error("the stray is still on disk after a Drop that answered ok")
	}
	// A theme of the same stem is the owner's, and always was: §11.6 leaves theming a decision.
	themed := closedFixtureLibrary(t, dir)
	themed.ThemesDir = dir
	if err := os.WriteFile(filepath.Join(dir, "clock.orbtheme"), []byte("bytes"), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := themed.Drop("theme", "clock"); err != nil {
		t.Errorf("Drop(theme, clock) = %v; an app shipping does not make its themes ship", err)
	}
}

// closedGETRoutes is every GET door this hub answers, taken from routes() and the routesX
// functions it calls (the same audit editor_gate_test.go's gateControlRoutes walks): the page
// itself, the read-only API, the editor's file doors, the card doors, the device proxy, and the
// static trees. Each is asked below for a closed app's container.
//
//	/  /api/library  /api/library/versions  /api/library/version/get  /api/library/entries
//	/api/library/design  /api/editor/origin  /api/editor/source  /api/console  /api/logs
//	/api/sd/list  /api/sd/peek  /api/sd/theme/preview  /api/theme/preview
//	/api/theme/shelf-preview  /api/theme/list  /api/theme/apps  /api/theme/warm-status
//	/api/maps/fetch  /api/maps/source  /api/updates  /api/agent/versions  /api/build
//	/api/ops  /api/ports  /api/status  /api/orb/known  /api/orb/paired  /api/orb/pair/status
//	/api/orb/where  /api/orb/reset/path  /api/orb/settings-frame  /api/fleet  /api/lonely
//	/api/library/journal  /api/watch  /apps/<ip>/<slug>/  /editor/  /editor/hub/
//	/runtime/maps@1/orbmap.js  /web/tabs.js  /orb/<ip>/api/v1/status  /orb/<ip>/api/v1/sd/list
//
// None of them takes a container's bytes as its answer: the listing names rows, the doors above
// answer regions, entries, JSON and PNGs, the card doors read the card, and the proxy dials an
// orb. The one door that has ever answered a hub-side container raw is the device hook behind
// /orb/<ip>/api/v1/*, and main.go wires it to diskContainer for exactly this reason.
func TestNoRouteServesAClosedContainer(t *testing.T) {
	lib := closedFixtureLibrary(t, t.TempDir())
	weather := realShelfApp(t, "weather")
	// The first sixty-four bytes are the container's header: the magic, the FORMAT, the size and
	// the name table. A body that carries them is the file, whatever the route calls it.
	needle := weather[:64]

	s := newHub()
	s.lib = lib
	mux := http.NewServeMux()
	s.routes(mux)

	ip := "127.0.0.1"
	for _, path := range []string{
		"/", "/api/library", "/api/library?app=weather",
		"/api/library/versions?app=weather", "/api/library/version/get?app=weather&stem=weather-aurora",
		"/api/library/entries?app=weather", "/api/library/design?app=weather",
		"/api/editor/origin?app=weather", "/api/editor/source?slug=weather",
		"/api/console?ip=" + ip + "&limit=1", "/api/logs?ip=" + ip,
		"/api/sd/list?ip=" + ip, "/api/sd/peek?ip=" + ip + "&path=apps/weather.orbapp",
		"/api/sd/theme/preview?ip=" + ip + "&file=themes/weather-aurora.orbtheme",
		"/api/theme/preview?ip=" + ip + "&file=weather-aurora", "/api/theme/shelf-preview?file=weather-aurora",
		"/api/theme/list?ip=" + ip, "/api/theme/apps?ip=" + ip, "/api/theme/warm-status?ip=" + ip,
		"/api/maps/fetch?ip=" + ip, "/api/maps/source?ip=" + ip,
		"/api/updates?ip=" + ip, "/api/agent/versions?ip=" + ip, "/api/build", "/api/ops",
		"/api/ports", "/api/status", "/api/orb/known?mac=aabbccddeeff", "/api/orb/paired",
		"/api/orb/pair/status", "/api/orb/where?mac=aabbccddeeff", "/api/orb/reset/path?ip=" + ip,
		"/api/orb/settings-frame?ip=" + ip, "/api/fleet", "/api/lonely", "/api/library/journal",
		"/api/watch?ip=" + ip,
		"/apps/" + ip + "/weather/", "/editor/", "/editor/hub/",
		"/runtime/maps@1/orbmap.js", "/web/tabs.js",
		"/orb/" + ip + "/api/v1/status", "/orb/" + ip + "/api/v1/sd/list",
	} {
		rec := httptest.NewRecorder()
		req := httptest.NewRequest(http.MethodGet, path, nil)
		req.Header.Set(tokenHeader, s.token)
		req.Header.Set("Sec-Fetch-Site", "same-origin")
		mux.ServeHTTP(rec, req)
		if body := rec.Body.Bytes(); bytes.Contains(body, needle) {
			t.Errorf("%s answered a closed app's container bytes (%d byte body, %d byte header): the file is out of the hub",
				path, len(body), len(needle))
		}
	}
	// The two shapes a download door would have had, the retired press's route and the
	// containers door: none of them carries bytes out, and none is registered. The POST below
	// pins that the retired restore press answers 404 rather than restoring anything.
	for _, path := range []string{
		"/api/library/download?app=weather", "/apps/weather.orbapp",
		"/api/library/restore", "/api/v1/apps/containers/weather",
	} {
		if rec := gateGet(t, mux, s, path); rec.Code != http.StatusNotFound {
			t.Errorf("GET %s = %d, want 404: no door carries a closed container out", path, rec.Code)
		}
	}
	for _, path := range []string{"/api/library/restore"} {
		rec := httptest.NewRecorder()
		req := httptest.NewRequest(http.MethodPost, path, nil)
		req.Header.Set(tokenHeader, s.token)
		req.Header.Set("Sec-Fetch-Site", "same-origin")
		mux.ServeHTTP(rec, req)
		if rec.Code != http.StatusNotFound {
			t.Errorf("POST %s = %d, want 404: the press is gone, not gated", path, rec.Code)
		}
	}
	// The library listing still names the closed app, which is the whole point of the layer: a
	// row with no file behind it, and the face cannot tell the difference except by its own flag.
	if !bytes.Contains(mustBody(t, mux, s, "/api/library"), []byte(`"slug":"weather"`)) {
		t.Error("the listing lost the closed app's row")
	}
}

// gateGet is a credentialed read of the hub's own page, which is what the doors above take.
func gateGet(t *testing.T, mux *http.ServeMux, s *Server, path string) *httptest.ResponseRecorder {
	t.Helper()
	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodGet, path, nil)
	req.Header.Set(tokenHeader, s.token)
	req.Header.Set("Sec-Fetch-Site", "same-origin")
	mux.ServeHTTP(rec, req)
	return rec
}

func mustBody(t *testing.T, mux *http.ServeMux, s *Server, path string) []byte {
	t.Helper()
	return gateGet(t, mux, s, path).Body.Bytes()
}
