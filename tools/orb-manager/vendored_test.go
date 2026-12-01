package main

// Vendored shelf apps (docs/specs/vendored-shelf-design.md): a built .orbapp committed in
// apps/ whose source is not in this repository, held to its row in apps/vendored.json. The
// hub has no code of its own for them — the embed, the seed, the library and extract-editors
// all read the container — so these tests hold the shipped shelf to the manifest from the hub's
// side: every embedded file is either built from apps/<slug>/ or has its row, every row's file
// is embedded with the row's bytes and version, and the library lists it like any other app.
// tools/vendored_apps.py is the full check (make check-apps); this is its Go mirror.

import (
	"encoding/binary"
	"encoding/json"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"strings"
	"testing"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// vendoredRow is one row of apps/vendored.json.
type vendoredRow struct {
	Slug    string  `json:"slug"`
	Version string  `json:"version"`
	SHA256  string  `json:"sha256"`
	Release string  `json:"release"`
	Commit  string  `json:"commit"`
	Mirror  string  `json:"mirror"`
	Licence string  `json:"licence"`
	OSMin   *string `json:"os_min"`
}

// closedRowAbsent reports whether `slug` is a closed app this build does not carry: its
// container is not in the embed, apps/vendored.json still pins it, and ORB_CLOSED=absent says
// the build was made without the closed apps. A test that walks the whole shelf uses this to
// pass over that row and judge the open ones; a test that is about that app alone says it
// through closedEmbedded, which skips the run in words.
func closedRowAbsent(t *testing.T, slug string) bool {
	t.Helper()
	if os.Getenv("ORB_CLOSED") != "absent" {
		return false
	}
	if _, err := fs.Stat(shippedLib, path.Join(libAppsSubdir, slug+".orbapp")); err == nil {
		return false
	}
	for _, r := range vendoredRows(t) {
		if r.Slug == slug {
			return true
		}
	}
	return false
}

// closedEmbedded reports whether this build's hub carries the closed app `slug`'s container. A
// build made with ORB_CLOSED=absent carries none of them (docs/specs/v1916-shelf-design.md §4), and
// a test that would read one says so and stands down; a build that pins the app in vendored.json
// and carries no bytes for it never ran `make embeds`, which is a failure and not a skip. Every
// test here that reads a closed app out of the real embed goes through this.
func closedEmbedded(t *testing.T, slug string) bool {
	t.Helper()
	if _, err := fs.Stat(shippedLib, path.Join(libAppsSubdir, slug+".orbapp")); err == nil {
		return true
	}
	if closedRowAbsent(t, slug) {
		t.Skipf("%s is not embedded: ORB_CLOSED=absent (a build without the closed apps)", slug)
	}
	t.Fatalf("%s is pinned in apps/vendored.json and the hub embeds no apps/%s.orbapp: run make embeds",
		slug, slug)
	return false
}

// vendoredRows reads the shipped manifest. It must exist: the repo's NOTICE names it.
func vendoredRows(t *testing.T) []vendoredRow {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(libAppsSubdir, "vendored.json"))
	if err != nil {
		t.Fatalf("apps/vendored.json: %v", err)
	}
	var doc struct {
		Format int           `json:"format"`
		Apps   []vendoredRow `json:"apps"`
	}
	if err := json.Unmarshal(raw, &doc); err != nil {
		t.Fatalf("apps/vendored.json does not parse: %v", err)
	}
	if doc.Format != 2 {
		t.Fatalf("apps/vendored.json is format %d, want 2 (pins, docs/specs/release-flow-design.md §3.2)", doc.Format)
	}
	return doc.Apps
}

// vendoredStatus is the extract-editors status a vendored app's row must carry: "ok" for an
// app whose region is an editor, "no-editor" for none or a page (extract.go says which).
func vendoredStatus(t *testing.T, slug string) string {
	t.Helper()
	closedEmbedded(t, slug)
	b, err := fs.ReadFile(shippedLib, path.Join(libAppsSubdir, slug+".orbapp"))
	if err != nil {
		t.Fatalf("the vendored %s is not embedded: %v", slug, err)
	}
	c, err := orbnet.ParseApp(b)
	if err != nil {
		t.Fatalf("the vendored %s does not parse: %v", slug, err)
	}
	if c.HasEditor() {
		return "ok"
	}
	return "no-editor"
}

// unsignedBody is the container under a signature trailer (docs/signing.md §3): the row's
// sha256 names the UNSIGNED build the tree commits, and a release's build job runs this suite
// over the embeds its sign job has just signed. The trailer ends in its block length, its CRC
// and the magic; a file without the magic is its own body.
func unsignedBody(t *testing.T, b []byte) []byte {
	t.Helper()
	n := len(b)
	if n < 16 || string(b[n-8:]) != "ORBSIG01" {
		return b
	}
	blockLen := int(binary.LittleEndian.Uint32(b[n-16:]))
	if blockLen < 16 || blockLen >= n {
		t.Fatalf("a shelf file's signature trailer claims %d bytes of %d", blockLen, n)
	}
	return b[:n-blockLen]
}

func TestShippedShelfIsSourceBuiltOrVendored(t *testing.T) {
	rows := vendoredRows(t)
	vendored := map[string]vendoredRow{}
	for _, r := range rows {
		if _, dup := vendored[r.Slug]; dup {
			t.Errorf("apps/vendored.json lists %s twice", r.Slug)
		}
		vendored[r.Slug] = r
	}
	ents, err := fs.ReadDir(shippedLib, libAppsSubdir)
	if err != nil {
		t.Fatal(err)
	}
	embedded := map[string]bool{}
	for _, e := range ents {
		// The widened embed carries the closed set's manifest in the same folder. It is the
		// hub's metadata, not a shelf row, and it is not a container either.
		if !strings.HasSuffix(e.Name(), ".orbapp") {
			continue
		}
		slug := strings.TrimSuffix(e.Name(), ".orbapp")
		embedded[slug] = true
		_, src := os.Stat(filepath.Join("..", "..", "apps", slug, "app.json"))
		_, isVendored := vendored[slug]
		switch {
		case src == nil && isVendored:
			t.Errorf("%s is built from apps/%s/ and also listed in vendored.json: one slug, one app", e.Name(), slug)
		case src != nil && !isVendored:
			t.Errorf("%s is built from no apps/%s/ and has no row in vendored.json", e.Name(), slug)
		}
	}
	for _, r := range rows {
		if !closedEmbedded(t, r.Slug) {
			continue
		}
		b, _ := fs.ReadFile(shippedLib, path.Join(libAppsSubdir, r.Slug+".orbapp"))
		if got := sha256Hex(unsignedBody(t, b)); got != r.SHA256 {
			t.Errorf("the embedded %s.orbapp is sha256 %s and its row says %s", r.Slug, got, r.SHA256)
		}
		c, err := orbnet.ParseApp(b)
		if err != nil {
			t.Errorf("the embedded %s.orbapp does not parse: %v", r.Slug, err)
			continue
		}
		if c.Slug != r.Slug || (c.Version != r.Version && !strings.HasPrefix(c.Version, r.Version+"+")) {
			t.Errorf("the embedded %s.orbapp says %s %s, its row %s %s", r.Slug, c.Slug, c.Version, r.Slug, r.Version)
		}
		want := ""
		if r.OSMin != nil {
			want = *r.OSMin
		}
		if got := appOSMin(b); got != want {
			t.Errorf("the embedded %s.orbapp's os_min is %q and its row says %q", r.Slug, got, want)
		}
	}
}

// TestVendoredAppsListLikeTheRest: the library the hub serves from the clone lists each
// vendored file as an app row with its version, and refuses none of them.
func TestVendoredAppsListLikeTheRest(t *testing.T) {
	rows := vendoredRows(t)
	repo := filepath.Join("..", "..")
	lib := resolveLibrary("", "", "", filepath.Join(repo, "no-such-exe-dir"),
		filepath.Join(repo, "no-such-config-dir"), repo)
	out, err := (&Server{lib: lib}).h_library(nil)
	if err != nil {
		t.Fatal(err)
	}
	p := out.(*LibraryPayload)
	listed := map[string]LibraryFile{}
	for _, a := range p.Apps {
		listed[a.Slug] = a
	}
	for _, r := range rows {
		if !closedEmbedded(t, r.Slug) {
			continue
		}
		a, ok := listed[r.Slug]
		if !ok {
			t.Errorf("the library lists no %s; refused: %+v", r.Slug, p.Refused)
			continue
		}
		if !strings.HasPrefix(a.Version, r.Version) {
			t.Errorf("the library lists %s at %q, its row says %s", r.Slug, a.Version, r.Version)
		}
	}
	for _, f := range p.Refused {
		t.Errorf("the shipped library refused %s: %s", f.File, f.Why)
	}
}

// vendoredThemeRow is one row of themes/vendored.json (docs/specs/apps-split-design.md §3): a
// vendored app's default theme, baked in the app's own repository by the editor its container
// carries.
type vendoredThemeRow struct {
	File       string `json:"file"`
	App        string `json:"app"`
	AppVersion string `json:"app_version"`
	SHA256     string `json:"sha256"`
	Source     string `json:"source"`
	Licence    string `json:"licence"`
}

func vendoredThemeRows(t *testing.T) []vendoredThemeRow {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(libThemesSubdir, "vendored.json"))
	if err != nil {
		t.Fatalf("themes/vendored.json: %v", err)
	}
	var doc struct {
		Format int                `json:"format"`
		Themes []vendoredThemeRow `json:"themes"`
	}
	if err := json.Unmarshal(raw, &doc); err != nil {
		t.Fatalf("themes/vendored.json does not parse: %v", err)
	}
	if doc.Format != 2 {
		t.Fatalf("themes/vendored.json is format %d, want 2 (pins, docs/specs/release-flow-design.md §3.2)", doc.Format)
	}
	return doc.Themes
}

// TestShippedThemesAreBakedHereOrVendored: every embedded default theme is either baked here
// (its design names an app with apps/<app>/app.json in the tree) or has its row in
// themes/vendored.json, with the row's bytes, the row's app as its one section and its design's
// app, and the row's app_version as the design's release, which is the vendored app's own row's
// version (made with the shelf app's editor). Every row's file is embedded.
// tools/vendored_apps.py verify_themes is the full check (make check-apps); this is its mirror.
func TestShippedThemesAreBakedHereOrVendored(t *testing.T) {
	rows := vendoredThemeRows(t)
	apps := map[string]vendoredRow{}
	for _, r := range vendoredRows(t) {
		apps[r.Slug] = r
	}
	byFile := map[string]vendoredThemeRow{}
	for _, r := range rows {
		if _, dup := byFile[r.File]; dup {
			t.Errorf("themes/vendored.json lists %s twice", r.File)
		}
		byFile[r.File] = r
	}
	ents, err := fs.ReadDir(shippedLib, libThemesSubdir)
	if err != nil {
		t.Fatal(err)
	}
	embedded := map[string]bool{}
	for _, e := range ents {
		embedded[e.Name()] = true
		b, _ := fs.ReadFile(shippedLib, path.Join(libThemesSubdir, e.Name()))
		c, err := orbnet.ContainerName(b)
		if err != nil {
			t.Errorf("the embedded %s does not read: %v", e.Name(), err)
			continue
		}
		d, err := orbnet.ContainerDesign(b)
		if err != nil {
			t.Errorf("the embedded %s carries no design to say which app made it: %v", e.Name(), err)
			continue
		}
		var design struct {
			App        string `json:"app"`
			AppVersion string `json:"appVersion"`
		}
		if err := json.Unmarshal(d, &design); err != nil {
			t.Errorf("the embedded %s's design is not JSON: %v", e.Name(), err)
			continue
		}
		made, _, _ := strings.Cut(design.AppVersion, "+")
		r, isVendored := byFile[e.Name()]
		_, src := os.Stat(filepath.Join("..", "..", "apps", design.App, "app.json"))
		switch {
		case isVendored && src == nil:
			t.Errorf("%s is vendored for %s, which is also apps/%s/ in the tree: one slug, one home", e.Name(), r.App, design.App)
		case !isVendored && src != nil:
			t.Errorf("%s themes %s, which has no apps/%s/ and no row in themes/vendored.json", e.Name(), design.App, design.App)
		case isVendored:
			if got := sha256Hex(b); got != r.SHA256 {
				t.Errorf("the embedded %s is sha256 %s and its row says %s", e.Name(), got, r.SHA256)
			}
			if len(c.Sections) != 1 || c.Sections[0] != r.App || design.App != r.App {
				t.Errorf("the embedded %s themes %v (design: %s) and its row says %s", e.Name(), c.Sections, design.App, r.App)
			}
			if made != r.AppVersion {
				t.Errorf("the embedded %s was made with %s %s and its row says %s", e.Name(), r.App, made, r.AppVersion)
			}
			if a, ok := apps[r.App]; !ok {
				t.Errorf("%s is the vendored default of %s, which has no row in apps/vendored.json", e.Name(), r.App)
			} else if a.Version != r.AppVersion {
				t.Errorf("%s was made with %s %s and the shelf's %s is %s", e.Name(), r.App, r.AppVersion, r.App, a.Version)
			}
		}
	}
	for _, r := range rows {
		if !closedEmbedded(t, r.App) {
			continue
		}
		if !embedded[r.File] {
			t.Errorf("themes/vendored.json lists %s, and the hub embeds no themes/%s", r.File, r.File)
		}
	}
}
