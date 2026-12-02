package main

// om-settings step 2 (design §2, §4, §8): the settings origin, its credential and the
// document door. The tests drive s.editorHandler() directly with a Host named by hand, the
// way pageproxy_test.go drives the page doors, against an httptest orb that counts every
// dial: half the claims here are about a board that was NOT asked.

import (
	"bytes"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfleet"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

const (
	settingsTestMAC   = "aabbccddeeff"
	settingsOtherMAC  = "112233445566"
	settingsTestCalID = "5e77196500000001"
)

// settingsFakeDoc is a page as step 1's settings.html starts: the marker first in its head.
const settingsFakeDoc = "<!doctype html>\n<html lang=\"en\"><head>\n" + settingsHostedMarker +
	"\n<meta charset=\"utf-8\"><title>orb</title></head><body>the orb's own settings page</body></html>"

// settingsFake is the board: its page at /, the three statics, and a count of every request
// the hub made with the headers it carried.
type settingsFake struct {
	mu      sync.Mutex
	dials   int
	seen    []http.Header
	doc     []byte
	docType string
	status  int
	statics map[string][]byte
	srv     *httptest.Server
	// the relay half (step 3): every /api/v1/ request, and answers programmed by path
	api     []settingsSeen
	answers map[string]settingsAnswer
}

// settingsSeen is one /api/v1/ request as the board received it.
type settingsSeen struct {
	method, path, query string
	header              http.Header
	bodyLen             int64
}

// settingsAnswer is a programmed answer for one path: status, type and body (or size bytes
// of 'x'), after delay; hang answers nothing until the hub hangs up.
type settingsAnswer struct {
	status int
	ctype  string
	body   []byte
	size   int
	delay  time.Duration
	hang   bool
}

func newSettingsFake() *settingsFake {
	return &settingsFake{
		doc: []byte(settingsFakeDoc), docType: "text/html; charset=utf-8", status: http.StatusOK,
		statics: map[string][]byte{
			"/maps.js":              []byte("window.orbMaps=1;"),
			"/icon.png":             []byte("\x89PNG\r\n\x1a\nicon"),
			"/manifest.webmanifest": []byte(`{"name":"orb"}`),
		},
	}
}

func (f *settingsFake) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	f.dials++
	f.seen = append(f.seen, r.Header.Clone())
	doc, typ, st := f.doc, f.docType, f.status
	b, isStatic := f.statics[r.URL.Path]
	f.mu.Unlock()
	switch {
	case r.URL.Path == "/":
		w.Header().Set("Content-Type", typ)
		w.WriteHeader(st)
		_, _ = w.Write(doc)
	case isStatic:
		ct := "application/javascript"
		switch {
		case strings.HasSuffix(r.URL.Path, ".png"):
			ct = "image/png"
		case strings.HasSuffix(r.URL.Path, ".webmanifest"):
			ct = "application/manifest+json"
		}
		w.Header().Set("Content-Type", ct)
		_, _ = w.Write(b)
	case strings.HasPrefix(r.URL.Path, "/api/v1/"):
		f.answerAPI(w, r)
	default:
		http.NotFound(w, r)
	}
}

// answerAPI echoes what arrived (method, path, query, headers, body length) unless the path
// has a programmed answer.
func (f *settingsFake) answerAPI(w http.ResponseWriter, r *http.Request) {
	n, _ := io.Copy(io.Discard, r.Body)
	f.mu.Lock()
	f.api = append(f.api, settingsSeen{method: r.Method, path: r.URL.Path, query: r.URL.RawQuery, header: r.Header.Clone(), bodyLen: n})
	a, programmed := f.answers[r.URL.Path]
	f.mu.Unlock()
	if !programmed {
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{"method": r.Method, "path": r.URL.Path,
			"query": r.URL.RawQuery, "bodylen": n, "headers": r.Header})
		return
	}
	if a.hang {
		select {
		case <-r.Context().Done():
		case <-time.After(20 * time.Second):
		}
		return
	}
	if a.delay > 0 {
		time.Sleep(a.delay)
	}
	if a.ctype == "" {
		a.ctype = "application/json"
	}
	if a.status == 0 {
		a.status = http.StatusOK
	}
	w.Header().Set("Content-Type", a.ctype)
	w.WriteHeader(a.status)
	if a.size > 0 {
		_, _ = w.Write(bytes.Repeat([]byte("x"), a.size))
		return
	}
	_, _ = w.Write(a.body)
}

// apiCount is the number of /api/v1/ requests the board received.
func (f *settingsFake) apiCount() int {
	f.mu.Lock()
	defer f.mu.Unlock()
	return len(f.api)
}

func (f *settingsFake) program(path string, a settingsAnswer) {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.answers == nil {
		f.answers = map[string]settingsAnswer{}
	}
	f.answers[path] = a
}

func (f *settingsFake) count() int {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.dials
}

type settingsHub struct {
	s      *Server
	fake   *settingsFake
	ip     string
	secret []byte
}

// settingsHubWith is a hub granted the fake's address for settingsTestMAC, its signer the
// real pairingFor, and (paired) a pairing row for that MAC in a temp pairings.json.
func settingsHubWith(t *testing.T, f *settingsFake, paired bool) *settingsHub {
	t.Helper()
	f.srv = httptest.NewServer(f)
	t.Cleanup(f.srv.Close)
	s := newHub()
	host, port, err := net.SplitHostPort(strings.TrimPrefix(f.srv.URL, "http://"))
	if err != nil {
		t.Fatal(err)
	}
	s.device.DevicePort = port
	s.grants.learnAs(host, settingsTestMAC)
	s.pairPath = filepath.Join(t.TempDir(), "pairings.json")
	secret := make([]byte, 32)
	if _, err := rand.Read(secret); err != nil {
		t.Fatal(err)
	}
	if paired {
		file := pairingsFile{Version: 1, Orbs: map[string]pairedOrb{
			settingsTestMAC: {ID: settingsTestCalID, Secret: hex.EncodeToString(secret), Name: "Orb Manager"},
		}}
		raw, _ := json.Marshal(file)
		if err := os.WriteFile(s.pairPath, raw, 0o600); err != nil {
			t.Fatal(err)
		}
	}
	orbnet.SetSigner(s.pairingFor)
	t.Cleanup(func() { orbnet.SetSigner(nil) })
	return &settingsHub{s: s, fake: f, ip: host, secret: secret}
}

func settingsHostFor(s *Server, mac string) string {
	return mac + settingsHostSuffix + ":" + strconv.Itoa(s.editorPort)
}

// settingsCall is one request to a settings Host on the editor listener.
func settingsCall(s *Server, mac, method, target string, hdr map[string]string) *httptest.ResponseRecorder {
	req := httptest.NewRequest(method, target, nil)
	req.Host = settingsHostFor(s, mac)
	for k, v := range hdr {
		req.Header.Set(k, v)
	}
	rec := httptest.NewRecorder()
	s.editorHandler().ServeHTTP(rec, req)
	return rec
}

func (h *settingsHub) doc(look string) *httptest.ResponseRecorder {
	target := "/?st=" + h.s.settingsToken(settingsTestMAC)
	if look != "" {
		target += "&look=" + look
	}
	return settingsCall(h.s, settingsTestMAC, http.MethodGet, target,
		map[string]string{"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Dest": "iframe"})
}

// settingsWantHeaders is design §4.4 on one response.
func settingsWantHeaders(t *testing.T, s *Server, rec *httptest.ResponseRecorder, what string) {
	t.Helper()
	want := map[string]string{
		"Content-Security-Policy":      settingsCSP(s.controlPort),
		"Referrer-Policy":              "no-referrer",
		"X-Content-Type-Options":       "nosniff",
		"Cross-Origin-Resource-Policy": "same-origin",
		"Cache-Control":                "no-store",
	}
	for k, v := range want {
		if got := rec.Header().Get(k); got != v {
			t.Errorf("%s: %s = %q, want %q", what, k, got, v)
		}
	}
	if c := rec.Header().Values("Set-Cookie"); len(c) != 0 {
		t.Errorf("%s set a cookie: %v", what, c)
	}
}

func TestSettingsHostOf(t *testing.T) {
	const ep = 3781
	for _, c := range []struct {
		host string
		mac  string
		ok   bool
	}{
		{"aabbccddeeff.orb-settings.localhost:3781", "aabbccddeeff", true},
		{"AABBCCDDEEFF.ORB-SETTINGS.LOCALHOST:3781", "aabbccddeeff", true},
		{"aabbccddeeff.orb-settings.localhost:3780", "", false},
		{"aabbccddeeff.orb-settings.localhost", "", false},
		{"aabbccddeef.orb-settings.localhost:3781", "", false},
		{"aabbccddeeff0.orb-settings.localhost:3781", "", false},
		{"aabbccddeefg.orb-settings.localhost:3781", "", false},
		{"aa:bb:cc:dd:ee:ff.orb-settings.localhost:3781", "", false},
		{"x.aabbccddeeff.orb-settings.localhost:3781", "", false},
		{".orb-settings.localhost:3781", "", false},
		{"orb-settings.localhost:3781", "", false},
		{"clock.localhost:3781", "", false},
		{"127.0.0.1:3780", "", false},
		{"localhost:3780", "", false},
		{"aabbccddeeff.orb-settings.localhost.evil.example:3781", "", false},
	} {
		mac, ok := settingsHostOf(c.host, ep)
		if mac != c.mac || ok != c.ok {
			t.Errorf("settingsHostOf(%q) = %q, %v; want %q, %v", c.host, mac, ok, c.mac, c.ok)
		}
	}
	s := newHub()
	if got, want := s.settingsOrigin(settingsTestMAC), "http://aabbccddeeff.orb-settings.localhost:"+strconv.Itoa(s.editorPort); got != want {
		t.Errorf("settingsOrigin = %q, want %q", got, want)
	}
}

// A settings Host never reaches an editor route, and every other Host is answered as before.
func TestSettingsDispatchBeforeEditorGuard(t *testing.T) {
	s, _, _, orb := fakeOrbHubWith(t, orbfake.New())
	before := len(orb.Calls())
	for _, p := range []string{
		"/editor/hub/clock/", "/editor/127.0.0.1/clock/index.html", "/runtime/maps@1/orbmap.js",
		"/api/library/entries?app=clock", "/apps/127.0.0.1/gallery/", "/pageapi/127.0.0.1/gallery/x",
		"/orb/127.0.0.1/api/v1/home", "/api/v1/status", "/api/v1/", "/foo", "//api/v1/status",
	} {
		rec := settingsCall(s, settingsTestMAC, http.MethodGet, p, map[string]string{
			editorTokenHeader: s.editorToken("clock"), "Sec-Fetch-Site": "same-origin",
		})
		// /api/v1/ is the relay's (step 3), and the editor token is no credential there.
		want := http.StatusNotFound
		if strings.HasPrefix(p, "/api/v1/") {
			want = http.StatusForbidden
		}
		if rec.Code != want {
			t.Errorf("GET %s on a settings Host: status %d body %.200s, want %d", p, rec.Code, rec.Body, want)
		}
		settingsWantHeaders(t, s, rec, "GET "+p)
	}
	if after := len(orb.Calls()); after != before {
		t.Errorf("the orb saw %d calls from a settings Host's 404s, want none", after-before)
	}
	// Every other Host: the editor guard and its policy, exactly as before.
	for _, c := range []struct {
		host string
		path string
		code int
	}{
		{"evil.example:" + strconv.Itoa(s.editorPort), "/editor/hub/clock/", http.StatusMisdirectedRequest},
		{"x.y.localhost:" + strconv.Itoa(s.editorPort), "/editor/hub/clock/", http.StatusMisdirectedRequest},
		{settingsTestMAC + settingsHostSuffix + ":" + strconv.Itoa(s.controlPort), "/", http.StatusMisdirectedRequest},
		{"aabbccddeef" + settingsHostSuffix + ":" + strconv.Itoa(s.editorPort), "/", http.StatusMisdirectedRequest},
		{"clock.localhost:" + strconv.Itoa(s.editorPort), "/editor/hub/clock/", http.StatusForbidden},
		{"clock.localhost:" + strconv.Itoa(s.editorPort), "/", http.StatusNotFound},
	} {
		req := httptest.NewRequest(http.MethodGet, c.path, nil)
		req.Host = c.host
		rec := httptest.NewRecorder()
		s.editorHandler().ServeHTTP(rec, req)
		if rec.Code != c.code {
			t.Errorf("GET %s on %s: status %d body %.200s, want %d", c.path, c.host, rec.Code, rec.Body, c.code)
		}
		if got := rec.Header().Get("Content-Security-Policy"); got != s.editorCSP(false) {
			t.Errorf("GET %s on %s wears %q, want the editor policy", c.path, c.host, got)
		}
	}
	// A known editor request still answers as it did: the editor API with its own token.
	if rec := gateEditorCall(t, s, "clock", http.MethodGet, "/api/library/entries?app=clock", nil, nil); rec.Code == http.StatusForbidden || rec.Code == http.StatusNotFound {
		t.Errorf("the editor API on its own Host with its own token: status %d body %.200s", rec.Code, rec.Body)
	}
}

func TestSettingsTokenScopes(t *testing.T) {
	s := newHub()
	a := s.settingsToken(settingsTestMAC)
	if !strings.HasPrefix(a, settingsTestMAC+".") || len(a) != 12+1+32 {
		t.Fatalf("settingsToken = %q, want <mac>.<32 hex>", a)
	}
	if !s.settingsScoped(a, settingsTestMAC) {
		t.Fatal("a board's own token does not open its own Host")
	}
	if s.settingsScoped(a, settingsOtherMAC) {
		t.Error("orb A's token opened orb B's Host")
	}
	if s.settingsScoped(settingsOtherMAC+a[12:], settingsOtherMAC) {
		t.Error("orb A's signature under orb B's MAC opened orb B's Host")
	}
	if s.settingsScoped(a+"0", settingsTestMAC) || s.settingsScoped(a[:len(a)-1], settingsTestMAC) || s.settingsScoped("", settingsTestMAC) {
		t.Error("a mangled or empty token opened a Host")
	}
	// An editor token for any slug, including one spelled like the MAC, is no settings token.
	for _, slug := range []string{"clock", settingsTestMAC, "gallery"} {
		if s.settingsScoped(s.editorToken(slug), settingsTestMAC) {
			t.Errorf("the editor token for %q opened a settings Host", slug)
		}
	}
	// A settings token is no editor token on an app Host, the MAC-named label included.
	for _, label := range []string{settingsTestMAC, "clock"} {
		if _, ok := s.editorScoped(a, label); ok {
			t.Errorf("a settings token scoped an editor request on %s.localhost", label)
		}
	}
	// No key, no credential.
	other := newHub()
	other.editorKey = nil
	if other.settingsScoped(other.settingsToken(settingsTestMAC), settingsTestMAC) {
		t.Error("a hub with no editor key honoured a settings token")
	}
	// Another launch's key mints another token.
	if newHub().settingsToken(settingsTestMAC) == a {
		t.Error("two launches minted the same settings token")
	}
	// On the door: a settings token on an app Host, an editor token on a settings Host.
	h := settingsHubWith(t, newSettingsFake(), true)
	rec := settingsCall(h.s, settingsTestMAC, http.MethodGet, "/?st="+h.s.editorToken(settingsTestMAC), nil)
	if rec.Code != http.StatusForbidden {
		t.Errorf("an editor token as ?st=: status %d, want 403", rec.Code)
	}
	req := httptest.NewRequest(http.MethodGet, "/api/library/entries?app=clock", nil)
	req.Host = "clock.localhost:" + strconv.Itoa(h.s.editorPort)
	req.Header.Set(editorTokenHeader, h.s.settingsToken(settingsTestMAC))
	req.Header.Set("Sec-Fetch-Site", "same-origin")
	got := httptest.NewRecorder()
	h.s.editorHandler().ServeHTTP(got, req)
	if got.Code != http.StatusForbidden {
		t.Errorf("a settings token on an app Host: status %d body %.200s, want 403", got.Code, got.Body)
	}
}

// H3 (credential half): requireControl refuses the settings credential on every control route.
func TestSettingsControlRefusesItsToken(t *testing.T) {
	s, ip, _, orb := fakeOrbHubWith(t, orbfake.New())
	tok := s.settingsToken(settingsTestMAC)
	before := len(orb.Calls())
	for _, c := range gateControlRoutes(t, ip) {
		what := c.method + " " + c.path
		hdr := map[string]string{tokenHeader: s.token, "Cookie": tokenCookie + "=" + s.token, settingsTokenHeader: tok}
		gateRefused(t, gateControlCall(t, s, c.method, c.path, []byte(`{}`), hdr),
			http.StatusForbidden, "orb settings credential is not a control credential", what+" with the settings header")
		sep := "?"
		if strings.Contains(c.path, "?") {
			sep = "&"
		}
		q := gateControlCall(t, s, c.method, c.path+sep+settingsTokenQuery+"="+tok, []byte(`{}`),
			map[string]string{tokenHeader: s.token})
		gateRefused(t, q, http.StatusForbidden, "orb settings credential is not a control credential", what+" with ?st=")
		// reject answers the envelope (with the code) on /api/ and /orb/, plain English elsewhere
		if !strings.HasPrefix(c.path, "/runtime/") && !strings.Contains(q.Body.String(), `"hub.refuse.settings-token-is-not-control"`) {
			t.Errorf("%s with ?st=: body %.200s, want the code", what, q.Body)
		}
	}
	if after := len(orb.Calls()); after != before {
		t.Errorf("the orb saw %d calls across the control routes with a settings credential, want none", after-before)
	}
}

// settingsFrame decodes the control route's answer.
func settingsFrame(t *testing.T, rec *httptest.ResponseRecorder) (origin, token string, paired bool) {
	t.Helper()
	var out struct {
		OK   bool `json:"ok"`
		Data struct {
			Origin string `json:"origin"`
			Token  string `json:"token"`
			Paired *bool  `json:"paired"`
		} `json:"data"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &out); err != nil || !out.OK || out.Data.Paired == nil {
		t.Fatalf("settings-frame: status %d body %.300s (%v)", rec.Code, rec.Body, err)
	}
	return out.Data.Origin, out.Data.Token, *out.Data.Paired
}

func TestSettingsFrameRoute(t *testing.T) {
	h := settingsHubWith(t, newSettingsFake(), true)
	for _, spelled := range []string{settingsTestMAC, "AA:BB:CC:DD:EE:FF", "aa-bb-cc-dd-ee-ff"} {
		rec := controlGet(t, h.s, http.MethodGet, "/api/orb/settings-frame?mac="+spelled, true, nil)
		origin, tok, paired := settingsFrame(t, rec)
		if origin != h.s.settingsOrigin(settingsTestMAC) || tok != h.s.settingsToken(settingsTestMAC) || !paired {
			t.Errorf("mac=%s: origin %q token %q paired %v", spelled, origin, tok, paired)
		}
	}
	// A board this hub is not paired with (and one it cannot find) answers paired: false.
	_, tok, paired := settingsFrame(t, controlGet(t, h.s, http.MethodGet, "/api/orb/settings-frame?mac="+settingsOtherMAC, true, nil))
	if paired || tok != h.s.settingsToken(settingsOtherMAC) {
		t.Errorf("an unknown board: token %q paired %v, want its own token and false", tok, paired)
	}
	u := settingsHubWith(t, newSettingsFake(), false)
	if _, _, paired := settingsFrame(t, controlGet(t, u.s, http.MethodGet, "/api/orb/settings-frame?mac="+settingsTestMAC, true, nil)); paired {
		t.Error("an unpaired hub answered paired: true")
	}
	for _, bad := range []string{"", "aabbccddee", "aabbccddeeff00", "aabbccddeefg", "../../etc", "aabbccddeeff.orb-settings.localhost"} {
		rec := controlGet(t, h.s, http.MethodGet, "/api/orb/settings-frame?mac="+bad, true, nil)
		if rec.Code != http.StatusBadRequest || !strings.Contains(rec.Body.String(), `"hub.refuse.settings-mac"`) {
			t.Errorf("mac=%q: status %d body %.200s, want 400 settings-mac", bad, rec.Code, rec.Body)
		}
	}
	if rec := controlGet(t, h.s, http.MethodPost, "/api/orb/settings-frame?mac="+settingsTestMAC, true, nil); rec.Code != http.StatusMethodNotAllowed {
		t.Errorf("POST: status %d, want 405", rec.Code)
	}
	if rec := controlGet(t, h.s, http.MethodGet, "/api/orb/settings-frame?mac="+settingsTestMAC, false, nil); rec.Code != http.StatusForbidden {
		t.Errorf("no control token: status %d, want 403", rec.Code)
	}
	if n := h.fake.count() + u.fake.count(); n != 0 {
		t.Errorf("the frame route dialed %d times, want none", n)
	}
}

// H8 (document half), H9 and the document door's refusals.
func TestSettingsDocument(t *testing.T) {
	t.Run("marker present: the shim first in head, headers exact", func(t *testing.T) {
		h := settingsHubWith(t, newSettingsFake(), true)
		rec := h.doc("dark")
		if rec.Code != http.StatusOK {
			t.Fatalf("status %d body %.300s", rec.Code, rec.Body)
		}
		settingsWantHeaders(t, h.s, rec, "the document")
		if ct := rec.Header().Get("Content-Type"); ct != "text/html; charset=utf-8" {
			t.Errorf("Content-Type %q", ct)
		}
		want := "default-src 'self'; script-src 'self' 'unsafe-inline' https://unpkg.com; " +
			"style-src 'self' 'unsafe-inline' https://unpkg.com; img-src 'self' data: blob: " +
			"https://unpkg.com; font-src 'self' data:; connect-src 'self' https:; " +
			"worker-src 'self' blob:; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; " +
			"frame-ancestors 'self' http://127.0.0.1:" + strconv.Itoa(h.s.controlPort) + " http://localhost:" + strconv.Itoa(h.s.controlPort)
		if got := rec.Header().Get("Content-Security-Policy"); got != want {
			t.Errorf("CSP:\n got %s\nwant %s", got, want)
		}
		body := rec.Body.String()
		shim := string(settingsShim(h.s.settingsToken(settingsTestMAC), "dark"))
		if !strings.HasPrefix(body, "<!doctype html>\n<html lang=\"en\"><head>"+shim+"\n"+settingsHostedMarker) {
			t.Errorf("the shim is not the first thing in <head>: %.400s", body)
		}
		if !strings.HasSuffix(body, "the orb's own settings page</body></html>") {
			t.Errorf("the page's own bytes did not follow: %.400s", body)
		}
		if h.fake.count() != 1 {
			t.Errorf("the document dialed %d times, want 1", h.fake.count())
		}
		// the orb saw nothing of the browser's request
		for _, k := range []string{settingsTokenHeader, "Cookie", "Origin", "Referer"} {
			if v := h.fake.seen[0].Get(k); v != "" {
				t.Errorf("the orb's request carried %s: %q", k, v)
			}
		}
		if h.fake.seen[0].Get("X-Orb-Sig") == "" {
			t.Error("the orb's request was not signed with this hub's pairing")
		}
		// HEAD answers the same headers and no body
		head := settingsCall(h.s, settingsTestMAC, http.MethodHead, "/?st="+h.s.settingsToken(settingsTestMAC), nil)
		if head.Code != http.StatusOK || head.Body.Len() != 0 {
			t.Errorf("HEAD: status %d, %d body bytes", head.Code, head.Body.Len())
		}
	})
	page := func(t *testing.T, rec *httptest.ResponseRecorder, code int, word string, vars ...any) {
		t.Helper()
		if rec.Code != code {
			t.Errorf("status %d body %.300s, want %d", rec.Code, rec.Body, code)
		}
		want := "<p>" + strings.ReplaceAll(hubSay(word, vars...), "'", "&#39;") + "</p>"
		if !strings.Contains(rec.Body.String(), want) {
			t.Errorf("body %.300s, want it to hold %s", rec.Body, want)
		}
		if strings.Contains(strings.ToLower(rec.Body.String()), "<script") {
			t.Errorf("the hub's page carries a script: %.300s", rec.Body)
		}
		if ct := rec.Header().Get("Content-Type"); ct != "text/html; charset=utf-8" {
			t.Errorf("Content-Type %q", ct)
		}
	}
	t.Run("H9 marker absent: fw-too-old page", func(t *testing.T) {
		f := newSettingsFake()
		f.doc = []byte(strings.Replace(settingsFakeDoc, settingsHostedMarker, "", 1))
		h := settingsHubWith(t, f, true)
		rec := h.doc("")
		page(t, rec, http.StatusOK, "hub.settings.fw-too-old")
		settingsWantHeaders(t, h.s, rec, "fw-too-old")
		if strings.Contains(rec.Body.String(), "own settings page") {
			t.Error("the old page's bytes reached the browser")
		}
	})
	t.Run("over the cap: 502", func(t *testing.T) {
		f := newSettingsFake()
		f.doc = append([]byte(settingsFakeDoc), bytes.Repeat([]byte("x"), settingsDocCap)...)
		h := settingsHubWith(t, f, true)
		page(t, h.doc(""), http.StatusBadGateway, "hub.refuse.settings-doc-too-big")
	})
	t.Run("exactly the cap is served", func(t *testing.T) {
		f := newSettingsFake()
		f.doc = append([]byte(settingsFakeDoc), bytes.Repeat([]byte("x"), settingsDocCap-len(settingsFakeDoc))...)
		h := settingsHubWith(t, f, true)
		if rec := h.doc(""); rec.Code != http.StatusOK {
			t.Errorf("a page of exactly settingsDocCap: status %d", rec.Code)
		}
	})
	t.Run("orb down: 502", func(t *testing.T) {
		h := settingsHubWith(t, newSettingsFake(), true)
		h.fake.srv.Close()
		rec := h.doc("")
		if rec.Code != http.StatusBadGateway || !strings.Contains(rec.Body.String(), "Orb Manager cannot open this orb&#39;s settings: ") {
			t.Errorf("status %d body %.300s, want the unreachable page", rec.Code, rec.Body)
		}
	})
	t.Run("not 200 / not html: 502", func(t *testing.T) {
		f := newSettingsFake()
		f.status = http.StatusInternalServerError
		h := settingsHubWith(t, f, true)
		page(t, h.doc(""), http.StatusBadGateway, "hub.settings.unreachable", "why", "500 Internal Server Error")
		g := newSettingsFake()
		g.docType = "application/json"
		h = settingsHubWith(t, g, true)
		if rec := h.doc(""); rec.Code != http.StatusBadGateway {
			t.Errorf("a JSON answer to the page: status %d", rec.Code)
		}
	})
	t.Run("H8 unpaired: 409 pair-first, zero dials", func(t *testing.T) {
		h := settingsHubWith(t, newSettingsFake(), false)
		page(t, h.doc(""), http.StatusConflict, "hub.settings.pair-first")
		if n := h.fake.count(); n != 0 {
			t.Errorf("the unpaired document dialed %d times, want none", n)
		}
	})
	t.Run("no live address: 503 orb-not-found, zero dials", func(t *testing.T) {
		h := settingsHubWith(t, newSettingsFake(), true)
		h.s.grants.revoke(h.ip)
		page(t, h.doc(""), http.StatusServiceUnavailable, "hub.refuse.settings-orb-not-found")
		if n := h.fake.count(); n != 0 {
			t.Errorf("dialed %d times, want none", n)
		}
	})
	t.Run("the address now announces another board: refused, zero dials", func(t *testing.T) {
		h := settingsHubWith(t, newSettingsFake(), true)
		if _, err := h.s.fleet.Observe(orbfleet.Observation{MAC: settingsOtherMAC, Instance: "orb-" + settingsOtherMAC[6:],
			IP: h.ip, Port: 80, State: "associated", At: time.Now()}); err != nil {
			t.Fatal(err)
		}
		rec := h.doc("")
		if rec.Code == http.StatusOK || h.fake.count() != 0 {
			t.Errorf("status %d after %d dials, want a refusal and none", rec.Code, h.fake.count())
		}
	})
	t.Run("the live fleet row's address resolves the board", func(t *testing.T) {
		h := settingsHubWith(t, newSettingsFake(), true)
		h.s.grants.revoke(h.ip)
		h.s.grants.learn(h.ip) // granted, unbound: the fleet row names the board
		if _, err := h.s.fleet.Observe(orbfleet.Observation{MAC: settingsTestMAC, Instance: "orb-" + settingsTestMAC[6:],
			IP: h.ip, Port: 80, State: "associated", At: time.Now()}); err != nil {
			t.Fatal(err)
		}
		if rec := h.doc(""); rec.Code != http.StatusOK {
			t.Errorf("status %d body %.300s", rec.Code, rec.Body)
		}
	})
	t.Run("credential", func(t *testing.T) {
		h := settingsHubWith(t, newSettingsFake(), true)
		for _, target := range []string{"/", "/?st=", "/?st=" + h.s.settingsToken(settingsOtherMAC),
			"/?st=" + h.s.editorToken("clock"), "/?st=" + h.s.token, "/?et=" + h.s.editorToken("clock")} {
			rec := settingsCall(h.s, settingsTestMAC, http.MethodGet, target, nil)
			page(t, rec, http.StatusForbidden, "hub.refuse.settings-token-missing", "header", settingsTokenHeader)
			settingsWantHeaders(t, h.s, rec, "403 for "+target)
		}
		// the header is not the document's credential: an iframe load cannot send one
		rec := settingsCall(h.s, settingsTestMAC, http.MethodGet, "/",
			map[string]string{settingsTokenHeader: h.s.settingsToken(settingsTestMAC), "Sec-Fetch-Site": "same-origin"})
		if rec.Code != http.StatusForbidden {
			t.Errorf("the document with the header only: status %d, want 403", rec.Code)
		}
		for _, m := range []string{http.MethodPost, http.MethodPut, http.MethodOptions, http.MethodDelete} {
			rec := settingsCall(h.s, settingsTestMAC, m, "/?st="+h.s.settingsToken(settingsTestMAC), nil)
			if rec.Code != http.StatusMethodNotAllowed || rec.Header().Get("Allow") != "GET, HEAD" {
				t.Errorf("%s /: status %d Allow %q, want 405 GET, HEAD", m, rec.Code, rec.Header().Get("Allow"))
			}
			if rec.Header().Get("Access-Control-Allow-Origin") != "" {
				t.Errorf("%s /: an Access-Control header", m)
			}
		}
		if n := h.fake.count(); n != 0 {
			t.Errorf("refused documents dialed %d times, want none", n)
		}
	})
}

func TestSettingsStatics(t *testing.T) {
	h := settingsHubWith(t, newSettingsFake(), true)
	origin := h.s.settingsOrigin(settingsTestMAC)
	tok := h.s.settingsToken(settingsTestMAC)
	for _, member := range []string{"/maps.js", "/icon.png", "/manifest.webmanifest"} {
		for _, c := range []struct {
			what   string
			target string
			hdr    map[string]string
			code   int
		}{
			{"same-origin fetch metadata", member, map[string]string{"Sec-Fetch-Site": "same-origin"}, http.StatusOK},
			{"the header", member, map[string]string{settingsTokenHeader: tok}, http.StatusOK},
			{"?st=", member + "?st=" + tok, nil, http.StatusOK},
			{"no metadata, Referer from the origin", member, map[string]string{"Referer": origin + "/"}, http.StatusOK},
			{"cross-site", member, map[string]string{"Sec-Fetch-Site": "cross-site"}, http.StatusForbidden},
			{"same-site (an app editor)", member, map[string]string{"Sec-Fetch-Site": "same-site", "Origin": "http://clock.localhost:" + strconv.Itoa(h.s.editorPort)}, http.StatusForbidden},
			{"no metadata, no Referer", member, nil, http.StatusForbidden},
			{"no metadata, foreign Referer", member, map[string]string{"Referer": "http://evil.example/"}, http.StatusForbidden},
			{"no metadata, another board's Referer", member, map[string]string{"Referer": h.s.settingsOrigin(settingsOtherMAC) + "/"}, http.StatusForbidden},
			{"another board's token", member, map[string]string{settingsTokenHeader: h.s.settingsToken(settingsOtherMAC)}, http.StatusForbidden},
			{"an editor token", member, map[string]string{settingsTokenHeader: h.s.editorToken("clock"), editorTokenHeader: h.s.editorToken("clock")}, http.StatusForbidden},
		} {
			rec := settingsCall(h.s, settingsTestMAC, http.MethodGet, c.target, c.hdr)
			if rec.Code != c.code {
				t.Errorf("%s with %s: status %d body %.200s, want %d", member, c.what, rec.Code, rec.Body, c.code)
			}
			settingsWantHeaders(t, h.s, rec, member+" with "+c.what)
			if c.code == http.StatusOK {
				if !bytes.Equal(rec.Body.Bytes(), h.fake.statics[member]) {
					t.Errorf("%s: body %q", member, rec.Body)
				}
				if ct := rec.Header().Get("Content-Type"); ct == "" || strings.HasPrefix(ct, "text/html") {
					t.Errorf("%s: Content-Type %q, want the orb's", member, ct)
				}
			} else {
				var env map[string]any
				if err := json.Unmarshal(rec.Body.Bytes(), &env); err != nil || env["ok"] != false ||
					env["code"] != "hub.refuse.settings-token-missing" {
					t.Errorf("%s with %s: body %.200s, want the envelope", member, c.what, rec.Body)
				}
			}
		}
	}
	if ct := settingsCall(h.s, settingsTestMAC, http.MethodGet, "/icon.png", map[string]string{"Sec-Fetch-Site": "same-origin"}).Header().Get("Content-Type"); ct != "image/png" {
		t.Errorf("icon.png Content-Type %q", ct)
	}
	if rec := settingsCall(h.s, settingsTestMAC, http.MethodPost, "/maps.js", map[string]string{"Sec-Fetch-Site": "same-origin"}); rec.Code != http.StatusMethodNotAllowed || rec.Header().Get("Allow") != "GET, HEAD" {
		t.Errorf("POST /maps.js: status %d Allow %q", rec.Code, rec.Header().Get("Allow"))
	}
	dials := h.fake.count()
	// Not a static member and not under /api/v1/ (the relay's, settingsRelay): 404.
	for _, p := range []string{"/foo", "/settings.html", "/maps.js/", "/MAPS.JS", "/api/v1", "/../maps.js"} {
		rec := settingsCall(h.s, settingsTestMAC, http.MethodGet, p+"?st="+tok, map[string]string{"Sec-Fetch-Site": "same-origin", settingsTokenHeader: tok})
		if rec.Code != http.StatusNotFound {
			t.Errorf("GET %s: status %d, want 404", p, rec.Code)
		}
	}
	if n := h.fake.count() - dials; n != 0 {
		t.Errorf("the 404s dialed %d times, want none", n)
	}
	// over the cap: refused, never truncated
	big := newSettingsFake()
	big.statics["/maps.js"] = bytes.Repeat([]byte("x"), settingsStaticCap+1)
	hb := settingsHubWith(t, big, true)
	if rec := settingsCall(hb.s, settingsTestMAC, http.MethodGet, "/maps.js", map[string]string{"Sec-Fetch-Site": "same-origin"}); rec.Code != http.StatusBadGateway || rec.Body.Len() > 4096 {
		t.Errorf("an over-cap member: status %d, %d body bytes, want a short 502", rec.Code, rec.Body.Len())
	}
	// unpaired: 401 with the pair header, zero dials
	u := settingsHubWith(t, newSettingsFake(), false)
	rec := settingsCall(u.s, settingsTestMAC, http.MethodGet, "/icon.png", map[string]string{"Sec-Fetch-Site": "same-origin"})
	if rec.Code != http.StatusUnauthorized || rec.Header().Get("X-Orb-Settings-Pair") != "needed" || u.fake.count() != 0 {
		t.Errorf("an unpaired member: status %d pair %q dials %d, want 401 needed 0", rec.Code, rec.Header().Get("X-Orb-Settings-Pair"), u.fake.count())
	}
}

// H2 (document half): nothing the browser receives carries a secret, and the settings token
// rides only inside the document's shim.
func TestSettingsH2DocumentHoldsNoSecret(t *testing.T) {
	h := settingsHubWith(t, newSettingsFake(), true)
	stok := h.s.settingsToken(settingsTestMAC)
	secrets := map[string][]byte{
		"the pairing secret (hex)":       []byte(hex.EncodeToString(h.secret)),
		"the pairing secret (raw)":       h.secret,
		"the editor key (hex)":           []byte(hex.EncodeToString(h.s.editorKey)),
		"the editor key (raw)":           h.s.editorKey,
		"the control token":              []byte(h.s.token),
		"an editor token":                []byte(h.s.editorToken("clock")),
		"the MAC-named editor token":     []byte(h.s.editorToken(settingsTestMAC)),
		"the settings token's signature": []byte(stok[13:]),
	}
	var answers []*httptest.ResponseRecorder
	docRec := h.doc("light")
	answers = append(answers, docRec)
	for _, m := range []string{"/maps.js", "/icon.png", "/manifest.webmanifest"} {
		answers = append(answers, settingsCall(h.s, settingsTestMAC, http.MethodGet, m, map[string]string{"Sec-Fetch-Site": "same-origin"}))
		answers = append(answers, settingsCall(h.s, settingsTestMAC, http.MethodGet, m, map[string]string{"Sec-Fetch-Site": "cross-site"}))
		answers = append(answers, settingsCall(h.s, settingsTestMAC, http.MethodPut, m, nil))
	}
	answers = append(answers,
		settingsCall(h.s, settingsTestMAC, http.MethodGet, "/", nil),
		settingsCall(h.s, settingsTestMAC, http.MethodGet, "/?st=x", nil),
		settingsCall(h.s, settingsTestMAC, http.MethodPost, "/?st="+stok, nil),
		settingsCall(h.s, settingsTestMAC, http.MethodGet, "/api/v1/status", nil),
		settingsCall(h.s, settingsTestMAC, http.MethodGet, "/foo", nil),
	)
	for _, mut := range []func(*settingsHub){
		func(x *settingsHub) { x.fake.doc = []byte("<html><head></head></html>") }, // fw-too-old
		func(x *settingsHub) { x.fake.status = http.StatusTeapot },                 // unreachable
	} {
		x := settingsHubWith(t, newSettingsFake(), true)
		x.secret = h.secret
		mut(x)
		r := settingsCall(x.s, settingsTestMAC, http.MethodGet, "/?st="+x.s.settingsToken(settingsTestMAC), nil)
		answers = append(answers, r)
		secrets["another hub's editor key"] = x.s.editorKey
	}
	u := settingsHubWith(t, newSettingsFake(), false)
	answers = append(answers, settingsCall(u.s, settingsTestMAC, http.MethodGet, "/?st="+u.s.settingsToken(settingsTestMAC), nil))
	answers = append(answers, settingsCall(u.s, settingsTestMAC, http.MethodGet, "/icon.png", map[string]string{"Sec-Fetch-Site": "same-origin"}))
	for i, rec := range answers {
		var all bytes.Buffer
		all.Write(rec.Body.Bytes())
		for k, vs := range rec.Header() {
			all.WriteString(k + ": " + strings.Join(vs, ",") + "\n")
		}
		for name, sec := range secrets {
			if len(sec) > 0 && bytes.Contains(all.Bytes(), sec) {
				where := "a refusal"
				if rec == docRec {
					where = "the document"
				}
				if name == "the settings token's signature" && rec == docRec {
					continue
				}
				t.Errorf("answer %d (%s, status %d) carries %s", i, where, rec.Code, name)
			}
		}
	}
	// the settings token is in the document exactly once, inside the shim
	body := docRec.Body.String()
	shim := string(settingsShim(stok, "light"))
	if strings.Count(body, stok) != 1 || !strings.Contains(shim, stok) || !strings.Contains(body, shim) {
		t.Errorf("the settings token appears %d times in the document, want once, in the shim", strings.Count(body, stok))
	}
	// the orb's requests carried no browser credential and no settings token
	for _, x := range []*settingsHub{h, u} {
		for _, hdr := range x.fake.seen {
			for _, k := range []string{settingsTokenHeader, "Cookie", "Origin", "Referer", editorTokenHeader, tokenHeader} {
				if hdr.Get(k) != "" {
					t.Errorf("the orb's request carried %s", k)
				}
			}
		}
	}
}

func TestSettingsShimLook(t *testing.T) {
	const tok = "aabbccddeeff.0123456789abcdef0123456789abcdef"
	for _, look := range []string{"light", "dark"} {
		shim := string(settingsShim(tok, look))
		if !strings.Contains(shim, `L="`+look+`"`) {
			t.Errorf("look %s: %s", look, shim)
		}
	}
	for _, hostile := range []string{"", "Light", "dim", `dark"`, `"</script><script>alert(1)</script>`, "light\n", "dark;"} {
		shim := string(settingsShim(tok, hostile))
		if !strings.Contains(shim, `L=""`) {
			t.Errorf("look %q was not dropped: %s", hostile, shim)
		}
		if strings.Count(shim, "</script>") != 1 || strings.Contains(shim, "alert") {
			t.Errorf("look %q broke out of the script: %s", hostile, shim)
		}
	}
	// a token that could break out is marshalled, not spliced
	if shim := string(settingsShim(`"</script>`, "")); strings.Count(shim, "</script>") != 1 {
		t.Errorf("the token broke out of the script: %s", shim)
	}
	shim := string(settingsShim(tok, "dark"))
	for _, want := range []string{
		`window.orbHosted=Object.freeze({v:1,by:"orb-manager"})`,
		`document.documentElement.setAttribute("data-theme",L)`,
		`new Request(i,o)`, `q.headers.set(H,T)`, `H='X-Orb-Settings'`,
		`X.prototype.open=`, `X.prototype.send=`, `setRequestHeader(H,T)`,
		`p.headers.get("X-Orb-Settings-Pair")==="needed"`,
		`parent.postMessage({orbSettings:"pair-needed"},"*")`,
	} {
		if !strings.Contains(shim, want) {
			t.Errorf("the shim lacks %s", want)
		}
	}
	// Orb Manager's look is worn, never stored in the orb page's origin (owner 2026-11-30)
	if strings.Contains(shim, "localStorage") {
		t.Errorf("the shim writes the page's storage: %s", shim)
	}
	// On the door: ?look= hostile values are dropped, good ones kept.
	h := settingsHubWith(t, newSettingsFake(), true)
	for look, want := range map[string]string{"light": "light", "dark": "dark", "%22%3C%2Fscript%3E": "", "sepia": ""} {
		rec := h.doc(look)
		if !strings.Contains(rec.Body.String(), `L="`+want+`"`) {
			t.Errorf("?look=%s: %.300s", look, rec.Body)
		}
	}
	// The shim parses as JavaScript, when node is here to say so.
	if node, err := exec.LookPath("node"); err == nil {
		dir := t.TempDir()
		js := strings.TrimSuffix(strings.TrimPrefix(shim, "<script>"), "</script>")
		p := filepath.Join(dir, "shim.js")
		if err := os.WriteFile(p, []byte(js), 0o644); err != nil {
			t.Fatal(err)
		}
		if out, err := exec.Command(node, "--check", p).CombinedOutput(); err != nil {
			t.Errorf("node --check on the shim: %v\n%s", err, out)
		}
	}
}

// --- the relay (step 3, design §5, §8 H1 to H8) -------------------------------------------

// settingsAPICall is one fetch the shim would make: the Host's credential in the header,
// fetch metadata saying same-origin, the Origin the browser adds to a POST; hdr overrides
// (a value of "" deletes the header).
func settingsAPICall(s *Server, mac, method, target string, body []byte, hdr map[string]string) *httptest.ResponseRecorder {
	var rd io.Reader
	if body != nil {
		rd = bytes.NewReader(body)
	}
	req := httptest.NewRequest(method, target, rd)
	req.Host = settingsHostFor(s, mac)
	req.Header.Set(settingsTokenHeader, s.settingsToken(mac))
	req.Header.Set("Sec-Fetch-Site", "same-origin")
	req.Header.Set("Origin", s.settingsOrigin(mac))
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	for k, v := range hdr {
		if v == "" {
			req.Header.Del(k)
		} else {
			req.Header.Set(k, v)
		}
	}
	rec := httptest.NewRecorder()
	s.editorHandler().ServeHTTP(rec, req)
	return rec
}

// settingsRows is the allow list flattened, in a stable order.
func settingsRows() [][2]string {
	var rows [][2]string
	for p, ms := range settingsRoutes {
		for _, m := range ms {
			rows = append(rows, [2]string{m, p})
		}
	}
	sort.Slice(rows, func(i, j int) bool { return rows[i][1]+rows[i][0] < rows[j][1]+rows[j][0] })
	return rows
}

// settingsBodyFor is a body the row's page call would plausibly send.
func settingsBodyFor(method, path string) []byte {
	if method != http.MethodPost {
		return nil
	}
	if path == "/api/v1/paired/remove" {
		return []byte(`{"id":"0123456789abcdef"}`)
	}
	return []byte(`{"v":1}`)
}

// settingsWantRefusal checks a JSON refusal's status and code.
func settingsWantRefusal(t *testing.T, rec *httptest.ResponseRecorder, status int, code, what string) {
	t.Helper()
	if rec.Code != status {
		t.Errorf("%s: status %d body %.300s, want %d %s", what, rec.Code, rec.Body, status, code)
		return
	}
	var got struct {
		Code string `json:"code"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &got); err != nil || got.Code != code {
		t.Errorf("%s: body %.300s, want code %s", what, rec.Body, code)
	}
}

// settingsWritePairings replaces the hub's pairings.json and drops the cached copy.
func settingsWritePairings(t *testing.T, s *Server, rows map[string]pairedOrb) {
	t.Helper()
	raw, _ := json.Marshal(pairingsFile{Version: 1, Orbs: rows})
	if err := os.WriteFile(s.pairPath, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	s.pairMu.Lock()
	s.pairOrbs = nil
	s.pairMu.Unlock()
}

// settingsPairingsOnDisk reads pairings.json back the way a fresh launch would.
func settingsPairingsOnDisk(t *testing.T, s *Server) map[string]pairedOrb {
	t.Helper()
	raw, err := os.ReadFile(s.pairPath)
	if err != nil {
		t.Fatal(err)
	}
	var f pairingsFile
	if err := json.Unmarshal(raw, &f); err != nil {
		t.Fatal(err)
	}
	return f.Orbs
}

// settingsSecondFake stands a second board on 127.0.0.2 at the first fake's port: the hub
// dials every orb on one port (s.device.DevicePort), so two boards are two addresses.
func settingsSecondFake(t *testing.T, h *settingsHub) (*settingsFake, string) {
	t.Helper()
	_, port, _ := net.SplitHostPort(strings.TrimPrefix(h.fake.srv.URL, "http://"))
	ln, err := net.Listen("tcp", "127.0.0.2:"+port)
	if err != nil {
		t.Skipf("no second loopback address on this machine (127.0.0.2:%s): %v", port, err)
	}
	f := newSettingsFake()
	f.srv = httptest.NewUnstartedServer(f)
	f.srv.Listener.Close()
	f.srv.Listener = ln
	f.srv.Start()
	t.Cleanup(f.srv.Close)
	return f, "127.0.0.2"
}

func TestSettingsRoutesMatchOrbAuth(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("..", "..", "main", "net", "orb_auth.c"))
	if err != nil {
		t.Fatal(err)
	}
	start := bytes.Index(raw, []byte("ROUTES[] = {"))
	if start < 0 {
		t.Fatal("orb_auth.c has no ROUTES[] table")
	}
	end := bytes.Index(raw[start:], []byte("};"))
	table := raw[start : start+end]
	re := regexp.MustCompile(`\{\s*"([^"]+)",\s*ORB_AUTH_M_(GET|POST),\s*(ORB_AUTH_[A-Z_]+)\s*\}`)
	c := map[string]string{}
	for _, m := range re.FindAllSubmatch(table, -1) {
		c[string(m[2])+" "+string(m[1])] = string(m[3])
	}
	if len(c) < 60 {
		t.Fatalf("parsed only %d ROUTES[] rows out of orb_auth.c: the regex no longer reads the table", len(c))
	}
	// the paired/remove read cap is the orb's own body cap
	hdr, err := os.ReadFile(filepath.Join("..", "..", "main", "net", "orb_auth.h"))
	if err != nil {
		t.Fatal(err)
	}
	if m := regexp.MustCompile(`#define\s+ORB_AUTH_BODY_MAX\s+(\d+)`).FindSubmatch(hdr); m == nil || string(m[1]) != strconv.Itoa(settingsPairBodyMax) {
		t.Errorf("orb_auth.h's ORB_AUTH_BODY_MAX is %q, settingsPairBodyMax %d", m, settingsPairBodyMax)
	}
	refused := map[string]bool{"ORB_AUTH_PAIRING": true, "ORB_AUTH_PAGEOPEN": true, "ORB_AUTH_PAGE": true,
		"ORB_AUTH_FIRMWARE": true, "ORB_AUTH_DEBUG": true, "ORB_AUTH_CONTROL": true,
		"ORB_AUTH_WIFI_SETUP": true, "ORB_AUTH_WIFI": true, "ORB_AUTH_CAPTIVE": true, "ORB_AUTH_NEVER": true}
	rows := settingsRows()
	if len(rows) != 47 {
		t.Errorf("settingsRoutes holds %d (path, method) rows, want 47 after v1.9.16 (wm-4's 44, plus the studio pair and the permissions' GET the dial's menu gave the page; the permissions are shown, never switched, so no POST; the hosted page relays no Wi-Fi route)", len(rows))
	}
	if len(settingsRouteClass) != len(rows) {
		t.Errorf("settingsRouteClass has %d rows, settingsRoutes %d", len(settingsRouteClass), len(rows))
	}
	for _, r := range rows {
		key := r[0] + " " + r[1]
		want, named := settingsRouteClass[key]
		got, inC := c[key]
		switch {
		case !named:
			t.Errorf("%s is relayed with no class written in settingsRouteClass", key)
		case !inC:
			t.Errorf("%s is relayed but is not a ROUTES[] row in orb_auth.c", key)
		case got != want:
			t.Errorf("%s: orb_auth.c says %s, settingsRouteClass says %s", key, got, want)
		}
		if refused[got] || refused[want] {
			t.Errorf("%s is relayed with class %s, which the settings relay never carries", key, got)
		}
	}
}

func TestSettingsRoutesSubsetOfDeviceRoutes(t *testing.T) {
	for _, r := range settingsRows() {
		if !routeAllowed(r[1], r[0]) {
			t.Errorf("%s %s is relayed but proxyOrb's routeAllowed refuses it", r[0], r[1])
		}
	}
}

func TestSettingsRoutesCoverThePage(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("..", "..", "main", "net", "settings.html"))
	if err != nil {
		t.Fatal(err)
	}
	refused := map[string]bool{"/api/v1/pair/begin": true, "/api/v1/pair/reveal": true, "/api/v1/pair/wait": true,
		"/api/v1/keys": true, "/api/v1/pages/open": true,
		// wm-design §4.1/§5.3: the Wi-Fi fold's doors. The page calls them only when it is the
		// orb's own (not hosted); hosted, the fold is hidden and the relay carries none of them.
		"/api/v1/reprov": true, "/api/v1/wifi/scan": true, "/api/v1/wifi/join": true, "/api/v1/wifi/try": true}
	ahead := map[string]bool{}
	seen := map[string]bool{}
	for _, m := range regexp.MustCompile(`/api/v1/[A-Za-z0-9_./-]*`).FindAll(raw, -1) {
		p := strings.TrimRight(string(m), "/.")
		seen[p] = true
		if _, ok := settingsRoutes[p]; !ok && !refused[p] {
			t.Errorf("settings.html calls %s, which is neither relayed nor in the refused list: decide it in design §5.2", p)
		}
	}
	if len(seen) < 30 {
		t.Fatalf("read only %d /api/v1/ literals out of settings.html", len(seen))
	}
	// and the reverse, least privilege: nothing is relayed that the page never asks for
	for p := range settingsRoutes {
		if !seen[p] && !ahead[p] {
			t.Errorf("%s is relayed but settings.html never calls it", p)
		}
	}
	for p := range refused {
		if !seen[p] {
			t.Errorf("the refused list names %s, which settings.html no longer calls", p)
		}
	}
}

func TestSettingsH1RouteNotRelayed(t *testing.T) {
	h := settingsHubWith(t, newSettingsFake(), true)
	for _, c := range []struct {
		method, target string
		status         int
	}{
		{http.MethodPost, "/api/v1/ota", http.StatusForbidden},
		{http.MethodPost, "/api/v1/pair/begin", http.StatusForbidden},
		{http.MethodPost, "/api/v1/pair/reveal", http.StatusForbidden},
		{http.MethodPost, "/api/v1/pair/wait", http.StatusForbidden},
		{http.MethodPost, "/api/v1/keys", http.StatusForbidden},
		{http.MethodPost, "/api/v1/pages/open", http.StatusForbidden},
		{http.MethodGet, "/api/v1/log", http.StatusForbidden},
		{http.MethodGet, "/api/v1/screen", http.StatusForbidden},
		{http.MethodGet, "/api/v1/debug/heap", http.StatusForbidden},
		{http.MethodGet, "/api/v1/config", http.StatusForbidden},
		{http.MethodPost, "/api/v1/config", http.StatusForbidden},
		{http.MethodGet, "/api/v1/wifi/scan", http.StatusForbidden},
		{http.MethodPost, "/api/v1/wifi/mode", http.StatusForbidden},
		{http.MethodPost, "/api/v1/control/show", http.StatusForbidden},
		{http.MethodPost, "/api/v1/sd/theme", http.StatusForbidden},
		{http.MethodGet, "/api/v1/apps/editor", http.StatusForbidden},
		{http.MethodGet, "/api/v1/theme_cache", http.StatusForbidden},
		{http.MethodPost, "/api/v1/apps/gallery/x", http.StatusForbidden},
		{http.MethodGet, "/apps/gallery/", http.StatusNotFound},
		// a relayed path with the wrong method
		{http.MethodGet, "/api/v1/name", http.StatusForbidden},
		{http.MethodPost, "/api/v1/status", http.StatusForbidden},
		{http.MethodGet, "/api/v1/factory", http.StatusForbidden},
		// shape tricks
		{http.MethodPost, "/api/v1/name/", http.StatusForbidden},
		{http.MethodGet, "//api/v1/name", http.StatusNotFound},
		{http.MethodPost, "/api/v1//name", http.StatusForbidden},
		{http.MethodPost, "/api/v1/%6eame", http.StatusForbidden},
		{http.MethodPost, "/api/v1/../v1/ota", http.StatusForbidden},
		{http.MethodPost, "/api/v1/./name", http.StatusForbidden},
		{http.MethodGet, "/api/v1/STATUS", http.StatusForbidden},
		{http.MethodGet, "/api/v1/status%2F", http.StatusForbidden},
	} {
		rec := settingsAPICall(h.s, settingsTestMAC, c.method, c.target, settingsBodyFor(c.method, c.target), nil)
		what := c.method + " " + c.target
		if c.status == http.StatusForbidden {
			settingsWantRefusal(t, rec, c.status, "hub.refuse.settings-route-not-relayed", what)
		} else if rec.Code != c.status {
			t.Errorf("%s: status %d, want %d", what, rec.Code, c.status)
		}
		settingsWantHeaders(t, h.s, rec, what)
	}
	if n := h.fake.count(); n != 0 {
		t.Errorf("routes outside the allow list dialed the orb %d times, want none", n)
	}
	// the refusal names what was asked, escaped as sent
	rec := settingsAPICall(h.s, settingsTestMAC, http.MethodPost, "/api/v1/%6eame", []byte(`{}`), nil)
	var got struct {
		Vars map[string]any `json:"vars"`
	}
	_ = json.Unmarshal(rec.Body.Bytes(), &got)
	if got.Vars["method"] != "POST" || got.Vars["route"] != "/api/v1/%6eame" {
		t.Errorf("refusal vars %v, want method POST route /api/v1/%%6eame", got.Vars)
	}
}

func TestSettingsRelayPassesEveryRoute(t *testing.T) {
	h := settingsHubWith(t, newSettingsFake(), true)
	for i, r := range settingsRows() {
		method, path := r[0], r[1]
		body := settingsBodyFor(method, path)
		target := path + "?q=a+b&lat=1.5"
		rec := settingsAPICall(h.s, settingsTestMAC, method, target, body, map[string]string{
			"Cookie": "orb_manager=1", "Referer": h.s.settingsOrigin(settingsTestMAC) + "/", "Sec-Fetch-Mode": "cors",
		})
		what := method + " " + path
		// wm-4: the mint is the one answer this door rewrites, and this board's
		// default echo is not a mint answer — the hub's own refusal is what passes
		// through here. The orb's request being signed and dial-shaped is asserted
		// below like every row, and the readable answer's pass-through is
		// invite_relay_test.go's.
		if path == "/api/v1/pair/invite" {
			settingsWantRefusal(t, rec, http.StatusBadGateway, "hub.refuse.settings-invite-unreadable", what)
		} else if rec.Code != http.StatusOK {
			t.Errorf("%s: status %d body %.300s", what, rec.Code, rec.Body)
			continue
		}
		settingsWantHeaders(t, h.s, rec, what)
		if n := h.fake.apiCount(); n != i+1 {
			t.Fatalf("%s: the orb has seen %d API calls, want %d", what, n, i+1)
		}
		seen := h.fake.api[i]
		if seen.method != method || seen.path != path || seen.query != "q=a+b&lat=1.5" {
			t.Errorf("%s: the orb saw %s %s ?%s", what, seen.method, seen.path, seen.query)
		}
		if body != nil && seen.bodyLen != int64(len(body)) {
			t.Errorf("%s: the orb saw a %d byte body, want %d", what, seen.bodyLen, len(body))
		}
		for _, k := range []string{settingsTokenHeader, "Cookie", "Origin", "Referer", "Sec-Fetch-Site", "Sec-Fetch-Mode", editorTokenHeader, tokenHeader} {
			if v := seen.header.Get(k); v != "" {
				t.Errorf("%s: the orb's request carried %s: %q", what, k, v)
			}
		}
		if seen.header.Get("X-Orb-Caller") != settingsTestCalID || seen.header.Get("X-Orb-Sig") == "" {
			t.Errorf("%s: the orb's request was not signed by the hub (caller %q sig %q)", what,
				seen.header.Get("X-Orb-Caller"), seen.header.Get("X-Orb-Sig"))
		}
		if body != nil && seen.header.Get("Content-Type") != "application/json" {
			t.Errorf("%s: Content-Type %q reached the orb", what, seen.header.Get("Content-Type"))
		}
		if rec.Header().Get(settingsPairHeader) != "" {
			t.Errorf("%s: a plain answer carries the pair header", what)
		}
	}
	// No Origin and no fetch metadata (an older engine): still this origin's own call.
	rec := settingsAPICall(h.s, settingsTestMAC, http.MethodGet, "/api/v1/status", nil, map[string]string{"Origin": "", "Sec-Fetch-Site": ""})
	if rec.Code != http.StatusOK {
		t.Errorf("a GET with neither Origin nor Sec-Fetch-Site: status %d", rec.Code)
	}
}

func TestSettingsH2RelayHoldsNoSecret(t *testing.T) {
	const pageTok = "0123456789abcdef0123456789abcdef"
	f := newSettingsFake()
	f.program("/api/v1/pages/open", settingsAnswer{body: []byte(`{"url":"/apps/gallery/` + pageTok + `/","token":"` + pageTok + `"}`)})
	h := settingsHubWith(t, f, true)
	stok := h.s.settingsToken(settingsTestMAC)
	secrets := map[string][]byte{
		"the pairing secret (hex)": []byte(hex.EncodeToString(h.secret)),
		"the pairing secret (raw)": h.secret,
		"the editor key (hex)":     []byte(hex.EncodeToString(h.s.editorKey)),
		"the editor key (raw)":     h.s.editorKey,
		"the control token":        []byte(h.s.token),
		"an editor token":          []byte(h.s.editorToken("clock")),
		"the settings token":       []byte(stok),
		"an orb page token":        []byte(pageTok),
	}
	var answers []*httptest.ResponseRecorder
	for _, r := range settingsRows() {
		answers = append(answers, settingsAPICall(h.s, settingsTestMAC, r[0], r[1], settingsBodyFor(r[0], r[1]), nil))
	}
	answers = append(answers,
		settingsAPICall(h.s, settingsTestMAC, http.MethodPost, "/api/v1/pages/open", []byte(`{"slug":"gallery"}`), nil),
		settingsAPICall(h.s, settingsTestMAC, http.MethodPost, "/api/v1/keys", []byte(`{}`), nil),
		settingsAPICall(h.s, settingsTestMAC, http.MethodPost, "/api/v1/pair/begin", []byte(`{}`), nil),
		settingsAPICall(h.s, settingsTestMAC, http.MethodOptions, "/api/v1/status", nil, nil),
		settingsAPICall(h.s, settingsTestMAC, http.MethodGet, "/api/v1/status", nil, map[string]string{"Origin": "http://evil.example"}),
		settingsAPICall(h.s, settingsTestMAC, http.MethodGet, "/api/v1/status", nil, map[string]string{settingsTokenHeader: ""}),
		settingsAPICall(h.s, settingsTestMAC, http.MethodGet, "/api/v1/status?st="+stok, nil, map[string]string{settingsTokenHeader: ""}),
		settingsAPICall(h.s, settingsTestMAC, http.MethodPost, "/api/v1/paired/remove", bytes.Repeat([]byte("x"), 1024), nil),
	)
	u := settingsHubWith(t, newSettingsFake(), false)
	u.secret = h.secret
	answers = append(answers, settingsAPICall(u.s, settingsTestMAC, http.MethodGet, "/api/v1/home", nil, nil))
	g := settingsHubWith(t, newSettingsFake(), true)
	g.s.grants.revoke(g.ip)
	answers = append(answers, settingsAPICall(g.s, settingsTestMAC, http.MethodGet, "/api/v1/home", nil, nil))
	secrets["another hub's editor key"] = u.s.editorKey
	secrets["another hub's control token"] = []byte(u.s.token)
	for i, rec := range answers {
		var all bytes.Buffer
		all.Write(rec.Body.Bytes())
		for k, vs := range rec.Header() {
			all.WriteString(k + ": " + strings.Join(vs, ",") + "\n")
		}
		for name, sec := range secrets {
			if len(sec) > 0 && bytes.Contains(all.Bytes(), sec) {
				t.Errorf("answer %d (status %d) carries %s", i, rec.Code, name)
			}
		}
	}
	for _, s := range h.fake.api {
		// wm-4: the invite's three are the pair/ rows this door carries, by design
		// (§2.5). Everything else under /api/v1/pair/ — and keys and the page open —
		// must still never reach the orb through a browser's hand.
		if (s.path == "/api/v1/pages/open" || s.path == "/api/v1/keys" ||
			strings.HasPrefix(s.path, "/api/v1/pair/")) && !settingsRelayed(s.path, s.method) {
			t.Errorf("the orb was asked %s %s through the relay", s.method, s.path)
		}
	}
	for _, x := range []*settingsHub{h, u, g} {
		for _, s := range x.fake.api {
			for _, k := range []string{settingsTokenHeader, "Cookie", "Origin", "Referer"} {
				if s.header.Get(k) != "" {
					t.Errorf("the orb's %s carried %s", s.path, k)
				}
			}
		}
	}
	if u.fake.count() != 0 || g.fake.count() != 0 {
		t.Errorf("the unpaired and unfound hubs dialed %d and %d times, want none", u.fake.count(), g.fake.count())
	}
}

func TestSettingsH3CrossOrigin(t *testing.T) {
	h := settingsHubWith(t, newSettingsFake(), true)
	tok := h.s.settingsToken(settingsTestMAC)
	ep := strconv.Itoa(h.s.editorPort)
	cross := "hub.refuse.settings-cross-origin"
	missing := "hub.refuse.settings-token-missing"
	for _, c := range []struct {
		what   string
		method string
		target string
		hdr    map[string]string
		status int
		code   string
	}{
		{"evil Origin, cross-site, with the token", http.MethodPost, "/api/v1/factory",
			map[string]string{"Origin": "http://evil.example", "Sec-Fetch-Site": "cross-site"}, 403, cross},
		{"evil Origin, cross-site, no token", http.MethodPost, "/api/v1/factory",
			map[string]string{"Origin": "http://evil.example", "Sec-Fetch-Site": "cross-site", settingsTokenHeader: ""}, 403, cross},
		{"evil Origin alone, with the token", http.MethodPost, "/api/v1/factory",
			map[string]string{"Origin": "http://evil.example", "Sec-Fetch-Site": ""}, 403, cross},
		{"cross-site with this Origin", http.MethodPost, "/api/v1/factory",
			map[string]string{"Sec-Fetch-Site": "cross-site"}, 403, cross},
		{"an app editor's origin (same-site)", http.MethodPost, "/api/v1/factory",
			map[string]string{"Origin": "http://clock.localhost:" + ep, "Sec-Fetch-Site": "same-site"}, 403, cross},
		{"same-site from this Origin", http.MethodPost, "/api/v1/factory",
			map[string]string{"Sec-Fetch-Site": "same-site"}, 403, cross},
		{"Origin null", http.MethodPost, "/api/v1/factory", map[string]string{"Origin": "null"}, 403, cross},
		{"another board's settings origin", http.MethodPost, "/api/v1/factory",
			map[string]string{"Origin": h.s.settingsOrigin(settingsOtherMAC)}, 403, cross},
		{"the control origin", http.MethodPost, "/api/v1/factory",
			map[string]string{"Origin": "http://127.0.0.1:" + strconv.Itoa(h.s.controlPort)}, 403, cross},
		{"Sec-Fetch-Site none (typed into the address bar)", http.MethodGet, "/api/v1/paired",
			map[string]string{"Sec-Fetch-Site": "none", "Origin": ""}, 403, cross},
		{"a no-cors text/plain POST without the header", http.MethodPost, "/api/v1/factory",
			map[string]string{settingsTokenHeader: "", "Content-Type": "text/plain", "Origin": "", "Sec-Fetch-Site": ""}, 403, missing},
		{"the document's st in the query", http.MethodPost, "/api/v1/factory?st=" + tok,
			map[string]string{settingsTokenHeader: ""}, 403, missing},
		{"a navigation to an API URL", http.MethodGet, "/api/v1/paired?st=" + tok,
			map[string]string{settingsTokenHeader: "", "Origin": "", "Sec-Fetch-Mode": "navigate"}, 403, missing},
		{"board B's token on board A's Host", http.MethodPost, "/api/v1/factory",
			map[string]string{settingsTokenHeader: h.s.settingsToken(settingsOtherMAC)}, 403, missing},
		{"an editor token in the settings header", http.MethodPost, "/api/v1/factory",
			map[string]string{settingsTokenHeader: h.s.editorToken("clock")}, 403, missing},
		{"an editor token in its own header", http.MethodPost, "/api/v1/factory",
			map[string]string{settingsTokenHeader: "", editorTokenHeader: h.s.editorToken("clock")}, 403, missing},
		{"the control token", http.MethodPost, "/api/v1/factory",
			map[string]string{settingsTokenHeader: "", tokenHeader: h.s.token}, 403, missing},
	} {
		rec := settingsAPICall(h.s, settingsTestMAC, c.method, c.target, []byte(`{}`), c.hdr)
		settingsWantRefusal(t, rec, c.status, c.code, c.what)
		settingsWantHeaders(t, h.s, rec, c.what)
	}
	// two Origin headers, or an empty one, are not "absent"
	for _, vals := range [][]string{{h.s.settingsOrigin(settingsTestMAC), "http://evil.example"}, {""}} {
		req := httptest.NewRequest(http.MethodPost, "/api/v1/factory", strings.NewReader(`{}`))
		req.Host = settingsHostFor(h.s, settingsTestMAC)
		req.Header.Set(settingsTokenHeader, tok)
		req.Header["Origin"] = vals
		rec := httptest.NewRecorder()
		h.s.editorHandler().ServeHTTP(rec, req)
		settingsWantRefusal(t, rec, http.StatusForbidden, cross, "Origin "+strings.Join(vals, " | "))
	}
	// no preflight is ever answered, and no Access-Control-* header ever goes out
	for _, m := range []string{http.MethodOptions, http.MethodHead, http.MethodPut, http.MethodDelete, http.MethodPatch} {
		rec := settingsAPICall(h.s, settingsTestMAC, m, "/api/v1/factory", nil, map[string]string{
			"Origin": "http://evil.example", "Access-Control-Request-Method": "POST",
			"Access-Control-Request-Headers": settingsTokenHeader,
		})
		if rec.Code != http.StatusMethodNotAllowed || rec.Header().Get("Allow") != "GET, POST" {
			t.Errorf("%s: status %d Allow %q, want 405 GET, POST", m, rec.Code, rec.Header().Get("Allow"))
		}
		for k := range rec.Header() {
			if strings.HasPrefix(strings.ToLower(k), "access-control-") {
				t.Errorf("%s answered %s", m, k)
			}
		}
		settingsWantHeaders(t, h.s, rec, m)
	}
	// DNS rebinding: a Host that is not this hub's is refused before any of this runs
	req := httptest.NewRequest(http.MethodPost, "/api/v1/factory", strings.NewReader(`{}`))
	req.Host = "evil.example:" + ep
	req.Header.Set(settingsTokenHeader, tok)
	rec := httptest.NewRecorder()
	h.s.editorHandler().ServeHTTP(rec, req)
	if rec.Code != http.StatusMisdirectedRequest {
		t.Errorf("Host evil.example: status %d, want 421", rec.Code)
	}
	if n := h.fake.count(); n != 0 {
		t.Errorf("cross-origin calls dialed the orb %d times, want none", n)
	}
}

func TestSettingsH4ResetAndUnpair(t *testing.T) {
	h := settingsHubWith(t, newSettingsFake(), true)
	for _, p := range []string{"/api/v1/factory", "/api/v1/factory/wait", "/api/v1/factory/cancel"} {
		if rec := settingsAPICall(h.s, settingsTestMAC, http.MethodPost, p, []byte(`{}`), nil); rec.Code != http.StatusOK {
			t.Errorf("POST %s: status %d body %.200s", p, rec.Code, rec.Body)
		}
	}
	if n := h.fake.apiCount(); n != 3 {
		t.Errorf("the factory routes reached the orb %d times, want 3", n)
	}
	// another caller: relayed, and the hub keeps its own row
	rec := settingsAPICall(h.s, settingsTestMAC, http.MethodPost, "/api/v1/paired/remove", []byte(`{"id":"0123456789abcdef"}`), nil)
	if rec.Code != http.StatusOK || rec.Header().Get(settingsPairHeader) != "" {
		t.Errorf("removing another caller: status %d pair %q", rec.Code, rec.Header().Get(settingsPairHeader))
	}
	if _, ok := settingsPairingsOnDisk(t, h.s)[settingsTestMAC]; !ok {
		t.Error("removing another caller dropped the hub's own row")
	}
	if _, _, ok := h.s.pairEntry(h.ip); !ok {
		t.Error("removing another caller unpaired the hub")
	}
	// over ORB_AUTH_BODY_MAX: 413, no dial
	before := h.fake.apiCount()
	rec = settingsAPICall(h.s, settingsTestMAC, http.MethodPost, "/api/v1/paired/remove",
		[]byte(`{"id":"`+settingsTestCalID+`","pad":"`+strings.Repeat("x", 1000)+`"}`), nil)
	settingsWantRefusal(t, rec, http.StatusRequestEntityTooLarge, "hub.refuse.proxy-body-over-cap", "a 1 KB paired/remove")
	if n := h.fake.apiCount() - before; n != 0 {
		t.Errorf("the over-cap remove dialed %d times", n)
	}
	// the orb refuses the removal: nothing is dropped
	h.fake.program("/api/v1/paired/remove", settingsAnswer{status: http.StatusBadRequest, body: []byte(`{"error":"no such caller"}`)})
	rec = settingsAPICall(h.s, settingsTestMAC, http.MethodPost, "/api/v1/paired/remove", []byte(`{"id":"`+settingsTestCalID+`"}`), nil)
	if rec.Code != http.StatusBadRequest || rec.Header().Get(settingsPairHeader) != "" {
		t.Errorf("a refused self-removal: status %d pair %q", rec.Code, rec.Header().Get(settingsPairHeader))
	}
	if _, ok := settingsPairingsOnDisk(t, h.s)[settingsTestMAC]; !ok {
		t.Error("a self-removal the orb refused dropped the hub's row")
	}
	// the hub's own caller: relayed, the row is gone from pairings.json, the pair header goes out
	h.fake.program("/api/v1/paired/remove", settingsAnswer{body: []byte(`{"removed":"` + settingsTestCalID + `"}`)})
	before = h.fake.apiCount()
	rec = settingsAPICall(h.s, settingsTestMAC, http.MethodPost, "/api/v1/paired/remove", []byte(`{"id":"`+settingsTestCalID+`"}`), nil)
	if rec.Code != http.StatusOK || rec.Header().Get(settingsPairHeader) != "needed" {
		t.Errorf("removing the hub itself: status %d pair %q body %.200s", rec.Code, rec.Header().Get(settingsPairHeader), rec.Body)
	}
	if !strings.Contains(rec.Body.String(), `"removed"`) {
		t.Errorf("the orb's answer did not pass through: %.200s", rec.Body)
	}
	if n := h.fake.apiCount() - before; n != 1 {
		t.Errorf("the self-removal reached the orb %d times, want 1", n)
	}
	if _, ok := settingsPairingsOnDisk(t, h.s)[settingsTestMAC]; ok {
		t.Error("the hub's row is still in pairings.json after the orb removed it")
	}
	// and the next call is the hub's own 401, with the header, without a dial
	before = h.fake.apiCount()
	rec = settingsAPICall(h.s, settingsTestMAC, http.MethodGet, "/api/v1/home", nil, nil)
	settingsWantRefusal(t, rec, http.StatusUnauthorized, "hub.refuse.settings-unpaired", "the call after unpairing")
	if rec.Header().Get(settingsPairHeader) != "needed" || h.fake.apiCount() != before {
		t.Errorf("after unpairing: pair %q, %d dials", rec.Header().Get(settingsPairHeader), h.fake.apiCount()-before)
	}

	t.Run("the row cannot be written", func(t *testing.T) {
		h := settingsHubWith(t, newSettingsFake(), true)
		h.fake.program("/api/v1/paired/remove", settingsAnswer{body: []byte(`{"removed":"` + settingsTestCalID + `"}`)})
		if _, _, ok := h.s.pairEntry(h.ip); !ok { // loaded before the store breaks
			t.Fatal("not paired")
		}
		if err := os.Mkdir(h.s.pairPath+".tmp", 0o700); err != nil {
			t.Fatal(err)
		}
		rec := settingsAPICall(h.s, settingsTestMAC, http.MethodPost, "/api/v1/paired/remove", []byte(`{"id":"`+settingsTestCalID+`"}`), nil)
		settingsWantRefusal(t, rec, http.StatusInternalServerError, "hub.refuse.pair-forget-not-written", "a self-removal the hub cannot write")
		if strings.Contains(rec.Body.String(), `"removed"`) {
			t.Errorf("the orb's answer leaked into the 500: %.200s", rec.Body)
		}
		if h.fake.apiCount() != 1 {
			t.Errorf("the orb saw %d calls, want the one removal", h.fake.apiCount())
		}
	})
}

func TestSettingsH5SizeTimeShape(t *testing.T) {
	h := settingsHubWith(t, newSettingsFake(), true)
	// an answer over proxyResponseCap is cut there
	h.fake.program("/api/v1/sd/ls", settingsAnswer{size: 9 << 20})
	rec := settingsAPICall(h.s, settingsTestMAC, http.MethodGet, "/api/v1/sd/ls", nil, nil)
	if rec.Code != http.StatusOK || rec.Body.Len() != proxyResponseCap {
		t.Errorf("a 9 MiB answer: status %d, %d bytes, want 200 and %d", rec.Code, rec.Body.Len(), proxyResponseCap)
	}
	before := h.fake.apiCount()
	// a request body over proxyRequestCap: 413, no dial
	rec = settingsAPICall(h.s, settingsTestMAC, http.MethodPost, "/api/v1/apps/cfg", bytes.Repeat([]byte("x"), 9<<20), nil)
	if rec.Code != http.StatusRequestEntityTooLarge {
		t.Errorf("a 9 MiB request: status %d, want 413", rec.Code)
	}
	// sd/write: no declared length 400, over the write gate 413
	for _, c := range []struct {
		length int64
		status int
	}{{0, http.StatusBadRequest}, {-1, http.StatusBadRequest}, {fmUploadCap + 1, http.StatusRequestEntityTooLarge}} {
		req := httptest.NewRequest(http.MethodPost, "/api/v1/sd/write?path=/sd/maps/a.pmtiles", strings.NewReader("abc"))
		req.Host = settingsHostFor(h.s, settingsTestMAC)
		req.Header.Set(settingsTokenHeader, h.s.settingsToken(settingsTestMAC))
		req.Header.Set("Sec-Fetch-Site", "same-origin")
		req.ContentLength = c.length
		rec := httptest.NewRecorder()
		h.s.editorHandler().ServeHTTP(rec, req)
		if rec.Code != c.status {
			t.Errorf("sd/write with length %d: status %d body %.200s, want %d", c.length, rec.Code, rec.Body, c.status)
		}
	}
	if n := h.fake.apiCount() - before; n != 0 {
		t.Errorf("refused bodies dialed %d times", n)
	}
	// sd/write with a declared length streams through
	rec = settingsAPICall(h.s, settingsTestMAC, http.MethodPost, "/api/v1/sd/write?path=/sd/maps/a.pmtiles", []byte("0123456789"),
		map[string]string{"Content-Type": "application/octet-stream"})
	if rec.Code != http.StatusOK || h.fake.api[len(h.fake.api)-1].bodyLen != 10 {
		t.Errorf("sd/write: status %d", rec.Code)
	}
	// a text/html answer keeps its type, under nosniff and the settings CSP
	h.fake.program("/api/v1/sound", settingsAnswer{ctype: "text/html", body: []byte("<script>alert(1)</script>")})
	rec = settingsAPICall(h.s, settingsTestMAC, http.MethodGet, "/api/v1/sound", nil, nil)
	if rec.Code != http.StatusOK || rec.Header().Get("Content-Type") != "text/html" {
		t.Errorf("a text/html answer: status %d type %q", rec.Code, rec.Header().Get("Content-Type"))
	}
	settingsWantHeaders(t, h.s, rec, "a text/html answer")
	// the orb never answers: 502 proxy-orb-unreachable within the client's budget
	h.s.device = h.s.device.WithTimeout(400 * time.Millisecond)
	h.fake.program("/api/v1/units", settingsAnswer{hang: true})
	start := time.Now()
	rec = settingsAPICall(h.s, settingsTestMAC, http.MethodGet, "/api/v1/units", nil, nil)
	if d := time.Since(start); d > 5*time.Second {
		t.Errorf("a silent orb held the relay %s", d)
	}
	settingsWantRefusal(t, rec, http.StatusBadGateway, "hub.refuse.proxy-orb-unreachable", "a silent orb")
	settingsWantHeaders(t, h.s, rec, "a silent orb")
}

func TestSettingsH6IPChange(t *testing.T) {
	h := settingsHubWith(t, newSettingsFake(), true)
	b, ipB := settingsSecondFake(t, h)
	observe := func(s *Server, mac, ip string) {
		t.Helper()
		if _, err := s.fleet.Observe(orbfleet.Observation{MAC: mac, Instance: "orb-" + mac[6:],
			IP: ip, Port: 80, State: "associated", At: time.Now()}); err != nil {
			t.Fatal(err)
		}
	}
	observe(h.s, settingsTestMAC, h.ip)
	if rec := settingsAPICall(h.s, settingsTestMAC, http.MethodGet, "/api/v1/home", nil, nil); rec.Code != http.StatusOK || h.fake.apiCount() != 1 {
		t.Fatalf("first call: status %d, A saw %d", rec.Code, h.fake.apiCount())
	}
	// the board moved: granted at its new address, announced there
	h.s.grants.learn(ipB)
	observe(h.s, settingsTestMAC, ipB)
	rec := settingsAPICall(h.s, settingsTestMAC, http.MethodGet, "/api/v1/home", nil, nil)
	if rec.Code != http.StatusOK || b.apiCount() != 1 || h.fake.apiCount() != 1 {
		t.Errorf("after the move: status %d body %.200s, new address saw %d, old %d; want 200, 1, 1",
			rec.Code, rec.Body, b.apiCount(), h.fake.apiCount())
	}
	if b.apiCount() == 1 && b.api[0].header.Get("X-Orb-Caller") != settingsTestCalID {
		t.Errorf("the new address was not signed with the board's pairing")
	}
	// the board is gone: no live row, no grant
	if _, err := h.s.fleet.Forget(settingsTestMAC); err != nil {
		t.Fatal(err)
	}
	h.s.grants.revoke(h.ip)
	h.s.grants.revoke(ipB)
	rec = settingsAPICall(h.s, settingsTestMAC, http.MethodGet, "/api/v1/home", nil, nil)
	settingsWantRefusal(t, rec, http.StatusServiceUnavailable, "hub.refuse.settings-orb-not-found", "no live address")
	if b.apiCount() != 1 || h.fake.apiCount() != 1 {
		t.Errorf("no live address dialed: new %d old %d", b.apiCount(), h.fake.apiCount())
	}

	t.Run("the old address now announces another board", func(t *testing.T) {
		h := settingsHubWith(t, newSettingsFake(), true)
		observe(h.s, settingsOtherMAC, h.ip)
		rec := settingsAPICall(h.s, settingsTestMAC, http.MethodGet, "/api/v1/home", nil, nil)
		if rec.Code == http.StatusOK || h.fake.apiCount() != 0 {
			t.Errorf("status %d after %d dials, want a refusal and none", rec.Code, h.fake.apiCount())
		}
	})
	t.Run("the old address is granted to another paired board", func(t *testing.T) {
		h := settingsHubWith(t, newSettingsFake(), true)
		otherSecret := make([]byte, 32)
		_, _ = rand.Read(otherSecret)
		settingsWritePairings(t, h.s, map[string]pairedOrb{
			settingsTestMAC:  {ID: settingsTestCalID, Secret: hex.EncodeToString(h.secret), Name: "Orb Manager"},
			settingsOtherMAC: {ID: "5e77196500000002", Secret: hex.EncodeToString(otherSecret), Name: "Orb Manager"},
		})
		observe(h.s, settingsTestMAC, h.ip) // the stale row still names the old address
		h.s.grants.revoke(h.ip)
		h.s.grants.learnAs(h.ip, settingsOtherMAC)
		rec := settingsAPICall(h.s, settingsTestMAC, http.MethodGet, "/api/v1/home", nil, nil)
		if rec.Code == http.StatusOK || h.fake.apiCount() != 0 {
			t.Errorf("status %d body %.200s after %d dials of the other board, want a refusal and none", rec.Code, rec.Body, h.fake.apiCount())
		}
	})
}

func TestSettingsH7TwoOrbs(t *testing.T) {
	h := settingsHubWith(t, newSettingsFake(), true)
	b, ipB := settingsSecondFake(t, h)
	secretB := make([]byte, 32)
	_, _ = rand.Read(secretB)
	const idB = "5e77196500000002"
	settingsWritePairings(t, h.s, map[string]pairedOrb{
		settingsTestMAC:  {ID: settingsTestCalID, Secret: hex.EncodeToString(h.secret), Name: "Orb Manager"},
		settingsOtherMAC: {ID: idB, Secret: hex.EncodeToString(secretB), Name: "Orb Manager"},
	})
	h.s.grants.learnAs(ipB, settingsOtherMAC)
	a := h.fake
	if rec := settingsAPICall(h.s, settingsTestMAC, http.MethodGet, "/api/v1/home", nil, nil); rec.Code != http.StatusOK {
		t.Errorf("A on A: status %d body %.200s", rec.Code, rec.Body)
	}
	if rec := settingsAPICall(h.s, settingsOtherMAC, http.MethodGet, "/api/v1/home", nil, nil); rec.Code != http.StatusOK {
		t.Errorf("B on B: status %d body %.200s", rec.Code, rec.Body)
	}
	if a.apiCount() != 1 || b.apiCount() != 1 {
		t.Fatalf("A saw %d, B saw %d, want 1 each", a.apiCount(), b.apiCount())
	}
	if a.api[0].header.Get("X-Orb-Caller") != settingsTestCalID || b.api[0].header.Get("X-Orb-Caller") != idB {
		t.Errorf("each board must be signed with its own pairing: A %q B %q",
			a.api[0].header.Get("X-Orb-Caller"), b.api[0].header.Get("X-Orb-Caller"))
	}
	tokA, tokB := h.s.settingsToken(settingsTestMAC), h.s.settingsToken(settingsOtherMAC)
	for _, c := range []struct {
		what string
		mac  string
		hdr  map[string]string
		code string
	}{
		{"A's token on B's Host", settingsOtherMAC, map[string]string{settingsTokenHeader: tokA}, "hub.refuse.settings-token-missing"},
		{"B's token on A's Host", settingsTestMAC, map[string]string{settingsTokenHeader: tokB}, "hub.refuse.settings-token-missing"},
		{"A's page fetching B's relay", settingsOtherMAC, map[string]string{
			"Origin": h.s.settingsOrigin(settingsTestMAC), "Sec-Fetch-Site": "cross-site", settingsTokenHeader: tokA}, "hub.refuse.settings-cross-origin"},
		{"A's Origin with B's token on B's Host", settingsOtherMAC, map[string]string{
			"Origin": h.s.settingsOrigin(settingsTestMAC), "Sec-Fetch-Site": ""}, "hub.refuse.settings-cross-origin"},
		{"B's page fetching A's relay", settingsTestMAC, map[string]string{
			"Origin": h.s.settingsOrigin(settingsOtherMAC), "Sec-Fetch-Site": "same-site"}, "hub.refuse.settings-cross-origin"},
	} {
		rec := settingsAPICall(h.s, c.mac, http.MethodPost, "/api/v1/factory", []byte(`{}`), c.hdr)
		settingsWantRefusal(t, rec, http.StatusForbidden, c.code, c.what)
	}
	if a.apiCount() != 1 || b.apiCount() != 1 {
		t.Errorf("crossed calls dialed: A %d B %d, want 1 each", a.apiCount(), b.apiCount())
	}
}

func TestSettingsH8Unpaired(t *testing.T) {
	h := settingsHubWith(t, newSettingsFake(), false)
	for _, r := range settingsRows() {
		rec := settingsAPICall(h.s, settingsTestMAC, r[0], r[1], settingsBodyFor(r[0], r[1]), nil)
		what := r[0] + " " + r[1] + " unpaired"
		settingsWantRefusal(t, rec, http.StatusUnauthorized, "hub.refuse.settings-unpaired", what)
		if rec.Header().Get(settingsPairHeader) != "needed" {
			t.Errorf("%s: no pair header", what)
		}
		settingsWantHeaders(t, h.s, rec, what)
	}
	if n := h.fake.count(); n != 0 {
		t.Errorf("an unpaired hub dialed %d times, want none", n)
	}
}

func TestSettingsPairHeaderOnOrbRefusal(t *testing.T) {
	h := settingsHubWith(t, newSettingsFake(), true)
	for _, c := range []struct {
		what   string
		status int
		body   string
		pair   bool
	}{
		{"401 unpaired", 401, `{"error":"pair with this orb first","code":"unpaired"}`, true},
		{"401 new owner", 401, `{"error":"this orb has a new owner since this was paired: pair again","code":"paired_before_owner_change"}`, true},
		{"401 unpaired code, other words", 401, `{"error":"x","code":"unpaired"}`, true},
		{"401 bad signature", 401, `{"error":"signature does not check","code":"bad_sig"}`, false},
		{"401 not JSON", 401, `pair with this orb first`, false},
		{"401 empty", 401, ``, false},
		{"403 with the unpaired code", 403, `{"error":"pair with this orb first","code":"unpaired"}`, false},
	} {
		h.fake.program("/api/v1/home", settingsAnswer{status: c.status, body: []byte(c.body)})
		rec := settingsAPICall(h.s, settingsTestMAC, http.MethodGet, "/api/v1/home", nil, nil)
		if rec.Code != c.status || rec.Body.String() != c.body {
			t.Errorf("%s: status %d body (%d bytes) %.120s, want the orb's answer unchanged", c.what, rec.Code, rec.Body.Len(), rec.Body)
		}
		if got := rec.Header().Get(settingsPairHeader) == "needed"; got != c.pair {
			t.Errorf("%s: pair header %v, want %v", c.what, got, c.pair)
		}
		if rec.Header().Get("Content-Type") != "application/json" {
			t.Errorf("%s: Content-Type %q", c.what, rec.Header().Get("Content-Type"))
		}
		settingsWantHeaders(t, h.s, rec, c.what)
	}
	// A 401 longer than the peek is not a refusal to read: it goes on as sent, in the
	// writes it arrived in, and without the header. (Through the hub's transport no such
	// answer arrives: orbnet's signer already holds a signed 401 to 4096 bytes, stale401.)
	long := []byte(`{"error":"pair with this orb first","code":"unpaired","pad":"` + strings.Repeat("x", 5000) + `"}`)
	out := httptest.NewRecorder()
	x := &settingsRelayWriter{w: out, s: h.s, r: httptest.NewRequest(http.MethodGet, "/api/v1/home", nil), mac: settingsTestMAC}
	x.Header().Set("Content-Type", "application/json")
	x.WriteHeader(http.StatusUnauthorized)
	for i := 0; i < len(long); i += 1000 {
		if _, err := x.Write(long[i:min(i+1000, len(long))]); err != nil {
			t.Fatal(err)
		}
	}
	x.finish()
	if out.Code != http.StatusUnauthorized || !bytes.Equal(out.Body.Bytes(), long) || out.Header().Get(settingsPairHeader) != "" {
		t.Errorf("a 401 over the peek: status %d, %d of %d bytes, pair %q", out.Code, out.Body.Len(), len(long), out.Header().Get(settingsPairHeader))
	}
}
