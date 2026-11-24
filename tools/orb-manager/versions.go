package main

// Y1a (clock-yes-items-design §2, item 19): named versions on the hub.
//
// A library entry (K10: one name, one entry) keeps at most ten versions IN TOTAL, pinned ones
// included (owner, 2026-11-22, Q11: "10 in total, pinned ones included, everywhere"). They hang
// under the entry, in <designs>/<app>/<stem>.versions/ beside its draft file, and are never
// entries themselves, so the Themes tab and the library's listing are unchanged:
//
//	<stem>.versions/index.json   {next, versions: [{n, label, pinned, at, appVersion, by, sum}]}
//	<stem>.versions/<n>.orbdesign  the design document as it was then (art inline, as drafts are)
//
// Two things make a version. An explicit save (/api/design/save) or a send (a kept theme,
// keepTheme with fold) keeps an unnamed one; "Save this version" (the design save with
// &version=named, or /api/library/version/save) keeps a named, pinned one. The journal's own
// routes never make one. When an eleventh would be made the oldest unpinned is dropped; when
// every one left is pinned an unnamed version is simply not made (the save itself stands) and a
// named one is refused in words. Numbers are never reused within an entry: index.json carries
// the next one. Everything here runs under journalMu, the library store's one lock, which every
// save and keep already holds.

import (
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"
)

// versionsKept is the rule's ten: every version, pinned ones included.
const versionsKept = 10

// versionLabelMax is how long a version's label may be, in characters, after cleaning.
const versionLabelMax = 60

const versionsIndexFile = "index.json"

// VersionRow is one version as the Versions panel lists it.
type VersionRow struct {
	N          int    `json:"n"`
	Label      string `json:"label"`
	Pinned     bool   `json:"pinned"`
	At         int64  `json:"at"`
	AppVersion string `json:"appVersion"`
	By         string `json:"by"` // save | send | named
	Sum        string `json:"sum"`
	Bytes      int    `json:"bytes"`
	Missing    bool   `json:"missing,omitempty"` // index.json names it, its file is gone
}

type versionIndex struct {
	Next     int          `json:"next"`
	Versions []VersionRow `json:"versions"`
}

// errAllPinned is the rule's refusal: every version kept is pinned, so no new one fits.
var errAllPinned = refuse("hub.refuse.every-version-is-pinned")

// versionsDir is an entry's versions folder, beside its draft file and its journal.
func versionsDir(designs, name string) string {
	return filepath.Join(designs, strings.TrimSuffix(designFile(name), ".orbdesign")+".versions")
}

func versionFile(dir string, n int) string {
	return filepath.Join(dir, strconv.Itoa(n)+".orbdesign")
}

// readVersions reads an entry's index: an empty one when the entry has never kept a version.
// A file the index names that is no longer on disk is listed as missing.
func readVersions(dir string) (*versionIndex, error) {
	ix := &versionIndex{Next: 1, Versions: []VersionRow{}}
	b, err := os.ReadFile(filepath.Join(dir, versionsIndexFile))
	if errors.Is(err, os.ErrNotExist) {
		return ix, nil
	}
	if err != nil {
		return nil, err
	}
	if err := json.Unmarshal(b, ix); err != nil {
		return nil, err
	}
	if ix.Versions == nil {
		ix.Versions = []VersionRow{}
	}
	top := 0
	for i := range ix.Versions {
		v := &ix.Versions[i]
		if v.N > top {
			top = v.N
		}
		_, err := os.Stat(versionFile(dir, v.N))
		v.Missing = errors.Is(err, os.ErrNotExist)
	}
	if ix.Next <= top {
		ix.Next = top + 1 // an index edited by hand never hands a number out twice
	}
	return ix, nil
}

func writeVersions(dir string, ix *versionIndex) error {
	rows := make([]VersionRow, len(ix.Versions))
	copy(rows, ix.Versions)
	for i := range rows {
		rows[i].Missing = false
	}
	b, err := json.MarshalIndent(versionIndex{Next: ix.Next, Versions: rows}, "", " ")
	if err != nil {
		return err
	}
	return writeFileAtomic(filepath.Join(dir, versionsIndexFile), b)
}

// designSum is a design's identity for "is this the version I already kept": the document with
// the two members that change on every write and say nothing about the design (made, saved)
// taken out, written with sorted keys. An unreadable body sums as its bytes.
func designSum(body []byte) string {
	var doc map[string]json.RawMessage
	if json.Unmarshal(body, &doc) != nil {
		return sha256Hex(body)
	}
	delete(doc, "made")
	delete(doc, "saved")
	out, err := json.Marshal(doc)
	if err != nil {
		return sha256Hex(body)
	}
	return sha256Hex(out)
}

// cleanVersionLabel is a typed label as it will be kept: every run of characters the library's
// name rule does not allow (a slash, a control character, an emoji) becomes one space, the
// spaces are folded and trimmed, and the result is cut at 60 characters. "" when nothing is left.
func cleanVersionLabel(raw string) string {
	var b strings.Builder
	gap := false
	for _, r := range raw {
		ok := (r >= 'A' && r <= 'Z') || (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9') || r == '.' || r == '_' || r == '-'
		if !ok {
			gap = true
			continue
		}
		if gap && b.Len() > 0 {
			b.WriteByte(' ')
		}
		gap = false
		b.WriteRune(r)
		if utf8.RuneCountInString(b.String()) >= versionLabelMax {
			break
		}
	}
	return strings.TrimSpace(b.String())
}

// makeRoom drops the oldest unpinned versions until a new one fits under the ten, or answers
// errAllPinned when the pinned ones alone fill them. The files of the dropped ones go too.
func makeRoom(dir string, ix *versionIndex) error {
	for len(ix.Versions) >= versionsKept {
		old := -1
		for i, v := range ix.Versions {
			if !v.Pinned && (old < 0 || v.N < ix.Versions[old].N) {
				old = i
			}
		}
		if old < 0 {
			return errAllPinned
		}
		_ = os.Remove(versionFile(dir, ix.Versions[old].N))
		ix.Versions = append(ix.Versions[:old], ix.Versions[old+1:]...)
	}
	return nil
}

// versionRoomFor says, without changing anything, whether a new version would fit: nil, or
// errAllPinned. A named save asks it before it writes the design, so a refused "Save this
// version" leaves the entry exactly as it was.
func versionRoomFor(dir string) error {
	ix, err := readVersions(dir)
	if err != nil {
		return refuse("hub.refuse.versions-unreadable", "why", err.Error())
	}
	pinned := 0
	for _, v := range ix.Versions {
		if v.Pinned {
			pinned++
		}
	}
	if pinned >= versionsKept {
		return errAllPinned
	}
	return nil
}

// addVersion keeps body as an entry's next version. label "" is an unnamed version (by save or
// send) and is not made when it repeats the newest version's design; a label is a named one,
// pinned. The caller holds journalMu. It answers the row kept, or nil when none was made.
func addVersion(designs, name string, body []byte, by, label string) (*VersionRow, error) {
	dir := versionsDir(designs, name)
	ix, err := readVersions(dir)
	if err != nil {
		return nil, refuse("hub.refuse.versions-unreadable", "why", err.Error())
	}
	sum := designSum(body)
	if label == "" && len(ix.Versions) > 0 {
		newest := ix.Versions[0]
		for _, v := range ix.Versions {
			if v.N > newest.N {
				newest = v
			}
		}
		if newest.Sum == sum && !newest.Missing {
			return nil, nil // the send after its own save: the design kept already
		}
	}
	if err := makeRoom(dir, ix); err != nil {
		return nil, err
	}
	var h designHead
	_ = json.Unmarshal(body, &h)
	n := ix.Next
	row := VersionRow{N: n, At: time.Now().UnixMilli(), AppVersion: h.AppVersion, By: by, Sum: sum, Bytes: len(body)}
	if label != "" {
		row.Label, row.Pinned, row.By = label, true, "named"
	}
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return nil, refuse("hub.refuse.version-not-written", "why", err.Error())
	}
	if err := writeFileAtomic(versionFile(dir, n), body); err != nil {
		return nil, refuse("hub.refuse.version-not-written", "why", err.Error())
	}
	ix.Next = n + 1
	ix.Versions = append([]VersionRow{row}, ix.Versions...)
	if err := writeVersions(dir, ix); err != nil {
		_ = os.Remove(versionFile(dir, n))
		return nil, refuse("hub.refuse.version-not-written", "why", err.Error())
	}
	return &row, nil
}

// removeVersions takes an entry's versions away whole: the entry left the library.
func removeVersions(designs, name string) error {
	if designs == "" {
		return nil
	}
	return os.RemoveAll(versionsDir(designs, name))
}

func (s *Server) routesVersions(mux *http.ServeMux) {
	mux.Handle("/api/library/versions", s.requireControl(http.HandlerFunc(s.handleVersions)))
	mux.Handle("/api/library/version/save", s.requireControl(http.HandlerFunc(s.handleVersionSave)))
	mux.Handle("/api/library/version/get", s.requireControl(http.HandlerFunc(s.handleVersionGet)))
	mux.Handle("/api/library/version/label", s.requireControl(http.HandlerFunc(s.handleVersionLabel)))
	mux.Handle("/api/library/version/put", s.requireControl(http.HandlerFunc(s.handleVersionPut)))
	mux.Handle("/api/library/version/delete", s.requireControl(http.HandlerFunc(s.handleVersionDelete)))
}

// versionEntry reads ?app= and ?name= the way every version door needs them.
func (s *Server) versionEntry(w http.ResponseWriter, r *http.Request, post bool) (designs, name string, ok bool) {
	if post && r.Method != http.MethodPost {
		http.Error(w, hubSay("hub.http.post-only"), http.StatusMethodNotAllowed)
		return "", "", false
	}
	_, designs, ok = s.designApp(w, r)
	if !ok {
		return "", "", false
	}
	name, err := designName(r.URL.Query().Get("name"))
	if err != nil {
		s.jsonErrOf(w, err)
		return "", "", false
	}
	return designs, name, true
}

// versionN reads ?n= and finds it in the index: its position, or the refusal answered.
func (s *Server) versionN(w http.ResponseWriter, r *http.Request, ix *versionIndex, name string) (int, bool) {
	raw := r.URL.Query().Get("n")
	n, err := strconv.Atoi(raw)
	if err != nil || n < 1 || strconv.Itoa(n) != raw {
		s.jsonErrOf(w, refuse("hub.refuse.expected-shape", "shape", "?n=<version number>"))
		return 0, false
	}
	for i, v := range ix.Versions {
		if v.N == n {
			return i, true
		}
	}
	s.jsonErrOf(w, refuse("hub.refuse.no-such-version", "n", n, "name", name))
	return 0, false
}

// versionAnswer is the index as the panel reads it: newest first, with the rule's cap.
type versionAnswer struct {
	Versions []VersionRow `json:"versions"`
	Cap      int          `json:"cap"`
}

func answerOf(ix *versionIndex) versionAnswer {
	rows := append([]VersionRow{}, ix.Versions...)
	sort.SliceStable(rows, func(i, j int) bool { return rows[i].N > rows[j].N })
	return versionAnswer{Versions: rows, Cap: versionsKept}
}

func (s *Server) handleVersions(w http.ResponseWriter, r *http.Request) {
	designs, name, ok := s.versionEntry(w, r, false)
	if !ok {
		return
	}
	journalMu.Lock()
	defer journalMu.Unlock()
	ix, err := readVersions(versionsDir(designs, name))
	if err != nil {
		s.jsonErrOf(w, refuse("hub.refuse.versions-unreadable", "why", err.Error()))
		return
	}
	s.jsonOK(w, answerOf(ix))
}

// handleVersionSave keeps the entry's newest design (its draft, else its theme's) as a named,
// pinned version. The design on disk is what is kept: the page saves first when it has edits.
func (s *Server) handleVersionSave(w http.ResponseWriter, r *http.Request) {
	designs, name, ok := s.versionEntry(w, r, true)
	if !ok {
		return
	}
	app := r.URL.Query().Get("app")
	journalMu.Lock()
	defer journalMu.Unlock()
	e := s.library().entry(app, name)
	if e == nil {
		s.jsonRefuse(w, refuse("hub.refuse.no-such-entry", "name", name, "app", app), nil)
		return
	}
	body, err := s.library().entryDesign(designs, e, false)
	if err != nil {
		s.jsonErrOf(w, refuse("hub.refuse.nothing-to-keep-as-a-version", "name", name))
		return
	}
	row, err := s.keepNamed(designs, name, body, r.URL.Query().Get("label"))
	if err != nil {
		s.jsonErrOf(w, err)
		return
	}
	s.jsonOK(w, row)
}

// keepNamed keeps body as a named version: the label cleaned, "Version n" when nothing is left.
func (s *Server) keepNamed(designs, name string, body []byte, raw string) (*VersionRow, error) {
	label := cleanVersionLabel(raw)
	if label == "" {
		ix, err := readVersions(versionsDir(designs, name))
		if err != nil {
			return nil, refuse("hub.refuse.versions-unreadable", "why", err.Error())
		}
		label = hubSay("hub.line.version-default-label", "n", ix.Next)
	}
	return addVersion(designs, name, body, "named", label)
}

func (s *Server) handleVersionGet(w http.ResponseWriter, r *http.Request) {
	designs, name, ok := s.versionEntry(w, r, false)
	if !ok {
		return
	}
	journalMu.Lock()
	defer journalMu.Unlock()
	dir := versionsDir(designs, name)
	ix, err := readVersions(dir)
	if err != nil {
		s.jsonErrOf(w, refuse("hub.refuse.versions-unreadable", "why", err.Error()))
		return
	}
	i, ok := s.versionN(w, r, ix, name)
	if !ok {
		return
	}
	body, err := os.ReadFile(versionFile(dir, ix.Versions[i].N))
	if err != nil {
		s.jsonErrOf(w, refuse("hub.refuse.version-file-missing", "n", ix.Versions[i].N))
		return
	}
	w.Header().Set("Content-Type", "application/json")
	_, _ = w.Write(body)
}

// handleVersionLabel renames, pins or unpins: &label= renames (naming an unnamed version pins
// it), &pinned=1|0 pins or unpins. At least one of the two.
func (s *Server) handleVersionLabel(w http.ResponseWriter, r *http.Request) {
	designs, name, ok := s.versionEntry(w, r, true)
	if !ok {
		return
	}
	q := r.URL.Query()
	_, hasLabel := q["label"]
	pin := q.Get("pinned")
	if pin != "" && pin != "0" && pin != "1" || !hasLabel && pin == "" {
		s.jsonErrOf(w, refuse("hub.refuse.expected-shape", "shape", "&label=<name> or &pinned=1|0"))
		return
	}
	journalMu.Lock()
	defer journalMu.Unlock()
	dir := versionsDir(designs, name)
	ix, err := readVersions(dir)
	if err != nil {
		s.jsonErrOf(w, refuse("hub.refuse.versions-unreadable", "why", err.Error()))
		return
	}
	i, ok := s.versionN(w, r, ix, name)
	if !ok {
		return
	}
	v := &ix.Versions[i]
	if hasLabel {
		l := cleanVersionLabel(q.Get("label"))
		if l == "" {
			s.jsonErrOf(w, refuse("hub.refuse.a-version-label-needs-a-letter"))
			return
		}
		if v.Label == "" {
			v.Pinned = true
		}
		v.Label = l
	}
	if pin != "" {
		v.Pinned = pin == "1"
	}
	if err := writeVersions(dir, ix); err != nil {
		s.jsonErrOf(w, refuse("hub.refuse.version-not-written", "why", err.Error()))
		return
	}
	s.jsonOK(w, *v)
}

// handleVersionPut is Save over: the version's design replaced by the body, its number, label
// and pin kept.
func (s *Server) handleVersionPut(w http.ResponseWriter, r *http.Request) {
	designs, name, ok := s.versionEntry(w, r, true)
	if !ok {
		return
	}
	app := r.URL.Query().Get("app")
	body, err := io.ReadAll(io.LimitReader(r.Body, designMaxBytes+1))
	if err != nil {
		s.jsonRefuse(w, refuse("hub.refuse.reading-the-design", "why", err.Error()), nil)
		return
	}
	if len(body) > designMaxBytes {
		s.jsonRefuse(w, refuse("hub.refuse.that-design-is-over-the-limit", "mb", designMaxBytes>>20), nil)
		return
	}
	var h designHead
	if json.Unmarshal(body, &h) != nil || h.Format != "wc-design" {
		s.jsonRefuse(w, refuse("hub.refuse.that-is-not-a-design-document"), nil)
		return
	}
	if h.App != "" && h.App != app {
		s.jsonRefuse(w, refuse("hub.refuse.that-design-is-another-apps", "theirs", h.App, "app", app), nil)
		return
	}
	journalMu.Lock()
	defer journalMu.Unlock()
	dir := versionsDir(designs, name)
	ix, err := readVersions(dir)
	if err != nil {
		s.jsonErrOf(w, refuse("hub.refuse.versions-unreadable", "why", err.Error()))
		return
	}
	i, ok := s.versionN(w, r, ix, name)
	if !ok {
		return
	}
	v := &ix.Versions[i]
	if err := writeFileAtomic(versionFile(dir, v.N), body); err != nil {
		s.jsonErrOf(w, refuse("hub.refuse.version-not-written", "why", err.Error()))
		return
	}
	v.At, v.AppVersion, v.Sum, v.Bytes, v.Missing = time.Now().UnixMilli(), h.AppVersion, designSum(body), len(body), false
	if err := writeVersions(dir, ix); err != nil {
		s.jsonErrOf(w, refuse("hub.refuse.version-not-written", "why", err.Error()))
		return
	}
	s.jsonOK(w, *v)
}

func (s *Server) handleVersionDelete(w http.ResponseWriter, r *http.Request) {
	designs, name, ok := s.versionEntry(w, r, true)
	if !ok {
		return
	}
	journalMu.Lock()
	defer journalMu.Unlock()
	dir := versionsDir(designs, name)
	ix, err := readVersions(dir)
	if err != nil {
		s.jsonErrOf(w, refuse("hub.refuse.versions-unreadable", "why", err.Error()))
		return
	}
	i, ok := s.versionN(w, r, ix, name)
	if !ok {
		return
	}
	n := ix.Versions[i].N
	if err := os.Remove(versionFile(dir, n)); err != nil && !errors.Is(err, os.ErrNotExist) {
		s.jsonErrOf(w, refuse("hub.refuse.version-not-written", "why", err.Error()))
		return
	}
	ix.Versions = append(ix.Versions[:i], ix.Versions[i+1:]...)
	if err := writeVersions(dir, ix); err != nil {
		s.jsonErrOf(w, refuse("hub.refuse.version-not-written", "why", err.Error()))
		return
	}
	s.jsonOK(w, answerOf(ix))
}
