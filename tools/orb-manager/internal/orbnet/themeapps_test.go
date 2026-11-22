package orbnet

// gal46: the Themes face's editor answer, read off one installed row. The enumeration's two
// branches (does this app get a pane at all, and does its pane carry an Edit link) both go
// through editorFromRow, so the whole question — and the page-only region that split it from
// the checksum — reduces to these five rows. They are unit-tested rather than dialed because
// the answer they distinguish needs a device that can probe its own card, and the hub-side
// double carries no card zip to probe: what a hub test can pin is what the hub DOES with the
// key, which is exactly what this is. The row the double does print is pinned from the other
// side by tools/host_page_test.py.

import (
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func bp(v bool) *bool { return &v }

// The row decodes the key as a *bool and nothing else: an absent key and a false one are two
// different firmware generations answering two different questions, and a plain bool would
// read the older dial's silence as a refusal.
func TestInstalledRowEditorKeyDecodesThreeWays(t *testing.T) {
	var rows []AppInstalledRow
	const body = `[{"slug":"a","editor_crc":7,"editor":false},
	               {"slug":"b","editor_crc":7,"editor":true},
	               {"slug":"c","editor_crc":7}]`
	if err := json.Unmarshal([]byte(body), &rows); err != nil {
		t.Fatal(err)
	}
	if len(rows) != 3 {
		t.Fatalf("three rows, got %d", len(rows))
	}
	if rows[0].Editor == nil || *rows[0].Editor {
		t.Errorf("row a: Editor = %v, want a set pointer to false", rows[0].Editor)
	}
	if rows[1].Editor == nil || !*rows[1].Editor {
		t.Errorf("row b: Editor = %v, want a set pointer to true", rows[1].Editor)
	}
	if rows[2].Editor != nil {
		t.Errorf("row c: Editor = %v, want nil for a firmware that sends no key", *rows[2].Editor)
	}
}

// editorFromRow's whole table. The first two lines are the split gal46 exists for: a verified
// region that holds a page, and the same region holding an editor.
func TestEditorFromRowHonoursTheDevicesEditorWord(t *testing.T) {
	for _, tc := range []struct {
		what     string
		row      AppInstalledRow
		want     bool
		answered bool
	}{
		{"a region the card says is an editor",
			AppInstalledRow{Serial: 7, EditorCRC: 4300, Editor: bp(true)}, true, true},
		{"a region the card says is only a page",
			AppInstalledRow{Serial: 7, EditorCRC: 4300, Editor: bp(false)}, false, true},
		{"the key absent, the checksum nonzero: the old answer",
			AppInstalledRow{Serial: 7, EditorCRC: 4300}, true, true},
		{"the key absent, no region at all",
			AppInstalledRow{Serial: 7}, false, true},
		{"an editor word on a row with no region: nothing to open",
			AppInstalledRow{Serial: 7, Editor: bp(true)}, false, true},
		{"a compiled row: five zeros is no tuple, and no opinion",
			AppInstalledRow{Editor: bp(true)}, false, false},
	} {
		has, answered := editorFromRow(tc.row)
		if has != tc.want || answered != tc.answered {
			t.Errorf("%s: editorFromRow = %v/%v, want %v/%v",
				tc.what, has, answered, tc.want, tc.answered)
		}
	}
}

// The two call sites in ThemeAppsFrom, end to end. A page-only region must take both the pane
// and the Edit link away; the same row with the word true must keep them, and the URL must
// still name the board — the shape the first real click of D37 got wrong.
func TestThemeAppsFromSplitsAPageRegionFromAnEditorRegion(t *testing.T) {
	ip := "203.0.113.21"
	c := &Client{}
	list := &ThemeList{} // no rows: nothing on the card to hold a theme up
	cases := []struct {
		what   string
		row    AppInstalledRow
		list   bool
		editor bool
	}{
		{"page-only, no themes cap, no rows filed",
			AppInstalledRow{Slug: "gallery", Title: "Gallery", Caps: "photos", Serial: 4,
				GeomCRC: 9, EditorCRC: 4300, Editor: bp(false)}, false, false},
		{"the same region, and the card says it is an editor",
			AppInstalledRow{Slug: "gallery", Title: "Gallery", Caps: "photos", Serial: 4,
				GeomCRC: 9, EditorCRC: 4300, Editor: bp(true)}, true, true},
		{"older firmware, checksum only",
			AppInstalledRow{Slug: "gallery", Title: "Gallery", Caps: "photos", Serial: 4,
				GeomCRC: 9, EditorCRC: 4300}, true, true},
	}
	for _, tc := range cases {
		apps := &AppList{Mounted: true, Installed: []AppInstalledRow{tc.row}}
		out, err := c.ThemeAppsFrom(ip, apps, nil, list, nil)
		if err != nil {
			t.Fatalf("%s: %v", tc.what, err)
		}
		if len(out.Apps) == 0 == tc.list {
			t.Errorf("%s: enumerated %v, want listed=%v", tc.what, out.Apps, tc.list)
			continue
		}
		if !tc.list {
			continue
		}
		ta := out.Apps[0]
		if ta.HasEditor != tc.editor {
			t.Errorf("%s: has_editor = %v, want %v", tc.what, ta.HasEditor, tc.editor)
		}
		if want := "/editor/" + ip + "/gallery/"; tc.editor && ta.EditorURL != want {
			t.Errorf("%s: editor_url = %q, want %q", tc.what, ta.EditorURL, want)
		}
		if !tc.editor && ta.EditorURL != "" {
			t.Errorf("%s: no editor and still a url %q", tc.what, ta.EditorURL)
		}
	}
}

func TestThemeAppsPageAnswerSplitsThreeDevices(t *testing.T) {
	f := &settingsFake{rows: map[string]string{
		"gallery": `{"slug":"gallery","title":"Gallery","page":"/apps/gallery/"}`,
		"clock":   `{"slug":"clock","title":"Clock"}`,
		"nope":    `{"slug":"nope","title":"Nope"}`,
	}}
	srv := f.serve(t)
	c := NewClient(2 * time.Second)
	c.DevicePort = portOf(t, srv)

	yes, no := true, false
	apps := &AppList{Mounted: true, Installed: []AppInstalledRow{
		{Slug: "gallery", Title: "Gallery", CodeCRC: 7, Editor: &no},
		{Slug: "clock", Title: "Clock", Caps: "themes", CodeCRC: 8, EditorCRC: 9, Editor: &yes},
		{Slug: "nope", Title: "Nope", Caps: "sound", CodeCRC: 10, Editor: &no},
	}}
	out, err := c.ThemeAppsFrom("127.0.0.1", apps, nil, &ThemeList{}, nil)
	if err != nil {
		t.Fatal(err)
	}
	by := map[string]ThemeApp{}
	for _, a := range out.Apps {
		by[a.Slug] = a
	}
	if len(out.Apps) != 2 {
		var got []string
		for _, a := range out.Apps {
			got = append(got, a.Slug)
		}
		t.Fatalf("the enumeration filed %d rows (%s), want the page app and the theme app", len(out.Apps), strings.Join(got, ","))
	}
	g, ok := by["gallery"]
	if !ok || !g.HasPage || g.PageURL != "/apps/127.0.0.1/gallery/" || g.HasEditor {
		t.Errorf("the page-only app: %+v, want HasPage, the hub door as PageURL, and no editor claim", g)
	}
	k, ok := by["clock"]
	if !ok || !k.HasEditor || k.EditorURL != "/editor/127.0.0.1/clock/" || k.HasPage || k.PageURL != "" {
		t.Errorf("the editor app: %+v, want the editor pair and no page claim", k)
	}
	if _, ok := by["nope"]; ok {
		t.Error("the board answered no page for the third app and the enumeration filed a row anyway")
	}
}

// A board that will not answer the settings question at all must not gain a page row:
// AppPageAt's second value is load-bearing, and the enumeration reads it. "Not at all"
// is the transport dying or the answer not being JSON — every HTTP status, even a 500,
// is the board speaking, and its speech is recorded as an answer.
func TestThemeAppsSilentBoardIsNotPageAware(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte("<html>the card is being weird</html>"))
	}))
	c := NewClient(2 * time.Second)
	c.DevicePort = portOf(t, srv)
	if page, answered := c.AppPageAt("127.0.0.1", "gallery"); page != "" || answered {
		t.Errorf("AppPageAt over a board answering junk = %q,%v, want the unanswered pair", page, answered)
	}
	srv.Close() // and now there is no board at all
	if page, answered := c.AppPageAt("127.0.0.1", "gallery"); page != "" || answered {
		t.Errorf("AppPageAt over a dead socket = %q,%v, want the unanswered pair", page, answered)
	}
	no := false
	apps := &AppList{Mounted: true, Installed: []AppInstalledRow{
		{Slug: "gallery", Title: "Gallery", CodeCRC: 7, Editor: &no},
	}}
	out, err := c.ThemeAppsFrom("127.0.0.1", apps, nil, &ThemeList{}, nil)
	if err != nil {
		t.Fatal(err)
	}
	if len(out.Apps) != 0 {
		t.Errorf("a silent board was themed page-aware: %+v", out.Apps)
	}

	// The board's own 404 is an ANSWER, and it answers no.
	srv2 := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, `{"error":"no such app"}`, http.StatusNotFound)
	}))
	defer srv2.Close()
	c2 := NewClient(2 * time.Second)
	c2.DevicePort = portOf(t, srv2)
	if page, answered := c2.AppPageAt("127.0.0.1", "gone"); page != "" || !answered {
		t.Errorf("AppPageAt over a 404 board = %q,%v, want the answered no", page, answered)
	}
}

// settingsFake answers /api/v1/apps/settings?id=<slug> from a table and answers the
// board's own 404 for every other id, the way h_app_settings does for a card with no
// such app.
type settingsFake struct {
	rows map[string]string
}

func (f *settingsFake) serve(t *testing.T) *httptest.Server {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, ok := f.rows[r.URL.Query().Get("id")]
		if r.URL.Path != "/api/v1/apps/settings" || !ok {
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(http.StatusNotFound)
			_, _ = w.Write([]byte(`{"error":"no such app"}`))
			return
		}
		var probe map[string]json.RawMessage
		if err := json.Unmarshal([]byte(body), &probe); err != nil {
			t.Errorf("the fake's own row for %s is not JSON: %v", r.URL.Query().Get("id"), err)
		}
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		_, _ = fmt.Fprint(w, body)
	}))
	t.Cleanup(srv.Close)
	return srv
}

// portOf is the httptest port a client should dial: the tail of the server URL.
func portOf(t *testing.T, srv *httptest.Server) string {
	t.Helper()
	url := strings.TrimPrefix(srv.URL, "http://")
	i := strings.LastIndex(url, ":")
	if i < 0 {
		t.Fatalf("httptest handed us %q, which names no port", srv.URL)
	}
	return url[i+1:]
}

// Bench integration-9b note: the theme upload offered only the clock's themes ("pomodoro app is
// not installed") though /api/v1/apps listed Pomodoro v1.8.1. The card held no .orbapp copies,
// so every row answered editor:false, and only the clock had themes filed to hold its pane up.
// The hub's library carrying a theme for the app is now enough for a pane — the row the bench
// listed, verbatim in its shape.
func TestThemeAppsListsAnAppTheLibraryHasAThemeFor(t *testing.T) {
	ip := "203.0.113.22"
	pom := AppInstalledRow{Slug: "pomodoro", Title: "Pomodoro", Caps: "power, sound, ring, press",
		Serial: 10801, EditorCRC: 1539133207, Editor: bp(false), Version: "v1.8.1+a426eba"}
	apps := &AppList{Mounted: true, Installed: []AppInstalledRow{pom}}
	for _, tc := range []struct {
		what string
		lib  func(string) bool
		want bool
	}{
		{"no library", nil, false},
		{"a library with no pomodoro theme", func(s string) bool { return s == "clock" }, false},
		{"a library that carries pomodoro-scope", func(s string) bool { return s == "pomodoro" }, true},
	} {
		c := &Client{LibraryTheme: tc.lib}
		out, err := c.ThemeAppsFrom(ip, apps, nil, &ThemeList{}, nil)
		if err != nil {
			t.Fatalf("%s: %v", tc.what, err)
		}
		listed := len(out.Apps) == 1 && out.Apps[0].Slug == "pomodoro"
		if listed != tc.want {
			t.Errorf("%s: pomodoro listed=%v, want %v (%+v)", tc.what, listed, tc.want, out.Apps)
		}
	}
}
