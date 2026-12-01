package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"html/template"
	"io/fs"
	"mime"
	"net/http"
	"path"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// The OS theme runtime (D43 §9). An app's editor authors content; the hub builds the
// theme file from it, and the pieces every editor builds with are the hub's, not the
// app's: the dc-runtime (support.js), the theme builder (orbtheme-baker.js), and the
// third-party libraries both load (React, ReactDOM, Babel, the font faces). They are
// compiled into the binary under web/runtime/ and served at
//
//	/runtime/<name>@<version>/<file>
//
// An app's editor.json names the runtime it needs as those ids ("baker@1", ...), and
// its documents reference these paths directly. The hub serves an id it holds and
// refuses an editor naming one it does not, in a sentence that names the id: an
// editor running against a runtime it was not written for is the silent failure this
// door exists to prevent. A breaking change to a runtime's interface is a new major
// id, and the hub keeps the old one for as long as an app on its shelf or a known orb
// still names it.
//
// The vendored libraries are one tree written by cmd/orbvendor (web/runtime/vendor/);
// the catalog below maps each versioned id onto the files it owns, so
// /runtime/babel@7.29.0/react.production.min.js is a 404 rather than an alias.
const runtimeEmbedDir = "web/runtime"

type runtimeEntry struct {
	dir    string   // under web/runtime/
	files  []string // the files this id serves; empty = every file under dir
	prefix string   // with files: a subtree this id also serves (the fonts' faces)
	vendor bool     // third-party bytes, immutable for a given version
}

var runtimeCatalog = map[string]runtimeEntry{
	"support@1":    {dir: "support@1"},
	"baker@1":      {dir: "baker@1"},
	"ui@1":         {dir: "ui@1"},     // the hub's look for an editor (D43 §4.2)
	"theme@1":      {dir: "theme@1"},  // the editor services: send, session, preview, motion, measure (theme-editor-kit-plan K1–K4)
	"studio@1":     {dir: "studio@1"}, // the editor shell: frame, top bar, stage, toolbar, modals, Render (K6)
	"maps@1":       {dir: "maps@1"},   // the OS maps' tool: tile reader, .orbmap writer, rasteriser (radar-plan §2.4)
	"host@1":       {dir: "host@1"},   // the hosted editor: Orb Manager's page an app's module registers into (theme-editor-kit-plan §8)
	"react@18.3.1": {dir: "vendor", files: []string{"react.production.min.js", "react-dom.production.min.js"}, vendor: true},
	"babel@7.29.0": {dir: "vendor", files: []string{"babel.min.js"}, vendor: true},
	// fonts.css: the design typefaces a bake draws with; ui-fonts.css: the UI faces (Inter, Geist
	// Mono) the editors and the hub's pages wear, never a bake's (Clock Bench phase 1, §3.5)
	"fonts@1": {dir: "vendor", files: []string{"fonts.css", "ui-fonts.css"}, prefix: "fonts/", vendor: true},
	// the stock art a clock editor of v1.9.5 to v1.9.8 asks for (their editor.json names it). Since
	// clock design schema 6 the glass is drawn in code and glass.json lists nothing: kept so those
	// editors, installed beside this hub, still open
	"stock@1": {dir: "stock@1"},
}

// runtimeHas reports whether this binary carries the id, every listed file included.
// A no-vendor build (web/runtime/vendor deleted) lacks the library ids and says so
// rather than serving an editor that will paint nothing.
func runtimeHas(id string) bool {
	e, ok := runtimeCatalog[id]
	if !ok {
		return false
	}
	if len(e.files) == 0 {
		entries, err := fs.ReadDir(webFS, runtimeEmbedDir+"/"+e.dir)
		return err == nil && len(entries) > 0
	}
	for _, f := range e.files {
		if _, err := fs.Stat(webFS, runtimeEmbedDir+"/"+e.dir+"/"+f); err != nil {
			return false
		}
	}
	return true
}

// runtimeIDs lists the ids this hub can serve, sorted, for the refusal sentence.
func runtimeIDs() []string {
	var out []string
	for id := range runtimeCatalog {
		if runtimeHas(id) {
			out = append(out, id)
		}
	}
	sort.Strings(out)
	return out
}

func (s *Server) routesRuntime(mux *http.ServeMux) {
	// Guarded like the editor doors were: the documents that load these are the hub's own
	// frames, which hold the launch token, and nothing else has a reason to ask. The
	// same files are answered on the editor listener too (editororigin.go) for the pages
	// that live there now; this registration stays because tabs.js still loads
	// /runtime/maps@1/orbmap.js from the hub page's own origin.
	mux.Handle("/runtime/", s.requireControl(http.HandlerFunc(s.serveRuntime)))
}

func (s *Server) serveRuntime(w http.ResponseWriter, r *http.Request) {
	rest := strings.TrimPrefix(r.URL.Path, "/runtime/")
	id, rel, ok := strings.Cut(rest, "/")
	e, known := runtimeCatalog[id]
	if !ok || !known || rel == "" || strings.Contains(rel, "..") || strings.HasPrefix(rel, "/") || strings.Contains(rel, "\\") {
		http.Error(w, hubSay("hub.http.not-a-runtime-file"), http.StatusNotFound)
		return
	}
	rel = path.Clean("/" + rel)[1:]
	if len(e.files) > 0 {
		allowed := e.prefix != "" && strings.HasPrefix(rel, e.prefix)
		for _, f := range e.files {
			allowed = allowed || rel == f
		}
		if !allowed {
			http.Error(w, hubSay("hub.http.not-a-file-of-the-runtime", "id", id), http.StatusNotFound)
			return
		}
	}
	data, err := webFS.ReadFile(runtimeEmbedDir + "/" + e.dir + "/" + rel)
	if err != nil {
		http.Error(w, hubSay("hub.http.runtime-file-not-carried", "file", id+"/"+rel), http.StatusNotFound)
		return
	}
	if e.vendor {
		// Third-party bytes at a versioned path never change: cache them hard. The 3 MB
		// of Babel is the file nobody wants to refetch per reload.
		w.Header().Set("Cache-Control", "public, max-age=31536000, immutable")
	} else {
		// The hub's own runtime moves with hub releases inside one major id, so it
		// revalidates: a fresh editor against a heuristically cached baker is the skew
		// the old composer route shipped once (2026-10-21).
		w.Header().Set("Cache-Control", "no-cache")
	}
	if mt := mime.TypeByExtension(path.Ext(rel)); mt != "" {
		w.Header().Set("Content-Type", mt)
	}
	// S2: on the editor listener, an HTML file is a document and gets the fetch shim like
	// any other (ruling 33: every document an editor can load signs its own calls). On
	// the control listener the same file is a plain asset of the hub's own page, which
	// already holds the launch token and needs no script handed to it.
	if strings.HasPrefix(w.Header().Get("Content-Type"), "text/html") && editorScopeOf(r) != "" {
		data = s.editorDoc(editorScopeOf(r), data)
	}
	http.ServeContent(w, r, path.Base(rel), time.Unix(0, 0).UTC(), bytes.NewReader(data))
}

// editorRuntimeMissing reads an editor.json and returns the runtime ids it names that
// this hub cannot serve. An entry with no version is an editor built before D43's
// runtime existed (it loads the retired /composer/ paths), and is missing by
// definition. A manifest with no runtime list asks for nothing and passes.
func editorRuntimeMissing(manifest []byte) []string {
	var m struct {
		Runtime []string `json:"runtime"`
	}
	if err := json.Unmarshal(manifest, &m); err != nil {
		return nil
	}
	var missing []string
	for _, id := range m.Runtime {
		if !strings.Contains(id, "@") || !runtimeHas(id) {
			missing = append(missing, id)
		}
	}
	return missing
}

// editorVersions are the two release stamps behind a refusal: the app the orb runs and
// the one on this hub's shelf. Either is "" when it cannot be read.
type editorVersionPair struct{ orb, hub string }

func (s *Server) editorVersions(ip, slug string) editorVersionPair {
	var v editorVersionPair
	// An empty ip, or the hub door's own key, names no board: the hub carries this editor
	// itself, so there is no release on an orb to read and — the point of the rule — no dial
	// to make from a hub whose fleet is empty.
	if ip != "" && ip != hubEditorIP {
		if row := s.installedRow(ip, slug); row != nil {
			v.orb = row.Version
		}
	}
	if lib := s.library(); lib != nil {
		// The hub's own copy, from either layer: an app that ships in memory has a hub
		// version too, and the editor's "the hub holds X" line would otherwise go blank for
		// exactly the apps that are always there.
		if body, err := lib.Container(slug); err == nil {
			if c, err := orbnet.ParseApp(body); err == nil {
				v.hub = c.Version
			}
		}
	}
	return v
}

// runtimeMissingSentence is the one line that names an editor's runtime problem: the ids
// it asks for and the ids this binary carries. runtimeRefused answers it to a browser and
// `orb-manager extract-editors` writes it into a report, so a site's release pull and the
// hub's own refusal cannot drift apart.
func runtimeMissingSentence(slug string, missing []string) string {
	return runtimeMissing(slug, missing).Error()
}

// runtimeMissing is that line as the hub's words.
func runtimeMissing(slug string, missing []string) *hubRefusal {
	return refuse("hub.refuse.editor-runtime-missing", "app", slug,
		"needs", strings.Join(missing, ", "), "carries", strings.Join(runtimeIDs(), ", "))
}

// hubHTML is a sentence of the hub's words written into a page the hub serves whole: the
// entry's text with &, < and > escaped, each var's value HTML-escaped as fmt prints it, and the
// vars named in html written as the markup they are (a <code> or <b> the sentence wraps round a
// value), so the words hold the sentence and the page keeps its markup.
func hubHTML(r *hubRefusal, html map[string]string) string {
	marks := map[string]any{}
	for k := range r.Vars {
		marks[k] = "\ue000" + k + "\ue001"
	}
	for k := range html {
		marks[k] = "\ue000" + k + "\ue001"
	}
	text := hubHTMLText.Replace(hubSentence(r.Code, marks))
	return hubHTMLMark.ReplaceAllStringFunc(text, func(m string) string {
		k := m[len("\ue000") : len(m)-len("\ue001")]
		if h, ok := html[k]; ok {
			return h
		}
		return template.HTMLEscapeString(fmt.Sprint(r.Vars[k]))
	})
}

var (
	hubHTMLText = strings.NewReplacer("&", "&amp;", "<", "&lt;", ">", "&gt;")
	hubHTMLMark = regexp.MustCompile("\ue000[a-z]+\ue001")
	// a sentence in a script's single-quoted string literal
	hubJSText = strings.NewReplacer(`\`, `\\`, `'`, `\'`, "\n", `\n`, "<", `\x3c`)
)

// runtimeRefused answers an editor this hub cannot run: a page for the frame, JSON for
// anything else. When the cause is an orb running an older release of the app than the
// hub's shelf carries — the ordinary case after a hub update — the page says so in those
// words and offers the fix: a button that asks the hub page (the frame's parent) to run
// the Apps face's own Update for this app on this orb, then reopen the editor.
func runtimeRefused(w http.ResponseWriter, r *http.Request, slug string, missing []string, v editorVersionPair) {
	said := runtimeMissing(slug, missing)
	sentence := said.Error()
	cmp, comparable := orbnet.AppVersionCompare(v.hub, v.orb)
	orbOlder := comparable && cmp > 0
	w.Header().Set("Cache-Control", "no-store")
	if strings.Contains(r.Header.Get("Accept"), "text/html") {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.WriteHeader(http.StatusConflict)
		// The frame fills the hub window (D43 §4.2), so this page wears the hub's look: the
		// one token set and its UI faces, light or dark as the hub's ?ui= says (ui@1/theme.js),
		// and carries its own way back: the editor's back arrow is not here to press.
		// §ED1: that arrow's destination token is deliberately absent from this page's close.
		// A refusal opened no editor, so there is no view to return to and nothing for a
		// destination to mean; the hub's validator reads a close with no token as exactly the
		// close it always was — hide the pane, re-read the list, leave the page where it stood.
		css := `<link rel="stylesheet" href="/runtime/ui@1/tokens.css"><link rel="stylesheet" href="/runtime/fonts@1/ui-fonts.css">` +
			`<script src="/runtime/ui@1/theme.js"></script>` +
			`<style>body{font:15px/1.5 var(--sans);margin:0;padding:2rem;background:var(--bg);color:var(--fg);max-width:720px}` +
			`code{font-family:var(--mono);background:var(--well);border:1px solid var(--line);padding:.1em .3em;border-radius:var(--r)}` +
			`button{margin:1rem .5rem 0 0;padding:.55em 1.2em;background:var(--prim);color:var(--prim-fg);border:1px solid var(--prim);border-radius:var(--r);font:inherit;cursor:pointer}` +
			`button:focus-visible{outline:2px solid var(--focus);outline-offset:2px}` +
			`button.back{background:none;color:var(--fg);border-color:var(--line-2)}button[disabled]{opacity:.6;cursor:default}.why{color:var(--mut);font-size:13px;margin-top:1.5rem}</style>`
		// '*': the hub page is on another origin (S2); it checks source and origin itself
		back := `<button class="back" onclick="try{parent.postMessage({type:'theme.close'},'*')}catch(e){}">` +
			hubHTML(refuse("hub.http.editor-back-to-themes"), nil) + `</button>`
		if orbOlder {
			esc := template.HTMLEscapeString
			// '*': the hub page is on another origin (S2); it checks source and origin itself
			_, _ = fmt.Fprintf(w, `<!doctype html><meta charset="utf-8"><title>%[1]s</title>%[4]s`+
				`<h1>%[2]s</h1>`+
				`<p>%[3]s</p>`+
				`<button id="u">%[5]s</button>%[7]s<p id="s"></p>`+
				`<p class="why">%[8]s</p>`+
				`<script>document.getElementById('u').onclick=function(){this.disabled=true;`+
				`document.getElementById('s').textContent='%[9]s';`+
				`try{parent.postMessage({type:'theme.update',app:%[6]q},'*');}catch(e){document.getElementById('s').textContent='%[10]s';}};</script>`,
				hubHTML(refuse("hub.http.editor-update-title", "app", slug), nil),
				hubHTML(refuse("hub.http.editor-orb-app-older", "app", slug), nil),
				hubHTML(refuse("hub.http.editor-orb-runs-hub-has"), map[string]string{
					"orb": "<b>" + esc(slug) + " " + esc(v.orb) + "</b>", "hub": "<b>" + esc(slug) + " " + esc(v.hub) + "</b>"}),
				css,
				hubHTML(refuse("hub.http.editor-update-on-this-orb", "app", slug), nil),
				slug, back,
				hubHTML(refuse("hub.http.editor-why"), map[string]string{"why": "<code>" + esc(sentence) + "</code>"}),
				hubJSText.Replace(hubSay("hub.http.editor-asking-the-hub-to-update")),
				hubJSText.Replace(hubSay("hub.http.editor-hub-page-did-not-answer")))
			return
		}
		_, _ = fmt.Fprintf(w, `<!doctype html><meta charset="utf-8"><title>%s</title>%s`+
			`<h1>%s</h1><p><code>%s</code>.</p>`+
			`<p>%s</p>%s`,
			hubHTML(refuse("hub.http.editor-needs-a-newer-hub-or-app"), nil), css,
			hubHTML(refuse("hub.http.editor-and-hub-do-not-match"), nil), template.HTMLEscapeString(sentence),
			hubHTML(refuse("hub.http.editor-runtime-how-to-match"), map[string]string{"at": "<code>@</code>"}), back)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusConflict)
	_, _ = fmt.Fprintf(w, `{"ok":false,"error":%q,"missing":%s,"orb_version":%q,"hub_version":%q,"code":%q,"vars":%s}`,
		sentence, mustJSON(missing), v.orb, v.hub, said.Code, mustJSON(said.Vars))
}

func mustJSON(v any) string {
	b, _ := json.Marshal(v)
	return string(b)
}
