package main

import (
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"testing/fstest"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// Two shipped containers stand in for two releases of one app: the clock's and flights'
// stamps, ordered by the stamps themselves (whichever app last bumped is the newer), and the
// seed compares only their version stamps. Both are built from source here, so a re-vendored
// app never moves this test.
func seedApps(t *testing.T) (newer, older []byte) {
	t.Helper()
	a, err1 := os.ReadFile(filepath.Join("apps", "clock.orbapp"))
	b, err2 := os.ReadFile(filepath.Join("apps", "flights.orbapp"))
	if err1 != nil || err2 != nil {
		t.Skipf("no shipped apps to seed from: %v %v", err1, err2)
	}
	ca, errA := orbnet.ParseApp(a)
	cb, errB := orbnet.ParseApp(b)
	if errA != nil || errB != nil {
		t.Fatalf("shipped apps do not parse: %v %v", errA, errB)
	}
	if c, ok := orbnet.AppVersionCompare(ca.Version, cb.Version); !ok || c == 0 {
		// Both at one release (every app ships as v1.9.0): the older one is the color picker
		// as it shipped in v1.3.1, kept in testdata for exactly this.
		b, err2 = os.ReadFile(filepath.Join("testdata", "color_picker-v1.3.1.orbapp"))
		if err2 != nil {
			t.Fatalf("the older app fixture: %v", err2)
		}
		if cb, errB = orbnet.ParseApp(b); errB != nil {
			t.Fatalf("the older app fixture does not parse: %v", errB)
		}
	}
	switch c, ok := orbnet.AppVersionCompare(ca.Version, cb.Version); {
	case !ok || c == 0:
		t.Fatalf("clock %q and the other app %q do not order", ca.Version, cb.Version)
	case c < 0:
		return b, a
	}
	return a, b
}

// The shipped clock, for the Restore tests: they name the slug, not a release order.
func shippedClock(t *testing.T) []byte {
	t.Helper()
	b, err := os.ReadFile(filepath.Join("apps", "clock.orbapp"))
	if err != nil {
		t.Skipf("no shipped clock to restore: %v", err)
	}
	return b
}

func shelf(app, theme []byte) fs.FS {
	return fstest.MapFS{
		"apps/clock.orbapp":        {Data: app},
		"themes/skeleton.orbtheme": {Data: theme},
	}
}

func seedAll(t *testing.T, src fs.FS, user string) []string {
	t.Helper()
	lines, err := seedUserLibrary(src, user, []string{libAppsSubdir, libThemesSubdir})
	if err != nil {
		t.Fatal(err)
	}
	return lines
}

func readUser(user string, p ...string) (string, bool) {
	b, err := os.ReadFile(filepath.Join(append([]string{user}, p...)...))
	return string(b), err == nil
}

// The compiled-in shelf is what a release seeds from, and it carries the shipped files.
func TestShippedLibIsCompiledIn(t *testing.T) {
	for _, p := range []string{"apps/clock.orbapp", "themes/skeleton.orbtheme"} {
		if b, err := fs.ReadFile(shippedLib, p); err != nil || len(b) == 0 {
			t.Errorf("%s is not compiled in: %v", p, err)
		}
	}
}

func TestSeedFillsAnEmptyLibraryOnce(t *testing.T) {
	newer, _ := seedApps(t)
	user := t.TempDir()
	if lines := seedAll(t, shelf(newer, []byte("skeleton v1")), user); len(lines) != 2 {
		t.Errorf("a first launch should seed both files, said %v", lines)
	}
	if got, _ := readUser(user, "apps", "clock.orbapp"); got != string(newer) {
		t.Errorf("the app was not seeded")
	}
	if again := seedAll(t, shelf(newer, []byte("skeleton v1")), user); len(again) != 0 {
		t.Errorf("a second launch seeded again: %v", again)
	}
}

// The owner's question: seeded, then deleted from the library, then the hub restarts. For a
// THEME the answer is still the owner's, and that is the half of the rule §11 left standing:
// the app half is TestSeedRewritesADeletedShippedApp below, because a shipped app is in the
// hub's library always now and the row is not the owner's to make disappear.
func TestSeedNeverRespawnsADeletedFile(t *testing.T) {
	newer, _ := seedApps(t)
	user := t.TempDir()
	seedAll(t, shelf(newer, []byte("skeleton v1")), user)
	os.Remove(filepath.Join(user, "apps", "clock.orbapp"))
	os.Remove(filepath.Join(user, "themes", "skeleton.orbtheme"))
	if lines := seedAll(t, shelf(newer, []byte("skeleton v2")), user); len(lines) != 1 ||
		!strings.Contains(lines[0], "apps/clock.orbapp") {
		t.Errorf("a restart touched more than the shipped app it always ships: %v", lines)
	}
	if _, ok := readUser(user, "themes", "skeleton.orbtheme"); ok {
		t.Errorf("the deleted theme came back")
	}
	// removing the whole library, ledger and all, is the way back to the shipped shelf
	os.RemoveAll(user)
	if lines := seedAll(t, shelf(newer, []byte("skeleton v2")), user); len(lines) != 2 {
		t.Errorf("a removed library was not reseeded: %v", lines)
	}
}

func TestSeedUpdatesOnlyUntouchedCopies(t *testing.T) {
	newer, older := seedApps(t)
	user := t.TempDir()
	seedAll(t, shelf(older, []byte("skeleton v1")), user)
	// a release with a newer app and a re-baked theme replaces both untouched copies
	seedAll(t, shelf(newer, []byte("skeleton v2")), user)
	if got, _ := readUser(user, "apps", "clock.orbapp"); got != string(newer) {
		t.Errorf("an untouched app was not updated to the newer release")
	}
	if got, _ := readUser(user, "themes", "skeleton.orbtheme"); got != "skeleton v2" {
		t.Errorf("an untouched theme was not updated, got %q", got)
	}
	// a later release that ships an OLDER app never downgrades
	seedAll(t, shelf(older, []byte("skeleton v2")), user)
	if got, _ := readUser(user, "apps", "clock.orbapp"); got != string(newer) {
		t.Errorf("an older release downgraded the app")
	}
	// the owner edits the theme; the next release leaves it alone
	os.WriteFile(filepath.Join(user, "themes", "skeleton.orbtheme"), []byte("my skeleton"), 0o644)
	seedAll(t, shelf(newer, []byte("skeleton v3")), user)
	if got, _ := readUser(user, "themes", "skeleton.orbtheme"); got != "my skeleton" {
		t.Errorf("an owner-changed theme was overwritten, got %q", got)
	}
}

// oldFormat is the shipped clock with its FORMAT word set one back, as a release before a
// format change left it on the shelf. ParseApp refuses it, which is the point.
func oldFormat(t *testing.T, b []byte) []byte {
	t.Helper()
	o := append([]byte(nil), b...)
	o[4]-- // word 1, little-endian: the FORMAT
	if _, err := orbnet.ParseApp(o); err == nil || !orbnet.AppFormatOlder(o) {
		t.Fatalf("the stand-in old container should refuse as an older FORMAT: %v", err)
	}
	return o
}

// A shelf app from before a FORMAT change cannot be read to compare versions, and the hub
// kept it: v1.2.32 over v1.2.16 left clock, HSB, Flights and Weather as FORMAT 3 files no
// v1.2.32 orb runs, with no Install or Update on their rows (owner, 2026-11-08). The
// shipped copy replaces an older FORMAT whether the hub placed it or it predates the ledger.
func TestSeedReplacesAnOlderFormat(t *testing.T) {
	cur := shippedClock(t)
	old := oldFormat(t, cur)
	user := t.TempDir()
	seedAll(t, shelf(old, []byte("skeleton")), user) // the old release placed it
	seedAll(t, shelf(cur, []byte("skeleton")), user)
	if got, _ := readUser(user, "apps", "clock.orbapp"); got != string(cur) {
		t.Errorf("a hub-placed app of an older FORMAT was not replaced")
	}
	pre := t.TempDir() // before any ledger
	os.MkdirAll(filepath.Join(pre, "apps"), 0o755)
	os.WriteFile(filepath.Join(pre, "apps", "clock.orbapp"), old, 0o644)
	seedAll(t, shelf(cur, []byte("skeleton")), pre)
	if got, _ := readUser(pre, "apps", "clock.orbapp"); got != string(cur) {
		t.Errorf("a pre-ledger app of an older FORMAT was not replaced")
	}
	// not an app at all: not the seed's to judge, it stays
	junk := t.TempDir()
	os.MkdirAll(filepath.Join(junk, "apps"), 0o755)
	os.WriteFile(filepath.Join(junk, "apps", "clock.orbapp"), []byte("not an app"), 0o644)
	seedAll(t, shelf(cur, []byte("skeleton")), junk)
	if got, _ := readUser(junk, "apps", "clock.orbapp"); got != "not an app" {
		t.Errorf("a file that is not an app was overwritten")
	}
}

func TestSeedLeavesFilesItDidNotPlace(t *testing.T) {
	newer, older := seedApps(t)
	user := t.TempDir()
	os.MkdirAll(filepath.Join(user, "themes"), 0o755)
	os.MkdirAll(filepath.Join(user, "apps"), 0o755)
	os.WriteFile(filepath.Join(user, "themes", "skeleton.orbtheme"), []byte("the owner's own"), 0o644)
	os.WriteFile(filepath.Join(user, "apps", "clock.orbapp"), older, 0o644)
	seedAll(t, shelf(newer, []byte("skeleton v1")), user)
	if got, _ := readUser(user, "themes", "skeleton.orbtheme"); got != "the owner's own" {
		t.Errorf("a theme the owner held before the seed was overwritten")
	}
	// an older shipped app that predates the ledger is still upgraded
	if got, _ := readUser(user, "apps", "clock.orbapp"); got != string(newer) {
		t.Errorf("a pre-ledger older app was not upgraded")
	}
	// and the owner's theme, once deleted, does not turn into a seeded one
	os.Remove(filepath.Join(user, "themes", "skeleton.orbtheme"))
	if lines := seedAll(t, shelf(newer, []byte("skeleton v1")), user); len(lines) != 0 {
		t.Errorf("a deleted owner file was replaced by the shipped one: %v", lines)
	}
}

// Only the user-config rung (or no library at all) is seeded: a flag, a library beside the
// executable and a clone keep the hub's hands off the user config dir.
func TestSeedKindsFollowTheLadder(t *testing.T) {
	for _, c := range []struct {
		apps, themes string
		want         int
	}{
		{"none found", "none found", 2},
		{"the user config dir", "none found", 2},
		{"beside the executable", "beside the executable", 0},
		{"the clone", "the clone", 0},
		{"-library flag", "the user config dir", 1},
	} {
		if got := seedKinds(&Library{AppsSource: c.apps, ThemesSource: c.themes}); len(got) != c.want {
			t.Errorf("%s/%s: seeded %v, want %d kinds", c.apps, c.themes, got, c.want)
		}
	}
}

// The owner's ruling of 2026-11-30 (docs/specs/vendored-shelf-design.md §11): a closed app is
// built-in only. It is never seed stock, and a copy an earlier hub seeded is reclaimed at the
// next launch when nobody touched it. These fixtures carry the shipped clock as an OPEN app and
// the shipped weather container as a CLOSED one named by the shelf's own manifest.
func closedShelf(t *testing.T, weather []byte) fstest.MapFS {
	t.Helper()
	clock, _ := seedApps(t)
	return fstest.MapFS{
		"apps/clock.orbapp":        {Data: clock},
		"apps/weather.orbapp":      {Data: weather},
		"apps/vendored.json":       {Data: closedManifest(weather)},
		"apps/BUILD.vendored":      {Data: []byte("make vendored-apps, not a container\n")},
		"themes/skeleton.orbtheme": {Data: []byte("skeleton v1")},
	}
}

// closedManifest is the format 2 shelf manifest with the one closed row these tests need. The
// hub reads a row's slug and nothing else from it (item 3), so the version and hash say what the
// shelf they were copied from said.
func closedManifest(weather []byte) []byte {
	row := func(slug, sha string) string {
		return `{"slug":"` + slug + `","version":"v0.11.0","sha256":"` + sha + `"}`
	}
	return []byte(`{"format":2,"apps":[` + strings.Join([]string{
		row("weather", sha256Hex(weather)),
		row("radar", sha256Hex([]byte("bytes the hub filed"))),
		row("pomodoro", sha256Hex(weather)),
	}, ",") + `],"size_bytes":1}`)
}

func shippedWeather(t *testing.T) []byte {
	t.Helper()
	// weather is a closed app: with ORB_CLOSED=absent the shelf carries no such file, and the
	// tests that stand in with it say so rather than pretending nothing happened.
	closedEmbedded(t, "weather")
	b, err := os.ReadFile(filepath.Join("apps", "weather.orbapp"))
	if err != nil {
		t.Fatalf("the shelf carries no weather.orbapp: %v", err)
	}
	return b
}

func ledgerOf(t *testing.T, user string) seedLedger {
	t.Helper()
	led, err := loadSeedLedger(user)
	if err != nil {
		t.Fatal(err)
	}
	return led
}

// A closed app never reaches the user library at all: no file, no ledger row, and no shelf
// metadata filed beside it. The open app beside it seeds exactly as it did.
func TestSeedWritesNoClosedApp(t *testing.T) {
	user := t.TempDir()
	lines := seedAll(t, closedShelf(t, shippedWeather(t)), user)
	if _, ok := readUser(user, "apps", "weather.orbapp"); ok {
		t.Error("a closed app was seeded into the user library")
	}
	for _, p := range [][]string{{"apps", "vendored.json"}, {"apps", "BUILD.vendored"}} {
		if _, ok := readUser(user, p...); ok {
			t.Errorf("%s is not library content and was written anyway", filepath.Join(p...))
		}
	}
	if _, ok := readUser(user, "apps", "clock.orbapp"); !ok {
		t.Error("the open app beside the closed one was not seeded")
	}
	led := ledgerOf(t, user)
	for _, key := range []string{"apps/weather.orbapp", "apps/vendored.json"} {
		if _, ok := led[key]; ok {
			t.Errorf("the ledger records %s, which the hub never wrote", key)
		}
	}
	if led["apps/clock.orbapp"] == "" {
		t.Error("the seeded clock is not recorded")
	}
	for _, l := range lines {
		if strings.Contains(l, "weather") {
			t.Errorf("the seed said something about the closed app: %s", l)
		}
	}
	// and a second launch says nothing about it either
	if again := seedAll(t, closedShelf(t, shippedWeather(t)), user); len(again) != 0 {
		t.Errorf("a second launch did something: %v", again)
	}
}

// The owner's stated repro: a hub newer than the weather.orbapp it seeded. The copy is what the
// hub filed, so the hub takes it back and the library holds no closed file.
func TestClosedSeedCleanupTakesBackAnUntouchedCopy(t *testing.T) {
	weather := shippedWeather(t)
	src := closedShelf(t, weather)
	user := t.TempDir()
	seedAll(t, src, user)
	// an earlier hub, before the shelf closed, filed it and recorded it
	os.MkdirAll(filepath.Join(user, "apps"), 0o755)
	if err := os.WriteFile(filepath.Join(user, "apps", "weather.orbapp"), weather, 0o644); err != nil {
		t.Fatal(err)
	}
	led := ledgerOf(t, user)
	led["apps/weather.orbapp"] = sha256Hex(weather)
	if err := led.save(user); err != nil {
		t.Fatal(err)
	}

	lines := seedAll(t, src, user)
	if _, ok := readUser(user, "apps", "weather.orbapp"); ok {
		t.Error("the untouched copy an earlier hub seeded is still on disk")
	}
	if _, ok := readUser(user, "apps", "clock.orbapp"); !ok {
		t.Error("the sweep took the open app with it")
	}
	if got := ledgerOf(t, user)["apps/weather.orbapp"]; got != "" {
		t.Errorf("the ledger still records the closed app: %q", got)
	}
	if !strings.Contains(strings.Join(lines, "\n"), "removed apps/weather.orbapp: ships built in only") {
		t.Errorf("the sweep did not say what it reclaimed: %v", lines)
	}
	// idempotent: the next launch finds nothing left to reclaim and says nothing
	if again := seedAll(t, src, user); len(again) != 0 {
		t.Errorf("a second sweep did something: %v", again)
	}
}

// Bytes the hub did not file stay put: the empty-hash row (the owner's own file) and a copy whose
// bytes changed both survive, with only the ledger key dropped. A key whose file is already gone
// drops quietly.
func TestClosedSeedCleanupLeavesWhatTheHubDidNotFile(t *testing.T) {
	weather := shippedWeather(t)
	user := t.TempDir()
	apps := filepath.Join(user, "apps")
	if err := os.MkdirAll(apps, 0o755); err != nil {
		t.Fatal(err)
	}
	for _, c := range []struct{ slug, body string }{
		{"weather", string(weather)},      // the owner's own, recorded with an empty hash
		{"radar", "the owner's own copy"}, // recorded, then changed on disk
	} {
		if err := os.WriteFile(filepath.Join(apps, c.slug+".orbapp"), []byte(c.body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	led := ledgerOf(t, user)
	led["apps/weather.orbapp"] = ""
	led["apps/radar.orbapp"] = sha256Hex([]byte("bytes the hub filed"))
	led["apps/pomodoro.orbapp"] = sha256Hex(weather) // recorded, and the owner already deleted it
	if err := led.save(user); err != nil {
		t.Fatal(err)
	}

	lines := seedAll(t, closedShelf(t, weather), user)
	for _, c := range []struct{ slug, want string }{{"weather", string(weather)}, {"radar", "the owner's own copy"}} {
		if got, _ := readUser(user, "apps", c.slug+".orbapp"); got != c.want {
			t.Errorf("%s: got %q, want the file left standing", c.slug, got)
		}
	}
	for _, slug := range []string{"weather", "radar", "pomodoro"} {
		if _, ok := ledgerOf(t, user)["apps/"+slug+".orbapp"]; ok {
			t.Errorf("the ledger still records the closed %s", slug)
		}
	}
	for _, l := range lines {
		if strings.Contains(l, "removed") {
			t.Errorf("the sweep claimed to remove a file it left standing: %s", l)
		}
	}
}

// A file the hub cannot reclaim is said rather than swallowed, and its ledger row stays so the
// next hub retries the removal.
func TestClosedSeedCleanupReportsAFailedDelete(t *testing.T) {
	weather := shippedWeather(t)
	user := t.TempDir()
	apps := filepath.Join(user, "apps")
	if err := os.MkdirAll(apps, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(apps, "weather.orbapp"), weather, 0o644); err != nil {
		t.Fatal(err)
	}
	led := ledgerOf(t, user)
	led["apps/weather.orbapp"] = sha256Hex(weather)
	if err := led.save(user); err != nil {
		t.Fatal(err)
	}
	// the apps directory cannot give a file up: the unlink fails, and the hub says so
	if err := os.Chmod(apps, 0o500); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.Chmod(apps, 0o700) })

	lines := seedAll(t, closedShelf(t, weather), user)
	var said string
	for _, l := range lines {
		if strings.HasPrefix(l, "kept apps/weather.orbapp:") {
			said = l
		}
	}
	if said == "" {
		t.Fatalf("a failed delete was not reported: %v", lines)
	}
	if ledgerOf(t, user)["apps/weather.orbapp"] == "" {
		t.Error("the ledger forgot a row for a file still on disk; the next hub would not retry")
	}
}

// The sweep does not need anything to seed: a hub that resolves its apps to a library elsewhere
// still reclaims closed copies from the user library it seeded once, because that is where the
// stale bytes live.
func TestClosedSeedCleanupRunsWithoutASeedPass(t *testing.T) {
	weather := shippedWeather(t)
	user := t.TempDir()
	apps := filepath.Join(user, "apps")
	if err := os.MkdirAll(apps, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(apps, "weather.orbapp"), weather, 0o644); err != nil {
		t.Fatal(err)
	}
	led := seedLedger{"apps/weather.orbapp": sha256Hex(weather)}
	if err := led.save(user); err != nil {
		t.Fatal(err)
	}
	lines, err := seedUserLibrary(closedShelf(t, weather), user, nil)
	if err != nil {
		t.Fatal(err)
	}
	if _, ok := readUser(user, "apps", "weather.orbapp"); ok {
		t.Error("the sweep skipped a closed file because there was nothing to seed")
	}
	if !strings.Contains(strings.Join(lines, "\n"), "removed apps/weather.orbapp") {
		t.Errorf("the sweep was silent: %v", lines)
	}
}

// Every app the hub ships is always in its library now, so an OPEN shipped app the hub seeded and
// the owner deleted is written again at launch. Themes keep the old rule.
func TestSeedRewritesADeletedShippedApp(t *testing.T) {
	newer, _ := seedApps(t)
	user := t.TempDir()
	seedAll(t, shelf(newer, []byte("skeleton v1")), user)
	os.Remove(filepath.Join(user, "apps", "clock.orbapp"))
	os.Remove(filepath.Join(user, "themes", "skeleton.orbtheme"))
	lines := seedAll(t, shelf(newer, []byte("skeleton v1")), user)
	if _, ok := readUser(user, "apps", "clock.orbapp"); !ok {
		t.Errorf("a deleted shipped app stayed gone: %v", lines)
	}
	if _, ok := readUser(user, "themes", "skeleton.orbtheme"); ok {
		t.Error("a deleted theme came back; §11.6 leaves that rule alone")
	}
}
