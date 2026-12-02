// Package orbfake is a stand-in orb that answers the theme routes exactly as
// main/net/orb_net.c registers them. It is written from the firmware, not from the
// hub's client, and that distinction is the whole point of it: the first version of
// this double was built by reading themes.go, so it answered ?name=, the client kept
// sending ?name=, and the pair agreed with each other while every real orb answered
// 400. A mock that mirrors the code under test proves the code agrees with itself.
//
// So this file quotes orb_net.c's h_sd / h_bundle_install / h_theme_del / h_theme_upload
// and keeps its OWN copy of the 12-hex identity rule (idOK, themeID) rather than
// importing orbnet's. When the two copies drift, the contract test fails, which is the
// only arrangement that can catch client-and-double agreeing on the wrong thing.
package orbfake

import (
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"hash/crc32"
	"io"
	"log"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"time"
)

// Theme is one card row, holding the fields h_sd actually formats: the owner's name,
// the id derived from it, and the two load-state bits a page needs.
type Theme struct {
	Name string
	// App is the owning app slug — the stem's first token. Per-app theming
	// files every card row under "<app>-<token>-<hex>"; a seeded row that names no
	// app is the clock's, which is what every orb's card carried before themes had
	// owners.
	App     string
	ID      string
	Why     string
	Bytes   int
	Serial  int
	OK      bool
	Active  bool
	Changed bool
	// Stored mirrors h_sd's row witness under Migration 1's single slot: a copy of
	// this file sits in the flash slot the dial draws. serveBundle lands it on
	// acknowledge — the double has no worker for the copy to lag behind — and an
	// active row is stored by definition, since active means the slot is drawn.
	Stored bool
	// Preview is the whole answer GET /api/v1/sd/preview sends at 200: the 4-byte
	// LE extent header plus the RGB565 plane, exactly as h_sd_preview streams it.
	// Empty means the theme carries no preview row, and servePreview answers the
	// design's quiet 404 for it.
	Preview []byte
	// Design is the app design the theme's file carries after its banks (D43 P7):
	// h_sd reports its size and GET /api/v1/sd/design streams it with its size and CRC
	// headers. Empty means the theme carries none (404, the device's sentence).
	Design []byte
	// sha is the SHA-256 of the bytes the theme door last filed under this id, or zero
	// for a seeded row no upload ever sent. The upload door's byte-identical rule (bench
	// F3, which the firmware's theme door follows too) compares it: the double cannot read
	// a card, so it keeps the digest of what it would hold.
	sha [32]byte
}

// Orb is the fake. The zero value is not useful; build one with New.
type Orb struct {
	mu       sync.Mutex
	sound    *soundCfg // D39's settings, nil until first read (the device's defaults)
	mapTiles string    // the maps' tile source (plan §67.11); "" = the default
	themes   []*Theme
	active   string

	// SDWait and PreviewWait hold the card walk and one plane open in the
	// handler — the device's own cold arithmetic on a big card — so a hub test
	// can catch a dial genuinely IN FLIGHT and prove a socket close ends it
	// early. The waits return on the request context's death, which is what
	// makes the interrupt observable rather than merely fast.
	SDWait      time.Duration
	PreviewWait time.Duration
	// PreviewGate, when set, holds every plane answer until the test closes it: a test
	// that must order a hub event before the first plane lands says so with a channel,
	// not a sleep a slow runner can outrun.
	PreviewGate chan struct{}

	// The K1 confirm card, ki-2 contract 8: one ask on the glass at a time, mirroring orb_confirm.
	// confirmWait is how long a held ask waits for a hand before the minute is up, and it
	// is a field rather than the firmware's constant because the same 60 s the board gives
	// a person would only slow a test of the timeout down. The two words and the waiter
	// are a mode-agnostic copy of the slot: the enforcing double asks the auth session,
	// and this is what a gate with the auth down leaves on the glass instead — and it is
	// still a slot, which is why a second ask is refused rather than queued.
	confirmWait  time.Duration
	confirmTitle string    // stash: the gate is down, so there is no Session to ask
	confirmBody  string    // ... and this is the body that goes with it
	confirmKnob  chan bool // the waiter the stash holds pend on; nil until a card is up

	// sdwCard is the setup screen's SD card erase card (sdw-design §4.1): "" none, "waiting"
	// once POST /api/v1/setup/sdwipe raised it. The double has no knob, so it only ever waits.
	sdwCard string

	// The staged-commit contract, mirrored field-for-field from main/art/orb_theme.c's
	// s_up/s_stage_tok: a duplicate refusal KEEPS the verified body (the firmware keeps
	// the scratch on the card), issues a one-shot token, and the next empty POST with
	// ?commit=<token> files the keep. stageN counts tokens so a hub test can tell a
	// spent offer from a stale one.
	stageBody []byte
	stageID   string
	stageTok  string
	stageN    uint32
	tryID     string
	tryWhy    string
	// tryStem and tryStemWhy are h_apps_list's install witness — the slug of the
	// install the ladder refused and the sentence it refused with — which is a
	// different fact from the theme try pair above and travels in different keys, so
	// the two are held apart rather than one field answering for two doors.
	tryStem    string
	tryStemWhy string
	stagedID   string
	stagedWhy  string
	calls      []string

	// tryStemCode is the code word beside tryStem/tryStemWhy (F7, i6-1: h_apps_list's
	// try_error), and installRefuse the refusal a test filed with SetInstallRefusal. Both
	// under mu, like the try pair.
	tryStemCode   string
	installRefuse installRefusal

	// Card is the SD card id h_sd reports when mounted.
	Card string
	// Mounted answers "is there a card at all".
	Mounted bool
	// Verbose logs every request it answers, for the live cmd/orbfake run.
	Verbose bool
	// Busy makes the next install or upload answer 409 the way the firmware does when a
	// job is already on the worker. It is a knob rather than a query parameter because
	// the hub's client has no way to send one, and a double you cannot drive into the
	// awkward state from the caller's side is a double that never tests that state.
	Busy bool
	// NoAPFallback stands in for CONFIG_ORB_NET_AP_FALLBACK=n: /api/v1/reprov refuses
	// instead of arming. Same reason as Busy — no caller on the LAN can ask for that
	// build, and "the hub handles a refusal gracefully" is exactly the test a fleet of
	// ordinary orbs would never exercise on its own.
	NoAPFallback bool
	// Owed mirrors the ledger's restart_owed: the stems an install took with ?defer=1,
	// waiting on the one restart that loads them. /api/v1/reboot clears it.
	Owed []string
	// NoDefer stands in for firmware older than deferred installs: the ledger sends no
	// restart_owed key, and the hub must install one app per restart.
	NoDefer bool
	// LiveInstall stands for firmware from step C: the ledger says live_install, every
	// installed row says built, and a NEW app lands with no restart. A knob and not a query
	// parameter for Busy's stated reason — no caller on the LAN can ask a board for that
	// build, and a double you cannot drive into the awkward state never tests it.
	LiveInstall bool
	// BuiltPolls scripts the load still in flight: the next N GET /api/v1/apps reads answer
	// built:false for a row that landed live, decrementing on each, and after them the row
	// reports built:true. Zero is the healthy board.
	BuiltPolls int
	// BuiltForever scripts a load that never finishes, for the timeout's words.
	BuiltForever bool

	// dev is the radio/config/screen state, defaulted on first use by deviceLocked.
	dev *device

	// apps is the P4 card-app store, keyed by slug, with appsOrder holding the
	// registration order so the installed tier's slot field is positional like the
	// device's. New seeds the inside-the-firmware rows into it, so a fresh double already
	// reports a three-row ledger the way a fresh device does.
	apps      map[string]*CardApp
	appsOrder []string
	// loading names the rows whose live load is still in flight, by slug: the rows an
	// install under BuiltPolls left unbuilt, which the countdown settles. Only LiveInstall
	// ever fills it, so a double that is not step C firmware has no pending loads to hide.
	loading map[string]bool

	// JobBusy mirrors orb_jobs_busy: with a card job in flight every door on an installed
	// app answers 409 about the job, ahead of any lookup. Seed it to exercise the ordering.
	JobBusy bool
	// BusyPolls scripts job_busy:true on the next N /api/v1/sd reads whatever JobBusy
	// says, decrementing on each — a copy the device itself still reports live, for
	// the waits that must outlast the hub's idle budget (§32.5). BusyForever answers
	// busy on every read: the hub's busy-ceiling test.
	BusyPolls   int
	BusyForever bool
	// TearStore scripts the failure orb-B ate on 2026-10-22: the store copy that lands
	// pixels and never its header. The next bundle or upload leaves the staged witness
	// where it would have landed the store, so the hub's wait loop meets the torn verdict
	// through the door that armed it, which is exactly the response theme.go's
	// waitForStore has to read correctly. SetStaged records the same witness by hand
	// for tests that never arm a store to get it.
	TearStore bool

	// UninstallSticks makes the uninstall door answer the case where the slot erased but
	// the registry kept the row.
	UninstallSticks bool

	// fm is v1.1.18's file-manager volume (see fm.go), seeded empty so a test
	// counts exactly what it created.
	fm *fakeFS

	// k2 is the enforcing mode's whole state (see auth.go) and nil while the gate is down, which
	// is the default: the hub's suite drives the pre-K2 surface and must not have to sign for it.
	// autoPress and k2file are the two -paired flags remembered before Enforce turns the mode on.
	k2        *k2
	autoPress bool
	k2file    string
	// k2listen and k2port are -addr, the listener the §8 host step counts as one of the
	// device's own names, remembered before Enforce the same way.
	k2listen string
	k2port   int
}

// New returns a fake orb seeded with the given themes, ids recomputed from each name
// so a caller cannot seed a row whose id disagrees with its name.
func New(themes ...Theme) *Orb {
	o := &Orb{Card: "SDSC-8G", Mounted: true, confirmWait: confirmWaitDefault,
		apps: map[string]*CardApp{}, fm: newFakeFS()}
	// Seed the inside-the-firmware rows first, in device order. h_status walks the registry
	// from row zero, so a double that omits them answers a status request with "apps":[]
	// where every real orb names clock, color_picker and menu — and the hub's Manage card
	// cannot tell "no apps installed" from "the device reported nothing". Under D36 the
	// set is the shell menu alone; the seed supplies the two card apps.
	for _, slug := range builtInSlugs {
		o.apps[slug] = &CardApp{Stem: slug, Slug: slug, Title: slug,
			Installed: true, Builtin: true}
		o.appsOrder = append(o.appsOrder, slug)
	}
	for i := range themes {

		t := themes[i]
		if t.App == "" {
			t.App = "clock"
		}
		t.ID = themeID(t.App, t.Name)
		if t.Active {
			// The single slot being drawn IS stored: h_sd marks such a row
			// stored true, and source answers "slot".
			t.Stored = true
			o.active = t.Name
		}
		o.themes = append(o.themes, &t)
	}
	return o
}

// Calls returns the request line of everything dialed so far, for a test to assert on.
func (o *Orb) Calls() []string {
	o.mu.Lock()
	defer o.mu.Unlock()
	out := make([]string, len(o.calls))
	copy(out, o.calls)
	return out
}

// SetTry records the last refused install, the way the firmware does, so the card can
// be pointed at it by id.
func (o *Orb) SetTry(id, why string) { o.mu.Lock(); o.tryID, o.tryWhy = id, why; o.mu.Unlock() }

// SetStaged records the torn-store witness — a store armed whose header never landed —
// the way the firmware does, so the card can be pointed at it by id. One re-store
// clears it, exactly as the device's does.
func (o *Orb) SetStaged(id, why string) {
	o.mu.Lock()
	o.stagedID, o.stagedWhy = id, why
	o.mu.Unlock()
}

// SetPreview files a preview plane on a seeded row by id — the whole body
// servePreview streams, extent header included — which is how a test gives one
// theme an ID photo and leaves its neighbour carrying none.
func (o *Orb) SetPreview(id string, plane []byte) {
	o.mu.Lock()
	defer o.mu.Unlock()
	for _, t := range o.themes {
		if t.ID == id {
			t.Preview = plane
			return
		}
	}
}

// SetDesign gives a card theme the app design its file carries (D43 P7).
func (o *Orb) SetDesign(id string, d []byte) {
	o.mu.Lock()
	defer o.mu.Unlock()
	for _, t := range o.themes {
		if t.ID == id {
			t.Design = d
			return
		}
	}
}

// Themes snapshots the card.
func (o *Orb) Themes() []Theme {
	o.mu.Lock()
	defer o.mu.Unlock()
	out := make([]Theme, 0, len(o.themes))
	for _, t := range o.themes {
		out = append(out, *t)
	}
	return out
}

func (o *Orb) record(r *http.Request) {
	o.mu.Lock()
	line := r.Method + " " + r.URL.Path
	if r.URL.RawQuery != "" {
		line += "?" + r.URL.RawQuery
	}
	o.calls = append(o.calls, line)
	if len(o.calls) > 200 {
		o.calls = o.calls[len(o.calls)-200:]
	}
	if o.Verbose {
		log.Printf("orbfake: %s", line)
	}
	o.mu.Unlock()
}

func writeJSON(w http.ResponseWriter, code int, body string) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(code)
	_, _ = io.WriteString(w, body)
}

// ServeHTTP routes exactly the URIs orb_net.c's uri table registers for the theme
// surface, with the same methods. An unknown route is a 404 in the firmware's shape.
func (o *Orb) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	o.record(r)
	// K2's gate, in front of every route below it and off by default (auth.go). It answers the
	// refusals, the pairing handshake, the list and the two control doors itself; a device route it
	// let through falls on down the switch with its body put back for the handler to read.
	if o.enforcing() {
		if o.serveGate(w, r) {
			return
		}
	}
	switch {
	case r.URL.Path == "/api/v1/status" && r.Method == http.MethodGet:
		o.serveStatus(w, r)
	case r.URL.Path == "/api/v1/wifi/scan" && r.Method == http.MethodGet:
		o.serveWifiScan(w, r)
	case r.URL.Path == "/api/v1/wifi/join" && r.Method == http.MethodPost:
		o.serveWifiJoin(w, r)
	case r.URL.Path == "/api/v1/wifi/try" && r.Method == http.MethodGet:
		o.serveWifiTry(w, r)
	case r.URL.Path == "/api/v1/wifi/ap" && r.Method == http.MethodPost:
		o.serveWifiAP(w, r)
	case r.URL.Path == "/api/v1/setup/sdwipe" && r.Method == http.MethodPost:
		o.serveSetupSdwipe(w, r)
	case r.URL.Path == "/api/v1/wifi/mode" && r.Method == http.MethodPost:
		o.serveWifiMode(w, r)
	case r.URL.Path == "/api/v1/config" && r.Method == http.MethodGet:
		o.serveConfigGet(w)
	case r.URL.Path == "/api/v1/config" && r.Method == http.MethodPost:
		o.serveConfigPost(w, r)
	case r.URL.Path == "/api/v1/home" && r.Method == http.MethodGet:
		o.serveHomeGet(w, r)
	case r.URL.Path == "/api/v1/home" && r.Method == http.MethodPost:
		o.serveHomePost(w, r)
	case r.URL.Path == "/api/v1/places" && r.Method == http.MethodGet:
		o.servePlacesGet(w)
	case r.URL.Path == "/api/v1/places" && r.Method == http.MethodPost:
		o.servePlacesPost(w, r)
	case r.URL.Path == "/api/v1/places/maps" && r.Method == http.MethodPost:
		o.servePlacesMaps(w)
	case r.URL.Path == "/api/v1/maps/source" && r.Method == http.MethodGet:
		o.serveMapsSource(w)
	case r.URL.Path == "/api/v1/maps/source" && r.Method == http.MethodPost:
		o.serveMapsSourcePost(w, r)
	case r.URL.Path == "/api/v1/name" && r.Method == http.MethodPost:
		o.serveNamePost(w, r)
	case r.URL.Path == "/api/v1/sound" && r.Method == http.MethodGet:
		o.serveSound(w)
	case r.URL.Path == "/api/v1/sound" && r.Method == http.MethodPost:
		o.serveSoundPost(w, r)
	case r.URL.Path == "/api/v1/sound/test" && r.Method == http.MethodPost:
		o.serveSoundTest(w, r)
	case r.URL.Path == "/api/v1/units" && r.Method == http.MethodGet:
		o.serveUnits(w)
	case r.URL.Path == "/api/v1/units" && r.Method == http.MethodPost:
		o.serveUnitsPost(w, r)
	case r.URL.Path == "/api/v1/display" && r.Method == http.MethodGet:
		o.serveDisplay(w)
	case r.URL.Path == "/api/v1/display" && r.Method == http.MethodPost:
		o.serveDisplayPost(w, r)
	case r.URL.Path == "/api/v1/reboot" && r.Method == http.MethodPost:
		o.serveReboot(w)
	case r.URL.Path == "/api/v1/studio/check" && r.Method == http.MethodPost:
		o.serveStudioCheck(w)
	case r.URL.Path == "/api/v1/studio" && r.Method == http.MethodGet:
		o.serveStudio(w)
	case r.URL.Path == "/api/v1/studio" && r.Method == http.MethodPost:
		o.serveStudioPost(w, r)
	case r.URL.Path == "/api/v1/ota" && r.Method == http.MethodPost:
		o.serveOTA(w, r)
	case r.URL.Path == "/api/v1/reprov" && r.Method == http.MethodPost:
		o.serveReprov(w)
	// K2's paired list and control doors, and only with the gate down: enforcing, serveGate has
	// answered all four routes above and never falls through for them. This (non-enforcing) double
	// has no paired callers, so it answers what an orb says to an unsigned caller.
	case (r.URL.Path == "/api/v1/paired" && r.Method == http.MethodGet) ||
		(r.Method == http.MethodPost && (r.URL.Path == "/api/v1/paired/remove" ||
			r.URL.Path == "/api/v1/control/show" || r.URL.Path == "/api/v1/control/knob")):
		writeJSON(w, http.StatusUnauthorized, `{"error":"pair with this orb first","code":"unpaired"}`)
	// K2b's three RESET routes answer through the gate's Session when it stands (serveGate →
	// orbauth's reset handler); with the gate down this is the older orb's one factory door, and
	// /factory/wait and /factory/cancel have no case at all — 404, no such door here.
	case r.URL.Path == "/api/v1/factory" && r.Method == http.MethodPost:
		o.serveFactory(w, r)
	case r.URL.Path == "/api/v1/sd/ls" && r.Method == http.MethodGet:
		o.serveFmList(w, r)
	case r.URL.Path == "/api/v1/sd/mkdir" && r.Method == http.MethodPost:
		o.serveFmMkdir(w, r)
	case r.URL.Path == "/api/v1/sd/write" && r.Method == http.MethodPost:
		o.serveFmWrite(w, r)
	case r.URL.Path == "/api/v1/sd/rm" && r.Method == http.MethodPost:
		o.serveFmRm(w, r)
	case r.URL.Path == "/api/v1/images/delete" && r.Method == http.MethodPost:
		o.serveImagesDelete(w, r)
	case r.URL.Path == "/api/v1/screen" && r.Method == http.MethodGet:
		o.serveScreen(w, r)
	case r.URL.Path == "/api/v1/fb" && r.Method == http.MethodGet:
		o.serveFb(w, r)
	case r.URL.Path == "/api/v1/log" && r.Method == http.MethodGet:
		// h_log's shape: the retained tail as plain text, newest last.
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		writeJSON(w, 200, "I (42110) theme: listing /sd/themes\nI (42115) sd: card SDSC-8G mounted\n")
	case r.URL.Path == "/api/v1/sd" && r.Method == http.MethodGet:
		o.serveSD(w, r)
	case r.URL.Path == "/api/v1/sd/delete" && r.Method == http.MethodPost:
		o.serveDelete(w, r)
	case r.URL.Path == "/api/v1/sd/preview" && r.Method == http.MethodGet:
		o.servePreview(w, r)
	case r.URL.Path == "/api/v1/sd/design" && r.Method == http.MethodGet:
		o.serveDesign(w, r)
	case r.URL.Path == "/api/v1/sd/theme" && r.Method == http.MethodPost:
		o.serveUpload(w, r)
	case r.URL.Path == "/api/v1/sd/bundle" && r.Method == http.MethodPost:
		o.serveBundle(w, r)
	case r.URL.Path == "/api/v1/sd/rescan" && r.Method == http.MethodPost:
		writeJSON(w, 200, fmt.Sprintf(`{"mounted":true,"card":%q}`, o.Card))
	case r.URL.Path == "/api/v1/theme_cache" && r.Method == http.MethodGet:
		// theme-cache-plan §2.1: a pool holding nothing, nothing chosen, no fill running
		writeJSON(w, 200, `{"choices":[],"order":[],"pool":[],"capacity":8380416}`)
	// The P4 card-app verbs. Registered here in the same order orb_net.c's uri table
	// lists them, so a route the firmware grows and this switch does not fails the
	// contract test rather than quietly answering 404 like a made-up path.
	case r.URL.Path == "/api/v1/apps" && r.Method == http.MethodGet:
		o.serveApps(w)
	// D37: the editor region, streamed off the card. Registered in the same order
	// orb_net.c's uri table lists it, so a route the firmware grows and this switch
	// does not fails the contract test rather than quietly answering 404.
	case r.URL.Path == "/api/v1/apps/editor" && r.Method == http.MethodGet:
		o.serveAppEditor(w, r)
	case r.URL.Path == "/api/v1/apps/install" && r.Method == http.MethodPost:
		o.serveAppInstall(w, r)
	case r.URL.Path == "/api/v1/apps/face" && r.Method == http.MethodPost:
		o.serveAppFace(w, r)
	case r.URL.Path == "/api/v1/apps/uninstall" && r.Method == http.MethodPost:
		o.serveAppUninstall(w, r)
	// 7c9ff63's recovery doors, mirrored gate-for-gate.
	case r.URL.Path == "/api/v1/apps/clear" && r.Method == http.MethodPost:
		o.serveAppClear(w, r)
	case r.URL.Path == "/api/v1/apps/perms" && r.Method == http.MethodGet:
		o.serveAppPerms(w, r)
	case r.URL.Path == "/api/v1/apps/perms" && r.Method == http.MethodPost:
		o.serveAppPermsPost(w, r)
	case r.URL.Path == "/api/v1/carousel" && r.Method == http.MethodGet:
		writeJSON(w, 200, o.carouselJSON())
	case r.URL.Path == "/api/v1/carousel" && r.Method == http.MethodPost:
		o.serveCarouselPost(w, r)
	case r.URL.Path == "/api/v1/apps/settings" && r.Method == http.MethodGet:
		o.serveAppSettings(w, r)
	case r.URL.Path == "/api/v1/apps/cfg" && r.Method == http.MethodGet:
		o.serveAppCfgGet(w, r)
	case r.URL.Path == "/api/v1/apps/cfg" && r.Method == http.MethodPost:
		o.serveAppCfg(w, r)
	case r.URL.Path == "/api/v1/sd/app" && r.Method == http.MethodPost:
		o.serveAppUpload(w, r)
	default:
		writeJSON(w, 404, `{"error":"no such route on this orb"}`)
	}
}

// serveSD formats h_sd's reply: the row shape is name, id, why, bytes, serial, ok,
// active, changed, stored — there is no title field, and the try and staged witnesses
// key on _id. Migration 1 retired the live word and the damage pair with the A/B slot.
func (o *Orb) serveSD(w http.ResponseWriter, r *http.Request) {
	if d := o.SDWait; d > 0 {
		select {
		case <-time.After(d):
		case <-r.Context().Done():
			return // the client hung up: the walk it was waiting on is nobody's answer now
		}
	}
	o.mu.Lock()
	defer o.mu.Unlock()
	busy := o.JobBusy || o.BusyForever || o.BusyPolls > 0
	if o.BusyPolls > 0 {
		o.BusyPolls--
	}
	var b strings.Builder
	fmt.Fprintf(&b, `{"mounted":%t,"card":%q,"uploading":false,"job_busy":%t,"total_mb":7581,"free_mb":7100,`+
		`"source":%q,"active":%q,"card_count":%d,"try_id":%q,"try_why":%q,`+
		`"staged_id":%q,"staged_why":%q,"themes":[`,
		o.Mounted, o.MountedCard(), busy, o.sourceLocked(), o.active, len(o.themes),
		o.tryID, o.tryWhy, o.stagedID, o.stagedWhy)
	for i, t := range o.themes {
		if i > 0 {
			b.WriteByte(',')
		}
		fmt.Fprintf(&b, `{"name":%q,"id":%q,"app":%q,"why":%q,"bytes":%d,"serial":%d,"design":%d,"ok":%t,"active":%t,"changed":%t,"stored":%t}`,
			t.Name, t.ID, t.App, t.Why, t.Bytes, t.Serial, len(t.Design), t.OK, t.Active, t.Changed, t.Stored)
	}
	b.WriteString("]}")
	writeJSON(w, 200, b.String())
}

func (o *Orb) MountedCard() string {
	if !o.Mounted {
		return ""
	}
	return o.Card
}

// sourceLocked answers h_sd's "source" the firmware's way: orb_theme_source() says
// "slot" when the single slot is drawn and "none" when the base face is.
func (o *Orb) sourceLocked() string {
	if o.active != "" {
		return "slot"
	}
	return "none"
}

// serveFb is h_fb: the one-shot frame capture over the PSRAM mirror. It reads pixels and
// changes nothing, so the double answers a small placeholder body rather than 652 KB of
// BMP — enough for the contract test to see the route is fakeable (not a 404) without
// shipping a whole frame. The real device gates it exactly like /api/v1/screen.
func (o *Orb) serveFb(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "image/bmp")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(200)
	_, _ = io.WriteString(w, "BM")
}

// serveBundle is h_bundle_install (P6.4), now the only theme write door: ?id= must pass
// orb_theme_id_ok or the answer is the firmware's 400, a second job while one runs is a
// 409, and the ack carries reboot:none — the store is the one press that changes the theme,
// and chooses it without a reboot (owner, 2026-11-09). The double
// lands the outcome on acknowledge, the way it landed the slot witness before: no worker,
// and a hub that must poll for a witness its fake never gives would leave the
// store-then-watch flow the page implements entirely untested. A landing also clears the
// torn-store witness, as the device's does.
func (o *Orb) serveBundle(w http.ResponseWriter, r *http.Request) {
	id := r.URL.Query().Get("id")
	if !idOK(id) {
		writeJSON(w, 400, `{"error":"id is missing or not a theme id"}`)
		return
	}
	if o.takeBusy() {
		writeJSON(w, 409, `{"error":"a theme job is already running"}`)
		return
	}
	t := o.find(id)
	if t == nil {
		writeJSON(w, 404, `{"error":"no such theme on the card"}`)
		return
	}
	if !t.OK {
		writeJSON(w, 422, fmt.Sprintf(`{"error":"job refused: %s"}`, jsonSafe(t.Why)))
		return
	}
	o.mu.Lock()
	if o.TearStore {
		o.stagedID, o.stagedWhy = id, "the copy reached the slot but its header did not"
	} else {
		for _, x := range o.themes {
			x.Active = false
		}
		t.Stored = true
		t.Active = true
		o.active = t.Name
		o.stagedID, o.stagedWhy = "", ""
	}
	o.mu.Unlock()
	writeJSON(w, 200, fmt.Sprintf(`{"state":"storing","id":%q,"reboot":"none"}`, id))
}

// serveDelete is h_theme_del: same id gate, same 404 wording.
func (o *Orb) serveDelete(w http.ResponseWriter, r *http.Request) {
	id := r.URL.Query().Get("id")
	if !idOK(id) {
		writeJSON(w, 400, `{"error":"id is missing or not a theme id"}`)
		return
	}
	o.mu.Lock()
	defer o.mu.Unlock()
	for i, t := range o.themes {
		if t.ID == id {
			o.themes = append(o.themes[:i], o.themes[i+1:]...)
			writeJSON(w, 200, fmt.Sprintf(`{"state":"deleted","id":%q}`, id))
			return
		}
	}
	writeJSON(w, 404, `{"error":"no such theme on the card"}`)
}

// servePreview mirrors h_sd_preview's doors in order: the id grammar, then the
// design's quiet 404 for a theme that carries no plane, then the plane itself as
// [u16 w][u16 h][RGB565 LE] bytes. A made-up id answers 400 like the firmware's,
// never the double's generic 404 — the route-exists pin in device_contract_test
// reads that difference.
// serveDesign is h_sd_design's double (D43 P7): the theme's design with its size and CRC
// ahead of the bytes, or the device's 404 sentence when the theme carries none.
func (o *Orb) serveDesign(w http.ResponseWriter, r *http.Request) {
	id := r.URL.Query().Get("id")
	if !idOK(id) {
		writeJSON(w, 400, `{"error":"id is missing or not a theme id"}`)
		return
	}
	o.mu.Lock()
	var d []byte
	found := false
	for _, t := range o.themes {
		if t.ID == id {
			found, d = true, t.Design
			break
		}
	}
	o.mu.Unlock()
	if !found {
		writeJSON(w, 404, `{"error":"no theme on the card answers that id"}`)
		return
	}
	if len(d) == 0 {
		writeJSON(w, 404, `{"error":"this theme carries no design, so it cannot be reopened"}`)
		return
	}
	w.Header().Set("Content-Type", "application/octet-stream")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Design-Size", strconv.Itoa(len(d)))
	w.Header().Set("X-Design-Crc", fmt.Sprintf("%08x", crc32.ChecksumIEEE(d)))
	w.WriteHeader(200)
	_, _ = w.Write(d)
}

func (o *Orb) servePreview(w http.ResponseWriter, r *http.Request) {
	if g := o.PreviewGate; g != nil {
		select {
		case <-g:
		case <-r.Context().Done():
			return
		}
	}
	if d := o.PreviewWait; d > 0 {
		select {
		case <-time.After(d):
		case <-r.Context().Done():
			return // see serveSD: an interrupted cold walk is abandoned, not answered
		}
	}
	id := r.URL.Query().Get("id")
	if !idOK(id) {
		writeJSON(w, 400, `{"error":"id is missing or not a theme id"}`)
		return
	}
	o.mu.Lock()
	var plane []byte
	found := false
	for _, t := range o.themes {
		if t.ID == id {
			found = true
			plane = t.Preview
			break
		}
	}
	o.mu.Unlock()
	if !found || len(plane) == 0 {
		writeJSON(w, 404, `{"error":"this theme carries no preview"}`)
		return
	}
	w.Header().Set("Content-Type", "application/octet-stream")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(200)
	_, _ = w.Write(plane)
}

// serveUpload is h_theme_upload: the body is the container, the destination comes from
// the name INSIDE it, and the only client argument is ?overwrite=1 — plus, since the
// staged-commit contract, the empty ?commit=<token> POST that answers a refusal.
func (o *Orb) serveUpload(w http.ResponseWriter, r *http.Request) {
	// The commit branch stands before the Content-Length rule exactly as the firmware's
	// does: the confirmed replace carries NO body by design, and the rule that refuses
	// an empty upload must not swallow the one request that is empty on purpose.
	if tok := r.URL.Query().Get("commit"); tok != "" {
		o.serveCommit(w, tok)
		return
	}
	if r.ContentLength <= 0 {
		writeJSON(w, 411, `{"error":"Content-Length required"}`)
		return
	}
	if o.takeBusy() {
		writeJSON(w, 409, `{"error":"an upload is already in progress"}`)
		return
	}
	body, err := io.ReadAll(r.Body)
	if err != nil {
		writeJSON(w, 400, `{"error":"read failed"}`)
		return
	}
	if len(body) > MaxUpload {
		writeJSON(w, 413, fmt.Sprintf(`{"error":"too large","max":%d}`, MaxUpload))
		return
	}
	name, ferr := containerName(body)
	if ferr != "" {
		writeJSON(w, 422, fmt.Sprintf(`{"error":"rejected","detail":%q}`, ferr))
		return
	}
	// The door's one rule, in the door's words (orb_theme.c's one_section_why): a
	// FORMAT 3 file themes exactly one app, and a container naming two is a file no
	// card stem could ever answer to. The device checks it after its parse passes;
	// so does this double, between the name and the filing. The fallback below
	// stays for the minimal header a test seeds without an index.
	if len(body) >= fHdrBytes {
		if n := binary.LittleEndian.Uint32(body[9*4:]); n != 1 {
			writeJSON(w, 422, fmt.Sprintf(`{"error":"rejected","detail":"orbfake: a theme file carries exactly one section — this one carries %d"}`, n))
			return
		}
	}
	// The double keeps the firmware's filing rule, not the client's: a FORMAT 3
	// container themes exactly one app, so its upload files under that app's slug.
	// containerSlug reads the pair the device reads; "clock" is the fallback only
	// for the minimal header a test seeds without an index.
	id := themeID(containerSlug(body, "clock"), name)
	overwrite := r.URL.Query().Get("overwrite") == "1"
	// ?keep=1 (OS v1.6.4) files the copy and stores it only when the upload's app already
	// wears that id; the answer is then "filed", with the face untouched. A double that
	// stored-and-chose on every upload would let a hub pass a test for a device behaviour it
	// never implemented, which is the reason this branch exists.
	keep := r.URL.Query().Get("keep") == "1"
	// The firmware's byte-identical rule (orb_theme_upload_end, bench F3's rule on the
	// theme door): a file already filed under this id is "unchanged" only when its bytes
	// match to the bit, never because its name merely hashes to the same id. A seeded row
	// carries no digest and is never identical.
	sum := sha256.Sum256(body)
	o.mu.Lock()
	defer o.mu.Unlock()
	for _, t := range o.themes {
		if t.ID == id && t.sha != ([32]byte{}) && t.sha == sum {
			// ORB_THEME_UPLOAD_KEPT: nothing is written (bytes and serial stay), the
			// scratch is dropped, and h_theme_upload queues the same store a fresh
			// filing queues — so the reply is the ESP_OK one plus "unchanged":true.
			o.stageBody, o.stageID, o.stageTok = nil, "", ""
			state := o.fileUpload(t, id, keep)
			writeJSON(w, 200, fmt.Sprintf(`{"state":%q,"id":%q,"bytes":%d,"reboot":"none","unchanged":true}`, state, id, len(body)))
			return
		}
	}
	for _, t := range o.themes {
		if t.ID == id && !overwrite {
			// The staged-commit mirror: the refusal KEEPS the verified body the way
			// upload_end keeps the scratch, mints the one-shot token the firmware
			// mints, and hands it back in the same field name. A duplicate with
			// nobody watching costs the double nothing; a hub that knows the token
			// can commit with an empty POST, and a hub test can demand that road.
			o.stageBody, o.stageID, o.stageTok = body, id, fmt.Sprintf("%016x", o.stageN+uint32(len(body))*0x9E3779B9+0x5bf03635)
			o.stageN++
			writeJSON(w, 409, fmt.Sprintf(`{"error":"a different theme with that name is already on the card","overwrite":false,"commit":%q}`, o.stageTok))
			return
		}
	}
	file := func(t *Theme) string { return o.fileUpload(t, id, keep) }
	for _, t := range o.themes {
		if t.ID == id {
			t.Bytes = len(body)
			t.Serial++
			t.OK, t.Why = true, ""
			t.sha = sum
			writeJSON(w, 200, fmt.Sprintf(`{"state":%q,"id":%q,"bytes":%d,"reboot":"none"}`, file(t), id, len(body)))
			return
		}
	}
	fresh := &Theme{Name: name, App: containerSlug(body, "clock"), ID: id, Bytes: len(body), Serial: 1,
		OK: true, Stored: !o.TearStore && !keep, Active: !o.TearStore && !keep, sha: sum}
	o.themes = append(o.themes, fresh)
	state := file(fresh)
	if state == "stored" && !o.TearStore {
		// A fresh filing stores in the same request (upload queues the store and
		// the double lands it here), so the slot’s name witness moves with it,
		// exactly as h_sd would read active off the slot header after the reboot.
		o.active = name
	}
	writeJSON(w, 200, fmt.Sprintf(`{"state":%q,"id":%q,"bytes":%d,"reboot":"none"}`, state, id, len(body)))
}

// fileUpload answers what a verified upload does to its row, under o.mu.
//
// h_theme_upload does not merely file the bytes: after a verified upload it
// queues orb_theme_post_bundle(id) and answers reboot:none. The double
// lands that queued store synchronously — the same concession serveBundle
// already makes ("the double has no worker for the copy to lag behind") — so a
// hub that watches for the stored witness after an upload, as theme.go's
// waitForStore does, sees the same lifecycle the real board walks through.
//
// Unkept, and kept-onto-an-app-that-already wears it, both land the queued store;
// kept-onto-an-app-wearing-something-else files the bytes and leaves every Active flag
// and the slot's name witness alone. Worn is asked per row rather than per request
// because that distinction IS the row. A byte-identical re-send (KEPT) walks the same
// road: the firmware queues the store for it exactly as for a fresh filing.
func (o *Orb) fileUpload(t *Theme, id string, keep bool) string {
	if !keep || t.Active {
		if o.TearStore {
			o.stagedID, o.stagedWhy = id, "the copy reached the slot but its header did not"
			return "stored"
		}
		for _, x := range o.themes {
			x.Active = false
		}
		t.Stored, t.Active = true, true
		o.active = t.Name
		o.stagedID, o.stagedWhy = "", ""
		return "stored"
	}
	t.Stored = true
	return "filed"
}

// serveCommit is orb_theme_upload_recommit: the empty POST that spends a refusal's
// token. The staged body is filed under the id the refusal derived from it (the
// double re-verifies nothing — it verified the body when it staged it, and the real
// device re-reads it from the card), the store lands the same synchronous way
// serveUpload lands it, and a token that does not answer the one standing offer is a
// 410 with the firmware's own sentence shape. The offer is one-shot: success clears
// it, so a replayed commit finds nothing to file.
func (o *Orb) serveCommit(w http.ResponseWriter, tok string) {
	o.mu.Lock()
	defer o.mu.Unlock()
	if o.stageBody == nil || tok != o.stageTok {
		writeJSON(w, 410, `{"error":"commit refused","detail":"no staged upload answers to that token"}`)
		return
	}
	body, id := o.stageBody, o.stageID
	o.stageBody, o.stageID, o.stageTok = nil, "", ""
	for _, t := range o.themes {
		if t.ID == id {
			t.Bytes = len(body)
			t.Serial++
			t.OK, t.Why = true, ""
			t.sha = sha256.Sum256(body)
			if o.TearStore {
				o.stagedID, o.stagedWhy = id, "the copy reached the slot but its header did not"
			} else {
				for _, x := range o.themes {
					x.Active = false
				}
				t.Stored, t.Active = true, true
				o.active = t.Name
				o.stagedID, o.stagedWhy = "", ""
			}
			writeJSON(w, 200, fmt.Sprintf(`{"state":"stored","id":%q,"bytes":%d,"reboot":"none","committed":"staged"}`, id, len(body)))
			return
		}
	}
	writeJSON(w, 410, fmt.Sprintf(`{"error":"commit refused","detail":"the staged copy is no longer on the card"}`))
}

func (o *Orb) find(id string) *Theme {
	o.mu.Lock()
	defer o.mu.Unlock()
	for _, t := range o.themes {
		if t.ID == id {
			return t
		}
	}
	return nil
}

// takeBusy consumes one Busy: the firmware refuses a second job while one runs, and a
// knob that stayed set would make every later call in a test answer 409.
func (o *Orb) takeBusy() bool {
	o.mu.Lock()
	defer o.mu.Unlock()
	b := o.Busy
	o.Busy = false
	return b
}

// Container writes a FORMAT-3 .orbtheme carrying name, for callers that need a file the
// double will file. One section, one plate element, no art — enough that every field a
// reader checks exists and agrees, because a fixture that skips the index would let the
// hub's index walk go untested. tools/host_orbbundle_test.py pins the real packer against
// the C reader field by field; this is the LAN shape of the same file, written here from
// the layout rather than imported from orbnet, so the two agree by rule and not by
// construction.
func Container(name string) []byte { return ContainerWithSerial(name, 0) }

// ContainerWithSerial is Container with the header's install serial set, so a test can
// bake a container whose serial agrees with a row already on the fake's list — the one
// shape that turns the hub's ?precheck=1 verdict from "duplicate" into "exact". The
// header CRC is recomputed below, so the serial stays inside the checksummed span.
func ContainerWithSerial(name string, serial uint32) []byte {
	slug := []byte("clock")
	blob := appendWords(nil, 1, 0, 26, uint32(len(slug))) // n_elem, n_spr, n_scal, n_slug
	// The clock dialect's 26 scalars, every one at the app's own default: the fixture
	// themes nothing, and D31 keeps those words the app's rather than the theme's.
	blob = appendWords(blob, make([]uint32, 26)...)
	// One plate row: n, class, flags, order, alpha, slot, frame0, n_frames, x, y,
	// w, h, pivot_x, pivot_y, radius, degrees, scale16 — and now, appended, kind
	// and src (theme_schema.ELEMENT_FIELDS, D32's ruling A), both zero because a
	// plate answers with its slot. The two trailing zeros are the whole append.
	blob = appendWords(blob, 1, 3, 0, 0, 1, 0, 0, 466, 466, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
	blob = append(blob, slug...)
	for len(blob)%4 != 0 {
		blob = append(blob, 0)
	}

	blobOff := uint32(fIdxHead + fIdxWords*4)
	region := appendWords(nil, 1, 0) // n_sections, reserved
	region = append(region, idxRecord(
		blobOff+uint32(len(blob))-uint32((len(slug)+3)&^3), uint16(len(slug)),
		1, blobOff, uint32(len(blob)), crc32.ChecksumIEEE(blob),
		0, 0, 0, 0, 0)...)
	region = append(region, blob...)

	artOff := uint32(fHdrBytes+len(region)+fSector-1) & ^uint32(fSector-1)
	b := make([]byte, artOff)
	put := func(word int, v uint32) { binary.LittleEndian.PutUint32(b[word*4:], v) }
	put(0, fMagic)
	put(1, fFormat)
	put(2, fABI)
	put(3, uint32(len(b)))
	put(4, fHdrBytes)
	put(5, uint32(len(region)))
	put(6, crc32.ChecksumIEEE(region))
	put(7, 0)       // art_size
	put(8, 0)       // art_crc
	put(9, 1)       // n_sections — where FORMAT 2 kept scr_w
	put(11, serial) // serial
	put(13, artOff)
	copy(b[fNameWord*4:], name)
	put(fHdrCRCWord, hdrCRC(b))
	copy(b[fHdrBytes:], region)
	return b
}

// The FORMAT 3 header's word positions and caps, restated here for the same reason idOK
// and themeID are: the double must fail when the client's copy drifts, so it may not
// import them. Word 9 is the one a v2 reader would misread — FORMAT 2 kept scr_w there and
// FORMAT 3 counts app sections there, which is why the FORMAT word is checked first.
const (
	fHdrBytes   = 128
	fMagic      = 0x474F5254 // 'T','R','O','G' little-endian on the wire
	fFormat     = 3
	fABI        = 3
	fABI6       = 6 // ORB_BUNDLE3_ABI6: D42's clock dialect, the one clock stamp the firmware door takes
	fNameWord   = 14
	fNameBytes  = 56
	fHdrCRCWord = 28
	fIdxWords   = 10 // a 40-byte index record
	fIdxHead    = 8  // n_sections + reserved
	fSector     = 4096
	// The two D29 install sums — ORB_BUNDLE_GEOM_CAP and ORB_BUNDLE_ART_CAP (the one
	// exported ORB_THEME_SLOT_CAP, 8,323,072 B; §7.4). `== cap` is
	// accepted at both: geometry's erase covers it sector-aligned and lands exactly on the
	// banks, and the banks have slot-less-art-offset to live in.
	fGeomCap = 0xF000
	fArtCap  = 0x7F0000
)

func le32(v uint32) []byte {
	var b [4]byte
	binary.LittleEndian.PutUint32(b[:], v)
	return b[:]
}

// appendWords appends little-endian u32s, the shape every count in a FORMAT 3 bundle is
// written in.
func appendWords(b []byte, vals ...uint32) []byte {
	for _, v := range vals {
		b = append(b, le32(v)...)
	}
	return b
}

// idxRecord packs one 40-byte index record, in the layout orb_bundle.c's IDX_BYTES comment
// states and orbbundle.py's IDX_PACK writes: four u16s at 0,2,4,6 (slug_off, slug_len,
// abi_min, abi_max), seven u32s at 8,12,16,20,24,28,32 (n_elem, geom_off, geom_size,
// geom_crc, art_off, art_size, art_crc), two u16s at 36,38 (scr_w, scr_h). The u16 head is
// what a writer that read only the field names gets wrong: n_elem lands where a u32 layout
// would put geom_off, and every offset after it shifts.
func idxRecord(slugOff uint32, slugLen uint16, nElem, geomOff, geomSize, geomCRC,
	artOff, artSize, artCRC, scrW, scrH uint32) []byte {
	r := make([]byte, fIdxWords*4)
	binary.LittleEndian.PutUint16(r[0:], uint16(slugOff))
	binary.LittleEndian.PutUint16(r[2:], slugLen)
	binary.LittleEndian.PutUint16(r[4:], fABI)
	binary.LittleEndian.PutUint16(r[6:], fABI)
	binary.LittleEndian.PutUint32(r[8:], nElem)
	binary.LittleEndian.PutUint32(r[12:], geomOff)
	binary.LittleEndian.PutUint32(r[16:], geomSize)
	binary.LittleEndian.PutUint32(r[20:], geomCRC)
	binary.LittleEndian.PutUint32(r[24:], artOff)
	binary.LittleEndian.PutUint32(r[28:], artSize)
	binary.LittleEndian.PutUint32(r[32:], artCRC)
	binary.LittleEndian.PutUint16(r[36:], uint16(scrW))
	binary.LittleEndian.PutUint16(r[38:], uint16(scrH))
	return r
}

// hdrCRC is _hdr_crc in tools/orbbundle.py and orb_bundle3_hdr_parse's own sum in
// main/art/orb_bundle.c: crc32 over the 128 header bytes with the checksum word zeroed.
// zlib CRC-32 and esp_rom_crc32_le share the polynomial, so all three land on one value.
func hdrCRC(b []byte) uint32 {
	z := append([]byte(nil), b[:fHdrBytes]...)
	for i := fHdrCRCWord * 4; i < fHdrCRCWord*4+4; i++ {
		z[i] = 0
	}
	return crc32.ChecksumIEEE(z)
}

// MaxUpload is ORB_THEME_UPLOAD_MAX, restated here rather than imported from orbnet so
// this file keeps failing when the client's copy drifts. The device's copy
// (main/art/orb_theme.h:253) is 8 MB plus the header block's 0x20000 of wire slack —
// the whole 8 MB `assets` slot is one theme's since Migration 1, and this restatement
// carried the retired 4 MB pair's figure until C1 (§7.4).
const MaxUpload = 0x00800000 + 0x20000

// idOK is orb_theme_id_ok: the compound card stem "<slug>-<token>-<12 hex>" inside the
// one FATFS name rule, checked the device's way (own copy, not orbnet's, for the same
// reason this double keeps any rule of its own). A lone hex tail — the FORMAT 2 era's
// whole stem — names no app and fails here exactly as it fails on an orb.
func idOK(s string) bool {
	if s == "" || len(s) > 55 || s[0] == '.' {
		return false
	}
	for i := 0; i < len(s); i++ {
		c := s[i]
		if !(c >= 'A' && c <= 'Z' || c >= 'a' && c <= 'z' || c >= '0' && c <= '9' ||
			c == '.' || c == '_' || c == '-') {
			return false
		}
	}
	f := strings.IndexByte(s, '-')
	l := strings.LastIndexByte(s, '-')
	if f <= 0 || l <= f {
		return false
	}
	slug, tok, hex := s[:f], s[f+1:l], s[l+1:]
	if len(slug) > 23 || tok == "" || len(hex) != 12 || strings.ContainsRune(tok, '.') {
		return false
	}
	for i := 0; i < len(slug); i++ {
		c := slug[i]
		if !(c >= 'a' && c <= 'z' || c >= '0' && c <= '9' || c == '_') {
			return false
		}
	}
	for i := 0; i < len(hex); i++ {
		c := hex[i]
		if !(c >= '0' && c <= '9' || c >= 'a' && c <= 'f') {
			return false
		}
	}
	return true
}

// themeID is main/art/orb_theme.c's theme_stem() and tools/orbtheme.py's card_stem():
// the compound card stem "<slug>-<token>-<hex(sha256(slug/name))[:12]>". Duplicated on
// purpose, exactly as idOK is: a double that addresses rows the way a client names them,
// rather than the way the device files them, lets a hub test pass against wiring no orb
// would answer. The sanitizer below is theme_name_token's rule restated; the shared
// vectors in orbfake_test pin it against tools/orbtheme.py.
func themeID(slug, name string) string {
	d := sha256.Sum256([]byte(slug + "/" + name))
	return slug + "-" + nameToken(name) + "-" + hex.EncodeToString(d[:])[:12]
}

// nameToken mirrors orb_theme.c's theme_name_token(): lowercase alphanumerics,
// separators collapsed to '-', trimmed, cut at 24, "theme" when nothing is legible.
func nameToken(name string) string {
	var out []byte
	pending := false
	for i := 0; i < len(name); i++ {
		c := name[i]
		if c >= 'A' && c <= 'Z' {
			c += 32
		}
		alnum := (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')
		if !alnum {
			pending = len(out) > 0
			continue
		}
		if pending && len(out) < 24 {
			out = append(out, '-')
		}
		pending = false
		if len(out) >= 24 {
			break
		}
		out = append(out, c)
	}
	tok := strings.TrimRight(string(out), "-")
	if tok == "" {
		return "theme"
	}
	return tok
}

// containerSlug is card_check3's one-section answer, read just far enough: the
// header's count and the first record's slug, nothing else. What it cannot answer
// falls back to the caller's default — the fixtures that seed a row without an
// index are the clock's, and the device refuses such a container at the door anyway.
func containerSlug(body []byte, def string) string {
	if len(body) < 128 {
		return def
	}
	n := binary.LittleEndian.Uint32(body[9*4:])
	geomOff := binary.LittleEndian.Uint32(body[4*4:])
	if n != 1 || geomOff+8+40 > uint32(len(body)) {
		return def
	}
	rec := body[geomOff+8:]
	slen := int(binary.LittleEndian.Uint16(rec[2:]))
	goff := int(binary.LittleEndian.Uint32(rec[12:]))
	gsz := int(binary.LittleEndian.Uint32(rec[16:]))
	if slen < 1 || slen > 23 || goff < 0 || gsz < slen {
		return def
	}
	pad := slen + ((4 - slen%4) % 4)
	start := int(geomOff) + goff + gsz - pad
	if start < 0 || start+slen > len(body) {
		return def
	}
	slug := string(body[start : start+slen])
	for i := 0; i < len(slug); i++ {
		c := slug[i]
		if !(c >= 'a' && c <= 'z' || c >= '0' && c <= '9' || c == '_') {
			return def
		}
	}
	return slug
}

// containerName is the firmware's read of the header — card_check3's gate, kept
// independent of orbnet for the same reason idOK is: this double must not agree with the
// client by construction. It returns the name and the reason it refused the container, in
// the sentences main/art/orb_bundle.c and main/net/orb_net.c actually answer with, in the
// order they check. No device on this network installs a FORMAT 2 container: the reader
// island went in 7c0fd4b, so a fixture that claimed otherwise would let the pair agree on
// a file nothing can mount.
func containerName(b []byte) (string, string) {
	if len(b) < fHdrBytes {
		return "", "shorter than the 128 B header"
	}
	w := func(i int) uint32 { return binary.LittleEndian.Uint32(b[i*4:]) }
	if w(0) != fMagic {
		return "", "not an .orbtheme file"
	}
	if f := w(1); f != fFormat {
		return "", "theme format this firmware cannot read"
	}
	if abi := w(2); abi != fABI && abi != fABI6 {
		return "", fmt.Sprintf("bundle geometry v%d; this build reads v%d (apps) and v%d (a clock) — re-bake it", abi, fABI, fABI6)
	}
	if w(fHdrCRCWord) != hdrCRC(b) {
		return "", "container header is damaged — re-copy the file onto the card"
	}
	if g := w(5); g > fGeomCap {
		return "", fmt.Sprintf("geometry region is %d B; the dial's table area holds %d B", g, fGeomCap)
	}
	if a := w(7); a > fArtCap {
		return "", fmt.Sprintf("pixel payload is %d B; a theme slot holds %d B", a, fArtCap)
	}
	field := b[fNameWord*4 : fNameWord*4+fNameBytes]
	end := len(field)
	for i, c := range field {
		if c == 0 {
			end = i
			break
		}
	}
	name := string(field[:end])
	if name == "" {
		return "", "a container with no name in it"
	}
	return name, ""
}

func jsonSafe(s string) string {
	b, _ := json.Marshal(s)
	return string(b[1 : len(b)-1])
}
