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
	"testing"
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
		what string
		row  AppInstalledRow
		list bool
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
