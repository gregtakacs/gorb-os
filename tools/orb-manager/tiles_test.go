package main

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"
)

// tileUpstream is a fake OpenStreetMap: it counts requests, keeps their headers and answers
// from a programmable status.
type tileUpstream struct {
	mu     sync.Mutex
	hits   int
	hdrs   []http.Header
	status int
	cc     string
	body   []byte
}

func (u *tileUpstream) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	u.mu.Lock()
	u.hits++
	u.hdrs = append(u.hdrs, r.Header.Clone())
	status, cc, body := u.status, u.cc, u.body
	u.mu.Unlock()
	if status != http.StatusOK {
		http.Error(w, "boom", status)
		return
	}
	w.Header().Set("Content-Type", "image/png")
	if cc != "" {
		w.Header().Set("Cache-Control", cc)
	}
	_, _ = w.Write(body)
}

func (u *tileUpstream) count() int {
	u.mu.Lock()
	defer u.mu.Unlock()
	return u.hits
}

func tileHub(t *testing.T) (*settingsHub, *tileUpstream) {
	t.Helper()
	up := &tileUpstream{status: http.StatusOK, body: []byte("\x89PNG-fake-tile")}
	srv := httptest.NewServer(up)
	t.Cleanup(srv.Close)
	h := settingsHubWith(t, newSettingsFake(), true)
	h.s.tiles.base = srv.URL
	h.s.tiles.dir = filepath.Join(t.TempDir(), "tiles")
	return h, up
}

func tileGet(h *settingsHub, path string, hdr map[string]string) *httptest.ResponseRecorder {
	if hdr == nil {
		hdr = map[string]string{"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Dest": "image"}
	}
	return settingsCall(h.s, settingsTestMAC, http.MethodGet, path, hdr)
}

func TestSettingsTileFetchedOnceThenCached(t *testing.T) {
	h, up := tileHub(t)
	for i := 0; i < 3; i++ {
		rec := tileGet(h, "/orb-tiles/3/4/5.png", nil)
		if rec.Code != 200 || rec.Body.String() != string(up.body) {
			t.Fatalf("request %d: %d %q", i, rec.Code, rec.Body.String())
		}
		if ct := rec.Header().Get("Content-Type"); ct != "image/png" {
			t.Errorf("Content-Type %q", ct)
		}
	}
	if n := up.count(); n != 1 {
		t.Errorf("upstream hit %d times, want 1", n)
	}
}

func TestSettingsTileBadCoordinates(t *testing.T) {
	h, up := tileHub(t)
	for _, p := range []string{
		"/orb-tiles/20/0/0.png", "/orb-tiles/3/8/0.png", "/orb-tiles/3/0/8.png",
		"/orb-tiles/-1/0/0.png", "/orb-tiles/a/0/0.png", "/orb-tiles/3/1.5/0.png",
		"/orb-tiles/03/0/0.png", "/orb-tiles/3/+1/0.png", "/orb-tiles/3/0x1/0.png",
		"/orb-tiles/3/0/0.jpg", "/orb-tiles/3/0/0", "/orb-tiles/3/0.png", "/orb-tiles/3/0/0/0.png",
		"/orb-tiles/3/../0/0.png", "/orb-tiles/99999999999999999999/0/0.png", "/orb-tiles/3/0/0.png?x=1",
		"/orb-tiles//0/0.png", "/orb-tiles/3/%30/0.png",
	} {
		if rec := tileGet(h, p, nil); rec.Code != http.StatusBadRequest {
			t.Errorf("%s: %d, want 400", p, rec.Code)
		}
	}
	if n := up.count(); n != 0 {
		t.Errorf("upstream hit %d times for bad coordinates", n)
	}
	// the edges are tiles
	for _, p := range []string{"/orb-tiles/0/0/0.png", "/orb-tiles/19/524287/524287.png"} {
		if rec := tileGet(h, p, nil); rec.Code != 200 {
			t.Errorf("%s: %d, want 200", p, rec.Code)
		}
	}
}

func TestSettingsTileGuards(t *testing.T) {
	h, up := tileHub(t)
	if rec := tileGet(h, "/orb-tiles/1/0/0.png", map[string]string{"Sec-Fetch-Site": "cross-site"}); rec.Code != 403 {
		t.Errorf("cross-site: %d, want 403", rec.Code)
	}
	if rec := tileGet(h, "/orb-tiles/1/0/0.png", map[string]string{"X": "y"}); rec.Code != 403 {
		t.Errorf("no credential: %d, want 403", rec.Code)
	}
	rec := settingsCall(h.s, settingsTestMAC, http.MethodPost, "/orb-tiles/1/0/0.png",
		map[string]string{"Sec-Fetch-Site": "same-origin"})
	if rec.Code != http.StatusMethodNotAllowed {
		t.Errorf("POST: %d, want 405", rec.Code)
	}
	if rec := tileGet(h, "/orb-tiles/1/0/0.png?st="+h.s.settingsToken(settingsTestMAC), map[string]string{"X": "y"}); rec.Code != 400 {
		// the token is a credential, and a query on a tile path is still not a tile
		t.Errorf("token + query: %d, want 400", rec.Code)
	}
	// the route is the settings family's only: the control and editor listeners know nothing of it
	req := httptest.NewRequest(http.MethodGet, "/orb-tiles/1/0/0.png", nil)
	req.Host = "127.0.0.1:" + "1"
	req.Header.Set("Sec-Fetch-Site", "same-origin")
	rr := httptest.NewRecorder()
	h.s.editorHandler().ServeHTTP(rr, req)
	if rr.Code == 200 {
		t.Errorf("a non-settings Host was served a tile")
	}
	if n := up.count(); n != 0 {
		t.Errorf("upstream hit %d times by refused requests", n)
	}
}

func TestSettingsTileUpstreamRequestIsHonest(t *testing.T) {
	h, up := tileHub(t)
	hdr := map[string]string{
		"Sec-Fetch-Site": "same-origin", "Referer": h.s.settingsOrigin(settingsTestMAC) + "/",
		"Cookie": "a=b", "Origin": h.s.settingsOrigin(settingsTestMAC), "X-Orb-Sig": "s",
		"X-Orb-Settings-Token": h.s.settingsToken(settingsTestMAC), "User-Agent": "Browser " + settingsTestMAC,
		"Authorization": "Bearer x", "X-Forwarded-For": "10.0.0.1",
	}
	if rec := tileGet(h, "/orb-tiles/2/1/1.png", hdr); rec.Code != 200 {
		t.Fatalf("%d", rec.Code)
	}
	if up.count() != 1 {
		t.Fatalf("hits %d", up.count())
	}
	got := up.hdrs[0]
	if ua := got.Get("User-Agent"); ua != mapsUserAgent() || !strings.Contains(ua, version) {
		t.Errorf("User-Agent %q", ua)
	}
	for k, v := range got {
		kl := strings.ToLower(k)
		for _, bad := range []string{"referer", "cookie", "origin", "x-orb", "authorization", "x-forwarded"} {
			if strings.HasPrefix(kl, bad) {
				t.Errorf("upstream got header %s", k)
			}
		}
		for _, one := range v {
			if strings.Contains(strings.ToLower(one), strings.ToLower(settingsTestMAC)) {
				t.Errorf("upstream header %s carries the MAC: %q", k, one)
			}
		}
	}
}

func TestSettingsTileUpstreamErrorIsNotCached(t *testing.T) {
	h, up := tileHub(t)
	up.status = http.StatusInternalServerError
	if rec := tileGet(h, "/orb-tiles/2/1/1.png", nil); rec.Code != http.StatusBadGateway {
		t.Fatalf("upstream 500: %d, want 502", rec.Code)
	}
	if ents, _ := os.ReadDir(h.s.tiles.dir); len(ents) != 0 {
		t.Errorf("an error was cached: %v", ents)
	}
	up.mu.Lock()
	up.status = http.StatusOK
	up.mu.Unlock()
	if rec := tileGet(h, "/orb-tiles/2/1/1.png", nil); rec.Code != 200 {
		t.Errorf("after recovery: %d", rec.Code)
	}
	if n := up.count(); n != 2 {
		t.Errorf("upstream hits %d, want 2", n)
	}
	// a 200 that is not a PNG is an error too
	up.mu.Lock()
	up.hits = 0
	up.mu.Unlock()
	h.s.tiles.dir = filepath.Join(t.TempDir(), "other")
	bad := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html")
		_, _ = w.Write([]byte("<html>blocked</html>"))
	}))
	defer bad.Close()
	h.s.tiles.base = bad.URL
	if rec := tileGet(h, "/orb-tiles/2/1/1.png", nil); rec.Code != http.StatusBadGateway {
		t.Errorf("non-png: %d, want 502", rec.Code)
	}
}

func TestSettingsTileTTLAndExpiry(t *testing.T) {
	if d := tileTTL(http.Header{}); d != tilesMinTTL {
		t.Errorf("default ttl %v", d)
	}
	if d := tileTTL(http.Header{"Cache-Control": {"max-age=60"}}); d != tilesMinTTL {
		t.Errorf("a short max-age lowered the floor: %v", d)
	}
	if d := tileTTL(http.Header{"Cache-Control": {"public, max-age=2592000"}}); d != 30*24*time.Hour {
		t.Errorf("long max-age: %v", d)
	}
	if d := tileTTL(http.Header{"Expires": {time.Now().Add(20 * 24 * time.Hour).UTC().Format(http.TimeFormat)}}); d < 19*24*time.Hour {
		t.Errorf("long Expires: %v", d)
	}
	// an expired file is fetched again; when the upstream is down it is served stale
	h, up := tileHub(t)
	tileGet(h, "/orb-tiles/1/0/0.png", nil)
	h.s.tiles.store("1_0_0.tile", up.body, -time.Hour)
	if rec := tileGet(h, "/orb-tiles/1/0/0.png", nil); rec.Code != 200 || up.count() != 2 {
		t.Errorf("expired: %d, hits %d", rec.Code, up.count())
	}
	h.s.tiles.store("1_0_0.tile", up.body, -time.Hour)
	up.mu.Lock()
	up.status = http.StatusBadGateway
	up.mu.Unlock()
	if rec := tileGet(h, "/orb-tiles/1/0/0.png", nil); rec.Code != 200 {
		t.Errorf("stale on upstream failure: %d", rec.Code)
	}
}

func TestSettingsTileCacheEvictionKeepsBound(t *testing.T) {
	h, up := tileHub(t)
	up.body = []byte(strings.Repeat("p", 1000))
	h.s.tiles.max = 10_000
	for i := 0; i < 40; i++ {
		if rec := tileGet(h, "/orb-tiles/6/"+itoa(i)+"/0.png", nil); rec.Code != 200 {
			t.Fatalf("tile %d: %d", i, rec.Code)
		}
		// distinct mtimes so "oldest" is well defined on coarse clocks
		p := filepath.Join(h.s.tiles.dir, "6_"+itoa(i)+"_0.tile")
		_ = os.Chtimes(p, time.Unix(1_000_000+int64(i), 0), time.Unix(1_000_000+int64(i), 0))
	}
	var sum int64
	ents, _ := os.ReadDir(h.s.tiles.dir)
	for _, e := range ents {
		info, _ := e.Info()
		sum += info.Size()
	}
	if sum > 10_000 {
		t.Errorf("cache holds %d bytes, bound 10000", sum)
	}
	if _, err := os.Stat(filepath.Join(h.s.tiles.dir, "6_39_0.tile")); err != nil {
		t.Errorf("the newest tile was evicted: %v", err)
	}
	if _, err := os.Stat(filepath.Join(h.s.tiles.dir, "6_0_0.tile")); err == nil {
		t.Errorf("the oldest tile survived")
	}
}

func itoa(i int) string { return strconv.Itoa(i) }
