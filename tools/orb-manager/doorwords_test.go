package main

import (
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

// The doors' sentences are words (words-all, owner 2026-11-23: "all of it in 1.9.0"). Each area
// is provoked once here: the answer carries its code (or, on the editor listener, the kit's
// words) and vars beside the English, and the English reads word for word as it did when it
// was a literal in the handler.

// doorAnswer decodes a JSON refusal.
func doorAnswer(t *testing.T, what, body string) map[string]any {
	t.Helper()
	var env map[string]any
	if err := json.Unmarshal([]byte(body), &env); err != nil {
		t.Fatalf("%s: not JSON: %v (%s)", what, err, body)
	}
	return env
}

func doorSaid(t *testing.T, what string, env map[string]any, field, code, english string, vars map[string]any) {
	t.Helper()
	if env[field] != code || env["error"] != english {
		t.Errorf("%s: %s %v, error %q; want %s %q", what, field, env[field], env["error"], code, english)
	}
	got, _ := env["vars"].(map[string]any)
	for k, v := range vars {
		if got[k] != v {
			t.Errorf("%s: vars %v, want %s = %v", what, got, k, v)
		}
	}
}

// the control guard: a request without the launch's token
func TestControlRefusalsAreCoded(t *testing.T) {
	_, srv := securedHub(t)
	resp := postReset(t, srv, nil)
	defer resp.Body.Close()
	env := doorAnswer(t, "untokened POST", readAll(t, resp))
	doorSaid(t, "untokened POST", env, "code", "hub.refuse.control-token-missing",
		"missing or wrong X-Orb-Token: reload the Orb Manager page to pick up this launch's token, or send the header when scripting the hub",
		map[string]any{"header": "X-Orb-Token"})
	if env["ok"] != false {
		t.Errorf("the refusal lost its ok:false: %v", env)
	}
	// a plain page (a path outside /api/ and /orb/) is the English alone
	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodGet, "/runtime/x", nil)
	reject(rec, req, http.StatusForbidden, refuse("hub.refuse.cross-origin-control"))
	if got := strings.TrimSpace(rec.Body.String()); got != "cross-origin request refused: this hub acts only on requests from its own page" {
		t.Errorf("the plain refusal reads %q", got)
	}
}

// the editor listener answers in the kit's words, which every editor loads
func TestEditorListenerRefusalsAreKitWords(t *testing.T) {
	s, _ := editorHub(t, "203.0.113.7", nil, nil)
	rec := editorListenerGet(t, s, "/api/library/entries?app=clock", false, nil)
	env := doorAnswer(t, "untokened editor call", rec.Body.String())
	doorSaid(t, "untokened editor call", env, "words", "door.editor-token-missing",
		"missing or wrong X-Orb-Editor: this route answers only the editor page this hub opened",
		map[string]any{"header": "X-Orb-Editor"})
	rec = editorListenerGet(t, s, "/api/library/entries", true, nil)
	doorSaid(t, "an editor call naming no app", doorAnswer(t, "no app", rec.Body.String()), "words", "door.scope-no-app",
		"this editor is the clock app's: name its app (?app=clock)", map[string]any{"scope": "clock", "param": "app"})
	if rec.Code != http.StatusForbidden {
		t.Errorf("the scope refusal moved its status: %d", rec.Code)
	}
}

// every door.* key the hub names is an entry of the kit's words, and each entry is named
func TestEditorListenerKitKeysAreWords(t *testing.T) {
	keyRe := regexp.MustCompile(`"(door\.[a-z0-9-]+)"`)
	named := map[string]bool{}
	files, _ := filepath.Glob("*.go")
	for _, f := range files {
		if strings.HasSuffix(f, "_test.go") {
			continue
		}
		raw, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		for _, m := range keyRe.FindAllStringSubmatch(string(raw), -1) {
			named[m[1]] = true
			if kitSentence(m[1], nil) == m[1] {
				t.Errorf("%s names %s, which the kit's words do not hold", f, m[1])
			}
		}
	}
	if len(named) < 10 {
		t.Errorf("found only %d door.* keys: the scan is not reading the listener", len(named))
	}
	raw, err := webFS.ReadFile("web/runtime/studio@1/words.en.js")
	if err != nil {
		t.Fatal(err)
	}
	for _, m := range keyRe.FindAllStringSubmatch(string(raw), -1) {
		if !named[m[1]] {
			t.Errorf("the kit's words hold %s and no door answers it", m[1])
		}
	}
}

// the page relay, the /orb/ proxy and the editor door's JSON: code and vars beside the English
func TestRelayAndProxyRefusalsAreCoded(t *testing.T) {
	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodOptions, "/pageapi/203.0.113.7/clock/x", nil)
	req.Header.Set("Origin", "null")
	req.Header.Set("Sec-Fetch-Site", "cross-site")
	req.Header.Set("Access-Control-Request-Method", http.MethodGet)
	req.Header.Set("Access-Control-Request-Headers", "x-evil")
	pagePreflight(rec, req)
	doorSaid(t, "a preflight naming a header", doorAnswer(t, "preflight", rec.Body.String()), "code",
		"hub.refuse.page-relay-takes-no-header", "the page relay takes no x-evil header", map[string]any{"header": "x-evil"})

	// the /orb/ proxy's own refusals carry their code beside the English too (a lower layer's
	// text, such as the dial's, goes as sent)
	s := newHub()
	rec = httptest.NewRecorder()
	s.proxyOrb(rec, httptest.NewRequest(http.MethodGet, "/orb/not-an-ip/api/v1/status", nil))
	if env := doorAnswer(t, "proxy", rec.Body.String()); env["error"] != "expected /orb/<ipv4>/api/v1/..." || env["code"] != "hub.refuse.expected-shape" {
		t.Errorf("a proxy path with no address answers %v", env)
	}

	// a sentinel said as its cause keeps its errors.Is and its words
	err := sayAs(errPageTooBig, "hub.refuse.page-member-over-cap-by", "size", 9, "cap", 8)
	if !errors.Is(err, errPageTooBig) || err.Error() != "member past the hub's page member cap: 9 B past 8 B" || saidOf(err).Code != "hub.refuse.page-member-over-cap-by" {
		t.Errorf("sayAs = %q (is the cap: %v)", err, errors.Is(err, errPageTooBig))
	}
	rec = httptest.NewRecorder()
	editorRefused(rec, httptest.NewRequest(http.MethodGet, "/editor/203.0.113.7/clock/", nil), err)
	doorSaid(t, "the editor door's JSON", doorAnswer(t, "editorRefused", rec.Body.String()), "code",
		"hub.refuse.page-member-over-cap-by", err.Error(), map[string]any{"size": 9.0, "cap": 8.0})
}

// the pairing doors' shape checks and the cable's NAK words
func TestPairingShapeRefusalsAreCoded(t *testing.T) {
	s := newHub()
	rec := httptest.NewRecorder()
	s.h_orbPair(rec, httptest.NewRequest(http.MethodPost, "/api/orb/pair", strings.NewReader(`{"ip":"orb.local"}`)))
	doorSaid(t, "a pair with no address", doorAnswer(t, "pair", rec.Body.String()), "code",
		"hub.refuse.pair-ip-not-ipv4", "the ip is not an IPv4 address", nil)
	if rec.Code != http.StatusBadRequest {
		t.Errorf("status %d", rec.Code)
	}
	if got := cableNakSentence("full"); saidOf(got) == nil || got.Error() != "this orb already has 8 paired callers; remove one first" {
		t.Errorf("the full NAK reads %v", got)
	}
}

// the seed gate's lines: the verify step carries its words, the error is still a seed failure
func TestSeedGateLinesAreCoded(t *testing.T) {
	err := errSeed("hub.line.seed.card-holds-no-theme")
	st := seedStepOf(err)
	if st.Note != "the card holds no theme, so the clock has no face to wear" || st.Code != "hub.line.seed.card-holds-no-theme" || st.Action != "refused" {
		t.Errorf("the refused line = %+v", st)
	}
	if !isSeedFailure(err) || err.Error() != st.Note {
		t.Errorf("errSeed lost its class or its English: %v", err)
	}
	if v := seedStep("verified", seedNote(seedFacts{OnGlass: true})); v.Note != "clock on the glass, theme on the card" || v.Code != "hub.line.seed.verified-on-glass" {
		t.Errorf("the verified line = %+v", v)
	}
}

// the library's door and its listing: a refusal with code, a refused row with its words
func TestLibraryRefusalsAreCoded(t *testing.T) {
	s := newHub()
	rec := httptest.NewRecorder()
	s.h_appsImport(rec, httptest.NewRequest(http.MethodPost, "/api/apps/import", strings.NewReader("")))
	doorSaid(t, "an empty import", doorAnswer(t, "import", rec.Body.String()), "code",
		"hub.refuse.no-container-in-the-body", "no container in the request body", nil)
	_, err := (&Library{}).Drop("bogus", "clock")
	if r := saidOf(err); r == nil || r.Code != "hub.refuse.drop-kind" || err.Error() != `kind must be app or theme, not "bogus"` {
		t.Errorf("Drop(bogus) = %v", err)
	}
	dir := t.TempDir()
	var out LibraryPayload
	listAppLibrary(filepath.Join(dir, "missing"), &out)
	if len(out.Refused) != 1 || out.Refused[0].Code != "hub.refuse.library-dir-unreadable" || !strings.HasPrefix(out.Refused[0].Why, "the directory cannot be read: ") {
		t.Errorf("an unreadable directory lists as %+v", out.Refused)
	}
}

// a phrase inside a shape is its own sentence: nested, for the hub's page and for the kit's
func TestNestedShapeSentences(t *testing.T) {
	r := refuse("hub.refuse.expected-rev", "what", refuse("hub.refuse.rev-the-save-this-design-continues"))
	if r.Error() != "expected ?rev=<the save this design continues>" {
		t.Errorf("the rev shape reads %q", r.Error())
	}
	b, _ := json.Marshal(r.Vars)
	if string(b) != `{"what":{"code":"hub.refuse.rev-the-save-this-design-continues","vars":{}}}` {
		t.Errorf("the nested phrase marshals as %s", b)
	}
	j := jrefuse(http.StatusBadRequest, "bad", "journal.expected-jrev", "what", jrefuse(http.StatusBadRequest, "bad", "journal.jrev-the-journals-revision"))
	if j.Error() != "expected jrev=<the journal's revision>" {
		t.Errorf("the jrev shape reads %q", j.Error())
	}
	b, _ = json.Marshal(j.vars)
	if string(b) != `{"what":{"vars":{},"words":"journal.jrev-the-journals-revision"}}` {
		t.Errorf("the nested kit phrase marshals as %s", b)
	}
}

// a sentence in a page the hub writes whole: the entry escaped, a value escaped, markup kept
func TestHubHTMLEscapesTheSentenceAndKeepsItsMarkup(t *testing.T) {
	if got := hubHTML(refuse("hub.http.editor-why"), map[string]string{"why": "<code>x</code>"}); got != "Why: <code>x</code>." {
		t.Errorf("markup var = %q", got)
	}
	if got := hubHTML(refuse("hub.http.editor-ships-no-file", "file", `<a href="x">`), nil); got != "this app's editor ships no &lt;a href=&#34;x&#34;&gt;" {
		t.Errorf("escaped var = %q", got)
	}
	if got := hubJSText.Replace(`it's </script>`); got != `it\'s \x3c/script>` {
		t.Errorf("the script string = %q", got)
	}
}
