package main

// om-settings (design §2, §4): Orb Manager embeds the orb's own settings page.
//
// The page is served on the editor listener under an origin of its own per board,
// http://<mac12>.orb-settings.localhost:<editorPort>, so it is neither the control origin
// (whose cookie can flash and erase a board) nor an app editor's origin (one DNS label: no
// app can be named into a two-label host). The page's bytes come from whatever answers at
// the orb's address, so the door hands them out under a CSP of their own and with one
// hub-made script in front: the shim that tells the page it is hosted and signs its
// same-origin calls with this origin's credential. The credential is a per-launch, per-MAC
// HMAC under the editor key with a salt of its own, so it is never an editor token, never
// the control token, and a token for orb A is no credential on orb B's Host.
//
// Step 2 is the Host parse, the credential, the headers, the document and its three static
// members; step 3 (design §5) is the relay of /api/v1/*: a written-out allow list pinned to the
// orb's own route table, a guard that dials nothing until every check passed, and re-entry
// into proxyOrb with a request that carries none of the browser's headers.

import (
	"bytes"
	"crypto/hmac"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"html"
	"io"
	"log"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbauth"
)

const (
	// settingsHostSuffix is the family's name: a settings Host is <mac12> + this + :<port>.
	settingsHostSuffix = ".orb-settings.localhost"
	// settingsTokenHeader carries the credential on the page's own calls (the shim's doing).
	settingsTokenHeader = "X-Orb-Settings"
	// settingsTokenQuery carries it on the document load: an iframe src cannot carry a header.
	settingsTokenQuery = "st"
	// settingsMacSalt keeps the settings token's HMAC domain apart from editorMacSalt's, so
	// neither token can ever verify as the other.
	settingsMacSalt = "orb-settings\x00"
	// settingsDocCap bounds the orb's page (138 688 bytes before words when designed).
	settingsDocCap = 1 << 20
	// settingsStaticCap bounds each of the three static members.
	settingsStaticCap = 4 << 20
	// settingsHostedMarker is what a page that knows the hosted mode carries (step 1).
	settingsHostedMarker = `<meta name="orb-hosted" content="1">`
)

// settingsStatics are the page's sub-resources the door relays: all three are open on the
// orb (ORB_AUTH_OPEN) and fetched by tags that cannot carry a header.
var settingsStatics = map[string]bool{
	"/maps.js":              true,
	"/icon.png":             true,
	"/manifest.webmanifest": true,
}

// settingsHostOf reads the board out of a Host header: exactly
// <12 lowercase hex>.orb-settings.localhost:<port>, case folded. Anything else, an app's
// <label>.localhost, the control host, another port, a MAC of another length, is not a
// settings Host and goes on to the editor guard as before.
func settingsHostOf(host string, port int) (string, bool) {
	h := strings.ToLower(host)
	suffix := settingsHostSuffix + ":" + strconv.Itoa(port)
	if !strings.HasSuffix(h, suffix) {
		return "", false
	}
	mac := strings.TrimSuffix(h, suffix)
	if !settingsMACShape(mac) {
		return "", false
	}
	return mac, true
}

// settingsMACShape is exactly 12 characters of [0-9a-f].
func settingsMACShape(mac string) bool {
	if len(mac) != 12 {
		return false
	}
	for i := 0; i < len(mac); i++ {
		if c := mac[i]; !(c >= '0' && c <= '9' || c >= 'a' && c <= 'f') {
			return false
		}
	}
	return true
}

// settingsOrigin is where this hub serves one board's settings page.
func (s *Server) settingsOrigin(mac string) string {
	return "http://" + mac + settingsHostSuffix + ":" + strconv.Itoa(s.editorPort)
}

// settingsToken mints one board's credential for this launch: mac + "." + 32 hex, an HMAC
// over the salted MAC under the editor key, which dies with the process.
func (s *Server) settingsToken(mac string) string {
	m := hmac.New(sha256.New, s.editorKey)
	m.Write([]byte(settingsMacSalt + mac))
	return mac + "." + hex.EncodeToString(m.Sum(nil))[:32]
}

// settingsScoped is the one place a settings token is weighed: the whole token, compared in
// constant time with the one this hub would mint for the Host's MAC. Nothing is parsed out
// of tok, so no dot in it can name another board.
func (s *Server) settingsScoped(tok, mac string) bool {
	if len(s.editorKey) == 0 || tok == "" || mac == "" {
		return false
	}
	return subtle.ConstantTimeCompare([]byte(tok), []byte(s.settingsToken(mac))) == 1
}

// settingsCSP is the policy every response from a settings Host wears (design §4.4): what the
// page needs (Leaflet from unpkg, its map tiles from the hub's own /orb-tiles relay, any
// https map source for Make maps) and nothing that lets it frame, embed, post a form or move its base. The framing
// clause is the editor listener's: only the hub page may show it.
func settingsCSP(controlPort int) string {
	return "default-src 'self'; script-src 'self' 'unsafe-inline' https://unpkg.com; " +
		"style-src 'self' 'unsafe-inline' https://unpkg.com; img-src 'self' data: blob: " +
		"https://unpkg.com; font-src 'self' data:; connect-src 'self' https:; " +
		"worker-src 'self' blob:; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; " +
		editorFrameAncestors(controlPort)
}

// settingsHeaders go on before any route runs, so a refusal wears them too. No cookie is
// ever set on this family.
func (s *Server) settingsHeaders(w http.ResponseWriter) {
	h := w.Header()
	h.Set("Content-Security-Policy", settingsCSP(s.controlPort))
	h.Set("Referrer-Policy", "no-referrer")
	h.Set("X-Content-Type-Options", "nosniff")
	h.Set("Cross-Origin-Resource-Policy", "same-origin")
	h.Set("Cache-Control", "no-store")
}

// boundTo is the reverse of bound: the live grant committed for this board, the most
// recently confirmed one when the board was granted at more than one address. "" when none.
// A grant past its TTL or ceiling does not answer (allowed is the check, and it drops it).
func (g *ipGrants) boundTo(mac string) string {
	if g == nil || mac == "" {
		return ""
	}
	g.mu.Lock()
	var best string
	var at time.Time
	for ip, gr := range g.byIP {
		if gr.mac == mac && (best == "" || gr.at.After(at)) {
			best, at = ip, gr.at
		}
	}
	g.mu.Unlock()
	if best == "" || !g.allowed(best) {
		return ""
	}
	return best
}

// settingsOrb resolves a settings Host's board to the address the hub may dial for it,
// on every request (design §4.5): the live fleet row's address, else the grant bound to
// the MAC; then the dial gate, unchanged; then this hub's pairing, which must be for this
// very board. A pairing at that address for another MAC is a refusal, never a signature
// for the wrong orb. Nothing here dials.
func (s *Server) settingsOrb(mac string) (string, *hubRefusal) {
	ip := ""
	if s.fleet != nil {
		if row, ok := s.fleet.ByMAC(mac); ok && row.IP != "" {
			ip = row.IP
		}
	}
	if ip == "" {
		ip = s.grants.boundTo(mac)
	}
	if ip == "" {
		return "", refuse("hub.refuse.settings-orb-not-found")
	}
	if ok, why := s.mayDialSaid(ip); !ok {
		return "", why
	}
	own, _, paired := s.pairEntry(ip)
	if !paired || own != mac {
		// v1.9.16 bench (step 2 follow-up): Orb Manager said "Pairing needed" after an upgrade
		// while its own store still held this orb's row and the orb still listed it, so the
		// lost link was the address-to-board resolution, not the pairing. Which of its three
		// ways it failed is said once per refusal (never the secret), so the next one is read
		// off the log instead of guessed.
		claims := 0
		if s.fleet != nil {
			claims = len(s.fleet.ClaimedBy(ip))
		}
		s.pairMu.Lock()
		s.loadPairings()
		_, row := s.pairOrbs[mac]
		s.pairMu.Unlock()
		if row { // a hub that never paired is the ordinary case and says nothing
			log.Printf("orb-manager: settings for orb %s at %s: its pairing row is kept but the address does not resolve to it (grant bound to %q, live claims %d, resolved %q)",
				mac, ip, s.grants.bound(ip), claims, own)
		}
		return "", refuse("hub.refuse.settings-unpaired")
	}
	return ip, nil
}

// handleSettingsFrame answers the hub page's question for the Orb settings face: where the
// frame points and with what credential, and whether the page can be shown at all. A
// control route, behind requireControl, and the one door a settings token leaves the hub by.
func (s *Server) handleSettingsFrame(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, hubSay("hub.http.get-only"), http.StatusMethodNotAllowed)
		return
	}
	mac := macBare(r.URL.Query().Get("mac"))
	if !settingsMACShape(mac) {
		s.jsonErrOf(w, refuse("hub.refuse.settings-mac"))
		return
	}
	_, why := s.settingsOrb(mac)
	s.jsonOK(w, map[string]any{"origin": s.settingsOrigin(mac), "token": s.settingsToken(mac), "paired": why == nil})
}

// serveSettings is the whole door for one settings Host. The editor CSP, editorGuard and the
// editor mux never see this request: editorHandler sends it here first.
func (s *Server) serveSettings(w http.ResponseWriter, r *http.Request, mac string) {
	s.settingsHeaders(w)
	p := r.URL.Path
	switch {
	case p == "/":
		if r.Method != http.MethodGet && r.Method != http.MethodHead {
			w.Header().Set("Allow", "GET, HEAD")
			s.settingsPage(w, r, http.StatusMethodNotAllowed, refuse("hub.http.get-only"))
			return
		}
		tok := r.URL.Query().Get(settingsTokenQuery)
		if !s.settingsScoped(tok, mac) {
			s.settingsPage(w, r, http.StatusForbidden,
				refuse("hub.refuse.settings-token-missing", "header", settingsTokenHeader))
			return
		}
		s.settingsDocument(w, r, mac, tok)
	case settingsStatics[p]:
		if r.Method != http.MethodGet && r.Method != http.MethodHead {
			w.Header().Set("Allow", "GET, HEAD")
			settingsRefuse(w, r, http.StatusMethodNotAllowed, refuse("hub.http.get-only"))
			return
		}
		if !s.settingsStaticCredential(r, mac) {
			settingsRefuse(w, r, http.StatusForbidden,
				refuse("hub.refuse.settings-token-missing", "header", settingsTokenHeader))
			return
		}
		s.settingsStatic(w, r, mac, p)
	case strings.HasPrefix(p, "/api/v1/"):
		s.settingsRelay(w, r, mac)
	case strings.HasPrefix(p, tilesPrefix):
		s.settingsTile(w, r, mac)
	default:
		// A path this Host does not serve. 404, not 403: there is no route here to disclose,
		// and nothing dials.
		http.NotFound(w, r)
	}
}

// settingsStaticCredential is editorDocCredential's rule for the three static members: the
// token (query or header), or the browser saying this origin's own page asked, by fetch
// metadata or, with none, by a Referer from this origin.
func (s *Server) settingsStaticCredential(r *http.Request, mac string) bool {
	for _, tok := range []string{r.URL.Query().Get(settingsTokenQuery), r.Header.Get(settingsTokenHeader)} {
		if s.settingsScoped(tok, mac) {
			return true
		}
	}
	site := r.Header.Get("Sec-Fetch-Site")
	if strings.EqualFold(site, "same-origin") {
		return true
	}
	return site == "" && editorRefersFrom(r, s.settingsOrigin(mac))
}

// settingsDocument is design §4.2: resolve, fetch the orb's page under its cap, insist on the
// hosted marker, put the shim first in its head and serve it under this family's headers.
func (s *Server) settingsDocument(w http.ResponseWriter, r *http.Request, mac, tok string) {
	ip, why := s.settingsOrb(mac)
	if why != nil {
		code := http.StatusServiceUnavailable
		if why.Code == "hub.refuse.settings-unpaired" {
			code, why = http.StatusConflict, refuse("hub.settings.pair-first")
		}
		s.settingsPage(w, r, code, why)
		return
	}
	body, resp, err := s.settingsFetch(r, ip, "/", settingsDocCap)
	switch {
	case err == errSettingsOverCap:
		s.settingsPage(w, r, http.StatusBadGateway, refuse("hub.refuse.settings-doc-too-big"))
		return
	case err != nil:
		s.settingsPage(w, r, http.StatusBadGateway, refuse("hub.settings.unreachable", "why", err.Error()))
		return
	case resp.StatusCode != http.StatusOK:
		s.settingsPage(w, r, http.StatusBadGateway, refuse("hub.settings.unreachable", "why", resp.Status))
		return
	case !strings.HasPrefix(strings.ToLower(strings.TrimSpace(resp.Header.Get("Content-Type"))), "text/html"):
		s.settingsPage(w, r, http.StatusBadGateway,
			refuse("hub.settings.unreachable", "why", resp.Status+" "+resp.Header.Get("Content-Type")))
		return
	}
	if !bytes.Contains(body, []byte(settingsHostedMarker)) {
		// A page from before the hosted mode is never run on this origin.
		s.settingsPage(w, r, http.StatusOK, refuse("hub.settings.fw-too-old"))
		return
	}
	look := r.URL.Query().Get("look")
	if look != "light" && look != "dark" {
		look = ""
	}
	out := insertEditorShim(body, settingsShim(tok, look))
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("Content-Length", strconv.Itoa(len(out)))
	w.WriteHeader(http.StatusOK)
	if r.Method != http.MethodHead {
		_, _ = w.Write(out)
	}
}

// settingsStatic relays one static member from the orb under settingsStaticCap.
func (s *Server) settingsStatic(w http.ResponseWriter, r *http.Request, mac, member string) {
	ip, why := s.settingsOrb(mac)
	if why != nil {
		code := http.StatusServiceUnavailable
		if why.Code == "hub.refuse.settings-unpaired" {
			code = http.StatusUnauthorized
			w.Header().Set(settingsPairHeader, "needed")
		}
		settingsRefuse(w, r, code, why)
		return
	}
	body, resp, err := s.settingsFetch(r, ip, member, settingsStaticCap)
	switch {
	case err == errSettingsOverCap:
		settingsRefuse(w, r, http.StatusBadGateway,
			refuse("hub.refuse.page-member-over-cap-by", "size", len(body), "cap", settingsStaticCap))
		return
	case err != nil:
		log.Printf("orb-manager: settings page %s %s: %v", ip, member, err)
		settingsRefuse(w, r, http.StatusBadGateway, refuse("hub.refuse.proxy-orb-unreachable", "ip", ip, "err", netWhy(err)))
		return
	case resp.StatusCode != http.StatusOK:
		settingsRefuse(w, r, http.StatusBadGateway,
			refuse("hub.refuse.page-door-answered", "status", resp.Status, "body", ""))
		return
	}
	ct := resp.Header.Get("Content-Type")
	if ct == "" {
		ct = "application/octet-stream"
	}
	w.Header().Set("Content-Type", ct)
	w.Header().Set("Content-Length", strconv.Itoa(len(body)))
	w.WriteHeader(http.StatusOK)
	if r.Method != http.MethodHead {
		_, _ = w.Write(body)
	}
}

// errSettingsOverCap is an answer past the door's cap: refused, never served truncated.
var errSettingsOverCap = refuse("hub.refuse.settings-doc-too-big")

// settingsFetch GETs one path from the orb through the hub's device transport (which signs
// with this hub's pairing for that address) without following a redirect, under the
// request's context, reading at most limit+1 bytes. Nothing of the browser's request
// (cookie, origin, referer, the settings token) is carried to the orb.
func (s *Server) settingsFetch(r *http.Request, ip, path string, limit int) ([]byte, *http.Response, error) {
	req, err := http.NewRequestWithContext(r.Context(), http.MethodGet, s.deviceURL(ip, path), nil)
	if err != nil {
		return nil, nil, err
	}
	resp, err := s.pageClient().Do(req)
	if err != nil {
		return nil, nil, err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, int64(limit)+1))
	if err != nil {
		return nil, resp, err
	}
	if len(body) > limit {
		return body, resp, errSettingsOverCap
	}
	return body, resp, nil
}

// settingsShim is the first script of the hosted document (design §4.3): it tells the page it
// is hosted, signs the page's same-origin calls with this origin's credential, wears the look
// Orb Manager wears, and tells the hub page when the relay says the pairing is gone. Every
// literal is json.Marshal'd, so neither value can break out of the script.
func settingsShim(tok, look string) []byte {
	tl, err := json.Marshal(tok)
	if err != nil {
		return nil
	}
	if look != "light" && look != "dark" {
		look = ""
	}
	ll, err := json.Marshal(look)
	if err != nil {
		return nil
	}
	return []byte("<script>(function(){var T=" + string(tl) + ",L=" + string(ll) +
		",H='" + settingsTokenHeader + "',O=location.origin,F=window.fetch,X=window.XMLHttpRequest" +
		",XO=X.prototype.open,XS=X.prototype.send;" +
		"window.orbHosted=Object.freeze({v:1,by:\"orb-manager\"});" +
		"if(L){document.documentElement.setAttribute(\"data-theme\",L);}" +
		"window.fetch=function(i,o){var q=new Request(i,o);" +
		"try{if(new URL(q.url,location.href).origin===O)q.headers.set(H,T);}catch(e){}" +
		"return F.call(this,q).then(function(p){try{if(p.headers.get(\"X-Orb-Settings-Pair\")===\"needed\")" +
		"parent.postMessage({orbSettings:\"pair-needed\"},\"*\");}catch(e){}return p;});};" +
		"X.prototype.open=function(m,u){var s=this;try{s.__os=new URL(u,location.href).origin===O;}catch(e){s.__os=false;}" +
		"return XO.apply(s,arguments);};" +
		"X.prototype.send=function(){var s=this;if(s.__os){try{s.setRequestHeader(H,T);}catch(e){}}" +
		"return XS.apply(s,arguments);};})();</script>")
}

// settingsPage is the hub's own one-paragraph page for a document that cannot be served: the
// sentence HTML-escaped, no script, under the family's headers.
func (s *Server) settingsPage(w http.ResponseWriter, r *http.Request, status int, rr *hubRefusal) {
	if status >= 400 {
		log.Printf("orb-manager: settings page %s %s from %s: %d %s", r.Method, r.URL.Path, r.RemoteAddr, status, rr.Code)
	}
	page := "<!doctype html><html><head><meta charset=\"utf-8\"><meta name=\"color-scheme\" content=\"light dark\">" +
		"</head><body><p>" + html.EscapeString(rr.Error()) + "</p></body></html>"
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("Content-Length", strconv.Itoa(len(page)))
	w.WriteHeader(status)
	if r.Method != http.MethodHead {
		_, _ = io.WriteString(w, page)
	}
}

// settingsRefuse answers a static member's refusal in the envelope every refusal of this hub
// carries, whatever the path (rejectAs keeps the envelope for /api/ and /orb/ paths only).
func settingsRefuse(w http.ResponseWriter, r *http.Request, status int, rr *hubRefusal) {
	log.Printf("orb-manager: refused %s %s from %s: %s", r.Method, r.URL.Path, r.RemoteAddr, rr.Error())
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(map[string]any{"ok": false, "error": rr.Error(), "code": rr.Code, "vars": rr.Vars})
}

// --- the relay (step 3, design §5) ------------------------------------------------------

const (
	// settingsPairHeader tells the shim (and through it the hub page) that the relay's
	// answer was a pairing refusal: the hub is not paired, the orb no longer knows it, or
	// the page just removed it.
	settingsPairHeader = "X-Orb-Settings-Pair"
	// settingsPairBodyMax is ORB_AUTH_BODY_MAX (main/net/orb_auth.h): the largest
	// paired/remove body the orb reads, so the largest the relay reads to learn the id.
	settingsPairBodyMax = 512
	// settingsRefusalPeek bounds the 401 body the relay holds to read its code
	// (ORB_AUTH_REFUSAL_MAX is 192).
	settingsRefusalPeek = 4096
)

// settingsRoutes: om-settings-design §5.2's relayed table, path -> methods. Every row is in
// deviceRoutes (security.go) and in main/net/orb_auth.c's ROUTES[] with the class the design
// names; TestSettingsRoutesMatchOrbAuth pins both. The hub is kind manager on the orb, which
// grants it every class but NEVER, so this list is the only narrowing between the page and a
// signed manager: a route is here only because settings.html calls it.
var settingsRoutes = map[string][]string{
	"/api/v1/status":         {http.MethodGet},
	"/api/v1/sd/preview":     {http.MethodGet},
	"/api/v1/home":           {http.MethodGet, http.MethodPost},
	"/api/v1/places":         {http.MethodGet, http.MethodPost},
	"/api/v1/maps/source":    {http.MethodGet, http.MethodPost},
	"/api/v1/sound":          {http.MethodGet, http.MethodPost},
	"/api/v1/units":          {http.MethodGet, http.MethodPost},
	"/api/v1/display":        {http.MethodGet, http.MethodPost},
	"/api/v1/apps":           {http.MethodGet},
	"/api/v1/apps/cfg":       {http.MethodGet, http.MethodPost},
	"/api/v1/apps/settings":  {http.MethodGet},
	"/api/v1/carousel":       {http.MethodGet, http.MethodPost},
	"/api/v1/sd":             {http.MethodGet},
	"/api/v1/sd/ls":          {http.MethodGet},
	"/api/v1/name":           {http.MethodPost},
	"/api/v1/places/maps":    {http.MethodPost},
	"/api/v1/sound/test":     {http.MethodPost},
	"/api/v1/reboot":         {http.MethodPost},
	"/api/v1/studio/check":   {http.MethodPost},
	"/api/v1/studio":         {http.MethodGet, http.MethodPost}, // v1.9.16: the dial's STUDIO MODE switches
	"/api/v1/apps/perms":     {http.MethodGet}, // v1.9.16: each app's permissions, shown and never switched
	"/api/v1/sd/bundle":      {http.MethodPost},
	"/api/v1/sd/delete":      {http.MethodPost},
	"/api/v1/apps/install":   {http.MethodPost},
	"/api/v1/apps/uninstall": {http.MethodPost},
	"/api/v1/apps/clear":     {http.MethodPost},
	"/api/v1/sd/mkdir":       {http.MethodPost},
	"/api/v1/sd/rm":          {http.MethodPost},
	"/api/v1/sd/write":       {http.MethodPost},
	"/api/v1/images/delete":  {http.MethodPost},
	"/api/v1/factory":        {http.MethodPost},
	"/api/v1/factory/wait":   {http.MethodPost},
	"/api/v1/factory/cancel": {http.MethodPost},
	"/api/v1/paired":         {http.MethodGet},
	"/api/v1/paired/remove":  {http.MethodPost},
	// wm-design §2 (wm-4): the invite's three. The mint's answer is rewritten by the
	// relay before the page sees it — §5.3's one special body.
	"/api/v1/pair/invite":        {http.MethodPost},
	"/api/v1/pair/invite/wait":   {http.MethodPost},
	"/api/v1/pair/invite/cancel": {http.MethodPost},
}

// settingsRouteClass is each settingsRoutes row's class in orb_auth.c's ROUTES[], keyed
// "METHOD path". Only TestSettingsRoutesMatchOrbAuth reads it: it is the written-down claim
// the test holds against the C table, so a class the firmware moves fails a hub test.
var settingsRouteClass = map[string]string{
	"GET /api/v1/status":              "ORB_AUTH_OPEN",
	"GET /api/v1/sd/preview":          "ORB_AUTH_READ",
	"GET /api/v1/home":                "ORB_AUTH_READ",
	"GET /api/v1/places":              "ORB_AUTH_READ",
	"GET /api/v1/maps/source":         "ORB_AUTH_READ",
	"GET /api/v1/sound":               "ORB_AUTH_READ",
	"GET /api/v1/units":               "ORB_AUTH_READ",
	"GET /api/v1/display":             "ORB_AUTH_READ",
	"GET /api/v1/apps":                "ORB_AUTH_READ",
	"GET /api/v1/apps/cfg":            "ORB_AUTH_READ",
	"GET /api/v1/apps/settings":       "ORB_AUTH_READ",
	"GET /api/v1/carousel":            "ORB_AUTH_READ",
	"GET /api/v1/sd":                  "ORB_AUTH_READ",
	"GET /api/v1/sd/ls":               "ORB_AUTH_READ",
	"POST /api/v1/name":               "ORB_AUTH_SETTINGS",
	"POST /api/v1/home":               "ORB_AUTH_SETTINGS",
	"POST /api/v1/places":             "ORB_AUTH_SETTINGS",
	"POST /api/v1/places/maps":        "ORB_AUTH_SETTINGS",
	"POST /api/v1/maps/source":        "ORB_AUTH_SETTINGS",
	"POST /api/v1/sound":              "ORB_AUTH_SETTINGS",
	"POST /api/v1/sound/test":         "ORB_AUTH_SETTINGS",
	"POST /api/v1/units":              "ORB_AUTH_SETTINGS",
	"POST /api/v1/display":            "ORB_AUTH_SETTINGS",
	"POST /api/v1/carousel":           "ORB_AUTH_SETTINGS",
	"POST /api/v1/apps/cfg":           "ORB_AUTH_SETTINGS",
	"POST /api/v1/reboot":             "ORB_AUTH_SETTINGS",
	"POST /api/v1/studio/check":       "ORB_AUTH_SETTINGS",
	"GET /api/v1/studio":              "ORB_AUTH_READ",
	"POST /api/v1/studio":             "ORB_AUTH_SETTINGS",
	"GET /api/v1/apps/perms":          "ORB_AUTH_READ",
	"POST /api/v1/sd/bundle":          "ORB_AUTH_THEMES",
	"POST /api/v1/sd/delete":          "ORB_AUTH_THEMES",
	"POST /api/v1/apps/install":       "ORB_AUTH_APPS",
	"POST /api/v1/apps/uninstall":     "ORB_AUTH_APPS",
	"POST /api/v1/apps/clear":         "ORB_AUTH_APPS",
	"POST /api/v1/sd/mkdir":           "ORB_AUTH_FILES",
	"POST /api/v1/sd/rm":              "ORB_AUTH_FILES",
	"POST /api/v1/sd/write":           "ORB_AUTH_FILES",
	"POST /api/v1/images/delete":      "ORB_AUTH_FILES",
	"POST /api/v1/factory":            "ORB_AUTH_RESET",
	"POST /api/v1/factory/wait":       "ORB_AUTH_RESET",
	"POST /api/v1/factory/cancel":     "ORB_AUTH_RESET",
	"GET /api/v1/paired":              "ORB_AUTH_PAIRADMIN",
	"POST /api/v1/paired/remove":      "ORB_AUTH_PAIRADMIN",
	"POST /api/v1/pair/invite":        "ORB_AUTH_PAIRADMIN",
	"POST /api/v1/pair/invite/wait":   "ORB_AUTH_PAIRADMIN",
	"POST /api/v1/pair/invite/cancel": "ORB_AUTH_PAIRADMIN",
}

// settingsRelayed is the allow list's one question: this exact path with this method.
func settingsRelayed(path, method string) bool {
	for _, m := range settingsRoutes[path] {
		if m == method {
			return true
		}
	}
	return false
}

// settingsSameOriginOnly is §5.1 steps 2 and 3: the browser's fetch metadata, when it sent
// any, says the call came from this very origin, and an Origin, when present, is exactly this
// board's settings origin. A header sent twice or sent empty is not "absent".
func (s *Server) settingsSameOriginOnly(r *http.Request, mac string) bool {
	if v, has := r.Header["Sec-Fetch-Site"]; has && (len(v) != 1 || v[0] != "same-origin") {
		return false
	}
	if v, has := r.Header["Origin"]; has && (len(v) != 1 || v[0] != s.settingsOrigin(mac)) {
		return false
	}
	return true
}

// settingsRelay is GET|POST /api/v1/<route> on a settings Host (design §5). Every check runs
// before anything dials; the request that reaches proxyOrb is a clone holding the route, the
// query, the body and its Content-Type and no other header the browser sent, so the orb sees
// the hub's signature and nothing of the page's (cookie, origin, referer, the credential).
// proxyOrb's own gates (mayDialSaid, routeAllowed, the caps, the lane) then run as for any
// /orb/ call. This file never writes an Access-Control-* header: no preflight is answered.
func (s *Server) settingsRelay(w http.ResponseWriter, r *http.Request, mac string) {
	if r.Method != http.MethodGet && r.Method != http.MethodPost {
		w.Header().Set("Allow", "GET, POST")
		reject(w, r, http.StatusMethodNotAllowed, refuse("hub.http.get-or-post"))
		return
	}
	if !s.settingsSameOriginOnly(r, mac) {
		reject(w, r, http.StatusForbidden, refuse("hub.refuse.settings-cross-origin"))
		return
	}
	// The header only: the query's st is the document's credential, and a navigation to an
	// API URL (which cannot carry a header) must not be one.
	if !s.settingsScoped(r.Header.Get(settingsTokenHeader), mac) {
		reject(w, r, http.StatusForbidden,
			refuse("hub.refuse.settings-token-missing", "header", settingsTokenHeader))
		return
	}
	if r.URL.RawPath != "" || !settingsRelayed(r.URL.Path, r.Method) {
		reject(w, r, http.StatusForbidden,
			refuse("hub.refuse.settings-route-not-relayed", "method", r.Method, "route", r.URL.EscapedPath()))
		return
	}
	ip, why := s.settingsOrb(mac)
	if why != nil {
		switch why.Code {
		case "hub.refuse.settings-unpaired":
			w.Header().Set(settingsPairHeader, "needed")
			reject(w, r, http.StatusUnauthorized, why)
		case "hub.refuse.settings-orb-not-found":
			reject(w, r, http.StatusServiceUnavailable, why)
		default:
			// mayDialSaid's refusal (the address is no longer this board's, -only-orb):
			// the same 403 proxyOrb answers it with.
			reject(w, r, http.StatusForbidden, why)
		}
		return
	}
	rec := &settingsRelayWriter{w: w, s: s, r: r, mac: mac}
	body := r.Body
	length := r.ContentLength
	if r.Method == http.MethodPost && r.URL.Path == "/api/v1/paired/remove" {
		raw, rerr := io.ReadAll(io.LimitReader(r.Body, settingsPairBodyMax+1))
		if rerr != nil {
			reject(w, r, http.StatusBadGateway, refuse("hub.refuse.proxy-body-unread", "err", rerr.Error()))
			return
		}
		if len(raw) > settingsPairBodyMax {
			reject(w, r, http.StatusRequestEntityTooLarge, refuse("hub.refuse.proxy-body-over-cap"))
			return
		}
		var said struct {
			ID string `json:"id"`
		}
		// The hub's own caller id, read before the dial: after a 200 the orb no longer
		// knows it, and the row is what this relay drops then. A body that does not parse
		// is still the orb's to refuse; it just cannot be the hub's own removal.
		if json.Unmarshal(raw, &said) == nil && said.ID != "" {
			if own, row, paired := s.pairEntry(ip); paired && own == mac && row.ID == said.ID {
				rec.removeOwn = said.ID
			}
		}
		body, length = io.NopCloser(bytes.NewReader(raw)), int64(len(raw))
	}
	// wm-design §2.5/§5.3 (wm-4): a mint through this door is the hub asking its own
	// orb for an invite. The caller id and secret that open the answer are read BEFORE
	// the dial, for the same reason paired/remove reads its id first: after a 200 the
	// orb no longer knows what it handed out. No row, no unwrap key — and an orb with
	// no row behind it answers the mint 401 for itself.
	if r.Method == http.MethodPost && r.URL.Path == "/api/v1/pair/invite" {
		if _, row, paired := s.pairEntry(ip); paired && row.ID != "" && row.Secret != "" {
			rec.mintID, rec.mintSecret = row.ID, row.Secret
		}
	}
	r2 := r.Clone(r.Context())
	r2.URL.Path = "/orb/" + ip + r.URL.Path
	r2.URL.RawPath = ""
	r2.Header = http.Header{}
	if ct := r.Header.Get("Content-Type"); ct != "" {
		r2.Header.Set("Content-Type", ct)
	}
	r2.Body, r2.ContentLength = body, length
	s.proxyOrb(rec, r2)
	rec.finish()
}

// settingsPairRefusal reads a held 401 body the way tabs.js's pairRefused reads a sentence:
// the orb's code unpaired, or either sentence that means the orb does not know this hub.
func settingsPairRefusal(body []byte) bool {
	var said struct {
		Code  string `json:"code"`
		Error string `json:"error"`
	}
	if json.Unmarshal(body, &said) != nil {
		return false
	}
	return said.Code == "unpaired" ||
		strings.Contains(said.Error, "pair with this orb first") ||
		strings.Contains(said.Error, "has a new owner since this was paired")
}

// settingsRelayWriter is the relay's ResponseWriter around proxyOrb (design §5.3). It folds
// two answers and passes every other one through as proxyOrb writes it, streaming and under
// proxyOrb's caps:
//
//   - a 401 is held (up to settingsRefusalPeek bytes) so its code can be read, then written
//     unchanged, with the pair header when it is a pairing refusal;
//   - a 200 to a paired/remove of the hub's own caller drops the hub's row before the status
//     goes out, and says so with the pair header; a row that cannot be dropped turns the
//     answer into the hub's 500;
//   - a 200 to a pair/invite from this hub is held (up to settingsPairBodyMax bytes — the
//     orb's own mint frame) and rewritten: §5.3's answer, with the invite opened and the
//     wrapped bytes, the nonce and the envelope gone. Anything unreadable is the hub's 502.
type settingsRelayWriter struct {
	w          http.ResponseWriter
	s          *Server
	r          *http.Request
	mac        string
	removeOwn  string // the hub's own caller id when this request removes it
	mintID     string // the hub's own caller id when this request mints an invite
	mintSecret string // the hub's pairing secret that opens the mint's answer
	mintNonce  string // the X-Orb-Nonce the orb echoed on that 200 (wm-design §2.1): the wrap's nonce
	mintHold   bool   // a 200 mint answer being read before it is rewritten
	mintBad    bool   // the mint answer overflowed the cap: there is nothing to read
	status     int
	held       bool   // a 401 being read before it is written
	buf        []byte // the held body
	dropped    bool   // the orb's answer was replaced; its body goes nowhere
}

func (x *settingsRelayWriter) Header() http.Header { return x.w.Header() }

func (x *settingsRelayWriter) WriteHeader(code int) {
	if x.status != 0 {
		return
	}
	x.status = code
	switch {
	case code == http.StatusUnauthorized:
		x.held = true
		return
	case code == http.StatusOK && x.mintID != "":
		// Held like a refusal, but rewritten instead of passed: the status is not
		// written until answerInvite knows what this body is.
		// wm-design §2.1: the orb echoes the nonce it unwrapped with as a response
		// header; it is taken here and never passed to the page.
		x.mintNonce = x.w.Header().Get("X-Orb-Nonce")
		x.w.Header().Del("X-Orb-Nonce")
		x.mintHold = true
		return
	case code == http.StatusOK && x.removeOwn != "":
		if err := x.s.forgetOwnPairing(x.mac, x.removeOwn); err != nil {
			log.Printf("orb-manager: the orb %s removed this hub's caller %s through its settings page, "+
				"and the hub could not drop its row: %v", x.mac, x.removeOwn, err)
			x.dropped = true
			x.w.Header().Del("Content-Type")
			reject(x.w, x.r, http.StatusInternalServerError,
				refuse("hub.refuse.pair-forget-not-written", "why", sayable(err)))
			return
		}
		x.w.Header().Set(settingsPairHeader, "needed")
	}
	x.w.WriteHeader(code)
}

func (x *settingsRelayWriter) Write(b []byte) (int, error) {
	if x.status == 0 {
		x.WriteHeader(http.StatusOK)
	}
	switch {
	case x.dropped:
		return len(b), nil
	case x.mintHold && len(x.buf)+len(b) <= settingsPairBodyMax:
		x.buf = append(x.buf, b...)
		return len(b), nil
	case x.mintHold:
		// Longer than the orb's own mint frame can be: whatever this is, it is not
		// an invite answer, and the bytes it holds are not owed to anyone.
		x.mintHold = false
		x.mintBad = true
		x.buf = nil
		return len(b), nil
	case x.held && len(x.buf)+len(b) <= settingsRefusalPeek:
		x.buf = append(x.buf, b...)
		return len(b), nil
	case x.held:
		// Longer than any refusal the orb writes: not one to read, so it goes on as sent.
		x.held = false
		x.w.WriteHeader(http.StatusUnauthorized)
		if _, err := x.w.Write(x.buf); err != nil {
			return 0, err
		}
		x.buf = nil
	}
	return x.w.Write(b)
}

// finish writes a held answer once proxyOrb is done with it.
func (x *settingsRelayWriter) finish() {
	if x.mintHold || x.mintBad {
		x.mintHold = false
		if x.mintBad {
			x.refuseInviteUnreadable()
			return
		}
		x.answerInvite()
		return
	}
	if !x.held {
		return
	}
	x.held = false
	if settingsPairRefusal(x.buf) {
		x.w.Header().Set(settingsPairHeader, "needed")
	}
	x.w.WriteHeader(http.StatusUnauthorized)
	_, _ = x.w.Write(x.buf)
}

// refuseInviteUnreadable is wm-design §5.3's failure arm: the mint dialed, answered
// something the relay cannot read as an invite answer, and the hub will not hand a
// page either half a secret or the orb's wrapped bytes in their place.
func (x *settingsRelayWriter) refuseInviteUnreadable() {
	reject(x.w, x.r, http.StatusBadGateway, refuse("hub.refuse.settings-invite-unreadable"))
}

// answerInvite is wm-design §2.1's last step and §5.3's one rewritten body: the
// orb's wrapped invite, opened with this hub's own pairing secret over the id and
// the nonce the request it just signed carried, and the page's answer — id, invite,
// expires — written in its place. The wrapped bytes are not in the page's answer,
// not in the hub's log, and not kept: an invite lives once here. A body that does
// not parse, an id that is not this hub's, a nonce or envelope of the wrong shape,
// or a secret this hub no longer holds are all the same 502: the relay's only
// honest sentence about an answer it cannot read.
func (x *settingsRelayWriter) answerInvite() {
	// The firmware's answer exactly (orb_auth_invite_mint): {"id":<the invite's own id>,
	// "wrapped","expires"}, with the nonce in the X-Orb-Nonce header, never in the body.
	var said struct {
		Wrapped string `json:"wrapped"`
		ID      string `json:"id"`
		Expires int64  `json:"expires"`
	}
	secret, serr := hex.DecodeString(x.mintSecret)
	if json.Unmarshal(x.buf, &said) != nil || serr != nil || said.Expires <= 0 ||
		hexLen(said.ID, 16) != nil || hexLen(said.Wrapped, 32) != nil || hexLen(x.mintNonce, 32) != nil {
		x.refuseInviteUnreadable()
		return
	}
	wrapped, werr := hex.DecodeString(said.Wrapped)
	id, ierr := hex.DecodeString(said.ID)
	if werr != nil || ierr != nil {
		x.refuseInviteUnreadable()
		return
	}
	invite := orbauth.Unwrap16(wrapped, secret, id, []byte(x.mintNonce))
	allZero := true
	for _, b := range invite {
		if b != 0 {
			allZero = false
			break
		}
	}
	if allZero { // the one invite that cannot be an invite: §5's low-order-key rule
		x.refuseInviteUnreadable()
		return
	}
	x.w.Header().Set("Content-Type", "application/json")
	x.w.WriteHeader(http.StatusOK)
	body, err := json.Marshal(map[string]any{"id": said.ID, "invite": hex.EncodeToString(invite),
		"expires": said.Expires})
	if err != nil { // map[string]string cannot fail to marshal; kept honest anyway
		x.refuseInviteUnreadable()
		return
	}
	_, _ = x.w.Write(body)
}
