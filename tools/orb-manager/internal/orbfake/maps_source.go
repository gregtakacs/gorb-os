package orbfake

import (
	"encoding/json"
	"net/http"
	"strings"
)

// The maps' tile source, as main/net/orb_net.c's h_maps_source_get/post (plan §67.11): the
// TileJSON the orb's page makes the maps from, kept on the orb; "" goes back to the default.
const fakeTilesDefault = "https://tiles.openfreemap.org/planet"

func tilesOK(u string) bool {
	if u == "" || len(u) > 200 {
		return false
	}
	h := strings.TrimPrefix(strings.TrimPrefix(u, "https://"), "http://")
	if h == u || h == "" || h[0] == '/' {
		return false
	}
	for _, c := range []byte(u) {
		if c < 0x21 || c > 0x7e || c == '"' || c == '\\' {
			return false
		}
	}
	return true
}

func (o *Orb) serveMapsSource(w http.ResponseWriter) {
	o.mu.Lock()
	u := o.mapTiles
	o.mu.Unlock()
	if u == "" {
		u = fakeTilesDefault
	}
	b, _ := json.Marshal(map[string]string{"tilejson": u, "default": fakeTilesDefault})
	writeJSON(w, 200, string(b))
}

func (o *Orb) serveMapsSourcePost(w http.ResponseWriter, r *http.Request) {
	body, ok := readBoundedBody(w, r, 264)
	if !ok {
		return
	}
	var req struct {
		TileJSON *string `json:"tilejson"`
	}
	if json.Unmarshal(body, &req) != nil || req.TileJSON == nil {
		writeJSON(w, 400, `{"error":"no tilejson in body"}`)
		return
	}
	u := *req.TileJSON
	if u != "" && u != fakeTilesDefault && !tilesOK(u) {
		writeJSON(w, 400, `{"error":"a map tiles source is an http(s) URL with a host"}`)
		return
	}
	if u == fakeTilesDefault {
		u = ""
	}
	o.mu.Lock()
	o.mapTiles = u
	o.mu.Unlock()
	o.serveMapsSource(w)
}
