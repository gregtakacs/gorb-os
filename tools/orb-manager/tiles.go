package main

import (
	"context"
	"encoding/binary"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

// The hosted settings page draws its location map from OpenStreetMap's raster tiles. The
// settings origin carries the orb's MAC, so the document goes out with Referrer-Policy:
// no-referrer, and OpenStreetMap's tile policy answers a browser tile request with no
// Referer with its "Access blocked" tile. The page therefore asks the hub for its tiles on
// its own origin (GET /orb-tiles/{z}/{x}/{y}.png) and the hub fetches them as itself: an
// honest User-Agent, no Referer, nothing of the browser's request, nothing naming the orb.
//
// Tile usage policy (operations.osmfoundation.org/policies/tiles): tiles are cached on disk
// for at least 7 days, longer when the upstream says so; the cache is bounded and ages out
// oldest first; upstream fetches are few at once; there is no prefetch, a tile is fetched
// only when the page shows it. An upstream failure is a 502 and is never stored.

const (
	osmTileBase    = "https://tile.openstreetmap.org"
	tilesPrefix    = "/orb-tiles/"
	tilesMinTTL    = 7 * 24 * time.Hour
	tilesInFlight  = 2
	tilesBodyMax   = 1 << 20
	tilesCacheMax  = 200 << 20 // bytes
	tilesTimeout   = 15 * time.Second
	tilesMaxZoom   = 19
	tilesHeaderLen = 8 // a cache file starts with its expiry, unix seconds, big endian
)

var tileInt = regexp.MustCompile(`^(0|[1-9][0-9]{0,7})$`)

type tileRelay struct {
	mu      sync.Mutex
	base    string // upstream, no trailing slash; "" = OpenStreetMap
	dir     string // cache directory; "" = no cache (every test hub)
	max     int64  // cache bound in bytes; 0 = tilesCacheMax
	total   int64  // bytes on disk, valid once scanned
	scanned bool
	sem     chan struct{}
	client  *http.Client
}

func (t *tileRelay) init() {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.sem == nil {
		t.sem = make(chan struct{}, tilesInFlight)
		t.client = &http.Client{
			Timeout:       tilesTimeout,
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		}
	}
}

// tileCoords reads /orb-tiles/{z}/{x}/{y}.png strictly: plain decimal integers, z in 0..19,
// x and y in 0..2^z-1. Anything else is not a tile and is never forwarded.
func tileCoords(path string) (z, x, y int, ok bool) {
	parts := strings.Split(strings.TrimPrefix(path, tilesPrefix), "/")
	if len(parts) != 3 || !strings.HasSuffix(parts[2], ".png") {
		return
	}
	parts[2] = strings.TrimSuffix(parts[2], ".png")
	for _, p := range parts {
		if !tileInt.MatchString(p) {
			return
		}
	}
	z, _ = strconv.Atoi(parts[0])
	x, _ = strconv.Atoi(parts[1])
	y, _ = strconv.Atoi(parts[2])
	if z > tilesMaxZoom || x >= 1<<z || y >= 1<<z {
		return 0, 0, 0, false
	}
	return z, x, y, true
}

func (t *tileRelay) limit() int64 {
	if t.max > 0 {
		return t.max
	}
	return tilesCacheMax
}

func (t *tileRelay) read(name string) (body []byte, fresh, have bool) {
	if t.dir == "" {
		return nil, false, false
	}
	b, err := os.ReadFile(filepath.Join(t.dir, name))
	if err != nil || len(b) <= tilesHeaderLen {
		return nil, false, false
	}
	exp := int64(binary.BigEndian.Uint64(b[:tilesHeaderLen]))
	return b[tilesHeaderLen:], time.Now().Unix() < exp, true
}

// store writes one tile through a temp file and a rename, then keeps the directory under
// its bound by removing the oldest files first.
func (t *tileRelay) store(name string, body []byte, ttl time.Duration) {
	if t.dir == "" || os.MkdirAll(t.dir, 0o755) != nil {
		return
	}
	t.mu.Lock()
	defer t.mu.Unlock()
	if !t.scanned {
		t.total = 0
		if ents, err := os.ReadDir(t.dir); err == nil {
			for _, e := range ents {
				if info, err := e.Info(); err == nil && info.Mode().IsRegular() {
					t.total += info.Size()
				}
			}
		}
		t.scanned = true
	}
	buf := make([]byte, tilesHeaderLen, tilesHeaderLen+len(body))
	binary.BigEndian.PutUint64(buf, uint64(time.Now().Add(ttl).Unix()))
	buf = append(buf, body...)
	p := filepath.Join(t.dir, name)
	var old int64
	if st, err := os.Stat(p); err == nil {
		old = st.Size()
	}
	tmp := p + ".tmp"
	if os.WriteFile(tmp, buf, 0o644) != nil {
		return
	}
	if os.Rename(tmp, p) != nil {
		_ = os.Remove(tmp)
		return
	}
	t.total += int64(len(buf)) - old
	if t.total > t.limit() {
		t.evict(name)
	}
}

// evict removes oldest-first until the directory is under 90% of its bound, never the tile
// just written. Called with t.mu held.
func (t *tileRelay) evict(keep string) {
	ents, err := os.ReadDir(t.dir)
	if err != nil {
		return
	}
	type fe struct {
		name string
		size int64
		mod  int64
	}
	var files []fe
	var sum int64
	for _, e := range ents {
		if info, err := e.Info(); err == nil && info.Mode().IsRegular() {
			files = append(files, fe{e.Name(), info.Size(), info.ModTime().UnixNano()})
			sum += info.Size()
		}
	}
	sort.Slice(files, func(i, j int) bool { return files[i].mod < files[j].mod })
	goal := t.limit() / 10 * 9
	for _, f := range files {
		if sum <= goal {
			break
		}
		if f.name == keep {
			continue
		}
		if os.Remove(filepath.Join(t.dir, f.name)) == nil {
			sum -= f.size
		}
	}
	t.total = sum
}

// tileTTL is how long a tile may be served from disk: the policy's 7 days, or the
// upstream's own Cache-Control max-age / Expires when that is longer.
func tileTTL(h http.Header) time.Duration {
	ttl := tilesMinTTL
	for _, d := range strings.Split(h.Get("Cache-Control"), ",") {
		d = strings.TrimSpace(strings.ToLower(d))
		if v, ok := strings.CutPrefix(d, "max-age="); ok {
			if n, err := strconv.ParseInt(v, 10, 64); err == nil && n > 0 {
				ttl = max(ttl, time.Duration(n)*time.Second)
			}
		}
	}
	if e, err := http.ParseTime(h.Get("Expires")); err == nil {
		ttl = max(ttl, time.Until(e))
	}
	return ttl
}

// fetch asks the upstream for one tile as the hub: the User-Agent and nothing else.
func (t *tileRelay) fetch(ctx context.Context, z, x, y int) ([]byte, time.Duration, bool) {
	select {
	case t.sem <- struct{}{}:
		defer func() { <-t.sem }()
	case <-ctx.Done():
		return nil, 0, false
	}
	base := t.base
	if base == "" {
		base = osmTileBase
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet,
		base+"/"+strconv.Itoa(z)+"/"+strconv.Itoa(x)+"/"+strconv.Itoa(y)+".png", nil)
	if err != nil {
		return nil, 0, false
	}
	req.Header.Set("User-Agent", mapsUserAgent())
	resp, err := t.client.Do(req)
	if err != nil {
		return nil, 0, false
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK || !strings.HasPrefix(resp.Header.Get("Content-Type"), "image/png") {
		return nil, 0, false
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, tilesBodyMax+1))
	if err != nil || len(body) == 0 || len(body) > tilesBodyMax {
		return nil, 0, false
	}
	return body, tileTTL(resp.Header), true
}

// settingsTile is GET /orb-tiles/{z}/{x}/{y}.png on a settings Host. The credential is the
// statics' (the token, or the browser saying this origin's own page asked: an <img> cannot
// carry the header). Coordinates are checked before anything is read or dialed.
func (s *Server) settingsTile(w http.ResponseWriter, r *http.Request, mac string) {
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
	z, x, y, ok := tileCoords(r.URL.Path)
	if !ok || r.URL.RawQuery != "" || r.URL.RawPath != "" {
		w.WriteHeader(http.StatusBadRequest)
		return
	}
	t := &s.tiles
	t.init()
	name := strconv.Itoa(z) + "_" + strconv.Itoa(x) + "_" + strconv.Itoa(y) + ".tile"
	body, fresh, have := t.read(name)
	if !fresh {
		b, ttl, got := t.fetch(r.Context(), z, x, y)
		switch {
		case got:
			body = b
			t.store(name, b, ttl)
		case have: // the upstream is down: an expired tile beats a blank one
		default:
			w.WriteHeader(http.StatusBadGateway)
			return
		}
	}
	h := w.Header()
	h.Set("Content-Type", "image/png")
	h.Set("Content-Length", strconv.Itoa(len(body)))
	h.Set("Cache-Control", "private, max-age=86400")
	if r.Method == http.MethodGet {
		_, _ = w.Write(body)
	}
}
