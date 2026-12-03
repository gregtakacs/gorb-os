package main

import (
	"fmt"
	"regexp"
	"strings"
	"testing"
)

// A smoke-check that stands in for the JS parser this machine does not have. It is NOT
// a JavaScript grammar: it strips comments and quoted spans, then requires the
// grouping characters to balance. That catches the realistic edit mistakes — a
// dropped brace, an unclosed template literal, a stray paren from a botched refactor —
// which otherwise surface only as a blank card in the browser. The README says plainly
// that the client has no parser here; this is the mitigation, not a substitute.

// stripJSLiterals removes // and /* */ comments, '...' and "..." strings, `...`
// template literals (with the ${...} inside them, since the whole span goes), and
// /.../ regex literals. Grouping characters that survive are code.
//
// The regex case is not pedantry: esc() contains the literal /[&<>"]/g, and without
// this the quote inside that pattern opened a "string" that swallowed the rest of the
// line and reported a balanced file as unbalanced. A checker that lies about the code
// is worse than no checker, so it handles the case or it does not run.
func stripJSLiterals(src string) string {
	var out strings.Builder
	// lastCode remembers the previous significant character, which is what decides
	// whether a '/' can begin a regex at all: after a value it is a division.
	lastCode := byte('\n')
	for i := 0; i < len(src); {
		c := src[i]
		switch {
		case c == '/' && i+1 < len(src) && src[i+1] == '/':
			for i < len(src) && src[i] != '\n' {
				i++
			}
		case c == '/' && i+1 < len(src) && src[i+1] == '*':
			i += 2
			for i+1 < len(src) && !(src[i] == '*' && src[i+1] == '/') {
				i++
			}
			i += 2
		case c == '/' && regexAllowedAfter(lastCode):
			end, ok := skipRegex(src, i)
			if !ok {
				// Not a real regex (an unterminated pattern): treat it as code and
				// carry on rather than eating the rest of the file.
				out.WriteByte(c)
				lastCode = c
				i++
			} else {
				i = end
			}
		case c == '\'' || c == '"':
			q := c
			i++
			for i < len(src) && src[i] != q {
				if src[i] == '\\' {
					i++
				}
				i++
			}
			i++
			lastCode = q
		case c == '`':
			i++
			for i < len(src) && src[i] != '`' {
				if src[i] == '\\' {
					i++
				}
				i++
			}
			i++
			lastCode = '`'
		case c == ' ' || c == '\t' || c == '\r':
			i++
		default:
			out.WriteByte(c)
			lastCode = c
			i++
		}
	}
	return out.String()
}

// regexAllowedAfter is the classic positional test: a slash starts a pattern where a
// value cannot end, and a division where one can.
func regexAllowedAfter(b byte) bool {
	switch b {
	case '(', ',', '=', ':', '[', '!', '&', '|', '?', '{', '}', ';', '\n', '+', '%', '<', '>', '*':
		return true
	}
	return false
}

// skipRegex consumes a /.../...flags/ literal from src[i], returning the index just
// past it. A '[' class may hold an unescaped '/', which is why the class is tracked.
func skipRegex(src string, i int) (int, bool) {
	j := i + 1
	inClass := false
	for j < len(src) {
		switch src[j] {
		case '\\':
			j += 2
			continue
		case '\n':
			return i, false
		case '[':
			inClass = true
		case ']':
			inClass = false
		case '/':
			if inClass {
				break
			}
			j++
			for j < len(src) && ((src[j] >= 'a' && src[j] <= 'z') || (src[j] >= 'A' && src[j] <= 'Z')) {
				j++ // flags
			}
			return j, true
		}
		j++
	}
	return i, false
}

func TestAppJSGroupsBalance(t *testing.T) {
	clients := map[string]string{"app.js": readAppJS(t), "tabs.js": readWebFile(t, "tabs.js"), "wifi.js": readWebFile(t, "wifi.js")}
	for _, name := range []string{"app.js", "tabs.js", "wifi.js"} {
		code := stripJSLiterals(clients[name])
		for _, pair := range [][2]byte{{'{', '}'}, {'(', ')'}, {'[', ']'}} {
			open, close := strings.Count(code, string(pair[0])), strings.Count(code, string(pair[1]))
			if open != close {
				t.Errorf("%s is unbalanced in %q: %d open, %d close (after comments and literals are removed)",
					name, string(pair[0]), open, close)
			}
		}
		// The file must still be recognisable as this client, or the balance check above
		// is passing on an empty string.
		if !strings.Contains(code, "function") {
			t.Errorf("%s: stripping literals left nothing recognisable; the checker is not testing what it thinks", name)
		}
	}
}

// The checker has to be able to fail, or it proves nothing. Each of these is a real
// JS fragment with exactly one defect of the kind a bad edit makes; all four must be
// caught, and the clean one must pass. Without this, the balance test above is a
// green light that any string-handling bug could walk through.
func TestJSCheckerCatchesBrokenCode(t *testing.T) {
	cases := []struct {
		name     string
		src      string
		balanced bool
	}{
		{"clean", "function a(x) { const s = `${x[0]}`; return {y: [1, 2]}; }", true},
		{"dropped brace", "function a(x) { if (x) { return 1; }", false},
		{"dropped paren", "function a(x) { return foo(x; }", false},
		{"unclosed template", "function a() { return `oops{[}", false},
		{"regex with braces and a quote", `function esc(s){ return s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;" }[c])); }`, true},
		{"comment holding braces", "function a() { /* }{ */ return {}; }", true},
		{"division is not a regex", "function a(x, y) { return x / y; }", true},
	}
	for _, tc := range cases {
		code := stripJSLiterals(tc.src)
		ok := strings.Count(code, "{") == strings.Count(code, "}") &&
			strings.Count(code, "(") == strings.Count(code, ")") &&
			strings.Count(code, "[") == strings.Count(code, "]")
		if ok != tc.balanced {
			t.Errorf("%s: stripJSLiterals judged %q balanced=%v, want %v (stripped %q)", tc.name, tc.src, ok, tc.balanced, code)
		}
	}
}

// A checker that reports the file fine after deleting half of it is worthless, so say
// what it is for in the failure text and keep the size floor honest.
func TestAppJSCoversTheWholeClient(t *testing.T) {
	src := readAppJS(t)
	if len(src) < 20000 {
		t.Errorf("app.js is only %d B; the client has been truncated or the wrong file is embedded", len(src))
	}
	// The functions the cards call by name must exist, not merely be mentioned.
	for _, fn := range []string{"function refreshPorts", "function streamFlash", "function renderIdentity",
		"function loadThemes", "function themeRow", "function readConsole", "function startPolling",
		"function prefillOrbIP", "function fillConsolePorts", "function esc", "function hubFetch"} {
		if !strings.Contains(src, fn) {
			t.Errorf("app.js has no %s", fn)
		}
	}
}

// The same check on the page: an unclosed tag silently removes a card the client still
// expects to find, which is the failure the selector test above depends on.
func TestIndexHTMLTagsBalance(t *testing.T) {
	page := readWebFile(t, "index.html")
	for _, tag := range []string{"section", "article", "template", "div", "select"} {
		open := len(strings.Split(page, "<"+tag)) - 1
		close := len(strings.Split(page, "</"+tag+">")) - 1
		if open != close {
			t.Errorf("index.html has %d <%s> opening tags and %d closing", open, tag, close)
		}
	}
	if n := strings.Count(page, `id="`); n < 20 {
		t.Errorf("index.html has only %d ids; the page looks truncated", n)
	}
}

// The two floors of the landing page must be complements, or a board falls between
// them and cannot be clicked at all. The page is not allowed to derive either verdict:
// it reads the hub's word on the row (`orb`) and on the port (`orbSeen`). Pinning the
// source text is what stops a future edit from quietly reintroducing the field-by-field
// rule that hid a wiped board on this bench — and from mistaking `inFleet`, which says
// only that the address book has a row, for proof a chip has ever run the firmware.
func TestClientReadsTheOrbVerdictAndNothingElse(t *testing.T) {
	src := readAppJS(t)
	for _, want := range []string{
		"function isBlankRow(o)", "return o.orb !== true;",
		"function isBlankPort(e)", "if (e.orbSeen === true) return false;",
	} {
		if !strings.Contains(src, want) {
			t.Errorf("app.js no longer contains %q: the blank gate and the fleet filter must read the hub's verdict", want)
		}
	}
	// The two rules the fix replaced. Their return is unconditional and does not
	// mention the verdict, so they must be absent from any function that decides
	// whether a board is a card or a candidate.
	for _, banned := range []string{
		"if (e.inFleet) return false",
		"if (o.name || o.ip || o.fw || o.state) return false",
		`if (o.reachable === "alive" || o.reachable === "dead") return false`,
	} {
		if strings.Contains(src, banned) {
			t.Errorf("app.js re-derives a blank from %q: read the hub's orb verdict instead", banned)
		}
	}
}

// A name assigned without a declaration becomes a property of the browser's global
// object instead of a module-level binding. Nothing in the page notices, and the
// value is silently lost on the next reload. This bit when the flash modal replaced
// the manage view's update note: the assignment survived, the `let` above it did not,
// and no test on this machine could run the file to find out.
//
// The check is textual, so it is deliberately narrow: a bare identifier assigned
// outside a string or comment, whose declaration appears nowhere in the file. Locals,
// parameters and destructured names all have declarations somewhere, so they pass.
func undeclaredAssignments(t *testing.T, full string) []string {
	var leaks []string

	// Every name introduced by a declaration, a parameter, or a function name. A
	// name assigned anywhere in the file must appear in this set.
	declared := map[string]bool{}
	note := func(names string) {
		for _, f := range strings.FieldsFunc(names, func(r rune) bool {
			return !(r == '_' || r == '$' || r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z' || r >= '0' && r <= '9')
		}) {
			declared[f] = true
		}
	}
	for _, m := range regexp.MustCompile(`\b(?:let|var|const)\s+([^=;\n]+)`).FindAllStringSubmatch(full, -1) {
		note(m[1]) // one statement may declare several names
	}
	for _, m := range regexp.MustCompile(`\bfunction\s*[A-Za-z_$\w]*\(([^)]*)\)`).FindAllStringSubmatch(full, -1) {
		note(m[1])
	}
	for _, m := range regexp.MustCompile(`\bfunction\s+([A-Za-z_$][\w$]*)`).FindAllStringSubmatch(full, -1) {
		declared[m[1]] = true
	}
	// Destructuring and for-of targets, which the patterns above read as an
	// expression rather than a binding list.
	for _, m := range regexp.MustCompile(`\b(?:for)\s*\(\s*(?:let|var|const)\s*(\[[^\]]*\])`).FindAllStringSubmatch(full, -1) {
		note(m[1])
	}

	builtin := map[string]bool{
		"window": true, "document": true, "console": true, "location": true, "navigator": true,
		"history": true, "localStorage": true, "sessionStorage": true, "performance": true,
	}

	// Assigned names are read line by line from the raw file. A line holding a quote
	// is skipped: a template literal can contain text that reads like an assignment,
	// and a checker that cries wolf on one stops being trusted.
	// RE2 has no lookahead, so the character following `=` is captured and judged
	// in Go: `==` and `=>` are a comparison and an arrow, not an assignment.
	// The character before `=` is captured because `+=` is still an assignment to a
	// name that must be declared, and the one after it is captured because `==` is
	// not an assignment at all. RE2 has no lookahead for either test.
	assign := regexp.MustCompile(`^\s*(?:let|var|const)?[ \t]*([A-Za-z_$][\w$]*)[ \t]*([-+*/%&|^|]?)=([^=])`)
	prefix := regexp.MustCompile(`^\s*(?:let|var|const)[ \t]+`)
	for _, line := range strings.Split(full, "\n") {
		if strings.ContainsAny(line, "\"'`") || strings.Contains(line, "//") {
			continue
		}
		m := assign.FindStringSubmatch(line)
		if m == nil || m[3] == ">" {
			continue // `=>`, an arrow function, not an assignment
		}
		name := m[1]
		// A declaration line binds the name; only a bare assignment can leak.
		if prefix.MatchString(line) {
			continue
		}
		if builtin[name] || declared[name] {
			continue
		}
		leaks = append(leaks, name)
	}
	return leaks
}

func TestAppJSAssignsOnlyDeclaredNames(t *testing.T) {
	for _, leak := range undeclaredAssignments(t, readAppJS(t)) {
		t.Errorf("app.js assigns %q with no let/var/const anywhere: it becomes an implicit global", leak)
	}
	for _, leak := range undeclaredAssignments(t, readWebFile(t, "tabs.js")) {
		t.Errorf("tabs.js assigns %q with no let/var/const anywhere: it becomes an implicit global", leak)
	}
	for _, leak := range undeclaredAssignments(t, readWebFile(t, "wifi.js")) {
		t.Errorf("wifi.js assigns %q with no let/var/const anywhere: it becomes an implicit global", leak)
	}
}

// The checker earns its keep on the bug it was written for: an assignment left behind
// when the declaration above it was deleted in a rewrite. app.js is never executed on
// this machine, so nothing else would ever notice.
func TestUndeclaredAssignmentCheckerCatchesARealLeak(t *testing.T) {
	broken := "let hubFirmware = null;\n" +
		"function refreshBuild() {\n" +
		"  hubFirmware = b;\n" +
		"  buildVersion = b.version;\n" +
		"}\n"
	leaks := undeclaredAssignments(t, broken)
	if len(leaks) != 1 || leaks[0] != "buildVersion" {
		t.Errorf("the checker reported %v on code with exactly one leak, want [buildVersion]", leaks)
	}
	if got := undeclaredAssignments(t, readAppJS(t)); len(got) != 0 {
		t.Errorf("the checker reports leaks on the real file: %v", got)
	}
}

// proseAtColumnZero reports lines that begin at column zero with two or more bare
// words and carry no code punctuation at all: prose the parser has no choice but to
// read as a statement. The rule is deliberately narrow. A comment continuation loses
// its `//` only at column zero, because that is where a block comment ends and code
// resumes, and every string that legitimately holds prose in this file is indented.
//
// The rule exists because of a specific 2026-10-19 failure: a splice wrote this file
// with one comment line missing its prefix. Braces stayed balanced, quotes stayed
// paired, so every balance test passed, and the hub served a page that sat on
// "loading" forever with no button wired and nothing in the console the operator
// could see. A SyntaxError discards the entire file, so the smallest prose leak is a
// whole-page failure, and the symptom gives no hint of the line responsible.
func TestAppJSProseStaysInComments(t *testing.T) {
	lines := strings.Split(readWebFile(t, "app.js"), "\n")
	inBlock := false
	for i, line := range lines {
		if strings.Contains(line, "/*") {
			inBlock = true
		}
		if strings.Contains(line, "*/") {
			inBlock = false
			continue
		}
		if inBlock {
			continue
		}
		if !proseAtColumnZero(line) {
			continue
		}
		t.Errorf("app.js line %d is prose at column zero: %q\n"+
			"one unprefixed comment line is a SyntaxError, and a SyntaxError silently kills every button on the page",
			i+1, line)
		inBlock = true // report once per leaked block, not once per line
	}
}

// proseAtColumnZero decides whether a line can only be English. Code at column zero
// carries structure: an assignment, a call, a block, an index, a member, a terminator.
// Stripping prose punctuation from every token and still finding bare words means the
// line is a sentence. The statement keywords are listed because `return nothing now`
// is a real statement and not a sentence.
func proseAtColumnZero(line string) bool {
	if line == "" || line[0] == ' ' || line[0] == '\t' {
		return false
	}
	if strings.HasPrefix(strings.TrimSpace(line), "//") {
		return false
	}
	// Structure characters. A comma and a period are deliberately absent: they are
	// sentence punctuation far more often than they are code punctuation, and every
	// code line that uses one also uses a character below.
	for _, r := range line {
		switch r {
		case '(', ')', '=', '{', '}', '[', ']', ';', '"', '\'', '`', '\\', '+', '-', '<', '>', '?', ':', '&', '|', '!':
			return false
		}
	}
	words := strings.Fields(line)
	if len(words) < 4 {
		return false
	}
	for _, w := range words {
		bare := strings.Trim(w, ".,;:-'\"()[]{}")
		if bare == "" {
			continue
		}
		if !regexp.MustCompile(`^[A-Za-z][A-Za-z]*$`).MatchString(bare) {
			return false
		}
	}
	switch words[0] {
	case "return", "if", "else", "for", "while", "do", "try", "catch", "finally", "switch", "case",
		"default", "break", "continue", "throw", "new", "delete", "typeof", "instanceof", "void",
		"in", "of", "function", "class", "const", "let", "var", "async", "await", "yield", "export",
		"import", "extends", "static", "get", "set", "this", "super":
		return false
	}
	return true
}

// ---- function scope ------------------------------------------------------------
//
// undeclaredAssignments above reads whole-line bare assignments only, and treats a name
// as declared if the declaration appears anywhere in the file. Both shortcuts failed on
// 2026-10-19. A revert deleted `const btn = $("#mn-flashbtn")` from gateFwButtons and
// left `btn.disabled = ...` behind: not a whole-line assignment, and `btn` is declared in
// several other functions, so the file-wide check passed while every click on every fleet
// tile threw a ReferenceError inside openOrbByIP, before show("orb"). The symptom was a
// tile that looked selectable and did nothing, with the manage view never appearing.
//
// So: walk each top-level function as its own lexical scope, and require the root of any
// property assignment to resolve inside that scope, its enclosing scope, the file's
// top level, or the browser's set of globals.
// jsBlockKeyword reports whether a scope-introducing keyword starts at stripped[i].
var jsScopeKeywords = []string{"function", "for", "if", "while", "do", "try", "else", "switch"}

func jsBlockKeyword(src string, i int) bool {
	if i > 0 {
		if c := src[i-1]; c == '_' || c == '$' || c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9' {
			return false // a member or the tail of a longer word, e.g. `notify.if`
		}
	}
	for _, k := range jsScopeKeywords {
		if !strings.HasPrefix(src[i:], k) {
			continue
		}
		j := i + len(k)
		if j < len(src) {
			if c := src[j]; c == '_' || c == '$' || c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9' {
				return false // `iffy`, `format`, `trial`
			}
		}
		return true
	}
	return false
}

func jsFunctionSpans(stripped string) [][2]int {
	var spans [][2]int
	depth := 0
	matchBrace := func(i int) int {
		// i is the index of the '{'; return the index just past its partner.
		p := 0
		for ; i < len(stripped); i++ {
			if stripped[i] == '{' {
				p++
			} else if stripped[i] == '}' {
				p--
				if p == 0 {
					return i + 1
				}
			}
		}
		return len(stripped)
	}
	for i := 0; i < len(stripped); {
		c := stripped[i]
		switch {
		case c == '{' || c == '(' || c == '[':
			depth++
			i++
		case c == '}' || c == ')' || c == ']':
			if depth > 0 {
				depth--
			}
			i++

		case c >= 'a' && c <= 'z' && jsBlockKeyword(stripped, i):
			// A `function` body, a `for` block and an `if` block all bind their own
			// const/let, so none of them may contribute declarations to the file's top
			// level. Skipping only `function` left `for (const pair of ...) { const inp
			// = ..., btn = ... }` at the top level, and its `btn` excused an undeclared
			// write in a function 240 lines away.
			j := i
			for j < len(stripped) && stripped[j] != '{' {
				if stripped[j] != '(' {
					j++
					continue
				}
				p := 0
				for ; j < len(stripped); j++ {
					if stripped[j] == '(' {
						p++
					} else if stripped[j] == ')' {
						p--
						if p == 0 {
							j++
							break
						}
					}
				}
			}
			if j >= len(stripped) {
				i++
				break
			}
			end := matchBrace(j)
			spans = append(spans, [2]int{i, end})
			i = end
		case depth > 0 && !(i+1 < len(stripped) && c == '=' && stripped[i+1] == '>'):
			i++
		case c == '=' && i+1 < len(stripped) && stripped[i+1] == '>':
			// An arrow body is its own scope wherever it sits. `function` alone is not
			// enough: this client wires most of its behaviour through arrow handlers, and
			// an arrow nested in a top-level statement such as
			// document.querySelectorAll(...).forEach((r) => { const btn = ... })
			// otherwise contributes its locals to the file's top level, which is exactly
			// the file-wide blindness this checker exists to remove. Depth is tracked so
			// braces inside the body stay counted, not so the body is skipped.
			j := i + 2
			for j < len(stripped) && (stripped[j] == ' ' || stripped[j] == '\t' || stripped[j] == '\n') {
				j++
			}
			if j >= len(stripped) || stripped[j] != '{' {
				i++
				break
			}
			// Take the parameter list into the span: it sits before the `=>`, and a
			// region that omits its own parameters reports them as undeclared.
			p := i
			for p > 0 && (stripped[p-1] == ' ' || stripped[p-1] == '\t' || stripped[p-1] == '\n') {
				p--
			}
			if p > 0 && stripped[p-1] == ')' {
				q, d := p-1, 0
				for ; q > 0; q-- {
					if stripped[q] == ')' {
						d++
					} else if stripped[q] == '(' {
						d--
						if d == 0 {
							break
						}
					}
				}
				p = q
			} else {
				for p > 0 && (stripped[p-1] == '_' || stripped[p-1] == '$' ||
					stripped[p-1] >= 'a' && stripped[p-1] <= 'z' ||
					stripped[p-1] >= 'A' && stripped[p-1] <= 'Z' ||
					stripped[p-1] >= '0' && stripped[p-1] <= '9') {
					p--
				}
			}
			end := matchBrace(j)
			spans = append(spans, [2]int{p, end})
			i = end
		default:
			i++
		}
	}
	return spans
}

// jsDeclaredNames collects every binding a scope introduces. Over-approximating is the
// safe direction: a name wrongly counted as declared can hide a bug, which is what the
// file-wide checker already did, but a name wrongly counted as undeclared fails the build
// on correct code, and a test that fails on correct code gets deleted.
func jsDeclaredNames(text string) map[string]bool {
	declared := map[string]bool{}
	note := func(names string) {
		for _, f := range regexp.MustCompile(`[A-Za-z_$][\w$]*`).FindAllString(names, -1) {
			declared[f] = true
		}
	}
	// One pattern per declarator shape. None reads past its `=` into an initializer, so
	// a name merely used on the right hand side is not mistaken for a binding.
	for _, m := range regexp.MustCompile(`\b(?:let|var|const)[ \t]+([\{\[\(]?[^,=\n;]*)`).FindAllStringSubmatch(text, -1) {
		note(m[1]) // first declarator, including an opening destructuring bracket
	}
	for _, m := range regexp.MustCompile(`,[ \t]*([\{\[\(]?[^,=\n]*)[ \t]*=`).FindAllStringSubmatch(text, -1) {
		note(m[1]) // every later declarator, which owns its own `=`
	}
	for _, m := range regexp.MustCompile(`,[ \t]*([A-Za-z_$][\w$]*)[ \t]*;`).FindAllStringSubmatch(text, -1) {
		note(m[1]) // `let a, b;` with no initializer
	}
	for _, m := range regexp.MustCompile(`\{([^{}]*)\}[ \t]*=`).FindAllStringSubmatch(text, -1) {
		note(m[1]) // object destructuring: const { log, note } = ...
	}
	for _, m := range regexp.MustCompile(`\[([^\[\]]*)\][ \t]*=`).FindAllStringSubmatch(text, -1) {
		note(m[1]) // array destructuring: const [a, b] = ...
	}
	for _, m := range regexp.MustCompile(`\bfunction[ \t]*[A-Za-z_$\w]*[ \t]*\(([^)]*)\)`).FindAllStringSubmatch(text, -1) {
		note(m[1])
	}
	// Arrow parameters carry no `function` keyword to anchor on: (v) =>, (item) =>.
	for _, m := range regexp.MustCompile(`\(([^)]*)\)[ \t]*=>`).FindAllStringSubmatch(text, -1) {
		note(m[1])
	}
	for _, m := range regexp.MustCompile(`([A-Za-z_$][\w$]*)[ \t]*=>`).FindAllStringSubmatch(text, -1) {
		note(m[1])
	}
	for _, m := range regexp.MustCompile(`\bcatch[ \t]*\(([A-Za-z_$][\w$]*)`).FindAllStringSubmatch(text, -1) {
		note(m[1])
	}
	for _, m := range regexp.MustCompile(`\bfunction[ \t]+([A-Za-z_$][\w$]*)`).FindAllStringSubmatch(text, -1) {
		declared[m[1]] = true
	}
	return declared
}

// jsWrite is one assignment: the base identifier it targets and where in the text it sits.
type jsWrite struct {
	name string
	at   int
}

// jsAssignmentRoots returns the base identifier of every write in text: `x.f = v`,
// `x[0] = v`, `x = v`, `x++`. RE2 has no lookahead, so the character following `=` is
// captured and judged in Go: `==` is a comparison and `=>` is an arrow.
func jsAssignmentRoots(text string) []jsWrite {
	// The preceding character is captured so `.field =` cannot match on its own: the root
	// of a member write is the base of the whole chain, matched in one piece.
	re := regexp.MustCompile(`(^|[^\w$.])([A-Za-z_$][\w$]*)((?:[ \t]*(?:\.\w+|\[[^\]]*\]))*)[ \t]*(\+\+|--|[-+*/%&|^]?=)(.)`)
	var roots []jsWrite
	for _, m := range re.FindAllStringSubmatchIndex(text, -1) {
		// Submatch i is the pair m[2i], m[2i+1]: 1 previous, 2 name, 3 chain,
		// 4 operator, 5 the single character after the operator.
		if m[10] < 0 {
			continue // the operator ended the text, so nothing follows it
		}
		name, op, next := text[m[4]:m[5]], text[m[8]:m[9]], text[m[10]:m[11]]
		if op == "=" && (next == "=" || next == ">") {
			continue
		}
		roots = append(roots, jsWrite{name: name, at: m[2]})
	}
	return roots
}

// undeclaredScopeWrites checks each top-level scope separately, which is what the
// file-wide undeclaredAssignments above cannot do: `btn` is declared in several functions
// of app.js, and a write to it from a function that never declares it is the exact bug
// that killed every fleet tile click on 2026-10-19.
func undeclaredScopeWrites(masked string) []string {
	jsKeywords := map[string]bool{
		"if": true, "else": true, "for": true, "while": true, "do": true, "switch": true,
		"case": true, "default": true, "return": true, "typeof": true, "instanceof": true,
		"new": true, "delete": true, "void": true, "in": true, "of": true, "await": true,
		"async": true, "function": true, "class": true, "extends": true, "super": true,
		"this": true, "try": true, "catch": true, "finally": true, "throw": true,
		"break": true, "continue": true, "yield": true, "let": true, "const": true,
		"var": true, "get": true, "set": true, "static": true, "arguments": true,
	}
	globals := map[string]bool{
		"window": true, "document": true, "console": true, "location": true,
		"navigator": true, "history": true, "localStorage": true, "sessionStorage": true,
		"performance": true, "self": true, "globalThis": true, "screen": true,
		"EventSource": true, "FormData": true, "Blob": true, "URL": true, "crypto": true,
		"AbortController": true, "Math": true, "JSON": true, "Date": true, "Number": true,
		"String": true, "Array": true, "Object": true, "Promise": true, "Set": true,
		"Map": true, "Boolean": true, "Error": true, "RegExp": true, "Uint8Array": true,
		"TextEncoder": true, "TextDecoder": true, "Response": true, "Request": true,
		"Headers": true, "ResizeObserver": true, "MutationObserver": true, "URLSearchParams": true,
		"Intl": true, "Symbol": true, "Infinity": true, "NaN": true, "undefined": true,
	}
	spans := jsFunctionSpans(masked)
	topLevel := jsDeclaredNames(stripJSRegions(masked, spans))
	atLine := func(off int) int { return strings.Count(masked[:off], "\n") + 1 }
	seen := map[string]bool{}
	var leaks []string
	report := func(scope string, base int, roots []jsWrite, declared map[string]bool) {
		for _, w := range roots {
			if jsKeywords[w.name] || globals[w.name] || declared[w.name] || seen[w.name] {
				continue
			}
			seen[w.name] = true
			leaks = append(leaks, fmt.Sprintf("line %d: %s writes to %s, which is declared nowhere in that function, at the file's top level, or among the browser globals",
				atLine(base+w.at), scope, w.name))
		}
	}
	for _, sp := range spans {
		body := masked[sp[0]:sp[1]]
		head := regexp.MustCompile(`^\s*function[ \t]+([A-Za-z_$][\w$]*)`).FindStringSubmatch(body)
		scope := "a top-level handler"
		if len(head) == 2 {
			scope = "function " + head[1]
		}
		declared := jsDeclaredNames(body)
		for k := range topLevel {
			declared[k] = true
		}
		report(scope, sp[0], jsAssignmentRoots(body), declared)
	}
	report("the file's top level", 0, jsAssignmentRoots(stripJSRegions(masked, spans)), topLevel)
	return leaks
}

// maskJSForScope removes comments, string and template literals and regex literals,

// maskJSForScope removes comments, string and template literals and regex literals,
// writing spaces in their place. Unlike stripJSLiterals it preserves length and
// whitespace, because the scope checker needs token separation in its patterns and a
// byte offset it can turn back into a line number for the failure message.
func maskJSForScope(src string) string {
	out := []byte(src)
	blank := func(from, to int) {
		for i := from; i < to && i < len(out); i++ {
			if out[i] != '\n' {
				out[i] = ' '
			}
		}
	}
	lastCode := byte('\n')
	for i := 0; i < len(src); {
		c := src[i]
		switch {
		case c == '/' && i+1 < len(src) && src[i+1] == '/':
			j := i
			for j < len(src) && src[j] != '\n' {
				j++
			}
			blank(i, j)
			i = j
		case c == '/' && i+1 < len(src) && src[i+1] == '*':
			j := i + 2
			for j+1 < len(src) && !(src[j] == '*' && src[j+1] == '/') {
				j++
			}
			blank(i, j+2)
			i = j + 2
		case c == '/' && regexAllowedAfter(lastCode):
			end, ok := skipRegex(src, i)
			if !ok {
				lastCode = c
				i++
				break
			}
			blank(i, end)
			i = end
		case c == '\'' || c == '"':
			q := c
			j := i + 1
			for j < len(src) && src[j] != q {
				if src[j] == '\\' {
					j++
				}
				j++
			}
			blank(i, j+1)
			lastCode = q
			i = j + 1
		case c == '`':
			j := i + 1
			for j < len(src) && src[j] != '`' {
				if src[j] == '\\' {
					j++
				}
				j++
			}
			blank(i, j+1)
			lastCode = '`'
			i = j + 1
		default:
			lastCode = c
			i++
		}
	}
	return string(out)
}

// stripJSRegions blanks the given spans, leaving the file's top level.
func stripJSRegions(stripped string, spans [][2]int) string {
	out := []byte(stripped)
	for _, sp := range spans {
		for i := sp[0]; i < sp[1] && i < len(out); i++ {
			if out[i] != '\n' {
				out[i] = ' '
			}
		}
	}
	return string(out)
}

// The tile-click bug, written out: a rewrite that deleted the declaration and kept the
// use must be caught by name, in the function that got broken.
func TestScopeCheckerCatchesTheTileClickBug(t *testing.T) {
	broken := `
function gateFwButtons() {
  const reachable = !!(current.port || current.ip);
  btn.disabled = !reachable || !hubFirmware;
}
function otherButton() {
  const btn = $("#mn-flashbtn");
  btn.disabled = true;
}
let current = {};
let hubFirmware = null;
`
	leaks := undeclaredScopeWrites(maskJSForScope(broken))
	if len(leaks) != 1 || !strings.Contains(leaks[0], "gateFwButtons") || !strings.Contains(leaks[0], " to btn,") {
		t.Errorf("the scope checker reported %v on code with exactly one leak, want one naming gateFwButtons and btn", leaks)
	}
	fixed := `
function gateFwButtons() {
  const btn = $("#mn-flashbtn");
  btn.disabled = !!(current.port || current.ip);
}
let current = {};
`
	if leaks := undeclaredScopeWrites(maskJSForScope(fixed)); len(leaks) != 0 {
		t.Errorf("the scope checker reports %v on correct code", leaks)
	}
	// A closure over an outer function's local is legal, and must stay unreported.
	closure := `
function outer() {
  const state = $("#ff-state");
  try { state.textContent = "x"; } catch (e) { e.message = "y"; }
  items.forEach((item) => { item.hidden = true; });
  return function inner() { state.textContent = "z"; };
}
let items = [];
`
	if leaks := undeclaredScopeWrites(maskJSForScope(closure)); len(leaks) != 0 {
		t.Errorf("the scope checker reports %v on closures and catch bindings, which are legal", leaks)
	}
}

// And on the real client: no write anywhere resolves to nothing. The orb view's
// tab file is part of the client since the tabbed page, and held to the same rule.
// A Themes row's "Remove from card" redraws the face from its own handler, and the
// same press un-loads the face's lazy mark so the status poll owes it a fresh read.
// Two reads then overlap. Each one empties the pane BEFORE its awaits and appends the
// rows AFTER them, so an older read that finishes second lands a second copy of every
// surviving theme, and only a full "refresh from Orb" cleared it (bench 2026-10-29,
// owner report on v1.1.36). Two rules hold the pane to one paint, and both are pinned.
func TestThemeListRetiresASupersededRead(t *testing.T) {
	app := readAppJS(t)
	body := jsFuncBody(t, app, "async function loadThemes(ip)")
	if !strings.Contains(body, "++themeLoadGen") {
		t.Fatal("loadThemes no longer numbers its reads; an older read can repaint the pane")
	}
	if n := strings.Count(body, "gen !== themeLoadGen"); n < 3 {
		t.Errorf("loadThemes retires at %d await boundaries; it clears the pane early, so "+
			"every append site after an await needs one", n)
	}
	// A guard only counts when it sits between the await it follows and the appends it
	// protects, so check the last guard ahead of each append rather than any guard.
	for _, site := range []string{"appendChild(themeRow", "themeLibraryRows(libApp"} {
		at := strings.Index(body, site)
		if at < 0 {
			t.Fatalf("loadThemes no longer appends at %q", site)
		}
		if !strings.Contains(body[:at], "gen !== themeLoadGen") {
			t.Errorf("loadThemes appends %q with no retirement guard ahead of it", site)
		}
	}
}

// The same press's other half: un-load the card faces BEFORE the re-read, which is the
// order the Apps face's erase button has always kept. cardChanged drops the mark this
// flow is mid-way through re-drawing, so the poll fires a second read the moment the
// first returns. An un-load after the await is the bug's whole shape.
func TestThemeDeleteUnloadsCardFacesBeforeRereading(t *testing.T) {
	app := readAppJS(t)
	row := jsFuncBody(t, app, "function themeRow(t, state, list)")
	card, reread := strings.Index(row, "cardChanged()"), strings.Index(row, "await loadThemes(themeIP)")
	if card < 0 {
		t.Fatal("the Themes row no longer tells the Apps face its card changed")
	}
	if reread < 0 {
		t.Fatal("the Themes row no longer re-reads the card after a removal")
	}
	if card > reread {
		t.Error("cardChanged follows the re-read; it must precede it, or the poll paints the face twice")
	}
}

func TestAppJSWritesResolveInScope(t *testing.T) {
	for _, f := range []struct{ name, src string }{
		{"app.js", readAppJS(t)},
		{"tabs.js", readWebFile(t, "tabs.js")},
		{"wifi.js", readWebFile(t, "wifi.js")},
	} {
		for _, leak := range undeclaredScopeWrites(maskJSForScope(f.src)) {
			t.Errorf("%s: %s", f.name, leak)
		}
	}
}

// ---- the manage card's headline ------------------------------------------------

// jsFuncBody returns one top-level function's source, signature through closing
// brace, and fails the test when the signature is missing. A naive slice to
// end-of-file is not a stand-in: it let a later function's call satisfy an earlier
// function's requirement and called a broken client good.
func jsFuncBody(t *testing.T, src, sig string) string {
	t.Helper()
	at := strings.Index(src, sig)
	if at < 0 {
		t.Fatalf("client has no %s", sig)
	}
	open := strings.Index(src[at:], "{")
	if open < 0 {
		t.Fatalf("%s: no opening brace", sig)
	}
	depth, i := 0, at+open
	for ; i < len(src); i++ {
		switch src[i] {
		case '{':
			depth++
		case '}':
			depth--
			if depth == 0 {
				return src[at : i+1]
			}
		}
	}
	t.Fatalf("%s: braces never close", sig)
	return ""
}

// The manage card's headline is the name the board answers to, and that name is not
// always knowable at open time: the flash-to-manage door ("Open this orb") has no
// fleet row to read one off, so the card painted the mac and never revised the line,
// while the Name field under it correctly showed the board's name off the status
// reply (bench 2026-10-27). One painter owns the headline, and every door that learns
// the name goes through it. Pin them all, or the next refactor puts a raw assignment
// back in one door and the card ships stale again.
func TestOrbHeadlinePaintsFromOneDoor(t *testing.T) {
	app, tabs := readAppJS(t), readWebFile(t, "tabs.js")
	painter := jsFuncBody(t, app, "function paintOrbHead()")
	if !strings.Contains(painter, "current.name || inst || current.mac || current.ip") {
		t.Error("paintOrbHead no longer ranks the name over instance, mac, and ip")
	}
	const sel = `#mn-orbname`
	if n := strings.Count(app, sel); n != 1 || strings.Count(painter, sel) != 1 {
		t.Errorf("app.js mentions the headline %d times; only paintOrbHead may hold it", n)
	}
	for _, sig := range []string{"function openOrbByIP", "async function loadOrb", "function paintFound"} {
		if body := jsFuncBody(t, app, sig); !strings.Contains(body, "paintOrbHead()") {
			t.Errorf("%s changes what the headline shows without repainting it", sig)
		}
	}
	// The orb's page names the orb now (plan §67.11); a rename from tabs.js, should one come
	// back, still repaints the headline.
	if strings.Contains(tabs, `"/api/v1/name"`) && !strings.Contains(tabs, "paintOrbHead()") {
		t.Error("tabs.js renames the board without repainting the headline")
	}
	if strings.Contains(tabs, sel) {
		t.Error("tabs.js touches the headline directly; route it through paintOrbHead")
	}
}

// A flash is modal work: the hub holds the port, the board cannot answer its own
// HTTP while it is being written, and nothing else on the page can honestly
// proceed. The progress panel used to sit in a bottom corner, which reads as a
// background task the operator may ignore, and the Wi-Fi dialog's ghost button
// said Cancel while the hub had no door to cancel through. Both are pinned here,
// with the ending a reflash reports: a board that kept its settings and came back
// on its network is done, and saying so beats opening the join form at it.
func TestFlashIsModalHonestAndEndsOnSuccess(t *testing.T) {
	app, tabs := readAppJS(t), readWebFile(t, "tabs.js")
	html, css := readWebFile(t, "index.html"), readWebFile(t, "app.css")

	// The panel rides the page mask: a scrim, centered, the hub's own .mask
	// contract rather than a floating box with its own z-index.
	mask := strings.Index(html, `class="mask" id="ob-flashmask"`)
	panel := strings.Index(html, `id="ob-flashpanel"`)
	if mask < 0 || panel < 0 || mask > panel {
		t.Error("the flash panel is no longer wrapped in the page mask; it must be modal")
	}
	if !strings.Contains(html, `id="ob-flashpanel" role="dialog" aria-modal="true"`) {
		t.Error("the flash panel lost its dialog role; a modal a reader cannot see is not modal")
	}
	at := strings.Index(css, ".flashpanel{")
	if at < 0 {
		t.Error("no .flashpanel rule")
	} else if strings.Contains(css[at:at+220], "position:fixed") {
		t.Error(".flashpanel is positioned again; the mask centers it")
	}
	fpOpen := jsFuncBody(t, app, "function fpOpen()")
	fpClose := jsFuncBody(t, app, "function fpClose()")
	if !strings.Contains(fpOpen, "#ob-flashmask") || !strings.Contains(fpClose, "#ob-flashmask") {
		t.Error("fpOpen/fpClose must drive the mask, not the panel inside it")
	}

	// The Wi-Fi dialog's ghost button changes name with the flight because it stops
	// nothing. The refusal has a cause: the hub ships no cancel route for an OTA,
	// so the label is the one honest place left to say so.
	wifi := jsFuncBody(t, app, "async function wifiUpdate()")
	if !strings.Contains(wifi, "ffUploadOpen = true; ffCancelLabel();") {
		t.Error("wifiUpdate opens the upload without retitling the dismiss button")
	}
	if !strings.Contains(wifi, "ffUploadOpen = false; ffCancelLabel();") {
		t.Error("wifiUpdate leaves the upload without restoring the idle label")
	}
	if body := jsFuncBody(t, app, "function ffCancelLabel()"); !strings.Contains(body, `"Close" : "Cancel"`) {
		t.Error("ffCancelLabel no longer says Close in flight and Cancel when idle")
	}
	if body := jsFuncBody(t, app, "function openFlashModal()"); !strings.Contains(body, "ffUploadOpen = false;") {
		t.Error("openFlashModal does not reset the label, so a stale Close outlives its upload")
	}
	if n := strings.Count(html, `id="ff-cancel"`); n != 1 {
		t.Errorf("the Wi-Fi dialog carries %d ff-cancel buttons; it has one dismiss door", n)
	}

	// The settings-preserving reflash reports its own success, and only that one.
	// A wipe took the credentials, so its next door is the form by definition, and
	// a board from New Orb never had any.
	cable := jsFuncBody(t, app, "async function cableFlash(wipe)")
	if !strings.Contains(cable, "if (!wipe && await flashJoinedAgain(port, mac)) return;") {
		t.Error("cableFlash no longer asks a settings-preserving reflash whether the orb came back")
	}
	if !strings.Contains(cable, "openJoinDialog(port, mac || current.mac, ") {
		t.Error("cableFlash dropped the join form fallback; a board that is not back needs it")
	}
	back := jsFuncBody(t, app, "async function flashJoinedAgain(port, mac)")
	for _, sig := range []string{"skip_ap: true", `"lan"`, `"connected"`} {
		if !strings.Contains(back, sig) {
			t.Errorf("flashJoinedAgain no longer tests %s off the hub's own watch answer", sig)
		}
	}
	if strings.Contains(tabs, "flashJoinedAgain") {
		t.Error("tabs.js invented a second success ending; cableFlash owns it")
	}
}

// ---- no native dialogs ---------------------------------------------------------
//
// A native dialog is the browser's own window: it cannot be styled, cannot carry the
// sentence that names what a press costs, lands focus on OK so a stray Enter approves a
// deletion, and on an embedded page can be refused outright — leaving the button that
// pressed it looking dead. The hub asks through askConfirm, its own modal in the page's
// own voice. This rule is what keeps the browser's voice out of the product.
//
// No call is exempt (bench v1.9.16c, owner: "replace them"). askConfirm's old fallback
// to window.confirm for a page served without its modal markup is gone: the markup is
// static in index.html and held there below, so the fallback refuses instead.
func TestWebClientAsksThroughItsOwnModal(t *testing.T) {
	page := readWebFileRaw(t, "index.html")
	for _, id := range []string{`id="cf-mask"`, `id="cf-ok"`, `id="cf-no"`, `id="cf-title"`, `id="cf-body"`, `id="cf-detail"`} {
		if !strings.Contains(page, id) {
			t.Errorf("index.html lost the in-page modal's %s, and askConfirm can no longer ask", id)
		}
	}
	for _, f := range []string{"app.js", "tabs.js", "wifi.js"} {
		full := readWebFile(t, f)
		masked := maskJSForScope(full)
		for _, m := range nativeDialogRe.FindAllStringSubmatchIndex(masked, -1) {
			t.Errorf("web/%s line %d calls a native dialog: the ask belongs in the hub's own "+
				"modal, which can say what the press costs", f, 1+strings.Count(masked[:m[0]], "\n"))
		}
	}
}

// The negative control the rule needs to mean anything: a native call written where it
// is forbidden has to be reported. A check that only ever sees what it was told to see
// passes on a file it never read.
func TestNativeDialogRuleReportsACallItShould(t *testing.T) {
	probe := "\nfunction nativeDialogProbe() { return confirm(\"negative control\"); }\n"
	masked := maskJSForScope(probe)
	hits := nativeDialogRe.FindAllStringSubmatchIndex(masked, -1)
	if len(hits) != 1 {
		t.Fatalf("the probe call was reported %d times; the rule must report it once", len(hits))
	}
	if got := jsTopLevelName(masked, hits[0][0]); got != "nativeDialogProbe" {
		t.Errorf("the probe is reported inside %q, so askConfirm's exemption is not scoped to it", got)
	}
	// The exempt name must not read as a hit: the hub's own ask is spelled askConfirm,
	// and a rule that flags it gets disabled inside a week.
	if n := len(nativeDialogRe.FindAllString(masked+"\nfunction askConfirm(s){}\n", -1)); n != 1 {
		t.Errorf("a declaration of askConfirm changed the count to %d; the name is not a call", n)
	}
}

// nativeDialogRe finds a call to one of the three methods the browser owns. A word
// boundary in front is what keeps the hub's askConfirm from reading as one.
var nativeDialogRe = regexp.MustCompile(`\b(?:alert|confirm|prompt)\s*\(`)

// jsTopLevelName returns the name of the function whose declaration is the last one at
// column zero before offset at, or "" when at sits in the file's top-level statements.
// Declarations only count when they begin a line, which is how a nested function or a
// call inside a template stays out of the answer.
func jsTopLevelName(src string, at int) string {
	name := ""
	for _, m := range regexp.MustCompile(`(?m)^(?:async\s+)?function\s+([A-Za-z_$][\w$]*)`).FindAllStringSubmatchIndex(src, -1) {
		if m[0] >= at {
			break
		}
		name = src[m[2]:m[3]]
	}
	return name
}

// A dialog's backdrop closes it only for a press that starts on the backdrop (owner 2026-11-30:
// the setup dialog closed while he selected into its location field: a mousedown in the field
// and a mouseup outside reach the backdrop as a click on it). Every backdrop click handler goes
// through scrimClick, which remembers where the press began; none compares e.target alone.
func TestBackdropsCloseOnlyOnAPressThatStartsThere(t *testing.T) {
	js := readAppJS(t)
	if !strings.Contains(js, "function scrimClick(e, mask) { return e.target === mask && pressStart === mask; }") {
		t.Fatal("scrimClick is gone or no longer asks where the press began")
	}
	bare := regexp.MustCompile(`addEventListener\("click", \(e\) => \{ if \(e\.target === \$\("#[a-z]+-mask"\)\)`)
	if m := bare.FindAllString(js, -1); len(m) > 0 {
		t.Errorf("%d backdrop handler(s) close on e.target alone: %q", len(m), m)
	}
	if n := strings.Count(js, `-mask").addEventListener("click", (e) => { if (scrimClick(e, $("#`); n < 6 {
		t.Errorf("%d backdrop handlers go through scrimClick, want every one (6)", n)
	}
	if !strings.Contains(js, `!(e.target instanceof HTMLInputElement)) closeJoinDialog()`) {
		t.Error("Escape typed in a setup field throws the half-filled setup away again")
	}
}

// The join dialog's exits put the flash panel away WITH its mask (owner 2026-11-30: after Done on a
// finished setup the empty mask stayed, greying the page and eating every click). No line hides the
// panel alone.
func TestJoinExitsHideTheFlashMaskToo(t *testing.T) {
	js := readAppJS(t)
	if !strings.Contains(js, `function fpHide() { $("#ob-flashpanel").hidden = true; $("#ob-flashmask").hidden = true; }`) {
		t.Fatal("fpHide no longer hides the panel and its mask together")
	}
	if strings.Contains(js, `$("#ob-flashpanel").hidden = true;`) && !strings.Contains(js, `function fpHide() { $("#ob-flashpanel").hidden = true;`) {
		t.Error("a line hides the flash panel without its mask")
	}
	if n := strings.Count(js, `$("#ob-flashpanel").hidden = true`); n != 1 {
		t.Errorf("%d places hide the flash panel; only fpHide may", n)
	}
	if !strings.Contains(js, `$("#ob-close").onclick = () => { closeJoinDialog(); fpHide(); pullFound(); };`) {
		t.Error("Done no longer puts the flash panel and its mask away")
	}
}

// Setup names the orb (owner 2026-11-30: "I did not see a single place where it asked me for the
// orb's name"): an optional field beside Wi-Fi and the home, shown and hidden with the home row,
// cleared for each setup, sent through the hub to the orb's own POST /api/v1/name after the home
// and before the seed; blank sends nothing.
func TestSetupNamesTheOrb(t *testing.T) {
	js, page := readAppJS(t), readWebFile(t, "index.html")
	if !strings.Contains(page, `id="sp-namerow"`) || !strings.Contains(page, `<input id="sp-name" maxlength="32"`) {
		t.Fatal("the setup form has no name field (32 characters, the orb's limit)")
	}
	for _, want := range []string{
		`function showWhereRow(on) { $("#sp-whererow").hidden = !on; $("#sp-namerow").hidden = !on; }`,
		`$("#sp-name").value = "";`,
		`"/api/v1/name"`,
		`if (!name) return "";`,
		"const named = await setJoinName(ip);",
	} {
		if !strings.Contains(js, want) {
			t.Errorf("setup's name step is missing %q", want)
		}
	}
	if strings.Index(js, "const named = await setJoinName(ip);") > strings.Index(js, "if (named) $(\"#ob-done-msg\")") {
		t.Error("the name is reported before it is sent")
	}
}

// The setup wizard is six steps drawn by ONE function in both of this hub's windows (owner
// 2026-11-30: the hub's setup should read like the design site's /setup). The names live in one
// array so a step cannot be renamed in one window and left behind in the other, and the renderer
// is called by the flash panel as well as by the wizard's mover: nothing else draws the list.
func TestSetupWizardDrawsOneStepListInBothWindows(t *testing.T) {
	js, page := readAppJS(t), readWebFile(t, "index.html")
	at := strings.Index(js, "const SETUP_STEPS = [")
	if at < 0 {
		t.Fatal("app.js has no SETUP_STEPS: the wizard's steps are not one list anymore")
	}
	tail := js[at:]
	list := tail[:strings.Index(tail, "];")]
	names := []string{"connect", "install", "wifi", "location", "name", "done"}
	last := -1
	for i, name := range names {
		e := strings.Index(list, `{ name: "`+name+`", word: "hub.setup.step.`+name+`" }`)
		if e < 0 {
			t.Fatalf("step %d of the wizard is not %q with its own entry of words:hub@en: %s", i+1, name, list)
		}
		if e < last {
			t.Errorf("step %d (%s) is out of the wizard's order", i+1, name)
		}
		last = e
	}
	if n := strings.Count(js, "function renderSetupSteps("); n != 1 {
		t.Errorf("%d step-list renderers; the two windows must share one", n)
	}
	draw := jsFuncBody(t, js, "function renderSetupSteps(el, active)")
	for _, want := range []string{`document.createElement("li")`, "W(step.word)", `"is-current"`, `"aria-current", "step"`} {
		if !strings.Contains(draw, want) {
			t.Errorf("the step list loses %s: a row that is not numbered, worded, and current to a screen reader", want)
		}
	}
	for _, host := range []string{`renderSetupSteps($("#ob-setupsteps")`, `renderSetupSteps($("#wj-setupsteps")`} {
		if !strings.Contains(js, host) {
			t.Errorf("app.js never draws the wizard's list for %s", host)
		}
	}
	for _, id := range []string{"ob-setupsteps", "wj-setupsteps"} {
		if !strings.Contains(page, `id="`+id+`" class="setup-steps"`) {
			t.Errorf(`index.html has no wizard step list at #%s`, id)
		}
	}
}

// wjBodyRe finds the join dialog's step bodies: each is a div whose class names it a step body,
// whose data-step says which step, and whose remaining attributes must include `hidden` so the
// page opens on no body at all and lets setupGo decide which one the owner sees.
var wjBodyRe = regexp.MustCompile(`class="[^"]*wj-body[^"]*" data-step="([a-z]+)"([^>]*)`)

// The join dialog asks ONE question at a time (owner 2026-11-30: the old frame stacked a boot
// spinner, a join form and a done panel in one column, so an owner could not tell which of the
// three was being answered). The page carries exactly one body per step; setupGo is the only line
// that hands `hidden` to one; and the dialog's own data-step says where the wizard stands, so a
// repaint never has to be told.
func TestSetupDialogShowsOneStepBodyAtATime(t *testing.T) {
	js, page := readAppJS(t), readWebFile(t, "index.html")
	move := jsFuncBody(t, js, "function setupGo(name)")
	if !strings.Contains(move, `body.hidden = body.getAttribute("data-step") !== name;`) {
		t.Error("setupGo no longer shows exactly the step it names")
	}
	if !strings.Contains(move, `setAttribute("data-step", name)`) {
		t.Error("the dialog no longer carries its step, so nothing says where the wizard stands")
	}
	bodies := wjBodyRe.FindAllStringSubmatch(page, -1)
	if len(bodies) != 6 {
		t.Fatalf("%d step bodies in the join dialog, want one per wizard step", len(bodies))
	}
	seen := map[string]bool{}
	for _, m := range bodies {
		seen[m[1]] = true
		if !strings.Contains(m[2], "hidden") {
			t.Errorf("the %s step body is not hidden in the page: two bodies would open together", m[1])
		}
	}
	for _, name := range []string{"connect", "install", "wifi", "location", "name", "done"} {
		if !seen[name] {
			t.Errorf("the join dialog has no %s step body", name)
		}
	}
	// No other line may hide or show a step body: the wizard's mover owns that lever, and a
	// second writer is how a form came back over the panel that answered it.
	for _, id := range []string{"wj-body-connect", "wj-lock", "ob-join", "wj-body-location", "wj-body-name", "wj-body-done"} {
		if n := strings.Count(js, `$("#`+id+`").hidden =`); n != 0 {
			t.Errorf(`app.js writes $("#%s").hidden in %d place(s); only setupGo moves a step body`, id, n)
		}
	}
	// The boot wait is a step now, so the lever that used to swap the spinner for the form moves
	// the wizard instead, and it keeps reading the body it stands for.
	lock := jsFuncBody(t, js, "function joinLock(on, msg)")
	for _, want := range []string{`$("#wj-lock")`, `setupGo("install")`, `setupGo("wifi")`} {
		if !strings.Contains(lock, want) {
			t.Errorf("joinLock lost %q: the Install step's spinner is the step, not a second face", want)
		}
	}
}

// setupBody reads one step body's own markup out of the page: from its id to the next step body,
// or to the wizard's foot when it is the last one. A pin on the whole page would let a door drift
// into another step and still read as present.
func setupBody(t *testing.T, page, id string) string {
	t.Helper()
	at := strings.Index(page, `id="`+id+`"`)
	if at < 0 {
		t.Fatalf("index.html has no setup step body #%s", id)
	}
	end := strings.Index(page[at:], `class="wj-foot"`)
	if end < 0 {
		t.Fatal("the join dialog has no foot to stop its last step body at")
	}
	body := page[at : at+end]
	if m := wjBodyRe.FindAllStringIndex(body[1:], 3); len(m) > 1 {
		body = body[:m[1][0]+1] // the NEXT step body, not this one's own class
	}
	return body
}

// Each step of the wizard carries its own question and its own answer doors (owner 2026-11-30,
// the site's flow): Wi-Fi has the picker, its Connect and the skip for a board that is on the LAN
// already; Location and Name are optional and each says so with its own "Not now" beside its
// "Continue"; Install is the spinner; Done is the run's list and the ready panel.
func TestSetupStepsCarryTheirOwnDoors(t *testing.T) {
	js, page := readAppJS(t), readWebFile(t, "index.html")
	for _, want := range []struct {
		id    string
		marks []string
	}{
		{"wj-body-connect", []string{`id="wj-cable"`, `id="wj-reflash"`, "hub.setup.connect-intro"}},
		{"wj-lock", []string{`class="spinner"`, `id="wj-lock-msg"`}},
		{"ob-join", []string{`id="sp-ssid"`, `id="sp-pass"`, `id="sp-go"`, `id="wj-skipwifi"`,
			"hub.setup.skip-wifi", `id="wj-wifikept"`}},
		{"wj-body-location", []string{`id="sp-whererow"`, `id="sp-where"`, `id="sp-loc"`, `id="sp-hits"`,
			`id="wj-loccont"`, `id="wj-locskip"`, "hub.setup.continue", "hub.setup.not-now"}},
		{"wj-body-name", []string{`id="sp-namerow"`, `id="sp-name"`,
			`id="wj-namecont"`, `id="wj-nameskip"`, "hub.setup.continue", "hub.setup.not-now"}},
		{"wj-body-done", []string{`id="wj-steps"`, `id="wj-bar"`, `id="ob-done"`, `id="ob-manage"`}},
	} {
		body := setupBody(t, page, want.id)
		for _, mark := range want.marks {
			if !strings.Contains(body, mark) {
				t.Errorf("step body #%s is missing %s", want.id, mark)
			}
		}
	}
	// The optional steps refuse, and refusing is walking on rather than closing: Location's
	// "Not now" lands on Name, and both of Name's doors start the run.
	for _, want := range []string{
		`$("#wj-locskip").onclick = () => setupGo("name");`,
		`$("#wj-namecont").onclick = joinRun;`,
		`$("#wj-nameskip").onclick = joinRun;`,
		`$("#wj-skipwifi").onclick`,
	} {
		if !strings.Contains(js, want) {
			t.Errorf("the wizard's step doors lost %q", want)
		}
	}
	// A skip says what it did, in the words the owner reads: the radio was left alone, and the
	// run that follows still pairs, sets the home and seeds.
	if !strings.Contains(js, "the orb kept the Wi-Fi it already had") {
		t.Error("skipping the Wi-Fi step is silent about the credentials it did not write")
	}
	// The wizard's mover is the only way onto its steps, so no call site can skip one quietly.
	if n := strings.Count(js, "setupGo("); n < 9 {
		t.Errorf("%d mentions of setupGo: the wizard's own doors are moving somewhere else", n)
	}
}

// The run this setup exists for is the wizard's last step and keeps today's order (owner
// 2026-11-30): the pair over the cable, the home, the name, then the clock and its face, on the
// Done heading, against the address the hub's watch named. The wizard collects Location and Name
// first and sends them once, which is what joinDone already did.
func TestSetupRunIsTheDoneStepInTodaysOrder(t *testing.T) {
	js := readAppJS(t)
	run := jsFuncBody(t, js, "function joinRun()")
	for _, want := range []string{`setupGo("done")`, "joinDone(joinReady.ip, joinReady.st)"} {
		if !strings.Contains(run, want) {
			t.Errorf("the wizard's last door lost %q", want)
		}
	}
	if strings.Index(run, `setupGo("done")`) > strings.Index(run, "joinDone(") {
		t.Error("the run starts before the wizard says which step it is")
	}
	done := jsFuncBody(t, js, "function joinDone(ip, st)")
	p, h, n, a := strings.Index(done, "joinPair(ip)"), strings.Index(done, "setJoinHome(ip)"),
		strings.Index(done, "setJoinName(ip)"), strings.Index(done, "autoInstall(ip)")
	if p < 0 || h < 0 || n < 0 || a < 0 || !(p < h && h < n && n < a) {
		t.Errorf("the run is out of order: pair %d, home %d, name %d, seed %d", p, h, n, a)
	}
	// The answers the wizard gathered travel to that address and nowhere else: the run has two
	// mentions in the client, its definition and the one door that starts it, and every LAN
	// answer reaches that door through the wizard's own seam.
	if n := strings.Count(js, "joinDone("); n != 2 {
		t.Errorf("%d mentions of joinDone: the run has one door, and the wizard holds it", n)
	}
	// Two: its definition and the watch's call. The Wi-Fi tab's Join button was the third until
	// om-settings removed the tab (the orb's own settings page joins networks now).
	if n := strings.Count(js, "joinLanded("); n != 2 {
		t.Errorf("%d mentions of joinLanded: every answer that says the board is on the LAN walks the wizard", n)
	}
	// The two questions stand between the join and the run: the Wi-Fi step's answer goes to
	// Location, and only the Name step's doors reach joinRun.
	watch := jsFuncBody(t, js, "function onWatchResult(res)")
	if !strings.Contains(watch, "joinLanded(res.ip, res.status)") {
		t.Error("a board the watch found on the LAN is run without asking the wizard's optional questions first")
	}
}

// The wizard's foot carries its two standing exits on every step, over a rule, as the site's
// /setup does (owner 2026-11-30): "Start over" ends this setup and hands back the door that
// begins one, and "I'm done" is today's Cancel. Neither outranks a seed crossing the room, and
// Start over asks before it stops a write because a board stopped half-way needs a full install.
func TestSetupFootCarriesItsTwoStandingDoors(t *testing.T) {
	js, page := readAppJS(t), readWebFile(t, "index.html")
	for _, want := range []string{`id="wj-startover"`, `data-w="hub.setup.start-over"`,
		`id="wj-cancel"`, `data-w="hub.setup.im-done"`} {
		if !strings.Contains(page, want) {
			t.Errorf("the join dialog's foot is missing %s", want)
		}
	}
	over := jsFuncBody(t, js, `$("#wj-startover").onclick = async () => {`)
	for _, want := range []string{"if (seedGuard()) return;", "The write would stop half-way",
		"Stop and start over", "Keep installing",
		"closeJoinDialog();", "fpHide();", "openNewOrbDialog();"} {
		if !strings.Contains(over, want) {
			t.Errorf("Start over lost %q", want)
		}
	}
	// "I'm done" is today's door: the same id and the same close, so the backdrop, Escape and the
	// seed guard all keep answering it.
	if !strings.Contains(js, `$("#wj-cancel").onclick = closeJoinDialog;`) {
		t.Error(`"I'm done" is no longer closeJoinDialog`)
	}
}

// The Done step has no Start over / I'm done foot, as the site's wizard (flow.tsx) has none there:
// its own exits (Open this orb, Done) are the way out (review 2026-11-30: two closes on one screen).
func TestSetupDoneStepHasNoFoot(t *testing.T) {
	if !strings.Contains(readAppJS(t), `$("#wj-foot").hidden = name === "done";`) {
		t.Error("the Done step shows the Start over / I'm done foot again")
	}
}

// om-settings §5 / H3: the hub page now frames a page on another origin, and that page can
// post messages here as easily as the theme editor can. The settings face hears exactly one
// window on exactly one origin, checks both before it reads anything of the message, and
// reads one exact value; the editor bridge still refuses any window but the editor's.
func TestJSCheckerSettingsMessageListenerChecksSourceAndOriginFirst(t *testing.T) {
	tabs := readWebFileRaw(t, "tabs.js")
	if n := strings.Count(tabs, `addEventListener("message"`); n != 1 {
		t.Fatalf("tabs.js has %d message listeners; the settings face's is the one", n)
	}
	body := jsFuncBody(t, tabs, `window.addEventListener("message", (ev) => {`)
	src, origin := strings.Index(body, "ev.source !== frame.contentWindow"), strings.Index(body, "ev.origin !== settingsOrigin")
	data := strings.Index(body, "ev.data")
	if src < 0 || origin < 0 || data < 0 || src > data || origin > data {
		t.Errorf("the listener reads ev.data (%d) before checking its source (%d) and origin (%d)", data, src, origin)
	}
	if !strings.Contains(body, `if (!frame || !settingsOrigin) return;`) {
		t.Error("the listener answers while no settings page is framed")
	}
	// bench 16d M8: three exact values now, "size" (a bounded number, the frame's height),
	// "asking" and "pair-needed"; the message is read once and anything else is dropped
	for _, want := range []string{"const m = ev.data;\n  if (!m) return;", `if (m.orbSettings === "size") {`,
		"if (!Number.isFinite(h) || h <= 0 || h > 200000) return;", `if (m.orbSettings === "asking") {`,
		`if (m.orbSettings !== "pair-needed") return;`} {
		if !strings.Contains(body, want) {
			t.Errorf("the listener lacks %q: it acts on three exact values and nothing else", want)
		}
	}
	if n := strings.Count(body, "ev.data"); n != 1 {
		t.Errorf("the listener reads ev.data %d times; it reads the one message once", n)
	}
	if n := strings.Count(body, "m."); n != 4 {
		t.Errorf("the listener reads %d fields of the message; it reads orbSettings three times and h once", n)
	}
	for _, never := range []string{"innerHTML", "eval(", "Function(", "textContent = ev", "postMessage"} {
		if strings.Contains(body, never) {
			t.Errorf("the listener uses %q; a framed page's message is never evaluated or written into the page", never)
		}
	}
	app := readWebFileRaw(t, "app.js")
	if n := strings.Count(app, `addEventListener("message"`); n != 1 {
		t.Errorf("app.js has %d message listeners; themeBridge is the one", n)
	}
	bridge := jsFuncBody(t, app, "async function themeBridge(ev)")
	for _, want := range []string{`const frame = $("#mn-theme-editor-frame");`,
		"if (!frame || ev.source !== frame.contentWindow) return;",
		"if (!themeEditorOrigin || ev.origin !== themeEditorOrigin) return;"} {
		if !strings.Contains(bridge, want) {
			t.Errorf("themeBridge lost %q; the settings frame could reach the editor bridge", want)
		}
	}
}
