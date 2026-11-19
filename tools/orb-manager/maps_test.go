package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// The map tool's forwarder (maps.go, radar-plan §2.4 and §0 ruling 10): the hub asks a
// tile host as gorb-os, and only the host the Map tiles row names or the tile hosts its
// TileJSON lists. SA1-4 (ruling 58) narrowed where that source may be: an owner-set URL
// on the local network or nothing at all — no default, no internet tiles, and the
// dialer in internal/lanonly refuses off-LAN whatever any earlier check believed.

type tileHosts struct {
	src, tiles *httptest.Server
	ua         atomic.Value
	inFlight   int32
	peak       int32
	slow       time.Duration
	body       func(r *http.Request) string
}

func newTileHosts(t *testing.T) *tileHosts {
	h := &tileHosts{}
	h.tiles = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		h.ua.Store(r.Header.Get("User-Agent"))
		n := atomic.AddInt32(&h.inFlight, 1)
		for {
			p := atomic.LoadInt32(&h.peak)
			if n <= p || atomic.CompareAndSwapInt32(&h.peak, p, n) {
				break
			}
		}
		time.Sleep(h.slow)
		atomic.AddInt32(&h.inFlight, -1)
		w.Header().Set("Content-Type", "application/x-protobuf")
		_, _ = w.Write([]byte("tile " + r.URL.Path))
	}))
	h.src = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		h.ua.Store(r.Header.Get("User-Agent"))
		w.Header().Set("Content-Type", "application/json")
		if h.body != nil {
			_, _ = w.Write([]byte(h.body(r)))
			return
		}
		_, _ = w.Write([]byte(`{"tiles":["` + h.tiles.URL + `/planet/2026/{z}/{x}/{y}.pbf"]}`))
	}))
	t.Cleanup(func() { h.src.Close(); h.tiles.Close() })
	return h
}

func mapsFetch(t *testing.T, s *Server, u string) *httptest.ResponseRecorder {
	t.Helper()
	return rawCall(t, s, http.MethodGet, "/api/maps/fetch?u="+url.QueryEscape(u), nil)
}

func mapsSource(t *testing.T, s *Server, src string) map[string]any {
	t.Helper()
	body, _ := json.Marshal(map[string]string{"tilejson": src})
	return designCall(t, s, http.MethodPost, "/api/maps/source", body)
}

// mapRefusal is the error text a refused source or fetch comes back with.
func mapRefusal(t *testing.T, env map[string]any) string {
	t.Helper()
	msg, _ := env["error"].(string)
	return msg
}

// A fresh hub names no source: the row is empty, no default is offered, and the
// fetch door answers 409 with the sentence that tells the owner what to type.
func TestMapsSourceHasNoDefault(t *testing.T) {
	s := newHub()
	env := designCall(t, s, http.MethodGet, "/api/maps/source", nil)
	d := env["data"].(map[string]any)
	if d["tilejson"] != "" {
		t.Fatalf("a fresh hub invents a map source: %v", d["tilejson"])
	}
	if _, offered := d["default"]; offered {
		t.Errorf("the row offers a default after all: %v", offered)
	}
	if ua := d["userAgent"].(string); !strings.HasPrefix(ua, "gorb-os/") || !strings.Contains(ua, "github.com/gregtakacs/gorb-os") {
		t.Errorf("the User-Agent names the app and its home: %q", ua)
	}
	rec := mapsFetch(t, s, "http://127.0.0.1:1/tiles")
	if rec.Code != http.StatusConflict {
		t.Fatalf("a hub with no source is not ready, not forbidden: %d", rec.Code)
	}
	for _, want := range []string{"no Map tiles source is set", "OpenMapTiles TileJSON served on your own network"} {
		if !strings.Contains(rec.Body.String(), want) {
			t.Errorf("the refusal %q lacks %q", rec.Body, want)
		}
	}
}

// The Map tiles row takes a local address or nothing: a public host, an internet
// name, credentials, a wrong scheme, a zone or plain prose are all refused, and
// the refusal says what to type instead.
func TestMapsSourceMustBeLocal(t *testing.T) {
	s := newHub()
	for _, bad := range []string{
		"https://tiles.example.net/{z}/{x}/{y}.png",
		"http://8.8.8.8/planet/tiles",
		"https://tiles.example.com/planet",
		"ftp://192.168.1.20/planet/tiles.json",
		"file:///etc/passwd",
		"http://user:pw@192.168.1.20/planet/tiles.json",
		"//192.168.1.20/planet/tiles.json",
		"tiles.json",
		"ftp://[fe80::1%25eth0]/tiles",
	} {
		env := mapsSource(t, s, bad)
		if env["ok"] != false {
			t.Errorf("source %q accepted: %v", bad, env)
			continue
		}
		msg := mapRefusal(t, env)
		for _, want := range []string{"must be on your own network", "host is a local address"} {
			if !strings.Contains(msg, want) {
				t.Errorf("the refusal for %q, %q, lacks %q", bad, msg, want)
			}
		}
	}
	if got := s.maps.stored(); got != "" {
		t.Errorf("a refused save still wrote the source: %q", got)
	}
}

// localhost and IP literals of routable and local ranges are the source; the
// choice survives a restart in the state file, and an empty POST clears the row
// back to no source at all.
func TestMapsSourceAcceptsLocalHostsAndPersists(t *testing.T) {
	path := filepath.Join(t.TempDir(), "state.json")
	s := newHub()
	s.statePath = path
	for _, ok := range []string{
		"http://192.168.1.20:8080/planet/tiles.json",
		"http://10.0.0.5/tiles",
		"http://[fd00::11]:8080/planet/tiles.json",
		"http://localhost:8080/planet/tiles.json",
		"http://LOCALHOST/tiles",
	} {
		if env := mapsSource(t, s, ok); env["ok"] != true {
			t.Errorf("source %q refused: %v", ok, env)
		}
		if got := s.maps.stored(); got != ok {
			t.Errorf("source %q saved as %q", ok, got)
		}
	}
	cold := newHub()
	cold.statePath = path
	cold.loadState()
	if got := cold.maps.source(); got != "http://LOCALHOST/tiles" {
		t.Errorf("the source survives a restart: %q", got)
	}
	if env := mapsSource(t, cold, ""); env["ok"] != true || cold.maps.stored() != "" || env["data"].(map[string]any)["tilejson"] != "" {
		t.Errorf("an empty source is no source again: %v", env)
	}
}

// A state file from an older hub that still names an internet source loads as no
// source: the row falls back to empty, and nothing is fetched from it.
func TestMapsAnInternetSourceFromAnOlderHubIsDropped(t *testing.T) {
	path := filepath.Join(t.TempDir(), "state.json")
	if err := os.WriteFile(path, []byte(`{"version":3,"mapTiles":"https://tiles.example.com/planet"}`), 0o600); err != nil {
		t.Fatal(err)
	}
	s := newHub()
	s.statePath = path
	s.loadState()
	if got := s.maps.source(); got != "" {
		t.Errorf("an internet source survived a load: %q", got)
	}
	if rec := mapsFetch(t, s, "https://tiles.example.com/planet"); rec.Code != http.StatusBadRequest {
		t.Errorf("the internet URL itself is refused at the door, not fetched: %d", rec.Code)
	}
}

// The forwarder is not an open proxy and it never leaves the LAN: the source's
// TileJSON and only the tile hosts that TileJSON named come through, answered as
// gorb-os; a host nothing named is refused with 403, an internet URL is refused
// at the door with the row's own sentence, and no source set answers 409 first.
func TestMapsFetchIsNotAnOpenProxy(t *testing.T) {
	h := newTileHosts(t)
	s := newHub()
	other := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { _, _ = w.Write([]byte("no")) }))
	defer other.Close()
	srcURL := h.src.URL + "/planet"
	if env := mapsSource(t, s, srcURL); env["ok"] != true {
		t.Fatalf("set source: %v", env)
	}
	tile := h.tiles.URL + "/planet/2026/9/117/211.pbf"
	if rec := mapsFetch(t, s, tile); rec.Code != http.StatusForbidden {
		t.Errorf("a tile host is not fetched before the TileJSON naming it was read: %d", rec.Code)
	}
	rec := mapsFetch(t, s, srcURL)
	if rec.Code != http.StatusOK || !strings.Contains(rec.Body.String(), `"tiles"`) {
		t.Fatalf("the TileJSON comes back untouched: %d %s", rec.Code, rec.Body)
	}
	if ua, _ := h.ua.Load().(string); ua != mapsUserAgent() {
		t.Errorf("the hub asks as gorb-os: %q", ua)
	}
	rec = mapsFetch(t, s, tile)
	if rec.Code != http.StatusOK || rec.Body.String() != "tile /planet/2026/9/117/211.pbf" ||
		rec.Header().Get("Content-Type") != "application/x-protobuf" {
		t.Errorf("a tile the TileJSON names: %d %q %q", rec.Code, rec.Body, rec.Header().Get("Content-Type"))
	}
	if rec := mapsFetch(t, s, other.URL+"/anything"); rec.Code != http.StatusForbidden {
		t.Errorf("any other host is refused: %d", rec.Code)
	}
	if rec := mapsFetch(t, s, "file:///etc/passwd"); rec.Code != http.StatusBadRequest {
		t.Errorf("a non-http URL is refused: %d", rec.Code)
	}
	if rec := mapsFetch(t, s, "https://tiles.example.net/6/13/21.pbf"); rec.Code != http.StatusBadRequest {
		t.Errorf("an internet tile is refused at the door: %d", rec.Code)
	}
	mapsSource(t, s, "")
	if rec := mapsFetch(t, s, tile); rec.Code != http.StatusConflict {
		t.Errorf("clearing the row makes the hub unready, not merely unpermitted: %d", rec.Code)
	}
	req := httptest.NewRequest(http.MethodGet, "/api/maps/fetch?u="+url.QueryEscape(srcURL), nil)
	rr := httptest.NewRecorder()
	mux := http.NewServeMux()
	s.routes(mux)
	mux.ServeHTTP(rr, req)
	if rr.Code == http.StatusOK {
		t.Errorf("the forwarder wants the launch token like every control route")
	}
}

// A TileJSON read through the forwarder only ever adds hosts on the owner's own
// network: a copy naming an internet tile host learns nothing from it, and a new
// source forgets the old one's hosts.
func TestMapsTileJSONLearnsOnlyLocalHosts(t *testing.T) {
	h := newTileHosts(t)
	s := newHub()
	srcURL := h.src.URL + "/planet"
	tile := h.tiles.URL + "/planet/2026/9/117/211.pbf"
	h.body = func(r *http.Request) string {
		return `{"tiles":["https://tiles.example.net/{z}/{x}/{y}.png","` + h.tiles.URL + `/p/{z}/{x}/{y}.pbf"]}`
	}
	mapsSource(t, s, srcURL)
	if rec := mapsFetch(t, s, srcURL); rec.Code != http.StatusOK {
		t.Fatalf("fetch source: %d", rec.Code)
	}
	if rec := mapsFetch(t, s, tile); rec.Code != http.StatusOK {
		t.Errorf("the local tile host the TileJSON named is fetched: %d", rec.Code)
	}
	// The same row pointed at a second source: the first one's tile hosts are
	// not the second one's, and a TileJSON whose tiles are all internet learns
	// nothing at all.
	h2 := newTileHosts(t)
	mapsSource(t, s, h2.src.URL+"/planet")
	h2.body = func(r *http.Request) string {
		return `{"tiles":["https://tiles.example.net/{z}/{x}/{y}.png"]}`
	}
	if rec := mapsFetch(t, s, h2.src.URL+"/planet"); rec.Code != http.StatusOK {
		t.Fatalf("fetch second source: %d", rec.Code)
	}
	if rec := mapsFetch(t, s, tile); rec.Code != http.StatusForbidden {
		t.Errorf("a new source forgets the old one's tile hosts: %d", rec.Code)
	}
	if _, err := mapsURL("https://tiles.example.net/{z}/{x}/{y}.png"); err == nil {
		t.Error("the internet tile host the TileJSON named is not a URL this hub may fetch")
	}
}

// Twelve asks at once reach the tile host at most four at a time, and in parallel.
func TestMapsFetchHoldsFourInFlight(t *testing.T) {
	h := newTileHosts(t)
	h.slow = 60 * time.Millisecond
	s := newHub()
	mapsSource(t, s, h.src.URL+"/planet")
	if rec := mapsFetch(t, s, h.src.URL+"/planet"); rec.Code != http.StatusOK {
		t.Fatalf("fetch source: %d", rec.Code)
	}
	atomic.StoreInt32(&h.peak, 0)
	var wg sync.WaitGroup
	for i := 0; i < 12; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			if rec := mapsFetch(t, s, h.tiles.URL+"/t/"+string(rune('a'+i))); rec.Code != http.StatusOK {
				t.Errorf("tile %d: %d", i, rec.Code)
			}
		}(i)
	}
	wg.Wait()
	if p := atomic.LoadInt32(&h.peak); p > mapsInFlight || p < 2 {
		t.Errorf("twelve asks at once reach the tile host at most %d at a time (and in parallel): peak %d", mapsInFlight, p)
	}
}

// The URL test the row and the forwarder share: https or http, a host, no
// credentials, and a host that is localhost or a local IP literal. A name is
// refused rather than resolved; the dialer's own rule about named hosts lives in
// the dial tests, not here.
func TestMapsURLHelpers(t *testing.T) {
	for _, c := range []struct {
		in string
		ok bool
	}{
		{"http://192.168.1.20:8080/planet/tiles.json", true},
		{"http://[fd00::11]:8080/tiles", true},
		{"http://localhost:8080/tiles", true},
		{"http://LOCALHOST/tiles", true},
		{"http://192.168.1.20", true},
		{"https://10.1.2.3/planet", true},
		{"https://tiles.example.net/{z}/{x}/{y}.png", false},
		{"http://tiles.example.com/planet", false},
		{"http://8.8.8.8/planet", false},
		{"http://user@192.168.1.20/tiles", false},
		{"ftp://192.168.1.20/tiles", false},
		{"ftp://[fe80::1%25eth0]/tiles", false},
		{"", false},
		{"not a url", false},
	} {
		if _, err := mapsURL(c.in); (err == nil) != c.ok {
			t.Errorf("mapsURL(%q) err = %v, want ok = %v", c.in, err, c.ok)
		}
	}
}
