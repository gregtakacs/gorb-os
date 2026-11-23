package main

// gal7-5 (ruling 27): the hub hosts an app's own page. These tests drive the editor
// listener's two new families the way editororigin_test.go drives the rest of that port —
// s.editorHandler() directly, Host named by hand, because the Host and the credential are
// the whole grant — against a page double that answers the way main/page/orb_page.c does:
// the entry's 302, the tokened directory, the generated orb-page.js built from the C's OWN
// format string (pageFakeJS parses it out of orb_page_rules.c, so neither side can drift
// quietly), and /api/v1/apps/* behind the gate's own rule: a body with the token, an
// Origin of null, and a refusal for everything else.
//
// The double counts every dial. Half the assertions below are about an orb that was NOT
// asked — the same witness editor_gate_test.go uses — because most of the claims here are
// claims about refusals, and a refusal that dials first is not a refusal.

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbauth"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

type testHelper interface {
	Helper()
	Fatalf(format string, args ...any)
	Fatal(args ...any)
}

// --- the page double ---------------------------------------------------------------------

// pageFake is the board at the other end: main/page/orb_page.c's shape, the settings
// row that names which apps carry a page, and the app-route gate with its refusal body.

type pageFake struct {
	mu            sync.Mutex
	dials         int // every request the hub made to this board
	calls         map[string]int
	lastQ         map[string]string
	directoryHits int // requests answered by the page door itself
	boot          int
	token         string
	stale         map[string]int // slug: answer the next N route calls with the stale sentence
	pages         map[string]bool
	titles        map[string]string
	seen          map[string]http.Header // slug -> headers of the last /api/v1/apps/ call
	seenB         map[string][]byte      // slug -> body of the same call
	member        map[string][]byte      // "<slug>/<path>" -> bytes the tokened directory carries
	jsT           *testing.T             // the fake's own T, for reboot-time fixture rebuilds
	// noPages answers the settings row for the named slugs without the page key:
	// firmware that knows the app and not the door.
	noPages map[string]bool
	bigOut  int      // bytes of big.bin the double managed to write
	reports [][]byte // bodies POSTed to <slug>/report: what a live page saw (pagelive_test.go)
	// big is what GET gallery/orig answers (F34's large download), in bigPiece writes
	// bigGap apart; bigStallAt > 0 stops the answer there and holds the socket open.
	big        []byte
	bigPiece   int
	bigGap     time.Duration
	bigStallAt int
	csp        string           // the policy every /apps/ answer wears: ORB_PAGE_CSP, read out of the C
	srv        *httptest.Server // the board's socket, set by pageHubWith
	// page-auth-design §3.1: the signed open. opens counts the opens that were answered,
	// openSeen the headers of the last one; oldOS answers the open the way an orb from before
	// page-auth does (a 403 forbidden on a K2 orb, httpd's 404 on an older one), with
	// entries that still scrape; entryHits counts GETs of the bare /apps/<slug>/.
	opens     int
	openSeen  http.Header
	openBody  []byte
	oldOS     int // 0 = new firmware; 403 or 404 = the old orb's answer to the open
	entryHits int
}

// pageFake is the board at the other end: main/page/orb_page.c's shape, the settings
// row that names which apps carry a page, and the app-route gate with its refusal body.

func newPageFake(t *testing.T) *pageFake {
	t.Helper()
	t.Helper()
	p := &pageFake{
		token: "0123456789abcdef0123456789abcdef",
		stale: map[string]int{},
		calls: map[string]int{},

		lastQ:   map[string]string{},
		pages:   map[string]bool{"gallery": true, "pagefix": true},
		titles:  map[string]string{"gallery": "Gallery", "pagefix": "Page fixture", "clock": "Clock", "nope": "Nope"},
		noPages: map[string]bool{},
		seen:    map[string]http.Header{},
		seenB:   map[string][]byte{},
		member:  map[string][]byte{},
	}
	p.jsT = t
	p.csp = orbPageCSP(t)
	p.member["gallery/orb-page.js"] = pageFakeJS(t, galleryJSRules(t), "gallery", p.token)
	p.member["pagefix/orb-page.js"] = pageFakeJS(t, galleryJSRules(t), "pagefix", p.token)
	p.member["gallery/index.html"] = []byte("<!doctype html><html><head><title>Gallery</title></head>" +
		"<body>the orb's own gallery page</body></html>")
	p.member["pagefix/index.html"] = []byte("<!doctype html><html><head><title>Page fixture</title></head>" +
		"<body>fixture self-test</body></html>")
	p.member["gallery/style.css"] = []byte("body{color:#e8eaee}")
	return p
}

func (p *pageFake) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	p.mu.Lock()
	p.dials++
	p.mu.Unlock()
	switch {
	case r.URL.Path == "/api/v1/apps/settings" && r.Method == http.MethodGet:
		p.settings(w, r)
	case r.URL.Path == "/api/v1/pages/open":
		p.open(w, r)
	case strings.HasPrefix(r.URL.Path, "/api/v1/apps/") &&
		(r.Method == http.MethodGet || r.Method == http.MethodPost):
		p.appRoute(w, r)
	case strings.HasPrefix(r.URL.Path, "/apps/"):
		p.directory(w, r)
	default:
		http.NotFound(w, r) // a made-up path is what an orb says to a made-up path
	}
}

// settings answers GET /api/v1/apps/settings?id=<slug> the way h_app_settings does: an
// installed app's row, plus the page key for exactly the apps whose region holds a page.
func (p *pageFake) settings(w http.ResponseWriter, r *http.Request) {
	slug := r.URL.Query().Get("id")
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	if _, known := p.titles[slug]; !known {
		w.WriteHeader(http.StatusNotFound)
		_, _ = w.Write([]byte(`{"error":"no such app"}`))
		return
	}
	page := ""
	if p.pages[slug] && !p.noPages[slug] {
		page = `,"page":"/apps/` + slug + `/"`
	}
	_, _ = fmt.Fprintf(w, `{"slug":%q,"title":%q%s,"dist":"km","settings":[],"values":{}}`,
		slug, p.titles[slug], page)
}

// pageFakeCaller is the pairing pageHubWith installs as the hub's signer: the double's
// stand-in for the K2 core's caller check is that the open names this caller and is signed.
const pageFakeCaller = "a1b2c3d4e5f60718"

// open answers POST /api/v1/pages/open the way the firmware does (page-auth §3.1): unsigned
// is 401 unpaired, a non-JSON or bad body is refused, a slug with no page is 404 no_page,
// and a signed person gets its session URL. One session per boot is enough for the double
// (the core's reuse rule: the same caller, slug and address get the same session back).
func (p *pageFake) open(w http.ResponseWriter, r *http.Request) {
	body, _ := io.ReadAll(r.Body)
	p.mu.Lock()
	p.openSeen = r.Header.Clone()
	p.openBody = body
	old := p.oldOS
	p.mu.Unlock()
	answer := func(status int, b string) {
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(status)
		_, _ = w.Write([]byte(b))
	}
	switch old {
	case http.StatusForbidden:
		answer(403, `{"error":"this caller is not allowed to do that","code":"forbidden"}`)
		return
	case http.StatusNotFound:
		w.WriteHeader(http.StatusNotFound) // httpd: no such URI at all
		_, _ = w.Write([]byte("Nothing matches the given URI"))
		return
	}
	if r.Method != http.MethodPost {
		answer(403, `{"error":"this caller is not allowed to do that","code":"forbidden"}`)
		return
	}
	if r.Header.Get("X-Orb-Caller") != pageFakeCaller || r.Header.Get("X-Orb-Sig") == "" {
		answer(401, `{"error":"pair with this orb first","code":"unpaired"}`)
		return
	}
	if !strings.HasPrefix(r.Header.Get("Content-Type"), "application/json") {
		answer(415, `{"error":"send this as application/json","code":"json_only"}`)
		return
	}
	var req struct {
		Slug string `json:"slug"`
	}
	if json.Unmarshal(body, &req) != nil || !pageSlugOK(req.Slug) {
		answer(400, `{"error":"the request is not valid","code":"bad_request"}`)
		return
	}
	if !p.pages[req.Slug] {
		answer(404, `{"error":"this app has no page on this orb","code":"no_page"}`)
		return
	}
	p.mu.Lock()
	p.opens++
	tok := p.token
	p.mu.Unlock()
	answer(200, `{"url":"/apps/`+req.Slug+`/`+tok+`/","idle_s":1800,"max_s":43200}`)
}

// directory answers /apps/ the way orb_page.c does: the entry 302s to the orb's own page
// at /#open=<slug> (page-auth §3.4; an old OS still 302s to the tokened directory), a wrong or missing token segment 302s back out to the entry, a member
// answers with the device's four headers, and an app with no page answers the 404
// sentence. The CSP is the device's own, frame-ancestors 'none' included: rewriting it
// is the hub's job, not the double's.
func (p *pageFake) directory(w http.ResponseWriter, r *http.Request) {
	p.mu.Lock()
	p.directoryHits++
	p.mu.Unlock()
	segs := strings.Split(strings.Trim(r.URL.Path, "/"), "/") // apps, slug, seg, …
	if len(segs) < 2 || segs[0] != "apps" {
		http.NotFound(w, r)
		return
	}
	slug := segs[1]
	hdrs := func(status int) {
		w.Header().Set("Content-Security-Policy", p.csp)
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("Referrer-Policy", "no-referrer")
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(status)
	}
	if !p.pages[slug] {
		hdrs(http.StatusNotFound)
		_, _ = w.Write([]byte("no page for this app"))
		return
	}
	if len(segs) == 2 || (len(segs) == 3 && segs[2] == "") {
		p.mu.Lock()
		p.entryHits++
		old := p.oldOS
		p.mu.Unlock()
		if old != 0 {
			w.Header().Set("Location", "/apps/"+slug+"/"+p.token+"/")
		} else {
			w.Header().Set("Location", "/#open="+slug)
		}
		w.WriteHeader(http.StatusFound)
		return
	}
	if segs[2] != p.token {
		w.Header().Set("Location", "/apps/"+slug+"/")
		w.WriteHeader(http.StatusFound)
		return
	}
	path := strings.Join(segs[3:], "/")
	if path == "" {
		path = "index.html"
	}
	p.memberOut(w, hdrs, slug, path)
}

func (p *pageFake) memberOut(w http.ResponseWriter, hdrs func(int), slug, path string) {
	body := p.memberBytes(slug, path)
	if body == nil {
		hdrs(http.StatusNotFound)
		_, _ = w.Write([]byte("not found"))
		return
	}
	if path == "big.bin" || path == "huge.bin" {
		w.Header().Set("Content-Type", "application/octet-stream")
		hdrs(http.StatusOK)
		n, _ := w.Write(body)
		p.mu.Lock()
		p.bigOut = n
		p.mu.Unlock()
		return
	}
	w.Header().Set("Content-Type", pageFakeMime(path))
	hdrs(http.StatusOK)
	_, _ = w.Write(body)
}

func (p *pageFake) memberBytes(slug, path string) []byte {
	if path == "big.bin" {
		return bytes.Repeat([]byte("B"), 40960)
	}
	if path == "huge.bin" {
		return bytes.Repeat([]byte("H"), pageMemberCap+1)
	}
	return p.member[slug+"/"+path]
}

// Close takes the board away: the socket goes, the hub has no choice but to find
// the orb silent, and a test can watch what that looks like from the pane.
func (p *pageFake) Close() {
	if p.srv != nil {
		p.srv.Close()
	}
}

// lastQuery reads back the query string of the last route call for one slug.
func (p *pageFake) lastQuery(slug string) string {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.lastQ[slug]
}

// appRoute is /api/v1/apps/<slug>/<rest> behind the gate's own rule: Origin absent or
// null, X-Orb-Page carrying the boot token, and a refusal with one of the device's two
// bodies otherwise. stale[n] arms n refusals with the NO_TOKEN sentence — the reboot
// shape — before the token check, so a correctly-dressed hub call still meets it.
func (p *pageFake) appRoute(w http.ResponseWriter, r *http.Request) {
	slug, rest, _ := strings.Cut(strings.TrimPrefix(r.URL.Path, "/api/v1/apps/"), "/")
	body, _ := io.ReadAll(r.Body)
	p.mu.Lock()
	h := r.Header.Clone()
	p.seen[slug] = h
	p.seenB[slug] = body
	p.calls[slug]++
	p.lastQ[slug] = r.URL.RawQuery
	staleN := p.stale[slug]
	if staleN > 0 {
		p.stale[slug] = staleN - 1
	}
	p.mu.Unlock()
	refuse := func(msg string) {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusForbidden)
		_, _ = fmt.Fprintf(w, `{"error":%q}`, msg)
	}
	if o := h.Get("Origin"); o != "" && o != "null" {
		refuse("an app's routes answer its own page only")
		return
	}
	closed := func() { // the K2 core's answer to a request with no live session (page-auth §3.3)
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusForbidden)
		_, _ = w.Write([]byte(`{"error":"this page has closed: open the page from the orb's settings or from Orb Manager","code":"page_closed"}`))
	}
	if staleN > 0 {
		closed()
		return
	}
	if h.Get("X-Orb-Page") != p.token {
		closed()
		return
	}
	if !p.pages[slug] {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusNotFound)
		_, _ = w.Write([]byte(`{"error":"no such route"}`))
		return
	}
	if rest == "orig" && p.big != nil {
		p.serveBig(w, r)
		return
	}
	if rest == "report" && r.Method == http.MethodPost {
		p.mu.Lock()
		p.reports = append(p.reports, body)
		p.mu.Unlock()
	}
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Access-Control-Allow-Origin", "null")
	w.Header().Set("Vary", "Origin")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(http.StatusOK)
	_, _ = fmt.Fprintf(w, `{"slug":%q,"rest":%q,"ok":true}`, slug, rest)
}

// serveBig answers the large original the way the orb's gal_stream_file does: chunked (no
// length), in pieces, with the board's own pace between them.
func (p *pageFake) serveBig(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "image/jpeg")
	w.Header().Set("Access-Control-Allow-Origin", "null")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(http.StatusOK)
	fl, _ := w.(http.Flusher)
	piece := p.bigPiece
	if piece <= 0 {
		piece = 32768
	}
	for off := 0; off < len(p.big); off += piece {
		if p.bigStallAt > 0 && off >= p.bigStallAt {
			<-r.Context().Done() // a board that stopped sending and kept the socket
			return
		}
		end := min(off+piece, len(p.big))
		if _, err := w.Write(p.big[off:end]); err != nil {
			return
		}
		if fl != nil {
			fl.Flush()
		}
		if p.bigGap > 0 {
			time.Sleep(p.bigGap)
		}
	}
}

// --- the fixture, built from the C's own words --------------------------------------------

// galleryJSRules reads main/page/orb_page_rules.c — the one home of the generated line.
func galleryJSRules(t *testing.T) string {
	t.Helper()
	src := firmwareFile(t, "main/page/orb_page_rules.c")
	i := strings.Index(src, "static const char JS_TEXT[] =")
	if i < 0 {
		t.Fatalf("orb_page_rules.c has no JS_TEXT literal — the generated line moved or changed shape, and this fixture is blind without it")
	}
	rest := src[i:]
	end := strings.Index(rest, "\";\n") // the terminator of the literal, not a semicolon inside it
	if end < 0 {
		t.Fatal("JS_TEXT never terminates")
	}
	return rest[:end+1]
}

// orbPageCSP reads ORB_PAGE_CSP out of main/page/orb_page_rules.h, its adjacent string
// literals joined the way the compiler joins them: the policy the orb really sends, so the
// double cannot answer with a policy the firmware does not.
func orbPageCSP(t *testing.T) string {
	t.Helper()
	src := firmwareFile(t, "main/page/orb_page_rules.h")
	m := regexp.MustCompile(`#define[ \t]+ORB_PAGE_CSP[ \t]+((?:"(?:[^"\\\n]|\\.)*"[ \t]*(?:\\\n[ \t]*)?)+)`).FindStringSubmatch(src)
	if m == nil {
		t.Fatalf("orb_page_rules.h has no ORB_PAGE_CSP made of plain literals")
	}
	var b strings.Builder
	for _, l := range regexp.MustCompile(`"((?:[^"\\\n]|\\.)*)"`).FindAllStringSubmatch(m[1], -1) {
		b.WriteString(l[1])
	}
	return b.String()
}

// pageFakeJS fills the C's format string's four holes: the slug three times, the token
// once. The literals are lifted from the source (adjacent C strings concatenated, escapes
// resolved) rather than retyped, so the fixture is the firmware's text by construction.
func pageFakeJS(t *testing.T, decl, slug, tok string) []byte {
	t.Helper()
	lits := regexp.MustCompile(`"((?:[^"\\]|\\.)*)"`).FindAllStringSubmatch(decl, -1)
	if len(lits) == 0 {
		t.Fatal("no string literal in the JS_TEXT declaration")
	}
	var fmtStr strings.Builder
	for _, m := range lits {
		s := m[1]
		// One left-to-right pass: C escape sequences resolve against the raw text,
		// so \\/ folds to \/ (escape-backslash then slash), not to a bare slash.
		var b strings.Builder
		for i := 0; i < len(s); {
			if s[i] == '\\' && i+1 < len(s) {
				switch s[i+1] {
				case '"':
					b.WriteByte('"')
				case '\\':
					b.WriteByte('\\')
				case '/':
					b.WriteString(`\/`)
				case 'n':
					b.WriteByte('\n')
				default:
					b.WriteByte('\\')
					b.WriteByte(s[i+1])
				}
				i += 2
				continue
			}
			b.WriteByte(s[i])
			i++
		}
		fmtStr.WriteString(b.String())
	}
	f := fmtStr.String()
	if n := strings.Count(f, "%s"); n != 4 {
		t.Fatalf("the generated line has %d holes, want the four the design names", n)
	}
	return []byte(fmt.Sprintf(f, slug, slug, tok, slug))
}

// --- the hub side ------------------------------------------------------------------------

// pageHub wires a hub to a page double: the fake sits on the one address the hub has
// learned (testOrbIP, like every proxy test's board), the device client dials its port,
// and this file's process-global memos start empty so one test's opened session and gate
// verdict cannot answer for another's dials.
type pageHub struct {
	s    *Server
	fake *pageFake
	ip   string
}

// pageHubWith starts the double and points one hub at it: the fake is the board at
// testOrbIP, the device client dials the fake's port, the grant cache has seen the
// address (learn, the same call discovery's acceptance makes), and this file's
// process-global memos start empty for every test.
func pageHubWith(t *testing.T, f *pageFake) *pageHub {
	t.Helper()
	f.srv = httptest.NewServer(f)
	t.Cleanup(f.srv.Close)
	s := newHub()
	host, port, err := net.SplitHostPort(strings.TrimPrefix(f.srv.URL, "http://"))
	if err != nil {
		t.Fatal(err)
	}
	ip := net.ParseIP(host)
	if ip == nil {
		t.Fatalf("httptest handed us %q, which is not an address", host)
	}
	s.device.DevicePort = port
	s.orb = orbnet.NewClient(5 * time.Second)
	s.orb.DevicePort = port
	s.grants.learn(host)
	pageForgetBoard(ip.String())
	// The hub is paired with the double (page-auth §3.6: the open is signed): every dial to
	// it carries this pairing, the way main wires s.pairingFor.
	orbnet.SetSigner(func(string) (orbauth.Pairing, bool) {
		return orbauth.Pairing{CallerID: pageFakeCaller, Secret: bytes.Repeat([]byte{7}, 32)}, true
	})
	t.Cleanup(func() { orbnet.SetSigner(nil) })
	return &pageHub{s: s, fake: f, ip: ip.String()}
}

// editorGET and pageAPIGET hit the editor listener's mux directly, the way the
// browser's frame does: Host names the app, the header or the query carries the
// credential, and the same-origin markers say where the call came from.
func (h *pageHub) editorGET(t *testing.T, slug, path string, tokenInQuery, headerToken, crossOrigin bool) *httptest.ResponseRecorder {
	t.Helper()
	if tokenInQuery {
		path += "?et=" + h.s.editorToken(slug)
	}
	req := httptest.NewRequest(http.MethodGet, path, nil)
	req.Host = editorHostLabel(slug) + ".localhost:" + strconv.Itoa(h.s.editorPort)
	if headerToken {
		req.Header.Set(editorTokenHeader, h.s.editorToken(slug))
	}
	if crossOrigin {
		req.Header.Set("Origin", "null")
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Accept", "application/json")
		req.Header.Set("Sec-Fetch-Site", "cross-site") // what Chromium sends from the sandbox's opaque origin
	} else {
		req.Header.Set("Origin", h.s.editorOrigin(slug))
		req.Header.Set("Sec-Fetch-Site", "same-origin")
	}
	rec := httptest.NewRecorder()
	h.s.editorHandler().ServeHTTP(rec, req)
	return rec
}

// relayPageAPI is the pane's fetch: POST or GET to /pageapi with the app's editor
// token in the header and nothing else a sandboxed frame could not send.
func (h *pageHub) relayPageAPI(t *testing.T, method, slug, rest, token string, body []byte, dropHeader bool) *httptest.ResponseRecorder {
	t.Helper()
	req := httptest.NewRequest(method, "/pageapi/127.0.0.1/"+slug+"/"+rest, bytes.NewReader(body))
	req.Host = editorHostLabel(slug) + ".localhost:" + strconv.Itoa(h.s.editorPort)
	if !dropHeader {
		req.Header.Set("X-Orb-Page-Token", token)
	}
	req.Header.Set("Origin", "null")
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", "application/json")
	req.Header.Set("Content-Type", "application/json")
	rec := httptest.NewRecorder()
	h.s.editorHandler().ServeHTTP(rec, req)
	return rec
}

func (h *pageHub) dialCount() int {
	h.fake.mu.Lock()
	defer h.fake.mu.Unlock()
	return h.fake.dials
}

// pageCall drives one document-or-member navigation: the app's Host, a browser-ish
// Accept, and the credential wherever the caller means to carry it.
func (h *pageHub) pageCall(method, slug, path, token string, headerTok bool, body []byte, cookies string) *httptest.ResponseRecorder {
	if !headerTok && token != "" {
		if strings.Contains(path, "?") {
			path += "&et=" + token
		} else {
			path += "?et=" + token
		}
	}
	req := httptest.NewRequest(method, path, bytes.NewReader(body))
	req.Host = editorHostLabel(slug) + ".localhost:" + strconv.Itoa(h.s.editorPort)
	if headerTok && token != "" {
		req.Header.Set(editorTokenHeader, token)
	}
	req.Header.Set("Accept", "text/html,application/xhtml+xml,*/*;q=0.8")
	if cookies != "" {
		req.Header.Set("Cookie", cookies)
	}
	if token != "" && strings.HasPrefix(token, slug+".") {
		// what the served document's own relative loads look like: same origin,
		// and a Referer the guard's own rule accepts. A token that names another
		// app rides no referer: that load is not this page's own.
		req.Header.Set("Referer", "http://"+editorHostLabel(slug)+".localhost:"+strconv.Itoa(h.s.editorPort)+"/apps/"+h.ip+"/"+slug+"/")
	}
	rec := httptest.NewRecorder()
	h.s.editorHandler().ServeHTTP(rec, req)
	// The document lives in its session directory (serveOrbPage): the pane's entry is a
	// redirect there, which the frame follows the way Chromium does — the credential now in
	// the path, no query token, no header, a cross-site load from an opaque origin.
	if loc := rec.Header().Get("Location"); rec.Code == http.StatusFound && strings.HasPrefix(loc, "/apps/") {
		next := httptest.NewRequest(method, loc, nil)
		next.Host = req.Host
		next.Header.Set("Accept", req.Header.Get("Accept"))
		next.Header.Set("Sec-Fetch-Site", "cross-site")
		rec = httptest.NewRecorder()
		h.s.editorHandler().ServeHTTP(rec, next)
	}
	return rec
}

// pageAPI is the pane's own fetch to the relay, dressed the way a sandboxed page's
// fetch is: Origin: null, the app's credential in the header, and — when the caller
// passes them — the cookies and borrowed headers a hostile page might try to bring.
func (h *pageHub) pageAPI(method, slug, path, token string, body []byte, extra http.Header) *httptest.ResponseRecorder {
	req := httptest.NewRequest(method, "/pageapi/"+h.ip+"/"+slug+"/"+path, bytes.NewReader(body))
	req.Host = editorHostLabel(slug) + ".localhost:" + strconv.Itoa(h.s.editorPort)
	if token != "" {
		req.Header.Set(editorTokenHeader, token)
	}
	req.Header.Set("Origin", "null")
	// The header pair belongs to the caller's dress, not the helper's default: the
	// tests below are the ones asserting what the relay forwards upstream.
	for k, vs := range extra {
		for _, v := range vs {
			req.Header.Add(k, v)
		}
	}
	rec := httptest.NewRecorder()
	h.s.editorHandler().ServeHTTP(rec, req)
	return rec
}

// reboot rotates the double's boot token, which is exactly what a board reboot does
// to every session the hub opened: the memo goes stale at the device, not the clock.
func (p *pageFake) reboot() {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.boot++
	p.token = fmt.Sprintf("%032x", 0x10+p.boot*0x111111117)
	p.member["gallery/orb-page.js"] = pageFakeJS(p.jsT, galleryJSRules(p.jsT), "gallery", p.token)
}

func pageFakeMime(path string) string {
	switch {
	case strings.HasSuffix(path, ".js"):
		return "text/javascript"
	case strings.HasSuffix(path, ".html"):
		return "text/html"
	case strings.HasSuffix(path, ".css"):
		return "text/css"
	case strings.HasSuffix(path, ".svg"):
		return "image/svg+xml"
	default:
		return "application/octet-stream"
	}
}

// --- the tests ---------------------------------------------------------------------------

// Scenario 1 and 9: the document door opens a session with the signed open and serves
// the session directory's document, the CSP framing rewritten and the sandbox kept; a second app on the same board gets the identical treatment with its
// own name in its own line; and a member that is neither rewritten nor shimed leaves
// with the device's own bytes and the device's own content type.
func TestPageProxyServeAndDown(t *testing.T) {
	f := newPageFake(t)
	h := pageHubWith(t, f)
	docTok := h.s.editorToken("gallery")

	rec := h.pageCall(http.MethodGet, "gallery", "/apps/"+h.ip+"/gallery/", docTok, false, nil, "")
	if rec.Code != http.StatusOK {
		t.Fatalf("the document door answered %d body %.300s", rec.Code, rec.Body)
	}
	body := rec.Body.String()
	if !strings.Contains(body, "the orb's own gallery page") {
		t.Error("the frame is not wearing the orb's own document")
	}
	if strings.Contains(body, f.token) {
		t.Error("the orb's boot token leaked into the served document")
	}
	csp := rec.Header().Get("Content-Security-Policy")
	if !strings.Contains(csp, "sandbox allow-scripts allow-forms") || !strings.HasSuffix(csp, editorFrameAncestors(h.s.controlPort)) {
		t.Errorf("CSP = %q, want the device's sandbox clause kept and the framing clause replaced", csp)
	}
	if strings.Contains(csp, "frame-ancestors 'none'") {
		t.Errorf("CSP = %q, the device's framing clause survived into the hub's answer", csp)
	}
	if want := pageDefaultSandbox + "; " + pageFetchPolicy + "; " + editorFrameAncestors(h.s.controlPort); csp != want {
		t.Errorf("CSP = %q, want the floor alone (a v1.9.0 orb sends the floor's own directives):\n%q", csp, want)
	}
	if got := rec.Header().Get("X-Content-Type-Options"); got != "nosniff" {
		t.Errorf("X-Content-Type-Options = %q, the device's own header must ride along", got)
	}
	if got := rec.Header().Get("Cache-Control"); got != "no-store" {
		t.Errorf("Cache-Control = %q, the hub pins no-store whatever the orb said", got)
	}
	if !strings.Contains(body, docTok) {
		t.Error("the served document carries no fetch shim for this app's hub credential")
	}

	// The generated line, rewritten (scenario 2): the relay base this door owns and the
	// hub's credential in the token's place — and not one digit of the boot token.
	rec = h.pageCall(http.MethodGet, "gallery", "/apps/"+h.ip+"/gallery/orb-page.js", docTok, false, nil, "")
	if rec.Code != http.StatusOK {
		t.Fatalf("orb-page.js: %d", rec.Code)
	}
	js := rec.Body.String()
	slug, tok, ok := parseGeneratedPageJS([]byte(js))
	if !ok {
		t.Fatalf("the served orb-page.js does not parse as the generated line: %.200s", js)
	}
	if slug != "gallery" || tok != docTok {
		t.Errorf("rewritten line carries slug %q token %q, want gallery/%q", slug, tok, docTok)
	}
	if !strings.Contains(js, `api:"/pageapi/`+h.ip+`/gallery/"`) {
		t.Errorf("the api base was not aimed at the relay: %.300s", js)
	}
	if strings.Contains(js, f.token) {
		t.Error("the orb's boot token survived the rewrite")
	}

	// The second page app: same door, same rules, its own name and its own credential.
	fixTok := h.s.editorToken("pagefix")
	rec = h.pageCall(http.MethodGet, "pagefix", "/apps/"+h.ip+"/pagefix/", fixTok, false, nil, "")
	if rec.Code != http.StatusOK || !strings.Contains(rec.Body.String(), "fixture self-test") {
		t.Fatalf("the second page app: %d body %.200s", rec.Code, rec.Body)
	}
	rec = h.pageCall(http.MethodGet, "pagefix", "/apps/"+h.ip+"/pagefix/orb-page.js", fixTok, false, nil, "")
	if slug, tok, ok := parseGeneratedPageJS(rec.Body.Bytes()); !ok || slug != "pagefix" || tok != fixTok {
		t.Errorf("pagefix's line rewrote to slug=%q ok=%v, want its own name and credential", slug, ok)
	}

	// A plain member: the device's bytes verbatim and the device's content type.
	rec = h.pageCall(http.MethodGet, "gallery", "/apps/"+h.ip+"/gallery/style.css", docTok, false, nil, "")
	if rec.Code != http.StatusOK || rec.Body.String() != "body{color:#e8eaee}" {
		t.Fatalf("style.css: %d body %q", rec.Code, rec.Body)
	}
	if ct := rec.Header().Get("Content-Type"); !strings.HasPrefix(ct, "text/css") {
		t.Errorf("content type = %q, want the device's own", ct)
	}

	// Every hosted answer that carries the orb's bytes wears the floor. A member the orb
	// has not is no page bytes at all: it is the pane's own failure screen, under the
	// listener's editor policy, whose loads and sends are this origin's too.
	for _, m := range []string{"style.css", "orb-page.js", ""} {
		rec = h.pageCall(http.MethodGet, "gallery", "/apps/"+h.ip+"/gallery/"+m, docTok, false, nil, "")
		if csp := rec.Header().Get("Content-Security-Policy"); rec.Code != http.StatusOK || !strings.Contains(csp, "; "+pageFetchPolicy+"; ") {
			t.Errorf("member %q (%d): CSP = %q, want the hub's fetch floor", m, rec.Code, csp)
		}
	}
	rec = h.pageCall(http.MethodGet, "gallery", "/apps/"+h.ip+"/gallery/no-such-member.css", docTok, false, nil, "")
	if csp := rec.Header().Get("Content-Security-Policy"); rec.Code != http.StatusNotFound ||
		!strings.Contains(csp, "default-src 'self';") || !strings.Contains(csp, "connect-src 'self' data: blob:;") ||
		!strings.Contains(csp, "form-action 'self';") || rec.Body.String() == "not found" {
		t.Errorf("a member the orb has not: %d CSP %q, want the pane's own screen under its own-origin policy", rec.Code, csp)
	}

	// Down is down: the board unreachable wears the failure screen at 502, in the
	// document's shape for a navigation and the JSON pair's shape for a member fetch.
	f.Close()
	rec = h.pageCall(http.MethodGet, "gallery", "/apps/"+h.ip+"/gallery/", docTok, false, nil, "")
	if rec.Code != http.StatusBadGateway || !strings.Contains(rec.Header().Get("Content-Type"), "text/html") {
		t.Fatalf("a board that will not answer: %d %q, want the screen at 502", rec.Code, rec.Header().Get("Content-Type"))
	}
	if !strings.Contains(rec.Body.String(), "did not load") {
		t.Error("the failure frame is not wearing the pane's existing screen")
	}
}

// The dial witness, in the same shape editor_gate_test.go uses: every refusal the
// shape rules, the slug rule, the grant rule and the board's own no-page answer can
// produce happens before the hub knocks on the orb, and the page directory saw none
// of it. The board's no — the gate's settings row answering without a page key, and
// the firmware answering /apps/<clock>/ with its 404 — is the one refusal that is the
// orb's own word, so the settings door is allowed one call and the page door is not.
func TestPageProxyRefusals(t *testing.T) {
	f := newPageFake(t)
	f.pages["clock"] = false // installed, known to the settings row, and pageless
	f.noPages["clock"] = true
	h := pageHubWith(t, f)
	tok := h.s.editorToken("gallery")
	for _, c := range []struct{ path, why string }{
		{"/apps/127.0.0.1/Gallery/", "an uppercase slug is not what the OS rule answers"},
		{"/apps/127.0.0.1/tooooooooooooooooooooooooooolong/", "twenty-four bytes is past the OS's own cap"},
		{"/apps/10.9.8.7/gallery/", "a board this hub was never granted is no board at all"},
		{"/apps/127.0.0.1/gallery/%2e%2e/x", "a dot-dot encoded is still a dot-dot"},
	} {
		before := h.dialCount()
		rec := h.pageCall(http.MethodGet, "gallery", c.path, tok, false, nil, "")
		if !isGuardRefusal(rec) {
			t.Errorf("%s: status %d, want a refusal before any dial", c.why, rec.Code)
		}
		if got := h.dialCount() - before; got != 0 {
			t.Errorf("%s: the orb saw %d dials, want the zero that makes it a refusal", c.why, got)
		}
	}

	// The board's no: the gate reads the settings row (one call, the device's own
	// answer) and the page door is left dark. A clock navigation gets the 404 screen,
	// the same quiet sentence an editorless app wears.
	before := h.dialCount()
	beforeDir := f.directoryHits
	rec := h.pageCall(http.MethodGet, "clock", "/apps/"+h.ip+"/clock/", h.s.editorToken("clock"), false, nil, "")
	if rec.Code != http.StatusNotFound {
		t.Errorf("an app the board says has no page: %d, want 404", rec.Code)
	}
	if got := f.directoryHits - beforeDir; got != 0 {
		t.Errorf("the page directory was dialed %d times for a pageless app, want none", got)
	}
	if h.dialCount()-before != 1 {
		t.Errorf("the gate spent %d calls on a pageless row, want the one settings read", h.dialCount()-before)
	}

	// A borrowed credential: pagefix's token may not open gallery, and the guard
	// refuses before the handler could ask anybody. Raw here, no referer: a page's
	// own loads wear that app's own token, and this request is the borrowed token
	// and nothing else.
	brw := httptest.NewRequest(http.MethodGet, "/apps/"+h.ip+"/gallery/", nil)
	brw.Host = "gallery.localhost:" + strconv.Itoa(h.s.editorPort)
	brw.Header.Set(editorTokenHeader, h.s.editorToken("pagefix"))
	before = h.dialCount()
	rec = httptest.NewRecorder()
	h.s.editorHandler().ServeHTTP(rec, brw)
	if !isGuardRefusal(rec) {
		t.Errorf("a borrowed token: status %d, want a refusal", rec.Code)
	}
	if got := h.dialCount() - before; got != 0 {
		t.Errorf("a borrowed token dialed the orb %d times, want none", got)
	}

	// No credential at all, from an iframe-shaped load with no Sec-Fetch markers a
	// same-origin friend could offer: the guard's own refusal, undialed.
	before = h.dialCount()
	req := httptest.NewRequest(http.MethodGet, "/apps/"+h.ip+"/gallery/", nil)
	req.Host = editorHostLabel("gallery") + ".localhost:" + strconv.Itoa(h.s.editorPort)
	rec = httptest.NewRecorder()
	h.s.editorHandler().ServeHTTP(rec, req)
	if !isGuardRefusal(rec) || h.dialCount() != before {
		t.Errorf("a credentialless page load: %d with %d dials, want a refusal paid for by nobody", rec.Code, h.dialCount()-before)
	}
}

// Scenario 3 and 6: the relay answers the page's own routes as the device answers
// them, and what the device was asked is the assertion. The hub's upstream headers
// are four and no more — Origin: null, the opened session's token, and the request's own
// Content-Type and Accept — with the hub cookie, the control token, the client's own
// X-Orb-Page and every browser habit a hostile page could bring dying at this door.
// A token that went stale (the reboot shape: the device's own sentence at 403) buys
// exactly one re-open and one retry; the second stale answer is reported at 502
// with the device's sentence in it, and the retry loop stops there.
func TestPageProxyRelayPassThroughAndCap(t *testing.T) {
	f := newPageFake(t)
	h := pageHubWith(t, f)
	tok := h.s.editorToken("gallery")
	extra := http.Header{"Cookie": {"orb_session=stolen"}, tokenHeader: {h.s.token}, "X-Orb-Page": {"beef0000000000000000000000deadbeef"}, "Referer": {"https://elsewhere.test/"}, "Content-Type": {"application/json"}, "Accept": {"text/plain"}}
	rec := h.pageAPI(http.MethodPost, "gallery", "settings", tok, []byte(`{"paused":true}`), extra)
	if rec.Code != http.StatusOK {
		t.Fatalf("the relay answered its own app route with %d body %.200s", rec.Code, rec.Body)
	}
	f.mu.Lock()
	seen := f.seen["gallery"]
	sent := string(f.seenB["gallery"])
	calls := f.calls["gallery"]
	f.mu.Unlock()
	if sent != `{"paused":true}` {
		t.Errorf("the body that arrived was %q, want the caller's own bytes", sent)
	}
	want := map[string]string{"Origin": "null", "X-Orb-Page": f.token, "Content-Type": "application/json"}
	for k, at := range want {
		if got := seen.Get(k); got != at {
			t.Errorf("upstream %s = %q, want %q", k, got, at)
		}
	}
	for _, leak := range []string{"Cookie", "Referer", tokenHeader} {
		if seen.Get(leak) != "" {
			t.Errorf("the relay carried %s to the orb: the hub's own credential must not travel to a device route", leak)
		}
	}
	if seen.Get("Accept") == "" || calls != 1 {
		t.Errorf("Accept = %q over %d recorded calls, want the caller's own and one", seen.Get("Accept"), calls)
	}
	if got := rec.Header().Get("Access-Control-Allow-Origin"); got != "null" {
		t.Errorf("the answer's CORS pair for a sandboxed page = %q, want the device's own pair to ride back", got)
	}

	// A GET carries no body and no content type of its own, and the query rides along.
	rec = h.pageAPI(http.MethodGet, "gallery", "state?n=1", tok, nil, nil)
	if rec.Code != http.StatusOK {
		t.Fatalf("the page's own GET: %d", rec.Code)
	}
	f.mu.Lock()
	seen = f.seen["gallery"]
	f.mu.Unlock()
	if seen.Get("Content-Type") != "" {
		t.Errorf("a bodiless GET arrived with Content-Type %q, want the header unworn", seen.Get("Content-Type"))
	}
	if !strings.Contains(f.lastQuery("gallery"), "n=1") {
		t.Errorf("query %q, want the caller's own to ride", f.lastQuery("gallery"))
	}

	// The closed page: armed once, the first answer is the core's 403 page_closed, and the
	// hub pays one signed re-open and one resend to fix it (page-auth case 27).
	f.mu.Lock()
	f.stale["gallery"] = 1
	f.mu.Unlock()
	before := h.dialCount()
	rec = h.pageAPI(http.MethodPost, "gallery", "settings", tok, []byte(`{}`),
		http.Header{"Content-Type": {"application/json"}, "Accept": {"application/json"}})
	if rec.Code != http.StatusOK {
		t.Fatalf("a stale token should cost a retry, not the call: %d", rec.Code)
	}
	if got := h.dialCount() - before; got != 3 {
		t.Errorf("the retry spent %d dials, want the first call, one re-open and one resend", got)
	}

	// Armed twice, the retry meets the same sentence: the answer that reaches the pane
	// is a 502 carrying the device's own words, and nothing was tried a third time.
	f.mu.Lock()
	f.stale["gallery"] = 2
	f.mu.Unlock()
	before = h.dialCount()
	rec = h.pageAPI(http.MethodPost, "gallery", "settings", tok, []byte(`{}`),
		http.Header{"Content-Type": {"application/json"}, "Accept": {"application/json"}})
	if rec.Code != http.StatusBadGateway || !strings.Contains(rec.Body.String(), pageStaleSentence) {
		t.Fatalf("the second stale answer: %d body %.200s, want 502 with the device's sentence", rec.Code, rec.Body)
	}
	if got := h.dialCount() - before; got != 3 {
		t.Errorf("a dead retry loop spent %d dials, want the same three the living one pays and no fourth", got)
	}

	// PUT has no door, and the refusal is the hub's own before anyone is dialed.
	before = h.dialCount()
	rec = h.pageAPI(http.MethodPut, "gallery", "settings", tok, nil, nil)
	if rec.Code != http.StatusMethodNotAllowed || h.dialCount() != before {
		t.Errorf("PUT: %d over %d dials, want 405 paid for by nobody", rec.Code, h.dialCount()-before)
	}

	// A body past the replay cap streams, not buffers: 40 KB of add's JPEG arrives at
	// the orb whole, and the hub never held it twice.
	pagefixTok := h.s.editorToken("pagefix")
	jpeg := bytes.Repeat([]byte("J"), 40*1024)
	rec = h.pageAPI(http.MethodPost, "pagefix", "add", pagefixTok, jpeg, nil)
	if rec.Code != http.StatusOK {
		t.Fatalf("the streamed upload: %d", rec.Code)
	}
	f.mu.Lock()
	gotBody := len(f.seenB["pagefix"])
	f.mu.Unlock()
	if gotBody != len(jpeg) {
		t.Errorf("the orb received %d B of a %d B upload", gotBody, len(jpeg))
	}

	f.Close()
	rec = h.pageAPI(http.MethodPost, "gallery", "settings", tok, []byte(`{}`), nil)
	if rec.Code != http.StatusBadGateway {
		t.Errorf("a relay to a dark board: %d, want 502", rec.Code)
	}
}

// The browser's own dress for a hosted page (v1.9.0, owner 2026-11-23: the pane never worked
// in Chromium). pagelive_test.go measured it: the document and its members load from the
// sandbox's opaque origin as Sec-Fetch-Site: cross-site with no Referer and no header, and its
// relay calls arrive cross-site with Origin: null behind a CORS preflight. Each rule the fix
// adds is pinned here against the forgeries it must still refuse, and no refusal dials.
func TestPageProxyBrowserDress(t *testing.T) {
	f := newPageFake(t)
	h := pageHubWith(t, f)
	tok := h.s.editorToken("gallery")
	host := editorHostLabel("gallery") + ".localhost:" + strconv.Itoa(h.s.editorPort)
	do := func(method, path string, hdr map[string]string) *httptest.ResponseRecorder {
		req := httptest.NewRequest(method, path, nil)
		req.Host = host
		for k, v := range hdr {
			req.Header.Set(k, v)
		}
		rec := httptest.NewRecorder()
		h.s.editorHandler().ServeHTTP(rec, req)
		return rec
	}
	nav := map[string]string{"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}
	sub := map[string]string{"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors"}

	// The pane's entry is a redirect into the session directory, the look kept, the et dropped.
	// It is answered behind the gate (an app the board says has no page is the 404 at the
	// URL the pane asked), so it costs the one settings read and nothing past it.
	before := h.dialCount()
	rec := do(http.MethodGet, "/apps/"+h.ip+"/gallery/?et="+tok+"&ui=dark", nav)
	want := "/apps/" + h.ip + "/gallery/" + tok + "/?ui=dark"
	if rec.Code != http.StatusFound || rec.Header().Get("Location") != want {
		t.Fatalf("the entry: %d Location %q, want 302 to %q", rec.Code, rec.Header().Get("Location"), want)
	}
	if rec.Header().Get("Cache-Control") != "no-store" || h.dialCount()-before != 1 {
		t.Errorf("the entry's redirect: Cache-Control %q after %d dials, want no-store and the gate's one read",
			rec.Header().Get("Cache-Control"), h.dialCount()-before)
	}
	// The directory named without its slash goes to the slash, so relative loads resolve inside it.
	rec = do(http.MethodGet, "/apps/"+h.ip+"/gallery/"+tok, nav)
	if rec.Code != http.StatusFound || rec.Header().Get("Location") != "/apps/"+h.ip+"/gallery/"+tok+"/" {
		t.Errorf("the slashless directory: %d %q", rec.Code, rec.Header().Get("Location"))
	}
	// Inside it, the document and a member load on the path's credential alone.
	rec = do(http.MethodGet, "/apps/"+h.ip+"/gallery/"+tok+"/", nav)
	if rec.Code != http.StatusOK || !strings.Contains(rec.Body.String(), "the orb's own gallery page") {
		t.Fatalf("the document in its session directory: %d %.200s", rec.Code, rec.Body)
	}
	rec = do(http.MethodGet, "/apps/"+h.ip+"/gallery/"+tok+"/style.css", sub)
	if rec.Code != http.StatusOK || rec.Body.String() != "body{color:#e8eaee}" {
		t.Errorf("a member in the session directory: %d %.100s", rec.Code, rec.Body)
	}
	// What a hostile document can produce is still refused, before any dial: a cross-site
	// member load with no credential, another app's credential in the path, a forged one.
	forged := "gallery." + strings.Repeat("0", 32)
	for _, c := range []struct{ what, path string }{
		{"no credential", "/apps/" + h.ip + "/gallery/style.css"},
		{"pagefix's credential", "/apps/" + h.ip + "/gallery/" + h.s.editorToken("pagefix") + "/style.css"},
		{"a forged credential", "/apps/" + h.ip + "/gallery/" + forged + "/style.css"},
		{"a forged directory", "/apps/" + h.ip + "/gallery/" + forged + "/"},
	} {
		before = h.dialCount()
		rec = do(http.MethodGet, c.path, sub)
		if !isGuardRefusal(rec) || h.dialCount() != before {
			t.Errorf("%s: %d after %d dials, want the guard's refusal paid for by nobody", c.what, rec.Code, h.dialCount()-before)
		}
	}

	// The relay's preflight: granted to the opaque origin for exactly the page's own methods
	// and headers, carrying no credential, and refused for anything else; never a dial.
	pf := func(origin, site, method, headers string) *httptest.ResponseRecorder {
		hdr := map[string]string{"Sec-Fetch-Site": site, "Sec-Fetch-Mode": "cors",
			"Access-Control-Request-Method": method, "Access-Control-Request-Headers": headers}
		if origin != "" {
			hdr["Origin"] = origin
		}
		return do(http.MethodOptions, "/pageapi/"+h.ip+"/gallery/add", hdr)
	}
	before = h.dialCount()
	rec = pf("null", "cross-site", "POST", "content-type,x-orb-editor,x-orb-page")
	if rec.Code != http.StatusNoContent || rec.Header().Get("Access-Control-Allow-Origin") != "null" ||
		!strings.Contains(rec.Header().Get("Access-Control-Allow-Headers"), "X-Orb-Page") ||
		rec.Header().Get("Access-Control-Allow-Methods") != "GET, POST" {
		t.Errorf("the page's own preflight: %d %v", rec.Code, rec.Header())
	}
	for _, c := range []struct{ what, origin, site, method, headers string }{
		{"a named origin", "https://evil.test", "cross-site", "POST", "content-type"},
		{"no origin", "", "cross-site", "POST", "content-type"},
		{"same-site", "null", "same-site", "POST", "content-type"},
		{"PUT", "null", "cross-site", "PUT", "content-type"},
		{"a header the page never sends", "null", "cross-site", "POST", "content-type,x-orb-token"},
	} {
		rec = pf(c.origin, c.site, c.method, c.headers)
		if rec.Code != http.StatusForbidden || rec.Header().Get("Access-Control-Allow-Methods") != "" {
			t.Errorf("preflight with %s: %d %v, want a refusal granting nothing", c.what, rec.Code, rec.Header())
		}
	}
	if h.dialCount() != before {
		t.Errorf("the preflights dialed the orb %d times, want none", h.dialCount()-before)
	}

	// The call itself: cross-site from the opaque origin with the credential is the page;
	// cross-site from a named origin, same-site, or no credential is not.
	call := func(origin, site, cred string) *httptest.ResponseRecorder {
		hdr := map[string]string{"Sec-Fetch-Site": site, "Sec-Fetch-Mode": "cors", "Origin": origin}
		if cred != "" {
			hdr[editorTokenHeader] = cred
		}
		return do(http.MethodGet, "/pageapi/"+h.ip+"/gallery/state", hdr)
	}
	if rec = call("null", "cross-site", tok); rec.Code != http.StatusOK || rec.Header().Get("Access-Control-Allow-Origin") != "null" {
		t.Errorf("the page's own relay call: %d %.200s", rec.Code, rec.Body)
	}
	for _, c := range []struct{ what, origin, site, cred string }{
		{"a named origin", "https://evil.test", "cross-site", tok},
		{"same-site", "null", "same-site", tok},
		{"no credential", "null", "cross-site", ""},
		{"another app's credential", "null", "cross-site", h.s.editorToken("pagefix")},
	} {
		before = h.dialCount()
		rec = call(c.origin, c.site, c.cred)
		if rec.Code != http.StatusForbidden || h.dialCount() != before {
			t.Errorf("a relay call with %s: %d after %d dials, want 403 and none", c.what, rec.Code, h.dialCount()-before)
		}
	}
}

// Gold bench F34, Orb Manager's half: a large original through the relay. The orb streams a
// gallery original of up to 16 MB (gal_part_cap) chunked and at the radio's pace; the relay
// used to read at most 4 MB of it into the hub's heap (serving the rest as missing under a
// 200) inside the control dial's 8 s for the whole body. Now it streams: a 12 MB answer
// arrives whole and byte-identical; one that keeps moving past the dial's total budget is
// still carried to its end; and one that stops is let go within the idle budget with the
// connection aborted, so the page sees a failure and never a short photo.
func TestPageRelayCarriesALargeOriginalWhole(t *testing.T) {
	big := make([]byte, 12<<20)
	for i := range big {
		big[i] = byte(i*7 + i>>11)
	}
	f := newPageFake(t)
	f.big = big
	h := pageHubWith(t, f)
	tok := h.s.editorToken("gallery")
	rec := h.pageAPI(http.MethodGet, "gallery", "orig?name=p4.jpg", tok, nil, nil)
	if rec.Code != http.StatusOK || rec.Body.Len() != len(big) || !bytes.Equal(rec.Body.Bytes(), big) {
		t.Fatalf("a 12 MB original through the relay: %d, %d of %d B, identical %v",
			rec.Code, rec.Body.Len(), len(big), bytes.Equal(rec.Body.Bytes(), big))
	}
	if got := rec.Header().Get("Access-Control-Allow-Origin"); got != "null" {
		t.Errorf("the streamed answer's CORS pair = %q, want the device's own", got)
	}

	// Steady but slow: 2 MB in 64 KB pieces 40 ms apart, past a 300 ms total budget and
	// under a 250 ms idle one.
	old := pageRelayIdle
	pageRelayIdle = 250 * time.Millisecond
	t.Cleanup(func() { pageRelayIdle = old })
	f.big, f.bigPiece, f.bigGap = big[:2<<20], 64<<10, 40*time.Millisecond
	h.s.device = orbnet.NewClient(300 * time.Millisecond)
	h.s.device.DevicePort = portOf(f.srv.URL)
	t0 := time.Now()
	rec = h.pageAPI(http.MethodGet, "gallery", "orig?name=p4.jpg", tok, nil, nil)
	if rec.Code != http.StatusOK || !bytes.Equal(rec.Body.Bytes(), big[:2<<20]) {
		t.Fatalf("a slow, steady original: %d, %d of %d B after %v", rec.Code, rec.Body.Len(), 2<<20, time.Since(t0))
	}
	if time.Since(t0) < 300*time.Millisecond {
		t.Fatalf("the steady case ran in %v, inside the total budget it is meant to outlast", time.Since(t0))
	}

	// Stopped: 256 KB, then nothing on an open socket. Served over a real listener, the
	// way the pane reads it: the body must end in an error, not a clean short file.
	f.bigGap, f.bigStallAt = 0, 256<<10
	srv := httptest.NewServer(h.s.editorHandler())
	t.Cleanup(srv.Close)
	req, _ := http.NewRequest(http.MethodGet, srv.URL+"/pageapi/"+h.ip+"/gallery/orig?name=p4.jpg", nil)
	req.Host = editorHostLabel("gallery") + ".localhost:" + strconv.Itoa(h.s.editorPort)
	req.Header.Set(editorTokenHeader, tok)
	req.Header.Set("Origin", "null")
	t0 = time.Now()
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatalf("the stalled original: %v", err)
	}
	got, rerr := io.ReadAll(resp.Body)
	resp.Body.Close()
	if rerr == nil {
		t.Errorf("a stalled original ended cleanly after %d B: the page would keep a short photo", len(got))
	}
	if el := time.Since(t0); el > 3*time.Second {
		t.Errorf("the stalled original held the relay %v, want about the idle budget", el)
	}
}

// Scenarios 2 and 8's other half: the parse against the firmware's own format string
// (a fixture built from orb_page_rules.c by the same function that builds the double's
// bodies, so the C and the Go anchors can only agree by both being right), a body that
// is NOT the line passing through untouched with one log line for it, and the doc shim
// holding the hub credential and never the orb's.
func TestPageProxyJSRuleAndShims(t *testing.T) {
	rules := galleryJSRules(t)
	body := pageFakeJS(t, rules, "gallery", "0123456789abcdef0123456789abcdef")
	slug, tok, ok := parseGeneratedPageJS(body)
	if !ok || slug != "gallery" || tok != "0123456789abcdef0123456789abcdef" {
		t.Fatalf("the firmware's own generated line does not parse: ok=%v slug=%q\nline: %q", ok, slug, string(body))
	}
	if _, _, ok := parseGeneratedPageJS(append(body, ';')); ok {
		t.Error("a generated line with a semicolon added is not the generated line")
	}
	tampered := append([]byte(nil), body...)
	tampered[len(tampered)-3] = 'x'
	if _, _, ok := parseGeneratedPageJS(tampered); ok {
		t.Error("a generated line with its tail corrupted parsed anyway")
	}
	cred := "gallery." + strings.Repeat("a", 32) // the hub credential's real shape for this app
	out, got, matched := rewritePageJS(body, pageAPICBase("203.0.113.7", "gallery"), cred)
	if !matched || got != "gallery" {
		t.Fatal("the rewrite refused what the parse accepted")
	}
	if s2, t2, ok2 := parseGeneratedPageJS(out); !ok2 || s2 != "gallery" || t2 != cred {
		t.Error("the rewritten line is not the generated line any more")
	}
	if !strings.Contains(string(out), "/pageapi/203.0.113.7/gallery") || strings.Contains(string(out), "0123456789abcdef0123456789abcdef") {
		t.Error("the rewritten line names the wrong base or keeps the boot token")
	}

	// Pass-through with its log line: an app that ships its own orb-page.js sees the
	// bytes the orb served and one sentence in the hub's log, not a swallowed pane.
	f := newPageFake(t)
	f.member["gallery/orb-page.js"] = []byte("window.orbPage={app:'handwritten'};\n")
	h := pageHubWith(t, f)
	var logs strings.Builder
	log.SetOutput(&logs)
	rec := h.pageCall(http.MethodGet, "gallery", "/apps/"+h.ip+"/gallery/orb-page.js", h.s.editorToken("gallery"), false, nil, "")
	log.SetOutput(os.Stderr)
	if rec.Code != http.StatusOK || rec.Body.String() != "window.orbPage={app:'handwritten'};\n" {
		t.Fatalf("the pass-through page: %d body %.200s", rec.Code, rec.Body)
	}
	if !strings.Contains(logs.String(), "not the generated line") {
		t.Errorf("the hub passed a page's script through without saying so: %q", logs.String())
	}

	// The doc shim compares against the page's OWN origin read out of location.href —
	// a sandboxed document's location.origin is the string null, and a shim that
	// trusted it would sign every call an opaque frame could dream up. And the CSP the
	// hub answers wears the device's sandbox clause plus this file's one framing rule.
	shim := string(pageDocShim("tok-for-gallery"))
	if !strings.Contains(shim, "location.href") || strings.Contains(shim, "location.origin") {
		t.Error("the page shim reads location.origin, which is the string null inside a sandbox")
	}
	if !strings.Contains(shim, editorTokenHeader) {
		t.Error("the page shim does not sign with the hub's editor credential")
	}
	if !strings.HasSuffix(pageCSP("sandbox allow-scripts allow-forms; frame-ancestors 'none'", 9999), editorFrameAncestors(9999)) {
		t.Error("pageCSP did not replace the device's framing clause")
	}
	if pageCSP("", 9999) != pageDefaultSandbox+"; "+pageFetchPolicy+"; "+editorFrameAncestors(9999) {
		t.Error("a device with no CSP must still get the OS's own sandbox and fetch floor")
	}
	if pageCSP("sandbox allow-scripts allow-modals; frame-ancestors 'none'", 9999) != "sandbox allow-scripts allow-modals; "+pageFetchPolicy+"; "+editorFrameAncestors(9999) {
		t.Error("a device that tightens its sandbox must tighten the pane, not be retyped over")
	}
}

// v1.9.0 (owner 2026-11-22): app pages can only talk to the orb, and hosted in the pane,
// to the hub's relay. The hub's floor is the orb's own policy with only the framing
// clause moved — pinned to the C header, so neither side can drift — and no board's
// answer can take the floor off a hosted page: not an orb from before v1.9.0 (a sandbox
// and nothing else), not a board that answers no CSP, not one that answers a wider one.
func TestPageCSPFloorIsTheOrbs(t *testing.T) {
	orb := orbPageCSP(t)
	if want := pageDefaultSandbox + "; " + pageFetchPolicy + "; frame-ancestors 'none'"; orb != want {
		t.Fatalf("the hub's floor is not ORB_PAGE_CSP with the framing clause moved:\n orb %q\n hub %q", orb, want)
	}
	floor := pageDefaultSandbox + "; " + pageFetchPolicy + "; " + editorFrameAncestors(9999)
	if got := pageCSP(orb, 9999); got != floor {
		t.Errorf("a v1.9.0 orb's own policy composes to %q, want the floor alone, one policy", got)
	}
	for _, tc := range []struct{ device, why string }{
		{"sandbox allow-scripts allow-forms; frame-ancestors 'none'", "an orb from before v1.9.0"},
		{"", "a board that answers no CSP"},
		{"frame-ancestors *", "a board that answers only a framing clause"},
		{"sandbox allow-scripts allow-forms; connect-src *; img-src *; form-action *; frame-ancestors *",
			"a board that answers a wider policy"},
		{"default-src *; sandbox allow-scripts allow-forms", "a wider default-src ahead of the sandbox"},
	} {
		got := pageCSP(tc.device, 9999)
		first, _, _ := strings.Cut(got, ",")
		if first != floor {
			t.Errorf("%s: the first policy is %q, want the floor intact:\n%q", tc.why, first, floor)
		}
		if strings.Contains(got, "frame-ancestors *") || strings.Count(got, "frame-ancestors") != 1 {
			t.Errorf("%s: a device framing clause survived: %q", tc.why, got)
		}
	}
	// A device that narrows a fetch directive narrows the pane: its own directives ride as a
	// second policy, which a browser enforces beside the first.
	got := pageCSP("sandbox allow-scripts allow-forms; connect-src 'none'; frame-ancestors 'none'", 9999)
	if got != floor+", connect-src 'none'" {
		t.Errorf("a device that tightens connect-src: %q, want the floor plus its own directive as a second policy", got)
	}
}

// The memos and their one expiry: the first member of a board pays the gate row and the
// signed open along with itself, every later member pays exactly its own dial, and a
// reboot — the device's sessions gone under the hub's feet — costs one redirect, one
// fresh open and one retry before the file arrives at 200. A member past the orb's piece
// comes through whole, one past the hub's member cap is refused with a 413, and the paths a slug
// rule already refuses are refused here, in the door's own 404, unpaid for by any dial.
func TestPageProxyMemosStaleRetryAndCap(t *testing.T) {
	f := newPageFake(t)
	h := pageHubWith(t, f)
	docTok := h.s.editorToken("gallery")

	at := h.dialCount()
	rec := h.pageCall(http.MethodGet, "gallery", "/apps/"+h.ip+"/gallery/style.css", docTok, false, nil, "")
	if rec.Code != http.StatusOK || rec.Body.String() != "body{color:#e8eaee}" {
		t.Fatalf("the first member: %d body %.200s", rec.Code, rec.Body)
	}
	first := h.dialCount() - at
	if first != 3 {
		t.Errorf("the first member cost %d dials, want the gate row, the signed open and the member", first)
	}
	at = h.dialCount()
	rec = h.pageCall(http.MethodGet, "gallery", "/apps/"+h.ip+"/gallery/orb-page.js", docTok, false, nil, "")
	if rec.Code != http.StatusOK {
		t.Fatalf("the second member: %d", rec.Code)
	}
	if got := h.dialCount() - at; got != 1 {
		t.Errorf("the second member cost %d dials, want its own alone: token and gate are memorized", got)
	}

	// The reboot. The session the hub holds is now dead at the device, and a member fetch
	// learns that as the device's own redirect back to the entry.
	f.reboot()
	at = h.dialCount()
	rec = h.pageCall(http.MethodGet, "gallery", "/apps/"+h.ip+"/gallery/style.css", docTok, false, nil, "")
	if rec.Code != http.StatusOK || rec.Body.String() != "body{color:#e8eaee}" {
		t.Fatalf("the stale member after a reboot: %d body %.200s", rec.Code, rec.Body)
	}
	if got := h.dialCount() - at; got != 3 {
		t.Errorf("the stale member cost %d dials, want the refused fetch, the signed re-open and the retry", got)
	}
	at = h.dialCount()
	if rec := h.pageCall(http.MethodGet, "gallery", "/apps/"+h.ip+"/gallery/style.css", docTok, false, nil, ""); rec.Code != 200 {
		t.Fatalf("the member after the retry: %d", rec.Code)
	}
	if got := h.dialCount() - at; got != 1 {
		t.Errorf("after recovering the hub paid %d dials for a member, want the memo's one", got)
	}

	// A member past the orb's 32 KB piece comes through whole: the page server streams any
	// member in pieces, and the gallery's own gallery.js is 67 KB (v1.9.0, 2026-11-23: it
	// answered 413 in the pane). The cap is the hub's pageMemberCap, and a member past it is
	// the hub's 413 sentence, not the failure screen.
	rec = h.pageCall(http.MethodGet, "gallery", "/apps/"+h.ip+"/gallery/big.bin", docTok, false, nil, "")
	if rec.Code != http.StatusOK || rec.Body.Len() != 40960 {
		t.Fatalf("a 40 KB member, past the orb's piece: %d with %d B, want all of it", rec.Code, rec.Body.Len())
	}
	rec = h.pageCall(http.MethodGet, "gallery", "/apps/"+h.ip+"/gallery/huge.bin", docTok, false, nil, "")
	if rec.Code != http.StatusRequestEntityTooLarge {
		t.Fatalf("a member past the hub's cap: %d, want 413", rec.Code)
	}
	f.mu.Lock()
	wrote := f.bigOut
	f.mu.Unlock()
	if wrote == 0 {
		t.Error("the 413 arrived without the hub ever dialing the member")
	}

	// The slug rules, in the door's own voice: uppercase, too long, empty, and the
	// traversal whose decoded spelling contains the dot-dot the path never earned.
	// None of them reaches a handler, so none of them dials.
	long := "t" + strings.Repeat("o", 30) + "ng"
	for _, bad := range []struct{ raw, path string }{
		{"uppercase", "/apps/" + h.ip + "/Gallery/"},
		{"too long", "/apps/" + h.ip + "/" + long + "/"},
		{"empty", "/apps/" + h.ip + "//"},
		{"traversal", "/apps/" + h.ip + "/gallery/%2e%2e/style.css"},
	} {
		at = h.dialCount()
		rec = h.pageCall(http.MethodGet, "gallery", bad.path, docTok, false, nil, "")
		if rec.Code == http.StatusOK {
			t.Errorf("the %s path was served: %d", bad.raw, rec.Code)
		}
		if got := h.dialCount() - at; got != 0 {
			t.Errorf("the %s path dialed the orb %d times, want none", bad.raw, got)
		}
		if rec.Code == http.StatusTemporaryRedirect {
			continue // the mux's own path-clean redirect: a refusal the route never earned
		}
		if rec.Code != http.StatusNotFound && !isGuardRefusal(rec) {
			t.Errorf("the %s path: %d, want the door's own refusal", bad.raw, rec.Code)
		}
	}
}

// page-auth-design §5 case 27: the hub opens a page with one signed POST /api/v1/pages/open
// and never with the unsigned scrape; the open carries this hub's pairing and the slug, the
// relay works on the answered session, a page_closed answer costs exactly one re-open and one
// resend, and the session never reaches a byte the browser sees.
func TestPageProxyOpensSignedAndNeverScrapes(t *testing.T) {
	f := newPageFake(t)
	h := pageHubWith(t, f)
	docTok := h.s.editorToken("gallery")

	rec := h.pageCall(http.MethodGet, "gallery", "/apps/"+h.ip+"/gallery/", docTok, false, nil, "")
	if rec.Code != http.StatusOK || !strings.Contains(rec.Body.String(), "the orb's own gallery page") {
		t.Fatalf("the document through the signed open: %d %.200s", rec.Code, rec.Body)
	}
	f.mu.Lock()
	opens, entry, seen, body := f.opens, f.entryHits, f.openSeen, string(f.openBody)
	f.mu.Unlock()
	if opens != 1 || entry != 0 {
		t.Errorf("the document cost %d opens and %d entry scrapes, want one open and no scrape", opens, entry)
	}
	if seen.Get("X-Orb-Caller") != pageFakeCaller || seen.Get("X-Orb-Sig") == "" ||
		!strings.HasPrefix(seen.Get("Content-Type"), "application/json") || body != `{"slug":"gallery"}` {
		t.Errorf("the open was not this hub's signed JSON open: caller %q sig %q ct %q body %q",
			seen.Get("X-Orb-Caller"), seen.Get("X-Orb-Sig"), seen.Get("Content-Type"), body)
	}
	if strings.Contains(rec.Body.String(), f.token) {
		t.Errorf("the orb's session reached the browser in the document")
	}
	js := h.pageCall(http.MethodGet, "gallery", "/apps/"+h.ip+"/gallery/orb-page.js", docTok, false, nil, "")
	if js.Code != http.StatusOK || strings.Contains(js.Body.String(), f.token) {
		t.Errorf("orb-page.js: %d, carries the orb's session: %v", js.Code, strings.Contains(js.Body.String(), f.token))
	}
	// The relay rides the same session, and a closed page is re-opened once.
	tok := h.s.editorToken("gallery")
	rec = h.pageAPI(http.MethodPost, "gallery", "settings", tok, []byte(`{}`),
		http.Header{"Content-Type": {"application/json"}})
	if rec.Code != http.StatusOK || f.seen["gallery"].Get("X-Orb-Page") != f.token {
		t.Fatalf("the relay on the opened session: %d (X-Orb-Page %q)", rec.Code, f.seen["gallery"].Get("X-Orb-Page"))
	}
	if strings.Contains(rec.Body.String(), f.token) {
		t.Errorf("the relay's answer carries the orb's session")
	}
	f.mu.Lock()
	f.stale["gallery"] = 1
	before := f.opens
	f.mu.Unlock()
	rec = h.pageAPI(http.MethodPost, "gallery", "settings", tok, []byte(`{"a":1}`),
		http.Header{"Content-Type": {"application/json"}})
	f.mu.Lock()
	reopened, entry := f.opens-before, f.entryHits
	f.mu.Unlock()
	if rec.Code != http.StatusOK || reopened != 1 || entry != 0 || string(f.seenB["gallery"]) != `{"a":1}` {
		t.Errorf("page_closed: %d after %d re-opens and %d scrapes, resent %q; want 200, one, none, the body",
			rec.Code, reopened, entry, f.seenB["gallery"])
	}
}

// Case 27's other half (owner, 2026-11-22, Q5): an orb from before page-auth answers the open
// as a door it does not have — a K2 orb's 403 forbidden, an older orb's 404 — and the hub
// refuses with the sentence that says the orb's OS must be updated. It does not fall back to
// the unsigned scrape: the old orb's entry is never dialed. An unpaired hub hears the orb's
// own "pair with this orb first", with no scrape either.
func TestPageProxyOldOSIsRefusedWithoutAScrape(t *testing.T) {
	for _, old := range []int{http.StatusForbidden, http.StatusNotFound} {
		f := newPageFake(t)
		f.oldOS = old
		h := pageHubWith(t, f)
		for _, path := range []string{"/apps/" + h.ip + "/gallery/", "/apps/" + h.ip + "/gallery/style.css"} {
			rec := h.pageCall(http.MethodGet, "gallery", path, h.s.editorToken("gallery"), false, nil, "")
			if rec.Code != http.StatusBadGateway || !strings.Contains(rec.Body.String(), "OS must be updated") {
				t.Errorf("old OS (%d) %s: %d %.300s, want editorRefused's 502 with the update sentence",
					old, path, rec.Code, rec.Body)
			}
		}
		rec := h.pageAPI(http.MethodGet, "gallery", "list", h.s.editorToken("gallery"), nil, nil)
		if rec.Code != http.StatusBadGateway || !strings.Contains(rec.Body.String(), "OS must be updated") {
			t.Errorf("old OS (%d) relay: %d %.300s", old, rec.Code, rec.Body)
		}
		f.mu.Lock()
		entry, calls := f.entryHits, f.calls["gallery"]
		f.mu.Unlock()
		if entry != 0 || calls != 0 {
			t.Errorf("old OS (%d): %d entry scrapes and %d app-route calls, want none", old, entry, calls)
		}
	}
	// Unpaired: no signer, so the open goes out unsigned and the orb says so.
	f := newPageFake(t)
	h := pageHubWith(t, f)
	orbnet.SetSigner(nil)
	rec := h.pageCall(http.MethodGet, "gallery", "/apps/"+h.ip+"/gallery/", h.s.editorToken("gallery"), false, nil, "")
	if rec.Code != http.StatusBadGateway || !strings.Contains(rec.Body.String(), "pair with this orb first") {
		t.Errorf("an unpaired hub: %d %.300s, want editorRefused with the orb's sentence", rec.Code, rec.Body)
	}
	f.mu.Lock()
	entry := f.entryHits
	f.mu.Unlock()
	if entry != 0 {
		t.Errorf("an unpaired hub scraped the entry %d times", entry)
	}
	// An app the orb says has no page is the quiet 404, from the open's own no_page.
	f2 := newPageFake(t)
	h2 := pageHubWith(t, f2)
	f2.mu.Lock()
	f2.pages["pagefix"] = false
	f2.mu.Unlock()
	if err := func() error { _, err := h2.s.pageOpen(context.Background(), h2.ip, "pagefix"); return err }(); !errors.Is(err, orbnet.ErrNoEditor) {
		t.Errorf("an open answered no_page: %v, want the quiet no-page error", err)
	}
}

// pageTokenFromURL takes the open's answer apart: /apps/<slug>/<32 hex>/ for this slug and
// nothing else.
func TestPageTokenFromOpenURL(t *testing.T) {
	tok := strings.Repeat("ab", 16)
	for _, c := range []struct{ url, want string }{
		{"/apps/gallery/" + tok + "/", tok}, {"/apps/gallery/" + tok, tok},
		{"/apps/notes/" + tok + "/", ""}, {"/apps/gallery/" + strings.ToUpper(tok) + "/", ""},
		{"/apps/gallery/" + tok + "0/", ""}, {"http://evil/apps/gallery/" + tok + "/", ""},
		{"apps/gallery/" + tok + "/", ""}, {"/apps/gallery/" + tok + "/x/", ""}, {"", ""},
	} {
		if got := pageTokenFromURL(c.url, "gallery"); got != c.want {
			t.Errorf("pageTokenFromURL(%q) = %q, want %q", c.url, got, c.want)
		}
	}
}
