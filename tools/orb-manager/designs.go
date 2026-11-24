package main

// theme-editor-kit-plan K9: My designs are files on the hub.
//
// An editor's named designs used to live in the browser's localStorage, where a 5 MB
// quota kept their art out and a cleared profile lost them. The owner's ruling of
// 2026-11-04 moves them to the hub's disk beside the library: <root>/designs/<app>/,
// one .orbdesign per name, art included. A file here is the design document the editor
// writes (the same bytes "Download design file" saves), with one block the hub adds,
// "saved": {name, at, extra}, so the listing can name it without the editor's help and
// "Open a file" still reads it as a design.
//
// A name is the key: saving under a name the app already holds replaces that file, so
// the folder holds one design per name, the way the card holds one theme per name.

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
)

const libDesignsSubdir = "designs"

// designMaxBytes bounds one saved design. Art rides inside (up to 1.5 MB an upload, as
// base64), and a design holding a dozen uploads is the far end of what an author makes.
const designMaxBytes = 64 << 20

var designAppRe = regexp.MustCompile(`^[a-z0-9_-]{1,32}$`)

// designsDir is the app's design folder: under the writable library root, beside apps/
// and themes/, so it lands where an import would and never inside a read-only tree.
func (l *Library) designsDir(app string) string {
	t := l.writableThemesDir()
	if t == "" {
		return ""
	}
	return filepath.Join(filepath.Dir(t), libDesignsSubdir, app)
}

// designName checks a design's name the way the doors that read one need it: what the
// author typed, trimmed, not empty, at most 64 characters. It says nothing about which
// characters a NEW name may hold — that is checkThemeName, asked at the doors that write
// (handleDesignSave and handleLibKeep; themename.go) — because a design an older
// hub accepted must still open, list and forget.
func designName(raw string) (string, error) {
	n := strings.TrimSpace(raw)
	if n == "" {
		return "", refuse("hub.refuse.a-design-needs-a-name")
	}
	if len([]rune(n)) > 64 {
		return "", refuse("hub.refuse.a-design-name-is-at-most-64")
	}
	return n, nil
}

// designFile is the name's file: a readable stem plus a hash of the exact name, so two
// names that fold to one stem ("Big sub", "big-sub") never share a file, and the same
// name always lands on the same one.
func designFile(name string) string {
	var b strings.Builder
	dash := false
	for _, r := range strings.ToLower(name) {
		if (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9') {
			b.WriteRune(r)
			dash = false
		} else if !dash && b.Len() > 0 {
			b.WriteByte('-')
			dash = true
		}
		if b.Len() >= 40 {
			break
		}
	}
	stem := strings.Trim(b.String(), "-")
	if stem == "" {
		stem = "design"
	}
	h := sha256.Sum256([]byte(name))
	return stem + "-" + hex.EncodeToString(h[:4]) + ".orbdesign"
}

// DesignRow is one saved design as the editor lists it.
type DesignRow struct {
	Name       string          `json:"name"`
	At         int64           `json:"at"`
	Bytes      int             `json:"bytes"`
	AppVersion string          `json:"appVersion,omitempty"`
	Made       string          `json:"made,omitempty"`
	Extra      json.RawMessage `json:"extra,omitempty"`
}

type designSaved struct {
	Name  string          `json:"name"`
	At    int64           `json:"at"`
	Extra json.RawMessage `json:"extra,omitempty"`
}

// designHead is the part of a design document the hub reads: the envelope, never the
// app's content past it.
type designHead struct {
	Format     string       `json:"format"`
	App        string       `json:"app"`
	AppVersion string       `json:"appVersion"`
	Made       string       `json:"made"`
	Saved      *designSaved `json:"saved"`
}

func (s *Server) routesDesigns(mux *http.ServeMux) {
	// K10: listing, reading and removing are the library's (libentries.go); a draft is saved here
	mux.Handle("/api/design/save", s.requireControl(http.HandlerFunc(s.handleDesignSave)))
}

// designApp reads ?app= and the folder it names, or answers the refusal itself.
func (s *Server) designApp(w http.ResponseWriter, r *http.Request) (string, string, bool) {
	app := r.URL.Query().Get("app")
	if !designAppRe.MatchString(app) {
		s.jsonErrOf(w, refuse("hub.refuse.expected-shape", "shape", "?app=<slug>"))
		return "", "", false
	}
	dir := s.library().designsDir(app)
	if dir == "" {
		s.jsonRefuse(w, refuse("hub.refuse.no-writable-library-directory"), nil)
		return "", "", false
	}
	return app, dir, true
}

func listDesigns(dir string) ([]DesignRow, error) {
	rows := []DesignRow{}
	entries, err := os.ReadDir(dir)
	if errors.Is(err, os.ErrNotExist) {
		return rows, nil
	}
	if err != nil {
		return nil, sayAs(err, "hub.refuse.designs-folder-unreadable", "dir", dir, "err", err.Error())
	}
	for _, e := range entries {
		if e.IsDir() || filepath.Ext(e.Name()) != ".orbdesign" {
			continue
		}
		body, err := os.ReadFile(filepath.Join(dir, e.Name()))
		if err != nil {
			continue
		}
		var h designHead
		if json.Unmarshal(body, &h) != nil || h.Saved == nil || h.Saved.Name == "" {
			continue // not one the hub filed: a file dropped in by hand has no name to list
		}
		rows = append(rows, DesignRow{Name: h.Saved.Name, At: h.Saved.At, Bytes: len(body),
			AppVersion: h.AppVersion, Made: h.Made, Extra: h.Saved.Extra})
	}
	sort.Slice(rows, func(i, j int) bool { return rows[i].At > rows[j].At })
	return rows, nil
}

// handleDesignSave answers POST /api/design/save?app=&name= with the design document as
// the body. The envelope must be a design of this app; "saved" is the hub's to write.
func (s *Server) handleDesignSave(w http.ResponseWriter, r *http.Request) {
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
	// S3b: a save under a name this app's library has never held chooses that name for
	// the design, the file and (after the first keep) the orb's name field; a save that
	// repeats a name exactly is the same draft written again and keeps the older, wider
	// rules it may have been filed under.
	if err := s.checkNewName(app, name); err != nil {
		s.jsonErrOf(w, err)
		return
	}
	body, err := io.ReadAll(io.LimitReader(r.Body, designMaxBytes+1))
	if err != nil {
		s.jsonRefuse(w, refuse("hub.refuse.reading-the-design", "why", err.Error()), nil)
		return
	}
	if len(body) > designMaxBytes {
		s.jsonRefuse(w, refuse("hub.refuse.that-design-is-over-the-limit", "mb", designMaxBytes>>20), nil)
		return
	}
	var doc map[string]json.RawMessage
	if json.Unmarshal(body, &doc) != nil {
		s.jsonRefuse(w, refuse("hub.refuse.that-is-not-a-design-document"), nil)
		return
	}
	var h designHead
	_ = json.Unmarshal(body, &h)
	if h.Format != "wc-design" {
		s.jsonRefuse(w, refuse("hub.refuse.that-is-not-a-design-document"), nil)
		return
	}
	if h.App != "" && h.App != app {
		s.jsonRefuse(w, refuse("hub.refuse.that-design-is-another-apps", "theirs", h.App, "app", app), nil)
		return
	}
	saved := designSaved{Name: name, At: time.Now().UnixMilli()}
	if h.Saved != nil && len(h.Saved.Extra) > 0 {
		saved.Extra = h.Saved.Extra
	}
	doc["saved"], _ = json.Marshal(saved)
	out, err := json.Marshal(doc)
	if err != nil {
		s.jsonErr(w, err.Error())
		return
	}
	if err := os.MkdirAll(dir, 0o755); err != nil {
		s.jsonRefuse(w, refuse("hub.refuse.the-designs-folder-could-not-be-made", "why", err.Error()), nil)
		return
	}
	// P1-8a: the save and the clear of the entry's journal are one act under the journal's
	// lock, and a save that names the rev it continues is refused when the entry has been
	// saved since (another window, another device): its newer stamp rides on the refusal.
	journalMu.Lock()
	defer journalMu.Unlock()
	if raw := r.URL.Query().Get("rev"); raw != "" {
		rev, err := strconv.ParseInt(raw, 10, 64)
		if err != nil || rev < 0 {
			// the angle brackets' phrase is a sentence of its own, said inside the shape
			s.jsonErrOf(w, refuse("hub.refuse.expected-rev", "what", refuse("hub.refuse.rev-the-save-this-design-continues")))
			return
		}
		if e := s.library().entry(app, name); e != nil && entryRev(e) != rev {
			jr := jrefuse(http.StatusConflict, "saved-elsewhere", "journal.saved-elsewhere-since-opened", "name", name)
			jr.extra = map[string]any{"at": entryRev(e)}
			s.journalErr(w, jr)
			return
		}
	}
	// Y1a: "Save this version" is this save with &version=named&label=: refused before anything
	// is written when every version kept is pinned, so the entry stays exactly as it was
	named := r.URL.Query().Get("version") == "named"
	if named {
		if err := versionRoomFor(versionsDir(dir, name)); err != nil {
			s.jsonErrOf(w, err)
			return
		}
	}
	dest := filepath.Join(dir, designFile(name))
	if err := writeFileAtomic(dest, out); err != nil {
		s.jsonRefuse(w, refuse("hub.refuse.the-design-could-not-be-written", "why", err.Error()), nil)
		return
	}
	if _, err := endJournal(dir, name); err != nil {
		log.Printf("design save: %q saved, but its journal could not be ended: %v", name, err)
	}
	// Y1a: an explicit save keeps the design as a version, unnamed (dropped when every version is
	// pinned: the save stands) or, from "Save this version", named and pinned
	if named {
		_, err = s.keepNamed(dir, name, out, r.URL.Query().Get("label"))
	} else {
		_, err = addVersion(dir, name, out, "save", "")
	}
	if err != nil && err != errAllPinned {
		log.Printf("design save: %q saved, but no version of it was kept: %v", name, err)
	}
	// &unsaved=1: the editor was on the app's unsaved new design, which this save made an entry
	if r.URL.Query().Get("unsaved") == "1" {
		if _, err := endJournal(dir, ""); err != nil {
			log.Printf("design save: %q saved, but the unsaved design's journal could not be ended: %v", name, err)
		}
	}
	s.jsonOK(w, designSaveAnswer{DesignRow: DesignRow{Name: name, At: saved.At, Bytes: len(out), AppVersion: h.AppVersion, Made: h.Made, Extra: saved.Extra},
		Rev: saved.At, DocHash: sha256Hex(out)})
}

// designSaveAnswer is a save's answer: the row, and the anchor the next journal starts on (the
// rev a later save names, the hash of the bytes the library now serves for this name).
type designSaveAnswer struct {
	DesignRow
	Rev     int64  `json:"rev"`
	DocHash string `json:"docHash"`
}
