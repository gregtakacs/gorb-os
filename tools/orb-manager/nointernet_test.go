package main

// SA1 step 4 (orb-os-net design ruling 58): "Orb Manager is a standalone product and
// never talks to the internet." internal/lanonly is where that is enforced on the socket;
// this file enforces it on the source tree, because one door is only a door until
// something grows a second one.
//
// It is a source check rather than a runtime one for the reason the dialing that matters
// does not happen in a test: a hub that opens exactly one wrong connection on an owner's
// machine broke its own promise, and no suite that passes on a bench would have said so.
// So this reads the code. It parses every non-test file of the hub binary's own package
// and every package under internal/ those files reach, and fails on the four shapes that
// would put a connection outside the one door: a standard-library dial or lookup entry
// point, a hand-written net.Dialer, net.Resolver or http.Transport, an http.Client that
// would take the default transport, and a new(...) of any of them.
//
// The walk follows imports instead of naming packages on purpose: cmd/ is full of tools
// that may reach anywhere (the vendor fetcher's whole job is downloading), and the moment
// a package is linked into the hub the rule applies to it. When someone adds an import,
// this check notices before the README has to.
//
// TestTheDialCheckCatchesAPlantedDial is the other half. A check that reports nothing
// might be reporting the truth or reading nothing, and those look identical from here;
// planting each fault in an in-memory source and watching it come back is what tells them
// apart. jscheck_test.go's planted syntax error is the pattern.

import (
	"bytes"
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// hubModule is this module's path: the prefix that marks an import as one of the hub's own
// packages, and so as one this check must open.
const hubModule = "github.com/gregtakacs/gorb-os/tools/orb-manager"

// dialExemptFile is the one file allowed to write down a dialer: the one door itself.
// Every other rule still applies inside it, which is why it may not hand out a client
// wearing the default transport either.
const dialExemptFile = "internal/lanonly/lanonly.go"

// dialExemptMark is the sentence the door's own Transport literal answers rule 2
// with: a Transport is banned outside the door because it picks its own
// DialContext, and inside the door it is pinned to the door's dialer a few lines
// below the mark. The exemption is narrow — rule 2's net.Dialer and net/http.
// Transport in this one file, and only where the mark is present — so every
// other rule, and every other file, is held to the letter.
const dialExemptMark = "dialcheck: exempt"

// bannedSelectors is import path -> name -> the rule's words. It is keyed on the import
// path and not on the word a file writes, so an alias is the same call: a file that
// imports net/http as h and writes h.Get is a file that calls http.Get.
var bannedSelectors = map[string]map[string]string{
	"net/http": {
		"DefaultClient":    "http.DefaultClient dials anything and reads the environment's proxy",
		"DefaultTransport": "http.DefaultTransport is a dialer this hub does not control",
		"Get":              "http.Get is http.DefaultClient by another route",
		"Head":             "http.Head is http.DefaultClient by another route",
		"Post":             "http.Post is http.DefaultClient by another route",
		"PostForm":         "http.PostForm is http.DefaultClient by another route",
	},
	"net": {
		"Dial":            "net.Dial connects before anything can ask whether it should",
		"DialTimeout":     "net.DialTimeout connects before anything can ask whether it should",
		"DialTCP":         "net.DialTCP opens a socket this hub never inspected",
		"DialIP":          "net.DialIP opens a socket this hub never inspected",
		"DialUnix":        "an abstract socket is not a dial this hub needs, and one rule is one rule",
		"LookupHost":      "the hub resolves nothing: a name that reaches the one door is refused",
		"LookupIP":        "the hub resolves nothing: a name that reaches the one door is refused",
		"LookupAddr":      "the hub resolves nothing: a name that reaches the one door is refused",
		"LookupCNAME":     "the hub resolves nothing: a name that reaches the one door is refused",
		"LookupMX":        "the hub resolves nothing: a name that reaches the one door is refused",
		"LookupNS":        "the hub resolves nothing: a name that reaches the one door is refused",
		"LookupSRV":       "the hub resolves nothing: a name that reaches the one door is refused",
		"LookupTXT":       "the hub resolves nothing: a name that reaches the one door is refused",
		"LookupPort":      "the hub reads no service database: see -orb-port for the one port it knows",
		"DefaultResolver": "the package's own resolver is a dialer of last resort, and it is not this one",
	},
	"crypto/tls": {
		"Dial":           "tls.Dial connects before anything can ask whether it should",
		"DialWithDialer": "tls.DialWithDialer hands a dial of its own to the handshake",
	},
}

// bannedLiterals names the types no file may build by hand outside the one door.
var bannedLiterals = map[string]map[string]string{
	"net": {
		"Dialer":   "a net.Dialer written down is a second dialer, and the second one carries no rule",
		"Resolver": "a net.Resolver is a way to look up an address this hub should never reach",
	},
	"net/http": {
		"Transport": "an http.Transport written down picks its own DialContext, and that is the hole",
	},
}

// dialFault is one place one rule was broken.
type dialFault struct {
	pos  string // file:line:col
	rule string // "rule 1" .. "rule 4"
	what string // the symbol or type, spelled as its import path
	why  string
}

func (f dialFault) String() string {
	return fmt.Sprintf("%s: %s: %s — %s", f.pos, f.rule, f.what, f.why)
}

// dialFaultsIn parses one file's source and returns every connection it would open
// outside the one door. path is what a report names and what the one exemption matches, so
// an in-memory source is checked by giving it the name it would have had.
func dialFaultsIn(path string, src []byte) []dialFault {
	fset := token.NewFileSet()
	file, err := parser.ParseFile(fset, path, src, parser.SkipObjectResolution)
	if err != nil {
		// A file the checker cannot read is a file it has not checked, and that is the
		// failure — not a reason to be quiet about it.
		return []dialFault{{pos: path, rule: "check", what: "parse", why: err.Error()}}
	}
	var faults []dialFault

	// local name -> import path, for the three packages whose entry points are banned.
	qual := map[string]string{}
	for _, imp := range file.Imports {
		p := strings.Trim(imp.Path.Value, `"`)
		if _, interesting := bannedSelectors[p]; !interesting {
			continue
		}
		switch {
		case imp.Name == nil:
			qual[p[strings.LastIndex(p, "/")+1:]] = p // net/http -> http, crypto/tls -> tls
		case imp.Name.Name == ".":
			// A dot-import hides every banned call below the rule's eyes: Get(...) carries
			// no qualifier to look up. Refuse the import instead of missing the call.
			faults = append(faults, dialFault{pos: fset.Position(imp.Pos()).String(), rule: "rule 1",
				what: `import . "` + p + `"`, why: "a dot-import would let a banned call through as a bare call"})
		case imp.Name.Name == "_":
			// Imported for its init. None of these three dials from an init function.
		default:
			qual[imp.Name.Name] = p
		}
	}
	exempt := false
	if slash := filepath.ToSlash(path); slash == dialExemptFile || strings.HasSuffix(slash, "/"+dialExemptFile) {
		exempt = bytes.Contains(src, []byte(dialExemptMark))
	}

	ast.Inspect(file, func(n ast.Node) bool {
		switch x := n.(type) {
		case *ast.SelectorExpr:
			// Rule 1, and the only non-call of its list with it: net.DefaultResolver is a
			// value, and a value can be handed to somebody who dials through it.
			if id, ok := x.X.(*ast.Ident); ok {
				if p, seen := qual[id.Name]; seen {
					if why, bad := bannedSelectors[p][x.Sel.Name]; bad {
						faults = append(faults, dialFault{pos: fset.Position(x.Pos()).String(),
							rule: "rule 1", what: p + "." + x.Sel.Name, why: why})
					}
				}
			}
		case *ast.CompositeLit:
			sel, ok := literalType(x)
			if !ok {
				return true
			}
			p, name, seen := qualify(sel, qual)
			if !seen {
				return true
			}
			if why, bad := bannedLiterals[p][name]; bad {
				if exempt && (p == "net" && name == "Dialer" || p == "net/http" && name == "Transport") {
					break // the door writes down its dialer and pins its transport; see the mark
				}
				if p == "net/http" && name == "Transport" {
					why = "an http.Transport written down picks its own DialContext, and that is the hole"
				}
				faults = append(faults, dialFault{pos: fset.Position(x.Pos()).String(),
					rule: "rule 2", what: p + "." + name, why: why})
			}
			// Rule 3: a client that never names Transport is a client on DefaultTransport,
			// which is the one dialer this check exists to keep singular.
			if p == "net/http" && name == "Client" && !setsTransport(x) {
				faults = append(faults, dialFault{pos: fset.Position(x.Pos()).String(),
					rule: "rule 3", what: "net/http.Client with no Transport",
					why: "a client with no Transport is http.DefaultTransport on a leash nobody holds"})
			}
		case *ast.CallExpr:
			// Rule 4: new() of the same three types, which zeroes into exactly the hole a
			// literal digs.
			fn, ok := x.Fun.(*ast.Ident)
			if !ok || fn.Name != "new" || len(x.Args) != 1 {
				return true
			}
			sel, ok := x.Args[0].(*ast.SelectorExpr)
			if !ok {
				return true
			}
			p, name, seen := qualify(sel, qual)
			if !seen {
				return true
			}
			why, bad := bannedLiterals[p][name]
			if !bad && !(p == "net/http" && name == "Client") {
				return true
			}
			if p == "net/http" && name == "Client" {
				why = "a zeroed http.Client has no Transport, which is http.DefaultClient"
			}
			faults = append(faults, dialFault{pos: fset.Position(x.Pos()).String(),
				rule: "rule 4", what: "new(" + p + "." + name + ")", why: why})
		}
		return true
	})
	return faults
}

// literalType unwraps a composite literal's type: T{} and &T{} both name T.
func literalType(lit *ast.CompositeLit) (*ast.SelectorExpr, bool) {
	switch t := lit.Type.(type) {
	case *ast.SelectorExpr:
		return t, true
	case *ast.UnaryExpr:
		if s, ok := t.X.(*ast.SelectorExpr); ok {
			return s, true
		}
	}
	return nil, false
}

// qualify turns pkg.Name into (import path, Name) when the file's imports say which
// package that qualifier names.
func qualify(sel *ast.SelectorExpr, qual map[string]string) (string, string, bool) {
	id, ok := sel.X.(*ast.Ident)
	if !ok {
		return "", "", false
	}
	p, seen := qual[id.Name]
	return p, sel.Sel.Name, seen
}

// setsTransport reports whether an http.Client literal names the field at all. An explicit
// Transport: nil counts: the rule is after the client that never mentions it and takes the
// default transport without anyone deciding to.
func setsTransport(lit *ast.CompositeLit) bool {
	for _, e := range lit.Elts {
		kv, ok := e.(*ast.KeyValueExpr)
		if !ok {
			continue
		}
		if id, ok := kv.Key.(*ast.Ident); ok && id.Name == "Transport" {
			return true
		}
	}
	return false
}

// hubSourceFiles is the check's whole scope: this directory's non-test .go files, and then
// every internal package the files already on the list import, followed until the set stops
// growing. cmd/ never appears: it is package main somewhere else, this directory does not
// import it, and so it is not what the hub binary is made of.
func hubSourceFiles(t *testing.T) (dirs, files []string) {
	t.Helper()
	seen := map[string]bool{".": true}
	dirs = []string{"."}
	for i := 0; i < len(dirs); i++ {
		dir := dirs[i]
		entries, err := os.ReadDir(dir)
		if err != nil {
			t.Fatalf("read %s: %v", dir, err)
		}
		var pkgFiles []string
		for _, e := range entries {
			if e.IsDir() || !strings.HasSuffix(e.Name(), ".go") || strings.HasSuffix(e.Name(), "_test.go") {
				continue
			}
			pkgFiles = append(pkgFiles, filepath.Join(dir, e.Name()))
		}
		files = append(files, pkgFiles...)
		for _, p := range pkgFiles {
			src, err := os.ReadFile(p)
			if err != nil {
				t.Fatalf("read %s: %v", p, err)
			}
			for _, imp := range importedPaths(p, src) {
				if !strings.HasPrefix(imp, hubModule+"/internal/") {
					continue
				}
				rel := filepath.FromSlash(strings.TrimPrefix(imp, hubModule+"/"))
				if !filepath.IsLocal(rel) {
					// An import that walks up out of this module is not a package of the hub's,
					// and an internal tree one layer up belongs to a different product.
					t.Errorf("%s imports %s, outside this module's internal tree", p, imp)
					continue
				}
				if seen[rel] {
					continue
				}
				if st, err := os.Stat(rel); err != nil || !st.IsDir() {
					t.Errorf("%s imports %s, and no package directory answers at %s", p, imp, rel)
					continue
				}
				seen[rel] = true
				dirs = append(dirs, rel)
			}
		}
	}
	return dirs, files
}

// importedPaths is one file's import list as paths. Reading it is a second parse of the
// file, cheap next to the first, and it keeps the walk from depending on a fault walk that
// has its own reasons to skip a file.
func importedPaths(name string, src []byte) []string {
	file, err := parser.ParseFile(token.NewFileSet(), name, src, parser.ImportsOnly|parser.SkipObjectResolution)
	if err != nil {
		return nil // dialFaultsIn reports the parse failure; this function has nothing to add
	}
	var out []string
	for _, imp := range file.Imports {
		out = append(out, strings.Trim(imp.Path.Value, `"`))
	}
	return out
}

// The rule, run over the tree it is sitting in.
func TestNothingInTheHubDialsOutsideTheLAN(t *testing.T) {
	dirs, files := hubSourceFiles(t)
	// The floor is part of the test: a walk that quietly found nothing would pass. The
	// hub is dozens of files and eight internal packages today, so single digits mean the
	// walk broke, not that the hub got small.
	if len(dirs) < 5 || len(files) < 50 {
		t.Fatalf("the walk found %d packages and %d source files; this hub is bigger than that, so the walk is broken", len(dirs), len(files))
	}
	var faults []dialFault
	for _, f := range files {
		src, err := os.ReadFile(f)
		if err != nil {
			t.Fatalf("read %s: %v", f, err)
		}
		faults = append(faults, dialFaultsIn(f, src)...)
	}
	t.Logf("%d packages, %d files, %d faults", len(dirs), len(files), len(faults))
	for _, f := range faults {
		// One line each, in the shape an editor jumps from.
		t.Error(f.String())
	}
	if len(faults) > 0 {
		t.FailNow() // the lines above said what the hub does; nothing below this is news
	}
}

// The check checking itself. Each source below commits exactly one fault, in a function
// that commits nothing else, and the fault must come back naming its rule and its type.
// The clean rows are in the same table because "it reported nothing" is only evidence
// beside a case that proves the checker can report something — which is the argument
// TestJSCheckerCatchesBrokenCode makes about the JS checker, and this check can go
// silently wrong the same way and for the same reason: it is a hand-written walker.
func TestTheDialCheckCatchesAPlantedDial(t *testing.T) {
	cases := []struct {
		name string
		path string // reported under this name, which is how the exemption gets its case too
		src  string
		want string // "" for nothing reported, else a substring of exactly one fault
	}{
		{"clean: the one door's client", "maps.go", `package p
import (
	"time"

	"` + hubModule + `/internal/lanonly"
)
func f() { _ = lanonly.Client(time.Second) }
`, ""},
		{"clean: a client that names its Transport", "state.go", `package p
import "net/http"
func f() { _ = &http.Client{Timeout: 1, Transport: nil} }
`, ""},
		{"rule 1: http.Get", "maps.go", `package p
import "net/http"
func f() { _, _ = http.Get("http://8.8.8.8/") }
`, "rule 1: net/http.Get"},
		{"rule 1: http.DefaultClient", "state.go", `package p
import "net/http"
func f() { _, _ = http.DefaultClient.Get("http://8.8.8.8/") }
`, "rule 1: net/http.DefaultClient"},
		{"rule 1: http.PostForm", "main.go", `package p
import "net/http"
func f() { _, _ = http.PostForm("http://8.8.8.8/x", nil) }
`, "rule 1: net/http.PostForm"},
		{"rule 1: net.Dial", "security.go", `package p
import "net"
func f() { _, _ = net.Dial("tcp", "8.8.8.8:443") }
`, "rule 1: net.Dial"},
		{"rule 1: net.LookupHost", "discover.go", `package p
import "net"
func f() { _, _ = net.LookupHost("orb.example.com") }
`, "rule 1: net.LookupHost"},
		{"rule 1: net.DefaultResolver, which is not a call", "watch.go", `package p
import "net"
func f() { _ = net.DefaultResolver }
`, "rule 1: net.DefaultResolver"},
		{"rule 1: tls.Dial", "proxy.go", `package p
import "crypto/tls"
func f() { _, _ = tls.Dial("tcp", "8.8.8.8:443", nil) }
`, "rule 1: crypto/tls.Dial"},
		{"rule 1: an alias is the same call", "fleet.go", `package p
import h "net/http"
func f() { _, _ = h.Post("http://8.8.8.8/", "", nil) }
`, "rule 1: net/http.Post"},
		{"rule 1: a renamed net is the same call", "roster.go", `package p
import n "net"
func f() { _, _ = n.LookupIP("example.com") }
`, "rule 1: net.LookupIP"},
		{"rule 1: a dot-import is worse, not better", "ops.go", `package p
import . "net/http"
func f() { _, _ = Get("http://8.8.8.8/") }
`, `import . "net/http"`},
		{"rule 2: a hand-written dialer", "lane.go", `package p
import ("net"; "time")
func f() { d := &net.Dialer{Timeout: time.Second}; _ = d }
`, "rule 2: net.Dialer"},
		{"rule 2: a hand-written resolver", "discover.go", `package p
import "net"
func f() { _ = net.Resolver{PreferGo: true} }
`, "rule 2: net.Resolver"},
		{"rule 2: a hand-written transport", "client.go", `package p
import "net/http"
func f() { _ = &http.Transport{MaxIdleConns: 1} }
`, "rule 2: net/http.Transport"},
		{"rule 2: the door's own file may write its dialer", dialExemptFile, `package lanonly
// ` + dialExemptMark + `
import ("net"; "time")
func Dialer() *net.Dialer { return &net.Dialer{Timeout: time.Second} }
`, ""},
		{"and the door may write the transport the mark covers", dialExemptFile, `package lanonly
// ` + dialExemptMark + `
import "net/http"
func T() { _ = &http.Transport{Proxy: nil} }
`, ""},
		{"but not one file further in: a transport outside the door is still a second dial path", "sub/" + dialExemptFile, `package lanonly
import "net/http"
func T() { _ = &http.Transport{} }
`, "rule 2: net/http.Transport"},
		{"rule 3: a client with no Transport", "window_devtools.go", `package p
import ("net/http"; "time")
func f() { _ = &http.Client{Timeout: time.Second} }
`, "rule 3: net/http.Client with no Transport"},
		{"rule 4: new(http.Client)", "runtime.go", `package p
import "net/http"
func f() { _ = new(http.Client) }
`, "rule 4: new(net/http.Client)"},
		{"rule 4: new(net.Dialer)", "lane.go", `package p
import "net"
func f() { _ = new(net.Dialer) }
`, "rule 4: new(net.Dialer)"},
		{"rule 4: new(http.Transport)", "client.go", `package p
import "net/http"
func f() { _ = new(http.Transport) }
`, "rule 4: new(net/http.Transport)"},
		{"a local type of the same name is not the banned one", "apps.go", `package p
import "time"
type Dialer struct{ d time.Duration }
func f() { _ = Dialer{d: time.Second} }
`, ""},
		{"a local map named http is not the package", "api.go", `package p
func f() { http := map[string]int{}; _ = http["Get"] }
`, ""},
	}
	for _, tc := range cases {
		got := dialFaultsIn(tc.path, []byte(tc.src))
		if tc.want == "" {
			if len(got) != 0 {
				t.Errorf("%s: reported %d faults, want none: %v", tc.name, len(got), got)
			}
			continue
		}
		var hit *dialFault
		for i := range got {
			if strings.Contains(got[i].String(), tc.want) {
				hit = &got[i]
			}
		}
		if hit == nil {
			t.Errorf("%s: planted %q and reported %v", tc.name, tc.want, got)
			continue
		}
		if !strings.Contains(hit.pos, ".go:") {
			// A report nobody can jump to is not a report.
			t.Errorf("%s: the fault names no file and line: %s", tc.name, hit.String())
		}
	}
}

// The report's address, exactly: the fault must point at the line the call sits on, which
// is the only reason a list of faults is shorter to act on than a message about the hub.
func TestTheDialCheckPointsAtTheLine(t *testing.T) {
	src := "package p\n\nimport \"net/http\"\n\nfunc f() {\n\t_, _ = http.Get(\"http://8.8.8.8/\")\n}\n"
	got := dialFaultsIn("planted/main.go", []byte(src))
	if len(got) != 1 {
		t.Fatalf("planted one fault, got %v", got)
	}
	if !strings.HasSuffix(got[0].pos, ":6:9") {
		t.Errorf("the fault points at %q, want line 6, where the call is", got[0].pos)
	}
	if one := fmt.Sprint(got[0]); !strings.Contains(one, "planted/main.go:6:9") || !strings.Contains(one, "net/http.Get") {
		t.Errorf("the report reads: %s", one)
	}
}

// The scope itself, pinned: the packages the hub is built from must be inside the walk,
// and the ones it does not link must be outside it. That second half is what proves this is
// a walk and not a list of this package's neighbours — internal/orbfake is the fake device
// every test drives, it is reached only from _test.go files, and it is full of the shapes
// this check bans, so a check that walked it would be a check reading tests.
func TestTheDialWalkIsTheHubBinary(t *testing.T) {
	dirs, files := hubSourceFiles(t)
	have := map[string]bool{}
	for _, d := range dirs {
		have[filepath.ToSlash(d)] = true
	}
	for _, want := range []string{".", "internal/lanonly", "internal/orbnet", "internal/orbauth",
		"internal/orbbind", "internal/orbmdns", "internal/orbfleet", "internal/esprom", "internal/firmware"} {
		if !have[want] {
			t.Errorf("the walk never opened %s, so every file in it is unchecked", want)
		}
	}
	for _, absent := range []string{"internal/orbfake", "cmd/orbvendor", "cmd/orbflash"} {
		if have[absent] {
			t.Errorf("the walk opened %s, which the hub binary does not link", absent)
		}
	}
	for _, f := range files {
		if strings.HasSuffix(f, "_test.go") {
			t.Errorf("the walk read %s: a check that reads tests is a check that grades them", f)
		}
		if strings.HasPrefix(filepath.ToSlash(f), "cmd/") {
			t.Errorf("the walk read %s, a tool and not the hub", f)
		}
	}
}
