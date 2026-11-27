package main

// SA1b (orb-os-net design ruling 58, as the owner clarified it): Orb Manager is a
// standalone product and it never talks to the design site, under any host it has had. It is not cut off from the
// internet — the map tool fetches OpenFreeMap's planet, the home card's map draws
// OpenStreetMap tiles, a source may name any host the owner types — and none of that is
// this file's business. What is this file's business is the site: its hosts, its API
// paths, and the switch that used to open its doors. SA1 removed all of it; a check that
// only reads the README cannot tell that from a feature flag nobody turned on.
//
// So this is a source check, the way its predecessor was one: the connecting that would
// matter does not happen in a test, and the only way to see a door that came back is to
// read the tree that is about to be built. It walks every non-test .go file under the
// hub (packages the binary links and tools it does not — the rule is about the tree, not
// about one build) and every file under web/ except web/runtime/ and web/vendor/, which
// are vendored bytes with their own checks and are not this hub's prose.
//
// TestTheSiteCheckCatchesAPlantedSiteRef is the other half, and the same argument as the
// dial check's: a walker that reports nothing passes for the truth or because it opened
// nothing, and those look identical from here. Each fault below is planted in a file on
// disk first, so the reading is proven along with the matching.
//
// This file names the forbidden strings, and it is a _test.go file, so it is outside the
// walk: that is how the rule about no allowlist is kept without a hole in the rule.

import (
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
)

// siteText is one thing that may not appear in the hub's own text. The needles are plain
// substrings, not patterns: every one of them is a name or a path, and a rule someone can
// grep by hand is a rule that survives a rewrite of this file.
type siteText struct {
	needle string
	rule   string
}

// siteHosts is every host the design site has had or has, in one list: it started on the
// family host (orb.takacsfamily.com, with its orb-studio-*.takacsfamily.com editors), was
// named orb-os.net, then orb-studio.net, and is theorb.studio now (beta test.theorb.studio).
// A needle is the registered domain, so every subdomain of it (test., www., orbs., an
// editor's studio host) is caught by the same entry. A move to another domain adds a line
// here and nowhere else.
var siteHosts = []string{
	"takacsfamily.com",
	"orb-os.net",
	"orb-studio.net",
	"theorb.studio",
}

// siteHostRule is what a host fault says: the rule's own words, whichever host it was.
const siteHostRule = "the design site's host: Orb Manager has no door onto it"

// siteTexts is the whole list: every site host above, and the names and paths below. There
// is no exemption in it: the site's doors are gone, so nothing kept needs to name them, and
// a kept comment that wanted to says "the design site" instead.
var siteTexts = append(siteHostTexts(), []siteText{
	{"orb-studio-", "a name built on the design site: same rule"},
	{"/api/hub/", "a design-site API path: the hub's doors are the ones its routes() mount"},
	{"/api/dev/", "a design-site API path: same rule"},
}...)

func siteHostTexts() []siteText {
	out := make([]siteText, 0, len(siteHosts))
	for _, h := range siteHosts {
		out = append(out, siteText{h, siteHostRule})
	}
	return out
}

// asciiLower lowers A-Z only, so a byte offset in the result is the same offset in the
// line it came from: a host is the same host in capitals, and the report still points at it.
func asciiLower(s string) string {
	b := []byte(s)
	for i, c := range b {
		if 'A' <= c && c <= 'Z' {
			b[i] = c + ('a' - 'A')
		}
	}
	return string(b)
}

// siteFlag is the one flag name that may not come back. It is checked as a string literal
// rather than as the word, because the word is in prose this hub keeps — a comment about
// a cross-site request is not a flag named site.
const siteFlag = "site"

const siteFlagRule = "a flag named site: the switch was removed, not defaulted off"

// siteFault is one forbidden thing at one place, in the shape an editor jumps from.
type siteFault struct{ pos, rule string }

func (f siteFault) String() string { return f.pos + ": " + f.rule }

// siteFaultsIn reads one file's bytes and returns every forbidden thing it contains. The
// text needles are matched on the raw bytes, so a comment, a string and a URL in a hint
// are all the same to them; only the flag rule parses, and it parses to tell a definition
// from a sentence.
func siteFaultsIn(path string, src []byte) []siteFault {
	var out []siteFault
	for i, line := range strings.Split(asciiLower(string(src)), "\n") {
		for _, t := range siteTexts {
			for at := 0; ; {
				j := strings.Index(line[at:], t.needle)
				if j < 0 {
					break
				}
				out = append(out, siteFault{fmt.Sprintf("%s:%d:%d", path, i+1, at+j+1), t.rule})
				at += j + len(t.needle)
			}
		}
	}
	if strings.HasSuffix(path, ".go") {
		out = append(out, siteFlagFaultsIn(path, src)...)
	}
	return out
}

// siteFlagFaultsIn parses one Go file and reports every string literal that is exactly the
// forbidden flag name. A flag is defined by handing its name to the flag package as a
// literal — BoolVar, String, Var, Lookup, PrintDefaults of a set built from such names —
// so the literal is the definition for anyone who writes one, and an unparseable file is
// reported rather than skipped: a check that reads nothing passes.
func siteFlagFaultsIn(path string, src []byte) []siteFault {
	fset := token.NewFileSet()
	file, err := parser.ParseFile(fset, path, src, parser.SkipObjectResolution)
	if err != nil {
		return []siteFault{{path + ":1:1", "the hub's own Go does not parse, so the flag rule read nothing: " + err.Error()}}
	}
	var out []siteFault
	ast.Inspect(file, func(n ast.Node) bool {
		lit, ok := n.(*ast.BasicLit)
		if !ok || lit.Kind != token.STRING {
			return true
		}
		if v, err := strconv.Unquote(lit.Value); err == nil && v == siteFlag {
			out = append(out, siteFault{fmt.Sprintf("%s:%d:%d", path,
				fset.Position(lit.Pos()).Line, fset.Position(lit.Pos()).Column), siteFlagRule})
		}
		return true
	})
	return out
}

// siteSourceFiles is the check's whole scope: the hub's Go, and the web it serves.
func siteSourceFiles(t *testing.T) (goFiles, webFiles []string) {
	t.Helper()
	err := filepath.WalkDir(".", func(p string, d os.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() {
			return nil
		}
		if !strings.HasSuffix(p, ".go") || strings.HasSuffix(p, "_test.go") {
			return nil
		}
		goFiles = append(goFiles, p)
		return nil
	})
	if err != nil {
		t.Fatalf("walk the hub's Go: %v", err)
	}
	err = filepath.WalkDir("web", func(p string, d os.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() {
			// Vendored bytes and the OS theme runtime are not this hub's prose: the
			// runtime is another product's code with its own vendor-check, and the
			// spec's rule is about what Orb Manager itself says.
			if p == filepath.Join("web", "runtime") || p == filepath.Join("web", "vendor") {
				return filepath.SkipDir
			}
			return nil
		}
		webFiles = append(webFiles, p)
		return nil
	})
	if err != nil {
		t.Fatalf("walk the hub's web: %v", err)
	}
	return goFiles, webFiles
}

// The rule, run over the tree it is sitting in.
func TestTheHubCarriesNothingForTheSite(t *testing.T) {
	goFiles, webFiles := siteSourceFiles(t)
	// The floor is part of the test: a walk that quietly found nothing would pass. The
	// hub is a hundred-odd Go files and five of web today.
	if len(goFiles) < 100 || len(webFiles) < 4 {
		t.Fatalf("the walk found %d Go files and %d web files; this hub is bigger than that, so the walk is broken",
			len(goFiles), len(webFiles))
	}
	var faults []siteFault
	for _, f := range append(append([]string{}, goFiles...), webFiles...) {
		src, err := os.ReadFile(f)
		if err != nil {
			t.Fatalf("read %s: %v", f, err)
		}
		faults = append(faults, siteFaultsIn(f, src)...)
	}
	t.Logf("%d Go files, %d web files, %d faults", len(goFiles), len(webFiles), len(faults))
	for _, f := range faults {
		// One line each, in the shape an editor jumps from.
		t.Error(f.String())
	}
}

// The check checking itself. Each case below commits exactly one forbidden thing in a file
// written to disk and read back, so the reading is proven along with the matching, and it
// must come back naming its rule. The clean rows are in the same table because "it reported
// nothing" is only evidence beside a case that proves the checker can report something — the
// argument TestJSCheckerCatchesBrokenCode makes about the JS checker, and this is the same
// kind of hand-written walker with the same way to go silently wrong.
func TestTheSiteCheckCatchesAPlantedSiteRef(t *testing.T) {
	cases := []struct {
		name string
		file string // written under this name: the .go suffix is what earns the flag rule
		src  string
		// want is "" for nothing reported, else a substring of exactly one fault. The rule's
		// own words, not the needle: a report that found the file but says nothing about the
		// reason is not a report someone can act on.
		want string
	}{
		{"the site's host in a Go string", "planted.go",
			"package p\n\nconst u = \"https://orb-studio.net/t/1\"\n", "no door onto it"},
		{"the site's host in the page", "planted.html",
			"<a href=\"https://orb-studio.net/t/1\">designs</a>\n", "no door onto it"},
		{"a name built on the site", "planted.js",
			"const u = \"https://cdn.orb-studio-assets/x.js\";\n", "a name built on the design site"},
		{"the family host", "planted.css",
			"/* from takacsfamily.com */\n", "no door onto it"},
		{"the family host's site, as it was", "planted.go",
			"package p\n\nconst u = \"https://orb.takacsfamily.com/t/1\"\n", "no door onto it"},
		{"the site's first name", "planted.js",
			"fetch(\"https://orb-os.net/api/x\");\n", "no door onto it"},
		{"the site's host today", "planted.go",
			"package p\n\nconst u = \"https://theorb.studio/t/1\"\n", "no door onto it"},
		{"its beta, a subdomain", "planted.html",
			"<a href=\"https://test.theorb.studio/me/designs\">mine</a>\n", "no door onto it"},
		{"and its www, in capitals", "planted.js",
			"const u = \"HTTPS://WWW.TheOrb.Studio/\";\n", "no door onto it"},
		{"one of the site's API paths", "planted.go",
			"package p\n\nconst p = \"/api/hub/status\"\n", "a design-site API path"},
		{"the other one, in the page's JS", "planted.js",
			"fetch(\"/api/dev/designs\");\n", "a design-site API path"},
		{"a flag named site, defined", "planted.go",
			"package p\n\nimport \"flag\"\n\nfunc f() {\n\tvar b bool\n\tflag.BoolVar(&b, \"site\", true, \"open the doors\")\n}\n",
			"a flag named site"},
		{"and the bare literal, wherever it sits — the rule is blunt on purpose", "planted.go",
			"package p\n\nvar m = map[string]int{\"site\": 1}\n", "a flag named site"},
		{"clean: the hub's own doors", "planted.go",
			"package p\n\nconst p = \"/api/maps/fetch\"\n", ""},
		{"clean: the word site in prose is not the flag, and \"the design site\" is not a needle", "planted.js",
			"// a cross-site form post is refused; the design site's doors are gone.\n", ""},
		{"clean: a string that starts like the host and stops short of it", "planted.go",
			"package p\n\nconst s = \"orb-studi\"\n", ""},
	}
	dir := t.TempDir()
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			p := filepath.Join(dir, tc.file)
			if err := os.WriteFile(p, []byte(tc.src), 0o644); err != nil {
				t.Fatal(err)
			}
			src, err := os.ReadFile(p)
			if err != nil {
				t.Fatal(err)
			}
			got := siteFaultsIn(p, src)
			if tc.want == "" {
				if len(got) != 0 {
					t.Fatalf("reported %v for a clean file", got)
				}
				return
			}
			if len(got) != 1 {
				t.Fatalf("planted one fault, got %v", got)
			}
			if !strings.Contains(got[0].String(), tc.want) {
				t.Errorf("the report reads %q, want it to say %q", got[0].String(), tc.want)
			}
			if !strings.Contains(got[0].pos, tc.file+":") {
				t.Errorf("%s names no file the reader can open: %s", tc.name, got[0].String())
			}
		})
	}
}

// The report's address, exactly: a fault must point at the line it was found on, which is
// the only reason a list of faults is shorter to act on than a paragraph about the hub.
func TestTheSiteCheckPointsAtTheLine(t *testing.T) {
	src := "package p\n\nimport \"flag\"\n\nfunc f() {\n\tvar b bool\n\tflag.BoolVar(&b, \"site\", true, \"\")\n}\n"
	got := siteFaultsIn("planted/main.go", []byte(src))
	if len(got) != 1 {
		t.Fatalf("planted one fault, got %v", got)
	}
	if !strings.HasSuffix(got[0].pos, ":7:19") {
		t.Errorf("the fault points at %q, want line 7, where the flag's name is", got[0].pos)
	}
	if one := fmt.Sprint(got[0]); !strings.Contains(one, "planted/main.go:7:19") {
		t.Errorf("the report reads: %s", one)
	}
}

// The scope itself, pinned: the files the rule must read are in the walk and the ones it
// must not are outside it. Both halves matter — a walk that skipped web/ would pass the
// rule while reading half the hub, and a walk that read web/vendor/ would fail on bytes
// this repo does not write.
func TestTheSiteWalkIsTheHub(t *testing.T) {
	goFiles, webFiles := siteSourceFiles(t)
	have := map[string]bool{}
	for _, f := range append(append([]string{}, goFiles...), webFiles...) {
		have[filepath.ToSlash(f)] = true
	}
	for _, want := range []string{
		"main.go", "maps.go", "window.go", "internal/orbnet/client.go", "internal/orbauth/orbauth.go",
		"internal/orbfake/orbfake.go", "cmd/orbvendor/main.go",
		"web/app.js", "web/index.html", "web/app.css", "web/tabs.js",
	} {
		if !have[want] {
			t.Errorf("the walk never opened %s, so nothing in it is checked", want)
		}
	}
	for _, f := range goFiles {
		if strings.HasSuffix(f, "_test.go") {
			t.Errorf("the walk read %s: a check that reads tests is a check that grades them", f)
		}
	}
	for _, f := range webFiles {
		for _, skip := range []string{"web/runtime/", "web/vendor/"} {
			if strings.HasPrefix(filepath.ToSlash(f), skip) {
				t.Errorf("the walk read %s, under %s, which this rule does not speak for", f, skip)
			}
		}
	}
}

// The host list, pinned from the outside: every host the design site has had or has, and the
// subdomains it serves today, is a fault as a URL. A list that lost one (a rename that edited
// the newest host in and the old one out) fails here by name.
func TestTheSiteHostListIsWhole(t *testing.T) {
	for _, h := range []string{
		"orb.takacsfamily.com", "orb-studio-big-clock.takacsfamily.com", "orb-os.net", "www.orb-os.net",
		"orb-studio.net", "www.orb-studio.net", "orbs.orb-studio.net",
		"theorb.studio", "test.theorb.studio", "www.theorb.studio", "orb-studio-clock.test.theorb.studio",
	} {
		got := siteFaultsIn("planted.js", []byte("const u = \"https://"+h+"/t/1\";\n"))
		found := false
		for _, f := range got {
			if f.rule == siteHostRule {
				found = true
			}
		}
		if !found {
			t.Errorf("https://%s/t/1 is not a fault, so Orb Manager could name it: %v", h, got)
		}
	}
}
