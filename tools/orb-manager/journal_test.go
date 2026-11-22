package main

// P1-8a (clock-bench-phase1-design §3.6, §6): the hub's journal store, its routes, the rev
// check on a save, and the clears. The journal files are written by browsers, so most of
// what is here is a refusal: unknown members, broken chains, paths out of the document,
// art under the wrong hash, caps, a second writer, a corrupt file on disk.

import (
	"bytes"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
)

// testArt is a picture a journal references by hash.
var testArt = []byte("a picture the owner uploaded, standing in for its PNG bytes, long enough to be one")

// fakeHash is a stand-in document hash: the hub links steps by these, it never computes them.
func fakeHash(i int) string { return sha256Hex([]byte(fmt.Sprintf("document %d", i))) }

// testJournal is a journal of n steps over a small base, anchored as the arguments say.
func testJournal(name string, rev int64, docHash string, n int) map[string]any {
	steps := []any{}
	for i := 1; i <= n; i++ {
		ops := []any{map[string]any{"op": "replace", "path": "/themeName", "value": fmt.Sprintf("Step %d", i)}}
		if i == 1 {
			ops = append(ops, map[string]any{"op": "add", "path": "/assets/0", "value": map[string]any{"id": "bg-1", "dataUrl": "orb-asset:" + sha256Hex(testArt)}})
		}
		steps = append(steps, map[string]any{"n": i, "at": 1000 + i, "before": fakeHash(i - 1), "after": fakeHash(i), "ops": ops})
	}
	from := "blank"
	if name != "" {
		from = "draft"
	}
	return map[string]any{
		"format": journalFormat, "v": 1, "app": "clock",
		"anchor": map[string]any{"name": name, "rev": rev, "docHash": docHash, "from": from, "appVersion": "v1.2.16", "schema": 3, "baseHash": fakeHash(0)},
		"base":   map[string]any{"themeName": "Untitled clock", "assets": []any{}},
		"steps":  steps,
		"art":    map[string]any{sha256Hex(testArt): map[string]any{"prefix": "data:image/png;base64", "size": len(testArt)}},
		"at":     1000 + n,
	}
}

// journalBody is a put's body: the journal j itself, with its art uploaded (the hub's member),
// and with the starting document an unsaved slot's journal carries on every write.
func journalBody(t *testing.T, j map[string]any, withArt, withAnchor bool) []byte {
	t.Helper()
	put := map[string]any{}
	for k, v := range j {
		put[k] = v
	}
	if withArt {
		put["upload"] = map[string]any{sha256Hex(testArt): base64.StdEncoding.EncodeToString(testArt)}
	}
	if withAnchor {
		put["anchorDoc"] = map[string]any{"format": "wc-design", "schema": 3, "app": "clock", "themeName": "Untitled clock"}
	}
	b, err := json.Marshal(put)
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func journalURL(op, name string, jrev int64) string {
	u := "/api/library/journal"
	if op != "" {
		u += "/" + op
	}
	u += "?app=clock"
	if name != "" {
		u += "&name=" + url.QueryEscape(name)
	}
	if op == "put" {
		u += fmt.Sprintf("&jrev=%d", jrev)
	}
	return u
}

// journalGet reads a slot through the route: the data, or a fatal.
func journalGet(t *testing.T, s *Server, name string, head bool) map[string]any {
	t.Helper()
	u := journalURL("", name, 0)
	if head {
		u += "&head=1"
	}
	env := designCall(t, s, http.MethodGet, u, nil)
	d, _ := env["data"].(map[string]any)
	if env["ok"] != true || d == nil {
		t.Fatalf("GET %s = %v", u, env)
	}
	return d
}

// anchorOf reads an entry's anchor off the journal door, as the session does.
func anchorOf(t *testing.T, s *Server, name string) (int64, string) {
	t.Helper()
	e, _ := journalGet(t, s, name, true)["anchor"].(map[string]any)
	if e == nil {
		t.Fatalf("%q has no anchor", name)
	}
	return int64(e["rev"].(float64)), e["docHash"].(string)
}

func putJournal(t *testing.T, s *Server, name string, jrev int64, body []byte) (int, map[string]any) {
	t.Helper()
	rec := rawCall(t, s, http.MethodPost, journalURL("put", name, jrev), body)
	var env map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &env); err != nil {
		t.Fatalf("put: %d %s", rec.Code, rec.Body)
	}
	return rec.Code, env
}

func saveDraftFor(t *testing.T, s *Server, name, q string) (int, map[string]any) {
	t.Helper()
	rec := rawCall(t, s, http.MethodPost, "/api/design/save?app=clock&name="+url.QueryEscape(name)+q, designDoc(name, "v1.2.16", 10))
	var env map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &env); err != nil {
		t.Fatalf("save: %d %s", rec.Code, rec.Body)
	}
	return rec.Code, env
}

// A journal is put, read back with its art, replaced (never a second one per entry), and
// is never listed as an entry; the entry carries its step count. One unsaved slot per app.
func TestJournalPutReadReplace(t *testing.T) {
	s, _, root := libHub(t)
	if code, env := saveDraftFor(t, s, "Sectional", ""); code != 200 {
		t.Fatalf("save: %v", env)
	}
	rev, dh := anchorOf(t, s, "Sectional")
	if code, env := putJournal(t, s, "Sectional", 0, journalBody(t, testJournal("Sectional", rev, dh, 3), true, false)); code != 200 || env["data"].(map[string]any)["jrev"] != float64(1) {
		t.Fatalf("first put = %d %v", code, env)
	}
	d := journalGet(t, s, "Sectional", false)
	art, _ := d["art"].(map[string]any)
	if b, _ := base64.StdEncoding.DecodeString(fmt.Sprint(art[sha256Hex(testArt)])); !bytes.Equal(b, testArt) {
		t.Errorf("art read back = %v, want the picture's bytes", art)
	}
	var j journalDoc
	raw, _ := json.Marshal(d["journal"])
	if json.Unmarshal(raw, &j) != nil || len(j.Steps) != 3 || j.Jrev != 1 || j.Anchor.Rev != rev {
		t.Errorf("journal read back = %s", raw)
	}
	if code, env := putJournal(t, s, "Sectional", 1, journalBody(t, testJournal("Sectional", rev, dh, 5), false, false)); code != 200 || env["data"].(map[string]any)["jrev"] != float64(2) {
		t.Fatalf("replace = %d %v", code, env)
	}
	dirs, _ := filepath.Glob(filepath.Join(root, "designs", "clock", "*.journal"))
	if len(dirs) != 1 {
		t.Errorf("journal folders = %v, want one for the entry", dirs)
	}
	if _, err := os.Stat(filepath.Join(dirs[0], journalAnchorFile)); err != nil {
		t.Errorf("no anchor copy beside the journal: %v", err)
	}
	if anchor, _ := os.ReadFile(filepath.Join(dirs[0], journalAnchorFile)); sha256Hex(anchor) != dh {
		t.Error("the anchor copy is not the saved document")
	}
	es := entriesOf(t, s, "clock")
	if len(es) != 1 {
		t.Fatalf("entries = %v, want the one design: a journal is never an entry", es)
	}
	rec := rawCall(t, s, http.MethodGet, "/api/library/entries?app=clock", nil)
	if !strings.Contains(rec.Body.String(), `"journal":{`) || !strings.Contains(rec.Body.String(), `"steps":5`) {
		t.Errorf("listing = %s, want the entry carrying its journal's five steps", rec.Body)
	}

	// the unsaved slot: one per app, replaced and never accumulated, needing its start once
	if code, env := putJournal(t, s, "", 0, journalBody(t, testJournal("", 0, "", 2), true, false)); code != 400 {
		t.Errorf("an unsaved slot's first put without its starting document = %d %v, want a refusal", code, env)
	}
	if code, env := putJournal(t, s, "", 0, journalBody(t, testJournal("", 0, "", 2), true, true)); code != 200 {
		t.Fatalf("unsaved put = %d %v", code, env)
	}
	if code, env := putJournal(t, s, "", 1, journalBody(t, testJournal("", 0, "", 4), false, false)); code != 400 {
		t.Errorf("an unsaved slot's write without its starting document = %d %v, want a refusal: it carries it every time", code, env)
	}
	if code, env := putJournal(t, s, "", 1, journalBody(t, testJournal("", 0, "", 4), false, true)); code != 200 {
		t.Fatalf("unsaved replace = %d %v", code, env)
	}
	if h := journalGet(t, s, "", true); h["steps"] != float64(4) || h["jrev"] != float64(2) {
		t.Errorf("unsaved head = %v", h)
	}
	if code, env := putJournal(t, s, "Sectional", 2, journalBody(t, testJournal("Sectional", rev, dh, 1), false, true)); code != 400 {
		t.Errorf("an entry's journal with a starting document of its own = %d %v, want a refusal", code, env)
	}
	if dirs, _ := filepath.Glob(filepath.Join(root, "designs", "clock", "*.journal")); len(dirs) != 2 {
		t.Errorf("journal folders = %v, want the entry's and one unsaved slot", dirs)
	}
	if es := entriesOf(t, s, "clock"); len(es) != 1 {
		t.Errorf("entries = %v: the unsaved slot made an entry", es)
	}
	// clear
	if env := designCall(t, s, http.MethodPost, journalURL("clear", "", 0), nil); env["ok"] != true || env["data"].(map[string]any)["jrev"] != float64(3) {
		t.Fatalf("clear: %v, want the jrev moved on to 3", env)
	}
	if d := journalGet(t, s, "", false); d["steps"] != float64(0) || d["journal"] != nil || d["jrev"] != float64(3) {
		t.Errorf("after clear = %v", d)
	}
	if code, _ := putJournal(t, s, "", 2, journalBody(t, testJournal("", 0, "", 1), false, true)); code != http.StatusConflict {
		t.Error("a window still writing over a cleared journal was not refused")
	}
}

// Two windows on one slot: the second writer (an older jrev) is refused 409 with the jrev that
// stands, and of many concurrent writers that all saw the same jrev exactly one lands.
func TestJournalHasOneWriter(t *testing.T) {
	s, _, _ := libHub(t)
	saveDraftFor(t, s, "Sectional", "")
	rev, dh := anchorOf(t, s, "Sectional")
	body := journalBody(t, testJournal("Sectional", rev, dh, 1), true, false)
	if code, _ := putJournal(t, s, "Sectional", 0, body); code != 200 {
		t.Fatal("first put refused")
	}
	code, env := putJournal(t, s, "Sectional", 0, body)
	if code != http.StatusConflict || env["code"] != "jrev" || env["jrev"] != float64(1) {
		t.Errorf("a second window's put = %d %v, want 409 jrev naming jrev 1", code, env)
	}
	if code, _ := putJournal(t, s, "Sectional", 7, body); code != http.StatusConflict {
		t.Errorf("a jrev from the future = %d, want 409", code)
	}
	const n = 16
	var wg sync.WaitGroup
	var mu sync.Mutex
	wins, refused := 0, 0
	for i := 0; i < n; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			code, _ := putJournal(t, s, "Sectional", 1, journalBody(t, testJournal("Sectional", rev, dh, 1+i%3), false, false))
			mu.Lock()
			defer mu.Unlock()
			switch code {
			case 200:
				wins++
			case http.StatusConflict:
				refused++
			}
		}(i)
	}
	wg.Wait()
	if wins != 1 || refused != n-1 {
		t.Errorf("%d concurrent writers from jrev 1: %d landed, %d refused; want exactly one", n, wins, refused)
	}
	if h := journalGet(t, s, "Sectional", true); h["jrev"] != float64(2) {
		t.Errorf("after the race head = %v, want jrev 2", h)
	}
}

// The caps: 2,000 steps, 4 MB of patches, and the body as a whole, refused 413.
func TestJournalCapsAreRefused413(t *testing.T) {
	s, _, _ := libHub(t)
	j := testJournal("", 0, "", journalMaxSteps+1)
	if code, env := putJournal(t, s, "", 0, journalBody(t, j, true, true)); code != http.StatusRequestEntityTooLarge || env["code"] != "cap" {
		t.Errorf("2,001 steps = %d %v, want 413 cap", code, env)
	}
	j = testJournal("", 0, "", journalMaxSteps)
	if code, env := putJournal(t, s, "", 0, journalBody(t, j, true, true)); code != 200 {
		t.Errorf("2,000 steps = %d %v, want kept", code, env)
	}
	j = testJournal("", 0, "", 3)
	big := strings.Repeat("x", 1<<20)
	for _, st := range j["steps"].([]any) {
		m := st.(map[string]any)
		m["ops"] = append(m["ops"].([]any), map[string]any{"op": "add", "path": "/note", "value": big},
			map[string]any{"op": "replace", "path": "/note", "value": big})
	}
	if code, env := putJournal(t, s, "", 2, journalBody(t, j, false, true)); code != http.StatusRequestEntityTooLarge {
		t.Errorf("6 MB of patches = %d %v, want 413", code, env)
	}
	huge := bytes.Repeat([]byte(" "), journalMaxBody+10)
	if code, _ := putJournal(t, s, "", 1, huge); code != http.StatusRequestEntityTooLarge {
		t.Errorf("an oversize body = %d, want 413", code)
	}
}

// Hostile journals: every one refused, the slot untouched.
func TestJournalRefusesWhatABrowserShouldNeverWrite(t *testing.T) {
	s, _, root := libHub(t)
	mutate := func(f func(j map[string]any)) []byte {
		j := testJournal("", 0, "", 2)
		f(j)
		return journalBody(t, j, true, true)
	}
	step := func(j map[string]any, i int) map[string]any { return j["steps"].([]any)[i].(map[string]any) }
	op := func(j map[string]any, i int) map[string]any { return step(j, i)["ops"].([]any)[0].(map[string]any) }
	cases := []struct {
		name string
		body []byte
	}{
		{"not JSON", []byte(`{"journal":`)},
		{"trailing data", append(mutate(func(map[string]any) {}), []byte(` {}`)...)},
		{"an unknown member of the journal", mutate(func(j map[string]any) { j["script"] = "x" })},
		{"a starting document that is not a design", bytes.Replace(mutate(func(map[string]any) {}), []byte(`"format":"wc-design"`), []byte(`"format":"zip"`), 1)},
		{"a starting document of another app", bytes.Replace(mutate(func(map[string]any) {}), []byte(`"app":"clock","format":"wc-design"`), []byte(`"app":"flights","format":"wc-design"`), 1)},
		{"an unknown member of the anchor", mutate(func(j map[string]any) { j["anchor"].(map[string]any)["path"] = "../x" })},
		{"an unknown member of a step", mutate(func(j map[string]any) { step(j, 0)["eval"] = 1 })},
		{"an unknown member of an op", mutate(func(j map[string]any) { op(j, 0)["from"] = "/x" })},
		{"another format", mutate(func(j map[string]any) { j["format"] = "wc-design" })},
		{"another app", mutate(func(j map[string]any) { j["app"] = "flights" })},
		{"another slot's name", mutate(func(j map[string]any) { j["anchor"].(map[string]any)["name"] = "Sectional" })},
		{"a start it cannot have", mutate(func(j map[string]any) { j["anchor"].(map[string]any)["from"] = "template:../x" })},
		{"a base hash that is not one", mutate(func(j map[string]any) { j["anchor"].(map[string]any)["baseHash"] = "XYZ" })},
		{"an upper-case hash", mutate(func(j map[string]any) { step(j, 0)["after"] = strings.ToUpper(fakeHash(1)) })},
		{"a broken chain", mutate(func(j map[string]any) { step(j, 1)["before"] = fakeHash(9) })},
		{"a step out of order", mutate(func(j map[string]any) { step(j, 1)["n"] = 5 })},
		{"a base that is no object", mutate(func(j map[string]any) { j["base"] = []any{1} })},
		{"a step with no ops", mutate(func(j map[string]any) { step(j, 0)["ops"] = []any{} })},
		{"an op it cannot have", mutate(func(j map[string]any) { op(j, 0)["op"] = "move" })},
		{"a remove with a value", mutate(func(j map[string]any) { op(j, 0)["op"] = "remove" })},
		{"an add with no value", mutate(func(j map[string]any) { delete(op(j, 0), "value"); op(j, 0)["op"] = "add" })},
		{"__proto__", mutate(func(j map[string]any) { op(j, 0)["path"] = "/__proto__/polluted" })},
		{"constructor", mutate(func(j map[string]any) { op(j, 0)["path"] = "/design/constructor/prototype" })},
		{"an escaped __proto__", mutate(func(j map[string]any) { op(j, 0)["path"] = "/a/__proto__" })},
		{"a relative path", mutate(func(j map[string]any) { op(j, 0)["path"] = "themeName" })},
		{"a bad escape", mutate(func(j map[string]any) { op(j, 0)["path"] = "/a~2b" })},
		{"a control character", mutate(func(j map[string]any) { op(j, 0)["path"] = "/a\x00b" })},
		{"too deep", mutate(func(j map[string]any) { op(j, 0)["path"] = strings.Repeat("/a", journalMaxPathDepth+1) })},
		{"an add over the whole document", mutate(func(j map[string]any) { op(j, 0)["op"] = "add"; op(j, 0)["path"] = "" })},
		{"an art prefix that is not a data URL", mutate(func(j map[string]any) {
			j["art"] = map[string]any{sha256Hex(testArt): map[string]any{"prefix": "javascript:alert(1)", "size": len(testArt)}}
		})},
		{"art under the wrong hash", bytes.Replace(mutate(func(map[string]any) {}), []byte(base64.StdEncoding.EncodeToString(testArt)), []byte(base64.StdEncoding.EncodeToString([]byte("other bytes entirely, of another picture than its hash says"))), 1)},
		{"art the journal does not use", bytes.Replace(mutate(func(j map[string]any) { j["art"] = map[string]any{} }), []byte(`"steps"`), []byte(`"steps"`), 1)},
		{"a negative time", mutate(func(j map[string]any) { j["at"] = -1 })},
	}
	for _, c := range cases {
		code, env := putJournal(t, s, "", 0, c.body)
		if code != http.StatusBadRequest || env["ok"] != false || env["error"] == "" {
			t.Errorf("%s: %d %v, want a 400 refusal", c.name, code, env)
		}
	}
	// art the store does not hold, named but not uploaded
	if code, env := putJournal(t, s, "", 0, journalBody(t, testJournal("", 0, "", 1), false, true)); code != 400 || env["code"] != "missing-art" || env["missing"] != sha256Hex(testArt) {
		t.Errorf("art never uploaded = %d %v, want 400 missing-art naming it", code, env)
	}
	if dirs, _ := filepath.Glob(filepath.Join(root, "designs", "clock", "*")); len(dirs) > 1 {
		t.Errorf("after the refusals the designs folder holds %v", dirs)
	}
	if _, err := os.Stat(filepath.Join(root, "designs", "clock", journalUnsavedDir, journalFile)); err == nil {
		t.Error("a refused journal was written")
	}
	// a name that walks out of the folder is refused before any path is made of it
	if env := designCall(t, s, http.MethodGet, "/api/library/journal?app=clock&name=%20", nil); env["ok"] == true {
		t.Error("a blank name read a journal")
	}
	if env := designCall(t, s, http.MethodGet, "/api/library/journal?app=..%2Fx", nil); env["ok"] == true {
		t.Error("an app slug with a path in it read a journal")
	}
}

// A journal file that does not read (truncated, flipped, not JSON) is reported damaged, is
// never listed as a step count, and the first window that writes replaces it.
func TestJournalCorruptOrTruncatedFileOnDisk(t *testing.T) {
	s, _, root := libHub(t)
	if code, env := putJournal(t, s, "", 0, journalBody(t, testJournal("", 0, "", 3), true, true)); code != 200 {
		t.Fatal(env)
	}
	file := filepath.Join(root, "designs", "clock", journalUnsavedDir, journalFile)
	good, _ := os.ReadFile(file)
	for name, bad := range map[string][]byte{
		"truncated": good[:len(good)/2],
		"not JSON":  []byte("\x00\x01garbage"),
		"no jrev":   bytes.Replace(good, []byte(`"jrev":1`), []byte(`"jrev":0`), 1),
		"another":   []byte(`{"format":"wc-design"}`),
	} {
		if err := os.WriteFile(file, bad, 0o644); err != nil {
			t.Fatal(err)
		}
		d := journalGet(t, s, "", false)
		if d["damaged"] == nil || d["steps"] != float64(0) || d["journal"] != nil {
			t.Errorf("%s: GET = %v, want damaged and no journal", name, d)
		}
	}
	if code, env := putJournal(t, s, "", 1, journalBody(t, testJournal("", 0, "", 1), false, true)); code != 200 {
		t.Errorf("a damaged slot's write at the jrev it answers = %d %v, want it replaced", code, env)
	}
	if h := journalGet(t, s, "", true); h["jrev"] != float64(2) || h["steps"] != float64(1) {
		t.Errorf("after the replace head = %v", h)
	}
	// a picture whose file was changed on disk is not handed back as that picture
	art := filepath.Join(root, "designs", "clock", journalUnsavedDir, journalArtDir, sha256Hex(testArt))
	_ = os.WriteFile(art, []byte("flipped"), 0o644)
	if a := journalGet(t, s, "", false)["art"].(map[string]any); len(a) != 0 {
		t.Errorf("a changed art file came back as %v", a)
	}
}

// jrevOf is the jrev a slot answers: the one the next write must name.
func jrevOf(t *testing.T, s *Server, name string) int64 {
	t.Helper()
	return int64(journalGet(t, s, name, true)["jrev"].(float64))
}

func stepsOf(t *testing.T, s *Server, name string) int {
	t.Helper()
	return int(journalGet(t, s, name, true)["steps"].(float64))
}

// An explicit save ends the entry's journal in the same request (its jrev moves on) and
// answers the new anchor; a journal over the old anchor is then refused 409 with the rev; a
// keep (a send's or a rebake's that folds) ends it too, a rebake that keeps the draft leaves
// it, and a save from the unsaved new design (&unsaved=1) ends the unsaved slot's.
func TestSaveClearsTheJournal(t *testing.T) {
	s, _, root := libHub(t)
	saveDraftFor(t, s, "Sectional", "")
	rev, dh := anchorOf(t, s, "Sectional")
	if code, env := putJournal(t, s, "Sectional", 0, journalBody(t, testJournal("Sectional", rev, dh, 2), true, false)); code != 200 {
		t.Fatal(env)
	}
	time.Sleep(3 * time.Millisecond)
	code, env := saveDraftFor(t, s, "Sectional", fmt.Sprintf("&rev=%d", rev))
	if code != 200 {
		t.Fatalf("save = %d %v", code, env)
	}
	data := env["data"].(map[string]any)
	if n := stepsOf(t, s, "Sectional"); n != 0 || jrevOf(t, s, "Sectional") != 2 {
		t.Errorf("after the save the journal holds %d steps at jrev %d, want it ended at jrev 2", n, jrevOf(t, s, "Sectional"))
	}
	if files, _ := filepath.Glob(filepath.Join(root, "designs", "clock", "*.journal", "*")); len(files) != 1 {
		t.Errorf("after the save the journal folder holds %v, want its jrev alone", files)
	}
	nrev, ndh := anchorOf(t, s, "Sectional")
	if int64(data["rev"].(float64)) != nrev || data["docHash"] != ndh || nrev == rev {
		t.Errorf("save answer = %v, want the new anchor %d %s", data, nrev, ndh)
	}
	if code, env := putJournal(t, s, "Sectional", 1, journalBody(t, testJournal("Sectional", rev, dh, 3), true, false)); code != http.StatusConflict || env["jrev"] != float64(2) {
		t.Errorf("the window that wrote before the save = %d %v, want 409 with jrev 2", code, env)
	}
	code, env = putJournal(t, s, "Sectional", 2, journalBody(t, testJournal("Sectional", rev, dh, 3), true, false))
	if code != http.StatusConflict || env["code"] != "saved-elsewhere" || int64(env["rev"].(float64)) != nrev {
		t.Errorf("a journal over the old anchor = %d %v, want 409 naming the rev %d", code, env, nrev)
	}
	// the file replaced under the same rev: docHash catches it
	file := filepath.Join(root, "designs", "clock", designFile("Sectional"))
	b, _ := os.ReadFile(file)
	_ = os.WriteFile(file, bytes.Replace(b, []byte(`"v1.2.16"`), []byte(`"v1.2.17"`), 1), 0o644)
	if code, env := putJournal(t, s, "Sectional", 2, journalBody(t, testJournal("Sectional", nrev, ndh, 1), true, false)); code != http.StatusConflict || env["code"] != "saved-elsewhere" {
		t.Errorf("a file replaced under the same rev = %d %v, want 409 saved-elsewhere", code, env)
	}
	_ = os.WriteFile(file, b, 0o644)

	// keep: a rebake that keeps the draft leaves the journal; a fold ends it
	if code, env := putJournal(t, s, "Sectional", 2, journalBody(t, testJournal("Sectional", nrev, ndh, 1), true, false)); code != 200 {
		t.Fatal(env)
	}
	theme := withDesign(orbfake.Container("Sectional"), string(designDoc("Sectional", "v1.2.16", 4)))
	if env := designCall(t, s, http.MethodPost, "/api/library/keep?app=clock&fold=0", theme); env["ok"] != true {
		t.Fatal(env)
	}
	if stepsOf(t, s, "Sectional") != 1 {
		t.Error("a rebake that keeps the draft took the journal made on that draft")
	}
	env = designCall(t, s, http.MethodPost, "/api/library/keep?app=clock", theme)
	if env["ok"] != true {
		t.Fatal(env)
	}
	if stepsOf(t, s, "Sectional") != 0 {
		t.Error("a keep that folds the draft left its journal")
	}
	trev, tdh := anchorOf(t, s, "Sectional")
	if kr, _ := env["data"].(map[string]any)["rev"].(float64); int64(kr) != trev {
		t.Errorf("keep answer = %v, want the entry's new rev %d", env, trev)
	}
	// the send's own shelf keep is the same act
	if code, env := putJournal(t, s, "Sectional", jrevOf(t, s, "Sectional"), journalBody(t, testJournal("Sectional", trev, tdh, 1), true, false)); code != 200 {
		t.Fatal(env)
	}
	s.keepOnShelf(theme)
	if stepsOf(t, s, "Sectional") != 0 {
		t.Error("a send left the journal standing")
	}
	// the unsaved new design saved as an entry: its slot ends with the save
	if code, env := putJournal(t, s, "", 0, journalBody(t, testJournal("", 0, "", 2), true, true)); code != 200 {
		t.Fatal(env)
	}
	saveDraftFor(t, s, "Other", "")
	if stepsOf(t, s, "") != 2 {
		t.Error("a save of another design ended the unsaved slot")
	}
	saveDraftFor(t, s, "From scratch", "&unsaved=1")
	if stepsOf(t, s, "") != 0 || jrevOf(t, s, "") != 2 {
		t.Errorf("a save with unsaved=1 left the slot at %d steps, jrev %d", stepsOf(t, s, ""), jrevOf(t, s, ""))
	}
}

// The rev check on a save: an older rev is refused 409 with the newer stamp and the file is
// left as it was; the current rev and no rev at all save.
func TestDesignSaveRefusesAnOlderRev(t *testing.T) {
	s, _, root := libHub(t)
	_, env := saveDraftFor(t, s, "Sectional", "")
	first := int64(env["data"].(map[string]any)["rev"].(float64))
	time.Sleep(3 * time.Millisecond)
	_, env = saveDraftFor(t, s, "Sectional", "")
	second := int64(env["data"].(map[string]any)["rev"].(float64))
	if second <= first {
		t.Skip("two saves inside one millisecond")
	}
	file := filepath.Join(root, "designs", "clock", designFile("Sectional"))
	before, _ := os.ReadFile(file)
	code, env := saveDraftFor(t, s, "Sectional", fmt.Sprintf("&rev=%d", first))
	if code != http.StatusConflict || env["code"] != "saved-elsewhere" || int64(env["at"].(float64)) != second {
		t.Errorf("a save over an older rev = %d %v, want 409 with at %d", code, env, second)
	}
	if after, _ := os.ReadFile(file); !bytes.Equal(before, after) {
		t.Error("the refused save changed the file")
	}
	if code, env := saveDraftFor(t, s, "Sectional", fmt.Sprintf("&rev=%d", second)); code != 200 {
		t.Errorf("a save over the current rev = %d %v", code, env)
	}
	if code, env := saveDraftFor(t, s, "Sectional", "&rev=x"); code != 400 {
		t.Errorf("a rev that is not a number = %d %v", code, env)
	}
	if code, env := saveDraftFor(t, s, "New one", "&rev=5"); code != 200 {
		t.Errorf("a rev naming an entry that is gone = %d %v, want the save made", code, env)
	}
}

// Forget takes the entry's journal with it (both kinds of forget), and a journal put for an
// entry that is gone is refused.
func TestForgetTakesTheJournal(t *testing.T) {
	s, _, root := libHub(t)
	for _, what := range []string{"all", "draft"} {
		saveDraftFor(t, s, "Sectional", "")
		rev, dh := anchorOf(t, s, "Sectional")
		if code, env := putJournal(t, s, "Sectional", 0, journalBody(t, testJournal("Sectional", rev, dh, 1), true, false)); code != 200 {
			t.Fatal(env)
		}
		if env := designCall(t, s, http.MethodPost, "/api/library/forget?app=clock&name=Sectional&what="+what, nil); env["ok"] != true {
			t.Fatal(env)
		}
		if dirs, _ := filepath.Glob(filepath.Join(root, "designs", "clock", "*.journal")); len(dirs) != 0 {
			t.Errorf("forget %s left %v", what, dirs)
		}
		if code, env := putJournal(t, s, "Sectional", 0, journalBody(t, testJournal("Sectional", rev, dh, 1), true, false)); code != http.StatusConflict || env["code"] != "gone" {
			t.Errorf("a journal for a forgotten entry = %d %v, want 409 gone", code, env)
		}
	}
}

// The editor origin mounts the three doors scoped to its own app.
func TestJournalOnTheEditorOriginIsScoped(t *testing.T) {
	s := newHub()
	for _, p := range []string{"/api/library/journal?app=flights", "/api/library/journal"} {
		rec := editorAPICall(t, s, http.MethodGet, p)
		if rec.Code == http.StatusOK {
			t.Errorf("GET %s from the clock's editor = %d %s, want refused", p, rec.Code, rec.Body)
		}
	}
	rec := editorAPICall(t, s, http.MethodGet, editorAppPath("/api/library/journal", ""))
	if isGuardRefusal(rec) {
		t.Errorf("the clock's journal from its own editor = %d %s, want the handler", rec.Code, rec.Body)
	}
}
