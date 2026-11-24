package main

// theme-editor-kit-plan K10: one library per app, one entry per name.
//
// The hub's library for an app is its shelf themes (themes/, filed by app and baked name)
// and its drafts (designs/<app>/, filed by name), read together and merged by name. An
// entry is a draft (saved, never baked), a theme (baked, carrying its design), or both: a
// theme with unsent changes. The Themes tab and the editor's Start step list the same
// entries from GET /api/library/entries, so "what is in the library" has one answer.
//
// Keeping a theme folds its draft away (keepTheme), because the theme carries the design;
// a draft saved over a theme's name stays beside it until the next send.

import (
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// LibTheme is an entry's baked half: its shelf file, and what the header and the design say.
type LibTheme struct {
	File      string `json:"file"`
	Stem      string `json:"stem"`
	Bytes     int    `json:"bytes"`
	Serial    uint32 `json:"serial"` // the bake's serial, the word the card's row carries too
	Baked     uint32 `json:"baked"`  // when it was baked, Unix seconds; 0 = the baker did not say
	At        int64  `json:"at"`
	MadeWith  string `json:"made_with,omitempty"` // the design's appVersion
	CanReopen bool   `json:"can_reopen"`          // it carries a design the editor can read
	Stale     string `json:"stale,omitempty"`     // why an orb would refuse it: it needs a rebake
	// SA1 step 3: no provenance on a theme row. The `.orbtheme.origin.json` sidecar an import
	// from the design site used to write is gone with the import, and the `/api/library` payload
	// stopped carrying the same record for the same reason. What a row says is what the shelf
	// says: a file, its bake, and whether the editor can reopen it.
}

// LibEntry is one name in an app's library.
type LibEntry struct {
	Name  string     `json:"name"`
	ID    string     `json:"id,omitempty"` // the card stem the orb files it under, to match a card row by
	State string     `json:"state"`        // draft | theme | changed (a theme with unsent changes)
	At    int64      `json:"at"`           // the newest of the two halves, for ordering
	Draft *DesignRow `json:"draft,omitempty"`
	Theme *LibTheme  `json:"theme,omitempty"`
	// P1-8a: the unsaved changes kept for this entry (journal.go), when there are any
	Journal *JournalHead `json:"journal,omitempty"`
	path    string       // the shelf file, for forget
}

// shelfApp is the app a shelf theme themes: its section slug, or the clock for a theme
// from before sections (FORMAT 2 themed the clock alone).
func shelfApp(t *orbnet.ShelfThemeInfo) string {
	if len(t.Sections) > 0 {
		return t.Sections[0]
	}
	return "clock"
}

// shelfThemes walks one shelf directory and calls fn for each file that is a theme.
func shelfThemes(dir string, fn func(path string, info os.FileInfo, t *orbnet.ShelfThemeInfo)) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return
	}
	for _, e := range entries {
		if e.IsDir() || !strings.EqualFold(filepath.Ext(e.Name()), ".orbtheme") {
			continue
		}
		p := filepath.Join(dir, e.Name())
		body, err := os.ReadFile(p)
		if err != nil {
			continue
		}
		t, err := orbnet.ShelfTheme(body)
		if err != nil {
			continue
		}
		info, _ := e.Info()
		fn(p, info, t)
	}
}

// madeWith reads the release a design names, without reading past its envelope.
func madeWith(design []byte) string {
	var h struct {
		AppVersion string `json:"appVersion"`
	}
	if json.Unmarshal(design, &h) != nil {
		return ""
	}
	return h.AppVersion
}

// entries is app's library: its shelf themes and its drafts, one entry per name, newest first.
func (l *Library) entries(app string) ([]LibEntry, error) {
	byName := map[string]*LibEntry{}
	get := func(n string) *LibEntry {
		if e := byName[n]; e != nil {
			return e
		}
		e := &LibEntry{Name: n}
		byName[n] = e
		return e
	}
	if l.ThemesDir != "" {
		shelfThemes(l.ThemesDir, func(p string, info os.FileInfo, t *orbnet.ShelfThemeInfo) {
			if shelfApp(t) != app {
				return
			}
			e := get(t.Name)
			if e.Theme != nil {
				return // two files under one name: the first listed stands; keepTheme writes one
			}
			th := &LibTheme{File: filepath.Base(p), Stem: strings.TrimSuffix(filepath.Base(p), filepath.Ext(p)),
				Bytes: t.Bytes, Serial: t.Serial, Baked: t.BakedS, CanReopen: t.Design != nil, Stale: t.Stale}
			if info != nil {
				th.At = info.ModTime().UnixMilli()
			}
			if t.Design != nil {
				th.MadeWith = madeWith(t.Design)
			}
			// SA1 step 3: no provenance read here — see LibTheme.
			e.Theme, e.path = th, p
		})
	}
	if dir := l.designsDir(app); dir != "" {
		rows, err := listDesigns(dir)
		if err != nil {
			return nil, err
		}
		for i := range rows {
			e := get(rows[i].Name)
			r := rows[i]
			e.Draft = &r
		}
	}
	out := make([]LibEntry, 0, len(byName))
	for _, e := range byName {
		// a card row the orb refuses carries no name, only its stem: the stem is how the
		// face finds this entry's card copy to offer the fix (a rebake, or this bake)
		e.ID, _ = orbnet.ThemeIDOf(app, e.Name)
		switch {
		case e.Theme != nil && e.Draft != nil:
			e.State = "changed"
		case e.Theme != nil:
			e.State = "theme"
		default:
			e.State = "draft"
		}
		if e.Theme != nil {
			e.At = e.Theme.At
		}
		if e.Draft != nil && e.Draft.At > e.At {
			e.At = e.Draft.At
		}
		if dd := l.designsDir(app); dd != "" {
			if h, err := readJournalHead(journalDir(dd, e.Name)); err == nil && h != nil {
				e.Journal = h
			}
		}
		out = append(out, *e)
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].At != out[j].At {
			return out[i].At > out[j].At
		}
		return out[i].Name < out[j].Name
	})
	return out, nil
}

// entry finds one name in app's library, or nil.
func (l *Library) entry(app, name string) *LibEntry {
	all, err := l.entries(app)
	if err != nil {
		return nil
	}
	for i := range all {
		if all[i].Name == name {
			return &all[i]
		}
	}
	return nil
}

// entryFold finds one name in app's library whichever way its letters are cased. The orb
// files a theme under a stem made from the name's ASCII letters lower-cased, so two
// library entries whose names differ only in case are one card on the device wearing two
// names in the editor. S3b's new-name rule refuses that before it can be filed.
func (l *Library) entryFold(app, name string) *LibEntry {
	all, err := l.entries(app)
	if err != nil {
		return nil
	}
	for i := range all {
		if strings.EqualFold(all[i].Name, name) {
			return &all[i]
		}
	}
	return nil
}

// nameTakenAnswer is the sentence a refused new name comes back with, worded after the
// "no “…” in the … library on this hub" the read doors already use.
func nameTakenAnswer(name, app string) string {
	return refuse("hub.refuse.name-taken-under-another-spelling", "name", name, "app", app).Error()
}

// checkNewName is the rule S3b puts on a name being chosen for the first time: the basic
// characters, and no other name in this app's library that the orb would file under the
// same stem. A name the library already holds exactly is not new — saving over the draft
// you are editing, and re-baking a theme you already own, are the ordinary way an editor
// writes — so an exact repeat answers nil whatever it is spelled with.
func (s *Server) checkNewName(app, name string) error {
	if s.library().entry(app, name) != nil {
		return nil
	}
	if _, err := checkThemeName(name); err != nil {
		return err
	}
	if e := s.library().entryFold(app, name); e != nil {
		return refuse("hub.refuse.name-taken-under-another-spelling", "name", e.Name, "app", app)
	}
	return nil
}

func (s *Server) routesLibraryEntries(mux *http.ServeMux) {
	mux.Handle("/api/library/entries", s.requireControl(http.HandlerFunc(s.handleLibEntries)))
	mux.Handle("/api/library/design", s.requireControl(http.HandlerFunc(s.handleLibDesign)))
	mux.Handle("/api/library/keep", s.requireControl(http.HandlerFunc(s.handleLibKeep)))
	mux.Handle("/api/library/forget", s.requireControl(http.HandlerFunc(s.handleLibForget)))
	s.routesJournal(mux)
}

func (s *Server) handleLibEntries(w http.ResponseWriter, r *http.Request) {
	app, _, ok := s.designApp(w, r)
	if !ok {
		return
	}
	out, err := s.library().entries(app)
	if err != nil {
		s.jsonErrOf(w, err)
		return
	}
	s.jsonOK(w, out)
}

// handleLibDesign answers an entry's newest design: its draft when it has one, else the
// design its theme carries; &from=theme asks for the theme's even beside a draft (Rebake
// all rebakes what was baked, never unsent changes). The body is the design document.
func (s *Server) handleLibDesign(w http.ResponseWriter, r *http.Request) {
	app, dir, ok := s.designApp(w, r)
	if !ok {
		return
	}
	name, err := designName(r.URL.Query().Get("name"))
	if err != nil {
		s.jsonErrOf(w, err)
		return
	}
	e := s.library().entry(app, name)
	if e == nil {
		s.jsonRefuse(w, refuse("hub.refuse.no-such-entry", "name", name, "app", app), nil)
		return
	}
	body, err := s.library().entryDesign(dir, e, r.URL.Query().Get("from") == "theme")
	if err != nil {
		s.jsonErr(w, strings.TrimPrefix(err.Error(), "orbnet: "))
		return
	}
	w.Header().Set("Content-Type", "application/json")
	_, _ = w.Write(body)
}

// handleLibKeep answers POST /api/library/keep?app= with a baked theme as the body: the
// rebake's door, which files the theme on the shelf by name without sending it to an orb.
// It folds the name's draft like any kept theme, unless &fold=0: a rebake replaces the
// baked half of an entry and leaves its unsent changes standing.
func (s *Server) handleLibKeep(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, hubSay("hub.http.post-only"), http.StatusMethodNotAllowed)
		return
	}
	app, _, ok := s.designApp(w, r)
	if !ok {
		return
	}
	body, err := io.ReadAll(io.LimitReader(r.Body, int64(orbnet.MaxThemeUpload)+1))
	if err != nil || len(body) > orbnet.MaxThemeUpload {
		s.jsonRefuse(w, refuse("hub.refuse.that-theme-is-over-what-an-orb-accepts"), nil)
		return
	}
	c, err := orbnet.ContainerName(body)
	if err != nil {
		s.jsonErr(w, strings.TrimPrefix(err.Error(), "orbnet: "))
		return
	}
	if len(c.Sections) == 0 || c.Sections[0] != app {
		s.jsonRefuse(w, refuse("hub.refuse.that-theme-is-not-the-apps", "app", app), nil)
		return
	}
	// S3b: a keep chooses a name for the shelf. A theme arriving under a name the shelf
	// already holds exactly is the rebake it claims to be; a name that is new to the
	// library, or new but for its case, has to clear the character rule first.
	if err := s.checkNewName(app, c.Name); err != nil {
		s.jsonErrOf(w, err)
		return
	}
	dest, err := s.library().keepTheme(body, r.URL.Query().Get("fold") != "0")
	if err != nil {
		s.jsonRefuse(w, refuse("hub.refuse.the-theme-could-not-be-kept", "why", err.Error()), nil)
		return
	}
	ans := map[string]any{"name": c.Name, "file": filepath.Base(dest)}
	if e := s.library().entry(app, c.Name); e != nil {
		ans["rev"] = entryRev(e) // the save the next journal of this name anchors to
	}
	s.jsonOK(w, ans)
}

// handleLibForget answers POST /api/library/forget?app=&name=&what=draft|all: discard a
// theme's unsent changes, or take the whole entry out of the library. No orb is touched.
func (s *Server) handleLibForget(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, hubSay("hub.http.post-only"), http.StatusMethodNotAllowed)
		return
	}
	app, dir, ok := s.designApp(w, r)
	if !ok {
		return
	}
	name, err := designName(r.URL.Query().Get("name"))
	if err != nil {
		s.jsonErrOf(w, err)
		return
	}
	what := r.URL.Query().Get("what")
	if what != "draft" && what != "all" {
		s.jsonErrOf(w, refuse("hub.refuse.forget-what"))
		return
	}
	lib := s.library()
	journalMu.Lock()
	defer journalMu.Unlock()
	e := lib.entry(app, name)
	if e == nil {
		s.jsonRefuse(w, refuse("hub.refuse.no-such-entry", "name", name, "app", app), nil)
		return
	}
	// P1-8a: the entry's unsaved changes go with what they were made on, either way: discarding
	// the draft makes the theme the entry's newest design, which they were not made against
	if err := removeJournal(dir, name); err != nil {
		s.jsonErrOf(w, refuse("hub.refuse.unsaved-changes-not-removed", "why", err.Error()))
		return
	}
	// Y1a: forgetting the whole entry takes its versions with it; Discard changes leaves them
	if what == "all" {
		if err := removeVersions(dir, name); err != nil {
			s.jsonErrOf(w, refuse("hub.refuse.version-not-written", "why", err.Error()))
			return
		}
	}
	if e.Draft != nil {
		if err := os.Remove(filepath.Join(dir, designFile(name))); err != nil && !errors.Is(err, os.ErrNotExist) {
			s.jsonRefuse(w, refuse("hub.refuse.the-draft-could-not-be-removed", "why", err.Error()), nil)
			return
		}
	}
	if what == "all" && e.Theme != nil {
		// SA1 step 2: the whole-erase path drops the theme, and no longer clears an orb-theme
		// ledger entry — the orb-only adoption machinery is gone. Step 3: Drop still takes the
		// theme's legacy provenance sidecar with it, as it takes an app's. The door's answer is
		// unchanged.
		if _, err := lib.Drop("theme", e.Theme.Stem); err != nil {
			s.jsonErrOf(w, err)
			return
		}
	}
	s.jsonOK(w, map[string]any{"name": name, "what": what})
}
