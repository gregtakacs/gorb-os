package main

import (
	"encoding/json"
	"net/http"
	"testing"
	"time"
)

func journalPost(t *testing.T, s *Server, op, q string) (int, map[string]any) {
	t.Helper()
	rec := rawCall(t, s, http.MethodPost, "/api/library/journal/"+op+"?app=clock"+q, nil)
	var env map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &env); err != nil {
		t.Fatalf("%s: %d %s", op, rec.Code, rec.Body)
	}
	return rec.Code, env
}

func previousGet(t *testing.T, s *Server) map[string]any {
	t.Helper()
	env := designCall(t, s, http.MethodGet, "/api/library/journal?app=clock&previous=1&head=1", nil)
	d, _ := env["data"].(map[string]any)
	if env["ok"] != true || d == nil || d["slot"] != "previous" {
		t.Fatalf("GET previous = %v", env)
	}
	return d
}

// v1.9.8 (owner 2026-11-28): a replaced unsaved design is kept 24 hours and comes back whole.
func TestJournalReplacedUnsavedDesignIsKeptAndComesBack(t *testing.T) {
	s, _, _ := libHub(t)
	now := time.UnixMilli(1_800_000_000_000)
	journalNow = func() time.Time { return now }
	defer func() { journalNow = time.Now }()

	// nothing to set aside: nothing kept, and the unsaved slot's jrev stands
	if code, env := journalPost(t, s, "set-aside", ""); code != 200 || env["data"].(map[string]any)["previous"] != nil {
		t.Fatalf("set-aside of an empty slot: %d %v", code, env)
	}
	if code, env := journalPost(t, s, "bring-back", ""); code != 404 || env["code"] != "no-previous" {
		t.Fatalf("bring-back with nothing kept: %d %v", code, env)
	}
	// the 41-step design greg lost
	if code, env := putJournal(t, s, "", 0, journalBody(t, testJournal("", 0, "", 41), true, true)); code != 200 {
		t.Fatalf("put: %d %v", code, env)
	}
	j1 := jrevOf(t, s, "")
	code, env := journalPost(t, s, "set-aside", "")
	d, _ := env["data"].(map[string]any)
	if code != 200 || d == nil {
		t.Fatalf("set-aside: %d %v", code, env)
	}
	pv, _ := d["previous"].(map[string]any)
	if pv == nil || pv["steps"].(float64) != 41 || int64(pv["expires"].(float64)) != now.Add(24*time.Hour).UnixMilli() {
		t.Fatalf("the replaced slot is not kept 24 h: %v", d)
	}
	if int64(d["jrev"].(float64)) <= j1 || stepsOf(t, s, "") != 0 {
		t.Fatalf("the unsaved slot did not end: jrev %v (was %d), %d steps", d["jrev"], j1, stepsOf(t, s, ""))
	}
	if p := previousGet(t, s); p["steps"].(float64) != 41 {
		t.Fatalf("GET previous: %v", p)
	}
	// a window still writing the replaced design over the new slot is refused (its jrev moved on)
	if code, _ := putJournal(t, s, "", j1, journalBody(t, testJournal("", 0, "", 42), true, true)); code != http.StatusConflict {
		t.Fatalf("a write over the replaced slot's jrev: %d, want 409", code)
	}
	// the new design takes 3 steps; bringing the old one back keeps those as the previous one
	if code, env := putJournal(t, s, "", jrevOf(t, s, ""), journalBody(t, testJournal("", 0, "", 3), true, true)); code != 200 {
		t.Fatalf("the new design's put: %d %v", code, env)
	}
	before := jrevOf(t, s, "")
	code, env = journalPost(t, s, "bring-back", "")
	d, _ = env["data"].(map[string]any)
	if code != 200 || d == nil || d["steps"].(float64) != 41 || int64(d["jrev"].(float64)) <= before {
		t.Fatalf("bring-back: %d %v", code, env)
	}
	if stepsOf(t, s, "") != 41 {
		t.Fatalf("the unsaved slot holds %d steps after the bring-back, want 41", stepsOf(t, s, ""))
	}
	full := journalGet(t, s, "", false)
	if full["damaged"] != nil || full["journal"] == nil || len(full["art"].(map[string]any)) != 1 {
		t.Fatalf("the brought-back slot does not read whole (journal, art): %v", full["damaged"])
	}
	if p := previousGet(t, s); p["steps"].(float64) != 3 {
		t.Fatalf("the new design's 3 steps are not kept as the previous one: %v", p)
	}
	// the store's one-writer rule holds over the brought-back slot
	if code, _ := putJournal(t, s, "", before, journalBody(t, testJournal("", 0, "", 4), true, true)); code != http.StatusConflict {
		t.Fatalf("a write at the jrev before the bring-back: %d, want 409", code)
	}
	if code, env := putJournal(t, s, "", jrevOf(t, s, ""), journalBody(t, testJournal("", 0, "", 42), true, true)); code != 200 {
		t.Fatalf("carrying on with the brought-back design: %d %v", code, env)
	}
	// 24 hours on, the kept slot is gone
	now = now.Add(24*time.Hour + time.Second)
	if p := previousGet(t, s); p["steps"].(float64) != 0 || p["expires"] != nil {
		t.Fatalf("an expired slot still answers: %v", p)
	}
	if code, env := journalPost(t, s, "bring-back", ""); code != 404 || env["code"] != "no-previous" {
		t.Fatalf("bring-back after 24 h: %d %v", code, env)
	}
	// the previous slot is the unsaved slot's alone
	if code, env := journalPost(t, s, "set-aside", "&name=Sectional"); code != 400 {
		t.Fatalf("set-aside of a named entry: %d %v", code, env)
	}
	if code := rawCall(t, s, http.MethodGet, "/api/library/journal/set-aside?app=clock", nil).Code; code != http.StatusMethodNotAllowed {
		t.Fatalf("GET set-aside: %d", code)
	}
}
