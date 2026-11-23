package main

import (
	"bytes"
	"io/fs"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// hubIndexHTML is the embedded front page, as the hub serves it before the token.
func hubIndexHTML(t *testing.T) string {
	t.Helper()
	raw, err := readPageFS("web/index.html")
	if err != nil {
		t.Fatalf("read embedded index.html: %v", err)
	}
	return string(raw)
}

// Every id the catalog names is in this binary, and each serves exactly its own bytes.
func TestRuntimeServesEveryCatalogID(t *testing.T) {
	s, _ := editorHub(t, "203.0.113.9", nil, nil)
	cases := map[string]string{
		"support@1/support.js":                      "web/runtime/support@1/support.js",
		"baker@1/orbtheme-baker.js":                 "web/runtime/baker@1/orbtheme-baker.js",
		"ui@1/ui.css":                               "web/runtime/ui@1/ui.css",
		"ui@1/words.js":                             "web/runtime/ui@1/words.js",
		"ui@1/tokens.css":                           "web/runtime/ui@1/tokens.css",
		"ui@1/theme.js":                             "web/runtime/ui@1/theme.js",
		"fonts@1/ui-fonts.css":                      "web/runtime/vendor/ui-fonts.css",
		"fonts@1/fonts/ui/InterVariable.woff2":      "web/runtime/vendor/fonts/ui/InterVariable.woff2",
		"fonts@1/fonts/ui/GeistMono-Variable.woff2": "web/runtime/vendor/fonts/ui/GeistMono-Variable.woff2",
		"fonts@1/fonts/ui/Inter-LICENSE.txt":        "web/runtime/vendor/fonts/ui/Inter-LICENSE.txt",
		"theme@1/send.js":                           "web/runtime/theme@1/send.js",
		"theme@1/session.js":                        "web/runtime/theme@1/session.js",
		"theme@1/preview.js":                        "web/runtime/theme@1/preview.js",
		"theme@1/measure.js":                        "web/runtime/theme@1/measure.js",
		"studio@1/studio.js":                        "web/runtime/studio@1/studio.js",
		"studio@1/studio.css":                       "web/runtime/studio@1/studio.css",
		"studio@1/words.en.js":                      "web/runtime/studio@1/words.en.js",
		"react@18.3.1/react.production.min.js":      "web/runtime/vendor/react.production.min.js",
		"react@18.3.1/react-dom.production.min.js":  "web/runtime/vendor/react-dom.production.min.js",
		"babel@7.29.0/babel.min.js":                 "web/runtime/vendor/babel.min.js",
		"fonts@1/fonts.css":                         "web/runtime/vendor/fonts.css",
	}
	for url, embed := range cases {
		want, err := webFS.ReadFile(embed)
		if err != nil {
			t.Fatalf("%s is not in the binary: %v", embed, err)
		}
		rec := editorGet(t, s, "/runtime/"+url, true)
		if rec.Code != http.StatusOK || !bytes.Equal(rec.Body.Bytes(), want) {
			t.Errorf("/runtime/%s: status %d, %d B, want %d B of %s", url, rec.Code, rec.Body.Len(), len(want), embed)
		}
	}
	for id := range runtimeCatalog {
		if !runtimeHas(id) {
			t.Errorf("the catalog names %s and the binary does not carry it", id)
		}
	}
	// a face the fonts sheet points at is served under the fonts id
	faces, _ := fs.ReadDir(webFS, "web/runtime/vendor/fonts")
	if len(faces) == 0 {
		t.Fatal("no vendored font faces")
	}
	if rec := editorGet(t, s, "/runtime/fonts@1/fonts/"+faces[0].Name(), true); rec.Code != http.StatusOK {
		t.Errorf("a font face under fonts@1: status %d", rec.Code)
	}
}

// One id cannot reach another's files, a path cannot leave its id, and an unknown id
// or version is a 404 — the version in the path is a promise, not decoration.
func TestRuntimeRefusesWhatAnIDDoesNotOwn(t *testing.T) {
	s, _ := editorHub(t, "203.0.113.9", nil, nil)
	for _, url := range []string{
		"/runtime/babel@7.29.0/react.production.min.js",
		"/runtime/react@18.3.1/babel.min.js",
		"/runtime/fonts@1/babel.min.js",
		"/runtime/baker@2/orbtheme-baker.js",
		"/runtime/baker/orbtheme-baker.js",
		"/runtime/support@1/../baker@1/orbtheme-baker.js",
		"/runtime/support@1/",
		"/runtime/",
	} {
		// a dot-dot path never reaches the handler: ServeMux cleans it and redirects to
		// the canonical URL, which is then judged as itself
		if rec := editorGet(t, s, url, true); rec.Code == http.StatusOK {
			t.Errorf("%s: served 200, want a refusal", url)
		}
	}
	if rec := editorGet(t, s, "/runtime/baker@1/orbtheme-baker.js", false); rec.Code == http.StatusOK {
		t.Error("the runtime served without the launch token")
	}
}

// D43 ruling 4: /composer/ is gone, and nothing the hub serves still points at it.
func TestTheComposerRouteIsRetired(t *testing.T) {
	s, _ := editorHub(t, "203.0.113.9", nil, nil)
	for _, url := range []string{"/composer/", "/composer/support.js", "/composer/vendor/babel.min.js"} {
		if rec := editorGet(t, s, url, true); rec.Code == http.StatusOK {
			t.Errorf("%s still answers 200", url)
		}
	}
	_ = fs.WalkDir(webFS, "web", func(p string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() || strings.HasPrefix(p, "web/runtime/vendor/") {
			return err
		}
		raw, _ := webFS.ReadFile(p)
		if bytes.Contains(raw, []byte("/composer/")) {
			t.Errorf("%s still names /composer/", p)
		}
		return nil
	})
	if strings.Contains(hubIndexHTML(t), `href="/composer`) {
		t.Error("the front page links the retired composer")
	}
}

func TestEditorRuntimeMissingNamesWhatTheHubLacks(t *testing.T) {
	cases := []struct {
		manifest string
		want     string
	}{
		{`{"entry":"index.html","runtime":["support@1","baker@1","react@18.3.1","babel@7.29.0","fonts@1"]}`, ""},
		{`{"entry":"index.html"}`, ""},
		{`{"entry":"index.html","runtime":["baker@9"]}`, "baker@9"},
		{`{"entry":"index.html","runtime":["react","babel","baker","support"]}`, "react,babel,baker,support"},
	}
	for _, c := range cases {
		if got := strings.Join(editorRuntimeMissing([]byte(c.manifest)), ","); got != c.want {
			t.Errorf("%s: missing %q, want %q", c.manifest, got, c.want)
		}
	}
}

// The door: an editor naming a runtime the hub lacks is refused by name, as a page the
// frame can show; one naming what the hub carries is served; a sibling asset of either
// is not gated (it is the document that runs, and it is refused already).
func TestEditorRefusesARuntimeTheHubDoesNotCarry(t *testing.T) {
	const ip = "203.0.113.8"
	old := zipWith(t, map[string]string{
		"editor.json": `{"entry":"index.html","runtime":["react","babel","baker","support"]}`,
		"index.html":  `<body><script src="/composer/support.js"></script></body>`,
	})
	s, _ := editorHub(t, ip, old, nil)
	req := editorGet(t, s, "/editor/"+ip+"/clock/", true)
	if req.Code != http.StatusConflict || !strings.Contains(req.Body.String(), "baker") {
		t.Fatalf("an unversioned editor: status %d body %s", req.Code, req.Body)
	}
	cur := zipWith(t, map[string]string{
		"editor.json": `{"entry":"index.html","runtime":["support@1","baker@1"]}`,
		"index.html":  `<body><script src="/runtime/support@1/support.js"></script></body>`,
	})
	s2, _ := editorHub(t, ip, cur, nil)
	if rec := editorGet(t, s2, "/editor/"+ip+"/clock/", true); rec.Code != http.StatusOK {
		t.Fatalf("a current editor: status %d body %s", rec.Code, rec.Body)
	}
}

// The runtime's own scripts reach for exactly the CDN files the hub vendors, and no
// other host. Ported from the retired composer suite's
// TestComposerHasNoUnknownExternalDependencies: support.js pulls React, ReactDOM and
// Babel by URL unless an editor's window.__resources names a local path, and the clock
// region names each of these. A fourth URL appearing here is the alarm — vendor it with
// cmd/orbvendor and add it to the catalog, or every editor silently needs internet again.
func TestRuntimeScriptsReachOnlyVendoredURLs(t *testing.T) {
	vendored := map[string]string{
		"https://unpkg.com/react@18.3.1/umd/react.production.min.js":         "react@18.3.1/react.production.min.js",
		"https://unpkg.com/react-dom@18.3.1/umd/react-dom.production.min.js": "react@18.3.1/react-dom.production.min.js",
		"https://unpkg.com/@babel/standalone@7.29.0/babel.min.js":            "babel@7.29.0/babel.min.js",
	}
	urlRe := regexp.MustCompile(`https?://[a-zA-Z0-9.-]+[^\s"'` + "`" + `)]*`)
	seen := map[string]bool{}
	for _, f := range []string{"web/runtime/support@1/support.js", "web/runtime/baker@1/orbtheme-baker.js"} {
		raw, err := webFS.ReadFile(f)
		if err != nil {
			t.Fatalf("read %s: %v", f, err)
		}
		for _, u := range urlRe.FindAllString(string(raw), -1) {
			if _, ok := vendored[u]; ok {
				seen[u] = true
				continue
			}
			if strings.HasPrefix(u, "https://unpkg.com/") || !strings.Contains(u, ".") {
				t.Errorf("%s reaches for %s, which the runtime does not vendor", f, u)
			}
		}
	}
	s, _ := editorHub(t, "203.0.113.9", nil, nil)
	for u, local := range vendored {
		if !seen[u] {
			t.Errorf("support.js no longer references %s; the vendored copy and the region's map are stale", u)
		}
		if rec := editorGet(t, s, "/runtime/"+local, true); rec.Code != http.StatusOK {
			t.Errorf("%s maps to /runtime/%s, which answers %d", u, local, rec.Code)
		}
	}
}

// The shipped clock editor, end to end against this hub: its region (out of the
// library's own clock.orbapp) is served through /editor/, and every runtime URL its
// entry document reaches for — the two script tags, the three CDN targets in its
// window.__resources map, the font sheet and a face that sheet names — answers 200.
// A rename on either side (the region builder or the catalog) fails here, not as a
// blank editor on an orb.
func TestTheShippedClockEditorRunsAgainstThisHubsRuntime(t *testing.T) {
	body, err := os.ReadFile(filepath.Join("apps", "clock.orbapp"))
	if err != nil {
		t.Fatalf("read the library's clock.orbapp: %v", err)
	}
	region, err := orbnet.AppEditorRegion(body)
	if err != nil {
		t.Fatalf("clock.orbapp carries no editor region: %v", err)
	}
	const ip = "203.0.113.11"
	s, _ := editorHub(t, ip, region, nil)
	rec := editorGet(t, s, "/editor/"+ip+"/clock/", true)
	if rec.Code != http.StatusOK {
		t.Fatalf("the clock editor: status %d body %.300s", rec.Code, rec.Body)
	}
	entry := rec.Body.String()
	refs := regexp.MustCompile(`(?:src|href)="(/runtime/[^"]+)"|"(/runtime/[^"]+)"`).FindAllStringSubmatch(entry, -1)
	if len(refs) < 6 {
		t.Fatalf("the entry names %d runtime URLs, want the 2 scripts, 3 CDN targets and the font sheet", len(refs))
	}
	for _, m := range refs {
		u := m[1] + m[2]
		if r := editorGet(t, s, u, true); r.Code != http.StatusOK {
			t.Errorf("the clock editor reaches for %s: status %d", u, r.Code)
		}
	}
	css := editorGet(t, s, "/runtime/fonts@1/fonts.css", true).Body.String()
	face := regexp.MustCompile(`url\((fonts/[^)]+)\)`).FindStringSubmatch(css)
	if face == nil {
		t.Fatal("fonts.css names no local face")
	}
	if r := editorGet(t, s, "/runtime/fonts@1/"+face[1], true); r.Code != http.StatusOK {
		t.Errorf("a face fonts.css names (%s): status %d", face[1], r.Code)
	}
	if strings.Contains(entry, "/composer/") || strings.Contains(entry, "unpkg.com/react@") && !strings.Contains(entry, "__resources") {
		t.Error("the clock editor still reaches for the retired route or the CDN with no local map")
	}
}

// An orb running an older release of the app than the shelf gets a page that says so in
// those words and offers the Apps face's Update, through the pane (D43, 2026-11-02).
func TestRuntimeRefusalOffersTheUpdateWhenTheOrbIsBehind(t *testing.T) {
	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodGet, "/editor/203.0.113.8/clock/", nil)
	req.Header.Set("Accept", "text/html")
	runtimeRefused(rec, req, "clock", []string{"react", "baker"}, editorVersionPair{orb: "v1.1.43", hub: "v1.1.45"})
	body := rec.Body.String()
	for _, want := range []string{"v1.1.43", "v1.1.45", "Update clock on this orb", "type:'theme.update'", `app:"clock"`, "type:'theme.close'", "Back to themes",
		`parent.postMessage({type:'theme.close'},'*')`, `parent.postMessage({type:'theme.update',app:"clock"},'*')`} {
		if !strings.Contains(body, want) {
			t.Errorf("the behind-the-shelf page lacks %q", want)
		}
	}
	// S2: the hub page that reads these messages sits on another origin and the refusal page
	// cannot know it, so the target is '*'; the hub checks source and origin on receipt.
	if strings.Contains(body, "location.origin") {
		t.Error("the refusal page still posts to its own origin, which since S2 is not the hub page's")
	}
	// a hub that cannot tell which is newer keeps the general sentence and no button
	rec2 := httptest.NewRecorder()
	runtimeRefused(rec2, req, "clock", []string{"baker@9"}, editorVersionPair{orb: "v1.1.45", hub: ""})
	if strings.Contains(rec2.Body.String(), "theme.update") || !strings.Contains(rec2.Body.String(), "update the hub") || !strings.Contains(rec2.Body.String(), "Back to themes") {
		t.Error("with no shelf version the page must not offer an app update")
	}
	// the JSON answer carries both stamps
	rec3 := httptest.NewRecorder()
	runtimeRefused(rec3, httptest.NewRequest(http.MethodGet, "/editor/203.0.113.8/clock/x.js", nil), "clock", []string{"react"}, editorVersionPair{orb: "v1.1.43", hub: "v1.1.45"})
	if !strings.Contains(rec3.Body.String(), `"orb_version":"v1.1.43"`) || !strings.Contains(rec3.Body.String(), `"hub_version":"v1.1.45"`) {
		t.Errorf("JSON refusal = %s", rec3.Body)
	}
}

// After an install the card holds new containers, so the editor the hub remembered for
// that orb is stale: the card-cache drop every install path makes drops it too.
func TestAnInstallForgetsTheEditorItRemembered(t *testing.T) {
	const ip = "203.0.113.12"
	raw := zipWith(t, map[string]string{"editor.json": `{"entry":"index.html"}`, "index.html": `<body>old</body>`})
	s, dialed := editorHub(t, ip, raw, nil)
	editorGet(t, s, "/editor/"+ip+"/clock/", true)
	editorGet(t, s, "/editor/"+ip+"/clock/", true)
	if len(*dialed) != 1 {
		t.Fatalf("the region is memoised: %d dials for two reads, want 1", len(*dialed))
	}
	s.dropThemeCache(ip)
	editorGet(t, s, "/editor/"+ip+"/clock/", true)
	if len(*dialed) != 2 {
		t.Errorf("after the cache drop the editor must be read again: %d dials, want 2", len(*dialed))
	}
}

// D43 §4.2, Clock Bench phase 1 §3.5 (owner ruling Q4): an editor framed by the hub wears the
// hub's look, and since the token set moved into ui@1/tokens.css there is one definition and
// nothing to drift. Both pages link it; no other sheet of either page (app.css, ui.css,
// studio.css, page.html's or index.html's inline style) defines a token in a :root block; and
// every var(--x) either page reads, the shelf apps' editor modules included, is a token
// tokens.css defines in both themes.
func TestUISheetTokensAreTheHubsOwn(t *testing.T) {
	read := func(path string) string {
		raw, err := webFS.ReadFile(path)
		if err != nil {
			t.Fatalf("read %s: %v", path, err)
		}
		return string(raw)
	}
	tok := read("web/runtime/ui@1/tokens.css")
	tok = regexp.MustCompile(`(?s)/\*.*?\*/`).ReplaceAllString(tok, "")
	blocks := regexp.MustCompile(`(?s)([^{}]*)\{([^{}]*)\}`).FindAllStringSubmatch(tok, -1)
	if len(blocks) != 2 || strings.TrimSpace(blocks[0][1]) != ":root" || strings.TrimSpace(blocks[1][1]) != `:root[data-theme="dark"]` {
		t.Fatalf("tokens.css is not exactly a :root block and a :root[data-theme=\"dark\"] block")
	}
	decls := func(body string) map[string]string {
		out := map[string]string{}
		for _, m := range regexp.MustCompile(`(--[a-z0-9-]+)\s*:\s*([^;]+)`).FindAllStringSubmatch(body, -1) {
			out[m[1]] = strings.TrimSpace(m[2])
		}
		return out
	}
	light := decls(blocks[0][2])
	dark := map[string]string{}
	for k, v := range light {
		dark[k] = v
	}
	for k, v := range decls(blocks[1][2]) {
		dark[k] = v
	}
	if len(light) < 30 {
		t.Fatalf("tokens.css carries only %d tokens", len(light))
	}
	varRef := regexp.MustCompile(`^var\((--[a-z0-9-]+)\)$`)
	var resolve func(set map[string]string, k string, depth int) string
	resolve = func(set map[string]string, k string, depth int) string {
		v, ok := set[k]
		if !ok || depth > 8 {
			return ""
		}
		if m := varRef.FindStringSubmatch(v); m != nil {
			return resolve(set, m[1], depth+1)
		}
		return v
	}

	// both pages link the one sheet, before their own
	hub := read("web/index.html")
	host := read("web/runtime/host@1/page.html")
	for name, page := range map[string]string{"web/index.html": hub, "host@1/page.html": host} {
		at := strings.Index(page, `href="/runtime/ui@1/tokens.css"`)
		if at < 0 {
			t.Errorf("%s does not link /runtime/ui@1/tokens.css", name)
			continue
		}
		for _, own := range []string{`href="/web/app.css"`, `href="/runtime/ui@1/ui.css"`, `href="/runtime/studio@1/studio.css"`} {
			if k := strings.Index(page, own); k >= 0 && k < at {
				t.Errorf("%s links %s before tokens.css", name, own)
			}
		}
		if !strings.Contains(page, `src="/runtime/ui@1/theme.js"`) {
			t.Errorf("%s does not load the dark-mode switch (ui@1/theme.js)", name)
		}
	}

	// no other sheet defines a token in a :root block
	rootBlock := regexp.MustCompile(`(?s):root[^{]*\{([^}]*)\}`)
	sheets := map[string]string{
		"web/app.css":                     read("web/app.css"),
		"web/runtime/ui@1/ui.css":         read("web/runtime/ui@1/ui.css"),
		"web/runtime/studio@1/studio.css": read("web/runtime/studio@1/studio.css"),
		"host@1/page.html (inline)":       host,
		"web/index.html (inline)":         hub,
	}
	for name, css := range sheets {
		for _, m := range rootBlock.FindAllStringSubmatch(css, -1) {
			if d := regexp.MustCompile(`--[a-z0-9-]+\s*:`).FindString(m[1]); d != "" {
				t.Errorf("%s defines a token in a :root block (%s): tokens.css is the one definition", name, d)
			}
		}
	}

	// every var(--x) either page reads is a token, in both themes
	readers := map[string]string{}
	for k, v := range sheets {
		readers[k] = v
	}
	for _, f := range []string{"web/app.js", "web/tabs.js", "web/runtime/studio@1/studio.js", "web/runtime/host@1/host.js",
		"web/runtime/theme@1/measure.js", "web/runtime/theme@1/session.js"} {
		readers[f] = read(f)
	}
	mods, _ := filepath.Glob(filepath.Join("..", "..", "apps", "*", "editor", "*.js"))
	for _, f := range mods {
		if b, err := os.ReadFile(f); err == nil {
			readers[f] = string(b)
		}
	}
	if len(mods) == 0 {
		t.Log("no apps/*/editor modules beside this tree: the shelf modules are not read")
	}
	uses := 0
	for name, src := range readers {
		for _, m := range regexp.MustCompile(`var\((--[a-z0-9-]+)`).FindAllStringSubmatch(src, -1) {
			uses++
			for theme, set := range map[string]map[string]string{"light": light, "dark": dark} {
				if resolve(set, m[1], 0) == "" {
					t.Errorf("%s reads var(%s), which tokens.css does not define in %s", name, m[1], theme)
				}
			}
		}
	}
	if uses < 200 {
		t.Errorf("only %d var() reads found across the pages: the sheets were not read", uses)
	}
	// and every colour the light block sets is set again for dark
	for k, v := range light {
		if strings.HasPrefix(v, "#") {
			if _, ok := decls(blocks[1][2])[k]; !ok {
				t.Errorf("tokens.css: %s has a light value and no dark one", k)
			}
		}
	}
}

// Clock Bench phase 1, P1-10: the hub's page names its colours through the tokens, so light and
// dark are one switch. Allowed literals, each for its reason: the glass's black under an orb's
// picture (an orb is black whatever the page) and the spinner drawn on that black (#pvov).
func TestAppCSSHasNoLiteralColours(t *testing.T) {
	raw, err := webFS.ReadFile("web/app.css")
	if err != nil {
		t.Fatal(err)
	}
	css := regexp.MustCompile(`(?s)/\*.*?\*/`).ReplaceAllString(string(raw), "")
	colour := regexp.MustCompile(`#[0-9a-fA-F]{3,8}\b|\b(rgba?|hsla?)\(`)
	allowed := []*regexp.Regexp{regexp.MustCompile(`background:#000[;}]`), regexp.MustCompile(`^#pvov \.spin::after\{`)}
	for i, line := range strings.Split(css, "\n") {
		if !colour.MatchString(line) {
			continue
		}
		ok := false
		for _, a := range allowed {
			if a.MatchString(line) {
				ok = true
			}
		}
		if !ok {
			t.Errorf("app.css line %d names a colour, not a token: %s", i+1, strings.TrimSpace(line))
		}
	}
	for _, f := range []string{"web/index.html", "web/app.js", "web/tabs.js"} {
		src, _ := webFS.ReadFile(f)
		if m := regexp.MustCompile(`style(\.cssText)?\s*=\s*"[^"]*#[0-9a-fA-F]{3,8}`).Find(src); m != nil {
			t.Errorf("%s sets an inline colour (%s): give it a class in app.css", f, m)
		}
	}
}
