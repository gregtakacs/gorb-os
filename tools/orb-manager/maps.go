package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/lanonly"
)

// The OS maps' tool (radar-plan §2.4, R4). The page builds a place's .orbmap levels in
// the browser (web/runtime/maps@1/orbmap.js) from OpenMapTiles vector tiles, and writes
// them to the orb's card. The tiles come through here, for one reason: a tile host asks
// an offline download for a User-Agent naming the app (§0 ruling 10), and a page cannot
// set one. So the hub asks, as
//
//	gorb-os/<version> (+https://github.com/gregtakacs/gorb-os)
//
// and hands the bytes back untouched. It is not an open proxy: it answers only the
// TileJSON the Map tiles row names and the hosts that TileJSON's tile URLs point at, at
// most four requests at a time (the plan's fetch).
//
// SA1 (orb-os-net design ruling 58) narrowed where that source may be: the hub fetches
// tiles only from the owner's own network. The source is the hub's, kept in its state
// file, and there is no default — an owner who wants maps points the Map tiles row at an
// OpenMapTiles TileJSON they serve themselves, and the hub fetches nothing until then.
// Orb Manager never fetches maps from the internet, and internal/lanonly is what makes
// that true of the socket as well as of this file.

const (
	mapsInFlight = 4
	mapsBodyMax  = 8 << 20 // a z6 tile of a dense region is ~400 KB; a TileJSON is small
	mapsTimeout  = 30 * time.Second
)

// noMapSource is the refusal every door gives while the owner has named no source.
const noMapSource = "no Map tiles source is set: give the Map tiles row an OpenMapTiles TileJSON served on your own network"

// notLocalMap is the refusal for a source that is not on the owner's own network. It
// says what to type rather than only what is wrong, because the shape — a planet on
// one's own box — is the whole idea of the row.
const notLocalMap = "the Map tiles source must be on your own network: an http(s) URL whose " +
	"host is a local address, like http://192.168.1.20:8080/planet"

type mapsFwd struct {
	mu     sync.Mutex
	src    string          // the TileJSON URL; "" = the owner has set none
	hosts  map[string]bool // tile hosts the last TileJSON read through here named, all local
	sem    chan struct{}
	client *http.Client
}

func (m *mapsFwd) init() {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.sem == nil {
		m.sem = make(chan struct{}, mapsInFlight)
		// Every fetch this file makes goes out through the one door, so a source
		// that read as local to mapsURL and turned out not to be is refused by the
		// dialer before a packet leaves.
		m.client = lanonly.Client(mapsTimeout)
	}
}

// source is what the tool will fetch: the owner's URL, or "" for none. There is no
// default to fall back on; every caller has to answer for the empty case.
func (m *mapsFwd) source() string {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.src
}

// stored is what the state file keeps: "" for no source.
func (m *mapsFwd) stored() string {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.src
}

func (m *mapsFwd) set(src string) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if src != m.src {
		m.hosts = nil // the old source's tile hosts are not this one's
	}
	m.src = src
}

// mapsURL accepts an absolute http(s) URL with a host, no credentials, and that host on
// this computer or the network it sits on: localhost, or an IP literal IsLAN allows. A
// name is refused rather than resolved — the hub has no business being a resolver for
// the map tool, and the host a name happens to mean today is not a promise the owner
// made when they typed it.
func mapsURL(raw string) (*url.URL, error) {
	u, err := url.Parse(strings.TrimSpace(raw))
	if err != nil || (u.Scheme != "https" && u.Scheme != "http") || u.Host == "" || u.User != nil {
		return nil, errors.New(notLocalMap)
	}
	if !localMapHost(u) {
		return nil, errors.New(notLocalMap)
	}
	return u, nil
}

// localMapHost is the host test mapsURL applies, on a URL already parsed: a name is
// acceptable only as the literal "localhost", and otherwise the host must be an IP
// literal on the local network. A bracketed IPv6 host arrives without its brackets from
// Hostname(); a zone is not something this hub dials and refuses.
func localMapHost(u *url.URL) bool {
	if strings.Contains(u.Hostname(), "%") {
		return false
	}
	if strings.EqualFold(u.Hostname(), "localhost") {
		return true
	}
	// net.ParseIP answers nil for a name, which is the refusal too.
	return lanonly.IsLAN(net.ParseIP(u.Hostname()))
}

// allowed says whether u may be fetched, and whether it is the TileJSON itself. With no
// source set, nothing is.
func (m *mapsFwd) allowed(u *url.URL) (ok, isSource bool) {
	src := m.source()
	if src == "" {
		return false, false
	}
	su, err := url.Parse(src)
	if err != nil {
		return false, false
	}
	if u.String() == src {
		return true, true
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	return strings.EqualFold(u.Host, su.Host) || m.hosts[strings.ToLower(u.Host)], false
}

// learn records the hosts a TileJSON's tile templates name — the ones on the owner's own
// network. A template naming any other host is dropped here rather than left to be
// refused at the fetch: a TileJSON from a box on the LAN that points its tiles at the
// internet is a TileJSON this tool cannot use, and the row's answer says so.
func (m *mapsFwd) learn(body []byte) {
	var tj struct {
		Tiles []string `json:"tiles"`
	}
	if json.Unmarshal(body, &tj) != nil {
		return
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.hosts == nil {
		m.hosts = map[string]bool{}
	}
	for _, t := range tj.Tiles {
		// a template's {z}/{x}/{y} are not URL syntax; the host is all we read
		if u, err := url.Parse(strings.NewReplacer("{", "", "}", "").Replace(t)); err == nil &&
			(u.Scheme == "https" || u.Scheme == "http") && u.Host != "" && localMapHost(u) {
			m.hosts[strings.ToLower(u.Host)] = true
		}
	}
}

func mapsUserAgent() string {
	return "gorb-os/" + version + " (+https://github.com/gregtakacs/gorb-os)"
}

func (s *Server) routesMaps(mux *http.ServeMux) {
	s.maps.init()
	mux.Handle("/api/maps/source", s.requireControl(http.HandlerFunc(s.handleMapsSource)))
	mux.Handle("/api/maps/fetch", s.requireControl(http.HandlerFunc(s.handleMapsFetch)))
}

// GET answers {tilejson, userAgent} — the empty tilejson is the truth about a hub whose
// owner has set no source; POST {"tilejson": URL} sets it ("" clears it).
func (s *Server) handleMapsSource(w http.ResponseWriter, r *http.Request) {
	switch r.Method {
	case http.MethodGet:
	case http.MethodPost:
		var in struct {
			TileJSON string `json:"tilejson"`
		}
		if err := json.NewDecoder(io.LimitReader(r.Body, 4096)).Decode(&in); err != nil {
			s.jsonErr(w, "expected {\"tilejson\": URL}")
			return
		}
		src := strings.TrimSpace(in.TileJSON)
		if src != "" {
			if _, err := mapsURL(src); err != nil {
				s.jsonErr(w, err.Error())
				return
			}
		}
		s.maps.set(src)
		s.saveState()
	default:
		http.Error(w, "GET or POST", http.StatusMethodNotAllowed)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(map[string]any{"ok": true, "data": map[string]any{
		"tilejson": s.maps.source(), "userAgent": mapsUserAgent()}})
}

// GET ?u=URL: the source's TileJSON or one of its tiles, fetched as the hub, the bytes
// and the upstream status passed back. A refusal is 403 with the reason in the body, and
// a hub with no source set says so with 409 — the request is fine, the hub is not ready.
func (s *Server) handleMapsFetch(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "GET", http.StatusMethodNotAllowed)
		return
	}
	u, err := mapsURL(r.URL.Query().Get("u"))
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	if s.maps.source() == "" {
		http.Error(w, noMapSource, http.StatusConflict)
		return
	}
	ok, isSource := s.maps.allowed(u)
	if !ok {
		http.Error(w, "the hub fetches only the Map tiles source ("+s.maps.source()+") and the tile hosts it names", http.StatusForbidden)
		return
	}
	select {
	case s.maps.sem <- struct{}{}:
		defer func() { <-s.maps.sem }()
	case <-r.Context().Done():
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), mapsTimeout)
	defer cancel()
	req, _ := http.NewRequestWithContext(ctx, http.MethodGet, u.String(), nil)
	req.Header.Set("User-Agent", mapsUserAgent())
	resp, err := s.maps.client.Do(req)
	if err != nil {
		http.Error(w, "the tile host did not answer: "+err.Error(), http.StatusBadGateway)
		return
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, mapsBodyMax+1))
	if err != nil {
		http.Error(w, "the tile host's answer broke off: "+err.Error(), http.StatusBadGateway)
		return
	}
	if len(body) > mapsBodyMax {
		http.Error(w, "the tile host's answer is over 8 MB", http.StatusBadGateway)
		return
	}
	if isSource && resp.StatusCode == http.StatusOK {
		s.maps.learn(body)
	}
	if ct := resp.Header.Get("Content-Type"); ct != "" {
		w.Header().Set("Content-Type", ct)
	}
	w.Header().Set("Cache-Control", "no-store") // the page keeps tiles in its own Cache Storage
	w.WriteHeader(resp.StatusCode)
	_, _ = w.Write(body)
}
