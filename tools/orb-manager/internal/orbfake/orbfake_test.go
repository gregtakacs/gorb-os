package orbfake

import (
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// The double has to be able to refuse the client. If it will answer ?name=, it is back to
// being a copy of the code under test and the suite goes blind the way it was when real
// orbs 400-ed every install. These are the negative controls that make the contract tests
// in internal/orbnet worth anything: they pin the double to the firmware, not to themes.go.

func post(t *testing.T, f *Orb, path string, body []byte) (int, string) {
	t.Helper()
	srv := httptest.NewServer(f)
	t.Cleanup(srv.Close)
	req, err := http.NewRequest(http.MethodPost, srv.URL+path, strings.NewReader(string(body)))
	if err != nil {
		t.Fatal(err)
	}
	req.ContentLength = int64(len(body))
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	b, _ := io.ReadAll(resp.Body)
	return resp.StatusCode, string(b)
}

func get(t *testing.T, f *Orb, path string) (int, string) {
	t.Helper()
	srv := httptest.NewServer(f)
	t.Cleanup(srv.Close)
	resp, err := http.Get(srv.URL + path)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	b, _ := io.ReadAll(resp.Body)
	return resp.StatusCode, string(b)
}

// Addressing a theme by name is what the pre-merge client did, and what no orb answers.
func TestDoubleRefusesEveryNameAddressedVerb(t *testing.T) {
	f := New(Theme{Name: "aurora", Bytes: 100, Serial: 1, OK: true, Active: true})
	for _, route := range []string{
		"/api/v1/sd/bundle?name=aurora",
		"/api/v1/sd/delete?name=aurora",
		"/api/v1/sd/bundle?slug=aurora",
		"/api/v1/sd/bundle?title=Aurora",
		"/api/v1/sd/bundle",
		"/api/v1/sd/delete",
	} {
		code, body := post(t, f, route, nil)
		if code != http.StatusBadRequest || !strings.Contains(body, "not a theme id") {
			t.Errorf("%s answered %d %s, want 400 \"id is missing or not a theme id\" (h_bundle_install)", route, code, body)
		}
	}
}

// h_theme_id_ok is exact: 12 chars of [0-9a-f]. Anything else never touches the card.
func TestDoubleHoldsTheFirmwaresExactIdRule(t *testing.T) {
	f := New(Theme{Name: "aurora", Bytes: 100, Serial: 1, OK: true})
	for _, id := range []string{"9B89025CE7A6", "9b89025ce7a", "9b89025ce7a6f", "gb89025ce7a6",
		"../etc", "aurora", "", "00000000000 ",
		"9b89025ce7a6", "clock--a1b2c3d4e5f6", "clock-x.y-a1b2c3d4e5f6"} {
		code, body := post(t, f, "/api/v1/sd/bundle?id="+id, nil)
		if code != http.StatusBadRequest {
			t.Errorf("id %q accepted with %d %s, want 400", id, code, body)
		}
	}
}

// h_sd's rows carry name, id, why, bytes, serial, ok, active, changed. A title field is
// FORMAT 1 and an absent id means the double stopped matching the firmware.
func TestDoubleEmitsTheFormatTwoRowShape(t *testing.T) {
	f := New(Theme{Name: "aurora", Bytes: 123, Serial: 4, OK: true, Active: true})
	code, body := get(t, f, "/api/v1/sd")
	if code != 200 {
		t.Fatalf("status %d", code)
	}
	for _, want := range []string{`"name":"aurora"`, `"id":"clock-aurora-958c30f62484"`, `"app":"clock"`, `"changed":false`,
		`"try_id":`, `"staged_id":`, `"stored":`, `"active":true`} {
		if !strings.Contains(body, want) {
			t.Errorf("h_sd reply missing %s:\n%s", want, body)
		}
	}
	for _, gone := range []string{`"title":`, `try_slug`, `damage_slug`, `"damage_id":`, `"live":`, `"slot":`} {
		if strings.Contains(body, gone) {
			t.Errorf("h_sd reply still carries FORMAT 1 field %s:\n%s", gone, body)
		}
	}
}

// An upload is filed by the name inside the container, never by the filename it arrived
// under, and a FORMAT-1 container is the artifact no current orb can read.
func TestDoubleFilesUploadsByTheEmbeddedName(t *testing.T) {
	f := New()
	body := container("Mirage \u2014 Gold")
	code, out := post(t, f, "/api/v1/sd/theme", body)
	if code != 200 || !strings.Contains(out, "stored") {
		t.Fatalf("upload answered %d %s", code, out)
	}
	_, list := get(t, f, "/api/v1/sd")
	if !strings.Contains(list, `"name":"Mirage — Gold"`) {
		t.Errorf("uploaded theme not listed under its embedded name: %s", list)
	}
	if !strings.Contains(list, `"id":"clock-mirage-gold-fe74010a96bc"`) {
		t.Errorf("uploaded theme not filed under the compound card stem: %s", list)
	}

	// FORMAT 1: rejected, and nothing filed.
	f2 := New()
	bad := container("skeleton")
	bad[4] = 1
	code, out = post(t, f2, "/api/v1/sd/theme", bad)
	if code != http.StatusUnprocessableEntity {
		t.Errorf("FORMAT 1 upload answered %d %s, want 422", code, out)
	}
	_, list = get(t, f2, "/api/v1/sd")
	if strings.Contains(list, "skeleton") {
		t.Errorf("a FORMAT-1 container was filed: %s", list)
	}
}

// The theme door's duplicate rule is the app door's (bench F3), and the firmware's
// orb_theme_upload_end: a file already filed under the id is "unchanged" only when it is
// byte-identical — 200 stored with "unchanged":true and nothing written. A file whose name
// hashes to the same id but whose bytes differ (here: the same container with a trailer
// after its region, the shape a D43 P7 design takes) is refused 409 without overwrite and
// replaces with it, and the reply never says stored over bytes it kept.
func TestDoubleThemeUploadIsUnchangedOnlyWhenByteIdentical(t *testing.T) {
	f := New()
	a := container("Mirage")
	b := append(append([]byte(nil), a...), make([]byte, 64)...)
	for i := len(a); i < len(b); i++ {
		b[i] = byte(i * 7)
	}
	row := func() (bytes, serial string) {
		t.Helper()
		_, list := get(t, f, "/api/v1/sd")
		i := strings.Index(list, `"name":"Mirage"`)
		if i < 0 {
			t.Fatalf("Mirage not listed: %s", list)
		}
		r := list[i:]
		r = r[:strings.Index(r, "}")]
		field := func(k string) string {
			j := strings.Index(r, `"`+k+`":`)
			if j < 0 {
				t.Fatalf("row has no %s: %s", k, r)
			}
			v := r[j+len(k)+3:]
			return v[:strings.IndexAny(v, ",}")]
		}
		return field("bytes"), field("serial")
	}

	if code, out := post(t, f, "/api/v1/sd/theme", a); code != 200 || !strings.Contains(out, `"state":"stored"`) ||
		strings.Contains(out, "unchanged") {
		t.Fatalf("first upload answered %d %s, want 200 stored without unchanged", code, out)
	}
	bytes0, serial0 := row()

	// Byte-identical, with and without overwrite: unchanged, nothing written.
	for _, route := range []string{"/api/v1/sd/theme", "/api/v1/sd/theme?overwrite=1"} {
		code, out := post(t, f, route, a)
		if code != 200 || !strings.Contains(out, `"state":"stored"`) || !strings.Contains(out, `"unchanged":true`) {
			t.Errorf("identical re-send to %s answered %d %s, want 200 stored unchanged:true", route, code, out)
		}
		if by, se := row(); by != bytes0 || se != serial0 {
			t.Errorf("an unchanged re-send rewrote the row: bytes %s serial %s, want %s %s", by, se, bytes0, serial0)
		}
	}

	// Same id, different bytes, no overwrite: 409 with a commit token, the old bytes stay.
	code, out := post(t, f, "/api/v1/sd/theme", b)
	if code != http.StatusConflict || !strings.Contains(out, `"overwrite":false`) || strings.Contains(out, "stored") {
		t.Errorf("same-id different-bytes upload answered %d %s, want 409 overwrite:false", code, out)
	}
	if by, _ := row(); by != bytes0 {
		t.Errorf("a refused upload changed the row's bytes to %s (want %s)", by, bytes0)
	}

	// The same file with overwrite: replaced, and not called unchanged.
	code, out = post(t, f, "/api/v1/sd/theme?overwrite=1", b)
	if code != 200 || !strings.Contains(out, `"state":"stored"`) || strings.Contains(out, "unchanged") {
		t.Errorf("overwrite=1 answered %d %s, want 200 stored without unchanged", code, out)
	}
	if by, se := row(); by == bytes0 || se == serial0 {
		t.Errorf("overwrite=1 left the row at bytes %s serial %s", by, se)
	}
	// And the bytes it now holds are the ones an identical re-send is measured against.
	if code, out = post(t, f, "/api/v1/sd/theme", b); code != 200 || !strings.Contains(out, `"unchanged":true`) {
		t.Errorf("re-send of the replacing file answered %d %s, want 200 unchanged:true", code, out)
	}
	if code, out = post(t, f, "/api/v1/sd/theme", a); code != http.StatusConflict {
		t.Errorf("the original bytes, after the replace, answered %d %s, want 409", code, out)
	}
}

// The staged-commit road files bytes too, so what it filed is what "identical" is
// measured against afterwards; and a seeded row, whose bytes the double never saw, is
// never called identical — the firmware's fail-safe direction for a card file it cannot
// read.
func TestDoubleThemeCommitAndSeededRowsFollowTheByteRule(t *testing.T) {
	f := New()
	a := container("Mirage")
	b := append(append([]byte(nil), a...), 1, 2, 3, 4)
	if code, out := post(t, f, "/api/v1/sd/theme", a); code != 200 {
		t.Fatalf("first upload answered %d %s", code, out)
	}
	code, out := post(t, f, "/api/v1/sd/theme", b)
	i := strings.Index(out, `"commit":"`)
	if code != http.StatusConflict || i < 0 {
		t.Fatalf("different bytes answered %d %s, want 409 with a commit token", code, out)
	}
	tok := out[i+len(`"commit":"`):]
	tok = tok[:strings.Index(tok, `"`)]
	if code, out = post(t, f, "/api/v1/sd/theme?commit="+tok, nil); code != 200 {
		t.Fatalf("commit answered %d %s", code, out)
	}
	if code, out = post(t, f, "/api/v1/sd/theme", b); code != 200 || !strings.Contains(out, `"unchanged":true`) {
		t.Errorf("re-send of the committed bytes answered %d %s, want 200 unchanged:true", code, out)
	}

	seeded := New(Theme{Name: "aurora", Bytes: len(container("aurora")), Serial: 1, OK: true, Active: true})
	if code, out = post(t, seeded, "/api/v1/sd/theme", container("aurora")); code != http.StatusConflict ||
		strings.Contains(out, "unchanged") {
		t.Errorf("upload over a seeded row answered %d %s, want 409 (bytes never seen are never identical)", code, out)
	}
}

// Content-Length is mandatory: without it a vanished client and a finished upload are the
// same request, and a partial file must never be reachable under a loadable name.
func TestDoubleDemandsContentLength(t *testing.T) {
	f := New()
	srv := httptest.NewServer(f)
	t.Cleanup(srv.Close)
	req, _ := http.NewRequest(http.MethodPost, srv.URL+"/api/v1/sd/theme", strings.NewReader(string(container("x"))))
	req.ContentLength = -1
	delete(req.Header, "Content-Length")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	b, _ := io.ReadAll(resp.Body)
	if resp.StatusCode != http.StatusLengthRequired || !strings.Contains(string(b), "Content-Length required") {
		t.Errorf("no-Content-Length upload answered %d %s, want 411", resp.StatusCode, b)
	}
}

// container is the package's own FORMAT 3 writer. The test file used to keep a second,
// header-only copy, which is how it came to be filing a container no orb would mount: a
// fixture written from the layout has one place to be wrong.
func container(name string) []byte { return Container(name) }

// The id rule and the firmware's must agree on the same answer, or the double is addressing
// files its own list is not naming.
func TestDoubleIdsAreTheFirmwaresHash(t *testing.T) {
	for _, tc := range []struct{ name, id string }{
		{"aurora", "clock-aurora-958c30f62484"},
		{"Aurora", "clock-aurora-fede927ce7de"},
		{"Neon", "clock-neon-7dec75fbb470"},
		{"Mirage — Gold", "clock-mirage-gold-fe74010a96bc"},
		{"!!!", "clock-theme-ffe5e525fbe3"},
	} {
		if got := themeID("clock", tc.name); got != tc.id {
			t.Errorf("themeID(\"clock\", %q) = %s, want %s from tools/orbtheme.py", tc.name, got, tc.id)
		}
	}
}

// The mode door keeps answering after §66 deleted the AP-only mode (old hubs still
// call it), and its answers must be the firmware's: "ap" is refused, "sta" and "" are the
// no-op the station default now is, and anything else is a 400. A double that still
// accepted "ap" would let a hub test drive an orb into a state no orb can boot.
func TestModeDoorMatchesNetModeSet(t *testing.T) {
	for _, tc := range []struct {
		name, body string
		code       int
	}{
		{"ap is gone", `{"mode":"ap"}`, 409},
		{"sta", `{"mode":"sta"}`, 200},
		{"empty is the default", `{"mode":""}`, 200},
		{"wrong case", `{"mode":"AP"}`, 400},
		{"too long", `{"mode":"station"}`, 400},
		{"no key", `{}`, 400},
	} {
		f := New()
		f.SetSTA(true)
		code, body := post(t, f, "/api/v1/wifi/mode", []byte(tc.body))
		if code != tc.code {
			t.Errorf("%s: POST /wifi/mode %s -> %d, want %d (%s)", tc.name, tc.body, code, tc.code, body)
		}
		if tc.code == 200 && !strings.Contains(body, `"mode":"sta"`) {
			t.Errorf("%s: reply %s does not name the station mode", tc.name, body)
		}
		// Nothing about the radio changes: the station keeps its lease either way.
		if _, sb := get(t, f, "/api/v1/status"); !strings.Contains(sb, `"state":"connected"`) {
			t.Errorf("%s: the mode door changed the radio: %s", tc.name, sb)
		}
	}
}

// The mode refusals quote their own two values, so the firmware's C text carries three
// backslashes where the wire carries one and the shared sentence scrape would call a real
// message missing. Compared with the escapes stripped from both sides instead: word for
// word still honest, and it fails on a reworded sentence rather than on its punctuation.
func TestModeRefusalTextIsTheFirmwares(t *testing.T) {
	net := glueC.ReplaceAllString(firmwareSrc(t, "net", "orb_net.c"), "")
	strip := strings.NewReplacer(`\`, "", `"`, "")
	hay := strip.Replace(net)
	for _, body := range []string{noModeBody, badModeBody, modeGoneBody, apOpenGoneBody} {
		sentence := strings.TrimSuffix(strings.TrimPrefix(body, `{"error":"`), `"}`)
		if sentence == body {
			t.Fatalf("%s is not in the shape the doors send", body)
		}
		if !strings.Contains(hay, strip.Replace(sentence)) {
			t.Errorf("double refuses mode with %q, which is not a sentence in orb_net.c", sentence)
		}
	}
}
