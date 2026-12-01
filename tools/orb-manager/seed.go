package main

import (
	"bytes"
	"crypto/sha256"
	"embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strings"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// A released hub is one executable. The shipped shelf (the first-party apps and the default
// theme a new orb wears) is compiled in as seed stock, and at launch it is copied into the
// user's own library, <user config>/orb-manager/{apps,themes}, which the hub then reads and
// writes like any other library directory. The directory stays the library (library.go):
// what the Library pane lists is what an install sends, and an operator who drops a file in
// has changed what the hub installs with no rebuild.
//
// Seeding only ever feeds that one rung. A -library flag, a library beside the executable
// (make manager's dev layout) or a clone's tree wins the ladder as before, and nothing is
// written to the user config dir on their behalf.
//
// The ledger, .seeded.json beside apps/ and themes/, is what makes the seed polite. It
// records each file the hub placed and the sha256 of the bytes it wrote, so a later launch
// can tell three cases apart that the directory alone cannot:
//
//   - a file the hub placed and nobody touched: a newer release may replace it (an app
//     only at a higher version, so a release never downgrades; a theme whenever its bytes
//     moved, since a theme carries no version to compare).
//   - a file the hub placed and the owner deleted: a THEME is never put back, and a closed
//     app is never there to put back. A seeded DEFAULT APP is written again: every app Orb
//     Manager ships is always in its library (owner ruling 2026-11-30, §11), so a deleted
//     file is a missing file, not a decision about the shelf.
//   - a file the owner changed, or had before the hub ever seeded: theirs, never touched.
//
// The closed apps (apps/vendored.json's rows) are the shelf's other half: compiled in,
// copied to no disk, and installed onto an orb straight from the binary. A copy an earlier
// hub seeded, untouched, is removed at launch by cleanupClosedSeeds. Deleting the whole
// user library, ledger included, is the way back to the shipped shelf.

// The built-in layer (docs/specs/vendored-shelf-design.md §11): the closed apps' containers
// are compiled in here and exist nowhere else on the operator's disk. The manifest is
// embedded beside them so the set is read from the same binary that carries the bytes.
//
//go:embed apps/*.orbapp apps/vendored.json themes/*.orbtheme
var shippedLib embed.FS

// vendoredManifest is the closed set's file inside the built-in layer: a tracked row list
// (format 2, docs/specs/vendored-shelf-design.md §3), never a container and never seeded.
const vendoredManifest = "apps/vendored.json"

// closedSlugs reads the closed set out of src's vendored manifest: the rows of
// apps/vendored.json's "apps" array (format 2), keyed by slug. A missing or unreadable
// manifest is the empty set: a hub that cannot name its closed apps still serves every open
// one it carries, and main.go says the line once at startup rather than panicking.
func closedSlugs(src fs.FS) map[string]bool {
	out := map[string]bool{}
	raw, err := fs.ReadFile(src, vendoredManifest)
	if err != nil {
		return out
	}
	var doc struct {
		Format int `json:"format"`
		Apps   []struct {
			Slug string `json:"slug"`
		} `json:"apps"`
	}
	if err := json.Unmarshal(raw, &doc); err != nil {
		return out
	}
	for _, a := range doc.Apps {
		if a.Slug != "" {
			out[a.Slug] = true
		}
	}
	return out
}

// containerExt is the extension a shipped file must carry to be library seed stock: an app
// container under apps/, a theme under themes/. The manifest and any other file that rides
// in the same folder is the hub's own metadata, not the operator's library.
func containerExt(kind, name string) bool {
	want := ".orbapp"
	if kind == libThemesSubdir {
		want = ".orbtheme"
	}
	return strings.EqualFold(filepath.Ext(name), want)
}

// seedLedgerName is the ledger's file name inside the user library root.
const seedLedgerName = ".seeded.json"

// seedLedger maps "apps/clock.orbapp" to the sha256 of the bytes the hub last wrote there.
// An empty hash marks a name the owner held before the hub seeded it: theirs for good.
type seedLedger map[string]string

func sha256Hex(b []byte) string {
	s := sha256.Sum256(b)
	return hex.EncodeToString(s[:])
}

// seedUserLibrary copies the shipped shelf (src, laid out as apps/ and themes/) into
// userLib for the kinds named, under the ledger's rules, and answers one line per file it
// wrote. An unreadable ledger is reported and read as empty, which costs at most one
// respawn of a deleted file, never an overwrite: an existing file the ledger does not know
// is still treated as the owner's.
//
// Two rules come from the owner's ruling of 2026-11-30 (§11), and both are this function's:
//
//   - a closed app is never written here. Its container lives in the binary and the hub
//     installs it from there, so the user library holds no copy of it at all; the manifest
//     that names it is the hub's metadata and is not seed stock either. A copy an earlier
//     hub seeded is removed at launch when nobody touched it (cleanupClosedSeeds).
//   - an OPEN shipped app the hub seeded and the owner then deleted is written again. Every
//     app Orb Manager ships is always in its library now, so the row cannot be made to
//     disappear from the shelf; the delete rule that used to protect an owner's choice about
//     a shipped app is retired for apps. Themes keep the old rule.
func seedUserLibrary(src fs.FS, userLib string, kinds []string) ([]string, error) {
	var did []string
	led, lerr := loadSeedLedger(userLib)
	if lerr != nil {
		did = append(did, lerr.Error())
	}
	closed := closedSlugs(src)
	changed := false

	// A closed app is built-in only whether or not this pass seeds apps: the sweep reclaims
	// the copies an earlier hub filed even from a launch that carried nothing to seed.
	if len(closed) > 0 {
		var cl []string
		cl, changed = cleanupClosedSeeds(closed, led, userLib)
		did = append(did, cl...)
	}
	for _, kind := range kinds {
		ents, err := fs.ReadDir(src, kind)
		if err != nil {
			continue
		}
		dst := filepath.Join(userLib, kind)
		if err := os.MkdirAll(dst, 0o755); err != nil {
			return did, fmt.Errorf("the user library %s cannot be made: %w", dst, err)
		}
		for _, e := range ents {
			if e.IsDir() || !containerExt(kind, e.Name()) {
				continue
			}
			if kind == libAppsSubdir && closed[strings.TrimSuffix(e.Name(), filepath.Ext(e.Name()))] {
				continue
			}
			key := path.Join(kind, e.Name())
			body, err := fs.ReadFile(src, key)
			if err != nil {
				did = append(did, fmt.Sprintf("skipped %s: %v", key, err))
				continue
			}
			to := filepath.Join(dst, e.Name())
			have, herr := os.ReadFile(to)
			exists := herr == nil
			rec, known := led[key]
			write := false
			switch {
			case !known && !exists:
				write = true
			case !known && bytes.Equal(have, body):
				led[key], changed = sha256Hex(body), true
			case !known:
				// There before the ledger: an older shipped app is still upgraded, anything
				// else is the owner's from now on.
				if kind == libAppsSubdir && appIsNewer(body, have) {
					write = true
				} else {
					led[key], changed = "", true
				}
			case !exists && kind == libAppsSubdir && rec != "":
				// A seeded default app the owner deleted: written again. A shipped app is in
				// the hub's library always now (§11), and the row is not the owner's to make
				// disappear. An empty hash is the owner's own file, which stays deleted.
				write = true
			case !exists, rec == "", sha256Hex(have) != rec, bytes.Equal(have, body):
				// a deleted theme, the owner's, changed by the owner, or already current
			case kind == libAppsSubdir:
				write = appIsNewer(body, have)
			default:
				write = true
			}
			if !write {
				continue
			}
			if err := writeFileAtomic(to, body); err != nil {
				did = append(did, fmt.Sprintf("skipped %s: %v", key, err))
				continue
			}
			// SA1 step 2, seeded apps, and step 3 for what sits beside a seeded THEME: a seeded
			// entry is a shipped entry and so is never site-sourced. A legacy `.origin.json` the
			// store or an import left beside a slug or a file this seed overwrote would describe
			// bytes the site did not send, so it comes down. Recorded as a refusal rather than
			// aborting the seed, the way the unreadable ledger is: the bytes are right and only
			// their stale provenance note is left standing.
			if ext := strings.ToLower(filepath.Ext(e.Name())); ext == ".orbapp" || ext == ".orbtheme" {
				if err := removeLegacySidecar(to); err != nil {
					did = append(did, fmt.Sprintf("seeded %s with a legacy provenance file standing beside it: %v", key, err))
				}
			}
			led[key], changed = sha256Hex(body), true
			did = append(did, fmt.Sprintf("seeded %s into %s", key, userLib))
		}
	}
	if changed {
		if err := led.save(userLib); err != nil {
			return did, err
		}
	}
	return did, nil
}

// cleanupClosedSeeds takes down the copies of the closed apps a released hub seeded into
// userLib before the ruling of 2026-11-30: a closed app is built into the program and is
// never the user library's content, so a file the hub wrote there and nobody touched since
// comes out, and its ledger key with it. The ledger is what makes this safe: an empty hash
// means the owner held the file before the hub ever seeded it, a hash that is not the
// file's says the owner edited it, and no key at all says the hub never wrote it. Each of
// those three stays exactly where it is, unnamed.
//
// It is idempotent by construction: the run that removes a file removes its key, and a
// later launch has no key to act on, writes nothing and says nothing.
func cleanupClosedSeeds(closed map[string]bool, led seedLedger, userLib string) (did []string, changed bool) {
	slugs := make([]string, 0, len(closed))
	for slug := range closed {
		slugs = append(slugs, slug)
	}
	sort.Strings(slugs)
	for _, slug := range slugs {
		key := path.Join(libAppsSubdir, slug+".orbapp")
		rec, known := led[key]
		if !known {
			continue
		}
		// Nothing was ever written here that the hub owes: drop the key and the row goes quiet
		// for good, and the file stays exactly where the owner put it.
		drop := func() {
			delete(led, key)
			changed = true
		}
		to := filepath.Join(userLib, libAppsSubdir, slug+".orbapp")
		have, err := os.ReadFile(to)
		switch {
		case rec == "": // the owner's own file, named before the hub ever wrote one
			drop()
			continue
		case errors.Is(err, fs.ErrNotExist): // the owner already deleted it: the key is all that is left
			drop()
			continue
		case err != nil: // unreadable, so nothing about it can be judged: leave the row for the next hub
			continue
		case sha256Hex(have) != rec: // bytes the hub did not file
			drop()
			continue
		}
		if err := os.Remove(to); err != nil {
			did = append(did, fmt.Sprintf("kept %s: %v", key, err))
			continue
		}
		drop()
		line := fmt.Sprintf("removed %s: ships built in only", key)
		// The legacy provenance file an older hub's site import left beside it belongs to
		// the container and to nothing else, so it comes down with it. Having none is the
		// ordinary case; failing to clear one is worth a line.
		if err := removeLegacySidecar(to); err != nil {
			line = fmt.Sprintf("%s with a legacy provenance file standing beside it: %v", line, err)
		}
		did = append(did, line)
	}
	return did, changed
}

// loadSeedLedger reads userLib's ledger. A missing one is empty; an unreadable one is
// empty too, with the error saying so.
func loadSeedLedger(userLib string) (seedLedger, error) {
	p := filepath.Join(userLib, seedLedgerName)
	led := seedLedger{}
	b, err := os.ReadFile(p)
	if err != nil {
		return led, nil
	}
	if err := json.Unmarshal(b, &led); err != nil {
		return seedLedger{}, fmt.Errorf("the seed ledger %s is unreadable (%v); starting a new one", p, err)
	}
	return led, nil
}

func (led seedLedger) save(userLib string) error {
	p := filepath.Join(userLib, seedLedgerName)
	b, _ := json.MarshalIndent(led, "", "  ")
	if err := writeFileAtomic(p, append(b, '\n')); err != nil {
		return fmt.Errorf("the seed ledger %s cannot be written: %w", p, err)
	}
	return nil
}

// appIsNewer answers whether container body carries a higher app version than have. An
// unparsable side or an incomparable pair is "no": the seed never replaces on a guess.
func appIsNewer(body, have []byte) bool {
	nb, e1 := orbnet.ParseApp(body)
	if e1 != nil {
		return false
	}
	ob, e2 := orbnet.ParseApp(have)
	if e2 != nil {
		// A copy of an older FORMAT cannot be read to compare, and no firmware this hub
		// installs onto can run it: the shipped copy supersedes it. Anything else that will
		// not parse is not ours to judge and stays.
		return orbnet.AppFormatOlder(have)
	}
	c, ok := orbnet.AppVersionCompare(nb.Version, ob.Version)
	return ok && c > 0
}

func writeFileAtomic(to string, body []byte) error {
	tmp := to + ".seed"
	if err := os.WriteFile(tmp, body, 0o644); err != nil {
		return err
	}
	if err := os.Rename(tmp, to); err != nil {
		os.Remove(tmp)
		return err
	}
	return nil
}

// seedKinds names the kinds the user library should be seeded for: those the ladder,
// resolved without any seeding, would answer from the user config dir or from nowhere.
// A flag, a library beside the executable or a clone keeps its kind unseeded.
func seedKinds(lib *Library) []string {
	var kinds []string
	for _, k := range []struct{ kind, source string }{
		{libAppsSubdir, lib.AppsSource},
		{libThemesSubdir, lib.ThemesSource},
	} {
		if k.source == "the user config dir" || k.source == "none found" {
			kinds = append(kinds, k.kind)
		}
	}
	return kinds
}

// The starter set (plan §72): the three apps the automatic install arm sends a new orb, in
// the order it sends them. It is a fixed table, not the library: a join must never push an
// operator's experiments onto an owner's board, and the set is exactly what a shelf rebake
// puts on a display unit's card, so the two paths clothe a new orb the same way.
//
// Wears is the file the set designates for the app to wear, by shelf file stem. The
// designation is load-bearing, not decorative: a second .orbtheme for a starter app sorts
// before the designated one by file name (clock-phase.orbtheme before skeleton.orbtheme),
// and an app that wore whichever file sorted first would wear a face the shelf's own bake
// does not advertise. appTheme reads this table for its two starter slugs.
//
// TestStarterWearsMatchRebakeDefaults pins the table against tools/rebake_shelf.py's
// DEFAULTS, so a theme rotation lands on both paths in one edit or fails a test.
type starterApp struct {
	slug  string
	wears string
}

var starterApps = []starterApp{
	{"clock", "skeleton"},
	{"news", "news-scope"},
	{"flights", "flights-scope"},
}

// starterWears is the file stem a starter app is designated to wear, "" for a slug the set
// does not name.
func starterWears(slug string) string {
	for _, a := range starterApps {
		if a.slug == slug {
			return a.wears
		}
	}
	return ""
}
