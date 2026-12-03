// device.go holds the fake's non-theme surface: the seven routes internal/orbnet
// dials that the theme double predates. Every body here is transcribed from
// main/net/orb_net.c's handler, with the line number named beside it, for the
// reason the package doc gives: a double written from the client agrees with the
// client and proves nothing.
//
// The states a hub needs to exercise are knobs (ScanFailure, JoinFailure, StaUp),
// not query parameters, because orbnet's client has no way to send one.
package orbfake

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/firmware"
)

// Device limits, copied from orb_net.c so a test can drive the fake into the same
// corner the firmware enforces. NET_SSID_MAX/NET_PASS_MAX/NET_TZ_MAX are at
// orb_net.c:92-95, NET_NAME_MAX at :109, JOIN_BODY_MAX at :2849,
// NET_CONFIG_BODY_MAX and NET_NAME_BODY_MAX at :96 and :114, SCAN_MAX_NETWORKS at
// :1790.
const (
	SSIDMax = 32
	PassMax = 64
	TZMax   = 64
	// NameMax is NET_NAME_MAX, and it is the same number as orbfleet.MaxName on
	// purpose: the card and the device must refuse the 33rd byte at the same point.
	// device_contract_test.go pins all three.
	NameMax       = 32
	JoinBodyMax   = 320
	ConfigBodyMax = 128
	NameBodyMax   = 128
	ScanMaxNets   = 12
)

// Net is one row of h_wifi_scan's cached table. The field order is the firmware's
// (orb_net.c:2087): ssid, rssi, ch, open.
type Net struct {
	SSID string
	RSSI int
	Ch   int
	Open bool
}

// device is the fake's radio/config state, kept out of Orb's existing fields so
// New's theme arguments and every current call site stay exactly as they were.
type device struct {
	// State is h_status's state: connected | joining | provisioning | down.
	// The firmware derives it from link flags (orb_net.c:1601); a test that wants a
	// specific one sets it directly.
	State string
	// MAC is the field item 1 added to /api/v1/status: lowercase 12 hex, no
	// separators. Fleet identity keys on it and never on IP.
	MAC  string
	IP   string
	RSSI int
	// TZ is the stored zone name; empty means the firmware's "UTC" fallback.
	TZ string
	// TZOffset is what the device measured, not what was stored: h_config_post
	// returns the EFFECT, so a zone newlib degraded to UTC cannot look like a win.
	TZOffset int
	// Home is the OS home location (/api/v1/home, orb_home.c). Zero value = unset.
	Home Home
	// Units is the orb's units (/api/v1/units, orb_units.c). Zero value = metric.
	Units Units
	// Display is the dial's DISPLAY page (/api/v1/display).
	Display Display
	// Places are the three beside home (/api/v1/places, orb_places.c), and PlacesGen
	// moves on every set or clear. Zero value = none set.
	Places    [3]Place
	PlacesGen uint32
	// MapsGen moves on every POST /api/v1/places/maps (orb_maps_bump), from 1.
	MapsGen uint32
	// Carousel is the owner's app order and rotation (/api/v1/carousel, orb_rotation.c).
	Carousel Carousel
	// Name is the device's own, and the DEVICE is the authority for it — the
	// hub's fleet row caches this value rather than owning it. Empty means
	// unnamed, which the firmware reports as "" and never as a placeholder, so a
	// hub test can tell "the owner has not named this board" from "no status read
	// has landed yet".
	Name string

	// Networks is /api/v1/wifi/scan's answer once the scan has settled.
	Networks []Net
	// Scanning mirrors the async arm of h_wifi_scan: the first GET says
	// {"status":"scanning"} and nothing else until this clears. It starts true
	// because the firmware's state starts at SCAN_IDLE, where the first GET arms a
	// scan rather than answering it — a double that had a list ready before anyone
	// asked would let the hub pass a test no orb can satisfy.
	Scanning bool
	// ScanFailure makes scan answer 500, standing in for the SCAN_TIMEOUT branch
	// (orb_net.c:2160) and the SCAN_FAILED one (:2171).
	ScanFailure string
	// ScanBusy answers the 409 an in-flight association earns (:2167).
	ScanBusy bool

	// JoinFailure makes /api/v1/wifi/join answer 400 {"error":…} with this reason,
	// standing in for the device rejecting a value it cannot express.
	JoinFailure string
	// Joined records the last accepted join, so a test can assert what the orb was
	// told to associate with. Pass is kept: the hub only ever sends one.
	Joined struct{ SSID, Pass, TZ string }

	// TryRefuse, TryIP and TryDelay are wm-design §5.2's try switches: the SSIDs the
	// new network refuses (each with its §1.1 reason word, which makes the try end
	// `back`), the address a lease lands at for every SSID not in the map (default:
	// the device's own), and how long the fake stays `trying` before the first
	// GET /api/v1/wifi/try settles it (default: at once).
	TryRefuse map[string]string
	TryIP     string
	TryDelay  time.Duration
	// The try's own state, §1.2's machine in its §5.2 fake shape: trying, and then
	// the first read after the delay moves it to joined or back, which stay
	// readable until the next try. RAM only, like the device's lease.
	trySt, trySSID, tryPass, tryFrom, tryWhy, tryAddr string
	tryAt                                             time.Time
	// AssocFails and WifiReasonName are h_status's failure fields. ReasonName is a
	// width-varying field: "handshake-timeout" is the longest spelling the
	// firmware has, and it is one of the two reasons the status body is a range.
	AssocFails     uint32
	WifiReason     uint32
	WifiReasonName string

	// StaUp is s_sta_up: whether there is a lease. h_wifi_ap refuses to close the
	// AP without one, and that refusal is the lockout guard worth having a double for.
	StaUp  bool
	APOpen bool
	// ApIP is the SoftAP's own address while it is up. The firmware's responder
	// hands a querier on 192.168.4.0/24 THAT address rather than the STA's
	// (orb_mdns.c build_answer's subnet test), and it is the one half of item 4's
	// join this bench cannot put on air — the AP never raises here, so
	// WIFI_EVENT_AP_START never fires and the announcement it would send has never
	// been seen. Hosting it in the fake is how the per-interface A record gets
	// tested at all; it is not evidence about the device.
	ApIP string
	// FW is the version string both readers must agree on: h_status's fw and the
	// TXT fw= the browser reads. One field, read twice, because two copies is how
	// a fake device and a fake browser start agreeing with each other instead of
	// with the orb. The device fills both from esp_app_get_description() once.
	FW string
	// Provisioning is orb_mdns_id_t.provisioning: the SoftAP is up and no lease
	// has landed, which is item 10's factory-reset case and the reason the TXT
	// carries a state at all.
	Provisioning bool

	// Rebooted counts accepted /api/v1/reboot calls.
	Rebooted int
	// StudioChecks counts accepted /api/v1/studio/check calls (h_studio_check, om-fw
	// F4), the same way Rebooted counts reboots: a test asserts the press got through.
	// StudioOn and StudioUnlinked are the other two answers that route can give — a
	// session already running, and no link to ask through — both switches a test sets
	// before dialling. Zero is the ordinary state: linked, idle, so the ask opens.
	StudioChecks   int
	StudioOn       bool
	StudioUnlinked bool
	// StudioCheckinOff and StudioReachOff are /api/v1/studio's two switches (v1.9.16), off
	// when true so the zero value is the firmware's default: both on.
	StudioCheckinOff bool
	StudioReachOff   bool
	// Staged and StagedBytes are h_ota's effect: the image a caller last pushed to
	// /api/v1/ota, and its length. A reboot consumes them the way the bootloader
	// consumes a staged slot — FW moves to the staged stamp and the stage clears —
	// so a hub test can assert the two-request shape (stage, then reboot) rather
	// than a double that lies about booting what it never accepted. OTANextFW is
	// the stamp the reboot boots into: the double does not parse app-image bytes,
	// and a test naming the version it staged is the honest way to get one.
	Staged         []byte
	StagedBytes    int
	OTANextFW      string
	RebootedViaOTA bool
	// RebootDies arms the reboot race: the next N accepted /api/v1/reboot
	// calls apply the staged boot and then drop the connection without an
	// answer — the board restarting under the POST, exactly the wire shape of
	// a lost ack. The hub that confirms via its next status read is the point.
	RebootDies int

	// KnobAnswer is the owner's hand on the glass (k1-2's confirm card, k1-3's
	// install ask): "press" allows the act, "turn" cancels it, "none" lets the
	// 60 s run out. The zero value answers "none" because that is what an orb
	// with nobody standing at it does, and a double that defaulted to yes would
	// let every push-through test in the repo quietly stand for a downgrade
	// somebody physically approved.
	KnobAnswer string
	// RefuseSignature stands in for the seal check the double cannot run: the
	// orb's verdict word for this push ("untrusted", "tampered", "damaged",
	// "unsigned"), or "" for an image the orb's keys accept. It is a knob and
	// not a computation on purpose — a Go re-implementation of k1-1's checker
	// here would be a second thing to trust, and the point of this door is what
	// the hub does with an orb that said no.
	RefuseSignature string
	// SlotBytes is the spare app slot's size, 0 for no limit: an upload whose
	// Content-Length is over it hears the firmware's 413 before a byte is read
	// (h_ota_body; Layout D's orbs have 0x2C0000, Layout E's 0x380000).
	SlotBytes int64
	// DevMode is orb_sigstore_devmode(): what this boot enforces, reported in
	// both status frames as dev_mode. Nothing on the LAN can set it — the knob's
	// DEVELOPER row owns that (k1-4) — so it is a fixture field here, and it
	// holds dev-sealed rows exactly as the boot rule does.
	DevMode bool
	// StagedFW is the version stamp h_ota read out of the image it just staged,
	// which is what serveReboot boots into when a test has not named a stamp of
	// its own. The device reads it from the descriptor; so does the double, and
	// that is the only way an identical push can be refused before any flash.
	StagedFW string
	// Downlog is orb_sigstore_downlog's ledger: one line per downgrade the knob
	// allowed, in the order the orb recorded them, `what from -> to`.
	Downlog []string
	// Reprov counts accepted /api/v1/reprov calls — the D2 intent request. Kept apart
	// from Rebooted because the two mean different things to a caller: one says "come
	// back as you were", the other says "come back in your AP", and a hub test that
	// could not tell them apart could not tell a mis-wired button from a correct one.
	Reprov int
	// Screened records each accepted /api/v1/screen argument, in order.
	Screened []string
}

// deviceLocked returns the radio state, defaulting it on first use. Callers hold o.mu.
func (o *Orb) deviceLocked() *device {
	if o.dev == nil {
		o.dev = &device{State: "connected", MAC: "a4cf12aa11bb", IP: "192.0.2.7",
			// FW is the one place the fake's version lives: /api/v1/status and
			// the TXT fw= both read it, so they cannot drift apart into the
			// self-agreeing pair this package's doc comment was written against.
			FW: "orbfake", RSSI: -52, TZ: "US/Eastern", TZOffset: 300, WifiReasonName: "OK",
			Scanning: true,
			Networks: []Net{{SSID: "lab-2g", RSSI: -47, Ch: 6, Open: false}}}
	}
	return o.dev
}

// SetState sets the state /api/v1/status reports: connected, joining, provisioning
// or down.
func (o *Orb) SetState(s string) { o.mu.Lock(); d := o.deviceLocked(); d.State = s; o.mu.Unlock() }

// SetSTA sets the lease bit that both h_wifi_ap's close path and h_status read.
func (o *Orb) SetSTA(up bool) { o.mu.Lock(); d := o.deviceLocked(); d.StaUp = up; o.mu.Unlock() }

// SetAddress sets the MAC and the address /api/v1/status reports, and so the
// instance name the mDNS announcement derives from the same two facts. A test that
// wants an orb whose browse row and status row agree sets them here, once; there is
// deliberately no separate setter for the announcement's copy, because two setters
// is two fields that can disagree.
func (o *Orb) SetAddress(mac, ip string) {
	o.mu.Lock()
	d := o.deviceLocked()
	d.MAC, d.IP = mac, ip
	o.mu.Unlock()
}

// SetFirmware sets the version h_status reports as fw and the TXT fw= the browser
// reads. One call, one field: a double whose announcement and status could carry
// different versions is the double that hides a wrong stamp in one of them.
func (o *Orb) SetFirmware(fw string) { o.mu.Lock(); o.deviceLocked().FW = fw; o.mu.Unlock() }

// SetSoftAP raises or lowers the provisioning AP and the address it answers for.
// The device derives both from the driver; a test names them.
func (o *Orb) SetSoftAP(up bool, ip string) {
	o.mu.Lock()
	d := o.deviceLocked()
	d.APOpen, d.ApIP = up, ip
	o.mu.Unlock()
}

// SetProvisioning is orb_mdns_set_provisioning: the state= word of the
// announcement, and the one thing that tells a hub a factory-reset orb from a
// joined one without dialing an address no wired hub can route to.
func (o *Orb) SetProvisioning(p bool) { o.mu.Lock(); o.deviceLocked().Provisioning = p; o.mu.Unlock() }

// SetNetworks installs scan results and settles the scan, as scan_collect does.
func (o *Orb) SetNetworks(nets ...Net) {
	o.mu.Lock()
	d := o.deviceLocked()
	d.Networks = append([]Net(nil), nets...)
	d.Scanning = false
	o.mu.Unlock()
}

// SetScanFailure makes every scan answer 500 until cleared. Both of the firmware's
// failure states are permanent until a ?fresh=1 re-arms them, and the hub has to
// cope with that rather than with a one-off blip.
func (o *Orb) SetScanFailure(on bool) { o.SetScanFailureReason(ternary(on, "scan failed", "")) }

// SetScanFailureReason chooses which of the two failure bodies the next scan answers:
// "scan timed out" is the SCAN_TIMEOUT branch (orb_net.c:2160, the driver never
// answered SCAN_DONE inside the window) and anything else stands for SCAN_FAILED
// (:2171). They read the same to a page and differ in what an owner should suspect,
// so a double that could only produce one would leave the other untested.
func (o *Orb) SetScanFailureReason(why string) {
	o.mu.Lock()
	d := o.deviceLocked()
	d.ScanFailure, d.ScanBusy, d.Scanning = why, false, false
	o.mu.Unlock()
}

func ternary(cond bool, a, b string) string {
	if cond {
		return a
	}
	return b
}

// SetScanBusy answers the 409 that an association in progress earns.
func (o *Orb) SetScanBusy(on bool) {
	o.mu.Lock()
	d := o.deviceLocked()
	d.ScanBusy, d.Scanning = on, false
	o.mu.Unlock()
}

// SetJoinFailure makes the next join answer 400 with this reason, standing in for
// the device refusing a value the fake cannot validate on its own.
func (o *Orb) SetJoinFailure(why string) {
	o.mu.Lock()
	o.deviceLocked().JoinFailure = why
	o.mu.Unlock()
}

// SetWifiTry steers the try (§5.2): the SSID→why map of networks the fake refuses,
// the address a lease lands at otherwise ("" for the device's own), and how long a
// try stays `trying` before the first GET /api/v1/wifi/try settles it. Any try in
// flight is forgotten, as a real orb's would be across a reboot.
func (o *Orb) SetWifiTry(refuse map[string]string, ip string, delay time.Duration) {
	o.mu.Lock()
	d := o.deviceLocked()
	d.TryRefuse, d.TryIP, d.TryDelay = refuse, ip, delay
	d.trySt = ""
	o.mu.Unlock()
}

// Device snapshots the radio and config state a test steered into the fake.
func (o *Orb) Device() (state, mac, ip, tz string, offset int, staUp, apOpen, scanning bool, rebooted int, joined [3]string) {
	o.mu.Lock()
	defer o.mu.Unlock()
	d := o.deviceLocked()
	return d.State, d.MAC, d.IP, d.TZ, d.TZOffset, d.StaUp, d.APOpen, d.Scanning, d.Rebooted,
		[3]string{d.Joined.SSID, d.Joined.Pass, d.Joined.TZ}
}

// DeviceName snapshots what POST /api/v1/name and the join body left in the double's
// NVS equivalent. A separate accessor rather than an eleventh slot on Device(): that
// signature is already ten positional returns deep, and a caller who wants the name
// should not have to count commas to get it.
func (o *Orb) DeviceName() string {
	o.mu.Lock()
	defer o.mu.Unlock()
	return o.deviceLocked().Name
}

// SetDeviceName plants a name in the double's NVS equivalent WITHOUT going over the
// wire — the one thing every other setter here avoids, and the reason it has a
// comment. The hub's cache is now a cache of a fact the device owns, so a test has to
// be able to move the device's copy out from under the hub: that is what the onboarding
// flow, a curl on the bench, or a second hub does. Status and join both echo the same
// single field, so no second copy here can disagree with the first.
func (o *Orb) SetDeviceName(name string) {
	o.mu.Lock()
	o.deviceLocked().Name = name
	o.mu.Unlock()
}

// ScreenCalls returns the /api/v1/screen arguments accepted so far, in order.
func (o *Orb) ScreenCalls() []string {
	o.mu.Lock()
	defer o.mu.Unlock()
	return append([]string(nil), o.deviceLocked().Screened...)
}

// --- wifi/scan (h_wifi_scan, orb_net.c:2136) ------------------------------------
//
// The firmware's scan is a state machine and so is the fake, because that shape is
// the bug class this double exists to catch: httpd has ONE worker, so a blocking
// scan starved the status poll and the timezone fetch behind it and the page hung
// on "loading…" (orb_net.c:1772-1781). The fix made scan answer
// {"status":"scanning"} at HTTP 200 — 200 on purpose, so the page's shared fetch
// helper treats it as a reply and not an error. A double that answered the network
// list synchronously would let the hub pass a test no real orb could satisfy.
func (o *Orb) serveWifiScan(w http.ResponseWriter, r *http.Request) {
	o.mu.Lock()
	d := o.deviceLocked()
	// ?fresh=1 re-arms from any settled state but is a no-op mid-scan, so two
	// eager taps cannot stack scans (orb_net.c:2141).
	if r.URL.Query().Has("fresh") && !d.Scanning {
		d.Scanning = true
	}
	scan, busy, fail := d.Scanning, d.ScanBusy, d.ScanFailure
	// wm-design §1.1: while a try is running, scan answers the 409 and starts nothing.
	tryBusy := d.trySt == "trying"
	var body string
	if !scan && !busy && fail == "" {
		body = scanRows(d.Networks)
	}
	o.mu.Unlock()
	switch {
	case tryBusy:
		writeJSON(w, 409, errBody(tryBusySay))
	case scan:
		writeJSON(w, 200, `{"status":"scanning"}`)
	case busy:
		writeJSON(w, 409, `{"error":"busy","code":"setup_busy", "detail":"association in progress"}`)
	case fail != "":
		writeJSON(w, 500, errBody(fail))
	default:
		writeJSON(w, 200, body)
	}
}

// scanRows formats the cached table as scan_collect renders s_scan_json
// (orb_net.c:2078-2103): ssid quoted, rssi and ch bare, open a JSON bool. The
// firmware commits an entry only if it fits, because a half-written one parses as
// nothing and renders as an empty network list; this loop stops clean at
// SCAN_MAX_NETWORKS for the same reason.
func scanRows(nets []Net) string {
	var b strings.Builder
	b.WriteString(`{"networks":[`)
	for i, n := range nets {
		if i >= ScanMaxNets {
			break
		}
		if i > 0 {
			b.WriteByte(',')
		}
		fmt.Fprintf(&b, `{"ssid":"%s","rssi":%d,"ch":%d,"open":%t}`,
			jsonSafe(n.SSID), n.RSSI, n.Ch, n.Open)
	}
	b.WriteString("]}")
	return b.String()
}

// --- wifi/join (h_wifi_join, orb_net.c:2177) ------------------------------------
//
// The body caps at JOIN_BODY_MAX, and an overlong value is REJECTED rather than
// truncated (json_str, orb_net.c:2745's rule): a 40-char SSID quietly becoming its
// first 32 sends the orb hunting for a network that does not exist, which the user
// sees as an unexplained join failure. A missing pass is an open network, not an
// error (orb_net.c:2221). tz is absent means "leave the stored zone alone"; {"tz":""}
// is what clears it (:2230).
//
// On hardware the reply usually dies with the connection, because applying
// credentials calls esp_wifi_disconnect() on the socket carrying it
// (orb_net.c:2270-2283). The double answers cleanly; the hub's tolerance for a lost
// reply is the thing to test against a real orb, not invented here.
// On a running orb the join is wm-design §1.1's try: the §1.3 creds rule answers 400
// pass_rejected (or ssid_required) for a pair the new network could never hold, a second
// join while one runs is the 409 wifi_trying, tz and name apply as today, and the answer
// names the new SSID, the old one it will come back to, and the 30 s the try is given.
// The fake settles the try on the first GET /api/v1/wifi/try after TryDelay (§5.2): a
// refused SSID ends `back` on the device's own address, anything else ends `joined` at
// TryIP. A provisioning device keeps today's join exactly.
func (o *Orb) serveWifiJoin(w http.ResponseWriter, r *http.Request) {
	body, ok := readBoundedBodyCoded(w, r, JoinBodyMax)
	if !ok {
		return
	}
	var req struct {
		SSID *string `json:"ssid"`
		Pass *string `json:"pass"`
		TZ   *string `json:"tz"`
		Name *string `json:"name"`
	}
	if json.Unmarshal(body, &req) != nil {
		writeJSON(w, 400, errBody("ssid required or too long"))
		return
	}
	ssid, pass, tz := dereq(req.SSID), dereq(req.Pass), dereq(req.TZ)
	o.mu.Lock()
	d := o.deviceLocked()
	why := d.JoinFailure
	if !d.Provisioning && why == "" {
		// §1.1's order for a running orb: creds rule, then today's tz and name
		// guards, then the busy wall — a join that was going to be refused anyway
		// is told why it is refused, not that the orb is busy.
		switch {
		case trySSIDRejected(ssid):
			why = "ssid required or too long"
		case req.Pass != nil && tryPassRejected(pass):
			why = tryPassSay
		}
		if why == "" && req.TZ != nil && (tzRejected(*req.TZ) || rawTzEscaped(body)) {
			why = "tz rejected"
		}
		if why == "" && req.Name != nil && (nameRejected(*req.Name) || rawNameEscaped(body)) {
			why = "name rejected"
		}
		if why == "" && d.trySt == "trying" {
			why = tryBusySay
		}
		if why == "" {
			d.trySt, d.trySSID, d.tryPass = "trying", ssid, pass
			d.tryFrom, d.tryWhy, d.tryAddr = d.Joined.SSID, "", ""
			d.tryAt = time.Now()
			if req.TZ != nil {
				d.Joined.TZ, d.TZ = *req.TZ, *req.TZ
			}
			if req.Name != nil {
				d.Name = *req.Name
			}
		}
		tryFrom := d.tryFrom
		o.mu.Unlock()
		switch {
		case why == tryBusySay:
			writeJSON(w, 409, errBody(why))
		case why != "":
			writeJSON(w, 400, errBody(why))
		default:
			writeJSON(w, 200, fmt.Sprintf(
				`{"state":"trying","ssid":"%s","from":"%s","limit_s":30}`,
				jsonSafe(ssid), jsonSafe(tryFrom)))
		}
		return
	}
	// The provisioning join: today's door, exactly as it was.
	// Two guards, both the firmware's: the decoded value must be printable ASCII
	// with no quote or backslash and within TZMax (tz_reject_reason), and the RAW
	// body must contain no escape in the tz value at all (tz_body_value). The second
	// is what encoding/json erases by decoding, so it is checked on the bytes.
	if ssid == "" || len(ssid) > SSIDMax || len(pass) > PassMax || len(tz) > TZMax {
		why = "ssid required or too long"
	}
	if why == "" && req.TZ != nil && (tzRejected(*req.TZ) || rawTzEscaped(body)) {
		why = "tz rejected"
	}
	// The name's pair of guards, same reasoning: absent leaves the stored name
	// alone, and an explicit "" clears it — which is why this branch distinguishes
	// a nil pointer from a pointer to an empty string rather than calling the
	// value truthy.
	if why == "" && req.Name != nil && (nameRejected(*req.Name) || rawNameEscaped(body)) {
		why = "name rejected"
	}
	if why == "" {
		d.Joined.SSID, d.Joined.Pass = ssid, pass
		if req.TZ != nil {
			d.Joined.TZ, d.TZ = *req.TZ, *req.TZ
		}
		if req.Name != nil {
			// Readable through DeviceName(), and deliberately NOT added to the
			// Joined tuple: that is a [3]string at five call sites, and a fourth
			// slot there buys nothing a getter cannot do.
			d.Name = *req.Name
		}
		d.State = "joining"
		d.AssocFails = 0 // a human just said "try these": the back-off ladder restarts
		d.Scanning = false
	}
	o.mu.Unlock()
	if why != "" {
		writeJSON(w, 400, errBody(why))
		return
	}
	writeJSON(w, 200, `{"state":"joining"}`)
}

// tryBusySay and tryPassSay are §2.4's two sentences, the words the firmware's
// orb.err.wifi_trying and orb.err.pass_rejected carry.
const (
	tryBusySay = "the orb is already trying a network; wait for its answer"
	tryPassSay = "password rejected"
)

// trySSIDRejected is §1.3's ssid arm: empty, over 32 bytes, or a byte below 0x20 or
// 0x7f.
func trySSIDRejected(ssid string) bool {
	if ssid == "" || len(ssid) > SSIDMax {
		return true
	}
	for i := 0; i < len(ssid); i++ {
		if ssid[i] < 0x20 || ssid[i] == 0x7f {
			return true
		}
	}
	return false
}

// tryPassRejected is §1.3's pass arm: a pass that is present and not open must be
// 8 to 63 bytes free of bytes below 0x20 and 0x7f, or exactly 64 hex digits (a WEP
// hex key). Anything else — 7 bytes, 65 bytes, 64 non-hex, a control byte — is the
// 400 the design refuses before the radio ever moves.
func tryPassRejected(pass string) bool {
	if pass == "" {
		return false // an open network is a join the firmware still answers
	}
	if len(pass) == 64 {
		hex := true
		for i := 0; i < len(pass); i++ {
			c := pass[i]
			if !(('0' <= c && c <= '9') || ('a' <= c && c <= 'f') || ('A' <= c && c <= 'F')) {
				hex = false
				break
			}
		}
		return !hex
	}
	if len(pass) < 8 || len(pass) > 63 {
		return true
	}
	for i := 0; i < len(pass); i++ {
		if pass[i] < 0x20 || pass[i] == 0x7f {
			return true
		}
	}
	return false
}

// --- wifi/try (h_wifi_try, wm-design §1.1; the fake's machine is §5.2) ---------------

func (o *Orb) serveWifiTry(w http.ResponseWriter, r *http.Request) {
	o.mu.Lock()
	d := o.deviceLocked()
	if d.trySt == "trying" && time.Since(d.tryAt) >= d.TryDelay {
		d.trySettleLocked(time.Now())
	}
	var body string
	switch d.trySt {
	case "trying":
		left := 30 - int(time.Since(d.tryAt).Seconds())
		if left < 0 {
			left = 0
		}
		body = fmt.Sprintf(`{"state":"trying","ssid":"%s","from":"%s","left_s":%d}`,
			jsonSafe(d.trySSID), jsonSafe(d.tryFrom), left)
	case "joined":
		body = fmt.Sprintf(`{"state":"joined","ssid":"%s","ip":"%s"}`,
			jsonSafe(d.trySSID), jsonSafe(d.tryAddr))
	case "back":
		body = fmt.Sprintf(`{"state":"back","ssid":"%s","from":"%s","ip":"%s","why":"%s"}`,
			jsonSafe(d.trySSID), jsonSafe(d.tryFrom), jsonSafe(d.tryAddr), jsonSafe(d.tryWhy))
	default:
		body = `{"state":"idle"}`
	}
	o.mu.Unlock()
	writeJSON(w, 200, body)
}

// trySettleLocked is §5.2's one step: the first read after the delay ends the try. A
// refused SSID comes back to the old pair — nothing was ever committed — and reports
// its map's why; anything else leases at TryIP and commits, which in the fake means
// Joined becomes the new pair.
func (d *device) trySettleLocked(now time.Time) {
	if why, refused := d.TryRefuse[d.trySSID]; refused {
		d.trySt, d.tryWhy, d.tryAddr = "back", why, d.IP
		d.AssocFails = 0 // the old pair went back on: the ladder restarts with it
		return
	}
	d.trySt, d.tryAddr = "joined", d.TryIP
	if d.tryAddr == "" {
		d.tryAddr = d.IP
	}
	d.Joined.SSID, d.Joined.Pass = d.trySSID, d.tryPass
	d.AssocFails = 0
	d.tryPass = "" // the password has done its one job; it outlives nothing
}

// --- wifi/ap (h_wifi_ap) --------------------------------------------------------
//
// Close only since §66: anything but a close is refused (apOpenGoneBody). Both
// spellings of the close are accepted, because the page sends {"on":"off"} and a
// person at a curl prompt sends {"on":false} (orb_net.c:2348). Closing is refused
// without a lease: an orb reachable by no other route is precisely the lockout the
// rescue path exists for, so "ok, closed" there would be actively harmful
// (orb_net.c:2363-2372).
func (o *Orb) serveWifiAP(w http.ResponseWriter, r *http.Request) {
	body, ok := readBoundedBodyCoded(w, r, ConfigBodyMax)
	if !ok {
		return
	}
	closeNow := false
	if strings.TrimSpace(string(body)) != "" {
		var req struct {
			On any `json:"on"`
		}
		if json.Unmarshal(body, &req) == nil {
			closeNow = spelledOff(req.On)
		}
	}
	o.mu.Lock()
	d := o.deviceLocked()
	if closeNow {
		if !d.StaUp {
			o.mu.Unlock()
			writeJSON(w, 409, errBody("no lease — the AP is the only way in"))
			return
		}
		d.APOpen = false
		o.mu.Unlock()
		writeJSON(w, 200, `{"state":"ap_closing"}`)
		return
	}
	o.mu.Unlock()
	// app-platform-plan §66: the hotspot exists only in a setup boot, so a request
	// cannot open one; the open half is refused in the firmware's sentence.
	writeJSON(w, 409, apOpenGoneBody)
}

// The mode door's three refusals, named so the scrape in door_bodies_test.go can hold
// them against h_wifi_mode's own text. A hand-typed refusal here is a sentence no orb
// has ever sent, which is the exact rot that test exists to catch.
const (
	noModeBody     = `{"error":"mode required (\"sta\")"}`
	badModeBody    = `{"error":"mode must be \"sta\""}`
	modeGoneBody   = `{"error":"the orb is a network device; the AP-only mode is gone"}`
	apOpenGoneBody = `{"error":"the setup hotspot opens only when the orb has no working network","code":"hotspot_not_needed"}`
)

// --- wifi/mode (h_wifi_mode) -----------------------------------------------------
//
// The persistent reachability choice, and the only HTTP door out of an isolation the
// page can itself put an orb into. Body is {"mode":"ap"|"sta"}; the reply names the
// mode that was stored rather than echoing the request, so a hub test can tell a
// device that normalised "sta" to the empty default from one that parroted a string.
// It reboots as its last act, exactly like /api/v1/reboot, so the double counts the
// accepted write and leaves the radio state as the new boot would find it: AP-isolated
// means the SoftAP is the only address, and the STA lease is gone.
func (o *Orb) serveWifiMode(w http.ResponseWriter, r *http.Request) {
	// h_wifi_mode's own char body[64]: it refuses content_len > 63 with 413, so the
	// bound is the buffer minus its NUL, not the buffer size.
	body, ok := readBoundedBody(w, r, 63)
	if !ok {
		return
	}
	var req struct {
		Mode *string `json:"mode"`
	}
	if json.Unmarshal(body, &req) != nil || req.Mode == nil {
		writeJSON(w, 400, noModeBody)
		return
	}
	// app-platform-plan §66: the station is the only mode. "ap" is refused, "sta" (or
	// empty) is the no-op it now is, anything else is the firmware's 400.
	switch *req.Mode {
	case "ap":
		writeJSON(w, 409, modeGoneBody)
	case "sta", "":
		writeJSON(w, 200, `{"state":"station","mode":"sta"}`)
	default:
		writeJSON(w, 400, badModeBody)
	}
}

// spelledOff accepts the two spellings one intent has, matching the firmware's
// off/false/0 set (orb_net.c:2350-2357) plus the JSON bool a curl user types.
func spelledOff(v any) bool {
	switch t := v.(type) {
	case bool:
		return !t
	case string:
		return t == "off" || t == "false" || t == "0"
	}
	return false
}

// --- config (h_config_get :1650, h_config_post :1708) ---------------------------
//
// Zone is one row of the picker. IANA is emitted only where it differs from Name:
// the canonical spelling IS the key for most rows, and at 62 rows the body is
// dominated by that repetition (orb_net.c:1673-1676). Clients fall back with
// z.iana || z.name, so dropping the condition makes a picker that cannot be
// distinguished from a broken one — hence the subset below carries both kinds.
type Zone struct {
	Name  string
	POSIX string
	IANA  string
	Label string
}

// zones is a subset of the firmware's s_tz_tbl (orb_net.c:267), copied verbatim
// rather than hand-typed, and TestFakeZonesMatchTheFirmwaresTable checks each row
// against the firmware source so a drift here fails the build. A subset is enough
// for the hub: it renders whatever it is handed and the picker's behaviour does not
// depend on carrying all 62 rows in a test double.
var zones = []Zone{
	{"UTC", "UTC0", "UTC", "UTC"},
	{"US/Eastern", "EST5EDT,M3.2.0,M11.1.0", "America/New_York", "New York"},
	{"US/Pacific", "PST8PDT,M3.2.0,M11.1.0", "America/Los_Angeles", "Los Angeles"},
	{"US/Arizona", "MST7", "America/Phoenix", "Phoenix (no clock change)"},
	{"Europe/London", "GMT0BST,M3.5.0/1,M10.5.0", "Europe/London", "London"},
	{"Europe/Berlin", "CET-1CEST,M3.5.0,M10.5.0/3", "Europe/Berlin", "Berlin"},
	{"Asia/Tokyo", "JST-9", "Asia/Tokyo", "Tokyo"},
	{"Asia/Kolkata", "KOLKA-5:30", "Asia/Kolkata", "Kolkata"},
	{"Pacific/Honolulu", "HONOL10", "Pacific/Honolulu", "Honolulu"},
	{"America/Santiago", "SANTI4SANTID3,M9.1.0/0,M4.1.0/0", "America/Santiago", "Santiago"},
}

func tzKnown(name string) bool {
	if name == "" || len(name) > TZMax {
		return false
	}
	for _, z := range zones {
		if z.Name == name {
			return true
		}
	}
	return !tzRejected(name) // any well-formed raw POSIX rule is a legal value
}

// tzRejected mirrors tz_reject_reason (orb_net.c:1247): printable ASCII only, no
// quote or backslash, non-empty and within TZMax. It deliberately does NOT consult
// the zone table, because the endpoint accepts any raw POSIX rule, and a double that
// demanded a table hit would 400 requests the device applies.
func tzRejected(tz string) bool {
	if tz == "" || len(tz) > TZMax {
		return true
	}
	for i := 0; i < len(tz); i++ {
		c := tz[i]
		if c < 0x20 || c > 0x7e || c == '"' || c == '\\' {
			return true
		}
	}
	return false
}

// nameRejected mirrors name_reject_reason (orb_net.c) including the two checks
// tzRejected has no reason to make: angle brackets, which orbfleet.cleanWord already
// refuses, and the whitespace form. The whitespace rules are here because the hub
// normalizes with strings.Fields BEFORE it dials, and a double that accepted
// "  Hall  " would let a hub test pass against an orb that stores a different
// string than the card displayed — the exact drift the feature exists to remove.
//
// Empty is NOT rejected here, because on POST /api/v1/name an empty value is a
// clear rather than a malformed one; the caller decides which of the two it sent.
func nameRejected(name string) bool {
	if len(name) > NameMax {
		return true
	}
	if name == "" {
		return false
	}
	prev := byte(' ')
	for i := 0; i < len(name); i++ {
		c := name[i]
		if c < 0x20 || c > 0x7e || c == '"' || c == '\\' || c == '<' || c == '>' {
			return true
		}
		if c == ' ' && prev == ' ' {
			return true
		}
		prev = c
	}
	return name[0] == ' ' || name[len(name)-1] == ' '
}

// rawNameEscaped is nameRejected's undecoded-bytes half, for the same reason
// rawTzEscaped exists: encoding/json erases the escape by decoding it, so the only
// way to see {"name":"Hall\u0000Clock"} is to look at the bytes.
func rawNameEscaped(body []byte) bool {
	return rawKeyEscaped(body, "name")
}

// rawKeyEscaped scans the raw value for one key. Shared with tz so the two cannot
// drift apart in the one respect that matters — both must look at the bytes the JSON
// decoder would have laundered.
func rawKeyEscaped(body []byte, key string) bool {
	i := bytes.Index(body, []byte(`"`+key+`"`))
	if i < 0 {
		return false
	}
	rest := body[i:]
	q := bytes.IndexByte(rest, ':')
	if q < 0 {
		return false
	}
	inner := rest[q+1:]
	end := bytes.IndexByte(inner, '"')
	if end < 0 {
		end = len(inner)
	}
	return bytes.IndexByte(inner[:end], '\\') >= 0
}

// rawTzEscaped is the guard that only the undecoded bytes can give: json_str drops
// the backslash and keeps the character after it, so {"tz":"EST5EDT\t"} reaches the
// device's own guard as the printable EST5EDTt and gets stored. tz_body_value
// refuses the escape outright for that reason (orb_net.c, the "may not contain an
// escape" branch), and a double built on encoding/json would decode and accept it.
func rawTzEscaped(body []byte) bool {
	return rawKeyEscaped(body, "tz")
}

func (o *Orb) serveConfigGet(w http.ResponseWriter) {
	o.mu.Lock()
	tz := o.deviceLocked().TZ
	offset := o.deviceLocked().TZOffset
	o.mu.Unlock()
	if tz == "" {
		tz = "UTC"
	}
	var b strings.Builder
	b.WriteString(`{"zones":[`)
	for i, z := range zones {
		if i > 0 {
			b.WriteByte(',')
		}
		b.WriteString(`{"name":"` + z.Name + `","posix":"` + z.POSIX + `",`)
		if z.IANA != z.Name {
			b.WriteString(`"iana":"` + z.IANA + `",`)
		}
		b.WriteString(`"label":"` + jsonSafe(z.Label) + `"}`)
	}
	// The tail repeats the row's own words: the live zone, its resolved rule, and
	// the measured offset that proves a valid-looking-but-degenerate rule took.
	fmt.Fprintf(&b, `],"tz":%q,"posix":%q,"tz_offset":%d}`, tz, posixFor(tz), offset)
	writeJSON(w, 200, b.String())
}

func posixFor(name string) string {
	for _, z := range zones {
		if z.Name == name {
			return z.POSIX
		}
	}
	return name // already a raw POSIX rule
}

func (o *Orb) serveConfigPost(w http.ResponseWriter, r *http.Request) {
	body, ok := readBoundedBody(w, r, ConfigBodyMax)
	if !ok {
		return
	}
	// {"tz":""} is a real request meaning clear to UTC; a body WITHOUT the key is
	// not, because tz is the only setting this endpoint owns and answering 200 to {}
	// turns a client bug into a silent no-op the page reports as saved
	// (orb_net.c:1741-1746). The reason goes to the device log, never the reply.
	var req struct {
		TZ *string `json:"tz"`
	}
	if json.Unmarshal(body, &req) != nil || req.TZ == nil {
		writeJSON(w, 400, `{"error":"tz rejected"}`)
		return
	}
	tz := *req.TZ
	if tz != "" && (tzRejected(tz) || rawTzEscaped(body)) {
		writeJSON(w, 400, `{"error":"tz rejected"}`)
		return
	}
	o.mu.Lock()
	d := o.deviceLocked()
	d.TZ = tz
	d.TZOffset = offsetFor(tz)
	offset := d.TZOffset
	o.mu.Unlock()
	shown := tz
	if shown == "" {
		shown = "UTC"
	}
	writeJSON(w, 200, fmt.Sprintf(`{"state":"zoned","tz":%q,"posix":%q,"tz_offset":%d}`,
		shown, posixFor(shown), offset))
}

// serveNamePost mirrors h_name_post (orb_net.c), including the one place its
// contract deliberately differs from the config handler above: a body WITHOUT the
// "name" key answers 200 with the name unchanged, because name is one field of
// several a client may be setting, while tz is the only thing /api/v1/config owns
// and a body missing it can only be a broken client. A test that conflates the two
// would pass against a firmware that rejects a request the real device accepts.
func (o *Orb) serveNamePost(w http.ResponseWriter, r *http.Request) {
	body, ok := readBoundedBodyCoded(w, r, NameBodyMax)
	if !ok {
		return
	}
	var req struct {
		Name *string `json:"name"`
	}
	if json.Unmarshal(body, &req) != nil {
		writeJSON(w, 400, errBody("name rejected"))
		return
	}
	o.mu.Lock()
	d := o.deviceLocked()
	if req.Name != nil {
		name := *req.Name
		if name != "" && (nameRejected(name) || rawNameEscaped(body)) {
			o.mu.Unlock()
			writeJSON(w, 400, errBody("name rejected"))
			return
		}
		d.Name = name
	}
	out := d.Name
	o.mu.Unlock()
	writeJSON(w, 200, fmt.Sprintf(`{"state":"named","name":%q}`, out))
}

// offsetFor is the fake's stand-in for tz_offset_min: the hub needs a number that
// changes with the zone, which is the only way to test that a page reports the
// effect rather than an echo of what it sent.
func offsetFor(tz string) int {
	switch tz {
	case "", "UTC":
		return 0
	case "US/Eastern":
		return 300
	case "US/Pacific":
		return 480
	case "Europe/Berlin":
		return -60
	case "Asia/Tokyo":
		return -540
	}
	return 0
}

// --- the K1 confirm card, ki-2 contract 8 -------------------------------------------------

// confirmWaitDefault is the double's patience with a hand at the glass, the firmware's
// ORB_CONFIRM_WAIT_MS (main/app/orb_confirm.h) in Go's own unit: a minute, because that is
// how long a person standing at the orb gets to decide. A test of that minute does not have
// to wait it out — SetConfirmWait says how long to hold.
const confirmWaitDefault = 60 * time.Second

// otaConfirmWords copies main/net/orb_net.c's ota_confirm_words, words and all: the title is
// the kind of not-provably-newer this is and the body the sentence under it. `which` keeps the
// C function's numbering — 0 an older install, 1 a differently-built copy of the release being
// run, 2 a stamp that cannot be read — and the stamps reach the card clamped to twenty of them,
// runes here where the C counts bytes: a build stamp is ASCII by construction, and the clamp is
// a display bound rather than an encoding question.
func otaConfirmWords(from, to string, which int) (title, body string) {
	trunc := func(s string) string {
		if r := []rune(s); len(r) > 20 {
			return string(r[:20])
		}
		return s
	}
	fc, tc := trunc(from), trunc(to)
	switch which {
	case 0:
		return "OLDER FIRMWARE", fmt.Sprintf(
			"Install firmware %s over %s? Press the knob to allow. Turn it to cancel.", tc, fc)
	case 1:
		return "SAME RELEASE", fmt.Sprintf(
			"Install another build of %s over %s? Press the knob to allow. Turn it to cancel.", tc, fc)
	default:
		return "FIRMWARE", fmt.Sprintf("Install firmware %s? This orb can't tell if it is newer"+
			" than %s. Press the knob to allow. Turn it to cancel.", tc, fc)
	}
}

// appConfirmWords copies main/app/orb_app_install.c's app_confirm_words: the same three sentences
// the OTA card speaks, with `app` where the firmware's says `firmware`, OLDER APP and APP as the
// firmware's titles for the same two cases, and the same twenty-rune clamp on the stamps. The
// install gate asks with these words, which is why one slot answers both askers: the firmware's
// orb_confirm has exactly one core.
func appConfirmWords(from, to string, which int) (title, body string) {
	trunc := func(s string) string {
		if r := []rune(s); len(r) > 20 {
			return string(r[:20])
		}
		return s
	}
	fc, tc := trunc(from), trunc(to)
	switch which {
	case 0:
		return "OLDER APP", fmt.Sprintf(
			"Install app %s over %s? Press the knob to allow. Turn it to cancel.", tc, fc)
	case 1:
		return "SAME RELEASE", fmt.Sprintf(
			"Install another build of %s over %s? Press the knob to allow. Turn it to cancel.", tc, fc)
	default:
		return "APP", fmt.Sprintf("Install app %s? This orb can't tell if it is newer"+
			" than %s. Press the knob to allow. Turn it to cancel.", tc, fc)
	}
}

// confirmKind reads the order the route already reached — firmware.OrderAsk, which means
// "not provably newer" — and names which of the three cards the firmware's wording splits that
// into. Order folds the reasons into one verdict, so the reason comes from the stamps themselves
// exactly as h_ota_body reads them: stamps that do not parse at all is the card that says so
// (`which` 2), stamps that parse and sit equal is a rebuild of the same release (1), and anything
// else the two stamps disagree about is the older install (0) — the C does not ask which way.
func confirmKind(installed, incoming string) int {
	a, aok := firmware.ParseVersion(installed)
	b, bok := firmware.ParseVersion(incoming)
	if !aok || !bok {
		return 2
	}
	if a.Compare(b) == 0 {
		return 1
	}
	return 0
}

// confirmBeginLocked is orb_confirm_ask's guard, on the auth session when the gate is up and on
// the stash when it is down. Callers hold o.mu and nothing deeper: the session takes its own
// lock inside, which is the one order this double is allowed (o.mu, then the session's) and the
// order the race test proves it keeps.
func (o *Orb) confirmBeginLocked(title, body string) bool {
	if o.k2 != nil && o.k2.v != nil {
		return o.k2.v.S.ConfirmBegin(title, body)
	}
	if o.confirmTitle != "" || o.confirmBody != "" {
		return false // the slot is a slot with the gate down too
	}
	o.confirmTitle, o.confirmBody = title, body
	if o.confirmKnob == nil {
		o.confirmKnob = make(chan bool, 8)
	}
	return true
}

// confirmEndLocked is orb_confirm_hide from whoever holds the card: the session's slot when the
// gate is up, the stash when it is down. Going down twice is the same no either way.
func (o *Orb) confirmEndLocked() {
	if o.k2 != nil && o.k2.v != nil {
		o.k2.v.S.ConfirmEnd()
		return
	}
	o.confirmTitle, o.confirmBody = "", ""
}

// ConfirmOnGlass is the double's own read of the slot, for a test and for any door that has to
// tell a refusal from a hold: the card's two lines, and whether one is up at all.
func (o *Orb) ConfirmOnGlass() (title, body string, ok bool) {
	o.mu.Lock()
	defer o.mu.Unlock()
	if o.k2 != nil && o.k2.v != nil {
		return o.k2.v.ConfirmOnGlass()
	}
	if o.confirmTitle == "" && o.confirmBody == "" {
		return "", "", false
	}
	return o.confirmTitle, o.confirmBody, true
}

// confirmWaitLocked is the minute, or whatever SetConfirmWait filed in its place.
func (o *Orb) confirmWaitLocked() time.Duration {
	if o.confirmWait <= 0 {
		return confirmWaitDefault
	}
	return o.confirmWait
}

// SetConfirmWait says how long a held confirm card waits for the knob before the orb gives up on
// it. The double's default is the firmware's minute; a test names a fraction of one.
func (o *Orb) SetConfirmWait(d time.Duration) {
	o.mu.Lock()
	o.confirmWait = d
	o.mu.Unlock()
}

// holdResolved is the knob's answer as the held card saw it, and it is one of exactly three: a
// press, a turn (which the firmware reads as the cancel it is), or nobody at the glass.
type holdResolved int

const (
	holdNothing holdResolved = iota
	holdPress
	holdTurn
)

// holdLocked is what K1's confirm card really is: the handler stands in the router's task with
// the card on the glass, holding no lock while it waits — o.mu goes back, or the caller's own
// press could never be taken — until the knob answers, the patience runs out, or the caller hangs
// up. The returned func is the hide, and every caller runs it deferred with the lock back in
// hand; the card coming down is the one thing all three answers have in common.
func (o *Orb) holdLocked(k *k2, ctx context.Context, wait time.Duration) (holdResolved, func()) {
	ch := o.confirmKnob
	if k != nil && k.knob != nil {
		ch = k.knob
	}
	// The same drain the firmware's ask runs before it waits: a press that landed on a card whose
	// asker had already given up has no business answering this one.
	select {
	case <-ch:
	default:
	}
	hide := func() { o.confirmEndLocked() }
	if ch == nil { // no waiter at all: nobody is at this glass
		return holdNothing, hide
	}
	o.mu.Unlock()
	select {
	case press := <-ch:
		o.mu.Lock()
		if press {
			return holdPress, hide
		}
		return holdTurn, hide
	case <-ctx.Done(): // the caller gave up on the request
		o.mu.Lock()
		return holdNothing, hide
	case <-time.After(wait):
		o.mu.Lock()
		return holdNothing, hide
	}
}

// --- ota (h_ota, orb_net.c:3522) -------------------------------------------------
//
// The firmware's rules, mirrored rather than invented: Content-Length is
// mandatory (411 without it), 96 bytes is the floor below which the body is not
// an image (400), and the success body names the slot and points at the reboot
// that activates it. The double stages bytes and waits; it does not apply them
// until serveReboot says so.
//
// K1 (k1-2) adds what happens BEFORE any of that: the body is read for its version
// stamp first, the stamp is ordered against the running one, and the answers come
// in the order the firmware's h_ota_body gives them — `not_an_image` for bytes with
// no descriptor, `same_version` for the identical stamp, the knob's card for a push
// that is not provably newer, and the signature check last, on the staged slot. The
// fake cannot verify a real ECDSA trailer, so `RefuseSignature` files the verdict the
// checker would have reached; everything else it answers from the bytes it was sent.
func (o *Orb) serveOTA(w http.ResponseWriter, r *http.Request) {
	if r.ContentLength <= 0 {
		writeJSON(w, 411, `{"error":"Content-Length required"}`)
		return
	}
	o.mu.Lock()
	slot := o.deviceLocked().SlotBytes
	o.mu.Unlock()
	if slot > 0 && r.ContentLength > slot {
		// The firmware's 413, byte for byte the shape ota_too_large_body() builds.
		writeJSON(w, 413, fmt.Sprintf(`{"error":"too large","max":%d,"size":%d,"detail":"this firmware is %d bytes `+
			`and this orb's update slot holds %d. An orb set up before v1.9.0 has the smaller `+
			`slots: install this firmware once over the USB cable (Orb Manager's cable install, `+
			`or the setup page), and its Wi-Fi, pairings, apps and themes stay"}`,
			slot, r.ContentLength, r.ContentLength, slot))
		return
	}
	blob, err := io.ReadAll(io.LimitReader(r.Body, r.ContentLength+1))
	if err != nil || int64(len(blob)) != r.ContentLength {
		writeJSON(w, 400, `{"error":"upload aborted by client"}`)
		return
	}
	if len(blob) < 96 {
		writeJSON(w, 400, `{"error":"body too small to be an image"}`)
		return
	}
	// Step 2, and in this order: the version comes off the image, so an orb that
	// cannot read one never reaches the order gate and never flashes anything.
	incoming, ok := firmware.ImageVersion(blob)
	if !ok {
		writeJSON(w, 400, `{"error":"not_an_image","detail":`+
			strconv.Quote("no app descriptor in the first 4 KB")+`}`)
		return
	}
	o.mu.Lock()
	d := o.deviceLocked()
	switch firmware.Order(d.FW, incoming) {
	case firmware.OrderIdentical:
		o.mu.Unlock()
		writeJSON(w, 409, `{"error":"same_version","version":`+strconv.Quote(incoming)+`}`)
		return
	case firmware.OrderAsk:
		// The card on the glass, answered by the fixture's knob rather than a hand on it.
		// Only a press stages; a turn, a long press, and the minute with nobody at the orb
		// all refuse the same way, and the refusal names both stamps because the card did.
		//
		// "hold" is the same card as the firmware runs it: the words go up, this handler
		// waits for a knob that may never come, and the press, the turn, the timeout or the
		// caller's own hang-up is what answers it. The second guard the C route runs before
		// raising the card is not run here: orb_confirm_ask already answered no to that
		// question by refusing the slot, and a check that ran anyway would be one more place
		// for the two answers to drift.
		if d.KnobAnswer == "hold" {
			title, body := otaConfirmWords(d.FW, incoming, confirmKind(d.FW, incoming))
			if !o.confirmBeginLocked(title, body) {
				o.mu.Unlock()
				writeJSON(w, 409, `{"error":"confirm_busy"}`)
				return
			}
			// The line the glass shows, and the hand -autopress files for it: two seconds,
			// which is past the arm delay the firmware ignores a sooner press for. The print
			// is here rather than in k2.after, where the reset card's line prints, because
			// the ask is gone by the time a response exists to print from — the answer to a
			// held card IS the card's coming down.
			fmt.Printf("confirm card: %q %s\n", title, body)
			if k := o.k2; k != nil && k.press || o.autoPress {
				time.AfterFunc(2*time.Second, func() {
					if _, _, ok := o.ConfirmOnGlass(); ok { // the card this timer was for
						o.Knob(true)
					}
				})
			}
			k := o.k2
			wait := o.confirmWaitLocked()
			answer, hide := o.holdLocked(k, r.Context(), wait)
			d = o.deviceLocked() // the wait was long enough that the device is re-read
			hide()               // orb_confirm_hide: the card goes down whatever the answer was
			switch answer {
			case holdPress:
				d.Downlog = append(d.Downlog, "firmware "+d.FW+" -> "+incoming)
			default:
				o.mu.Unlock()
				writeJSON(w, 409, `{"error":"downgrade_not_confirmed","from":`+
					strconv.Quote(d.FW)+`,"to":`+strconv.Quote(incoming)+`}`)
				return
			}
			break
		}
		// The immediate fixtures still go through the one slot, so a pairing or reset card on
		// the glass refuses this ask exactly as it refuses a held one (the one-card rule).
		if d.KnobAnswer != "busy" {
			title, body := otaConfirmWords(d.FW, incoming, confirmKind(d.FW, incoming))
			if !o.confirmBeginLocked(title, body) {
				o.mu.Unlock()
				writeJSON(w, 409, `{"error":"confirm_busy"}`)
				return
			}
			o.confirmEndLocked()
		}
		switch d.KnobAnswer {
		case "press":
			d.Downlog = append(d.Downlog, "firmware "+d.FW+" -> "+incoming)
		case "busy":
			o.mu.Unlock()
			writeJSON(w, 409, `{"error":"confirm_busy"}`)
			return
		default:
			o.mu.Unlock()
			writeJSON(w, 409, `{"error":"downgrade_not_confirmed","from":`+
				strconv.Quote(d.FW)+`,"to":`+strconv.Quote(incoming)+`}`)
			return
		}
	}
	if d.RefuseSignature != "" {
		// The staged slot erased: on the device the refusal runs after staging and
		// un-stages it, and the double never writes a slot it means to refuse, so the
		// observable state is the same — nothing staged, running image untouched.
		verdict, detail := d.RefuseSignature, "the release key on this image is not one this orb trusts"
		if verdict == "tampered" || verdict == "damaged" {
			detail = "the trailer does not describe the bytes it came with"
		}
		o.mu.Unlock()
		writeJSON(w, 403, `{"error":"signature","verdict":`+strconv.Quote(verdict)+
			`,"detail":`+strconv.Quote(detail)+`}`)
		return
	}
	d.Staged, d.StagedBytes = blob, len(blob)
	d.StagedFW = incoming
	o.mu.Unlock()
	writeJSON(w, 200, `{"state":"staged","slot":"b","bytes":`+strconv.Itoa(len(blob))+
		`,"reboot":"POST /api/v1/reboot"}`)
}

// OTAState reports what /api/v1/ota last staged and whether a reboot consumed
// it, for the hub-side test that wants the two-request shape rather than its
// own call log.
func (o *Orb) OTAState() (stagedBytes int, bootedStaged bool, fw string) {
	o.mu.Lock()
	defer o.mu.Unlock()
	d := o.deviceLocked()
	return d.StagedBytes, d.RebootedViaOTA, d.FW
}

// SetOTANextFW names the stamp the next staged-and-rebooted image will report.
// The double now reads that stamp off the image it was given, so this is the
// override rather than the source: it names a stamp no bytes carry, which is how a
// test models the boot that took the slot and rolled back, reporting the old build
// it woke on.
func (o *Orb) SetOTANextFW(fw string) { o.mu.Lock(); o.deviceLocked().OTANextFW = fw; o.mu.Unlock() }

// SetKnobAnswer files the owner's hand on the glass for the next confirm card:
// "press" allows, "turn" cancels, "none" waits out the minute (the default), and
// "busy" stands for a card already on the glass. K1's pushes are refused without a
// press, so a test that wants one through names it here.
//
// "hold" is the odd one: it files no answer at all. The card goes up, the request waits, and
// the hand that answers it is a real Orb.Knob — or the patience in SetConfirmWait, or the
// caller hanging up. A double with no hand on it should say "none", which is what this flag
// defaults to; a run that wants to behave like an orb somebody is standing at says "hold".
func (o *Orb) SetKnobAnswer(answer string) {
	o.mu.Lock()
	o.deviceLocked().KnobAnswer = answer
	o.mu.Unlock()
}

// SetSlotBytes sets the spare app slot's size the OTA door checks (0: no limit).
func (o *Orb) SetSlotBytes(n int64) {
	o.mu.Lock()
	o.deviceLocked().SlotBytes = n
	o.mu.Unlock()
}

// SetRefuseSignature makes the seal check answer this verdict word for the next
// image, app or firmware alike, and nothing stages. The double cannot run k1-1's
// checker, so the verdict is a fixture rather than a computation — and a refusal
// the hub can only be tested against by being typed.
func (o *Orb) SetRefuseSignature(verdict string) {
	o.mu.Lock()
	o.deviceLocked().RefuseSignature = verdict
	o.mu.Unlock()
}

// SetDevMode is the knob's DEVELOPER row, doubled: nothing on the LAN can write the
// sigstore's flag, so a test files it the same way it files a scan result. It is
// what /api/v1/status reports as dev_mode, and what decides whether an unsigned
// install is taken as a dev seal or refused.
func (o *Orb) SetDevMode(on bool) { o.mu.Lock(); o.deviceLocked().DevMode = on; o.mu.Unlock() }

// Downlog is the orb's downgrade ledger — one line per allowed downgrade, oldest
// first, `what from -> to`. k1-2 logs the act on the device and Orb Manager logs it
// on the hub; a test that asserts the first half reads it back here.
func (o *Orb) Downlog() []string {
	o.mu.Lock()
	defer o.mu.Unlock()
	return append([]string(nil), o.deviceLocked().Downlog...)
}

// SetRebootDies arms the next N accepted /api/v1/reboot calls to boot the
// staged slot and then die before answering — the lost-ack race, doubled.
func (o *Orb) SetRebootDies(n int) { o.mu.Lock(); o.deviceLocked().RebootDies = n; o.mu.Unlock() }

// --- studio/check (h_studio_check, om-fw F4) -------------------------------------
//
// The settings page's "Check for updates now": an ask to open a Studio Mode session
// with delivery set to ask. The double has no Studio Mode of its own, so it answers
// the way an idle, linked orb does — the session opens, nothing is staged, and the
// whole effect is that the orb starts asking. The two other answers the orb can give
// are exception switches a test sets before dialling: StudioOn says a session was
// already running, StudioUnlinked says there is no site to ask.
func (o *Orb) serveStudioCheck(w http.ResponseWriter) {
	o.mu.Lock()
	d := o.deviceLocked()
	d.StudioChecks++
	on, unlinked := d.StudioOn, d.StudioUnlinked
	o.mu.Unlock()
	if unlinked {
		writeJSON(w, 409, `{"error":"not_linked","code":"not_linked"}`)
		return
	}
	if on {
		writeJSON(w, 200, `{"state":"already_on"}`)
		return
	}
	writeJSON(w, 200, `{"state":"asking"}`)
}

// --- reboot (h_reboot, orb_net.c:2552) ------------------------------------------
//
// The device arms a one-shot esp_timer for 750 ms and answers before it fires, so
// the caller gets its reply and then loses the connection. Counting the accepted
// calls lets a test assert the hub asked exactly once.
func (o *Orb) serveReboot(w http.ResponseWriter) {
	o.mu.Lock()
	d := o.deviceLocked()
	d.Rebooted++
	o.Owed = nil // the boot loads every deferred install
	// h_ota staged a slot and h_reboot is the request that activates it: the
	// running stamp moves to what the caller declared, once. A double that moved
	// FW on the upload would let a hub test pass on a client that never learns
	// the reboot is a second request (orb_net.c says so in the body it echoes).
	if d.StagedBytes > 0 {
		d.RebootedViaOTA = true
		// A board boots the image it was given, so the stamp it comes back with is
		// the one read off that image at the upload. OTANextFW stays the override it
		// was written to be — it names the stamp a test wants reported no matter what
		// the bytes carried, which is how the lost-ack tests model an image that
		// never took and rolled back on its own.
		switch {
		case d.OTANextFW != "":
			d.FW = d.OTANextFW
		case d.StagedFW != "":
			d.FW = d.StagedFW
		}
		d.Staged, d.StagedBytes = nil, 0
	}
	dies := d.RebootDies
	if dies > 0 {
		d.RebootDies--
	}
	o.mu.Unlock()
	if dies > 0 {
		// The board took the commit and fell into the boot before the ack
		// could leave: the boot above is applied, the reply never is. Closing
		// the connection mid-response is what the hub's client sees on the
		// wire when an ESP32 restarts under a POST.
		if hj, ok := w.(http.Hijacker); ok {
			if c, _, err := hj.Hijack(); err == nil {
				_ = c.Close()
				return
			}
		}
		panic(http.ErrAbortHandler)
	}
	writeJSON(w, 200, `{"state":"rebooting"}`)
}

// serveReprov mirrors h_reprov: both refusals come before any action, and the accepted
// answer is the same body the firmware sends from in front of a 750 ms timer.
//
// The double performs the boot transition in the call, because it has no boot to wait
// for. That is the same compromise serveReboot made from the start, and it is the useful
// one: a hub test that had to poll its way through a fake reboot would be asserting on
// the double's theatre rather than on the hub's handling.
func (o *Orb) serveReprov(w http.ResponseWriter) {
	o.mu.Lock()
	d := o.deviceLocked()
	switch {
	case d.Provisioning || d.State == "provisioning":
		// The firmware's guard is orb_net_is_provisioning(), which is the boot branch's
		// flag and not merely "the AP is up": an orb whose owner opened the AP from the
		// config page is connected, reachable and still worth rebooting into recovery.
		// Refusing on APOpen here would make the double disagree with the device.
		o.mu.Unlock()
		writeJSON(w, 409, `{"error":"already provisioning"}`)
		return
	case o.NoAPFallback:
		o.mu.Unlock()
		writeJSON(w, 409, `{"error":"no AP fallback in this build"}`)
		return
	}
	d.Reprov++
	d.State, d.Provisioning = "provisioning", true
	d.APOpen, d.ApIP, d.StaUp = true, "192.168.4.1", false
	o.mu.Unlock()
	writeJSON(w, 200, `{"state":"rebooting","into":"provisioning"}`)
}

// Reprovisioned reports how many /api/v1/reprov requests the double accepted. Separate
// from Device() rather than another slot in its tuple: that signature has callers across
// the hub's tests, and a reprov counter does not belong with the radio fields.
func (o *Orb) Reprovisioned() int {
	o.mu.Lock()
	defer o.mu.Unlock()
	return o.deviceLocked().Reprov
}

// --- screen (h_screen, orb_net.c:2657) -------------------------------------------
//
// Screen switch and synthetic knob events share one endpoint on purpose: they are
// one test (go to the menu, arm it, scroll, choose), and splitting them would make
// the caller trust ordering across two URLs (orb_net.c:2671-2673).
//
// The known-app list is the registry's own slugs, and "hue" is the color picker's
// registered alias. It is device-owned text: the firmware logs an unknown to= and
// puts only its own words in the body, because repeating caller-controlled text is
// how a quoting bug becomes someone else's problem (orb_net.c:2684-2692).
const knownApps = `["clock","color_picker","hue","menu"]`

func (o *Orb) serveScreen(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	to := q.Get("to")
	haveTo, haveTurn, havePT := q.Has("to"), q.Has("turn"), q.Has("push_turn")
	turn, push, hold := q.Get("turn"), q.Get("push"), q.Get("hold")

	if haveTo && !knownApp(to) {
		writeJSON(w, 400, `{"error":"unknown app","known":`+knownApps+`}`)
		return
	}
	if !haveTo && !haveTurn && !havePT && push == "" && hold == "" {
		writeJSON(w, 400, `{"error":"to, turn, push, push_turn or hold required"}`)
		return
	}
	o.mu.Lock()
	d := o.deviceLocked()
	for _, kv := range [][2]string{{"to", to}, {"turn", turn}, {"push", push}, {"hold", hold}} {
		if kv[1] != "" {
			d.Screened = append(d.Screened, kv[0]+"="+kv[1])
		}
	}
	o.mu.Unlock()
	writeJSON(w, 200, `{"state":"accepted"}`)
}

func knownApp(slug string) bool {
	switch slug {
	case "clock", "color_picker", "hue", "menu":
		return true
	}
	return false
}

// --- status (h_status, orb_net.c:1378) -------------------------------------------

// serveStatus renders the same field list and order as the firmware's snprintf
// (orb_net.c:1554-1600), including the mac item 1 added and the two fields whose
// width varies between boots — wifi_reason_name and idle.dimmed — which is why the
// body is a range and not a constant. The knob and idle blocks are here because the
// hub parses status with struct tags, and a field the device never sent decodes to
// the same zero as a device honestly reporting one.
// serveStatus answers h_status's two bodies (app-platform-plan §65.4): the plain read is the
// hub's slim one, ?full=1 the bench's whole body. Every slim key is in the full body,
// in the same order, so the two share one set of reads.
func (o *Orb) serveStatus(w http.ResponseWriter, r *http.Request) {
	o.mu.Lock()
	d := o.deviceLocked()
	state, mac, ip := d.State, d.MAC, d.IP
	rssi, tz, offset := d.RSSI, d.TZ, d.TZOffset
	reason, fails, ap := d.WifiReasonName, d.AssocFails, d.APOpen
	// The device's own name, echoed in the firmware's position — after tz_offset,
	// before ap. jsonSafe because a test steers an odd string into the double
	// directly, which the real device's own guard would have refused on the way in.
	name := jsonSafe(d.Name)
	fw := d.FW
	if fw == "" {
		fw = "orbfake"
	}
	devMode := d.DevMode
	if tz == "" {
		tz, reason = "UTC", "OK"
	}
	// The network the orb is on: the pair a try committed, or the fake's default one.
	ssid := "orbfake-net"
	if d.Joined.SSID != "" {
		ssid = jsonSafe(d.Joined.SSID)
	}
	// h_status's "apps" array is the broker's pass line, so it is computed under the
	// lock like everything else here and interpolated after: a double that always said
	// "[]" would let a hub test pass against an orb that has apps on it.
	ledger := o.ledgerJSONLocked()
	o.mu.Unlock()
	// dev_mode is K1-4's key, and since K1 the fake carries the flag for real:
	// the knob's DEVELOPER row owns it (no LAN door writes it), a test files it
	// with SetDevMode, and both frames below answer it through devModeRewrite —
	// which spells the word as the base fake does and what the hub's status
	// contract pairs with h_status, and rewrites the one word only for an orb
	// that has actually been put into the mode.
	// K2 §10: both bodies carry the flag and the boot id. With the gate down this double says
	// auth:0 and a boot of zeros, which is what every pre-K2 caller reads today and what keeps the
	// hub's suite signing nothing; enforcing, it says what a device says. The keys are the same and
	// in the same places either way, which is what the firmware's own format strings do too.
	// v1.9.8: "keys" is the firmware's API-key switch (CONFIG_ORB_API_KEYS, off by default); this
	// double answers keys, so it says true, the switch's on side.
	auth, boot, epoch := o.statusAuth()
	const zeroBoot = "00000000000000000000000000000000"
	if boot == "" {
		boot = zeroBoot
	}
	if r.URL.Query().Get("full") != "1" {
		writeJSON(w, 200, `{"state":"`+devModeRewrite(devMode, state+`","ip":"`+ip+`","host":"`+mdnsHost(mac)+`","mac":"`+mac+
			`","rssi":`+strconv.Itoa(rssi)+`,"ssid":"`+ssid+`","fw":"`+fw+`","idf":"v5.4",`+
			`"art_ready":true,"art_bytes":8388608,"slot":"a","img":"valid",`+
			`"synced":`+fmt.Sprint(state == "connected")+
			`,"epoch":`+strconv.FormatInt(epoch, 10)+`,"tz":"`+tz+`","tz_offset":`+strconv.Itoa(offset)+
			`,"name":"`+name+`"`+
			`,"ap":`+fmt.Sprint(ap)+`,"assoc_fails":`+strconv.FormatUint(uint64(fails), 10)+
			`,"wifi_reason":0,"wifi_reason_name":"`+jsonSafe(reason)+`","rst":3,"rst_name":"sw"`+
			`,"auth":`+auth+`,"keys":true,"boot":"`+boot+`",`+
			`"question":false,"sd":{"wipe":"","wipe_card":"none"},`+
			`"dev_mode":false}`))
		return
	}
	writeJSON(w, 200, `{"state":"`+devModeRewrite(devMode, state+`","ip":"`+ip+`","host":"`+mdnsHost(mac)+`","mac":"`+mac+
		`","rssi":`+strconv.Itoa(rssi)+`,"ssid":"`+ssid+`","fw":"`+fw+`","idf":"v5.4",`+
		`"heap_internal":131072,"heap_internal_largest":65536,"heap_psram":2097152,`+
		`"art_ready":true,"art_bytes":8388608,"art_pages":2048,"art_banks":8,"art_refusals":0,`+
		`"slot":"a","img":"valid","synced":`+fmt.Sprint(state == "connected")+
		`,"epoch":`+strconv.FormatInt(epoch, 10)+`,"tz":"`+tz+`","tz_offset":`+strconv.Itoa(offset)+
		`,"name":"`+name+`"`+
		`,"ap":`+fmt.Sprint(ap)+`,"assoc_fails":`+strconv.FormatUint(uint64(fails), 10)+
		`,"wifi_reason":0,"wifi_reason_name":"`+jsonSafe(reason)+`",`+
		`"dev_mode":false,`+
		`"knob":{"raw":4000,"det":100,"spd10":40,"span":9,"valley":2,"ab":3,"vhits":90,"shits":10},`+
		`"idle":{"on":true,"dimmed":false,"since_s":12,"timeout_s":60,"lit_pct":80,`+
		`"dim_pct":20,"wakes":3,"worst_mg":44,"worst_dark_mg":12,"stamps":6,"writes_failed":0},`+
		`"auth":`+auth+`,"keys":true,"boot":"`+boot+`",`+
		`"apps":`+ledger+`}`))
}

// devModeRewrite answers the status frames' `dev_mode` for the orb this double
// actually is. The frames spell the key with tf(false)'s word — an orb nobody
// put into developer mode, which is the pairing the hub-side contract test and
// the sandbox lint both read off the shipped text — and an orb a test filed
// into the mode has that single word rewritten before the frame goes out. The
// pattern is assembled from tf() rather than spelled whole so the frames'
// pinned text stays exactly two occurrences.
func devModeRewrite(on bool, frame string) string {
	if !on {
		return frame
	}
	return strings.Replace(frame, `"dev_mode":`+tf(false), `"dev_mode":`+tf(true), 1)
}

// --- shared helpers --------------------------------------------------------------

// readBoundedBody enforces the two rejections every POST handler in the firmware
// makes before it parses anything: a missing Content-Length is a 400, and an
// overlong body is a 413 rather than a clip (h_wifi_join :2192-2201, h_config_post
// :1721-1728, h_wifi_ap :2331). Clipping is the worse failure mode in each case.
func readBoundedBody(w http.ResponseWriter, r *http.Request, max int) ([]byte, bool) {
	return readBounded(w, r, max, false)
}

// readBoundedBodyCoded is readBoundedBody for a door whose refusals carry their words code
// (words-all: the doors the orb's own pages call, h_wifi_join, h_wifi_ap, h_name_post);
// h_config_post is the hub's door and still answers without one.
func readBoundedBodyCoded(w http.ResponseWriter, r *http.Request, max int) ([]byte, bool) {
	return readBounded(w, r, max, true)
}

func readBounded(w http.ResponseWriter, r *http.Request, max int, coded bool) ([]byte, bool) {
	say := func(why string) string {
		if coded {
			return errBody(why)
		}
		return `{"error":` + quoteJSONString(why) + `}`
	}
	if r.ContentLength < 0 {
		writeJSON(w, 400, say("content-length required"))
		return nil, false
	}
	if r.ContentLength > int64(max) {
		writeJSON(w, 413, say("body too large"))
		return nil, false
	}
	body, err := io.ReadAll(io.LimitReader(r.Body, int64(max)+1))
	if err != nil || len(body) > max {
		writeJSON(w, 400, say("body read failed"))
		return nil, false
	}
	return body, true
}

// errCodes are the words codes the firmware sends beside these sentences (orb.err.<code> in
// main/net/words.en.json, which the orb's pages draw): the double's coded refusals carry the
// same code, so a body here is the device's byte for byte.
var errCodes = map[string]string{
	"content-length required":   "content_length_required",
	"body too large":            "body_too_large",
	"body read failed":          "body_read_failed",
	"scan timed out":            "scan_timed_out",
	"scan failed":               "scan_failed",
	"ssid required or too long": "ssid_required",
	"password rejected":         "pass_rejected",
	"the orb is already trying a network; wait for its answer": "wifi_trying",
	"tz rejected":                          "tz_rejected",
	"name rejected":                        "name_rejected",
	"no lease — the AP is the only way in": "no_lease",
}

// errBody is {"error":why,"code":its code}, or {"error":why} for a sentence (a test's own
// JoinFailure) the firmware never codes.
func errBody(why string) string {
	if c, ok := errCodes[why]; ok {
		return `{"error":` + quoteJSONString(why) + `,"code":"` + c + `"}`
	}
	return `{"error":` + quoteJSONString(why) + `}`
}

func dereq(s *string) string {
	if s == nil {
		return ""
	}
	return *s
}

func quoteJSONString(s string) string {
	b, err := json.Marshal(s)
	if err != nil {
		return `""`
	}
	return string(b)
}

// soundCfg mirrors orb_sound_cfg_t and its defaults (main/audio/orb_sound.c s_cfg).
type soundCfg struct {
	Volume    int  `json:"volume"`
	Tick      bool `json:"tick"`
	Chimes    bool `json:"chimes"`
	Strikes   bool `json:"strikes"`
	Jumps     bool `json:"jumps"`
	QuietFrom int  `json:"quiet_from"`
	QuietTo   int  `json:"quiet_to"`
	// the half hour of each end, 0 or 30 (orb_sound_cfg_t quiet_from_m, quiet_to_m)
	QuietFromM int `json:"quiet_from_m"`
	QuietToM   int `json:"quiet_to_m"`
	OffsetMs   int `json:"offset_ms"`
	Pattern    int `json:"pattern"`
}

func (o *Orb) soundLocked() *soundCfg {
	if o.sound == nil {
		o.sound = &soundCfg{Volume: 60, Tick: true, Chimes: true, Strikes: true, Jumps: true,
			QuietFrom: 22, QuietTo: 7, OffsetMs: 90, Pattern: -1}
	}
	return o.sound
}

func soundReply(c soundCfg) string {
	b, _ := json.Marshal(struct {
		Ready bool `json:"ready"`
		soundCfg
		Stats map[string]any `json:"stats"`
	}{true, c, map[string]any{"blocks": 0, "sent": 0, "voices": 0, "started": 0,
		"nudges": 0, "snaps": 0, "loop_err": 0, "pa": false, "running": false}})
	return string(b)
}

// serveSound mirrors h_sound_get (orb_net.c): the settings and the engine's counters.
func (o *Orb) serveSound(w http.ResponseWriter) {
	o.mu.Lock()
	c := *o.soundLocked()
	o.mu.Unlock()
	writeJSON(w, 200, soundReply(c))
}

// serveSoundPost mirrors h_sound_post: any subset of the keys, each range-checked by
// orb_sound_cfg_set's rules, and a body naming none of them refused.
func (o *Orb) serveSoundPost(w http.ResponseWriter, r *http.Request) {
	body, ok := readBoundedBody(w, r, 256)
	if !ok {
		return
	}
	var m map[string]json.RawMessage
	if json.Unmarshal(body, &m) != nil {
		writeJSON(w, 400, `{"error":"no sound setting in body"}`)
		return
	}
	o.mu.Lock()
	c := *o.soundLocked()
	named := 0
	num := func(k string, dst *int) {
		if v, ok := m[k]; ok {
			var n int
			if json.Unmarshal(v, &n) == nil {
				*dst = n
			} else if string(v) == "true" {
				*dst = 1
			} else {
				*dst = 0
			}
			named++
		}
	}
	flag := func(k string, dst *bool) {
		var n int
		before := named
		num(k, &n)
		if named > before {
			*dst = n != 0
		}
	}
	num("volume", &c.Volume)
	flag("tick", &c.Tick)
	flag("chimes", &c.Chimes)
	flag("strikes", &c.Strikes)
	flag("jumps", &c.Jumps)
	if _, ok := m["quiet_from"]; ok {
		c.QuietFromM = 0 // an end named in hours alone is on the hour
	}
	if _, ok := m["quiet_to"]; ok {
		c.QuietToM = 0
	}
	num("quiet_from", &c.QuietFrom)
	num("quiet_to", &c.QuietTo)
	num("quiet_from_m", &c.QuietFromM)
	num("quiet_to_m", &c.QuietToM)
	num("offset_ms", &c.OffsetMs)
	num("pattern", &c.Pattern)
	why := ""
	switch {
	case named == 0:
		why = "no sound setting in body"
	case c.Volume < 0 || c.Volume > 100:
		why = "volume runs 0..100"
	case c.QuietFrom < -1 || c.QuietFrom > 23 || c.QuietTo < -1 || c.QuietTo > 23:
		why = "quiet hours are an hour 0..23, or -1 for none"
	case (c.QuietFrom < 0) != (c.QuietTo < 0):
		why = "quiet hours need both ends, or neither"
	case (c.QuietFromM != 0 && c.QuietFromM != 30) || (c.QuietToM != 0 && c.QuietToM != 30):
		why = "quiet hours start and end on the hour or the half hour"
	case c.OffsetMs < 0 || c.OffsetMs > 500:
		why = "offset runs 0..500 ms"
	case c.Pattern < -1 || c.Pattern > 4:
		why = "pattern is -1 (the theme's) or 0..4"
	}
	if why != "" {
		o.mu.Unlock()
		writeJSON(w, 400, fmt.Sprintf(`{"error":%q}`, why))
		return
	}
	*o.sound = c
	o.mu.Unlock()
	writeJSON(w, 200, soundReply(c))
}

// serveSoundTest mirrors h_sound_test: ding, tick or loop, anything else refused.
func (o *Orb) serveSoundTest(w http.ResponseWriter, r *http.Request) {
	body, ok := readBoundedBody(w, r, 256)
	if !ok {
		return
	}
	var req struct {
		Sound string `json:"sound"`
	}
	_ = json.Unmarshal(body, &req)
	switch req.Sound {
	case "ding", "tick", "loop":
	case "":
		writeJSON(w, 400, `{"error":"no sound in body"}`)
		return
	default:
		writeJSON(w, 400, `{"error":"unknown bench sound (ding, tick, loop)"}`)
		return
	}
	o.serveSound(w)
}

// --- setup/sdwipe (h_setup_sdwipe + orb_sdw_core's orb_sdw_door, sdw-design §4) ---------------

// sdwConfirm is the door's body word, ORB_SDW_CONFIRM.
var sdwConfirm = regexp.MustCompile(`"confirm"\s*:\s*"ERASE"`)

// serveSetupSdwipe is the setup page's "Erase SD card" ask, in the firmware's order: outside a
// setup boot 409 not_setup whoever signed, a non-JSON body 415, no {"confirm":"ERASE"} 400, a
// second ask while the card is up 409 busy, and otherwise 200 waiting — a card, never an erase.
func (o *Orb) serveSetupSdwipe(w http.ResponseWriter, r *http.Request) {
	body, ok := readBoundedBody(w, r, ConfigBodyMax)
	if !ok {
		return
	}
	if !o.setupBoot() {
		writeJSON(w, 409, `{"error":"not_setup"}`)
		return
	}
	if ct := r.Header.Get("Content-Type"); !strings.HasPrefix(ct, "application/json") {
		writeJSON(w, 415, `{"error":"json_only"}`)
		return
	}
	if !sdwConfirm.Match(body) {
		writeJSON(w, 400, `{"error":"confirm"}`)
		return
	}
	o.mu.Lock()
	defer o.mu.Unlock()
	if o.sdwCard == "waiting" {
		writeJSON(w, 409, `{"error":"busy"}`)
		return
	}
	o.sdwCard = "waiting"
	writeJSON(w, 200, `{"state":"waiting"}`)
}
