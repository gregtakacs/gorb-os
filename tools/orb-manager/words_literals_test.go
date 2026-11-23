package main

import (
	"encoding/json"
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"testing"
)

// The hub's half of the words' literal lint (web/runtime/_selftest/words-literals.js holds the
// pages'). Every sentence the hub hands a page — a refusal's JSON, a streamed run's progress
// line, a plain-text error page — is found here where it is written: a string literal inside the
// arguments of one of the hub's answer helpers below. A coded refusal (refuse(code, …)) has its
// English in web/words.en.js and is never a literal. Every literal sentence left is named in
// testdata/words-literals-held.json with the reason it is still English, so a new one fails this
// test until it is a code or is held by name; a held one the code no longer has fails too.
//
// Not read here, by design: log lines (the hub's own log, read by whoever runs it), the flags'
// usage text (a terminal's), comments, and error values built with fmt.Errorf / errors.New until
// a door hands them on (the door's helper is where a sentence reaches a page).

// the helpers whose arguments a page reads
var wordsAnswerHelpers = map[string]bool{
	"s.jsonErr": true, "s.jsonErrFields": true, "pairSay": true, "pageReject": true, "reject": true,
	"proxyError": true, "http.Error": true, "send": true, "s.warmStep": true, "s.themeDone": true,
	"s.setSend": true, "s.updSet": true, "beatFor": true, "jrefuse": true, "bad": true, "errSeed": true,
	"s.identities.doneLan": true, "s.identities.doneFailed": true, "s.dropPairing": true, "editorRefused": true,
	"jshape": true,
}

// the stream frames' types, and the fields of theirs a page shows: a literal written into one of
// them is a sentence as much as one handed to a helper
var wordsFrameTypes = map[string]bool{"installStep": true, "planStep": true}
var wordsFrameFields = map[string]bool{"Note": true, "Label": true}

var wordsFragment = regexp.MustCompile(`\pL{2,}`)

var wordsProse = regexp.MustCompile(`\pL{2,}.*\s.*\pL{2,}|^\pL{2,}.*[.!?…]$`)

type goLiteral struct {
	file, text string
	line       int
}

func goCallName(e ast.Expr) string {
	switch x := e.(type) {
	case *ast.Ident:
		return x.Name
	case *ast.SelectorExpr:
		return goCallName(x.X) + "." + x.Sel.Name
	}
	return ""
}

// hubAnswerLiterals is every prose literal inside an answer helper's arguments, in the package's
// non-test files
func hubAnswerLiterals(t *testing.T) []goLiteral {
	t.Helper()
	files, err := filepath.Glob("*.go")
	if err != nil {
		t.Fatal(err)
	}
	fs := token.NewFileSet()
	var out []goLiteral
	for _, f := range files {
		if strings.HasSuffix(f, "_test.go") {
			continue
		}
		af, err := parser.ParseFile(fs, f, nil, 0)
		if err != nil {
			t.Fatal(err)
		}
		collectAs := func(a ast.Node, prose *regexp.Regexp) {
			ast.Inspect(a, func(m ast.Node) bool {
				if fl, ok := m.(*ast.FuncLit); ok && fl != nil {
					return false // a callback's body is code of its own
				}
				bl, ok := m.(*ast.BasicLit)
				if !ok || bl.Kind != token.STRING {
					return true
				}
				s, err := strconv.Unquote(bl.Value)
				if err == nil && prose.MatchString(s) {
					out = append(out, goLiteral{file: f, text: s, line: fs.Position(bl.Pos()).Line})
				}
				return true
			})
		}
		collect := func(a ast.Node) { collectAs(a, wordsProse) }
		// a frame's field is shown whole, so any word in it is words: "Sending " + title + "…"
		collectFrag := func(a ast.Node) { collectAs(a, wordsFragment) }
		ast.Inspect(af, func(n ast.Node) bool {
			switch x := n.(type) {
			case *ast.CallExpr:
				if wordsAnswerHelpers[goCallName(x.Fun)] {
					for _, a := range x.Args {
						collect(a)
					}
				}
			case *ast.CompositeLit: // a stream line's note or a plan entry's label, written in place
				lits := []*ast.CompositeLit{x}
				if at, ok := x.Type.(*ast.ArrayType); ok && wordsFrameTypes[goCallName(at.Elt)] {
					lits = lits[:0] // []planStep{{…}, {…}}: the entries name no type of their own
					for _, e := range x.Elts {
						if el, ok := e.(*ast.CompositeLit); ok && el.Type == nil {
							lits = append(lits, el)
						}
					}
				} else if !wordsFrameTypes[goCallName(x.Type)] {
					lits = nil
				}
				for _, cl := range lits {
					for _, e := range cl.Elts {
						if kv, ok := e.(*ast.KeyValueExpr); ok && wordsFrameFields[goCallName(kv.Key)] {
							collectFrag(kv.Value)
						}
					}
				}
			case *ast.AssignStmt: // st.Note = "…", label = "…" set before the line is sent
				for i, l := range x.Lhs {
					if se, ok := l.(*ast.SelectorExpr); ok && wordsFrameFields[se.Sel.Name] && i < len(x.Rhs) {
						collectFrag(x.Rhs[i])
					}
				}
			}
			return true
		})
	}
	return out
}

func TestHubAnswerLiteralsAreWordsOrHeld(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("testdata", "words-literals-held.json"))
	if err != nil {
		t.Fatal(err)
	}
	var held map[string]map[string]string
	if err := json.Unmarshal(raw, &held); err != nil {
		t.Fatalf("testdata/words-literals-held.json: %v", err)
	}
	seen := map[string]bool{}
	var fresh []string
	for _, l := range hubAnswerLiterals(t) {
		if _, ok := held[l.file][l.text]; ok {
			seen[l.file+"\x00"+l.text] = true
			continue
		}
		b, _ := json.Marshal(l.text)
		fresh = append(fresh, l.file+":"+strconv.Itoa(l.line)+": words outside the words files: "+string(b))
	}
	sort.Strings(fresh)
	for _, f := range fresh {
		t.Error(f + " (make it a refuse() code with its entry in web/words.en.js, or hold it by name with its reason)")
	}
	for file, texts := range held {
		for text, reason := range texts {
			if strings.TrimSpace(reason) == "" {
				t.Errorf("%s: the held text %q names no reason", file, text)
			}
			if !seen[file+"\x00"+text] {
				t.Errorf("%s: the held text %q is no longer in the file", file, text)
			}
		}
	}
}

// the lint must find what it is for
func TestHubAnswerLiteralsLintFindsALiteral(t *testing.T) {
	dir := t.TempDir()
	src := "package main\nfunc f(s *Server, w any) {\n\ts.jsonErr(w, \"the orb is not there\")\n\ts.jsonErrOf(w, refuse(\"hub.refuse.x\"))\n\tlog.Printf(\"a log line with words\")\n}\n"
	if err := os.WriteFile(filepath.Join(dir, "x.go"), []byte(src), 0o644); err != nil {
		t.Fatal(err)
	}
	wd, _ := os.Getwd()
	if err := os.Chdir(dir); err != nil {
		t.Fatal(err)
	}
	defer func() { _ = os.Chdir(wd) }()
	got := hubAnswerLiterals(t)
	if len(got) != 1 || got[0].text != "the orb is not there" {
		t.Fatalf("the lint found %v in a source with one literal answer, a coded one and a log line", got)
	}
}

// the journal's refusals are the kit's words: every journal.* key the hub names is an entry of
// web/runtime/studio@1/words.en.js, and a refusal's English is that entry filled
func TestJournalRefusalsAreKitWords(t *testing.T) {
	keyRe := regexp.MustCompile(`"(journal\.[a-z0-9-]+)"`)
	n := 0
	for _, f := range []string{"journal.go", "designs.go"} {
		raw, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		for _, m := range keyRe.FindAllStringSubmatch(string(raw), -1) {
			if m[1] == "journal.json" { // the journal's file name, not a key
				continue
			}
			n++
			if kitSentence(m[1], nil) == m[1] {
				t.Errorf("%s names %s, which the kit's words do not hold", f, m[1])
			}
		}
	}
	if n < 30 {
		t.Errorf("found only %d journal words keys in journal.go and designs.go", n)
	}
	r := jrefuse(409, "gone", "journal.gone", "name", "Moon", "app", "clock")
	if r.Error() != "“Moon” is no longer in the clock library on this hub" || r.words != "journal.gone" || r.vars["name"] != "Moon" {
		t.Errorf("a provoked journal refusal reads %q (words %q, vars %v)", r.Error(), r.words, r.vars)
	}
}
