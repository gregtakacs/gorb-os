package main

// gal7-5 (ruling 27): the hub hosts an app's own page.
//
// The Themes pane has one surface per app: the editor, for the apps that ship one. Some
// apps ship no editor and still ship a page — a real one, served by the orb's own page
// server, with the routes the phone's copy calls — and for those the pane has had
// nothing to say. Ruling 27 names what the pane hosts in place of an editor for such an
// app: the orb's own page, the same bytes and the same routes, not a copy rebuilt in
// Go. Two refusals shape how: the OS answers a phone with frame-ancestors 'none'
// (orb_page_rules.h's CSP) and step 5 does not ask it to name an ancestor — the hub
// rewrites the framing rule on bytes the hub itself is serving; and /api/v1/apps/* stays
// refused on the control port (device_contract_test.go), because those routes answer an
// app's sandboxed page through its per-boot token and a relay of that prefix "could
// never pass their gate — and must not try". The door that exists instead is this file:
// a proxy of the page and of the page's own routes, on the app's editor origin, scoped
// by the credential that opens this app and nothing else.
//
// Two families, both on the editor listener behind editororigin.go's guard:
//
//	GET        /apps/<ip>/<slug>/<member…>   the orb's page, proxied
//	GET|POST   /pageapi/<ip>/<slug>/<rest>   the page's own routes, relayed
//
// The IP names the board — a path built from the slug alone names no orb to dial, the
// same lesson editor_url's /editor/<ip>/<slug>/ learned the hard way — and the guard has
// already proved the path's slug is the Host's app before anything below runs. No app is
// named in this file: an app is hostable when the board says so, through
// GET /api/v1/apps/settings?id=<slug> answering a non-empty "page" — the same answer the
// orb's settings page draws its Open button from.
//
// The orb's per-boot token never enters a byte sent to a browser. The hub follows the
// entry's 302 (orb_page.c's page_redirect), reads the token out of the URL the chain
// ended on, and keeps it in this process; the generated orb-page.js goes out with its
// API base pointed at this relay and its token hole replaced by the hub's per-app editor
// credential. A browser holds a credential that opens one app's relayed routes on one
// origin; the orb's token is what the hub presents upstream, so the device's gate sees
// exactly the pair it was designed for — Origin: null and a real token — whichever chair
// the page was opened from.

import (
	"bytes"
	"context"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

const (
	// pageMemberCap is how much of one member the proxy holds. The orb's page server
	// streams a member of any size in ORB_PAGE_PIECE pieces (orb_page.c's page_file), so
	// the piece is no bound on a file; the editor region a page lives in is
	// (ORBAPP_EDITOR_MAX, 2 MiB, deflated), and the hub reads members inflated — the
	// transport undoes the orb's gzip — so the cap leaves a page's text room to inflate.
	// Until v1.9.0 this was the 32 KB piece, and the gallery's own 67 KB gallery.js
	// answered 413 in the pane (pagelive's real-page run, 2026-11-23).
	pageMemberCap = 8 << 20

	// pageTokenTTL bounds the opened session's memo. The orb keeps a page session for 30
	// minutes idle (page-auth-design §3.2) and every relayed call refreshes it, so the memo
	// stays well below the idle expiry; staleness is really signalled by the device's own
	// page_closed answer, which forces a re-open regardless of this clock.
	pageTokenTTL = 5 * time.Minute

	// pageGateTTL bounds the "installed, and it has a page" check. Fresh enough to be
	// the device's answer, cheap enough that a page of two dozen members dials once.
	// A later step may carry the verdict's age out to the face as a pageMs and let the
	// row answer go stale in the UI instead of the door; the seam is this one constant,
	// and until that step the hub polls nothing on its own.
	pageGateTTL = 45 * time.Second

	// pageRelayReplayCap: a relayed body at or under this size is buffered so the
	// stale-token retry can send it a second time. Larger bodies stream — add posts a
	// JPEG, and the hub holding a page's 600 KB upload twice is how a hub OOMs at 3 a.m.
	// — and a streamed body that meets a stale token is reported, not replayed.
	pageRelayReplayCap = 32768

	// pageStaleSentence is the recognisable half of orb_page_gate_body's
	// NO_TOKEN/BAD_TOKEN body (main/page/orb_page_rules.c) and of the K2 core's page_closed
	// sentence: a session gone, wrong or borrowed. From the hub's chair a reboot, an idle
	// expiry and an eviction all look like this, and the fix is the same from both chairs —
	// open again and send again.
	pageStaleSentence = "open the page from the orb's settings"

	// pageClosedCode is the K2 core's code for a page request with no live session
	// (page-auth-design §3.3).
	pageClosedCode = "page_closed"

	// pageOpenPath is the signed open (page-auth-design §3.1): the only door that hands out
	// a page session. The hub's device transport signs it with this hub's pairing.
	pageOpenPath = "/api/v1/pages/open"

	// pageOldOSSentence is the hub's answer to an orb that does not know the open route
	// (owner, 2026-11-22: no fallback to the old scrape; a new hub ships with a new OS).
	pageOldOSSentence = "this orb's OS must be updated to open its app pages from Orb Manager"

	// pageDefaultSandbox is the sandbox clause served when a device answers no CSP at
	// all: the OS's own (ORB_PAGE_CSP's first directive), so the hub's floor is the
	// device's floor.
	pageDefaultSandbox = "sandbox allow-scripts allow-forms"

	// pageFetchPolicy is ORB_PAGE_CSP between its sandbox and its framing clause (v1.9.0,
	// owner 2026-11-22: app pages can only talk to the orb): every load and every send
	// 'self' or bytes already in the browser. On the hub, 'self' is this app's editor
	// origin, where the page's members and its /pageapi/ relay both live, so the hosted
	// page reaches the relay and nothing past it. The hub serves it whatever the board
	// answered — an orb from before v1.9.0 sends a sandbox and nothing else, and the pane
	// is the hub's to keep in — and pageproxy_test.go pins it to the C header's string.
	pageFetchPolicy = "default-src 'self'; script-src 'self' 'unsafe-inline'; " +
		"style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; " +
		"media-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; " +
		"worker-src 'self' blob:; frame-src 'none'; object-src 'none'; base-uri 'self'; " +
		"form-action 'self'"
)

// --- the rules, mirrored ---------------------------------------------------------
//
// The device owns these decisions (main/page/orb_page_rules.c is the one authority);
// the mirror exists so the hub can refuse a doomed path before dialling anyone.
// pageproxy_test.go pins each mirror against the C's own table, mutated included.

// pageSlugOK mirrors orb_page_slug_ok: ^[a-z0-9_]{1,23}$.
func pageSlugOK(s string) bool {
	if s == "" || len(s) > 23 {
		return false
	}
	for i := 0; i < len(s); i++ {
		if c := s[i]; !(c >= 'a' && c <= 'z' || c >= '0' && c <= '9' || c == '_') {
			return false
		}
	}
	return true
}

// pagePathOK mirrors orb_page_path_ok: 1-90 bytes of [A-Za-z0-9._-/] over non-empty
// segments that never start with a dot, no leading or trailing '/', no "//".
func pagePathOK(p string) bool {
	if p == "" || len(p) > 90 {
		return false
	}
	seg := true
	for i := 0; i < len(p); i++ {
		c := p[i]
		if c == '/' {
			if seg || i+1 == len(p) {
				return false
			}
			seg = true
			continue
		}
		if !(c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9' ||
			c == '.' || c == '_' || c == '-') {
			return false
		}
		if seg && c == '.' {
			return false
		}
		seg = false
	}
	return true
}

// pageRestOK mirrors orb_page_rest_ok: 1-32 bytes of [a-z0-9_-/] with the same slash
// rules and no dots at all — an app route's key space.
func pageRestOK(r string) bool {
	if r == "" || len(r) > 32 {
		return false
	}
	seg := true
	for i := 0; i < len(r); i++ {
		c := r[i]
		if c == '/' {
			if seg || i+1 == len(r) {
				return false
			}
			seg = true
			continue
		}
		if !(c >= 'a' && c <= 'z' || c >= '0' && c <= '9' || c == '_' || c == '-') {
			return false
		}
		seg = false
	}
	return true
}

// --- the opened session ------------------------------------------------------------

type pageTokenKey struct{ ip, slug string }

var pageTokens = struct {
	mu    sync.Mutex
	slots map[pageTokenKey]struct {
		tok string
		at  time.Time
	}
}{slots: map[pageTokenKey]struct {
	tok string
	at  time.Time
}{}}

// pageClient is the one dial shape this file needs, riding the hub's orb-tuned device
// transport (which signs with this hub's pairing): it does not follow redirects, so the
// open's answer is read as the orb gave it, and a member fetch sees a closed session as
// its own 302 — a fact to retry against — rather than a redirect chain that ends at the
// orb's own page.
func (s *Server) pageClient() *http.Client {
	nf := *s.device.HTTP()
	nf.CheckRedirect = func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
	return &nf
}

// deviceURL spells one board's address on the hub's dial port, the way orbnet's client
// does: the browser never picks a port, and neither does a page door.
func (s *Server) deviceURL(ip, path string) string {
	return "http://" + ip + ":" + s.device.Port() + path
}

// errPageGone is the device's own "no page for this app" answered at the door. It
// deliberately carries orbnet.ErrNoEditor: editorRefused reads that sentinel as the one
// failure whose right answer is a quiet 404, and a board whose installed app carries no
// page is the same ordinary fact as an app that ships no editor.
func errPageGone(body string) error {
	return fmt.Errorf("%w: %s", orbnet.ErrNoEditor, strings.TrimSpace(body))
}

// pageTokenFromURL reads the open's answer: /apps/<slug>/<32 hex>/ and nothing else
// answers. A seg that is not 32 lowercase hex is not a session — it is somebody's guess.
func pageTokenFromURL(path, slug string) string {
	segs := strings.Split(strings.TrimSuffix(path, "/"), "/")
	if len(segs) != 4 || segs[0] != "" || segs[1] != "apps" || segs[2] != slug {
		return ""
	}
	tok := segs[3]
	if len(tok) != 32 {
		return ""
	}
	for i := 0; i < len(tok); i++ {
		if c := tok[i]; !(c >= '0' && c <= '9' || c >= 'a' && c <= 'f') {
			return ""
		}
	}
	return tok
}

// errPageOldOS is an orb that answered the open as a door it does not have: a K2 orb from
// before page-auth answers 403 forbidden (an unknown route is NEVER there), an older one
// httpd's 404. There is no fallback to the unsigned scrape (owner, 2026-11-22).
var errPageOldOS = errors.New(pageOldOSSentence)

// pageOpen is the signed open (page-auth-design §3.6): POST /api/v1/pages/open
// {"slug":…} through the device client, which signs it with this hub's pairing, and the
// session token read off the answer's url. The orb binds the session to this hub and to
// the hub's address; the browser never sees it (the hub rewrites orb-page.js with its own
// per-app credential). Every refusal is the orb's own sentence: an unpaired hub hears
// "pair with this orb first", an app with no page is errPageGone's quiet 404, and an orb
// that does not know the route is errPageOldOS.
func (s *Server) pageOpen(ctx context.Context, ip, slug string) (string, error) {
	noFollow := s.pageClient() // the open answers JSON; a redirect is an orb talking oddly
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, s.deviceURL(ip, pageOpenPath),
		strings.NewReader(`{"slug":"`+slug+`"}`)) // slug is pageSlugOK: nothing to escape
	if err != nil {
		return "", err
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := noFollow.Do(req)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, 4096))
	if err != nil {
		return "", err
	}
	var ans struct {
		URL   string `json:"url"`
		Code  string `json:"code"`
		Error string `json:"error"`
	}
	_ = json.Unmarshal(body, &ans)
	switch {
	case resp.StatusCode == http.StatusOK:
		tok := pageTokenFromURL(ans.URL, slug)
		if tok == "" {
			return "", fmt.Errorf("the orb opened %s's page with no session in its answer", slug)
		}
		return tok, nil
	case resp.StatusCode == http.StatusNotFound && ans.Code == "no_page":
		return "", errPageGone(ans.Error)
	case resp.StatusCode == http.StatusNotFound,
		resp.StatusCode == http.StatusForbidden && ans.Code == "forbidden",
		resp.StatusCode == http.StatusMethodNotAllowed:
		return "", errPageOldOS
	}
	say := strings.TrimSpace(ans.Error)
	if say == "" {
		say = strings.TrimSpace(string(body))
	}
	return "", fmt.Errorf("the orb would not open %s's page (%s): %s", slug, resp.Status, say)
}

// pageToken returns this app's page session as remembered, opening one on miss or when
// forceFresh. A re-open by this hub from this address is the same session on the orb
// (page-auth §3.1), so a memo lost here costs one signed call, not a new row.
func (s *Server) pageToken(ctx context.Context, ip, slug string, forceFresh bool) (string, error) {
	k := pageTokenKey{ip, slug}
	pageTokens.mu.Lock()
	sl, ok := pageTokens.slots[k]
	pageTokens.mu.Unlock()
	if ok && !forceFresh && time.Since(sl.at) < pageTokenTTL {
		return sl.tok, nil
	}
	tok, err := s.pageOpen(ctx, ip, slug)
	if err != nil {
		return "", err
	}
	pageTokens.mu.Lock()
	pageTokens.slots[k] = struct {
		tok string
		at  time.Time
	}{tok, time.Now()}
	pageTokens.mu.Unlock()
	return tok, nil
}

// pageTokenStale retires a remembered session so the next pageToken opens again.
func pageTokenStale(ip, slug string) {
	pageTokens.mu.Lock()
	delete(pageTokens.slots, pageTokenKey{ip, slug})
	pageTokens.mu.Unlock()
}

// --- the "installed, with a page" gate ----------------------------------------------
// errPageNotHostable is the gate's own no, spoken by the board: an app it does not
// hold, or holds without a page. It is a 404 at the door and a false at the origin
// route; its counterpart — any other error — is a board that did not answer.
var errPageNotHostable = errors.New("this app has no page on this orb")

type pageGateKey struct{ ip, slug string }

var pageGate = struct {
	mu    sync.Mutex
	slots map[pageGateKey]struct {
		has bool
		at  time.Time
	}
}{slots: map[pageGateKey]struct {
	has bool
	at  time.Time
}{}}

// pageHostable answers whether this board may be fetched for this slug at all: the slug
// passes the OS's own rule, and the board says the app is installed and carries a page —
// GET /api/v1/apps/settings?id=<slug> answering a non-empty "page". The answers that
// refuse are separated on purpose: errPageNotHostable is the board's own no (no row, no
// page key), and any other error is a board that did not answer — the first is a 404
// before any page call, the second travels the failure screen's 502 road, because a hub
// that called a silent board "no page" would be the fourth voice telling a story the
// device never told. The verdict is memoised for pageGateTTL: the device's answer as of
// a moment ago, which is the same upkeep the pane's row list keeps.
func (s *Server) pageHostable(ctx context.Context, ip, slug string) error {
	if !pageSlugOK(slug) || !isIPv4(ip) {
		return errPageNotHostable
	}
	k := pageGateKey{ip, slug}
	pageGate.mu.Lock()
	if sl, ok := pageGate.slots[k]; ok && time.Since(sl.at) < pageGateTTL {
		pageGate.mu.Unlock()
		if sl.has {
			return nil
		}
		return errPageNotHostable
	}
	pageGate.mu.Unlock()
	raw, err := s.device.AppSettingsRowCtx(ctx, ip, slug)
	has := err == nil && pageRowHasPage(raw)
	if err != nil {
		var dev *orbnet.DeviceError
		if !errors.As(err, &dev) || dev.Status != http.StatusNotFound {
			return fmt.Errorf("the orb would not answer its settings row: %w", err)
		}
		// A 404 from the settings door is the board's own "no such app": an answer,
		// not silence, and it files beside the no-page row.
	}
	pageGate.mu.Lock()
	pageGate.slots[k] = struct {
		has bool
		at  time.Time
	}{has, time.Now()}
	pageGate.mu.Unlock()
	if !has {
		return errPageNotHostable
	}
	return nil
}

// pageRowHasPage reads the one key of a settings row this door asks: a non-empty
// "page" is the device's own yes, the same answer its settings screen draws an Open
// button from.
func pageRowHasPage(raw []byte) bool {
	var row struct {
		Page string `json:"page"`
	}
	return json.Unmarshal(raw, &row) == nil && row.Page != ""
}

// pageGateStatus splits the gate's two refusals the way the door answers them: the
// board's own no is a 404, a silent board a 502.
func pageGateStatus(err error) int {
	if errors.Is(err, errPageNotHostable) {
		return http.StatusNotFound
	}
	return http.StatusBadGateway
}

// pageForgetBoard retires everything this file remembers about one address: opened
// sessions and gate verdicts alike. A reboot, a forget or a rebinding can change all three
// answers at once; the door's own closed-page retry is the fast path, this is the clean
// one.
func pageForgetBoard(ip string) {
	pageTokens.mu.Lock()
	for k := range pageTokens.slots {
		if k.ip == ip {
			delete(pageTokens.slots, k)
		}
	}
	pageTokens.mu.Unlock()
	pageGate.mu.Lock()
	for k := range pageGate.slots {
		if k.ip == ip {
			delete(pageGate.slots, k)
		}
	}
	pageGate.mu.Unlock()
}

// --- the headers a hosted page answers with ------------------------------------------

// pageSkipHeaders are what this proxy never copies from the device's answer about a
// document: the CSP (the hub's goes out — that is the rewrite), the cache line (pinned
// no-store whatever the orb said), the length (the body may leave rewritten), and the
// connection plumbing. Everything else the orb answered passes through, content type
// included: orb_page_mime's table is the orb's and the hub does not guess a second one.
var pageSkipHeaders = map[string]bool{
	"Content-Security-Policy": true,
	"Cache-Control":           true,
	"Content-Length":          true,
	"Connection":              true,
	"Transfer-Encoding":       true,
	"Keep-Alive":              true,
	"Upgrade":                 true,
	"Proxy-Authenticate":      true,
	"Proxy-Authorization":     true,
	"Te":                      true,
	"Trailer":                 true,
}

func pageCopyHeaders(w http.ResponseWriter, hdr http.Header) {
	for k, vs := range hdr {
		if pageSkipHeaders[http.CanonicalHeaderKey(k)] {
			continue
		}
		for _, v := range vs {
			w.Header().Add(k, v)
		}
	}
}

// The framing clause the hub serves on hosted page bytes is the editor's own,
// editorFrameAncestors: the pane on the control port is the frame both kinds of surface
// land in. It replaces the device's framing clause on bytes leaving this door, because the
// frame they land in is the hub's own document; the device's answer to a phone keeps its
// clause. Until v1.9.0 this clause said 'self' alone — the editor origin, which never frames
// anything — so Chromium refused to render the page inside the pane at all
// (pagelive_test.go). The sandbox part rides along untouched — pageCSP copies that clause
// from the device rather than retyping it, so an orb that later tightens its sandbox
// tightens the pane too.

// pageCSP composes the hub's answer's policy: the sandbox clause read out of the
// device's own header — not retyped, so a device that tightens it tightens the pane —
// then the hub's pageFetchPolicy floor, then the editor listener's framing clause for this
// hub's control port, replacing the device's 'none' because the frame is the hub's own
// document. A device with no CSP at
// all gets the OS default clause. Any other directive the device sent that the floor
// does not already say goes out as a second policy in the same header (a browser
// enforces every policy it is given, so the second can only narrow the first): a device
// that tightens a fetch directive tightens the pane too, and none of the device's
// directives can widen the hub's floor.
func pageCSP(deviceCSP string, controlPort int) string {
	clause := ""
	var rest []string
	for _, dir := range strings.Split(deviceCSP, ";") {
		d := strings.TrimSpace(dir)
		name := strings.ToLower(strings.SplitN(d, " ", 2)[0])
		switch {
		case d == "" || name == "frame-ancestors":
		case name == "sandbox" && clause == "":
			clause = d
		case name != "sandbox":
			rest = append(rest, d)
		}
	}
	if clause == "" {
		if strings.TrimSpace(deviceCSP) != "" {
			log.Printf("orb-manager: hosted page: the orb answered a CSP with no sandbox clause, serving the OS default beside it")
		}
		clause = pageDefaultSandbox
	}
	out := clause + "; " + pageFetchPolicy + "; " + editorFrameAncestors(controlPort)
	if extra := strings.Join(rest, "; "); extra != "" && extra != pageFetchPolicy {
		out += ", " + extra
	}
	return out
}

// --- the generated orb-page.js --------------------------------------------------------
//
// The orb generates one line with four holes (main/page/orb_page_rules.c's JS_TEXT):
// the slug three times, the token once. These anchors spell that line around the holes;
// pageproxy_test.go builds its fixture from the C's own format string, read out of the
// source file, so an edit to either side goes red.
const (
	pageJSHead = `window.orbPage=Object.freeze({slug:"`
	pageJSAPI  = `",api:"`
	pageJSMid  = `",fetch:function(p,o){o=Object.assign({},o||{});var h=new Headers(o.headers||{});h.set("X-Orb-Page","`
	pageJSRet  = `");o.headers=h;return fetch("`
	pageJSTail = `"+String(p).replace(/^\/+/,""),o);}});` + "\n"
	// pageJSBaseDev is the device's own API base. Both API holes carry it with the
	// line's slug and a slash appended — or, on a line the hub itself once rewrote,
	// the relay's door base for this same slug. Anything else is a look-alike, not
	// the line.
	pageJSBaseDev = `/api/v1/apps/`
)

// parseGeneratedPageJS recognises the exact generated line — every anchor in place,
// the two API holes carrying a legal base, the slug recurring — and returns its slug
// and its token. ok=false is "not that line": the caller passes the bytes untouched.
func parseGeneratedPageJS(body []byte) (slug, tok string, ok bool) {
	var rest []byte
	if slug, rest, ok = pageJSHole(body, pageJSHead); !ok || !pageSlugOK(slug) {
		return "", "", false
	}
	var api, api2 string
	if api, rest, ok = pageJSHole(rest, pageJSAPI); !ok || !pageJSBaseOK(api, slug) {
		return "", "", false
	}
	if tok, rest, ok = pageJSHole(rest, pageJSMid); !ok || !pageTokenShape(slug, tok) {
		return "", "", false
	}
	if api2, rest, ok = pageJSHole(rest, pageJSRet); !ok || api2 != api {
		return "", "", false
	}
	if string(rest) != pageJSTail {
		return "", "", false
	}
	return slug, tok, true
}

// pageJSHole consumes one anchor and the quoted hole that follows it: the hole runs
// to the closing quote, and the returned slice starts at that quote, ready for the
// next anchor (every anchor begins by wearing the previous hole's closing quote).
func pageJSHole(rest []byte, anchor string) (hole string, after []byte, ok bool) {
	if !bytes.HasPrefix(rest, []byte(anchor)) {
		return "", nil, false
	}
	rest = rest[len(anchor):]
	end := bytes.IndexByte(rest, '"')
	if end < 0 {
		return "", nil, false
	}
	return string(rest[:end]), rest[end:], true
}

// pageTokenShape is what the token hole may legally hold: the firmware's own page
// token — exactly 32 lowercase hex — or this hub's credential for this same app,
// which is the device token's shape with the slug and a dot in front. Anything else
// in that hole is a look-alike: the hole travels into a session URL and into a header,
// and it must not be able to hold a path.
func pageTokenShape(slug, tok string) bool {
	if h, ok := strings.CutPrefix(tok, slug+"."); ok {
		tok = h
	}
	if len(tok) != 32 {
		return false
	}
	for i := 0; i < len(tok); i++ {
		if c := tok[i]; !(c >= '0' && c <= '9' || c >= 'a' && c <= 'f') {
			return false
		}
	}
	return true
}

// pageJSBaseOK is the legal spelling of an API hole: the device's own path with the
// line's slug, or the relay's door with this slug at the end.
func pageJSBaseOK(api, slug string) bool {
	if api == pageJSBaseDev+slug+"/" {
		return true
	}
	return strings.HasPrefix(api, pageAPIRelayBase) && strings.HasSuffix(api, "/"+slug+"/")
}

// rewritePageJS substitutes the two things a hosted page needs: the API base, aimed at
// this relay on this board, and the token, replaced by the hub's own per-app credential.
// A body that is not the generated line comes back as found: a page the hub cannot
// rewrite is a page to show and log, not to swallow — refusing one would mean a future
// OS that reflows this single line breaks the pane while the phone's copy keeps working.
func rewritePageJS(body []byte, apiBase, cred string) (out []byte, slug string, matched bool) {
	slug, _, ok := parseGeneratedPageJS(body)
	if !ok {
		return body, "", false
	}
	api := strings.TrimSuffix(apiBase, "/") + "/"
	out = []byte(pageJSHead + slug + pageJSAPI + api + pageJSMid + cred + pageJSRet + api + pageJSTail)
	return out, slug, true
}

// pageAPICBase is the relay base a hosted page of this board and app calls: absolute on
// this origin, which is where the guard and this file's credential live.
func pageAPICBase(ip, slug string) string { return "/pageapi/" + ip + "/" + slug }

// pageAPIRelayBase is the api field's whole value on bytes leaving this hub: the
// relay's fixed prefix, with the board and the app named by the door's path rather
// than baked into the line — one page, many boards, one text.
const pageAPIRelayBase = `/pageapi/`

// pageDocShim signs a hosted page's same-URL fetches with the hub's editor credential
// the way editorShim signs an editor's, with one difference that is the whole point of a
// hosted page: the document runs under the device's own sandbox CSP, so its
// location.origin is the literal "null" and the comparison has to read the origin out of
// location.href instead. Without this the page's calls arrive headerless and the relay
// refuses them; with it, the page holds exactly one secret and it opens exactly one app.
func pageDocShim(cred string) []byte {
	lit, err := json.Marshal(cred)
	if err != nil {
		return nil
	}
	return []byte("<script>(function(){var T=" + string(lit) +
		",R=new URL(location.href).origin,F=window.fetch,X=window.XMLHttpRequest" +
		",XO=X.prototype.open,XS=X.prototype.send;window.fetch=function(i,o){" +
		"var q=new Request(i,o);try{if(new URL(q.url,location.href).origin===R)" +
		"q.headers.set('" + editorTokenHeader + "',T);}catch(e){}" +
		"return F.call(this,q);};" +
		"X.prototype.open=function(m,u){var s=this;try{s.__pj=new URL(u,location.href).origin===R;}catch(e){s.__pj=false;}" +
		"return XO.apply(s,arguments);};" +
		"X.prototype.send=function(){var s=this;if(s.__pj){try{s.setRequestHeader('" + editorTokenHeader + "',T);}catch(e){}}" +
		"return XS.apply(s,arguments);};})();</script>")
}

// --- the two doors ---------------------------------------------------------------------

// errPageTooBig names the one refusal that is a fact about the file, not about the dial:
// past pageMemberCap the hub answers 413 rather than editorRefused's 502-with-blame.
var errPageTooBig = errors.New("member past the hub's page member cap")

// parsePagePath splits one of the two door families' paths into board, app and tail:
// /apps/<ip>/<slug>[/<member…>] and /pageapi/<ip>/<slug>/<rest>. ok=false is "no shape
// here at all", which every caller answers as a 404 before any dial: a door that cannot
// be scoped does not knock on anyone.
func parsePagePath(p, prefix string) (ip, slug, tail string, ok bool) {
	t := strings.TrimPrefix(p, prefix)
	ip, t, ok = strings.Cut(t, "/")
	if !ok || ip == "" {
		return "", "", "", false
	}
	slug, tail, found := strings.Cut(t, "/")
	if !found {
		slug, tail = t, ""
	}
	if slug == "" {
		return "", "", "", false
	}
	return ip, slug, tail, true
}

// editorPageMethods is the relay's method door: GET, HEAD and POST, which is everything
// the registry under /api/v1/apps ever registers (orb_page_rules' route table takes
// exactly those verbs), and nothing else. editorMethod chains one verb at a time and the
// relay answers two, so the pair lives here rather than in a nesting that could only
// refuse both.
func editorPageMethods(next http.HandlerFunc) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.Method {
		case http.MethodGet, http.MethodHead, http.MethodPost:
			next(w, r)
		default:
			w.Header().Set("Allow", "GET, HEAD, POST")
			reject(w, r, http.StatusMethodNotAllowed, "the page relay answers GET and POST only")
		}
	})
}

// pageAPICredential is the /pageapi/ family's answer to editorAPICredential, and the
// same rule with one amendment a hosted page forces. The rule: an API call takes the
// header credential, never the query — /pageapi/ holds the page's writes, and a token in
// a URL lands in histories and logs. The amendment: the device's own CSP sandboxes the
// hosted document (that is why the phone's page sends Origin: null to the same routes),
// and an opaque origin is same-site with nothing, so a real hosted page's fetches arrive
// as Sec-Fetch-Site: cross-site with Origin: null (Chromium 156, pagelive_test.go; until
// v1.9.0 this rule waited for a "cross-origin" no browser sends, and the pane's relay
// refused every call). The thing that scopes them is the credential the rewrite handed
// exactly this app's page. Same-site is still a refusal, and so is cross-site from any
// origin a document can name — that is the forged request the header rule exists to stop.
func (s *Server) pageAPICredential(w http.ResponseWriter, r *http.Request, origin, label string) (string, bool) {
	if !pageFetchSiteOK(r) {
		pageReject(w, r, http.StatusForbidden,
			"cross-site request refused: the page relay answers only the hosted page of this app")
		return "", false
	}
	if o := r.Header.Get("Origin"); o != "" && o != "null" && !editorSameOrigin(o, origin) {
		pageReject(w, r, http.StatusForbidden,
			"cross-origin request refused: the page relay answers only the hosted page of this app")
		return "", false
	}
	slug, ok := s.editorScoped(r.Header.Get(editorTokenHeader), label)
	if !ok {
		pageReject(w, r, http.StatusForbidden,
			"missing or wrong "+editorTokenHeader+": this relay answers only the hosted page this hub opened")
		return "", false
	}
	return slug, true
}

// pageDocTokenSeg is the credential a hosted page's session directory carries:
// the fourth segment of /apps/<ip>/<slug>/<credential>/…, "" for any other path. It is a
// candidate only — editorDocCredential checks it as it checks the query's and the
// header's, signature and app both.
func pageDocTokenSeg(p string) string {
	if !strings.HasPrefix(p, "/apps/") {
		return ""
	}
	segs := strings.SplitN(p, "/", 6) // "", apps, ip, slug, credential, member…
	if len(segs) < 5 {
		return ""
	}
	return segs[4]
}

// pageFetchSiteOK is the relay's fetch-metadata rule: no marker (a client that sends
// none), same-origin, or cross-site from the opaque origin a sandboxed page has — never
// same-site, and never cross-site from a named origin.
func pageFetchSiteOK(r *http.Request) bool {
	switch site := strings.ToLower(r.Header.Get("Sec-Fetch-Site")); site {
	case "", "same-origin":
		return true
	case "cross-site":
		return r.Header.Get("Origin") == "null"
	}
	return false
}

// pagePreflightHeaders are the request headers a hosted page's relay call may carry past
// the safelist: the generated orb-page.js's X-Orb-Page, the document shim's credential and
// a JSON body's Content-Type.
var pagePreflightHeaders = map[string]bool{
	"x-orb-page": true, strings.ToLower(editorTokenHeader): true, "content-type": true,
}

// pagePreflight answers the CORS preflight a sandboxed page's relay call costs. A preflight
// never carries a credential, and it grants nothing by itself: it says only that a call
// from the opaque origin, by GET or POST with those headers, may be sent — and the call
// itself then meets pageAPICredential like any other. Anything else is refused, so the
// answer names exactly what the page's own code sends and no wider. The orb answers its
// own page's preflight the same way (orb_page.c, page-auth §3.3's -1 row).
func pagePreflight(w http.ResponseWriter, r *http.Request) {
	if r.Header.Get("Origin") != "null" || !pageFetchSiteOK(r) {
		pageReject(w, r, http.StatusForbidden,
			"cross-origin preflight refused: the page relay answers only the hosted page of this app")
		return
	}
	if m := r.Header.Get("Access-Control-Request-Method"); m != http.MethodGet && m != http.MethodPost {
		pageReject(w, r, http.StatusForbidden, "the page relay answers GET and POST only")
		return
	}
	for _, h := range strings.Split(r.Header.Get("Access-Control-Request-Headers"), ",") {
		if h = strings.ToLower(strings.TrimSpace(h)); h != "" && !pagePreflightHeaders[h] {
			pageReject(w, r, http.StatusForbidden, "the page relay takes no %s header", h)
			return
		}
	}
	w.Header().Set("Access-Control-Allow-Origin", "null")
	w.Header().Set("Access-Control-Allow-Methods", "GET, POST")
	w.Header().Set("Access-Control-Allow-Headers", "Content-Type, X-Orb-Page, "+editorTokenHeader)
	w.Header().Set("Access-Control-Max-Age", "600")
	w.Header().Set("Vary", "Origin, Access-Control-Request-Method, Access-Control-Request-Headers")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(http.StatusNoContent)
}

// pageReject is reject's envelope for the two page families: the page's own fetch code
// reads {"ok":false,"error":…}, and reject's /api/-prefix condition predates paths whose
// scope is a Host rather than a prefix.
func pageReject(w http.ResponseWriter, r *http.Request, code int, format string, args ...any) {
	msg := fmt.Sprintf(format, args...)
	log.Printf("orb-manager: refused %s %s from %s: %s", r.Method, r.URL.Path, r.RemoteAddr, msg)
	if r.Header.Get("Origin") == "null" {
		// The hosted page is opaque-origin: without this its fetch sees a network error
		// instead of the hub's sentence. The sentence is no secret, and no answer that
		// needed the credential is ever a refusal.
		w.Header().Set("Access-Control-Allow-Origin", "null")
		w.Header().Set("Vary", "Origin")
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(map[string]any{"ok": false, "error": msg})
}

// serveOrbPage is the document and member door: GET /apps/<ip>/<slug>[/member…] on the
// editor origin. Every refusal before the dial is a 404 with no body worth framing —
// a path with no shape, an app the slug rule refuses, a board this hub does not dial,
// a board that says this app carries no page; none of those is a fact about anybody's
// orb, and this port does not negotiate. Past the gate the device's answer is the page:
// the entry chain (302 and all) serves the document, a member comes from the tokened
// directory, and every failure that needed the orb to answer wears editorRefused — the
// pane's existing failure screen, chosen for exactly the "frame full of Go text" bug
// and reached here unchanged.
func (s *Server) serveOrbPage(w http.ResponseWriter, r *http.Request) {
	ip, slug, member, ok := parsePagePath(r.URL.Path, "/apps/")
	if !ok || !pageSlugOK(slug) || !isIPv4(ip) {
		http.NotFound(w, r)
		return
	}
	if scope := editorScopeOf(r); scope != slug {
		http.NotFound(w, r) // the guard scoped this to another app; unreachable, kept cheap
		return
	}
	// The session directory: /apps/<ip>/<slug>/<credential>/<member…>. Its first segment
	// is the credential the guard already weighed; what follows is the member.
	seg, after, slashed := strings.Cut(member, "/")
	inSession := seg != "" && subtle.ConstantTimeCompare([]byte(seg), []byte(s.editorToken(slug))) == 1
	if inSession {
		member = after
	}
	if member != "" && !pagePathOK(member) {
		http.NotFound(w, r)
		return
	}
	if ok, _ := s.mayDial(ip); !ok {
		http.NotFound(w, r)
		return
	}
	if err := s.pageHostable(r.Context(), ip, slug); err != nil {
		pageServeFail(w, r, err) // the board's own no is a 404 in editorRefused's split
		return
	}
	// The document is served only from inside its session directory, so that its
	// relative loads carry the credential (pageDocTokenSeg). The pane's entry —
	// /apps/<ip>/<slug>/?et=<credential>&… — and a directory named without its slash are
	// redirected there, the rest of the query kept and the et pair dropped: the page sees
	// the pane's look parameter and never a credential in its query.
	if (!inSession && member == "") || (inSession && !slashed) {
		q := r.URL.Query()
		q.Del(editorTokenQuery)
		loc := "/apps/" + ip + "/" + slug + "/" + s.editorToken(slug) + "/"
		if enc := q.Encode(); enc != "" {
			loc += "?" + enc
		}
		w.Header().Set("Cache-Control", "no-store")
		http.Redirect(w, r, loc, http.StatusFound)
		return
	}
	ctx := r.Context()
	s.demandLane(ip) // a page read is the page dialing the orb: it owns the lane (proxyOrb's rule)
	ctx = orbnet.WithPreempt(ctx)

	// The document is the session directory's own index (page-auth §3.6: open, then the
	// document GET of the answered URL), and a member is a file under it; both ride the
	// session in the path the hub owns, never in a byte the browser sees.
	body, resp, err := s.pageMember(ctx, ip, slug, member)
	if err != nil {
		pageServeFail(w, r, err)
		return
	}
	s.servePageBytes(w, r, resp, ip, slug, member, body)
}

// pageServeFail is one line of separation: the member cap is a refusal (413, the file
// too big for the orb itself), and everything else is the shared failure screen's
// problem — HTML for a navigation, the JSON pair for a member fetch.
func pageServeFail(w http.ResponseWriter, r *http.Request, err error) {
	if errors.Is(err, errPageTooBig) {
		w.Header().Set("Cache-Control", "no-store")
		http.Error(w, err.Error(), http.StatusRequestEntityTooLarge)
		return
	}
	if code := pageGateStatus(err); code != http.StatusBadGateway {
		// The board's own no goes out at its own code, on the shared screen: the
		// screen lives in editor.go and picks 502 for anything it is handed, so
		// the door pins the status line around it rather than editing the screen.
		editorRefused(pageForceStatus{w, code}, r, err)
		return
	}
	editorRefused(w, r, err)
}

// pageForceStatus wears a response writer and pins its one status line.
type pageForceStatus struct {
	http.ResponseWriter
	code int
}

func (p pageForceStatus) WriteHeader(int) { p.ResponseWriter.WriteHeader(p.code) }

// pageMember fetches one member ("" is the document) from the session directory, capped
// at pageMemberCap and retried once through a fresh open. A
// 302 is what a stale session looks like on a member (orb_page.c sends a closed session
// back to the untokened entry): retire the memo, open again, send again — and a second
// redirect is reported, not looped on.
func (s *Server) pageMember(ctx context.Context, ip, slug, member string) ([]byte, *http.Response, error) {
	tok, err := s.pageToken(ctx, ip, slug, false)
	if err != nil {
		return nil, nil, err
	}
	body, resp, err := s.dialMember(ctx, ip, slug, tok, member)
	if err != nil {
		return nil, resp, err
	}
	if resp.StatusCode >= 300 && resp.StatusCode < 400 {
		pageTokenStale(ip, slug)
		tok, err = s.pageToken(ctx, ip, slug, true)
		if err != nil {
			return nil, resp, err
		}
		body, resp, err = s.dialMember(ctx, ip, slug, tok, member)
		if err != nil {
			return nil, resp, err
		}
		if resp.StatusCode >= 300 && resp.StatusCode < 400 {
			return nil, resp, fmt.Errorf("the orb would not stop redirecting this member: the page token will not settle")
		}
	}
	switch resp.StatusCode {
	case http.StatusOK:
		return body, resp, nil
	case http.StatusNotFound:
		return nil, resp, errPageGone(string(body))
	default:
		return nil, resp, fmt.Errorf("the orb answered its page door with %s: %s",
			resp.Status, strings.TrimSpace(string(body)))
	}
}

// dialMember reads one member's bytes, no further: capped at pageMemberCap plus one (a
// file past it is refused, not buffered whole), on the
// no-redirect transport so the caller can see a stale token for what it is.
func (s *Server) dialMember(ctx context.Context, ip, slug, tok, member string) ([]byte, *http.Response, error) {
	noFollow := s.pageClient()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet,
		s.deviceURL(ip, "/apps/"+slug+"/"+tok+"/"+member), nil)
	if err != nil {
		return nil, nil, err
	}
	resp, err := noFollow.Do(req)
	if err != nil {
		return nil, nil, err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, pageMemberCap+1))
	if err != nil {
		return nil, resp, err
	}
	if len(body) > pageMemberCap {
		return nil, resp, fmt.Errorf("%w: %d B past %d B",
			errPageTooBig, len(body), pageMemberCap)
	}
	return body, resp, nil
}

// servePageBytes answers a fetched document or member: the device's headers except the
// ones this proxy owns, the hub's composed CSP, a pinned no-store, and the two page
// rewrites — the generated line substituted (or passed through, once, with a log), and
// the credential-carrying shim first in any HTML document's head.
func (s *Server) servePageBytes(w http.ResponseWriter, r *http.Request, resp *http.Response, ip, slug, member string, body []byte) {
	// The device's own answer code rides out as it arrived — a 404 member is the
	// device saying no, and the page's fetch should read that as one. Anything
	// outside the answer codes (a redirect that outlived the retry, a 1xx slip)
	// is a board talking oddly, which is this door's 502 shape; nothing is
	// rewritten or shimmed on the way to that screen.
	if status := resp.StatusCode; status < http.StatusOK || status > http.StatusIMUsed {
		pageCopyHeaders(w, resp.Header)
		pageServeFail(w, r, errPageRelayFail)
		return
	}
	if member == "orb-page.js" {
		out, _, matched := rewritePageJS(body, pageAPICBase(ip, slug), s.editorToken(slug))
		if matched {
			body = out
		} else {
			log.Printf("orb-manager: hosted page: orb-page.js from %s/%s is not the generated line, served unchanged", ip, slug)
		}
	} else if strings.HasPrefix(resp.Header.Get("Content-Type"), "text/html") && r.Method != http.MethodHead {
		body = insertEditorShim(body, pageDocShim(s.editorToken(slug)))
	}
	pageCopyHeaders(w, resp.Header)
	w.Header().Set("Content-Security-Policy", pageCSP(resp.Header.Get("Content-Security-Policy"), s.controlPort))
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(resp.StatusCode)
	_, _ = w.Write(body)
}

// errPageRelayFail is the one sentence for a board that answered the page door with
// something that is not an answer: the entry chain and the member fetch both follow
// redirects and retire stale tokens, so a redirect left at the end is a board in a
// shape this door does not know, and the failure screen says so.
var errPageRelayFail = errors.New("the orb's page door did not answer with an answer")

// --- the route relay ---------------------------------------------------------------------

const (
	// pageRelayStreamCap bounds a streamed upload by the same arithmetic the proxy
	// applies to a card write: the device's own gates are smaller or equal, and an
	// undeclared-length body never reaches the hub's relay at all.
	pageRelayStreamCap = 8 << 20
)

// relayOrbPageAPI is /pageapi/<ip>/<slug>/<rest>: the page's own routes, answered as the
// device answers them. Method, query string and body ride along (the body streamed past
// the replay cap — add posts a JPEG, and the hub buffering a page's own upload twice is
// how a hub OOMs at 3 a.m.); the answer's status, content type and body come back
// verbatim. The headers the hub sends upstream are four and no more: Origin: null (what
// a sandboxed page's fetch is), the opened session's X-Orb-Page token, and the request's own
// Content-Type and Accept. Everything else the browser brought — cookies, the control
// token, Referer, the client's own X-Orb-Page — dies at this door, and pageproxy_test.go
// proves it with the fake's own record of who asked for what.
//
// A closed page (page_closed, or the page server's stale sentence) from an app route gets
// one re-open and one retry (a reboot, an idle expiry or an eviction all look like this from
// here); a second stale answer is a 502 with the device's own sentence in the body and no
// retry loop. A streamed body cannot be replayed, so a streamed upload that meets a closed
// page reports the first answer instead.
func (s *Server) relayOrbPageAPI(w http.ResponseWriter, r *http.Request) {
	ip, slug, rest, ok := parsePagePath(r.URL.Path, "/pageapi/")
	if !ok || !pageSlugOK(slug) || !isIPv4(ip) || !pageRestOK(rest) {
		pageReject(w, r, http.StatusNotFound, "not a page route of this app")
		return
	}
	if scope := editorScopeOf(r); scope != slug {
		pageReject(w, r, http.StatusNotFound, "not this app's page routes")
		return
	}
	if ok, why := s.mayDial(ip); !ok {
		pageReject(w, r, http.StatusForbidden, "%s", why)
		return
	}
	if err := s.pageHostable(r.Context(), ip, slug); err != nil {
		pageReject(w, r, pageGateStatus(err), "%v", err)
		return
	}
	ctx := r.Context()
	s.demandLane(ip)
	ctx = orbnet.WithPreempt(ctx)
	tok, err := s.pageToken(ctx, ip, slug, false)
	if err != nil {
		pageReject(w, r, http.StatusBadGateway, "%v", err)
		return
	}

	// A body at or under the replay cap is buffered so the retry can send it again;
	// larger bodies stream at their declared length (the device refuses a chunked
	// upload, so the length is forwarded, not recomputed) and go unreplayed.
	var buffered []byte
	replay := false
	hasBody := r.Method == http.MethodPost && r.ContentLength != 0
	if hasBody {
		switch {
		case r.ContentLength < 0:
			pageReject(w, r, http.StatusLengthRequired, "the orb's app routes want a declared Content-Length")
			return
		case r.ContentLength > pageRelayStreamCap:
			pageReject(w, r, http.StatusRequestEntityTooLarge, "page upload over the hub's %d B relay cap", pageRelayStreamCap)
			return
		case r.ContentLength <= pageRelayReplayCap:
			buffered, err = io.ReadAll(io.LimitReader(r.Body, pageRelayReplayCap+1))
			if err != nil {
				pageReject(w, r, http.StatusBadGateway, "reading the relay body: %v", err)
				return
			}
			replay = true
		}
	}

	target := s.deviceURL(ip, "/api/v1/apps/"+slug+"/"+rest)
	if r.URL.RawQuery != "" {
		target += "?" + r.URL.RawQuery
	}
	send := func(token string) (*http.Response, []byte, func(), error) {
		// No total deadline: a 16 MB original takes longer than any fixed budget over a
		// busy radio. The bound is idleness instead — no byte either way for pageRelayIdle
		// cancels the dial — so an answer that keeps moving is carried to its end and a
		// board that stops is let go as fast as the control dial's own budget.
		sctx, cancel := context.WithCancel(ctx)
		idle := &pageIdle{t: time.AfterFunc(pageRelayIdle, cancel), d: pageRelayIdle}
		done := func() { idle.t.Stop(); cancel() }
		var body io.Reader
		var n int64
		switch {
		case replay && buffered != nil:
			body, n = pageProgress{io.NopCloser(bytes.NewReader(buffered)), idle}, int64(len(buffered))
		case hasBody && !replay:
			body, n = pageProgress{r.Body, idle}, r.ContentLength
		}
		req, err := http.NewRequestWithContext(sctx, r.Method, target, body)
		if err != nil {
			done()
			return nil, nil, nil, err
		}
		if body != nil {
			req.ContentLength = n
		}
		req.Header.Set("Origin", "null")
		req.Header.Set("X-Orb-Page", token)
		if ct := r.Header.Get("Content-Type"); ct != "" {
			req.Header.Set("Content-Type", ct)
		}
		if ac := r.Header.Get("Accept"); ac != "" {
			req.Header.Set("Accept", ac)
		}
		noFollow := s.pageClient()
		noFollow.Timeout = 0 // the idle watchdog above is this dial's bound
		resp, err := noFollow.Do(req)
		if err != nil {
			done()
			return nil, nil, nil, err
		}
		resp.Body = pageProgress{resp.Body, idle}
		if resp.StatusCode != http.StatusForbidden {
			return resp, nil, func() { resp.Body.Close(); done() }, nil
		}
		// A 403 may be a closed page (pageAnswerStale), so it is read whole to tell; a
		// refusal is a sentence, never a file.
		out, err := io.ReadAll(io.LimitReader(resp.Body, pageRelayRefusalCap))
		resp.Body.Close()
		done()
		if err != nil {
			return resp, nil, nil, err
		}
		return resp, out, nil, nil
	}

	resp, out, done, err := send(tok)
	if err != nil {
		pageReject(w, r, http.StatusBadGateway, "the orb did not answer its app route: %v", err)
		return
	}
	if pageAnswerStale(resp, out) && replay {
		pageTokenStale(ip, slug)
		tok2, serr := s.pageToken(ctx, ip, slug, true)
		if serr != nil {
			pageReject(w, r, http.StatusBadGateway, "re-opening the page after it closed failed: %v", serr)
			return
		}
		resp, out, done, err = send(tok2)
		if err != nil {
			pageReject(w, r, http.StatusBadGateway, "the orb did not answer its app route: %v", err)
			return
		}
		if pageAnswerStale(resp, out) {
			// One retry was owed; a second stale answer is a fact to report, at a
			// status that cannot be mistaken for the route's own refusal.
			pageServeRelay(w, resp, out, http.StatusBadGateway)
			return
		}
	}
	if done == nil { // a refusal, already read
		pageServeRelay(w, resp, out, resp.StatusCode)
		return
	}
	defer done()
	pageStreamRelay(w, r, resp, ip)
}

// pageRelayIdle is how long the relay lets an app-route dial go with no byte moving either
// way — the upload going out or the answer coming back — before it gives the dial up: the
// control dial's own budget, so a silent board costs what it always did. A var so the
// stall tests can shorten it.
var pageRelayIdle = deviceTimeout

// pageRelayRefusalCap bounds the one answer the relay reads whole: a 403, read to tell a
// closed page from the route's own refusal.
const pageRelayRefusalCap = 64 << 10

// pageIdle is the relay's idle watchdog: touched by every byte that moves, it cancels the
// dial when pageRelayIdle passes without one.
type pageIdle struct {
	t *time.Timer
	d time.Duration
}

func (p *pageIdle) touch() { p.t.Reset(p.d) }

// pageProgress is a body that touches the watchdog with every read that moved bytes.
type pageProgress struct {
	io.ReadCloser
	idle *pageIdle
}

func (p pageProgress) Read(b []byte) (int, error) {
	n, err := p.ReadCloser.Read(b)
	if n > 0 {
		p.idle.touch()
	}
	return n, err
}

// pageAnswerStale reads the device's 403 for a page session that is gone, wrong or
// borrowed: the K2 core's page_closed code, or the page server's own gate sentence — the
// one refusal whose fix is on the hub's side of the dial, and the one reason the hub knows
// to open again without waiting for a TTL.
func pageAnswerStale(resp *http.Response, body []byte) bool {
	if resp.StatusCode != http.StatusForbidden {
		return false
	}
	var j struct {
		Code string `json:"code"`
	}
	if json.Unmarshal(body, &j) == nil && j.Code == pageClosedCode {
		return true
	}
	return bytes.Contains(body, []byte(pageStaleSentence))
}

// pageStreamRelay carries an answer the relay did not need to read — every status but a
// 403 — to the page as it arrives, so the hub never holds a gallery original in its heap
// and never cuts one short (Gold bench F34's Orb Manager half: until v1.9.0 the relay read
// at most 4 MB of an answer and served the rest as missing under a 200, inside the control
// dial's 8 s for the whole body). An answer that stops part way aborts the connection
// rather than ending the body cleanly, so the page's fetch sees a failure and never a short
// file it would take for the photo.
func pageStreamRelay(w http.ResponseWriter, r *http.Request, resp *http.Response, ip string) {
	pageRelayHeaders(w, resp)
	if resp.ContentLength >= 0 {
		w.Header().Set("Content-Length", strconv.FormatInt(resp.ContentLength, 10))
	}
	w.WriteHeader(resp.StatusCode)
	if r.Method == http.MethodHead {
		return
	}
	n, err := io.Copy(w, resp.Body)
	if err != nil {
		log.Printf("orb-manager: page relay: the answer from %s stopped after %d B: %v", ip, n, err)
		panic(http.ErrAbortHandler)
	}
}

// pageRelayHeaders are the answer headers that ride back, streamed or read.
func pageRelayHeaders(w http.ResponseWriter, resp *http.Response) {
	if ct := resp.Header.Get("Content-Type"); ct != "" {
		w.Header().Set("Content-Type", ct)
	}
	for _, k := range []string{"Access-Control-Allow-Origin", "Access-Control-Allow-Credentials", "Vary"} {
		if v := resp.Header.Get(k); v != "" {
			w.Header().Set(k, v)
		}
	}
	w.Header().Set("Cache-Control", "no-store")
}

// pageServeRelay returns the device's answer as the device answered it: status, content
// type and body verbatim. The CORS pair the device sets for a null-Origin pass rides
// too — the hosted document is opaque-origin, so what the device grants the phone's copy
// the browser needs from the hub's — and nothing is cached on a route that answers with
// this moment's settings.
func pageServeRelay(w http.ResponseWriter, resp *http.Response, out []byte, status int) {
	pageRelayHeaders(w, resp)
	w.WriteHeader(status)
	_, _ = w.Write(out)
}
