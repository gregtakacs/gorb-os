package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"io/fs"
	"log"
	"maps"
	"net/http"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"slices"
	"sort"
	"strconv"
	"strings"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// The hub's app and theme library (S6, plan §1).
//
// S5 made the first-party containers disk artifacts an operator copies by hand. S6
// replaces that hand step: the hub reads two directories at startup and serves what is
// in them over the device's own upload doors, so "what this hub would put on a card" is
// a question with one answer instead of a build-time embedding.
//
// The directory IS the library. There is no registry, no manifest of manifests, and no
// restart needed to pick up a file an operator dropped in — the listing is read per
// request, because the one thing a curated index would add is the chance of it being
// wrong about a file that is plainly present.
//
// The invariant this file exists to hold is the one //go:embed broke: the hub refuses a
// container it cannot parse, and it NAMES the refusal. A library directory is full of
// files somebody else authored, and a pane that quietly omitted the one that will not
// load is a pane that lies about what the hub can seed.

// libAppsSubdir / libThemesSubdir name the two kinds inside every candidate root. Kept
// apart rather than one directory with a mixed listing because the two upload doors take
// different bodies, different caps and different reboot behaviour, and a listing that
// conflated them would push the difference down into every caller.
const (
	libAppsSubdir   = "apps"
	libThemesSubdir = "themes"
)

// Library is the resolved pair of directories plus what the resolver was told. It is
// resolved once at startup and never mutated: a hub that re-resolved mid-session could
// seed from a directory other than the one /api/status named at launch, and an operator
// reading the header would be reading a stale answer about a live thing.
type Library struct {
	AppsDir   string
	ThemesDir string

	// AppsSource / ThemesSource name WHICH rung won, in the words the status line and
	// the Library pane both print. Two hubs resolving the same filename to different
	// bytes is the failure this field exists to make visible rather than merely
	// expensive to diagnose.
	AppsSource   string
	ThemesSource string

	// Builtin is the layer compiled into this binary (main.go sets it to shippedLib): the
	// apps/shipped shelf the hub carries with it, read as an fs.FS laid out as apps/ and
	// themes/. nil means no built-in layer, which is how every hand-built Library in the
	// suite reads, and what a hub running with the layer disabled behaves as.
	//
	// It is a SECOND rung, never a replacement for the first: the directory stays the
	// library, and a file an operator drops in remains what the hub installs. What the
	// layer adds is that the closed apps (apps/vendored.json's rows) are never written to
	// the directory at all, and that every app the hub ships is listed whatever the
	// directory holds (docs/specs/vendored-shelf-design.md §11).
	Builtin fs.FS
}

// builtinCarries reports whether the built-in layer holds apps/<slug>.orbapp, and is the
// one question that makes a slug "shipped": an operator's own app never comes from here,
// and never carries the shipped flag.
func (l *Library) builtinCarries(slug string) bool {
	if l == nil || l.Builtin == nil || !orbnet.AppStemOK(slug) {
		return false
	}
	fi, err := fs.Stat(l.Builtin, path.Join(libAppsSubdir, slug+".orbapp"))
	return err == nil && !fi.IsDir()
}

// closedSet is the built-in layer's closed set (seed.go's closedSlugs).
func (l *Library) closedSet() map[string]bool {
	if l == nil || l.Builtin == nil {
		return map[string]bool{}
	}
	return closedSlugs(l.Builtin)
}

// builtinApp reads the built-in layer's copy of a slug; ok is false when the layer carries
// no such file, which is the same as the slug not being shipped.
func (l *Library) builtinApp(slug string) ([]byte, bool) {
	if !l.builtinCarries(slug) {
		return nil, false
	}
	b, err := fs.ReadFile(l.Builtin, path.Join(libAppsSubdir, slug+".orbapp"))
	if err != nil {
		return nil, false
	}
	return b, true
}

// appSource answers where a slug's bytes come from, which is the one decision the listing,
// an install and the editor all share. It returns the body, which layer it came from, and
// whether the DIRECTORY holds a copy at all; (nil, false, false, nil) means the hub has no
// such app.
//
// The directory copy wins when it is there, and the built-in copy answers only over it or
// instead of it: for a slug the layer carries, when the directory has no copy, or when both
// parse and the built-in version is strictly higher (orbnet.AppVersionCompare). A pair that
// cannot be compared is the owner's directory copy: the hub never replaces on a guess, the
// way the seed already refuses to. An operator's app, which the layer does not carry, is
// the directory's alone.
//
// The same rule for both kinds of shipped slug is what makes a closed app and an open one
// behave alike on the shelf; the difference between them is that a closed app is never
// written to the directory (seed.go) and never handed to a caller as a file (Container).
func (l *Library) appSource(slug string) (body []byte, builtin, fromDir bool, err error) {
	if l == nil || slug == "" {
		return nil, false, false, nil
	}
	var have []byte
	if l.AppsDir != "" {
		have, err = os.ReadFile(filepath.Join(l.AppsDir, slug+".orbapp"))
		switch {
		case err == nil:
			fromDir = true
		case os.IsNotExist(err):
			err = nil
		default:
			return nil, false, false, err
		}
	}
	built, ok := l.builtinApp(slug)
	if !ok {
		return have, false, fromDir, nil
	}
	if !fromDir {
		return built, true, false, nil
	}
	bc, berr := orbnet.ParseApp(built)
	hc, herr := orbnet.ParseApp(have)
	if berr != nil || herr != nil {
		return have, false, true, nil
	}
	if c, ok := orbnet.AppVersionCompare(bc.Version, hc.Version); ok && c > 0 {
		return built, true, false, nil
	}
	return have, false, true, nil
}

// appBytes is appSource's answer for a caller that only wants the bytes: the directory
// copy when there is one to use, the built-in copy when that is the newer shelf, and nil
// with no error when the hub carries no such app anywhere.
//
// No HTTP route serves these bytes raw. The hub's one raw-container door, GET
// /api/v1/apps/containers, reads AppsDir alone, which is where a closed app never appears
// (TestNoRouteServesAClosedContainer). These bytes are for the hub's own callers: an
// install's upload, an update push, an editor's bake.
func (l *Library) appBytes(slug string) (body []byte, builtin bool, err error) {
	body, builtin, _, err = l.appSource(slug)
	return body, builtin, err
}

// listApps fills out.Apps with every app this hub can install: what the resolved directory
// holds, plus the built-in containers of the apps that ship inside the hub and are never
// written to a disk. The rows merge by slug, the directory copy describes its own row, and
// the list comes back sorted because the Apps face draws it in the order it arrives.
//
// A row of a slug the built-in layer carries is marked shipped whether its bytes are a
// seeded file or memory, and that is the whole reason the merge exists: the face decides
// whether a row offers Remove from what the hub ships, not from whether a file happens to
// be there this second.
func (l *Library) listApps(out *LibraryPayload) {
	if l == nil || out == nil {
		return
	}
	if l.AppsDir != "" {
		listAppLibrary(l.AppsDir, out)
	}
	shipped := l.builtInApps()
	if len(shipped) == 0 {
		return
	}
	present := map[string]bool{}
	for i := range out.Apps {
		out.Apps[i].Shipped = shipped[out.Apps[i].Slug]
		present[out.Apps[i].Slug] = true
	}
	var added []LibraryFile
	for _, slug := range slices.Sorted(maps.Keys(shipped)) {
		if present[slug] {
			continue
		}
		body, ok := l.builtinApp(slug)
		if !ok {
			continue
		}
		c, err := orbnet.ParseApp(body)
		if err != nil {
			// The hub's own memory holds a container that will not parse. That is a build
			// fault and not a library refusal, so the row is left off and the log names the
			// file to rebuild rather than the card naming a file an operator cannot fix.
			log.Printf("library: the built-in %s.orbapp does not parse (%v), so its row is left off the list", slug, err)
			continue
		}
		added = append(added, LibraryFile{
			File: slug + ".orbapp", Slug: c.Slug, Title: c.Title, Version: c.Version,
			Caps: c.CapNames(), Themes: c.HasThemes(), HasEditor: c.HasEditor(),
			Bytes: len(body), OSMin: appOSMin(body), BuiltIn: true, Shipped: true,
		})
	}
	out.Apps = append(out.Apps, added...)
	sort.Slice(out.Apps, func(i, j int) bool { return out.Apps[i].Slug < out.Apps[j].Slug })
}

// builtInApps is the slugs the built-in layer carries as apps/ files, which is the one
// question that makes a row shipped. The layer is a directory of containers and the manifest
// that names which of them are closed, so this asks the directory: an app the layer holds and
// the manifest leaves open is still shipped, and a manifest row whose container the layer does
// not hold is nobody's row.
func (l *Library) builtInApps() map[string]bool {
	out := map[string]bool{}
	if l == nil || l.Builtin == nil {
		return out
	}
	es, err := fs.ReadDir(l.Builtin, libAppsSubdir)
	if err != nil {
		return out
	}
	for _, e := range es {
		if e.IsDir() || !strings.EqualFold(path.Ext(e.Name()), ".orbapp") {
			continue
		}
		if slug := strings.TrimSuffix(e.Name(), path.Ext(e.Name())); orbnet.AppStemOK(slug) {
			out[slug] = true
		}
	}
	return out
}

// libCandidate is one rung of the ladder: a directory to try, and the words that say
// where it came from.
type libCandidate struct {
	dir  string
	from string
}

// libLadder builds the rungs for one kind, in the order the plan fixed. First hit wins,
// and a rung that exists but is empty WINS — an operator who created apps/ and left it
// empty means "nothing here", and falling through to the clone's copy would seed files
// they just watched themselves decline.
//
// libFlag names the library ROOT; the two kinds sit inside it. One flag therefore points
// at both kinds, so a curator with one library on a NAS names it once, and the
// kind-specific split the plan allowed stays available through a per-kind flag that wins
// when it is set.
//
// exeDir is the directory of the running binary, which is what makes the shipped layout
// (apps/ beside orb-manager.exe) work with no flag at all.
//
// The plan's ladder also had the executable's PARENT directory. It is not here, and the
// reason is the rung's own reach: an exe-dir rung can only ever point at a directory
// someone installed beside the binary, while a parent-of-exe-dir rung on a double-clicked
// release build reaches into $HOME and lets $HOME/apps outrank the library the hub's own
// import button writes to. The dev case that rung existed for — running a build out of
// bin/ — is already covered by the clone rung, because detectRepoDir() walks up from both
// the cwd and the executable to find the checkout. A rung that can only be reached by
// accident is not a resolution order, it is a bug with a path in it.
func libLadder(kind, flagVal, kindFlag, exeDir, userCfg, repoDir string) []libCandidate {
	var out []libCandidate
	add := func(dir, from string) {
		if dir != "" {
			out = append(out, libCandidate{dir: dir, from: from})
		}
	}
	add(kindFlag, "its own flag")
	if flagVal != "" {
		add(filepath.Join(flagVal, kind), "-library flag")
	}
	if exeDir != "" {
		add(filepath.Join(exeDir, kind), "beside the executable")
	}
	if userCfg != "" {
		// Where a browser import files a new app, so the import and the auto-seed can
		// never disagree about where an app the operator kept lives.
		add(filepath.Join(userCfg, "orb-manager", kind), "the user config dir")
	}
	if repoDir != "" {
		add(filepath.Join(repoDir, "tools", "orb-manager", kind), "the clone")
	}
	return out
}

// resolveLibrary walks both ladders and returns the first existing directory for each
// kind. A kind with no candidate that exists resolves to "" and reports "none found" —
// not an error, because a hub installed from a release zip has no clone, and a hub whose
// -library volume is unmounted today still has to boot and serve everything else it can.
func resolveLibrary(libFlag, appsFlag, themesFlag, exeDir, userCfg, repoDir string) *Library {
	lib := &Library{}
	lib.AppsDir, lib.AppsSource = pickLibDir(
		libLadder(libAppsSubdir, libFlag, appsFlag, exeDir, userCfg, repoDir))
	lib.ThemesDir, lib.ThemesSource = pickLibDir(
		libLadder(libThemesSubdir, libFlag, themesFlag, exeDir, userCfg, repoDir))
	return lib
}

func pickLibDir(rungs []libCandidate) (string, string) {
	for _, r := range rungs {
		if st, err := os.Stat(r.dir); err == nil && st.IsDir() {
			return r.dir, r.from
		}
	}
	return "", "none found"
}

// LibraryFile is one parsed library entry. The fields are the ones a listing needs to
// draw a row and to decide whether pressing its button is worth a round trip — which is
// why caps and the editor's presence are here rather than left to a re-parse.
type LibraryFile struct {
	File      string   `json:"file"`
	Slug      string   `json:"slug"`
	Title     string   `json:"title"`
	Version   string   `json:"version,omitempty"`
	Caps      []string `json:"caps,omitempty"`
	Themes    bool     `json:"themes"`
	HasEditor bool     `json:"has_editor"`
	Bytes     int      `json:"bytes"`
	// Design is a theme file's app design size (D43 P7): non-zero offers Edit on its row.
	Design uint32 `json:"design,omitempty"`
	// App names the app a THEME themes, read out of the container's own section index.
	// FORMAT 3 files carry exactly one section, so this is a fact the file states rather
	// than an opinion the hub formed. It is what lets the Library row and the Themes face
	// say "Clock themes" instead of presenting an owner-written name and hoping the
	// operator remembers which app it belongs to. Empty on an app row, where Slug already
	// is the app.
	App string `json:"app,omitempty"`
	// OSMin is the oldest OS release the app runs on, from the stamp in its editor region
	// (app.json's os_min); empty when the app names none.
	OSMin string `json:"os_min,omitempty"`
	// BuiltIn is true of an app the hub carries in its own memory rather than as a file the
	// seed wrote: a closed app's only row. The Apps face draws no Remove button for one.
	BuiltIn bool `json:"builtin,omitempty"`
	// Shipped is true of an app that ships with this hub, whether its bytes are a seeded file
	// or the built-in container. The Apps face draws no Remove button for either, because
	// uninstalling a shipped app from the library takes it off every orb and leaves nothing to
	// install back. A theme never carries it: themes are an owner's files, removable as ever.
	Shipped bool `json:"shipped,omitempty"`
	// SA1 step 3: a THEME row's provenance (`origin`, read from the `.orbtheme.origin.json`
	// sidecar a site import wrote) is gone with the import that wrote it — as app provenance
	// went in step 2. A library carried forward from an older hub may still hold those sidecar
	// files; nothing reads them, and a theme's own replace or delete takes one with it.
}

var osMinRe = regexp.MustCompile(`"os_min":\s*"(v\d{1,2}\.\d{1,2}\.\d{1,2})"`)

// appOSMin reads os_min out of an app container's editor region stamp (orb-app.js, which
// the SDK writes); "" when the app has no editor, no stamp, or names no floor.
func appOSMin(body []byte) string {
	region, err := orbnet.AppEditorRegion(body)
	if err != nil || len(region) == 0 {
		return ""
	}
	zr, err := zip.NewReader(bytes.NewReader(region), int64(len(region)))
	if err != nil {
		return ""
	}
	for _, f := range zr.File {
		if f.Name != "orb-app.js" {
			continue
		}
		rc, err := f.Open()
		if err != nil {
			return ""
		}
		b, _ := io.ReadAll(io.LimitReader(rc, 4096))
		rc.Close()
		if m := osMinRe.FindSubmatch(b); m != nil {
			return string(m[1])
		}
	}
	return ""
}

// stampRe is the SDK's whole stamp, orb-app.js: one statement, one JSON object, one newline
// (apps/sdk/orbsdk.py stamp_text; tools/vendored_apps.py reads it with the same pattern).
var stampRe = regexp.MustCompile(`(?s)^window\.__ORB_APP = (\{.*\});\n$`)

// blurbMaxBytes bounds what appBlurb hands on: the site keeps at most 280 characters, and no
// character is more than 4 bytes of UTF-8, so a longer string is not a blurb anyone will show.
const blurbMaxBytes = 280 * 4

// appBlurb reads app.json's blurb (v1.9.5) out of an app container's editor region stamp, the
// way appOSMin reads os_min; "" when the app has no region, no stamp, a stamp that is not the
// SDK's JSON, or a blurb that is not a string of a plausible size. It is reported, not trusted:
// the site cleans it again before a page shows it (orb-os-net src/lib/app-blurb.ts).
func appBlurb(body []byte) string {
	region, err := orbnet.AppEditorRegion(body)
	if err != nil || len(region) == 0 {
		return ""
	}
	zr, err := zip.NewReader(bytes.NewReader(region), int64(len(region)))
	if err != nil {
		return ""
	}
	for _, f := range zr.File {
		if f.Name != "orb-app.js" {
			continue
		}
		rc, err := f.Open()
		if err != nil {
			return ""
		}
		b, _ := io.ReadAll(io.LimitReader(rc, 16384))
		rc.Close()
		return stampBlurb(b)
	}
	return ""
}

// iconMember is the region member the SDK writes app.json's icon PNG into (apps/sdk/orbsdk.py
// ICON_MEMBER), and iconMaxBytes the SDK's own cap on it (ICON_PNG_MAX).
const (
	iconMember   = "orb-app-icon.png"
	iconMaxBytes = 64 * 1024
)

// pngMagic is the eight bytes every PNG starts with.
var pngMagic = []byte{0x89, 'P', 'N', 'G', '\r', '\n', 0x1a, '\n'}

// appIcon reads the app's icon PNG out of its editor region (v1.9.5); nil when the app has no
// region, carries no icon member, or carries one that is empty, over the cap or not a PNG by
// its magic. The site checks it again (dimensions included) before it stores or serves it.
func appIcon(body []byte) []byte {
	region, err := orbnet.AppEditorRegion(body)
	if err != nil || len(region) == 0 {
		return nil
	}
	zr, err := zip.NewReader(bytes.NewReader(region), int64(len(region)))
	if err != nil {
		return nil
	}
	for _, f := range zr.File {
		if f.Name != iconMember {
			continue
		}
		if f.UncompressedSize64 == 0 || f.UncompressedSize64 > iconMaxBytes {
			return nil
		}
		rc, err := f.Open()
		if err != nil {
			return nil
		}
		b, rerr := io.ReadAll(io.LimitReader(rc, iconMaxBytes+1))
		rc.Close()
		if rerr != nil || len(b) == 0 || len(b) > iconMaxBytes || !bytes.HasPrefix(b, pngMagic) {
			return nil
		}
		return b
	}
	return nil
}

// appHasPage reports whether the app's region holds a page (page/index.html), the member the orb
// itself serves a page from (main/page/orb_page.c).
func appHasPage(body []byte) bool {
	region, err := orbnet.AppEditorRegion(body)
	if err != nil || len(region) == 0 {
		return false
	}
	zr, err := zip.NewReader(bytes.NewReader(region), int64(len(region)))
	if err != nil {
		return false
	}
	for _, f := range zr.File {
		if f.Name == "page/index.html" {
			return true
		}
	}
	return false
}

// stampBlurb is appBlurb's reading of one orb-app.js: the stamp's `blurb` when the file is the
// SDK's one statement and the member is a JSON string of a plausible size, else "".
func stampBlurb(b []byte) string {
	m := stampRe.FindSubmatch(b)
	if m == nil {
		return ""
	}
	var st struct {
		Blurb json.RawMessage `json:"blurb"`
	}
	if json.Unmarshal(m[1], &st) != nil || len(st.Blurb) == 0 {
		return ""
	}
	var text string
	if json.Unmarshal(st.Blurb, &text) != nil || len(text) > blurbMaxBytes {
		return ""
	}
	return text
}

// LibraryRefusal is a file in the library that will not load. It is a listing entry and
// not a log line, on the device's rule: a card refuses an app by SHOWING the reason, and
// a hub that hid an unparseable container would leave an operator staring at a directory
// that clearly contains a file.
type LibraryRefusal struct {
	File string `json:"file"`
	Why  string `json:"why"`
	// Code and Vars are Why's words when the hub said it (P1-11c): the Library card draws the
	// row from them (said(r, "why")); a refusal a container reader wrote is its Why alone
	Code string         `json:"code,omitempty"`
	Vars map[string]any `json:"vars,omitempty"`
}

// libRefused is a library row refused in the hub's words.
func libRefused(file string, r *hubRefusal) LibraryRefusal {
	return LibraryRefusal{File: file, Why: r.Error(), Code: r.Code, Vars: r.Vars}
}

// LibraryPayload is GET /api/library's data: both listings, both resolved dirs, and the
// refusals from either side in one list.
type LibraryPayload struct {
	AppsDir      string           `json:"appsDir"`
	ThemesDir    string           `json:"themesDir"`
	AppsSource   string           `json:"appsSource"`
	ThemesSource string           `json:"themesSource"`
	Apps         []LibraryFile    `json:"apps"`
	Themes       []LibraryFile    `json:"themes"`
	Refused      []LibraryRefusal `json:"refused"`
	// SA1 step 3: the payload's `site` field said the door onto the design site was open on
	// this hub. There is no door, so there is nothing to say, and the page has no face that
	// reads it.
	// #21: where the hub really writes (the resolved directory, or the user config dir when
	// that one is read-only), and startup's own two lines about the resolution
	// (LibStatusLines), so the Themes and Apps tabs say what the log says.
	WritableAppsDir   string   `json:"writableAppsDir"`
	WritableThemesDir string   `json:"writableThemesDir"`
	Status            []string `json:"status"`
}

// h_library answers GET /api/library. Read-only, and it re-reads the directory every
// time: replacing a file by hand is the supported way to change what the hub can seed,
// and a hub that needed a restart to notice would be a hub with a hidden registry.
func (s *Server) h_library(r *http.Request) (any, error) {
	s.pmu.Lock()
	lib := s.lib
	s.pmu.Unlock()
	if lib == nil {
		lib = &Library{}
	}
	out := &LibraryPayload{AppsDir: lib.AppsDir, ThemesDir: lib.ThemesDir,
		AppsSource: lib.AppsSource, ThemesSource: lib.ThemesSource,
		Apps: []LibraryFile{}, Themes: []LibraryFile{}, Refused: []LibraryRefusal{},
		WritableAppsDir: lib.writableAppsDir(), WritableThemesDir: lib.writableThemesDir(),
		Status: lib.LibStatusLines()}
	lib.listApps(out)
	if lib.ThemesDir != "" {
		listThemeLibrary(lib.ThemesDir, out)
	}
	return out, nil
}

// listAppLibrary parses every .orbapp in dir into out, appending what loads and
// recording what does not. A directory that cannot be read is reported as one refusal
// named for the directory, because a permission problem on the whole library is not a
// property of any one file in it.
func listAppLibrary(dir string, out *LibraryPayload) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		out.Refused = append(out.Refused, libRefused(dir,
			refuse("hub.refuse.library-dir-unreadable", "err", err.Error())))
		return
	}
	var found []LibraryFile
	for _, e := range entries {
		if e.IsDir() || !strings.EqualFold(filepath.Ext(e.Name()), ".orbapp") {
			continue
		}
		body, err := os.ReadFile(filepath.Join(dir, e.Name()))
		if err != nil {
			out.Refused = append(out.Refused, libRefused(e.Name(),
				refuse("hub.refuse.library-file-unreadable", "err", err.Error())))
			continue
		}
		c, err := orbnet.ParseApp(body)
		if err != nil {
			// Trimmed to the sentence the reader wrote, minus the package prefix an
			// operator has no use for.
			out.Refused = append(out.Refused, LibraryRefusal{File: e.Name(),
				Why: strings.TrimPrefix(err.Error(), "orbnet: ")})
			continue
		}
		// The header's slug has to match the filename, the way the dial's own scan
		// insists. A file named clock.orbapp whose header names itself anders is the
		// library lying about its own contents, and the honest answer is a refusal
		// naming both, not a listing that quietly picked one.
		if stem := strings.TrimSuffix(e.Name(), filepath.Ext(e.Name())); stem != c.Slug {
			out.Refused = append(out.Refused, libRefused(e.Name(),
				refuse("hub.refuse.library-file-names-another", "stem", stem, "slug", strconv.Quote(c.Slug))))
			continue
		}
		row := LibraryFile{File: e.Name(), Slug: c.Slug, Title: c.Title,
			Version: c.Version, Caps: c.CapNames(), Themes: c.HasThemes(),
			HasEditor: c.HasEditor(), Bytes: len(body), OSMin: appOSMin(body)}
		// SA1 step 2: an app row never carries an `origin`. The `.orbapp.origin.json` a
		// site-sourced shelf copy used to wear is a legacy file now — no longer read into the
		// listing and no longer written by any door. A stray one beside a .orbapp is already no
		// row and no refusal, since the loop above admits only files whose extension is .orbapp.
		found = append(found, row)
	}
	sort.Slice(found, func(i, j int) bool { return found[i].Slug < found[j].Slug })
	out.Apps = append(out.Apps, found...)
}

// listThemeLibrary is the theme side. The container's own embedded name is the identity
// here — a .orbtheme carries its slug inside, so the filename is decoration and is
// listed but never compared, which is the device's rule for this kind and not an
// oversight. A file the door would refuse is reported by ContainerName, the door's own
// verdict, rather than by this listing's opinion of it.
func listThemeLibrary(dir string, out *LibraryPayload) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		out.Refused = append(out.Refused, libRefused(dir,
			refuse("hub.refuse.library-dir-unreadable", "err", err.Error())))
		return
	}
	var found []LibraryFile
	for _, e := range entries {
		if e.IsDir() || !strings.EqualFold(filepath.Ext(e.Name()), ".orbtheme") {
			continue
		}
		body, err := os.ReadFile(filepath.Join(dir, e.Name()))
		if err != nil {
			out.Refused = append(out.Refused, libRefused(e.Name(),
				refuse("hub.refuse.library-file-unreadable", "err", err.Error())))
			continue
		}
		c, err := orbnet.ContainerName(body)
		if err != nil {
			out.Refused = append(out.Refused, LibraryRefusal{File: e.Name(),
				Why: strings.TrimPrefix(err.Error(), "orbnet: ")})
			continue
		}
		// The section slug is the app this theme themes: FORMAT 3 files carry exactly one,
		// which is the same fact the device keys the card stem by. Read off the container
		// rather than the filename, because the filename is decoration here and the header
		// is the identity — the rule this listing already follows for the name.
		app := ""
		if len(c.Sections) > 0 {
			app = c.Sections[0]
		}
		row := LibraryFile{File: e.Name(), Slug: c.ID, Title: c.Name,
			Bytes: len(body), App: app, Design: c.DesignSize}
		// SA1 step 3: no provenance key on a theme row. A `.orbtheme.origin.json` beside a file
		// on the shelf is a legacy file the hub never reads, and the listing never treats it as
		// a row or a refusal either.
		found = append(found, row)
	}
	sort.Slice(found, func(i, j int) bool { return found[i].Slug < found[j].Slug })
	out.Themes = append(out.Themes, found...)
}

// diskContainer is Container's answer for the one door that must not have the built-in
// layer: the device route that answers a caller with a container's raw bytes. A closed app
// ships as one flattened blob inside this binary, and the reason it is not written to disk
// is that the disk copy would be a copy anyone with a card could read; a route that served
// what memory holds would put that file back where the ruling took it from (§11.4). It
// answers the directory alone, so the closed app it never holds is the "no copy" it has
// always answered, and the Themes face reads that as "cannot compare".
func (l *Library) diskContainer(slug string) ([]byte, error) {
	if l == nil || l.AppsDir == "" || !orbnet.AppStemOK(slug) {
		return nil, nil
	}
	body, err := os.ReadFile(filepath.Join(l.AppsDir, slug+".orbapp"))
	if os.IsNotExist(err) {
		return nil, nil
	}
	return body, err
}

// Container reads one app's container bytes: the directory's file when the hub can use it,
// otherwise the compiled-in container of an app that ships inside the hub, and (nil, nil)
// for an app this hub does not carry at all: no copy, and no opinion about why.
//
// The Themes face's drift check calls this through the client's Containers hook, and the nil
// answer is what makes that face say "cannot compare" rather than invent an "up to date".
// This is what starterContainerFor was, with the hard-coded two-name table deleted: the
// library's contents are the directory's, so a first-party app an operator added is as
// comparable as the shipped pair.
//
// It is the door an install, an update push or an editor bake walks, and it is what lets a
// closed app install at all: its bytes never reach a disk, so the hub's own memory is where
// they come from. No route answers what this returns raw (§11.4); a caller that wants bytes
// out to a browser must want them as a container it will parse first.
func (l *Library) Container(slug string) ([]byte, error) {
	body, _, err := l.appBytes(slug)
	return body, err
}

// ContainerStamp names one app's container as the hub holds it now, and the editor memo keys
// a library-served region on it: the built-in container's content hash for an app the hub
// carries in its own memory, since a file the binary holds has no modification time and its
// bytes cannot change underneath a running hub; the disk copy's size and modification time
// otherwise; "" when there is no such app. A rebuilt .orbapp is therefore served the moment
// it lands rather than after the memo's ten minutes (a bench rebuilding the clock's editor
// kept getting the old one, 2026-11-08).
//
// A stat where a stat will do, because the memo asks on every asset the editor page loads:
// only an app whose bytes really come from memory pays for reading them.
func (l *Library) ContainerStamp(slug string) string {
	if l == nil || !orbnet.AppStemOK(slug) {
		return ""
	}
	if l.builtinCarries(slug) && (l.closedSet()[slug] || !l.diskHas(slug)) {
		body, ok := l.builtinApp(slug)
		if !ok {
			return ""
		}
		return builtinStamp(body)
	}
	if l.AppsDir == "" {
		return ""
	}
	fi, err := os.Stat(filepath.Join(l.AppsDir, slug+".orbapp"))
	if err != nil {
		return ""
	}
	return strconv.FormatInt(fi.Size(), 10) + "@" + strconv.FormatInt(fi.ModTime().UnixNano(), 10)
}

// diskHas reports whether the resolved app library holds this slug's file, without reading
// it. The listing, the stamp and the drop rule all ask, and each asks for a different reason.
func (l *Library) diskHas(slug string) bool {
	if l == nil || l.AppsDir == "" || !orbnet.AppStemOK(slug) {
		return false
	}
	_, err := os.Stat(filepath.Join(l.AppsDir, slug+".orbapp"))
	return err == nil
}

// builtinStamp is a built-in container's stamp: its content hash, the form a memory file can
// answer and the form that cannot lie about a rebuild the binary already contains.
func builtinStamp(body []byte) string {
	sum := sha256.Sum256(body)
	return "builtin@" + hex.EncodeToString(sum[:])[:12]
}

// Import (S6, plan §4): the browser file door, on the hub side.
//
// The drop zone already installs a picked container by POSTing it to the device. What it
// could not do was KEEP one — the bytes went through the hub and out again, so a first
// party app an operator downloaded onto a laptop was never in the set the next bare board
// gets seeded from, and the Themes face had no copy to compare it against. keep=1 files
// the bytes; install=1 sends them on to the orb in the same press.
//
// ParseApp runs before anything moves, and a local refusal costs no dial: the hub refuses
// a container it cannot read rather than forwarding a thing it has no opinion about, which
// is the rule //go:embed let it skip for a year.

// h_appsImport answers POST /api/apps/import?ip=&install=1&keep=1. The body is the raw
// .orbapp, the same raw-body shape the device's own door takes and for the same reason: a
// multipart parse here would re-encode bytes the door downstream wants untouched.
// h_libraryRm answers POST /api/library/rm?kind=app|theme&name=<slug|file>. It is the
// only door that deletes a hub-side library file, and it deletes exactly that: the dial
// is not dialed, no row is uninstalled, and no card file is touched. The Apps face owns
// the ordering when an operator asks for the whole erase.
func (s *Server) h_libraryRm(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, hubSay("hub.http.post-only"), http.StatusMethodNotAllowed)
		return
	}
	q := r.URL.Query()
	kind, name := q.Get("kind"), strings.TrimSpace(q.Get("name"))
	// SA1 step 2: a removed library theme no longer clears an orb-theme ledger entry (the
	// orb-only adoption machinery is gone). The door deletes exactly the file it always
	// deleted; its answer is unchanged.
	dest, err := s.library().Drop(kind, name)
	if err != nil {
		s.jsonErrOf(w, err)
		return
	}
	s.jsonOK(w, map[string]any{"removed": dest})
}

func (s *Server) h_appsImport(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, hubSay("hub.http.post-only"), http.StatusMethodNotAllowed)
		return
	}
	ip := strings.TrimSpace(r.URL.Query().Get("ip"))
	install := r.URL.Query().Get("install") == "1"
	keep := r.URL.Query().Get("keep") == "1"
	body, err := io.ReadAll(io.LimitReader(r.Body, int64(appUploadMax)+1))
	if err != nil {
		s.jsonErrOf(w, refuse("hub.refuse.upload-did-not-arrive", "err", err.Error()))
		return
	}
	if len(body) == 0 {
		s.jsonErrOf(w, refuse("hub.refuse.no-container-in-the-body"))
		return
	}
	if len(body) > appUploadMax {
		s.jsonErrOf(w, refuse("hub.refuse.app-over-the-device-door"))
		return
	}
	// Parsed locally, first, whatever the caller asked for next. The slug the rest of the
	// run uses comes out of the header rather than out of a filename, which is the device's
	// rule and is why a rename on the way cannot smuggle one container in as another.
	c, perr := orbnet.ParseApp(body)
	if perr != nil {
		s.jsonErrOf(w, refuse("hub.refuse.hub-will-not-forward-it", "why", strings.TrimPrefix(perr.Error(), "orbnet: ")))
		return
	}
	out := map[string]any{"slug": c.Slug, "title": c.Title, "version": c.Version,
		"kept": "", "keep_refused": "", "installed": false}
	var kerr error // the keep's refusal, said again if nothing else landed

	// Keep first, and a failed keep is reported rather than swallowed: a press that asked
	// to keep and silently did not would leave the operator believing a library that is not
	// there. The device's own overwrite rule applies — refuse, and name the path a hand
	// could move instead.
	if keep {
		// A re-import of a slug the library already holds replaces it when the press says
		// replace. That is how a newer build of an app reaches a hub now that the import no
		// longer installs, and the answer names what happened rather than leaving the
		// operator to wonder whether the shelf holds the old bytes or the new.
		_, existed := os.Stat(filepath.Join(s.library().writableAppsDir(), c.Slug+".orbapp"))
		dest, err := s.library().KeepOver(c.Slug, body, r.URL.Query().Get("replace") == "1")
		if kerr = err; kerr != nil {
			out["keep_refused"] = kerr.Error()
		} else {
			out["kept"] = dest
			out["overwrote"] = existed == nil
			// K9: the hub serves its library's editor, so a new copy retires every
			// remembered region rather than leaving the old editor up for ten minutes
			editorInvalidate()
			// SA1 step 2: these bytes came off a disk in the owner's hand, so a legacy
			// `.orbapp.origin.json` a site-sourced copy once wore beside this slug would now
			// describe bytes the site did not send, and it comes down. Having none to remove is
			// the usual case for a hand copy.
			if err := removeLegacySidecar(dest); err != nil {
				log.Printf("orb-manager: import kept %s but left a legacy provenance file standing beside it: %v", dest, err)
				out["origin_refused"] = err.Error()
			}
		}
	}
	if install {
		if ip == "" {
			s.jsonErrOf(w, refuse("hub.refuse.install-needs-an-ip"))
			return
		}
		if _, ok := s.checkedTarget(w, ip, "", false); !ok {
			return
		}
		release, rerr := s.holdDevicePort(r.Context(), ip, deviceTimeout)
		if rerr != nil {
			s.jsonErrOf(w, rerr)
			return
		}
		defer release()
		// The bulk client, for the reason installOneApp states at its own call site: this
		// POST is answered only after the device has written the whole container to the card,
		// and the management client's 8 seconds is not a budget for that.
		sent := 0
		res, uerr := s.ota.AppUploadProgress(ip, body, true, func(n int64) { sent = int(n) })
		if uerr != nil {
			if out["kept"] == "" {
				s.jsonErrOf(w, refuse("hub.refuse.writing-app-to-the-card", "app", c.Slug, "why", sayable(plainDeviceErr(uerr, sent))))
				return
			}
			// The file is in the library; the dial failed. That is a half-done press and it
			// says so — the bytes are safe, the board is not.
			out["install_refused"] = plainDeviceErr(uerr, 0).Error()
		} else {
			out["installed"] = true
			out["rescan"] = res
		}
	}
	if out["kept"] == "" && out["keep_refused"] != "" && !out["installed"].(bool) {
		s.jsonErrOf(w, refuse("hub.refuse.the-hub-kept-nothing", "why", sayable(kerr)))
		return
	}
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(map[string]any{"ok": true, "data": out})
}

// appUploadMax is the ceiling the import takes, and it is not invented here: a file bigger
// than the device's own door accepts is refused on this side, where the answer is one
// sentence, instead of after a dial and a partial write.
const appUploadMax = 8 << 20

// Keep files one container in the first WRITABLE library directory, creating that
// directory's apps/ tier if the library root exists without it. Refusing a duplicate is
// the answer to a missing flag, and the sentence names the path it would have used: a hub
// that overwrote a curated library because a dialog ticked a box destroyed work the
// operator did somewhere else.
func (l *Library) Keep(slug string, body []byte) (string, error) {
	return l.KeepOver(slug, body, false)
}

// KeepOver is Keep with the replace decision made explicit. The import needs it: with the
// face's install checkbox gone, importing a newer build of an app the library already holds
// IS how an upgrade arrives at the hub, and a flat "already in the library; move it aside by
// hand" would strand the common case on a manual step. The overwrite is still not silent —
// the caller says so by passing true, and the response reports it.
func (l *Library) KeepOver(slug string, body []byte, overwrite bool) (string, error) {
	if slug == "" {
		return "", refuse("hub.refuse.keep-no-slug")
	}
	root := l.writableAppsDir()
	if root == "" {
		return "", refuse("hub.refuse.keep-no-writable-dir", "dir", strconv.Quote(l.AppsDir))
	}
	dest := filepath.Join(root, slug+".orbapp")
	if _, err := os.Stat(dest); err == nil && !overwrite {
		return "", refuse("hub.refuse.keep-already-in-the-library", "file", dest)
	}
	if err := os.MkdirAll(root, 0o755); err != nil {
		return "", sayAs(err, "hub.refuse.keep-dir-not-created", "dir", root, "err", err.Error())
	}
	// Written beside the target and renamed, the store's own discipline: a half-written
	// container left as apps/slug.orbapp by a crash is a library entry that lists as a
	// refusal, and the next seed run has nothing good to send.
	tmp := dest + ".part"
	if err := os.WriteFile(tmp, body, 0o644); err != nil {
		return "", sayAs(err, "hub.refuse.keep-file-not-written", "err", err.Error())
	}
	if err := os.Rename(tmp, dest); err != nil {
		_ = os.Remove(tmp)
		return "", sayAs(err, "hub.refuse.keep-file-not-filed", "err", err.Error())
	}
	log.Printf("orb-manager: library kept %s (%d B)", dest, len(body))
	return dest, nil
}

// Drop deletes one library file. It is the mirror of Keep and takes the same care about
// the name: the caller passes a slug (apps) or a filename (themes), the hub rebuilds the
// path itself, and the result must sit directly inside a resolved library directory. A
// name that would walk out of one is refused rather than sanitised, because the route
// deletes real files and the only safe reading of a surprising argument is "no".
//
// Deleting here touches the LIBRARY and nothing else. It never dials a board and never
// uninstalls a row: an app on a dial is on the dial, and the face that says otherwise is
// the bug. The caller who wants both asks for both, in that order.
func (l *Library) Drop(kind, name string) (string, error) {
	var dir, suffix string
	switch kind {
	case "app":
		dir, suffix = l.writableAppsDir(), ".orbapp"
		if !orbnet.AppStemOK(name) {
			return "", refuse("hub.refuse.drop-not-an-app-name", "name", strconv.Quote(name))
		}
	case "theme":
		dir, suffix = l.writableThemesDir(), ".orbtheme"
		if !themeFileOK(name) {
			return "", refuse("hub.refuse.not-a-theme-filename", "name", strconv.Quote(name))
		}
	default:
		return "", refuse("hub.refuse.drop-kind", "kind", strconv.Quote(kind))
	}
	// An app that ships with this hub is in its library for good, and this refusal is the
	// second answer to a request the face cannot make (§11.5). It comes before the
	// writable-directory question below: a built-in app is not a file in a directory, so a
	// hub with no writable app dir still refuses to lose it rather than reporting a
	// directory problem it did not have. A theme is never shipped, so theming stays a
	// decision the owner makes about their own files.
	if kind == "app" && l.builtinCarries(name) {
		return "", refuse("hub.refuse.drop-shipped-app", "name", strconv.Quote(name))
	}
	if dir == "" {
		return "", refuse("hub.refuse.drop-no-writable-dir", "kind", kind, "apps", strconv.Quote(l.AppsDir), "themes", strconv.Quote(l.ThemesDir))
	}
	dest := filepath.Join(dir, name+suffix)
	if filepath.Dir(dest) != filepath.Clean(dir) {
		return "", refuse("hub.refuse.drop-outside-the-library", "name", strconv.Quote(name))
	}
	if err := os.Remove(dest); err != nil {
		if os.IsNotExist(err) {
			return "", refuse("hub.refuse.drop-not-in-the-library", "file", filepath.Base(dest), "dir", dir)
		}
		return "", sayAs(err, "hub.refuse.drop-not-deleted", "file", dest, "err", err.Error())
	}
	// SA1 step 3: a theme's provenance sidecar is no longer read, so a theme's delete no longer
	// has a record of its own to take with it. What it does take is a legacy
	// `.orbtheme.origin.json` an older hub's site import left beside the file — the same quiet
	// cleanup an app's delete has done since step 2, so a library carried forward from an older
	// hub leaves nothing standing beside nothing.
	if kind == "theme" {
		if err := removeLegacySidecar(dest); err != nil {
			return "", sayAs(err, "hub.refuse.drop-sidecar-with-theme", "file", dest+".origin.json", "err", err.Error())
		}
	}
	// SA1 step 2: an app's legacy `.orbapp.origin.json` belongs to the app and to nothing
	// else, so it goes when the app goes — and a hand-carried or bundled copy never wrote one,
	// so a missing sidecar is success here rather than a failure to report.
	if kind == "app" {
		if err := removeLegacySidecar(dest); err != nil {
			return "", sayAs(err, "hub.refuse.drop-sidecar-with-app", "file", dest+".origin.json", "err", err.Error())
		}
	}
	log.Printf("orb-manager: library dropped %s", dest)
	return dest, nil
}

// removeLegacySidecar deletes the `.origin.json` provenance file a site-sourced app or theme
// used to wear beside its file (SA1 step 2 removed the app's door, step 3 the theme's: nothing
// writes these any more). It is the one place that still clears one — on replace and on delete,
// of an app or of a shelf theme — so a library carried over from an older hub leaves no orphan
// file standing beside content that is no longer the site's, or beside nothing at all. Having no
// such file is the ordinary case for every entry a hub built from here on keeps, so "not exist"
// is success, not a failure to report.
func removeLegacySidecar(path string) error {
	if err := os.Remove(path + ".origin.json"); err != nil && !os.IsNotExist(err) {
		return err
	}
	return nil
}

// themeFileOK is the theme side of the same one-path-segment rule the app slug carries.
// A theme is identified by its embedded name, so a library theme is filed under whatever
// stem the operator chose; what is NOT negotiable is that it be one plain segment ending
// in the extension Drop itself appends.
//
// The character set is the device's own orb_sd_name_ok — 1..55 bytes of [A-Za-z0-9._-]
// with no leading dot — rather than a stricter hub invention. "skeleton", the shipped
// default's own stem, is a mixed-case-free plain name and a lowercase-only gate would
// have refused it while the firmware listed it happily.
func themeFileOK(s string) bool {
	if s == "" || len(s) > 55 || strings.ContainsAny(s, `/\`+"\x00") {
		return false
	}
	// The extension is Drop's to add, so a name arriving with one is a caller that misread
	// the argument, and joining it would ask for "x.orbtheme.orbtheme".
	if strings.HasPrefix(s, ".") || strings.EqualFold(filepath.Ext(s), ".orbtheme") {
		return false
	}
	for _, r := range s {
		if !(r >= 'a' && r <= 'z') && !(r >= 'A' && r <= 'Z') && !(r >= '0' && r <= '9') &&
			r != '-' && r != '_' && r != '.' {
			return false
		}
	}
	return true
}

// writableAppsDir picks where a Keep lands: the resolved apps dir when it is writable,
// otherwise the user-config rung, which is the directory the import creates and the one an
// operator can always write. A read-only resolved dir is not silently swapped for the
// clone's tree — that would file a personal app into a source checkout.
func (l *Library) writableAppsDir() string {
	if l.AppsDir != "" && dirWritable(l.AppsDir) {
		return l.AppsDir
	}
	if cfg, err := os.UserConfigDir(); err == nil && cfg != "" {
		return filepath.Join(cfg, "orb-manager", libAppsSubdir)
	}
	return ""
}

// writableThemesDir is writableAppsDir's twin on the theme side, and it exists for one
// reason: Drop must refuse to delete from a directory the hub would never have written
// to, and the fallback rung is where an import filed it when the resolved dir was read
// only. The seed themes/ tree is a checked-in artifact, and deleting a theme the operator
// never added is not what "remove from hub library" means.
func (l *Library) writableThemesDir() string {
	if l.ThemesDir != "" && dirWritable(l.ThemesDir) {
		return l.ThemesDir
	}
	if cfg, err := os.UserConfigDir(); err == nil && cfg != "" {
		return filepath.Join(cfg, "orb-manager", libThemesSubdir)
	}
	return ""
}

// dirWritable asks the only question that answers the thing: create a file and remove it.
// A mode-bit check lies on a read-only mount, on Windows ACLs, and across a network share,
// all three of which are exactly how an operator ends up with a library they cannot keep.
//
// Y1a: the probe's name is a fresh one each time. A fixed name made two requests asking at once
// (two windows saving) see each other's probe, answer "not writable", and fall through to the
// user's config folder, so one save landed in another library.
func dirWritable(dir string) bool {
	f, err := os.CreateTemp(dir, ".orb-writable-probe-*")
	if err != nil {
		return false
	}
	_ = f.Close()
	_ = os.Remove(f.Name())
	return true
}

// firstTheme returns the library's first .orbtheme by name order, refusing loudly when
// the directory holds none. "First" is not a preference ranking — a curated library holds
// the one theme its owner wants a bare dial to wear, and the deterministic order is what
// makes a re-run send the same bytes rather than whichever entry the filesystem surfaced.
//
// A file the door would refuse is skipped with a log line rather than failing the run:
// the seed's job is to clothe a bare dial, and a broken file sitting beside a good one is
// not a reason to leave the board naked. The Library pane names the refusal, so the skip
// is never the only place the truth could be found.
// appTheme is the theme an install seeds for one app: the first shelf theme, by file name,
// whose container belongs to that app and that an orb on this firmware reads. The clock's is
// skeleton.orbtheme, the flight tracker's flights-scope.orbtheme.
//
// A starter app's designated file (seed.go's starterApps) outranks the name order: the shelf
// carries a second theme for each of them, and the one an orb is meant to wear is named by
// the set, not by an alphabetical accident. The designation is a preference, never a gate:
// a library whose copy of the designated file is stale or unreadable still seeds the app's
// first good theme, because a dial wearing the wrong face beats a dial wearing no face the
// shelf could have supplied.
func (l *Library) appTheme(slug string) (string, []byte, error) {
	if l == nil || l.ThemesDir == "" {
		return "", nil, refuse("hub.refuse.no-theme-library-to-seed")
	}
	wants := starterWears(slug)
	stemOf := func(p string) string {
		return strings.TrimSuffix(filepath.Base(p), filepath.Ext(p))
	}
	name, path := "", ""
	shelfThemes(l.ThemesDir, func(p string, _ os.FileInfo, t *orbnet.ShelfThemeInfo) {
		if t.Stale == "" && shelfApp(t) == slug {
			// The designation is a FILE stem, matched without regard to case: the shelf gives
			// the clock's file the stem skeleton while the container inside it is titled
			// Skeleton, and one name per look gives news-scope a theme titled Scope.
			if wants != "" && path == "" && strings.EqualFold(stemOf(p), wants) {
				name, path = t.Name, p
				return
			}
			if wants == "" && path == "" {
				name, path = t.Name, p
			}
		}
	})
	if wants != "" && path == "" {
		shelfThemes(l.ThemesDir, func(p string, _ os.FileInfo, t *orbnet.ShelfThemeInfo) {
			if path == "" && t.Stale == "" && shelfApp(t) == slug {
				name, path = t.Name, p
			}
		})
	}
	if path == "" {
		return "", nil, refuse("hub.refuse.theme-library-holds-none-for", "dir", l.ThemesDir, "app", slug)
	}
	blob, err := os.ReadFile(path)
	if err != nil {
		return "", nil, err
	}
	return name, blob, nil
}

// appThemeID is the container ID of the theme an install seeds for one app, "" when the
// shelf has none or its file does not parse: the name the card's list files it under.
func (l *Library) appThemeID(slug string) string {
	_, blob, err := l.appTheme(slug)
	if err != nil {
		return ""
	}
	c, err := orbnet.ContainerName(blob)
	if err != nil {
		return ""
	}
	return c.ID
}

// hasAppTheme answers whether the shelf can seed a theme for the app.
func (l *Library) hasAppTheme(slug string) bool { _, _, err := l.appTheme(slug); return err == nil }

// themeBlob is one shelf theme's bytes, addressed by the shelf's file stem (""
// asks the first by name order, which is what firstTheme seeds). D38: the
// Themes face's Install press names one file, so the read is by name, not by
// the directory's accident of sort order. The name is checked to be a plain
// file stem before it reaches a path builder — the same rule h_libraryRm's
// delete gate holds.
type themeBlob struct {
	name string
	blob []byte
}

func (l *Library) namedTheme(stem string) (themeBlob, error) {
	if l == nil || l.ThemesDir == "" {
		return themeBlob{}, refuse("hub.refuse.no-theme-library-to-send")
	}
	if stem != "" && !themeFileOK(stem) {
		return themeBlob{}, refuse("hub.refuse.not-a-theme-filename", "name", strconv.Quote(stem))
	}
	entries, err := os.ReadDir(l.ThemesDir)
	if err != nil {
		return themeBlob{}, sayAs(err, "hub.refuse.theme-library-unreadable", "dir", l.ThemesDir, "err", err.Error())
	}
	names := []string{}
	for _, e := range entries {
		if !e.IsDir() && strings.EqualFold(filepath.Ext(e.Name()), ".orbtheme") {
			if stem != "" && !strings.EqualFold(strings.TrimSuffix(e.Name(), filepath.Ext(e.Name())), stem) {
				continue
			}
			names = append(names, e.Name())
		}
	}
	sort.Strings(names)
	for _, name := range names {
		body, err := os.ReadFile(filepath.Join(l.ThemesDir, name))
		if err != nil {
			log.Printf("orb-manager: theme read skips %s: %v", name, err)
			continue
		}
		if _, err := orbnet.ContainerName(body); err != nil {
			log.Printf("orb-manager: theme read skips %s: %v", name, err)
			continue
		}
		return themeBlob{name: name, blob: body}, nil
	}
	if len(names) == 0 {
		if stem != "" {
			return themeBlob{}, refuse("hub.refuse.theme-library-holds-no-stem", "dir", l.ThemesDir, "stem", stem)
		}
		return themeBlob{}, refuse("hub.refuse.theme-library-holds-no-theme", "dir", l.ThemesDir)
	}
	return themeBlob{}, refuse("hub.refuse.theme-library-all-refused", "dir", l.ThemesDir)
}

// LibStatusLines is what startup prints about the resolution — two lines, one per kind,
// each naming the winning rung rather than just the path, so an operator can see WHY this
// hub seeded from there.
func (l *Library) LibStatusLines() []string {
	line := func(kind, dir, from string) string {
		if dir == "" {
			return fmt.Sprintf("library: no %s directory found — this hub seeds nothing", kind)
		}
		return fmt.Sprintf("library: %s = %s (%s)", kind, dir, from)
	}
	return []string{line(libAppsSubdir, l.AppsDir, l.AppsSource),
		line(libThemesSubdir, l.ThemesDir, l.ThemesSource)}
}

// stockThemes is the stock theme shelf as a name-sorted walk: the library's directory when
// it has one, and the built-in layer otherwise (a hub whose themes never left the binary).
// The walk yields file stems and bodies; the caller pairs them with orbnet.ShelfTheme and
// shelfApp the way shelfThemes does, so both rungs of the ladder are read by one code path.
// fn returning false stops the walk.
func (l *Library) stockThemes(fn func(stem string, body []byte) bool) {
	if l == nil {
		return
	}
	src := l.Builtin
	if src == nil {
		src = shippedLib
	}
	names := []string{}
	if l.ThemesDir != "" {
		entries, err := os.ReadDir(l.ThemesDir)
		if err != nil {
			return
		}
		for _, e := range entries {
			if e.IsDir() || !strings.EqualFold(filepath.Ext(e.Name()), ".orbtheme") {
				continue
			}
			names = append(names, strings.TrimSuffix(e.Name(), filepath.Ext(e.Name())))
		}
	} else {
		_ = fs.WalkDir(src, libThemesSubdir, func(p string, d fs.DirEntry, err error) error {
			if err != nil || d.IsDir() || !strings.EqualFold(filepath.Ext(p), ".orbtheme") {
				return nil
			}
			names = append(names, strings.TrimSuffix(filepath.Base(p), filepath.Ext(p)))
			return nil
		})
	}
	sort.Strings(names)
	for _, stem := range names {
		var body []byte
		var err error
		if l.ThemesDir != "" {
			body, err = os.ReadFile(filepath.Join(l.ThemesDir, stem+".orbtheme"))
		} else {
			body, err = fs.ReadFile(src, path.Join(libThemesSubdir, stem+".orbtheme"))
		}
		if err != nil {
			continue
		}
		if !fn(stem, body) {
			return
		}
	}
}

// secondTheme is the shelf's other theme for one starter app: the second .orbtheme whose
// section is the app, in stock-shelf name order, once the designated file is set aside. A
// slug the set does not name, or an app whose shelf holds one theme, has none to file and
// answers "". A shelf with a third theme files one spare and says so once, in the log: an
// automatic join clothes a board, it does not reproduce an operator's whole collection.
func (l *Library) secondTheme(slug, wears string) string {
	if wears == "" || starterWears(slug) == "" {
		return ""
	}
	seen := 0
	out := ""
	l.stockThemes(func(stem string, body []byte) bool {
		t, err := orbnet.ShelfTheme(body)
		if err != nil {
			return true
		}
		// The excluded file is the designated one by STEM, matched the way appTheme matches it:
		// the container inside skeleton.orbtheme is titled Skeleton, and one name per look gives
		// news-scope.orbtheme a theme titled Scope.
		if t.Stale != "" || shelfApp(t) != slug || strings.EqualFold(stem, wears) {
			return true
		}
		seen++
		if out == "" {
			out = stem
		}
		return true
	})
	if seen > 1 {
		log.Printf("orb-manager: the shelf carries %d spare themes for %s; only %s is filed, the rest are left for a press",
			seen, slug, out)
	}
	return out
}

// starterThemeBytes reads one shelf theme's bytes from the rung the library resolves: the
// directory's copy where the library is a directory, the built-in layer's otherwise. A file
// the resolved shelf does not carry answers false, which is the skip line, not an error.
func (l *Library) starterThemeBytes(stem string) ([]byte, bool) {
	if stem == "" || !themeFileOK(stem) {
		return nil, false
	}
	if l != nil && l.ThemesDir != "" {
		t, err := l.namedTheme(stem)
		if err != nil || len(t.blob) == 0 {
			return nil, false
		}
		return t.blob, true
	}
	src := l.Builtin
	if src == nil {
		src = shippedLib
	}
	b, err := fs.ReadFile(src, path.Join(libThemesSubdir, stem+".orbtheme"))
	if err != nil || len(b) == 0 {
		return nil, false
	}
	return b, true
}
