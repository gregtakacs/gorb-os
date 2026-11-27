package main

// SA1b (orb-os-net design ruling 58, as the owner clarified it): "never talks to the
// design site" (under any host it has had: nosite_test.go's siteHosts) is the rule; "never
// talks to the internet" was never the rule, and SA1 step 4 read it that way anyway. What
// that step cut is undone — every client dials the way
// it dialled before, the map tool has its OpenFreeMap planet back as the default and takes a
// source on any host, the home card draws its OpenStreetMap map again, typed orb addresses
// are not checked for being on the LAN, and the app window's Chromium runs with its own
// background networking as it always did.
//
// This file is the absence check for the UNDO, the counterpart of sa1_removed_test.go's
// absence check for the site: it pins that the LAN rule did not stay, and that the map came
// back. The site half of the ruling is pinned there and in nosite_test.go, and nothing here
// loosens it.

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// A typed address is a question to ask, not a scope to inspect: SA1 added a refusal here
// ("is not on your local network") on the theory that the hub would refuse the dial anyway.
// It will not refuse it, so the refusal has to go with the theory — otherwise the operator
// with an orb on a Tailscale address or a public one is told their own board is off limits.
// The two doors that take a typed address are /api/allow-ip, which only grants, and
// /api/orb/add, which dials first: one is checked by what it grants, the other by the
// sentence it answers with.
func TestATypedOrbAddressIsNotCheckedForBeingLocal(t *testing.T) {
	s := newHub()
	s.statePath = t.TempDir() + "/state.json"

	for _, ip := range []string{"198.51.100.23", "100.100.55.7", "127.0.0.1", "192.168.1.40"} {
		code, env := postJSONHandler(t, s.handleAllowIP, `{"ip":"`+ip+`"}`)
		if code != http.StatusOK || env["ok"] != true {
			t.Errorf("allow %s: %d %v", ip, code, env["error"])
			continue
		}
		if !s.grants.allowed(ip) {
			t.Errorf("allow %s answered ok and granted nothing", ip)
		}
	}

	// A public address typed into the add dialog reaches the dial: the answer is the
	// hub's "nothing answered there" sentence, and not one about the address's scope.
	// (The dial fails fast on a TEST-NET address wherever this runs; whatever the failure
	// is, the point is which sentence the door chose.)
	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPost, "/api/orb/add",
		strings.NewReader(`{"ip":"198.51.100.23"}`))
	req.Header.Set("Content-Type", "application/json")
	s.handleOrbAdd(rec, req)
	body := rec.Body.String()
	// The exact SA1 sentences, not the words around them: "LAN" alone would flag a
	// payload that merely explains something, and a pin that cries wolf gets deleted.
	for _, gone := range []string{"is not on your local network", "only talks to orbs"} {
		if strings.Contains(body, gone) {
			t.Errorf("the add door refuses a typed address by scope again (%q): %s", gone, body)
			break
		}
	}
	if rec.Code == http.StatusOK {
		t.Errorf("a black-holed address was adopted: %s", body)
	}
	if !strings.Contains(body, "no orb answering at 198.51.100.23") {
		t.Errorf("the add door answered something other than its dial failure: %s", body)
	}
}

// The map tool's source is the internet's planet again: the default is OpenFreeMap, an
// internet source is accepted, and the answer names the default so the row can show it.
// The rest of this file's map pins are in maps_test.go, which is the integration suite for
// the tool restored along with the tool.
func TestMapTilesSourceHasItsInternetDefault(t *testing.T) {
	s := newHub()
	s.statePath = t.TempDir() + "/state.json"
	rec := httptest.NewRecorder()
	s.handleMapsSource(rec, httptest.NewRequest(http.MethodGet, "/api/maps/source", nil))
	// The row reads what the door answers, and the door answers the default: an empty
	// tilejson with a default beside it is the shape that shows OpenFreeMap's planet in
	// the box as the thing it is.
	answer := rec.Body.String()
	if !strings.Contains(answer, `"default":"`+defaultMapTiles+`"`) {
		t.Errorf("GET /api/maps/source did not name its default: %s", answer)
	}
	if src := s.maps.source(); src != defaultMapTiles {
		t.Errorf("with no source set the tool offers %q, want %q", src, defaultMapTiles)
	}
	if stored := s.maps.stored(); stored != "" {
		t.Errorf("the default is stored as %q, want the empty string", stored)
	}
	if u, err := mapsURL("https://tiles.openfreemap.org/planet"); err != nil || u.Host != "tiles.openfreemap.org" {
		t.Errorf("the OpenFreeMap planet refused as a source: %v %v", u, err)
	}
}

// The home card's map, pinned where it lives: the div in the page, the loader and the tiles
// in the tab's JS, the box's size in the CSS, and the vendored library the hub serves. The
// library is BSD-2 and byte-identical to the copy this repo has always carried — see
// `git diff integration -- tools/orb-manager/web/vendor/leaflet`.
func TestTheHomeCardStillDrawsAMap(t *testing.T) {
	page := readFile(t, "web/index.html")
	if !strings.Contains(page, `id="home-map" class="homemap"`) {
		t.Error("the home card lost its map div")
	}
	tabs := readFile(t, "web/tabs.js")
	for _, want := range []string{
		"/web/vendor/leaflet/leaflet.js",
		"/web/vendor/leaflet/leaflet.css",
		"/web/vendor/leaflet/images/",
		"tile.openstreetmap.org/{z}/{x}/{y}.png",
		"homeMap.on(\"click\"", // a click on the map is still a way to name a place
	} {
		if !strings.Contains(tabs, want) {
			t.Errorf("the home map is not the integration one, missing %q", want)
		}
	}
	if css := readFile(t, "web/app.css"); !strings.Contains(css, ".homemap{") {
		t.Error("the map box lost its size")
	}

	// And it is served: the page loads Leaflet from the hub, so the file has to come back
	// through the same /web/ door app.js does.
	_, srv := securedHub(t)
	for _, p := range []string{"/web/vendor/leaflet/leaflet.js", "/web/vendor/leaflet/leaflet.css",
		"/web/vendor/leaflet/images/marker-icon.png"} {
		resp, err := http.Get(srv.URL + p)
		if err != nil {
			t.Fatalf("GET %s: %v", p, err)
		}
		body := readAll(t, resp)
		resp.Body.Close()
		if resp.StatusCode != http.StatusOK || len(body) < 600 {
			t.Errorf("GET %s = %d, %d bytes: the vendored map library is not being served",
				p, resp.StatusCode, len(body))
			continue
		}
		// Bytes that merely arrived are not the library: the JS and the CSS name
		// themselves, so a stub or an error page drawn with 200 cannot pass.
		if strings.HasSuffix(p, ".js") && !strings.Contains(body, "Leaflet") {
			t.Errorf("GET %s is not Leaflet (%d bytes)", p, len(body))
		}
		if strings.HasSuffix(p, ".css") && !strings.Contains(body, ".leaflet-pane") {
			t.Errorf("GET %s is not Leaflet's stylesheet (%d bytes)", p, len(body))
		}
	}
}
