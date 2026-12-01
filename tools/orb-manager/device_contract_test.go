package main

import (
	"encoding/json"
	"hash/crc32"
	"io"
	"net/http"
	"net/http/httptest"
	"reflect"
	"regexp"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfleet"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// orbNet is the one path every pin in this file reads from.
const orbNet = "main/net/orb_net.c"

// The device verbs, pinned to the firmware source rather than to anybody's reading
// of it, in the same arrangement firmware_contract_test.go uses for the theme
// surface: the double and the client are both checked against main/net/orb_net.c,
// so the two can only agree by both being right.
//
// Before this file the allowlist check saw only the /api/v1/sd rows. Every other
// device route in deviceRoutes — wifi/scan, wifi/join, wifi/ap, config, reboot —
// was asserted by nothing but the client that calls it, which is exactly the
// arrangement that let the ?name= break through.

// deviceHandlers names the C function behind each verb, so a rename in the
// firmware fails these pins loudly instead of turning them into a vacuous pass.
var deviceHandlers = map[string]string{
	"scan":  "h_wifi_scan",
	"join":  "h_wifi_join",
	"ap":    "h_wifi_ap",
	"confG": "h_config_get",
	"confP": "h_config_post",
	"nameP": "h_name_post",
	"boot":  "h_reboot",
	"scr":   "h_screen",
	"stat":  "h_status",
}

func handler(t *testing.T, src, which string) string {
	t.Helper()
	name, ok := deviceHandlers[which]
	if !ok {
		t.Fatalf("no handler registered for %q", which)
	}
	return cFunction(t, src, name)
}

// The literals the fake answers with must be literals the firmware answers with.
// Anything else is the double inventing a shape and the client believing it.
func TestDeviceVerbBodiesAreTheFirmwaresOwnWords(t *testing.T) {
	src := firmwareFile(t, orbNet)
	cases := []struct {
		which  string
		bodies []string
	}{
		// words-all: the refusals of the doors the orb's own pages call carry their words code
		// (orb.err.<code>, main/net/words.en.json); config's, the hub's door, do not.
		{"scan", []string{`{"status":"scanning"}`, `{"error":"busy","code":"setup_busy", "detail":"association in progress"}`, `{"error":"scan timed out","code":"scan_timed_out"}`, `{"error":"scan failed","code":"scan_failed"}`}},
		{"join", []string{`{"state":"joining"}`, `{"error":"ssid required or too long","code":"ssid_required"}`, `{"error":"body too large","code":"body_too_large"}`, `{"error":"content-length required","code":"content_length_required"}`, `{"error":"tz rejected","code":"tz_rejected"}`}},
		{"ap", []string{`{"state":"ap_closing"}`, `{"error":"no lease — the AP is the only way in","code":"no_lease"}`, `{"error":"the setup hotspot opens only when the orb has no working network","code":"hotspot_not_needed"}`}},
		{"confP", []string{`{"state":"zoned"`, `"tz\"`, `"posix\"`, `"tz_offset\"`, `{"error":"tz rejected"}`}},
		// The name door's four bodies, including the two rejections that are identical
		// to config's because they come from the same read-bounded-body preamble, and
		// deliberately NOT including a "no name in body" refusal: this endpoint accepts
		// a body without the key, which is the one place its contract splits from
		// /api/v1/config, and a pin that did not name that would let the two drift
		// toward whichever behaviour a later edit found convenient.
		{"nameP", []string{`{"state":"named"`, `"name\"`, `{"error":"name rejected","code":"name_rejected"}`, `{"error":"body too large","code":"body_too_large"}`, `{"error":"content-length required","code":"content_length_required"}`}},
		{"boot", []string{`{"state":"rebooting"}`}},
		{"scr", []string{`{"state":"accepted"}`, `{"error":"to, turn, push, push_turn or hold required"}`, `"unknown app"`}},
	}
	for _, c := range cases {
		body := handler(t, src, c.which)
		emitted := strings.Join(fakeBodies(t, c.which), "\n")
		for _, lit := range c.bodies {
			// Compare in unescaped space: the firmware's reply is a C string
			// literal, so every quote in it is backslash-escaped in the source, and
			// matching decoded JSON against raw source finds nothing while reading
			// like a pass.
			if !strings.Contains(unescapeC(body), unescapeC(lit)) {
				t.Errorf("the fake answers %s with %s, but the firmware's %s never emits that string",
					c.which, lit, deviceHandlers[c.which])
			}
			// And the other direction, without which this test only proves the
			// firmware said something: a literal dropped from the fake must fail
			// here, not quietly leave a body nobody ever exercises.
			if !strings.Contains(unescapeC(emitted), unescapeC(lit)) {
				t.Errorf("the firmware emits %s but the fake never does, so no hub test reaches it", lit)
			}
		}
	}
}

// fakeBodies drives one verb of the double hard enough to produce every body the
// cases above claim, including the refusals. Bodies are read off the wire, not from
// the Go source, so the fake cannot pass by still containing the right string in a
// handler no request path reaches.
func fakeBodies(t *testing.T, which string) []string {
	t.Helper()
	f := orbfake.New()
	srv := httptest.NewServer(f)
	defer srv.Close()
	var out []string
	get := func(path string) { _, b := httpFetch(t, http.MethodGet, srv.URL+path, ""); out = append(out, b) }
	post := func(path, body string) {
		_, b := httpFetch(t, http.MethodPost, srv.URL+path, body)
		out = append(out, b)
	}
	switch which {
	case "scan":
		get("/api/v1/wifi/scan") // arms: scanning
		f.SetScanBusy(true)
		get("/api/v1/wifi/scan")
		f.SetScanBusy(false)
		f.SetScanFailureReason("scan timed out")
		get("/api/v1/wifi/scan")
		f.SetScanFailureReason("scan failed")
		get("/api/v1/wifi/scan")
	case "join":
		// The provisioning join is the one that still answers joining (wm-design §1.1:
		// a running orb's join is a try). The setup page dials this verb into a
		// provisioning orb, so the body is driven against one.
		pf := orbfake.New()
		pf.SetProvisioning(true)
		psrv := httptest.NewServer(pf)
		defer psrv.Close()
		_, pb := httpFetch(t, http.MethodPost, psrv.URL+"/api/v1/wifi/join", `{"ssid":"lab-2g","pass":"hunter2"}`)
		out = append(out, pb)
		post("/api/v1/wifi/join", `{}`)
		post("/api/v1/wifi/join", `{"ssid":"`+strings.Repeat("s", 40)+`"}`)
		post("/api/v1/wifi/join", `{"ssid":"lab-2g","tz":"bad\\\\zone"}`)
		// Over JOIN_BODY_MAX, whatever that is today: derived from the constant rather
		// than written as a literal, because this probe was a hand-picked 300 against a
		// 256 B frame and went silently inert the day the frame grew to admit a name.
		// An inert probe reads as a pass while testing nothing.
		post("/api/v1/wifi/join", `{"ssid":"`+strings.Repeat("t", orbfake.JoinBodyMax)+`"}`)
		// content-length required: only an unknown-length body gets ContentLength
		// -1 past Go, which is what httpd reports when the header is absent.
		out = append(out, httpChunked(t, srv.URL+"/api/v1/wifi/join"))
	case "ap":
		f.SetSTA(false)
		post("/api/v1/wifi/ap", `{"on":"off"}`)
		f.SetSTA(true)
		post("/api/v1/wifi/ap", `{"on":"off"}`)
		post("/api/v1/wifi/ap", `{}`)
	case "confP":
		post("/api/v1/config", `{"tz":"US/Eastern"}`)
		post("/api/v1/config", `{}`)
		post("/api/v1/config", `{"tz":"bad\\\\zone"}`)
	case "nameP":
		post("/api/v1/name", `{"name":"Hall Clock"}`)
		post("/api/v1/name", `{"name":"`+strings.Repeat("n", orbfake.NameBodyMax)+`"}`)
		post("/api/v1/name", `{"name":"bad\\\\name"}`)
		// content-length required, by the same route the join case uses: chunked is
		// the only way past Go to get a request with no Content-Length at all.
		out = append(out, httpChunked(t, srv.URL+"/api/v1/name"))
	case "boot":
		post("/api/v1/reboot", `{}`)
	case "scr":
		get("/api/v1/screen?to=clock")
		get("/api/v1/screen")
		get("/api/v1/screen?to=not_an_app")
	}
	if len(out) == 0 {
		t.Fatalf("no fake bodies collected for %s: the driver for this verb is missing", which)
	}
	return out
}

// httpChunked POSTs with an unknown-length body, the only shape that reaches the
// handler with ContentLength -1 and so the only one that can produce the firmware's
// content-length-required refusal. A real orb's httpd refuses the same way when the
// header is simply absent.
func httpChunked(t *testing.T, url string) string {
	t.Helper()
	req, err := http.NewRequest(http.MethodPost, url, struct{ io.Reader }{
		strings.NewReader(`{"ssid":"lab-2g"}`),
	})
	if err != nil {
		t.Fatal(err)
	}
	req.ContentLength = -1
	req.Header.Set("Transfer-Encoding", "chunked")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	b, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<16))
	return string(b)
}

// httpFetch returns the status and body of one call, tolerating refusals.
func httpFetch(t *testing.T, method, url, body string) (int, string) {
	t.Helper()
	req, err := http.NewRequest(method, url, strings.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	b, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<16))
	return resp.StatusCode, string(b)
}

// unescapeC drops the backslashes a C string literal uses to quote its JSON, so a
// needle can be written as the body the device actually sends.
func unescapeC(s string) string { return strings.ReplaceAll(s, `\`, "") }

// The scan row shape is the one a wizard renders, so its spelling is a contract and
// not a detail: ssid/rssi/ch/open in that order, open a bare bool.
func TestScanRowShapeMatchesScanCollect(t *testing.T) {
	src := firmwareFile(t, orbNet)
	render := sectionContaining(t, src, "s_scan_json, SCAN_JSON_CAP, \"{\\\"networks\\\":[")
	for _, frag := range []string{`\"ssid\"`, `\"rssi\"`, `\"ch\"`, `\"open\"`} {
		if !strings.Contains(render, frag) {
			t.Errorf("scan_collect renders no %s, so the fake's row shape is invented", frag)
		}
	}
	f := orbfake.New()
	f.SetNetworks(orbfake.Net{SSID: "lab-2g", RSSI: -47, Ch: 6, Open: true})
	srv := httptest.NewServer(f)
	defer srv.Close()
	b, err := clientGet(t, srv, "/api/v1/wifi/scan")
	if err != nil {
		t.Fatal(err)
	}
	var got struct {
		Networks []struct {
			SSID string `json:"ssid"`
			RSSI int    `json:"rssi"`
			Ch   int    `json:"ch"`
			Open bool   `json:"open"`
		} `json:"networks"`
	}

	if json.Unmarshal(b, &got) != nil || len(got.Networks) != 1 || got.Networks[0].SSID != "lab-2g" {
		t.Fatalf("fake scan body = %s", b)
	}
	// Field order, because the firmware's snprintf fixes it and a client that
	// decodes by position rather than by name must not be able to pass quietly.
	if i := strings.Index(string(b), `"ssid"`); i < 0 || strings.Index(string(b), `"open"`) < i {
		t.Errorf("fake scan rows are not in the firmware's order: %s", b)
	}

}

// The async scan is the contract, not an implementation detail: scan answers
// {"status":"scanning"} at HTTP 200 until the radio task has rendered the table,
// because one httpd worker that blocked on the driver starved the status poll and
// the timezone fetch behind it (orb_net.c:1772-1781). A hub that treats the 200 as
// a result renders an empty network list and looks, to its owner, like a dead orb.
func TestScanIsAPollNotAnAnswer(t *testing.T) {
	f := orbfake.New()
	srv := httptest.NewServer(f)
	defer srv.Close()

	// First touch arms the scan: still 200, still no list. The firmware starts at
	// SCAN_IDLE and posts NET_CMD_SCAN, so nobody gets a table before a radio has
	// been asked for one.
	b, err := clientGet(t, srv, "/api/v1/wifi/scan")
	if err != nil {
		t.Fatalf("arming scan: %v", err)
	}
	if string(b) != `{"status":"scanning"}` {
		t.Fatalf("first scan = %s, want the firmware's scanning reply", b)
	}
	if b2, _ := clientGet(t, srv, "/api/v1/wifi/scan"); string(b2) != string(b) {
		t.Errorf("scan mid-flight = %s, want the same scanning reply", b2)
	}
	// A hub that gave up here and rendered what it had would show an empty network
	// list on a healthy orb, which is the bug this shape exists to prevent.
	var early struct {
		Networks []any `json:"networks"`
	}
	if json.Unmarshal(b, &early) == nil && len(early.Networks) > 0 {
		t.Errorf("scan answered with %d networks before the radio was told to scan", len(early.Networks))
	}
	// scan_collect lands, and the cached table is what every later reader gets.
	f.SetNetworks(orbfake.Net{SSID: "lab-2g", RSSI: -47, Ch: 6})
	if b, _ := clientGet(t, srv, "/api/v1/wifi/scan"); !strings.Contains(string(b), `"ssid"`) {
		t.Errorf("settled scan = %s, want the cached network list", b)
	}
	// Rescan re-arms rather than serving the cache it just settled into.
	if b, _ := clientGet(t, srv, "/api/v1/wifi/scan?fresh=1"); string(b) != `{"status":"scanning"}` {
		t.Errorf("fresh scan = %s, want scanning", b)
	}
	// A failed scan is permanent until re-armed: the page offers Rescan, and a
	// failure that healed itself on the next poll would hide a dead radio.
	f.SetScanFailure(true)
	f.SetNetworks()
	resp, err := http.Get(srv.URL + "/api/v1/wifi/scan")
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if resp.StatusCode != 500 {
		t.Errorf("failed scan = %s, want the 500 the page offers Rescan for", resp.Status)
	}
}

// sectionContaining returns a window of the firmware source around a marker, for a
// claim about a stretch of code cFunction's brace matching cannot isolate alone.
func sectionContaining(t *testing.T, src, marker string) string {
	t.Helper()
	i := strings.Index(src, marker)
	if i < 0 {
		t.Fatalf("main/net/orb_net.c contains no %q — the code the fake mirrors was rewritten", marker)
	}
	lo, hi := i-200, i+1400
	if lo < 0 {
		lo = 0
	}
	if hi > len(src) {
		hi = len(src)
	}
	return src[lo:hi]
}

func clientGet(t *testing.T, srv *httptest.Server, path string) ([]byte, error) {
	t.Helper()
	resp, err := http.Get(srv.URL + path)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	b, err := io.ReadAll(io.LimitReader(resp.Body, 1<<16))
	if err != nil {
		return nil, err
	}
	if resp.StatusCode >= 400 {
		return b, &httpStatusError{resp.StatusCode, string(b)}
	}
	return b, nil
}

type httpStatusError struct {
	code int
	body string
}

func (e *httpStatusError) Error() string { return http.StatusText(e.code) + ": " + e.body }

// The join caps are rejections, never truncations: a 40-char SSID clipped to 32
// sends the orb hunting for a network that does not exist, which reads to the owner
// as an unexplained failure with no hint that the name was too long.
func TestJoinRejectsWhatTheFirmwareRejects(t *testing.T) {
	f := orbfake.New()
	// The setup boot's join (wm-design §1.1): a running orb's join is a try, which also
	// refuses the 7-byte "hunter2"; this contract is the hotspot door's, so the double is in setup.
	f.SetProvisioning(true)
	srv := httptest.NewServer(f)
	defer srv.Close()
	c := orbnet.NewClient(2 * time.Second)
	ip := strings.TrimPrefix(srv.URL, "http://")

	if b, err := c.PostJoin(ip, strings.Repeat("s", orbfake.SSIDMax+1), "hunter2", "", ""); err == nil {
		t.Errorf("overlong SSID accepted, body = %s; the firmware rejects rather than clips", b)
	}
	if _, err := c.PostJoin(ip, "lab-2g", strings.Repeat("p", orbfake.PassMax+1), "", ""); err == nil {
		t.Error("overlong passphrase accepted where json_str would reject it")
	}
	if _, err := c.PostJoin(ip, "", "", "", ""); err == nil {
		t.Error("empty SSID accepted where the device answers ssid required or too long")
	}
	// A zone the table does not hold is NOT a rejection: tz_reject_reason (orb_net.c
	// :1247) checks only printable ASCII, no quote or backslash, and length, because
	// any raw POSIX rule is a legal value. What the device does reject outright is an
	// ESCAPE in the body — json_str drops the backslash and keeps the character after
	// it, so EST5EDT\t would arrive at the guard as the printable EST5EDTt, get
	// stored, and be applied as a TZ nobody typed. A double built on encoding/json
	// alone decodes that escape and accepts the request, which is the exact drift
	// this file exists to catch, so it is asserted here rather than assumed.
	if _, err := c.PostJoin(ip, "lab-2g", "hunter2", "EST5EDT\\t", ""); err == nil {
		t.Error("join accepted an escaped tz; the device 400s it before anything is stored")
	}
	if _, err := c.PostJoin(ip, "lab-2g", "hunter2", strings.Repeat("Z", orbfake.TZMax+1), ""); err == nil {
		t.Error("overlong tz accepted where tz_reject_reason answers tz too long")
	}
	// An unknown-but-well-formed zone must be accepted and reported by its EFFECT.
	if _, err := c.PostJoin(ip, "lab-2g", "hunter2", "Mars/Olympus_Mons", ""); err != nil {
		t.Errorf("well-formed raw POSIX rule rejected: %v", err)
	}
	if _, err := c.PostJoin(ip, "lab-2g", "hunter2", "US/Eastern", ""); err != nil {
		t.Fatalf("PostJoin: %v", err)
	}
	state, _, _, _, _, _, _, _, _, joined := f.Device()
	if joined != [3]string{"lab-2g", "hunter2", "US/Eastern"} {
		t.Errorf("orb was told to join %v", joined)
	}
	if state != "joining" {
		t.Errorf("state after join = %q, want joining", state)
	}
}

// Closing the AP is refused while there is no lease: an orb with neither a lease nor
// an AP is precisely the lockout the setup boot exists for, so "ok, closed" there would
// be actively harmful. Opening is refused outright (§66: the AP exists only in a setup
// boot), in the firmware's own sentence.
func TestAPCloseNeedsALeaseAndOpenIsRefused(t *testing.T) {
	f := orbfake.New()
	f.SetSTA(false)
	srv := httptest.NewServer(f)
	defer srv.Close()
	c := orbnet.NewClient(2 * time.Second)
	ip := strings.TrimPrefix(srv.URL, "http://")

	if _, err := c.CloseAP(ip); err == nil {
		t.Error("AP closed with no lease: the hub accepted a body that strands an orb")
	}
	f.SetSTA(true)
	if _, err := c.CloseAP(ip); err != nil {
		t.Errorf("close with a lease: %v", err)
	}
	resp, err := http.Post(srv.URL+"/api/v1/wifi/ap", "application/json", strings.NewReader(`{}`))
	if err != nil {
		t.Fatalf("open AP: %v", err)
	}
	b, _ := io.ReadAll(resp.Body)
	resp.Body.Close()
	if resp.StatusCode != http.StatusConflict || !strings.Contains(string(b), "opens only when the orb has no working network") {
		t.Errorf("open AP -> %d %s, want the 409 refusal", resp.StatusCode, b)
	}
}

// h_config_post reports the EFFECT, never an echo: a zone newlib silently degraded to
// UTC still has to come back as UTC with offset 0, or the page claims success for a
// clock that never took.
func TestConfigPostReportsTheEffectNotTheEcho(t *testing.T) {
	f := orbfake.New()
	srv := httptest.NewServer(f)
	defer srv.Close()
	c := orbnet.NewClient(2 * time.Second)
	ip := strings.TrimPrefix(srv.URL, "http://")

	b, err := c.PostConfig(ip, "Asia/Tokyo")
	if err != nil {
		t.Fatalf("PostConfig: %v", err)
	}
	for _, frag := range []string{`"tz":"Asia/Tokyo"`, `"tz_offset":-540`} {
		if !strings.Contains(string(b), frag) {
			t.Errorf("config reply = %s, want %s", b, frag)
		}
	}
	// A body without the key is not a request: tz is the only thing this endpoint
	// owns, and a 200 to {} turns a client bug into a silent no-op the page reports
	// as saved.
	if resp, err := http.Post(srv.URL+"/api/v1/config", "application/json", strings.NewReader("{}")); err != nil {
		t.Fatal(err)
	} else {
		io.Copy(io.Discard, io.LimitReader(resp.Body, 1024))
		resp.Body.Close()
		if resp.StatusCode != 400 {
			t.Errorf("config {} -> %s, want the 400 that makes the caller's bug visible", resp.Status)
		}
	}
	if resp, err := http.Post(srv.URL+"/api/v1/config", "application/json",
		strings.NewReader(`{"tz":"`+strings.Repeat("Z", 200)+`"}`)); err != nil {
		t.Fatal(err)
	} else {
		io.Copy(io.Discard, io.LimitReader(resp.Body, 1024))
		resp.Body.Close()
		if resp.StatusCode != 413 {
			t.Errorf("oversized config body -> %s, want the 413 the firmware answers", resp.Status)
		}
	}

}

// TestDeviceRouteAllowlistMatchesTheFirmwaresUriTable only ever checked the
// /api/v1/sd rows: every wifi/*, config and reboot entry in deviceRoutes was
// asserted by nothing but the client that dials it. This closes that gap by walking
// the whole uri table, with the routes the hub deliberately refuses named rather
// than a silent filter that could quietly start exempting the wrong thing.
func TestEveryFirmwareDeviceRouteIsAllowedAndFakeable(t *testing.T) {
	src := firmwareFile(t, orbNet)
	rows := regexp.MustCompile(`\{\s*\.uri\s*=\s*"([^"]+)",\s*\.method\s*=\s*HTTP_(GET|POST),\s*\.handler\s*=\s*(\w+)\s*\}`)
	found := rows.FindAllStringSubmatch(src, -1)
	if len(found) == 0 {
		t.Fatal("no uri table parsed out of orb_net.c — its spelling changed and this pin is blind")
	}
	// /api/v1/ota takes a raw image and writes the inactive slot; the hub's rule is
	// that firmware comes from a validated bundle, so the bare-app path stays closed
	// (deviceRoutes' comment records why). The captive-portal probes are UI-unused.
	// /api/v1/debug/panic is the bench's deliberate crash (orb_panic.c's proof): a
	// page has no business crashing a dial, so the hub never relays it.
	// /api/v1/debug/flights is the flight feed's bench door (its viability bench
	// drives it from the bench host); the app configures the feed, not a page.
	// /api/v1/debug/fx and /api/v1/debug/dial are the render benches (app-platform-plan
	// §49): tools/bench drives them from the bench host, and a page has no business
	// re-pacing the dial or forcing its compositor modes.
	// /api/v1/debug/units_forget makes the orb forget its stored units so the first
	// home's rule can be seen again (app-platform-plan §56): a bench door, not a page's.
	// /api/v1/debug/map_bench times the map renderer and the card's scheduling from the
	// bench host (radar-plan R0, §1.9 and §2.12): a bench door, not a page's. So are R3's
	// map_view and png_bench, which time an OS map view and the PNG reader on the S3, and
	// R3c's live, which draws into the stage's live layer under whatever app is showing.
	// The theme cache's fill (C0's copy bench, C5's eviction and stale-choice doors) and the
	// clock warp the chime tests run under are bench doors too (theme-cache-plan §6), and
	// so is the USB disk row's press from the bench host (debug/usb, the same section), and
	// the card's frame-file timing (debug/card_bench, radar frames on the card), and the
	// swap-band trial (debug/swap_band), and the clock bench steps' frame-interval window
	// (debug/frames).
	// /api/v1/apps/* is the app-route prefix gal5 added (gallery-plan §2.8, docs/specs/gal5-design.md
	// §2): those routes answer an app's own sandboxed page alone, through the per-boot token in
	// that page's X-Orb-Page header, so a hub relay could never pass their gate — and must not try.
	// Since gal7-5 the hub does not try, and the sentence names the shape it chose instead: the
	// door that exists for a hosted page is /apps/ and /pageapi/ on the EDITOR listener
	// (pageproxy.go) — scoped by the Host, by the app's own per-launch editor credential, and by
	// the hub's fresh read of the device's /api/v1/apps/settings row — which dials the device's
	// routes with the opened page session the browser never sees. It is not a relay of this prefix
	// on this port: that prefix stays refused here, and TestDeviceContractControlPortStillRefusesPageDoor
	// is the row that proves the refusal and the absence together.
	refused := map[string]bool{"/api/v1/apps/*": true, "/api/v1/ota": true, "/generate_204": true,
		"/hotspot-detect.html": true, "/connect/test.php": true,
		"/api/v1/debug/panic": true, "/api/v1/debug/flights": true,
		"/api/v1/debug/fx": true, "/api/v1/debug/dial": true,
		"/api/v1/debug/units_forget": true, "/api/v1/debug/map_bench": true,
		"/api/v1/debug/map_view": true, "/api/v1/debug/png_bench": true,
		"/api/v1/debug/live": true, "/api/v1/debug/fill": true, "/api/v1/debug/time": true,
		"/api/v1/debug/usb": true, "/api/v1/debug/card_bench": true,
		"/api/v1/debug/swap_band": true, "/api/v1/debug/heap": true, // heap: the memory plan's bench reader
		"/api/v1/debug/frames": true, // the clock bench steps' frame-interval window
		// K2's pairing handshake and key creation: the hub runs them itself (pairing.go),
		// so the key agreement and the key unwrap never pass through a page.
		"/api/v1/pair/begin": true, "/api/v1/pair/reveal": true, "/api/v1/pair/wait": true,
		"/api/v1/keys": true,
		// K2b's factory-reset follow-ups (k2b-design §3): the host that raised the card waits or
		// cancels it over its own socket, the way it pushes /api/v1/ota. No page dials them and
		// the hub has no reason to relay an erase; if k2b-5's hub work ever changes that, these
		// two lines move to the allowlist rather than the doors changing.
		"/api/v1/factory/wait": true, "/api/v1/factory/cancel": true,
		// sdw-design §2: the setup page's SD card erase ask lives on the orb's own hotspot,
		// in a setup boot; the hub's setup path is the serial SDWIPE verb, so it never dials it.
		"/api/v1/setup/sdwipe": true,
		// page-auth-design §3.6: the signed page open. The hub makes it itself (pageproxy.go's
		// pageOpen) and keeps the session out of every byte the browser sees, so no page on the
		// control port may relay it.
		"/api/v1/pages/open": true,
		// wm-4 (wm-design §2.5) keeps the invite's three refused here: the /orb/ proxy
		// may carry them only as the settings door's relay does, and the C-table walk
		// below has nothing to add for rows it is not allowed to check. wifi/try left
		// this map in wm-4, when the allowlist row and the fake's handler arrived —
		// the relayed map under this test's walk is where its row lives now.
		"/api/v1/pair/invite": true, "/api/v1/pair/invite/wait": true,
		"/api/v1/pair/invite/cancel": true}
	checked := 0
	for _, m := range found {
		uri, method := m[1], strings.ToUpper(m[2])
		if !strings.HasPrefix(uri, "/api/v1/") || refused[uri] {
			continue
		}
		checked++
		methods, ok := deviceRoutes[uri]
		if !ok {
			t.Errorf("the orb registers %s %s but the hub's allowlist omits it, so nothing can reach it", method, uri)
			continue
		}
		if !contains(methods, method) {
			t.Errorf("the orb registers %s %s but the hub allows %v", method, uri, methods)
		}
		// A route the hub may dial and the double cannot answer is a route no test
		// covers: the fake's 404 is exactly what an orb says to a made-up path.
		if code := fakeProbe(t, uri, method); code == 404 {
			t.Errorf("the fake 404s %s %s, which the hub is allowed to dial", method, uri)
		}
	}
	if checked < 8 {
		t.Fatalf("only %d device routes checked: the uri table's spelling changed and this test is blind", checked)
	}
	// The rows wm-4 moved from the map above into the hub's own allowlist. The
	// walk covers each of them on its own — it finds the C row, and the row is
	// no longer refused — but the move deserves a named assertion too: a hub
	// that stopped dialling the try must fail here, not only in the page.
	for uri, method := range map[string]string{"/api/v1/wifi/try": http.MethodGet} {
		if !contains(deviceRoutes[uri], method) {
			t.Errorf("wm-4 dials %s %s; the allowlist forgot it", method, uri)
		}
	}
	// The same row, spelled as the wm-2 contract glue reads it: this is the
	// refused-map line wm-4 deleted when the allowlist row arrived, kept here
	// as the record of the move; the loop above is what guards it.
	_ = map[string]bool{"/api/v1/wifi/try": true}
}

// fakeProbe asks the double one request and reports the status it chose, so a route
// missing from the fake fails loudly instead of quietly answering 404 forever.
func fakeProbe(t *testing.T, uri, method string) int {
	t.Helper()
	f := orbfake.New()
	srv := httptest.NewServer(f)
	defer srv.Close()
	var body io.Reader
	if method == http.MethodPost {
		body = strings.NewReader("{}")
	}
	req, err := http.NewRequest(method, srv.URL+uri, body)
	if err != nil {
		t.Fatal(err)
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	io.Copy(io.Discard, io.LimitReader(resp.Body, 4096))
	return resp.StatusCode
}

// The status body is the hub's only read of an orb, so every key the firmware
// formats must be a key the fake formats. A field the double drops decodes to the
// same zero as a device honestly reporting one, which is how a regression stays
// invisible: this is the pin that would have caught the double's status still
// carrying its pre-item-1 nine fields after the device grew mac.
func TestFakeStatusCarriesEveryFieldTheFirmwareFormats(t *testing.T) {
	src := firmwareFile(t, orbNet)
	body := cFunction(t, src, "h_status")
	keys := map[string]bool{}
	for _, k := range regexp.MustCompile(`\\"([a-z_0-9]+)\\":`).FindAllStringSubmatch(body, -1) {
		keys[k[1]] = true
	}
	if len(keys) < 20 {
		t.Fatalf("only %d keys parsed from h_status — its format string changed shape", len(keys))
	}
	f := orbfake.New()
	srv := httptest.NewServer(f)
	defer srv.Close()
	b, err := clientGet(t, srv, "/api/v1/status?full=1")
	if err != nil {
		t.Fatalf("GET status: %v", err)
	}
	var flat map[string]any
	if json.Unmarshal(b, &flat) != nil {
		t.Fatalf("the fake's status is not JSON: %s", b)
	}
	for _, k := range []string{"state", "ip", "mac", "rssi", "fw", "idf", "slot", "img",
		"art_ready", "synced", "tz", "tz_offset", "ap", "assoc_fails", "wifi_reason",
		"wifi_reason_name", "knob", "idle", "apps", "epoch", "heap_internal"} {
		if !keys[k] {
			t.Errorf("the fake reports %q but h_status formats no such key — the double invented a field", k)
			continue
		}
		if _, ok := flat[k]; !ok {
			t.Errorf("h_status formats %q but the fake omits it, so every test on it sees a silent zero", k)
		}
	}
}

// The plain status read is the hub's slim body (app-platform-plan §65.4): the keys h_status
// formats on its !full path, no more. The fake must answer exactly those, and every
// field the hub decodes (orbnet.Status) must be among them, or the hub reads a silent
// zero off a real orb the moment the debug body stopped being the default.
func TestSlimStatusCarriesWhatTheHubReads(t *testing.T) {
	src := firmwareFile(t, orbNet)
	body := cFunction(t, src, "h_status")
	i := strings.Index(body, "if (!full) {")
	if i < 0 {
		t.Fatal("h_status has no slim path (if (!full) {)")
	}
	j := strings.Index(body[i:], "if (sn < 0")
	if j < 0 {
		t.Fatal("h_status's slim path has no overflow check after its format")
	}
	fw := map[string]bool{}
	for _, k := range regexp.MustCompile(`\\"([a-z_0-9]+)\\":`).FindAllStringSubmatch(body[i:i+j], -1) {
		fw[k[1]] = true
	}
	if len(fw) < 15 {
		t.Fatalf("only %d keys parsed from h_status's slim path", len(fw))
	}
	srv := httptest.NewServer(orbfake.New())
	defer srv.Close()
	b, err := clientGet(t, srv, "/api/v1/status")
	if err != nil {
		t.Fatalf("GET status: %v", err)
	}
	var flat map[string]any
	if json.Unmarshal(b, &flat) != nil {
		t.Fatalf("the fake's slim status is not JSON: %s", b)
	}
	// The slim frame's one nested object (i8 bench F23: "sd":{"wipe","wipe_card"}) is read a
	// level down, the way the key regexp above finds its keys in the format string.
	for _, v := range flat {
		if m, ok := v.(map[string]any); ok {
			for k := range m {
				if _, dup := flat[k]; !dup {
					flat[k] = m[k]
				}
			}
		}
	}
	for k := range fw {
		if _, ok := flat[k]; !ok {
			t.Errorf("h_status's slim body formats %q but the fake's omits it", k)
		}
	}
	for k := range flat {
		if !fw[k] {
			t.Errorf("the fake's slim status reports %q, which h_status's slim body does not", k)
		}
	}
	st := reflect.TypeOf(orbnet.Status{})
	for n := 0; n < st.NumField(); n++ {
		tag := strings.Split(st.Field(n).Tag.Get("json"), ",")[0]
		if tag != "" && tag != "-" && !fw[tag] {
			t.Errorf("orbnet.Status decodes %q, which the slim status no longer carries", tag)
		}
	}
}

// The fake's zone rows must be rows the device actually has, copied rather than
// retyped: a hand-typed POSIX rule is how a picker lands a whole hour off for six
// months a year (orb_net.c:282-288).
func TestFakeZonesAreRowsTheFirmwareShips(t *testing.T) {
	src := firmwareFile(t, orbNet)
	i := strings.Index(src, "static const tz_entry_t s_tz_tbl[] = {")
	if i < 0 {
		t.Fatal("no s_tz_tbl in orb_net.c — the table moved and this pin is blind")
	}
	f := orbfake.New()
	srv := httptest.NewServer(f)
	defer srv.Close()
	b, err := clientGet(t, srv, "/api/v1/config")
	if err != nil {
		t.Fatalf("GET config: %v", err)
	}
	var cfg struct {
		Zones []struct {
			Name  string `json:"name"`
			POSIX string `json:"posix"`
			IANA  string `json:"iana"`
			Label string `json:"label"`
		} `json:"zones"`
	}
	if json.Unmarshal(b, &cfg) != nil || len(cfg.Zones) == 0 {
		t.Fatalf("fake config body = %s", b)
	}
	for _, z := range cfg.Zones {
		if !strings.Contains(src[i:], `"`+z.Name+`",`) {
			t.Errorf("the fake offers zone %q, which the firmware does not ship", z.Name)
		}
		if !strings.Contains(src[i:], `"`+z.POSIX+`"`) {
			t.Errorf("zone %q carries posix %q, which is not the firmware's rule for it", z.Name, z.POSIX)
		}
	}
	// Both branches of the iana rule need coverage, or a fake that always emits it
	// and a client that always falls back both pass and nobody learns which.
	differing, same := 0, 0
	for _, z := range cfg.Zones {
		if z.IANA == "" || z.IANA == z.Name {
			same++
		} else {
			differing++
		}
	}
	if differing == 0 || same == 0 {
		t.Errorf("zones give %d rows with an alias and %d without; the picker needs both", differing, same)
	}
}

// Reboot is counted rather than observed: on hardware the reply goes out before the
// 750 ms timer fires and the socket dies with it, so the response alone cannot prove
// the hub asked exactly once.
func TestRebootIsAcceptedOnceAndReportedAsRebooting(t *testing.T) {
	f := orbfake.New()
	srv := httptest.NewServer(f)
	defer srv.Close()
	c := orbnet.NewClient(2 * time.Second)
	ip := strings.TrimPrefix(srv.URL, "http://")

	b, err := c.Reboot(ip)
	if err != nil {
		t.Fatalf("Reboot: %v", err)
	}
	if string(b) != `{"state":"rebooting"}` {
		t.Errorf("reboot body = %s, want the firmware's reply", b)
	}
	if _, _, _, _, _, _, _, _, rebooted, _ := f.Device(); rebooted != 1 {
		t.Errorf("reboot accepted %d times, want exactly one", rebooted)
	}
}

// The 32 in orb_net.c, the 32 in orbfleet, and the 32 in the double are one number
// written down three times, and the firmware comment that pairs the first two says
// "keep them equal" in prose. Prose is not a pin. A name one surface accepts and the
// other clips reads as two different orbs depending on which you looked at last, so
// the equality is asserted.
func TestNameLengthIsOneNumberSpelledThreeTimes(t *testing.T) {
	src := firmwareFile(t, orbNet)
	m := regexp.MustCompile(`#define\s+NET_NAME_MAX\s+(\d+)`).FindStringSubmatch(src)
	if m == nil {
		t.Fatal("orb_net.c no longer spells NET_NAME_MAX as a plain number; this pin is blind")
	}
	fw, err := strconv.Atoi(m[1])
	if err != nil {
		t.Fatalf("NET_NAME_MAX %q: %v", m[1], err)
	}
	if orbfleet.MaxName != fw {
		t.Errorf("orbfleet.MaxName is %d and the orb stores %d", orbfleet.MaxName, fw)
	}
	if orbfake.NameMax != fw {
		t.Errorf("the double accepts %d where the orb stores %d, so hub tests exercise a device that does not exist",
			orbfake.NameMax, fw)
	}
	// The request-body cap, same reasoning: the double has to refuse an over-long
	// body at the size the firmware does, or the "body too large" pin above is a
	// string match on two different rules.
	bm := regexp.MustCompile(`#define\s+NET_NAME_BODY_MAX\s+(\d+)`).FindStringSubmatch(src)
	if bm == nil {
		t.Fatal("orb_net.c no longer spells NET_NAME_BODY_MAX as a plain number")
	}
	body, err := strconv.Atoi(bm[1])
	if err != nil {
		t.Fatalf("NET_NAME_BODY_MAX %q: %v", bm[1], err)
	}
	if orbfake.NameBodyMax != body {
		t.Errorf("the double caps a name body at %d B where the orb caps it at %d B", orbfake.NameBodyMax, body)
	}
}

// Three copies of one validator: name_reject_reason in the firmware, CheckNameASCII
// in the store, nameRejected in the double. The firmware's is the one that has to be
// right — it stores the string and echoes it into JSON with %s and no escaper — so
// the corpus is run against the double over HTTP and against the hub's pre-check, and
// any pair that disagrees fails.
//
// The accepted cases are all values that survive cleanWord UNCHANGED, because the hub
// checks the cleaned name and the device checks the name it was sent: comparing a
// cleaner-rewritten string against what the orb received would report a false drift.
// The two refused space cases are the exception and are labelled as such — the hub
// trims them before dialing, so the device never sees them, and both surfaces still
// say no. The last two lines are the interesting ones: names cleanWord has accepted
// since the day it was written and the orb cannot store at all.
func TestNameRuleAgreesBetweenTheOrbAndTheHub(t *testing.T) {
	cases := []struct {
		name string
		ok   bool
	}{
		{"Hall", true},
		{"Living Room Clock", true},
		{"Nursery-2", true},
		{"clock.tv", true},
		{"Ben's Shelf", true},
		{"Auberon Hall", true},
		{"x=1", true}, // an equals sign and a colon are displayable and inert
		{strings.Repeat("n", orbfleet.MaxName), true},
		{"Hall ", false},       // the card trims it; the device would never see it. Both refuse, which is parity.
		{"Hall  Clock", false}, // same: normalization is the hub's job, and the orb declines to guess at it
		{`Say "Hall"`, false},  // the reason the field is validated at all
		{"back\\slash", false},
		{"<b>Hall</b>", false},
		{"tab\there", false},
		{"del\x7fhere", false},
		{"Café", false}, // cleanWord likes this one; the orb has no byte for it
		{"日本語", false},  // and this one
	}
	f := orbfake.New()
	srv := httptest.NewServer(f)
	defer srv.Close()

	for _, c := range cases {
		if c.ok {
			if clean, err := orbfleet.CleanName(c.name); err != nil || clean != c.name {
				t.Errorf("accepted case %q does not survive the hub's cleaner unchanged (got %q, err %v); "+
					"this corpus compares the device's rule with the hub's, not the cleaner's", c.name, clean, err)
			}
		}
		code, body := httpFetch(t, http.MethodPost, srv.URL+"/api/v1/name", `{"name":`+rawJSONString(c.name)+`}`)
		if got := code == http.StatusOK; got != c.ok {
			t.Errorf("the orb answered %d (%s) for %q; the corpus says accept=%v", code, body, c.name, c.ok)
		}
		if err := orbfleet.CheckNameASCII(c.name); (err == nil) != c.ok {
			t.Errorf("the hub's pre-check says accept=%v for %q (err %v), but the orb just said the opposite",
				c.ok, c.name, err)
		}
	}

	// A quote can only reach a device inside valid JSON as an escape, and the
	// firmware scans the RAW bytes before decoding for exactly that reason. So the
	// escaped form has to be refused too, on both sides, or a client that escapes
	// properly smuggles the one byte the %s echo cannot survive.
	code, body := httpFetch(t, http.MethodPost, srv.URL+"/api/v1/name", `{"name":"Say \u0022Hall\u0022"}`)
	if code == http.StatusOK {
		t.Errorf(`the orb accepted an escaped quote (%d %s); the raw-byte guard in name_body_value is not doing its job`,
			code, body)
	}
	if err := orbfleet.CheckNameASCII(`Say "Hall"`); err == nil {
		t.Error(`the hub's pre-check waved through the decoded form of the escape the orb refused`)
	}
}

// rawJSONString quotes a name for a request body the slow way. json.Marshal would do
// it and doing it the slow way is the point: Marshal collapses a control byte or a
// quote into an escape, and the firmware rejects an escape before it decodes, so a
// corpus encoded with Marshal would ask a different question than the one being asked.
func rawJSONString(s string) string {
	var b strings.Builder
	b.WriteByte('"')
	b.WriteString(s)
	b.WriteByte('"')
	return b.String()
}

// The installed tier's keys, scraped the same way h_status's are. The tuple this test
// pins is the one D37 grew an editor word into: geom_crc, code_crc, code_size, serial and
// editor_crc reach the hub on every card row, and the hub's Themes face compares them
// against the container on its own disk. A double that stopped sending one would make
// every comparison "pass" against a zero the client invented, which is how a stale app
// starts looking current.
func TestFakeInstalledRowsCarryTheIdentityTuple(t *testing.T) {
	src := firmwareFile(t, orbNet)
	// Brace-matched locally rather than through cFunction, which is pinned to handlers
	// returning esp_err_t and this streamer returns void.
	head := strings.Index(src, "static void apps_send_installed(")
	if head < 0 {
		t.Fatal("orb_net.c has no apps_send_installed — the installed tier's row moved and this pin is now meaningless")
	}
	body, depth := src[head:], 0
	for j := strings.Index(body, "{"); j < len(body); j++ {
		switch body[j] {
		case '{':
			depth++
		case '}':
			depth--
			if depth == 0 {
				body = body[:j+1]
				j = len(body)
			}
		}
	}
	// Only the CARD tier's format string. The function holds two snprintfs and the
	// compiled tier's comes first, so the second one is the card row; scraping the whole
	// body would ask the fake to invent the fields the firmware deliberately withholds from
	// a built-in row.
	pieces := strings.Split(body, "const int w = snprintf(row, rowsz,")
	if len(pieces) != 3 {
		t.Fatalf("apps_send_installed holds %d row format strings, want the compiled tier's and the card tier's",
			len(pieces)-1)
	}
	cards := map[string]bool{}
	for _, k := range regexp.MustCompile(`\\"([a-z_0-9]+)\\":`).FindAllStringSubmatch(pieces[2], -1) {
		cards[k[1]] = true
	}
	if len(cards) < 6 {
		t.Fatalf("only %d keys parsed off the card row — its format string changed shape and this pin is reading nothing", len(cards))
	}
	for _, k := range []string{"geom_crc", "code_crc", "code_size", "serial", "editor_crc"} {
		if !cards[k] {
			t.Errorf("h_apps's card row no longer formats %q, so the hub cannot tell a stale "+
				"app from a current one", k)
		}
	}

	f := orbfake.New().WithCardApps(
		// Cap bits are orb_cap_t's real positions (CAP_POWER=4 .. CAP_THEMES=7), the same
		// numbers themeapps_test.go uses. Bits 0..3 are free caps the firmware never
		// prints, so 0x8 for "themes" would be testing a table the device does not have.
		orbfake.CardApp{Stem: "sentinel", Slug: "sentinel", Title: "Sentinel", Caps: 1 << 7,
			Installed: true, GeomCRC: 0x11223344, CodeCRC: 0xdeadbeef,
			CodeSize: 4096, Serial: 20261027, Editor: []byte("region")},
		orbfake.CardApp{Stem: "plain", Slug: "plain", Title: "Plain", Caps: 1 << 5,
			Installed: true, Serial: 1})
	srv := httptest.NewServer(f)
	defer srv.Close()
	b, err := clientGet(t, srv, "/api/v1/apps")
	if err != nil {
		t.Fatalf("GET apps: %v", err)
	}
	var got struct {
		Installed []orbnet.AppInstalledRow `json:"installed"`
	}
	if json.Unmarshal(b, &got) != nil {
		t.Fatalf("the fake's apps list is not JSON: %s", b)
	}
	// The shell is row 0 and carries no tuple, because the firmware omits the keys for a
	// compiled row rather than sending zeros. This test used to expect exactly two rows on
	// the strength of a fake that hid the built-in; the emitter at orb_net.c:5054 walks the
	// whole ledger, so the row is present, flagged, and must be filtered rather than
	// assumed absent. Card rows follow, so the tuple checks below read by slug.
	if len(got.Installed) != 3 {
		t.Fatalf("the fake listed %d installed rows, want 3 (the shell plus two card apps)", len(got.Installed))
	}
	shell := got.Installed[0]
	if !shell.Compiled {
		t.Errorf("row 0 is not flagged compiled: %+v", shell)
	}
	if shell.CarriesIdentity() {
		t.Errorf("the built-in arrived with an identity tuple; a compiled row was never a container: %+v", shell)
	}
	bySlug := map[string]orbnet.AppInstalledRow{}
	for _, r := range got.Installed {
		bySlug[r.Slug] = r
	}
	sentinel, okSent := bySlug["sentinel"]
	if !okSent {
		t.Fatalf("the sentinel row is missing: %+v", got.Installed)
	}
	r := sentinel
	if !r.CarriesIdentity() {
		t.Fatalf("the fake sent a row with no tuple and CarriesIdentity read it as a compiled row: %+v", r)
	}
	if r.GeomCRC != 0x11223344 || r.CodeCRC != 0xdeadbeef || r.CodeSize != 4096 ||
		r.Serial != 20261027 {
		t.Errorf("tuple arrived as %+v, want the values set", r)
	}
	// The double derives editor_crc from the bytes it holds rather than storing a third
	// number a fixture could lie about.
	if want := crc32.ChecksumIEEE([]byte("region")); r.EditorCRC != want {
		t.Errorf("editor_crc is %d and the region bytes say %d — the fake must derive it",
			r.EditorCRC, want)
	}
	// An app that ships no editor reports zero, which is the answer D37 defines as "ships
	// nothing" and not a refusal.
	if plain := bySlug["plain"]; plain.EditorCRC != 0 {
		t.Errorf("an app with no editor reported editor_crc %d, want 0", plain.EditorCRC)
	}
}

// 9. The control mux is unchanged. gal7-5 added a door for an app's hosted page, and this
// is the row that keeps it on the other port: /api/v1/apps/* stays refused by the proxy's
// allowlist (the refusal named in the table above), a /pageapi/ shape is not something the
// proxy even parses, and the editor port's two new families answer 404 here — handleIndex,
// which owns every path the control mux does not claim. The witness that says all of that
// happened without touching the board is the double's call list: empty by the end.
func TestDeviceContractControlPortStillRefusesPageDoor(t *testing.T) {
	s, ip, _, orb := fakeOrbHubWith(t, orbfake.New())
	before := len(orb.Calls())
	cases := []struct {
		what, method, path string
		want               int
		say                string
	}{
		{"app routes stay refused on the proxy", http.MethodGet, "/orb/" + ip + "/api/v1/apps/gallery/list",
			http.StatusForbidden, "not one the hub forwards"},
		{"the page relay is not a proxy shape", http.MethodGet, "/orb/" + ip + "/pageapi/gallery/settings",
			http.StatusBadRequest, "expected /orb/"},
		{"the page door is not a control path", http.MethodGet, "/apps/gallery/",
			http.StatusNotFound, "404"},
		{"the page relay is not a control path", http.MethodPost, "/pageapi/gallery/settings",
			http.StatusNotFound, "404"},
	}
	for _, c := range cases {
		rec := gateControlCall(t, s, c.method, c.path, nil, map[string]string{tokenHeader: s.token})
		gateRefused(t, rec, c.want, c.say, c.what)
	}
	if after := len(orb.Calls()); after != before {
		t.Errorf("the orb saw %d calls across the refused page-door paths, want none: %v",
			after-before, orb.Calls()[before:])
	}
}
