package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"html"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"sync"
	"testing"
)

// Orb Manager's words (clock-bench-phase1-design §4.2, P1-11). The page's sentences live in
// web/words.en.js (words:hub@en) under keys: index.html names them in data-w attributes, app.js
// and tabs.js ask for them with W("key", {vars}). The suite's prose checks read the page as it
// reads to the owner: wordsReads puts each key's English back where the key is named, so a check
// that a caption says what it does reads the caption through the words file, by key.

type hubWord struct {
	Text json.RawMessage `json:"text"`
	Hint json.RawMessage `json:"hint"`
	Web  json.RawMessage `json:"web"`
}

var (
	hubWordsOnce sync.Once
	hubWordsMap  map[string]hubWord
	hubWordsErr  error
)

// loadHubWords parses web/words.en.js: comment lines, then the one assignment of a JSON object.
func loadHubWords() (map[string]hubWord, error) {
	hubWordsOnce.Do(func() {
		raw, err := os.ReadFile(filepath.Join("web", "words.en.js"))
		if err != nil {
			hubWordsErr = err
			return
		}
		m := regexp.MustCompile(`(?s)\(window\.OrbData = window\.OrbData \|\| \{\}\)\["words:hub@en"\] = (\{.*\});\s*$`).FindSubmatch(raw)
		if m == nil {
			hubWordsErr = errors.New("web/words.en.js is not one words:hub@en assignment")
			return
		}
		hubWordsErr = json.Unmarshal(m[1], &hubWordsMap)
	})
	return hubWordsMap, hubWordsErr
}

func hubWords(t *testing.T) map[string]hubWord {
	t.Helper()
	w, err := loadHubWords()
	if err != nil {
		t.Fatalf("web/words.en.js: %v", err)
	}
	return w
}

// wordValue is an entry field as the page draws it with no vars: a string, or a plural's "other".
func wordValue(raw json.RawMessage) string {
	if len(raw) == 0 {
		return ""
	}
	var s string
	if json.Unmarshal(raw, &s) == nil {
		return s
	}
	var forms map[string]string
	if json.Unmarshal(raw, &forms) == nil {
		return forms["other"]
	}
	return ""
}

// hubText is a key's English; a key the file lacks fails the test.
func hubText(t *testing.T, key string) string {
	t.Helper()
	e, ok := hubWords(t)[key]
	if !ok {
		t.Fatalf("words:hub@en has no %q", key)
	}
	return wordValue(e.Text)
}

// hubForms is every form of a key's text (a plural's one and other), so a check can read each.
func hubForms(t *testing.T, key string) []string {
	t.Helper()
	e, ok := hubWords(t)[key]
	if !ok {
		t.Fatalf("words:hub@en has no %q", key)
	}
	var s string
	if json.Unmarshal(e.Text, &s) == nil {
		return []string{s}
	}
	var forms map[string]string
	_ = json.Unmarshal(e.Text, &forms)
	out := []string{}
	for _, v := range forms {
		out = append(out, v)
	}
	sort.Strings(out)
	return out
}

var (
	wCallRe   = regexp.MustCompile(`(^|[^A-Za-z0-9_$.])W(\.rich|\.hint|\.label)?\("([a-z0-9]+(?:\.[a-z0-9-]+)+)"`)
	dataWRe   = regexp.MustCompile(`\sdata-w="([a-z0-9]+(?:\.[a-z0-9-]+)+(?: [a-z0-9]+(?:\.[a-z0-9-]+)+)*)"`)
	dataWARe  = regexp.MustCompile(`\sdata-w-(title|placeholder|aria-label|alt)="([a-z0-9]+(?:\.[a-z0-9-]+)+)"`)
	slotRe    = regexp.MustCompile(`\{[a-z]+\}`)
	varNameRe = regexp.MustCompile(`([{,]\s*)[a-z]+: `)
)

// jsQuote is a JS string literal of s, as the code would have written it before the move.
func jsQuote(s string) string {
	var b bytes.Buffer
	enc := json.NewEncoder(&b)
	enc.SetEscapeHTML(false)
	_ = enc.Encode(s)
	return strings.TrimRight(b.String(), "\n")
}

// callEnd is the index just past the ) that closes the call whose ( is at open: strings,
// template literals and nesting are walked, so the vars object may hold any expression.
func callEnd(src string, open int) int {
	depth := 0
	for i := open; i < len(src); i++ {
		switch c := src[i]; c {
		case '(', '{', '[':
			depth++
		case ')', '}', ']':
			depth--
			if depth == 0 {
				return i + 1
			}
		case '"', '\'', '`':
			for i++; i < len(src) && src[i] != c; i++ {
				if src[i] == '\\' {
					i++
				}
			}
		}
	}
	return len(src)
}

// wordsReads is a page file as it reads: every W("key", …) call in its code becomes the
// key's English as a string literal (its vars kept beside it in a comment), every data-w element holds its English (a slotted
// entry's text with the slots left out), every data-w-<attr> is the attribute in English.
func wordsReads(t *testing.T, src string) string {
	t.Helper()
	return expandWords(hubWords(t), src)
}

// readPage is os.ReadFile for the suite's checks: a page file comes back as it reads.
func readPage(name string) ([]byte, error) {
	raw, err := os.ReadFile(name)
	if err != nil {
		return raw, err
	}
	return pageBytes(name, raw)
}

// readPageFS is webFS.ReadFile, the same way.
func readPageFS(name string) ([]byte, error) {
	raw, err := webFS.ReadFile(name)
	if err != nil {
		return raw, err
	}
	return pageBytes(name, raw)
}

func pageBytes(name string, raw []byte) ([]byte, error) {
	for _, f := range hubPageFiles {
		if filepath.ToSlash(name) == "web/"+f {
			w, err := loadHubWords()
			if err != nil {
				return nil, err
			}
			return []byte(expandWords(w, string(raw))), nil
		}
	}
	return raw, nil
}

func expandWords(words map[string]hubWord, src string) string {
	var out strings.Builder
	at := 0
	for _, m := range wCallRe.FindAllStringSubmatchIndex(src, -1) {
		start := m[0] + (m[3] - m[2])
		if start < at {
			continue
		}
		key := src[m[6]:m[7]]
		e, ok := words[key]
		if !ok {
			continue
		}
		val := wordValue(e.Text)
		if m[4] >= 0 && src[m[4]:m[5]] == ".hint" {
			val = wordValue(e.Hint)
		}
		open := m[1] - len(key) - 3
		out.WriteString(src[at:start])
		out.WriteString(jsQuote(val))
		at = callEnd(src, open)
		// the call's values stay beside the words, as a comment: a check that the code reads a
		// field (chosen.mac, i.offset) still finds it where the sentence is drawn. The
		// placeholders' names are left out, so a value is never read as a request's field
		if rest := strings.TrimSpace(src[m[1] : at-1]); rest != "" {
			out.WriteString(" /*" + varNameRe.ReplaceAllString(strings.TrimPrefix(rest, ","), "$1") + " */")
		}
	}
	out.WriteString(src[at:])
	s := out.String()
	s = dataWARe.ReplaceAllStringFunc(s, func(a string) string {
		m := dataWARe.FindStringSubmatch(a)
		return a + " " + m[1] + `="` + strings.ReplaceAll(wordValue(words[m[2]].Text), `"`, "&quot;") + `"`
	})
	var b strings.Builder
	at = 0
	for _, m := range dataWRe.FindAllStringSubmatchIndex(s, -1) {
		end := strings.IndexByte(s[m[1]:], '>')
		if end < 0 {
			continue
		}
		end += m[1] + 1
		b.WriteString(s[at:end])
		var texts []string
		for _, k := range strings.Fields(s[m[2]:m[3]]) {
			texts = append(texts, strings.TrimSpace(slotRe.ReplaceAllString(wordValue(words[k].Text), "")))
		}
		b.WriteString(html.EscapeString(strings.Join(texts, " ")))
		at = end
	}
	b.WriteString(s[at:])
	return b.String()
}

// pageAsRead is a file as the suite reads it: a page file through its words, any other as it is.
func pageAsRead(t *testing.T, name, src string) string {
	t.Helper()
	for _, f := range hubPageFiles {
		if filepath.ToSlash(name) == "web/"+f {
			return wordsReads(t, src)
		}
	}
	return src
}

// readWebFileRaw is a page file as written, keys and all, for a check that counts keys.
func readWebFileRaw(t *testing.T, name string) string {
	t.Helper()
	b, err := os.ReadFile(filepath.Join("web", name))
	if err != nil {
		t.Fatalf("read web/%s: %v", name, err)
	}
	return string(b)
}

// hubPageFiles are the files whose words live in words:hub@en.
var hubPageFiles = []string{"index.html", "app.js", "tabs.js"}

// Every key the page names is an entry of words:hub@en, and every entry is named by the page
// (an entry nothing draws is a sentence Zion would translate for nothing).
func TestHubWordsEveryKeyThePageNamesIsInTheWordsFile(t *testing.T) {
	words := hubWords(t)
	used := map[string]bool{}
	keyRe := regexp.MustCompile(`"(hub\.[a-z0-9]+(?:\.[a-z0-9-]+)*)"`)
	for _, f := range hubPageFiles {
		raw, err := os.ReadFile(filepath.Join("web", f))
		if err != nil {
			t.Fatal(err)
		}
		src := string(raw)
		for _, m := range wCallRe.FindAllStringSubmatch(src, -1) {
			if _, ok := words[m[3]]; !ok {
				t.Errorf("web/%s asks for %q, which words:hub@en lacks", f, m[3])
			}
		}
		for _, re := range []*regexp.Regexp{dataWRe, dataWARe} {
			for _, m := range re.FindAllStringSubmatch(src, -1) {
				for _, k := range strings.Fields(m[len(m)-1]) {
					if _, ok := words[k]; !ok {
						t.Errorf("web/%s names %q, which words:hub@en lacks", f, k)
					}
					used[k] = true
				}
			}
		}
		for _, m := range keyRe.FindAllStringSubmatch(src, -1) {
			used[m[1]] = true
		}
	}
	for k := range words {
		if !used[k] && !hubSaidEntry(k) {
			t.Errorf("words:hub@en holds %q and no page file names it", k)
		}
	}
}

// hubSaidEntry is an entry the hub says by its code rather than the page by its key: a refusal,
// a plain page's sentence, a streamed run's line. The page draws them through said(), and
// TestHubRefusalCodesAreWords holds each to a Go file that says it.
func hubSaidEntry(k string) bool {
	for _, p := range []string{"hub.refuse.", "hub.http.", "hub.line.", "hub.shared.", "hub.settings."} {
		if strings.HasPrefix(k, p) {
			return true
		}
	}
	return false
}

// P1-11c: every code the hub answers a refusal with is an entry of words:hub@en, and every
// hub.refuse, hub.http, hub.line and hub.shared entry is a sentence some handler says.
func TestHubRefusalCodesAreWords(t *testing.T) {
	words := hubWords(t)
	files, _ := filepath.Glob("*.go")
	// every way a sentence leaves the hub by its code: a refusal, a plain page's English, a stream
	// frame's line, a step's note, a plan entry's label, a seed gate's sentence, a sentence said
	// as its cause (sayAs)
	codeRe := regexp.MustCompile(`\b(?:refuse|hubSay|say|planLabel|errSeed)\("([a-z0-9.-]+)"|\b(?:sayFrame\("[a-z_]+"|sayAs\([^,()]+), "([a-z0-9.-]+)"`)
	seen := map[string]bool{}
	for _, f := range files {
		if strings.HasSuffix(f, "_test.go") {
			continue
		}
		raw, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		for _, m := range codeRe.FindAllStringSubmatch(string(raw), -1) {
			code := m[1] + m[2]
			seen[code] = true
			if _, ok := words[code]; !ok {
				t.Errorf("%s says %q, which words:hub@en lacks", f, code)
			}
		}
	}
	if len(seen) < 25 {
		t.Errorf("only %d refusal codes found; the scan is not reading the handlers", len(seen))
	}
	for k := range words {
		if hubSaidEntry(k) && !seen[k] {
			t.Errorf("words:hub@en holds the hub's sentence %q and no handler says it", k)
		}
	}
	// the English a refusal answers is its entry's, filled
	if got := hubSentence("hub.refuse.no-such-entry", map[string]any{"name": "Luna", "app": "clock"}); got != "no “Luna” in the clock library on this hub" {
		t.Errorf("hubSentence = %q", got)
	}
	if got := refuse("hub.refuse.name-characters").Error(); got != themeNameRefusalChars {
		t.Errorf("the name rule's refusal reads %q, the constant %q", got, themeNameRefusalChars)
	}
}

// index.html loads the shared lookup and the hub's words before app.js, which fills the page.
func TestHubWordsLoadBeforeTheClient(t *testing.T) {
	page := readWebFile(t, "index.html")
	iw, ih, ia := strings.Index(page, `src="/runtime/ui@1/words.js"`), strings.Index(page, `src="/web/words.en.js"`), strings.Index(page, `src="/web/app.js"`)
	if iw < 0 || ih < 0 || ia < 0 || !(iw < ih && ih < ia) {
		t.Fatalf("index.html must load ui@1/words.js, then web/words.en.js, then app.js (at %d, %d, %d)", iw, ih, ia)
	}
	app := readWebFile(t, "app.js")
	if !strings.Contains(app, `const W = OrbStudio.words("hub");`) || !strings.Contains(app, "fillWords(document);") {
		t.Fatal("app.js must take the hub's words and fill the page's data-w attributes first")
	}
}

// A data-w element with children names each child a slot its entry places: a child with no
// slot would be dropped when the words fill the element.
func TestHubWordsSlottedElementsNameEveryChild(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("web", "index.html"))
	if err != nil {
		t.Fatal(err)
	}
	page := regexp.MustCompile(`(?s)<!--.*?-->`).ReplaceAllString(string(raw), "")
	open := regexp.MustCompile(`<([a-z0-9]+)\b[^>]*\sdata-w="([^"]+)"[^>]*>`)
	for _, m := range open.FindAllStringSubmatchIndex(page, -1) {
		tag, key := page[m[2]:m[3]], page[m[4]:m[5]]
		closeAt := strings.Index(page[m[1]:], "</"+tag+">")
		if closeAt < 0 {
			t.Errorf("data-w=%q: no </%s>", key, tag)
			continue
		}
		inner := page[m[1] : m[1]+closeAt]
		if strings.TrimSpace(inner) == "" {
			continue
		}
		text := hubText(t, key)
		// the direct children: tags at depth 0 of inner
		depth := 0
		for _, c := range regexp.MustCompile(`</?([a-z0-9]+)\b[^>]*>`).FindAllStringSubmatch(inner, -1) {
			void := regexp.MustCompile(`^(input|br|img|hr)$`).MatchString(c[1])
			if strings.HasPrefix(c[0], "</") {
				depth--
				continue
			}
			if depth == 0 {
				sm := regexp.MustCompile(`\sdata-w-slot="([a-z]+)"`).FindStringSubmatch(c[0])
				if sm == nil {
					t.Errorf("data-w=%q: its child %s has no data-w-slot", key, c[0])
				} else if !strings.Contains(text, "{"+sm[1]+"}") {
					t.Errorf("data-w=%q: its entry %q does not place {%s}", key, text, sm[1])
				}
			}
			if !void {
				depth++
			}
		}
	}
}

// A refusal a page shows carries its code and vars beside the English it always had: the
// name taken under another spelling, provoked through the design door.
func TestHubRefusalAnswersCarryCodeAndVars(t *testing.T) {
	s, _, _ := libHub(t)
	if env := designCall(t, s, http.MethodPost, "/api/design/save?app=clock&name=Big%20sub", designDoc("Big sub", "v1.2.16", 1)); env["ok"] != true {
		t.Fatalf("save: %v", env)
	}
	env := designCall(t, s, http.MethodPost, "/api/design/save?app=clock&name=big%20SUB", designDoc("big SUB", "v1.2.16", 1))
	if env["code"] != "hub.refuse.name-taken-under-another-spelling" {
		t.Fatalf("code = %v, want the name-taken refusal: %v", env["code"], env)
	}
	vars, _ := env["vars"].(map[string]any)
	if vars["name"] != "Big sub" || vars["app"] != "clock" {
		t.Errorf("vars = %v, want name Big sub and app clock", env["vars"])
	}
	if env["error"] != "a design called “Big sub” is already in the clock library on this hub, under another spelling of its name" {
		t.Errorf("error = %q: the English a refusal answers must not change", env["error"])
	}
	env = designCall(t, s, http.MethodPost, "/api/design/save?app=clock&name=a%2Fb", designDoc("x", "v1.2.16", 1))
	if env["code"] != "hub.refuse.name-characters" || env["error"] != themeNameRefusalChars {
		t.Errorf("the character rule answers %v / %q", env["code"], env["error"])
	}
}

// a stream frame, a step's note and a plan entry's label carry their words beside the English,
// and a sentence riding in another's vars reaches the page as {code, vars}
func TestStreamLinesCarryTheirWords(t *testing.T) {
	const code, want = "hub.refuse.no-such-entry", "no “Luna” in the clock library on this hub"
	f := sayFrame("log", code, "name", "Luna", "app", "clock")
	if f["log"] != want || f["code"] != code || f["vars"].(map[string]any)["name"] != "Luna" {
		t.Errorf("sayFrame = %v", f)
	}
	st := installStep{Step: "clock", Action: "refused"}.say(code, "name", "Luna", "app", "clock")
	b, _ := json.Marshal(st)
	if st.Note != want || !strings.Contains(string(b), `"code":"`+code+`"`) || !strings.Contains(string(b), `"vars":{"app":"clock","name":"Luna"}`) {
		t.Errorf("installStep.say = %s", b)
	}
	p := planLabel(code, "check", "wait", 30, "name", "Luna", "app", "clock")
	if p.Label != want || p.Code != code || p.ID != "check" || p.Budget != 30 {
		t.Errorf("planLabel = %+v", p)
	}
	outer := refuse("hub.refuse.no-such-entry", "name", refuse(code, "name", "Moon", "app", "clock"), "app", "clock")
	if !strings.Contains(outer.Error(), "no “Moon” in the clock library") {
		t.Errorf("a nested sentence reads %q in English", outer.Error())
	}
	nb, _ := json.Marshal(outer)
	if !strings.Contains(string(nb), `"name":{"code":"`+code+`","vars":{"app":"clock","name":"Moon"}}`) {
		t.Errorf("a nested sentence marshals as %s", nb)
	}
	if hubSay(code, "name", "Luna", "app", "clock") != want {
		t.Errorf("hubSay = %q", hubSay(code, "name", "Luna", "app", "clock"))
	}
}
