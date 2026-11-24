package main

// Y1a (clock-yes-items-design §2, §6): the hub's named versions. Ten in total per entry, pinned
// ones included; an explicit save or a send keeps an unnamed one, "Save this version" a named,
// pinned one; the journal never makes one. The editor origin reaches only its own app's.

import (
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"testing"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
)

// versionsOf lists an entry's versions through the route, newest first.
func versionsOf(t *testing.T, s *Server, name string) []VersionRow {
	t.Helper()
	rec := rawCall(t, s, http.MethodGet, "/api/library/versions?app=clock&name="+url.QueryEscape(name), nil)
	var env struct {
		OK   bool          `json:"ok"`
		Data versionAnswer `json:"data"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &env); err != nil || !env.OK {
		t.Fatalf("versions of %q: %d %s", name, rec.Code, rec.Body)
	}
	if env.Data.Cap != versionsKept {
		t.Errorf("cap = %d, want %d", env.Data.Cap, versionsKept)
	}
	return env.Data.Versions
}

// saveN makes a save whose design differs from the last one (art i), as an owner's saves do.
func saveN(t *testing.T, s *Server, name string, i int, q string) map[string]any {
	t.Helper()
	return designCall(t, s, http.MethodPost, "/api/design/save?app=clock&name="+url.QueryEscape(name)+q, designDoc(name, "v1.9.1", i))
}

func versionCall(t *testing.T, s *Server, op, name, q string, body []byte) map[string]any {
	t.Helper()
	m := http.MethodPost
	if op == "get" {
		m = http.MethodGet
	}
	return designCall(t, s, m, "/api/library/version/"+op+"?app=clock&name="+url.QueryEscape(name)+q, body)
}

func numbersOf(vs []VersionRow) []int {
	out := []int{}
	for _, v := range vs {
		out = append(out, v.N)
	}
	return out
}

// An explicit save keeps an unnamed version; Save this version a named, pinned one; get, label,
// pin, unpin, put and delete each do their one thing, and numbers are never handed out twice.
func TestVersionsSaveListGetLabelPutDelete(t *testing.T) {
	s, _, _ := libHub(t)
	if env := saveN(t, s, "Sectional", 1, ""); env["ok"] != true {
		t.Fatal(env)
	}
	vs := versionsOf(t, s, "Sectional")
	if len(vs) != 1 || vs[0].N != 1 || vs[0].Pinned || vs[0].Label != "" || vs[0].By != "save" || vs[0].AppVersion != "v1.9.1" {
		t.Fatalf("after one save: %+v, want one unnamed version 1 by save", vs)
	}
	// saving the same design again keeps no second copy of it
	saveN(t, s, "Sectional", 1, "")
	if vs := versionsOf(t, s, "Sectional"); len(vs) != 1 {
		t.Errorf("the same design saved twice made %d versions", len(vs))
	}
	if env := saveN(t, s, "Sectional", 2, "&version=named&label="+url.QueryEscape("Before the lume")); env["ok"] != true {
		t.Fatal(env)
	}
	vs = versionsOf(t, s, "Sectional")
	if len(vs) != 2 || vs[0].N != 2 || !vs[0].Pinned || vs[0].Label != "Before the lume" || vs[0].By != "named" {
		t.Fatalf("after Save this version: %+v", vs)
	}
	// a named save with no label is "Version n"
	saveN(t, s, "Sectional", 3, "&version=named&label=")
	if vs := versionsOf(t, s, "Sectional"); vs[0].Label != "Version 3" || !vs[0].Pinned {
		t.Errorf("an unlabelled named version = %+v, want Version 3, pinned", vs[0])
	}
	// version/save snapshots what the entry holds now
	if env := versionCall(t, s, "save", "Sectional", "&label=Snapshot", nil); env["ok"] != true {
		t.Fatal(env)
	}
	if vs := versionsOf(t, s, "Sectional"); vs[0].N != 4 || vs[0].Label != "Snapshot" || vs[0].Sum != vs[1].Sum {
		t.Errorf("version/save = %+v, want version 4 holding the entry's design", vs[0])
	}
	// get answers the document as it was then
	if rec := rawCall(t, s, http.MethodGet, "/api/library/version/get?app=clock&name=Sectional&n=1", nil); rec.Code != 200 || !strings.Contains(rec.Body.String(), designArt(1)) {
		t.Errorf("get 1 = %d %.80s, want the first save's design", rec.Code, rec.Body)
	}
	// rename an unnamed version: it is pinned by being named
	if env := versionCall(t, s, "label", "Sectional", "&n=1&label=First", nil); env["ok"] != true {
		t.Fatal(env)
	}
	if env := versionCall(t, s, "label", "Sectional", "&n=2&pinned=0", nil); env["ok"] != true {
		t.Fatal(env)
	}
	byN := map[int]VersionRow{}
	for _, v := range versionsOf(t, s, "Sectional") {
		byN[v.N] = v
	}
	if !byN[1].Pinned || byN[1].Label != "First" {
		t.Errorf("renamed 1 = %+v, want pinned and First", byN[1])
	}
	if byN[2].Pinned || byN[2].Label != "Before the lume" {
		t.Errorf("unpinned 2 = %+v, want unpinned, its label kept", byN[2])
	}
	versionCall(t, s, "label", "Sectional", "&n=2&pinned=1", nil)
	// save over: the design replaced, number, label and pin kept
	if env := versionCall(t, s, "put", "Sectional", "&n=2", designDoc("Sectional", "v1.9.1", 9)); env["ok"] != true {
		t.Fatal(env)
	}
	if rec := rawCall(t, s, http.MethodGet, "/api/library/version/get?app=clock&name=Sectional&n=2", nil); !strings.Contains(rec.Body.String(), designArt(9)) {
		t.Error("save over did not replace version 2's design")
	}
	for _, v := range versionsOf(t, s, "Sectional") {
		if v.N == 2 && (!v.Pinned || v.Label != "Before the lume") {
			t.Errorf("after save over: %+v", v)
		}
	}
	// delete, then the next version takes a new number, never the deleted one's
	if env := versionCall(t, s, "delete", "Sectional", "&n=4", nil); env["ok"] != true {
		t.Fatal(env)
	}
	saveN(t, s, "Sectional", 5, "")
	if got := numbersOf(versionsOf(t, s, "Sectional")); fmt.Sprint(got) != "[5 3 2 1]" {
		t.Errorf("numbers after delete and save = %v, want [5 3 2 1]", got)
	}
}

// The eleventh version drops the oldest unpinned one; ten pinned refuse a named version in
// words, and a plain save still saves, with no version made.
func TestVersionsTenInTotalPinsIncluded(t *testing.T) {
	s, _, root := libHub(t)
	saveN(t, s, "Sectional", 0, "&version=named&label=Keep")
	for i := 1; i <= 9; i++ {
		saveN(t, s, "Sectional", i, "")
	}
	if vs := versionsOf(t, s, "Sectional"); len(vs) != 10 {
		t.Fatalf("%d versions after ten saves", len(vs))
	}
	saveN(t, s, "Sectional", 10, "")
	vs := versionsOf(t, s, "Sectional")
	if got := numbersOf(vs); len(vs) != 10 || fmt.Sprint(got) != "[11 10 9 8 7 6 5 4 3 1]" {
		t.Errorf("after an eleventh: %v, want the oldest unpinned (2) dropped and the pinned 1 kept", got)
	}
	if _, err := os.Stat(versionFile(versionsDir(filepath.Join(root, "designs", "clock"), "Sectional"), 2)); !os.IsNotExist(err) {
		t.Errorf("the dropped version's file is still there: %v", err)
	}
	// pin every one: now nothing more fits
	for _, v := range vs {
		versionCall(t, s, "label", "Sectional", "&n="+strconv.Itoa(v.N)+"&pinned=1", nil)
	}
	env := saveN(t, s, "Sectional", 20, "&version=named&label=One+more")
	if env["ok"] == true || env["code"] != "hub.refuse.every-version-is-pinned" || env["error"] != "Every version is pinned: unpin one to keep more" {
		t.Errorf("a named save over ten pins = %v, want refused in words", env)
	}
	if rec := rawCall(t, s, http.MethodGet, "/api/library/design?app=clock&name=Sectional", nil); strings.Contains(rec.Body.String(), designArt(20)) {
		t.Error("a refused Save this version still wrote the design")
	}
	if env := versionCall(t, s, "save", "Sectional", "&label=x", nil); env["code"] != "hub.refuse.every-version-is-pinned" {
		t.Errorf("version/save over ten pins = %v", env)
	}
	if env := saveN(t, s, "Sectional", 21, ""); env["ok"] != true {
		t.Fatalf("a plain save over ten pins = %v, want saved", env)
	}
	if rec := rawCall(t, s, http.MethodGet, "/api/library/design?app=clock&name=Sectional", nil); !strings.Contains(rec.Body.String(), designArt(21)) {
		t.Error("the plain save over ten pins did not save")
	}
	if got := numbersOf(versionsOf(t, s, "Sectional")); fmt.Sprint(got) != "[11 10 9 8 7 6 5 4 3 1]" {
		t.Errorf("the plain save made a version: %v", got)
	}
	// unpin one and the next save takes its place
	versionCall(t, s, "label", "Sectional", "&n=3&pinned=0", nil)
	saveN(t, s, "Sectional", 22, "")
	if got := numbersOf(versionsOf(t, s, "Sectional")); fmt.Sprint(got) != "[12 11 10 9 8 7 6 5 4 1]" {
		t.Errorf("after unpinning 3: %v", got)
	}
}

// A send (a kept theme) keeps an unnamed version unless it repeats the save it followed; a
// rebake (fold=0) keeps none; the journal's own doors keep none.
func TestVersionsSendKeepsOneRebakeAndJournalNone(t *testing.T) {
	s, _, _ := libHub(t)
	saveN(t, s, "Tourbillon", 1, "")
	// a send after its own save: the same design, no second version
	if env := designCall(t, s, http.MethodPost, "/api/library/keep?app=clock", withDesign(orbfake.Container("Tourbillon"), string(designDoc("Tourbillon", "v1.9.1", 1)))); env["ok"] != true {
		t.Fatal(env)
	}
	if vs := versionsOf(t, s, "Tourbillon"); len(vs) != 1 {
		t.Errorf("save then send of one design = %d versions, want 1", len(vs))
	}
	// a keep of a different design is a version by send
	designCall(t, s, http.MethodPost, "/api/library/keep?app=clock", withDesign(orbfake.Container("Tourbillon"), string(designDoc("Tourbillon", "v1.9.1", 2))))
	if vs := versionsOf(t, s, "Tourbillon"); len(vs) != 2 || vs[0].By != "send" {
		t.Errorf("a send = %+v, want a version by send", vs)
	}
	designCall(t, s, http.MethodPost, "/api/library/keep?app=clock&fold=0", withDesign(orbfake.Container("Tourbillon"), string(designDoc("Tourbillon", "v1.9.1", 3))))
	if vs := versionsOf(t, s, "Tourbillon"); len(vs) != 2 {
		t.Errorf("a rebake made a version: %d", len(vs))
	}
	// the journal: a put and a clear add nothing
	rev, dh := anchorOf(t, s, "Tourbillon")
	for i := 0; i < 3; i++ {
		jr := jrevOf(t, s, "Tourbillon")
		if code, env := putJournal(t, s, "Tourbillon", jr, journalBody(t, testJournal("Tourbillon", rev, dh, i+1), true, false)); code != 200 {
			t.Fatal(env)
		}
	}
	designCall(t, s, http.MethodPost, "/api/library/journal/clear?app=clock&name=Tourbillon", nil)
	if vs := versionsOf(t, s, "Tourbillon"); len(vs) != 2 {
		t.Errorf("journal writes made versions: %d", len(vs))
	}
}

// Forget all takes the versions; Discard changes leaves them.
func TestVersionsForgetCascade(t *testing.T) {
	s, _, root := libHub(t)
	designs := filepath.Join(root, "designs", "clock")
	designCall(t, s, http.MethodPost, "/api/library/keep?app=clock", withDesign(orbfake.Container("Aurora"), string(designDoc("Aurora", "v1.9.1", 1))))
	saveN(t, s, "Aurora", 2, "")
	if env := designCall(t, s, http.MethodPost, "/api/library/forget?app=clock&name=Aurora&what=draft", nil); env["ok"] != true {
		t.Fatal(env)
	}
	if vs := versionsOf(t, s, "Aurora"); len(vs) != 2 {
		t.Errorf("Discard changes left %d versions, want 2", len(vs))
	}
	if env := designCall(t, s, http.MethodPost, "/api/library/forget?app=clock&name=Aurora&what=all", nil); env["ok"] != true {
		t.Fatal(env)
	}
	if _, err := os.Stat(versionsDir(designs, "Aurora")); !os.IsNotExist(err) {
		t.Errorf("forget all left the versions folder: %v", err)
	}
	if vs := versionsOf(t, s, "Aurora"); len(vs) != 0 {
		t.Errorf("a forgotten entry lists %d versions", len(vs))
	}
}

// A version file deleted by hand is listed as missing, refused on get, and can be deleted.
func TestVersionsHandDeletedFileListedAsMissing(t *testing.T) {
	s, _, root := libHub(t)
	saveN(t, s, "Sketch", 1, "")
	saveN(t, s, "Sketch", 2, "")
	dir := versionsDir(filepath.Join(root, "designs", "clock"), "Sketch")
	if err := os.Remove(versionFile(dir, 1)); err != nil {
		t.Fatal(err)
	}
	vs := versionsOf(t, s, "Sketch")
	if len(vs) != 2 || !vs[1].Missing || vs[0].Missing {
		t.Fatalf("after a hand delete: %+v, want 1 missing", vs)
	}
	if env := versionCall(t, s, "get", "Sketch", "&n=1", nil); env["code"] != "hub.refuse.version-file-missing" {
		t.Errorf("get of a missing file = %v", env)
	}
	if env := versionCall(t, s, "delete", "Sketch", "&n=1", nil); env["ok"] != true {
		t.Errorf("delete of a missing file = %v", env)
	}
	if got := numbersOf(versionsOf(t, s, "Sketch")); fmt.Sprint(got) != "[2]" {
		t.Errorf("after deleting the missing one: %v", got)
	}
}

// What a browser could send wrong: a bad name, a bad or unknown number, another design's number,
// another app's design over a version, an oversize body, a label with slashes, control
// characters or 200 characters, a version of an entry with nothing to keep.
func TestVersionsRefuseBadRequests(t *testing.T) {
	s, _, _ := libHub(t)
	saveN(t, s, "Sectional", 1, "")
	saveN(t, s, "Skeleton", 1, "")
	saveN(t, s, "Skeleton", 2, "")
	for _, c := range []struct{ path, code string }{
		{"/api/library/versions?app=clock&name=", "hub.refuse.a-design-needs-a-name"},
		{"/api/library/versions?app=clock&name=" + strings.Repeat("x", 65), "hub.refuse.a-design-name-is-at-most-64"},
		{"/api/library/versions?app=../clock&name=Sectional", "hub.refuse.expected-shape"},
		{"/api/library/version/get?app=clock&name=Sectional&n=0", "hub.refuse.expected-shape"},
		{"/api/library/version/get?app=clock&name=Sectional&n=01", "hub.refuse.expected-shape"},
		{"/api/library/version/get?app=clock&name=Sectional&n=../1", "hub.refuse.expected-shape"},
		{"/api/library/version/get?app=clock&name=Sectional&n=7", "hub.refuse.no-such-version"},
		// Skeleton's version 2 is not Sectional's: each design's numbers are its own
		{"/api/library/version/get?app=clock&name=Sectional&n=2", "hub.refuse.no-such-version"},
		{"/api/library/version/get?app=clock&name=" + url.QueryEscape("../Skeleton") + "&n=2", "hub.refuse.no-such-version"},
		{"/api/library/version/get?app=flights&name=Skeleton&n=2", "hub.refuse.no-such-version"},
	} {
		env := designCall(t, s, http.MethodGet, c.path, nil)
		if env["ok"] == true || env["code"] != c.code {
			t.Errorf("GET %s = %v, want %s", c.path, env, c.code)
		}
	}
	if env := versionCall(t, s, "label", "Sectional", "&n=1", nil); env["code"] != "hub.refuse.expected-shape" {
		t.Errorf("label with neither = %v", env)
	}
	if env := versionCall(t, s, "label", "Sectional", "&n=1&pinned=yes", nil); env["code"] != "hub.refuse.expected-shape" {
		t.Errorf("pinned=yes = %v", env)
	}
	if env := versionCall(t, s, "label", "Sectional", "&n=1&label="+url.QueryEscape("/// \x01"), nil); env["code"] != "hub.refuse.a-version-label-needs-a-letter" {
		t.Errorf("a label of nothing but slashes = %v", env)
	}
	versionCall(t, s, "label", "Sectional", "&n=1&label="+url.QueryEscape("a/b\x00c\nd 🙂 e")+"", nil)
	if vs := versionsOf(t, s, "Sectional"); vs[0].Label != "a b c d e" {
		t.Errorf("a label cleaned = %q, want %q", vs[0].Label, "a b c d e")
	}
	versionCall(t, s, "label", "Sectional", "&n=1&label="+strings.Repeat("y", 200), nil)
	if vs := versionsOf(t, s, "Sectional"); len([]rune(vs[0].Label)) != versionLabelMax {
		t.Errorf("a 200-character label kept %d characters, want %d", len([]rune(vs[0].Label)), versionLabelMax)
	}
	if env := versionCall(t, s, "put", "Sectional", "&n=1", []byte(`{"format":"wc-design","app":"flights","schema":1}`)); env["code"] != "hub.refuse.that-design-is-another-apps" {
		t.Errorf("another app's design over a version = %v", env)
	}
	if env := versionCall(t, s, "put", "Sectional", "&n=1", []byte(`{"format":"nope"}`)); env["code"] != "hub.refuse.that-is-not-a-design-document" {
		t.Errorf("not a design over a version = %v", env)
	}
	big := append([]byte(`{"format":"wc-design","app":"clock","pad":"`), make([]byte, designMaxBytes)...)
	if env := versionCall(t, s, "put", "Sectional", "&n=1", big); env["code"] != "hub.refuse.that-design-is-over-the-limit" {
		t.Errorf("an oversize save over = %.200v", env)
	}
	if env := versionCall(t, s, "save", "Nobody", "", nil); env["code"] != "hub.refuse.no-such-entry" {
		t.Errorf("a version of no entry = %v", env)
	}
	// an entry whose theme carries no design has nothing to keep
	designCall(t, s, http.MethodPost, "/api/library/keep?app=clock", orbfake.Container("Bare"))
	if env := versionCall(t, s, "save", "Bare", "", nil); env["code"] != "hub.refuse.nothing-to-keep-as-a-version" {
		t.Errorf("a version of a theme with no design = %v", env)
	}
	for _, op := range []string{"save", "label", "put", "delete"} {
		if rec := rawCall(t, s, http.MethodGet, "/api/library/version/"+op+"?app=clock&name=Sectional&n=1&label=x", nil); rec.Code != http.StatusMethodNotAllowed {
			t.Errorf("GET version/%s = %d, want 405", op, rec.Code)
		}
	}
}

// Two windows saving versions at once: numbers allocated under the store's lock, every one kept.
func TestVersionsConcurrentSavesBothKept(t *testing.T) {
	s, _, _ := libHub(t)
	saveN(t, s, "Sectional", 1, "")
	mux := http.NewServeMux()
	s.routes(mux)
	var wg sync.WaitGroup
	for i := 0; i < 6; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			req := httptest.NewRequest(http.MethodPost, "/api/library/version/save?app=clock&name=Sectional&label=w"+strconv.Itoa(i), nil)
			req.Header.Set(tokenHeader, s.token)
			rec := httptest.NewRecorder()
			mux.ServeHTTP(rec, req)
			if rec.Code != 200 {
				t.Errorf("window %d: %d %s", i, rec.Code, rec.Body)
			}
		}(i)
	}
	wg.Wait()
	vs := versionsOf(t, s, "Sectional")
	seen := map[int]bool{}
	for _, v := range vs {
		if seen[v.N] {
			t.Errorf("number %d handed out twice", v.N)
		}
		seen[v.N] = true
	}
	if len(vs) != 7 {
		t.Errorf("%d versions after one save and six named at once, want 7", len(vs))
	}
}

// editorCall is an editor-origin request with a body and the origin it claims.
func editorCall(t *testing.T, s *Server, method, path string, body []byte, origin string) *httptest.ResponseRecorder {
	t.Helper()
	req := httptest.NewRequest(method, path, strings.NewReader(string(body)))
	req.Host = editorHostLabel("clock") + ".localhost:" + strconv.Itoa(s.editorPort)
	req.Header.Set(editorTokenHeader, s.editorToken("clock"))
	req.Header.Set("Origin", origin)
	req.Header.Set("Sec-Fetch-Site", "same-origin")
	if origin != s.editorOrigin("clock") {
		req.Header.Set("Sec-Fetch-Site", "cross-site")
	}
	rec := httptest.NewRecorder()
	s.editorHandler().ServeHTTP(rec, req)
	return rec
}

// The editor origin mounts the six doors scoped to its own app: another app's versions, another
// app's design over its own version, another origin, and another app's token are refused before
// any handler runs, and its own app's answer as the hub's do.
func TestVersionsOnTheEditorOriginAreScoped(t *testing.T) {
	s, _, _ := libHub(t)
	own := s.editorOrigin("clock")
	saveN(t, s, "Sectional", 1, "")
	for _, p := range []string{
		"/api/library/versions?app=clock&name=Sectional",
		"/api/library/version/get?app=clock&name=Sectional&n=1",
	} {
		if rec := editorCall(t, s, http.MethodGet, p, nil, own); rec.Code != 200 || isGuardRefusal(rec) {
			t.Errorf("own %s = %d %.160s", p, rec.Code, rec.Body)
		}
	}
	if rec := editorCall(t, s, http.MethodPost, "/api/library/version/save?app=clock&name=Sectional&label=Mine", nil, own); rec.Code != 200 {
		t.Errorf("own version/save = %d %.160s", rec.Code, rec.Body)
	}
	if rec := editorCall(t, s, http.MethodPost, "/api/library/version/put?app=clock&name=Sectional&n=2", designDoc("Sectional", "v1.9.1", 4), own); rec.Code != 200 {
		t.Errorf("own version/put = %d %.160s", rec.Code, rec.Body)
	}
	refused := []struct {
		method, path string
		body         []byte
		origin       string
	}{
		{http.MethodGet, "/api/library/versions?app=flights&name=Sectional", nil, own},
		{http.MethodGet, "/api/library/versions?name=Sectional", nil, own},
		{http.MethodGet, "/api/library/version/get?app=flights&name=Sectional&n=1", nil, own},
		{http.MethodPost, "/api/library/version/save?app=flights&name=Sectional", nil, own},
		{http.MethodPost, "/api/library/version/label?app=flights&name=Sectional&n=1&pinned=0", nil, own},
		{http.MethodPost, "/api/library/version/delete?app=flights&name=Sectional&n=1", nil, own},
		{http.MethodPost, "/api/library/version/put?app=flights&name=Sectional&n=1", designDoc("Sectional", "v1.9.1", 4), own},
		// its own ?app= with another app's design in the body
		{http.MethodPost, "/api/library/version/put?app=clock&name=Sectional&n=1", []byte(`{"format":"wc-design","app":"flights","schema":1}`), own},
		// the right path from another origin
		{http.MethodGet, "/api/library/versions?app=clock&name=Sectional", nil, "http://evil.example"},
		{http.MethodPost, "/api/library/version/delete?app=clock&name=Sectional&n=1", nil, s.editorOrigin("flights")},
	}
	for _, c := range refused {
		rec := editorCall(t, s, c.method, c.path, c.body, c.origin)
		if rec.Code == 200 || !isGuardRefusal(rec) {
			t.Errorf("%s %s from %s = %d %.160s, want refused by the scope or the guard", c.method, c.path, c.origin, rec.Code, rec.Body)
		}
	}
	// nothing the refused calls asked for happened: version 1 is still there, unpinned, as saved
	vs := versionsOf(t, s, "Sectional")
	if len(vs) != 2 || vs[1].N != 1 || vs[1].Pinned {
		t.Errorf("after the refused calls: %+v", vs)
	}
	// another app's token on the clock's Host is the guard's refusal
	req := httptest.NewRequest(http.MethodGet, "/api/library/versions?app=clock&name=Sectional", nil)
	req.Host = editorHostLabel("clock") + ".localhost:" + strconv.Itoa(s.editorPort)
	req.Header.Set(editorTokenHeader, s.editorToken("flights"))
	req.Header.Set("Origin", own)
	req.Header.Set("Sec-Fetch-Site", "same-origin")
	rec := httptest.NewRecorder()
	s.editorHandler().ServeHTTP(rec, req)
	if rec.Code == 200 {
		t.Errorf("another app's token read the clock's versions: %d", rec.Code)
	}
	// the route list: each door mounted with its one verb
	for _, c := range []struct{ method, path, wrong string }{
		{http.MethodGet, "/api/library/versions", http.MethodPost},
		{http.MethodPost, "/api/library/version/save", http.MethodGet},
		{http.MethodGet, "/api/library/version/get", http.MethodPost},
		{http.MethodPost, "/api/library/version/label", http.MethodGet},
		{http.MethodPost, "/api/library/version/put", http.MethodGet},
		{http.MethodPost, "/api/library/version/delete", http.MethodGet},
	} {
		if rec := editorCall(t, s, c.wrong, c.path+"?app=clock&name=Sectional", nil, own); rec.Code != http.StatusMethodNotAllowed || rec.Header().Get("Allow") != c.method {
			t.Errorf("%s %s = %d Allow %q, want 405 Allow %s", c.wrong, c.path, rec.Code, rec.Header().Get("Allow"), c.method)
		}
	}
}
