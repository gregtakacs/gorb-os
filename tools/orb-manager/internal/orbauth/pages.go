package orbauth

// The page sessions (docs/specs/page-auth-design.md §3.1-§3.3), mirrored from main/net/orb_auth.c's
// page_gate, orb_auth_page_open and their helpers. Only a signed, paired person opens an app's page:
// POST /api/v1/pages/open answers a URL carrying a fresh 128-bit token bound to (slug, the caller's
// id, the client's address); the page's files carry it as the path's first segment and its routes
// as X-Orb-Page. tests/fixtures/page-auth-cases.json is run by both this file (TestPageCases) and the
// C suite, so the two cannot drift apart.

import (
	"crypto/rand"
	"crypto/subtle"
	"encoding/hex"
	"net"
	"net/netip"
	"strconv"
	"strings"
)

// The page-session limits, the C's ORB_AUTH_PAGE_* (owner rulings Q1 and Q7, 2026-11-22).
const (
	PageSessions = 16                   // rows; the least recently used goes when a 17th opens
	PageIdleMs   = 30 * 60 * 1000       // a row idle longer than this is dead
	PageMaxMs    = 12 * 3600 * 1000     // and one born longer ago than this, however busy
	PageOpenPath = "/api/v1/pages/open" // the signed open route
	PageHeader   = "X-Orb-Page"         // the token an app route carries
	pageSlugMax  = 23                   // [a-z0-9_]{1,23}: the manifest's slug rule
)

// pageSess is one open page: the C's orb_page_sess_t.
type pageSess struct {
	used       bool
	slug       string
	tok        [16]byte
	caller     string // the caller's id, never its position in the list
	peer       [16]byte
	born, last int64 // the session's millisecond clock, s.kms
}

// PeerOf reads an http.Request's RemoteAddr as the sessions keep it: 16 bytes, IPv4 as
// ::ffff:a.b.c.d. False when it is not an address at all, which the gate treats as unreadable.
func PeerOf(remoteAddr string) ([16]byte, bool) {
	host := remoteAddr
	if h, _, err := net.SplitHostPort(remoteAddr); err == nil {
		host = h
	}
	a, err := netip.ParseAddr(strings.TrimSuffix(strings.TrimPrefix(host, "["), "]"))
	if err != nil {
		return [16]byte{}, false
	}
	return a.WithZone("").As16(), true
}

// PeerIP is PeerOf for a plain address, for tests and fixtures. Panics on a bad address.
func PeerIP(ip string) [16]byte {
	p, ok := PeerOf(ip)
	if !ok {
		panic("orbauth: not an address: " + ip)
	}
	return p
}

// PageSlugOK is ^[a-z0-9_]{1,23}$, the manifest's rule and orb_page_slug_ok's.
func PageSlugOK(s string) bool {
	if len(s) < 1 || len(s) > pageSlugMax {
		return false
	}
	for i := 0; i < len(s); i++ {
		c := s[i]
		if !((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_') {
			return false
		}
	}
	return true
}

func lowerHex32(s string) bool {
	if len(s) != 32 {
		return false
	}
	for i := 0; i < len(s); i++ {
		c := s[i]
		if !((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')) {
			return false
		}
	}
	return true
}

// PageTarget is orb_auth_page_target: 1 for /apps/<slug>[/<seg>…] with the slug and the first
// segment after it ("" unless exactly 32 lower-case hex), 2 for /api/v1/apps/<slug>/<rest> with the
// slug, 0 for anything else. The query is never read.
func PageTarget(target string) (kind int, slug, tok string) {
	path := pathOf(target)
	if rest, ok := strings.CutPrefix(path, "/apps/"); ok && rest != "" {
		slug, seg, _ := strings.Cut(rest, "/")
		if !PageSlugOK(slug) {
			return 0, "", ""
		}
		seg, _, _ = strings.Cut(seg, "/")
		if lowerHex32(seg) {
			return 1, slug, seg
		}
		return 1, slug, ""
	}
	if rest, ok := strings.CutPrefix(path, "/api/v1/apps/"); ok && rest != "" {
		slug, _, found := strings.Cut(rest, "/")
		if !found || !PageSlugOK(slug) {
			return 0, "", ""
		}
		return 2, slug, ""
	}
	return 0, "", ""
}

// SetPageRand points the page tokens at a source the caller controls (the shared cases name each
// token). Nil goes back to crypto/rand.
func (s *Session) SetPageRand(fn func([]byte) error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.pageRand = fn
}

// pageLive is sess_live: in use, its caller still listed (whatever removed it), not idle past
// PageIdleMs, not born past PageMaxMs, and a clock that has not run backwards from either stamp.
func (s *Session) pageLive(p *pageSess, now int64) bool {
	if !p.used || !s.hasCaller(p.caller) {
		return false
	}
	if now < p.last || now < p.born {
		return false
	}
	return now-p.last <= PageIdleMs && now-p.born <= PageMaxMs
}

func (s *Session) pagePrune(now int64) {
	for k := range s.pages {
		if s.pages[k].used && !s.pageLive(&s.pages[k], now) {
			s.pages[k] = pageSess{}
		}
	}
}

// pageWipeCaller is the removal paths' hygiene: every row this id opened, at once.
func (s *Session) pageWipeCaller(id string) {
	for k := range s.pages {
		if s.pages[k].used && s.pages[k].caller == id {
			s.pages[k] = pageSess{}
		}
	}
}

// pageFind is sess_find: the live row holding (slug, tok, peer), or -1. Every row's token is
// compared in constant time, whatever matched before it.
func (s *Session) pageFind(slug, tok string, peer [16]byte, peerOK bool, now int64) int {
	if !peerOK || !lowerHex32(tok) {
		return -1
	}
	t, _ := hex.DecodeString(tok)
	hit := -1
	for k := range s.pages {
		p := &s.pages[k]
		m := subtle.ConstantTimeCompare(p.tok[:], t) == 1
		if m && p.used && p.slug == slug && p.peer == peer {
			hit = k
		}
	}
	if hit < 0 {
		return -1
	}
	if !s.pageLive(&s.pages[hit], now) {
		s.pages[hit] = pageSess{}
		return -1
	}
	return hit
}

// pageGate is §3.3's table, the C's page_gate: a page file passes with the row whose token is the
// path's first segment, or as -1 (the page server redirects); an app route's GET and POST need
// X-Orb-Page to be a live session, else 403 page_closed; the preflight passes as -1. An admitted
// request refreshes the row's idle clock.
func (s *Session) pageGate(r *Request, d *Verdict) {
	s.mu.Lock()
	defer s.mu.Unlock()
	d.Page = -1
	kind, slug, seg := PageTarget(r.Target)
	api := strings.HasPrefix(r.Target, "/api/v1/apps/")
	if api && r.Method != "GET" && r.Method != "POST" {
		return // the preflight: no token, no data
	}
	now := s.kms()
	row := -1
	switch {
	case kind == 1 && !api && seg != "":
		row = s.pageFind(slug, seg, r.Peer, r.PeerOK, now)
	case kind == 2 && api:
		if vals, ok := r.Headers[PageHeader]; ok && len(vals) > 0 {
			row = s.pageFind(slug, vals[0], r.Peer, r.PeerOK, now)
		}
	}
	if row >= 0 {
		s.pages[row].last = now
		d.Page = row
		return
	}
	if api {
		d.Err = refuse("page_closed", 0, "")
	}
}

// PageOpen is orb_auth_page_open: the caller's live row for (slug, peer) again with its idle clock
// refreshed, else a free row, else the least recently used. It answers the session's URL.
func (s *Session) PageOpen(c *Caller, slug string, peer [16]byte, peerOK bool) (string, *Err) {
	if c == nil || c.Kind == "key" { // owner Q3: persons only
		return "", refuse("forbidden", 0, "")
	}
	if !PageSlugOK(slug) {
		return "", refuse("bad_request", 0, "")
	}
	if !peerOK {
		return "", refuse("no_address", 0, "")
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if !s.hasCaller(c.ID) {
		return "", refuse("forbidden", 0, "")
	}
	now := s.kms()
	s.pagePrune(now)
	var p *pageSess
	for k := range s.pages {
		x := &s.pages[k]
		if x.used && x.slug == slug && x.caller == c.ID && x.peer == peer {
			p = x
			break
		}
	}
	if p != nil {
		p.last = now
	} else {
		for k := range s.pages {
			if !s.pages[k].used {
				p = &s.pages[k]
				break
			}
		}
		if p == nil { // full: the least recently used goes
			p = &s.pages[0]
			for k := 1; k < len(s.pages); k++ {
				if s.pages[k].last < p.last {
					p = &s.pages[k]
				}
			}
		}
		*p = pageSess{used: true, slug: slug, caller: c.ID, peer: peer, born: now, last: now}
		read := s.pageRand
		if read == nil {
			read = func(b []byte) error { _, err := rand.Read(b); return err }
		}
		if err := read(p.tok[:]); err != nil {
			*p = pageSess{}
			return "", refuse("no_address", 0, "")
		}
	}
	return "/apps/" + p.slug + "/" + hex.EncodeToString(p.tok[:]) + "/", nil
}

// PageCount is the live rows after pruning, orb_auth_page_count.
func (s *Session) PageCount() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.pagePrune(s.kms())
	n := 0
	for k := range s.pages {
		if s.pages[k].used {
			n++
		}
	}
	return n
}

// pageOpen is the route: the body as orb_auth_parse_page_open reads it, then Pages (orb_page_has),
// then the open.
func (v *Verifier) pageOpen(c *Caller, r *Request) Answer {
	if e := bodyPre(r); e != nil {
		return answerOf(e)
	}
	f, e := ParseBody(r.Body, "slug")
	if e != nil {
		return answerOf(e)
	}
	slug, ok := f.Str("slug")
	if !ok || !PageSlugOK(slug) {
		return answerOf(refuse("bad_request", 0, ""))
	}
	has := 0
	if v.Pages != nil {
		has = v.Pages(slug)
	}
	switch has {
	case 1:
	case -1:
		a := answerOf(refuse("sd_busy", 0, ""))
		a.Header = map[string]string{"Retry-After": "5"}
		return a
	default:
		return answerOf(refuse("no_page", 0, ""))
	}
	u, e := v.S.PageOpen(c, slug, r.Peer, r.PeerOK)
	if e != nil {
		return answerOf(e)
	}
	return Answer{Status: 200, Body: []byte(`{"url":` + quote(u) + `,"idle_s":` +
		strconv.Itoa(PageIdleMs/1000) + `,"max_s":` + strconv.Itoa(PageMaxMs/1000) + `}`)}
}
