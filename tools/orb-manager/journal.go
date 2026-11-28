package main

// clock-bench-phase1-design §3.6 (P1-8a): the autosave journal's store on the hub.
//
// An editor's session records the undo steps made since an entry's last explicit save as
// pure patches over the design document, and keeps them here, on the hub's disk, never in
// the browser (K9 as amended 2026-11-22). A journal is not an entry, a draft or a version:
// the library lists entries exactly as before, and an entry that has one carries its step
// count. One journal per entry and one "unsaved new design" slot per app, each replaced on
// every write, never a pile:
//
//	<library root>/designs/<app>/<stem>.journal/   journal.json, anchor.orbdesign, art/<sha256>
//	<library root>/designs/<app>/.unsaved.journal/ the same, for a design with no entry yet
//
// listDesigns skips directories, so neither is ever read as a design.
//
// The files are written by a browser and are untrusted: a put is decoded strictly (no
// unknown member at any level), every hash is 64 lower-case hex, every patch path is a
// JSON pointer that cannot name a prototype member, the step chain must link from the base
// to the last step, the art an op references by hash must be in the store, and every size
// is capped. The hub does not apply patches: the session checks each step's before and
// after hashes on replay and stops at the last good one.
//
// The wire shape is the site's (orb-os-net site-journal, design §8.2), so one kit talks to
// either host: the put's body is the journal itself, an unsaved slot's journal carries its
// starting document inline as `anchorDoc` on every write, a clear moves `jrev` on (a window
// still journaling over a save another window made is refused at its next write), a second
// writer is refused 409 with the `jrev` that stands and a journal over a save made since 409
// with the entry's `rev`. The hub alone also takes the art: `upload` inside the journal, the
// bytes of the pictures and sounds it names by hash that the store does not hold yet (the
// site takes none: a journal there names only art the owner's library already holds, ruling
// 42), kept beside the journal and never counted in its caps.
//
// Routes (the editor origin registers the same handlers, scoped to its app):
//
//	GET  /api/library/journal?app=&name=[&head=1]   {design, name, jrev, steps, bytes, at, anchor, journal}
//	                                                and the hub's own: store, art (sha256 -> base64), damaged
//	POST /api/library/journal/put?app=&name=&jrev=  replace it (jrev: the one this window last saw)
//	POST /api/library/journal/clear?app=&name=      end it: the steps go, jrev moves on
//	POST /api/library/journal/set-aside|bring-back?app=  v1.9.8's replaced slot (journal_previous.go)
//
// No name (or an empty one) is the app's unsaved slot. /api/design/save, /api/library/keep and
// a send's shelf keep end the entry's journal under the same lock as their own write
// (/api/design/save with &unsaved=1 ends the unsaved slot's too), so a put racing a save lands
// before it (and is ended) or after it (and is refused); /api/library/forget removes it.

import (
	"bytes"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

const (
	journalStore      = "journal@1"
	journalFormat     = "orb-journal"
	journalUnsavedDir = ".unsaved.journal"
	journalFile       = "journal.json"
	journalAnchorFile = "anchor.orbdesign"
	journalArtDir     = "art"
	journalJrevFile   = "jrev"

	// the owner's caps (2026-11-22, Q12): 2,000 steps and 4 MB of patches. Art is stored by
	// hash beside the journal and not counted.
	journalMaxSteps      = 2000
	journalMaxPatchBytes = 4 << 20
	// journal.json as a whole: the patches plus the base document the first step applies to
	journalMaxFileBytes = 12 << 20
	// an unsaved slot's starting document, as the site bounds it
	journalMaxAnchorDoc = 1 << 20
	journalMaxOpsInStep = 20000
	journalMaxArt       = 256
	journalMaxArtOne    = 16 << 20
	journalMaxArtTotal  = 64 << 20
	journalMaxPathDepth = 64
	journalMaxPathSeg   = 256
	// a put's whole body: the journal, the anchor document of a new unsaved slot, the art it
	// uploads as base64
	journalMaxBody = journalMaxFileBytes + journalMaxArtTotal/3*4 + 1<<20
)

// journalMu serialises every journal read and write with the saves that clear one: the one
// writer rule (jrev) and the anchor check are only true under it.
var journalMu sync.Mutex

var (
	journalHexRe       = regexp.MustCompile(`^[0-9a-f]{64}$`)
	journalFromEntry   = regexp.MustCompile(`^(draft|theme)$`)
	journalFromUnsaved = regexp.MustCompile(`^(blank|template:[A-Za-z0-9_.-]{1,64})$`)
	journalVerRe       = regexp.MustCompile(`^[A-Za-z0-9._+-]{1,64}$`)
	journalPrefixRe    = regexp.MustCompile(`^data:[a-z0-9.+-]{1,40}/[a-z0-9.+-]{1,60}(;[a-z0-9._+-]{1,40}=[a-z0-9._+-]{1,40})*;base64$`)
)

type journalAnchor struct {
	Name       string `json:"name"`
	Rev        int64  `json:"rev"`
	DocHash    string `json:"docHash"`
	From       string `json:"from"`
	AppVersion string `json:"appVersion"`
	Schema     int    `json:"schema"`
	BaseHash   string `json:"baseHash"`
}

type journalOp struct {
	Op    string          `json:"op"`
	Path  string          `json:"path"`
	Value json.RawMessage `json:"value,omitempty"`
}

type journalStep struct {
	N      int         `json:"n"`
	At     int64       `json:"at"`
	Before string      `json:"before"`
	After  string      `json:"after"`
	Ops    []journalOp `json:"ops"`
}

type journalArt struct {
	Prefix string `json:"prefix"`
	Size   int64  `json:"size"`
}

// journalDoc is a put's body and journal.json: what the session wrote (its upload taken out),
// and the jrev the hub stamped on it.
type journalDoc struct {
	Format    string                `json:"format"`
	V         int                   `json:"v"`
	App       string                `json:"app"`
	Anchor    journalAnchor         `json:"anchor"`
	Base      json.RawMessage       `json:"base"`
	Steps     []journalStep         `json:"steps"`
	Art       map[string]journalArt `json:"art"`
	At        int64                 `json:"at"`
	AnchorDoc json.RawMessage       `json:"anchorDoc,omitempty"`
	Upload    map[string]string     `json:"upload,omitempty"`
	Jrev      int64                 `json:"jrev,omitempty"`
}

// JournalHead is what a listing and the start screen say about a journal.
type JournalHead struct {
	Anchor journalAnchor `json:"anchor"`
	Steps  int           `json:"steps"`
	At     int64         `json:"at"`
	Jrev   int64         `json:"jrev"`
}

// journalRefusal is a refusal with the HTTP status the session reads it by and a code it
// branches on: the sentence is for a person, the code for the page.
//
// Its sentence is an entry of the kit's words (web/runtime/studio@1/words.en.js, the words every
// editor loads): words names it and vars fills it, and msg is that entry's English, so a caller
// that only prints error reads what it always read and the session draws it in the page's words.
type journalRefusal struct {
	status int
	code   string
	words  string
	vars   map[string]any
	msg    string
	extra  map[string]any
}

func (e *journalRefusal) Error() string { return e.msg }

// MarshalJSON writes a sentence riding inside another's vars as {words, vars}, which the
// session draws in the kit's words as it draws the outer one.
func (e *journalRefusal) MarshalJSON() ([]byte, error) {
	return json.Marshal(map[string]any{"words": e.words, "vars": e.vars})
}

// jrefuse builds a journal refusal from its status, its code, its words key and the key's vars
// as name, value pairs.
func jrefuse(status int, code, words string, kv ...any) *journalRefusal {
	vars := map[string]any{}
	for i := 0; i+1 < len(kv); i += 2 {
		vars[fmt.Sprint(kv[i])] = kv[i+1]
	}
	return &journalRefusal{status: status, code: code, words: words, vars: vars, msg: kitSentence(words, vars)}
}

func (s *Server) journalErr(w http.ResponseWriter, err error) {
	var jr *journalRefusal
	if !errors.As(err, &jr) {
		jr = &journalRefusal{status: http.StatusBadRequest, code: "bad", msg: err.Error()}
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(jr.status)
	out := map[string]any{"ok": false, "error": jr.msg, "code": jr.code}
	if jr.words != "" {
		out["words"], out["vars"] = jr.words, jr.vars
	}
	for k, v := range jr.extra {
		out[k] = v
	}
	_ = json.NewEncoder(w).Encode(out)
}

// journalDir is the slot's folder: the entry's beside its draft file, or the app's unsaved slot.
func journalDir(designs, name string) string {
	if name == "" {
		return filepath.Join(designs, journalUnsavedDir)
	}
	return filepath.Join(designs, strings.TrimSuffix(designFile(name), ".orbdesign")+".journal")
}

// journalSlot reads ?app= and ?name= the way every journal door needs them: an empty or
// missing name is the unsaved slot, any other name must be one designName accepts.
func (s *Server) journalSlot(w http.ResponseWriter, r *http.Request) (app, designs, name string, ok bool) {
	app, designs, ok = s.designApp(w, r)
	if !ok {
		return
	}
	raw := r.URL.Query().Get("name")
	if raw == "" {
		return app, designs, "", true
	}
	n, err := designName(raw)
	if err != nil {
		s.jsonErr(w, err.Error())
		return "", "", "", false
	}
	return app, designs, n, true
}

// entryRev is an entry's save stamp: the stamp of the document that opens, its draft's when it
// has one, else its theme's. A rebake that keeps the draft (fold=0) moves neither.
func entryRev(e *LibEntry) int64 {
	if e.Draft != nil {
		return e.Draft.At
	}
	if e.Theme != nil {
		return e.Theme.At
	}
	return 0
}

// entryDesign is the bytes of an entry's newest design, exactly as /api/library/design
// serves them (fromTheme: the theme's, even beside a draft).
func (l *Library) entryDesign(designs string, e *LibEntry, fromTheme bool) ([]byte, error) {
	if e.Draft != nil && !(fromTheme && e.Theme != nil) {
		return os.ReadFile(filepath.Join(designs, designFile(e.Name)))
	}
	if e.Theme == nil {
		return nil, orbnet.ErrNoDesign
	}
	raw, err := os.ReadFile(e.path)
	if err != nil {
		return nil, err
	}
	t, err := orbnet.ShelfTheme(raw)
	if err != nil {
		return nil, err
	}
	if t.Design == nil {
		return nil, orbnet.ErrNoDesign
	}
	return t.Design, nil
}

// entryAnchor is the anchor an entry stands at now: its rev, and the hash of the bytes its
// newest design is served as. That hash is the docHash a journal names.
func (l *Library) entryAnchor(designs string, e *LibEntry) (int64, string, error) {
	b, err := l.entryDesign(designs, e, false)
	if err != nil {
		return 0, "", err
	}
	return entryRev(e), sha256Hex(b), nil
}

// journalJrev is the slot's jrev: the one the next write must name (0: never written).
func journalJrev(dir string) int64 {
	b, err := os.ReadFile(filepath.Join(dir, journalJrevFile))
	if err != nil {
		return 0
	}
	n, err := strconv.ParseInt(strings.TrimSpace(string(b)), 10, 64)
	if err != nil || n < 0 {
		return 0
	}
	return n
}

// endJournal ends a slot's journal (a save, a keep, a send, the owner's Discard): the steps,
// the anchor copy and the art go, and jrev moves on so a window still writing over them is
// refused. A slot never written stays as it is. The caller holds journalMu; answers the jrev.
func endJournal(designs, name string) (int64, error) {
	if designs == "" {
		return 0, nil
	}
	dir := journalDir(designs, name)
	if _, err := os.Stat(dir); errors.Is(err, os.ErrNotExist) {
		return 0, nil
	}
	next := journalJrev(dir) + 1
	for _, f := range []string{journalFile, journalAnchorFile} {
		if err := os.Remove(filepath.Join(dir, f)); err != nil && !errors.Is(err, os.ErrNotExist) {
			return 0, err
		}
	}
	if err := os.RemoveAll(filepath.Join(dir, journalArtDir)); err != nil {
		return 0, err
	}
	return next, writeFileAtomic(filepath.Join(dir, journalJrevFile), []byte(strconv.FormatInt(next, 10)))
}

// removeJournal takes a slot's folder away whole: its entry left the library.
func removeJournal(designs, name string) error {
	if designs == "" {
		return nil
	}
	return os.RemoveAll(journalDir(designs, name))
}

// readJournalHead reads a slot's head without its patches; nil when there is no journal (none
// written, or ended), an error when there is one that does not read.
func readJournalHead(dir string) (*JournalHead, error) {
	body, err := os.ReadFile(filepath.Join(dir, journalFile))
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	if len(body) > journalMaxFileBytes {
		return nil, jrefuse(http.StatusInternalServerError, "damaged", "journal.head-over-its-size")
	}
	var h struct {
		Format string            `json:"format"`
		Anchor journalAnchor     `json:"anchor"`
		Steps  []json.RawMessage `json:"steps"`
		At     int64             `json:"at"`
		Jrev   int64             `json:"jrev"`
	}
	if err := json.Unmarshal(body, &h); err != nil || h.Format != journalFormat || h.Jrev < 1 || h.Jrev != journalJrev(dir) {
		return nil, jrefuse(http.StatusInternalServerError, "damaged", "journal.head-does-not-read")
	}
	return &JournalHead{Anchor: h.Anchor, Steps: len(h.Steps), At: h.At, Jrev: h.Jrev}, nil
}

// decodeStrict decodes one JSON value into v, refusing unknown members and trailing data.
func decodeStrict(b []byte, v any) error {
	dec := json.NewDecoder(bytes.NewReader(b))
	dec.DisallowUnknownFields()
	if err := dec.Decode(v); err != nil {
		return err
	}
	if dec.More() {
		return errors.New("trailing data")
	}
	if _, err := dec.Token(); err != io.EOF {
		return errors.New("trailing data")
	}
	return nil
}

// journalPathOK says whether p is a JSON pointer a patch may name: "" (the whole document)
// for a replace, else "/"-separated segments, ~0 and ~1 the only escapes, a bounded depth,
// and never a member that is the prototype of an object in the browser that applies it.
func journalPathOK(p string, op string) bool {
	if p == "" {
		return op == "replace"
	}
	if p[0] != '/' || len(p) > journalMaxPathDepth*(journalMaxPathSeg+1) {
		return false
	}
	segs := strings.Split(p[1:], "/")
	if len(segs) > journalMaxPathDepth {
		return false
	}
	for _, s := range segs {
		if len(s) > journalMaxPathSeg {
			return false
		}
		for i := 0; i < len(s); i++ {
			if s[i] == '~' && (i+1 >= len(s) || (s[i+1] != '0' && s[i+1] != '1')) {
				return false
			}
			if s[i] < 0x20 || s[i] == 0x7f {
				return false
			}
		}
		u := strings.ReplaceAll(strings.ReplaceAll(s, "~1", "/"), "~0", "~")
		if u == "__proto__" || u == "constructor" || u == "prototype" {
			return false
		}
	}
	return true
}

// checkJournal holds a journal a browser wrote to the shape and the caps. app and name are
// the slot it was put to; the journal must say the same.
func checkJournal(j *journalDoc, app, name string) error {
	bad := func(words string, kv ...any) error { return jrefuse(http.StatusBadRequest, "bad", words, kv...) }
	if j.Format != journalFormat || j.V != 1 {
		return bad("journal.not-an-orb-journal")
	}
	if j.App != app {
		return bad("journal.not-the-app-s", "app", app)
	}
	a := j.Anchor
	if a.Name != name {
		return bad("journal.names-another-design")
	}
	if (name == "" && !journalFromUnsaved.MatchString(a.From)) || (name != "" && !journalFromEntry.MatchString(a.From)) {
		return bad("journal.bad-start")
	}
	if !journalVerRe.MatchString(a.AppVersion) || a.Schema < 1 || a.Schema > 10000 {
		return bad("journal.bad-editor")
	}
	if !journalHexRe.MatchString(a.BaseHash) {
		return bad("journal.no-base-hash")
	}
	if name == "" {
		if a.Rev != 0 || a.DocHash != "" {
			return bad("journal.unsaved-names-a-save")
		}
	} else if a.Rev <= 0 || !journalHexRe.MatchString(a.DocHash) {
		return bad("journal.no-save")
	}
	if len(j.Base) == 0 || j.Base[0] != '{' {
		return bad("journal.no-base-document")
	}
	// the starting document: an unsaved design's journal carries it on every write, as a
	// design of this app; an entry's never does (its anchor is the entry's save)
	if name != "" && len(j.AnchorDoc) > 0 {
		return bad("journal.entry-carries-a-start")
	}
	if name == "" && len(j.Steps) > 0 && len(j.AnchorDoc) == 0 {
		return bad("journal.unsaved-carries-no-start")
	}
	if len(j.AnchorDoc) > 0 {
		if len(j.AnchorDoc) > journalMaxAnchorDoc {
			return jrefuse(http.StatusRequestEntityTooLarge, "cap", "journal.start-over-1-mb")
		}
		var h designHead
		if j.AnchorDoc[0] != '{' || json.Unmarshal(j.AnchorDoc, &h) != nil || h.Format != "wc-design" || (h.App != "" && h.App != app) {
			return bad("journal.start-not-the-app-s", "app", app)
		}
	}
	if j.At < 0 {
		return bad("journal.bad-time")
	}
	if len(j.Steps) > journalMaxSteps {
		return jrefuse(http.StatusRequestEntityTooLarge, "cap", "journal.over-steps", "max", journalMaxSteps)
	}
	prev, patch := a.BaseHash, 0
	for i := range j.Steps {
		st := &j.Steps[i]
		if st.N != i+1 || st.At < 0 || !journalHexRe.MatchString(st.Before) || !journalHexRe.MatchString(st.After) {
			return bad("journal.bad-step", "step", i+1)
		}
		if st.Before != prev {
			return bad("journal.broken-chain", "step", i+1)
		}
		prev = st.After
		if len(st.Ops) == 0 || len(st.Ops) > journalMaxOpsInStep {
			return bad("journal.no-patch", "step", i+1)
		}
		for _, op := range st.Ops {
			switch op.Op {
			case "add", "replace":
				if len(op.Value) == 0 {
					return bad("journal.op-with-no-value", "op", op.Op, "step", i+1)
				}
			case "remove":
				if len(op.Value) != 0 {
					return bad("journal.remove-with-value", "step", i+1)
				}
			default:
				return bad("journal.bad-op", "step", i+1)
			}
			if !journalPathOK(op.Path, op.Op) {
				return bad("journal.bad-path", "step", i+1)
			}
			patch += len(op.Path) + len(op.Value) + 24
		}
		if patch > journalMaxPatchBytes {
			return jrefuse(http.StatusRequestEntityTooLarge, "cap", "journal.over-changes", "mb", journalMaxPatchBytes>>20)
		}
	}
	if len(j.Art) > journalMaxArt {
		return jrefuse(http.StatusRequestEntityTooLarge, "cap", "journal.over-art", "max", journalMaxArt)
	}
	var total int64
	for h, x := range j.Art {
		if !journalHexRe.MatchString(h) || !journalPrefixRe.MatchString(x.Prefix) || x.Size < 1 || x.Size > journalMaxArtOne {
			return bad("journal.bad-art")
		}
		total += x.Size
	}
	if total > journalMaxArtTotal {
		return jrefuse(http.StatusRequestEntityTooLarge, "cap", "journal.over-art-bytes", "mb", journalMaxArtTotal>>20)
	}
	return nil
}

func (s *Server) routesJournal(mux *http.ServeMux) {
	mux.Handle("/api/library/journal", s.requireControl(http.HandlerFunc(s.handleJournalGet)))
	mux.Handle("/api/library/journal/put", s.requireControl(http.HandlerFunc(s.handleJournalPut)))
	mux.Handle("/api/library/journal/clear", s.requireControl(http.HandlerFunc(s.handleJournalClear)))
	mux.Handle("/api/library/journal/set-aside", s.requireControl(http.HandlerFunc(s.handleJournalSetAside)))
	mux.Handle("/api/library/journal/bring-back", s.requireControl(http.HandlerFunc(s.handleJournalBringBack)))
}

// handleJournalGet answers the slot in the site's shape — {design, name, jrev, steps, bytes, at,
// anchor: {n, rev, docHash} | null, journal | null} — with the hub's own beside it: store, the
// art the journal names (sha256 -> base64), and damaged when the file on disk does not read.
// head=1 leaves the journal and the art out.
func (s *Server) handleJournalGet(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, hubSay("hub.http.get-only"), http.StatusMethodNotAllowed)
		return
	}
	app, designs, name, ok := s.journalSlot(w, r)
	if !ok {
		return
	}
	if name == "" && r.URL.Query().Get("previous") == "1" { // v1.9.8: the replaced slot (journal_previous.go)
		s.handleJournalPrevious(w, r, designs)
		return
	}
	headOnly := r.URL.Query().Get("head") == "1"
	journalMu.Lock()
	defer journalMu.Unlock()
	dir := journalDir(designs, name)
	out := map[string]any{"store": journalStore, "design": nil, "name": "", "jrev": journalJrev(dir),
		"steps": 0, "bytes": 0, "at": nil, "anchor": nil, "journal": nil}
	if name != "" {
		if e := s.library().entry(app, name); e != nil {
			out["name"] = e.Name
			if rev, h, err := s.library().entryAnchor(designs, e); err == nil {
				out["anchor"] = map[string]any{"n": 0, "rev": rev, "docHash": h}
			}
		}
	}
	head, herr := readJournalHead(dir)
	if herr != nil {
		out["damaged"] = herr.Error()
		s.jsonOK(w, out)
		return
	}
	if head == nil {
		s.jsonOK(w, out)
		return
	}
	body, err := os.ReadFile(filepath.Join(dir, journalFile))
	var j journalDoc
	if err == nil {
		err = json.Unmarshal(body, &j)
	}
	if err != nil {
		out["damaged"] = kitSentence("journal.head-does-not-read", nil)
		s.jsonOK(w, out)
		return
	}
	out["steps"], out["bytes"], out["at"] = head.Steps, len(body), head.At
	if headOnly {
		s.jsonOK(w, out)
		return
	}
	art := map[string]string{}
	for h := range j.Art {
		if !journalHexRe.MatchString(h) {
			continue
		}
		b, err := os.ReadFile(filepath.Join(dir, journalArtDir, h))
		if err != nil || sha256Hex(b) != h {
			continue // the session names it missing and stops the replay before the step that needs it
		}
		art[h] = base64.StdEncoding.EncodeToString(b)
	}
	out["journal"] = json.RawMessage(body)
	out["art"] = art
	s.jsonOK(w, out)
}

// handleJournalPut replaces a slot's journal: the body is the journal. ?jrev= is the jrev this
// window last read or wrote (0: it knows of none); one written or ended since by another window
// is refused 409 with the jrev that stands, and an entry's journal over a save made since is
// refused 409 with the entry's rev.
func (s *Server) handleJournalPut(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, hubSay("hub.http.post-only"), http.StatusMethodNotAllowed)
		return
	}
	app, designs, name, ok := s.journalSlot(w, r)
	if !ok {
		return
	}
	seenRaw := r.URL.Query().Get("jrev")
	seen, err := strconv.ParseInt(seenRaw, 10, 64)
	if err != nil || seen < 0 || len(seenRaw) > 15 {
		// the angle brackets' phrase is a sentence of its own, said inside the shape
		s.journalErr(w, jrefuse(http.StatusBadRequest, "bad", "journal.expected-jrev",
			"what", jrefuse(http.StatusBadRequest, "bad", "journal.jrev-the-journals-revision")))
		return
	}
	body, err := io.ReadAll(io.LimitReader(r.Body, journalMaxBody+1))
	if err != nil {
		s.journalErr(w, jrefuse(http.StatusBadRequest, "bad", "journal.reading", "why", err.Error()))
		return
	}
	if len(body) > journalMaxBody {
		s.journalErr(w, jrefuse(http.StatusRequestEntityTooLarge, "cap", "journal.over-the-hub-s-keep"))
		return
	}
	var j journalDoc
	if err := decodeStrict(body, &j); err != nil {
		s.journalErr(w, jrefuse(http.StatusBadRequest, "bad", "journal.not-a-journal"))
		return
	}
	if err := checkJournal(&j, app, name); err != nil {
		s.journalErr(w, err)
		return
	}
	if j.Art == nil {
		j.Art = map[string]journalArt{}
	}
	// the art it uploads: each named by the journal, each the bytes its hash says
	up := map[string][]byte{}
	for h, b64 := range j.Upload {
		x, named := j.Art[h]
		if !named {
			s.journalErr(w, jrefuse(http.StatusBadRequest, "bad", "journal.uploads-unused-art"))
			return
		}
		b, err := base64.StdEncoding.DecodeString(b64)
		if err != nil || int64(len(b)) != x.Size || sha256Hex(b) != h {
			s.journalErr(w, jrefuse(http.StatusBadRequest, "bad", "journal.art-not-its-hash"))
			return
		}
		up[h] = b
	}
	j.Upload = nil

	journalMu.Lock()
	defer journalMu.Unlock()
	lib := s.library()
	dir := journalDir(designs, name)
	have := journalJrev(dir)
	if seen != have {
		jr := jrefuse(http.StatusConflict, "jrev", "journal.another-window")
		jr.extra = map[string]any{"jrev": have}
		s.journalErr(w, jr)
		return
	}
	// the anchor: an entry's journal continues the entry's save as it stands now
	var entryBytes []byte
	if name != "" {
		e := lib.entry(app, name)
		if e == nil {
			s.journalErr(w, jrefuse(http.StatusConflict, "gone", "journal.gone", "name", name, "app", app))
			return
		}
		b, err := lib.entryDesign(designs, e, false)
		if err != nil {
			s.journalErr(w, jrefuse(http.StatusConflict, "gone", "journal.no-design", "name", name))
			return
		}
		if entryRev(e) != j.Anchor.Rev || sha256Hex(b) != j.Anchor.DocHash {
			jr := jrefuse(http.StatusConflict, "saved-elsewhere", "journal.saved-elsewhere", "name", name)
			jr.extra = map[string]any{"rev": entryRev(e)}
			s.journalErr(w, jr)
			return
		}
		entryBytes = b
	}
	// every picture or sound the journal names is in the store once this write lands
	for h := range j.Art {
		if _, ok := up[h]; ok {
			continue
		}
		if fi, err := os.Stat(filepath.Join(dir, journalArtDir, h)); err != nil || fi.Size() != j.Art[h].Size {
			jr := jrefuse(http.StatusBadRequest, "missing-art", "journal.missing-art")
			jr.extra = map[string]any{"missing": h}
			s.journalErr(w, jr)
			return
		}
	}
	j.Jrev = have + 1
	out, err := json.Marshal(&j)
	if err != nil {
		s.journalErr(w, err)
		return
	}
	if len(out) > journalMaxFileBytes {
		s.journalErr(w, jrefuse(http.StatusRequestEntityTooLarge, "cap", "journal.over-the-hub-s-keep"))
		return
	}
	disk := func(what string, err error) bool {
		if err == nil {
			return false
		}
		s.journalErr(w, jrefuse(http.StatusInternalServerError, "disk", what, "why", err.Error()))
		return true
	}
	if disk("journal.disk-folder", os.MkdirAll(filepath.Join(dir, journalArtDir), 0o755)) {
		return
	}
	for h, b := range up {
		if disk("journal.disk-art", writeFileAtomic(filepath.Join(dir, journalArtDir, h), b)) {
			return
		}
	}
	// the anchor copy: the entry's saved bytes, taken at the journal's first write; the unsaved
	// design's starting document, as every write carries it
	if name == "" && len(j.AnchorDoc) > 0 {
		if disk("journal.disk-anchor", writeFileAtomic(filepath.Join(dir, journalAnchorFile), j.AnchorDoc)) {
			return
		}
	} else if _, err := os.Stat(filepath.Join(dir, journalAnchorFile)); name != "" && err != nil {
		if disk("journal.disk-anchor", writeFileAtomic(filepath.Join(dir, journalAnchorFile), entryBytes)) {
			return
		}
	}
	// jrev first: a journal.json whose jrev is not the folder's is one that does not read
	if disk("journal.disk-write", writeFileAtomic(filepath.Join(dir, journalJrevFile), []byte(strconv.FormatInt(j.Jrev, 10)))) {
		return
	}
	if disk("journal.disk-write", writeFileAtomic(filepath.Join(dir, journalFile), out)) {
		return
	}
	// art no step uses any more goes
	if ents, err := os.ReadDir(filepath.Join(dir, journalArtDir)); err == nil {
		for _, e := range ents {
			if _, used := j.Art[e.Name()]; !used {
				_ = os.Remove(filepath.Join(dir, journalArtDir, e.Name()))
			}
		}
	}
	s.jsonOK(w, map[string]any{"jrev": j.Jrev, "steps": len(j.Steps), "bytes": len(out)})
}

// handleJournalClear ends a slot's journal: the owner's Discard. No jrev asked: the owner's
// word wins, and the jrev it moves on to is the answer.
func (s *Server) handleJournalClear(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, hubSay("hub.http.post-only"), http.StatusMethodNotAllowed)
		return
	}
	_, designs, name, ok := s.journalSlot(w, r)
	if !ok {
		return
	}
	journalMu.Lock()
	defer journalMu.Unlock()
	jrev, err := endJournal(designs, name)
	if err != nil {
		s.journalErr(w, jrefuse(http.StatusInternalServerError, "disk", "journal.not-removed", "why", err.Error()))
		return
	}
	s.jsonOK(w, map[string]any{"jrev": jrev})
}
