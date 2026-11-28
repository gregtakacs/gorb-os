package main

// v1.9.8 (owner 2026-11-28): Undo replace. The app's unsaved slot is ONE design; starting a new
// design after "Replace it" overwrote it, and greg lost a 41-step design that way. The hub now
// keeps the replaced slot beside it for 24 hours, the shape the site keeps
// (docs/specs/v198-undo-replace-site.md), so the kit's Undo and its start screen's "Bring back the
// design you replaced" work the same under either host:
//
//	<library root>/designs/<app>/.previous.journal/   the replaced slot whole (journal.json,
//	                                                   anchor.orbdesign, art/, jrev) and `expires`
//
//	POST /api/library/journal/set-aside?app=     the unsaved slot (when it holds steps) becomes the
//	                                              previous one, replacing any, for 24 h; the unsaved
//	                                              slot ends (its jrev moves on). {jrev, previous}
//	POST /api/library/journal/bring-back?app=    the previous slot becomes the unsaved one (its jrev
//	                                              moved on), and an unsaved slot with steps becomes the
//	                                              previous one for 24 h, so a bring-back loses nothing.
//	                                              {jrev, steps, at, previous}; 404 no-previous
//	GET  /api/library/journal?app=&previous=1    the previous slot in the unsaved slot's shape, with
//	                                              slot "previous" and expires (ms); none once expired
//
// Every door takes journalMu, like the journal's own; an expired slot is removed when it is read.

import (
	"encoding/json"
	"errors"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

const (
	journalPreviousDir = ".previous.journal"
	journalExpiresFile = "expires"
	journalPreviousTTL = 24 * time.Hour
)

// journalNow is the clock the previous slot's expiry reads (a test sets it).
var journalNow = time.Now

func journalPrevious(designs string) string { return filepath.Join(designs, journalPreviousDir) }

// previousExpires is the slot's expiry in unix ms, 0 when it has none that reads.
func previousExpires(dir string) int64 {
	b, err := os.ReadFile(filepath.Join(dir, journalExpiresFile))
	if err != nil {
		return 0
	}
	n, err := strconv.ParseInt(strings.TrimSpace(string(b)), 10, 64)
	if err != nil || n <= 0 {
		return 0
	}
	return n
}

// previousHead is the live previous slot's head and expiry, or nil (none, or expired: then gone).
// The caller holds journalMu.
func previousHead(designs string) (*JournalHead, int64) {
	dir := journalPrevious(designs)
	exp := previousExpires(dir)
	if exp <= journalNow().UnixMilli() {
		_ = os.RemoveAll(dir)
		return nil, 0
	}
	h, err := readJournalHead(dir)
	if err != nil || h == nil || h.Steps == 0 {
		_ = os.RemoveAll(dir)
		return nil, 0
	}
	return h, exp
}

func previousOut(h *JournalHead, exp int64) any {
	if h == nil {
		return nil
	}
	return map[string]any{"steps": h.Steps, "at": h.At, "expires": exp, "from": h.Anchor.From}
}

// moveSlot moves a slot's files (the journal, its anchor copy, its art) from one folder to
// another, writing jrev beside them; the folder moved from keeps its own jrev file.
func moveSlot(from, to string, jrev int64) error {
	if err := os.MkdirAll(to, 0o755); err != nil {
		return err
	}
	for _, f := range []string{journalFile, journalAnchorFile, journalArtDir} {
		if err := os.Rename(filepath.Join(from, f), filepath.Join(to, f)); err != nil && !errors.Is(err, os.ErrNotExist) {
			return err
		}
	}
	return writeFileAtomic(filepath.Join(to, journalJrevFile), []byte(strconv.FormatInt(jrev, 10)))
}

// restamp writes jrev into a slot's journal.json (the head reader holds it to the jrev file).
func restamp(dir string, jrev int64) error {
	p := filepath.Join(dir, journalFile)
	b, err := os.ReadFile(p)
	if err != nil {
		return err
	}
	var m map[string]json.RawMessage
	if err := json.Unmarshal(b, &m); err != nil {
		return err
	}
	m["jrev"] = json.RawMessage(strconv.FormatInt(jrev, 10))
	out, err := json.Marshal(m)
	if err != nil {
		return err
	}
	if err := writeFileAtomic(p, out); err != nil {
		return err
	}
	return writeFileAtomic(filepath.Join(dir, journalJrevFile), []byte(strconv.FormatInt(jrev, 10)))
}

func stampExpiry(dir string) (int64, error) {
	exp := journalNow().Add(journalPreviousTTL).UnixMilli()
	return exp, writeFileAtomic(filepath.Join(dir, journalExpiresFile), []byte(strconv.FormatInt(exp, 10)))
}

// unsavedOnly refuses a name: the previous slot is the unsaved slot's alone.
func (s *Server) unsavedOnly(w http.ResponseWriter, r *http.Request) (string, bool) {
	if r.Method != http.MethodPost {
		http.Error(w, hubSay("hub.http.post-only"), http.StatusMethodNotAllowed)
		return "", false
	}
	_, designs, name, ok := s.journalSlot(w, r)
	if !ok {
		return "", false
	}
	if name != "" {
		s.journalErr(w, jrefuse(http.StatusBadRequest, "bad", "journal.previous-unsaved-only"))
		return "", false
	}
	return designs, true
}

func (s *Server) handleJournalSetAside(w http.ResponseWriter, r *http.Request) {
	designs, ok := s.unsavedOnly(w, r)
	if !ok {
		return
	}
	journalMu.Lock()
	defer journalMu.Unlock()
	uns := journalDir(designs, "")
	head, err := readJournalHead(uns)
	if err != nil || head == nil || head.Steps == 0 {
		// nothing to keep (none, ended, or one that does not read): the previous slot stands
		ph, exp := previousHead(designs)
		s.jsonOK(w, map[string]any{"jrev": journalJrev(uns), "previous": previousOut(ph, exp)})
		return
	}
	prev := journalPrevious(designs)
	if err := os.RemoveAll(prev); err != nil {
		s.journalErr(w, jrefuse(http.StatusInternalServerError, "disk", "journal.previous-not-moved", "why", err.Error()))
		return
	}
	if err := moveSlot(uns, prev, head.Jrev); err != nil {
		s.journalErr(w, jrefuse(http.StatusInternalServerError, "disk", "journal.previous-not-moved", "why", err.Error()))
		return
	}
	exp, err := stampExpiry(prev)
	if err != nil {
		s.journalErr(w, jrefuse(http.StatusInternalServerError, "disk", "journal.previous-not-moved", "why", err.Error()))
		return
	}
	jrev, err := endJournal(designs, "")
	if err != nil {
		s.journalErr(w, jrefuse(http.StatusInternalServerError, "disk", "journal.not-removed", "why", err.Error()))
		return
	}
	s.jsonOK(w, map[string]any{"jrev": jrev, "previous": previousOut(head, exp)})
}

func (s *Server) handleJournalBringBack(w http.ResponseWriter, r *http.Request) {
	designs, ok := s.unsavedOnly(w, r)
	if !ok {
		return
	}
	journalMu.Lock()
	defer journalMu.Unlock()
	ph, _ := previousHead(designs)
	if ph == nil {
		s.journalErr(w, jrefuse(http.StatusNotFound, "no-previous", "journal.no-previous"))
		return
	}
	disk := func(err error) bool {
		if err == nil {
			return false
		}
		s.journalErr(w, jrefuse(http.StatusInternalServerError, "disk", "journal.previous-not-moved", "why", err.Error()))
		return true
	}
	uns, prev := journalDir(designs, ""), journalPrevious(designs)
	swap := filepath.Join(designs, ".swap.journal")
	if disk(os.RemoveAll(swap)) {
		return
	}
	cur, _ := readJournalHead(uns)
	if cur != nil && cur.Steps > 0 {
		if disk(moveSlot(uns, swap, cur.Jrev)) {
			return
		}
	} else {
		cur = nil
	}
	next := journalJrev(uns) + 1
	if disk(moveSlot(prev, uns, next)) || disk(restamp(uns, next)) {
		return
	}
	var newPrev *JournalHead
	var exp int64
	if cur != nil {
		if disk(os.RemoveAll(prev)) || disk(os.Rename(swap, prev)) {
			return
		}
		var err error
		if exp, err = stampExpiry(prev); disk(err) {
			return
		}
		newPrev = cur
	} else if disk(os.RemoveAll(prev)) {
		return
	}
	_ = os.RemoveAll(swap)
	s.jsonOK(w, map[string]any{"jrev": next, "steps": ph.Steps, "at": ph.At, "previous": previousOut(newPrev, exp)})
}

// handleJournalPrevious is GET /api/library/journal?previous=1: the previous slot in the unsaved
// slot's shape (head=1 leaves the journal and its art out), with slot "previous" and expires.
func (s *Server) handleJournalPrevious(w http.ResponseWriter, r *http.Request, designs string) {
	journalMu.Lock()
	defer journalMu.Unlock()
	out := map[string]any{"store": journalStore, "slot": "previous", "design": nil, "name": "", "jrev": 0,
		"steps": 0, "bytes": 0, "at": nil, "anchor": nil, "journal": nil, "expires": nil}
	h, exp := previousHead(designs)
	if h == nil {
		s.jsonOK(w, out)
		return
	}
	dir := journalPrevious(designs)
	out["jrev"], out["steps"], out["at"], out["expires"] = h.Jrev, h.Steps, h.At, exp
	if r.URL.Query().Get("head") != "1" {
		if body, err := os.ReadFile(filepath.Join(dir, journalFile)); err == nil {
			out["journal"] = json.RawMessage(body)
			out["bytes"] = len(body)
		}
	}
	s.jsonOK(w, out)
}
