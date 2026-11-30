package main

// SA1b (orb-os-net design ruling 58, as the owner clarified it): "never talks to the
// design site" (under any host it has had: nosite_test.go's siteHosts) is the rule; "never
// talks to the internet" was never the rule, and SA1 step 4 read it that way anyway. What
// that step cut is undone — every client dials the way
// it dialled before, the map tool has its OpenFreeMap planet back as the default and takes a
// source on any host, the home map draws its OpenStreetMap tiles again (under
// om-settings §6.1 the card left Orb Manager's own page and the map lives on the embedded
// orb settings page, pinned here at its new address), typed orb addresses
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
	"os"
	"path/filepath"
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

// The home map, pinned where it lives since om-settings §6.1 (step 5): the orb's own
// settings page, framed inside Orb Manager by the settings Host. Ruling 58 kept the map in
// Orb Manager's hands; it did not say which document draws it, and the face that framed it
// is now the one that carries it. Pinned at the new address three ways: the page's Leaflet
// loader and its OpenStreetMap tiles are the integration ones (unpkg 1.9.4, OSM raster —
// the same library and tile host the hub's card carried, now fetched by the page on the
// device), a click on the map still names a place, and the CSP the settings Host serves the
// document with admits both hosts, or the map is a dead box inside the frame.
func TestTheHomeMapLivesOnTheOrbSettingsPage(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("..", "..", "main", "net", "settings.html"))
	if err != nil {
		t.Fatalf("main/net/settings.html: %v", err)
	}
	page := string(raw)
	for _, want := range []string{
		`var LEAFLET = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.";`,
		`"https://tile.openstreetmap.org/{z}/{x}/{y}.png"`,
		`HOSTED ? "/orb-tiles/{z}/{x}/{y}.png"`,
		`lmap.on("click", function (e) { propose(e.latlng.lat, e.latlng.lng); });`, // a click on the map is still a way to name a place
	} {
		if !strings.Contains(page, want) {
			t.Errorf("the orb settings page's home map is not the integration one, missing %q", want)
		}
	}

	// And the frame admits it: the document as the settings Host serves it must carry a
	// CSP whose script and style sources include unpkg (the loader's two files) and whose
	// img sources include the tile host, or the pin above is markup a browser refuses.
	h := settingsHubWith(t, newSettingsFake(), true)
	rec := h.doc("")
	settingsWantHeaders(t, h.s, rec, "the document")
	csp := rec.Header().Get("Content-Security-Policy")
	for _, clause := range []string{
		"script-src 'self' 'unsafe-inline' https://unpkg.com;",
		"style-src 'self' 'unsafe-inline' https://unpkg.com;",
		"img-src 'self' data: blob: https://unpkg.com;",
	} {
		if !strings.Contains(csp, clause) {
			t.Errorf("the settings document's CSP does not carry %q — the page's home map cannot load under it: %s", clause, csp)
		}
	}
}
