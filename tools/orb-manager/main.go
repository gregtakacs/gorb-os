// Package main is the orb-manager server: a single static binary that serves
// the hub UI, reverse-proxies the orb's on-device API to kill CORS, and drives
// the native Go flasher. The orb's LAN address comes from its own console over
// USB (the provisioning lease, or the boot banner the flash captures), from the
// orb's own mDNS announcement (discover.go: listed, never dialled), or from the
// operator. The hub never sweeps a subnet and never sniffs the neighbour table.
// End users install nothing: the UI is embedded and the serial library is
// compiled in. By default it opens in a chromeless Chromium app window (see
// window.go); --no-window serves the same UI as a plain web app instead.
package main

import (
	"context"
	"embed"
	"errors"
	"flag"
	"fmt"
	"io/fs"
	"log"
	"net"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/esprom"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/firmware"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfleet"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbmdns"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

//go:embed web
var webFS embed.FS

const (
	listenPort  = 3779
	scanTimeout = 400 * time.Millisecond
	// deviceTimeout is the budget for one management call (status, tz, ap,
	// reboot). The orb's lwIP httpd is a single poll thread behind the render
	// loop, so first byte can exceed the scan's aggressive 400 ms; the proxy
	// must not fail a deliberate user click the way a sweep tolerates a miss.
	deviceTimeout = 8 * time.Second
	// previewTimeout is the budget for one /api/v1/sd/preview relay. The worst
	// honest case is the sum of two device-side phases that do not overlap:
	// h_sd_preview walks the card and reads the whole plane into PSRAM BEFORE it
	// frames its first chunk (the 30 s first-byte bound below), and then streams
	// ~100 KB under its own PREVIEW_BUDGET_MS of 20 s paced by PREVIEW_AIR_MS. So
	// 30 + 20 = 50 s is what an honest cold preview on a big slow card costs, and
	// the relay budget has to clear that sum or the hub cuts a preview that was
	// working — the same class of mistake that produced the blank-thumbnail
	// report. 60 s is that sum plus a margin, and the page sets no shorter timer
	// on a preview fetch, so the hub stays the first to give up and can say why.
	previewTimeout = 60 * time.Second
	// otaTimeout is the budget for one whole app-image upload. The device
	// erases and writes flash with the cache disabled (orb_net.c h_ota), and
	// a ~2 MB image over LAN is minutes of patient streaming, not a call. The
	// 8 s management budget would kill every honest update at the first flush.
	otaTimeout = 180 * time.Second
	// lanProofRetryPause is the beat between the gate's two attempts at a board's own
	// status door. The first attempt fails at the connect leg only when the board's three
	// httpd sockets are momentarily all held (the preview streams are the usual cause), so
	// a short wait is exactly what lets the backlog drain and a slot free; waiting long
	// would stack the gate's cost toward the reset it is trying to avoid.
	lanProofRetryPause = 700 * time.Millisecond
)

// version is stamped at build time via -ldflags "-X main.version=..." (see the
// Makefile), carrying `git describe --always --dirty` for the tree it was built
// from. It stays "dev" for an untagged `go build`.
var version = "dev"

// Server holds the shared clients and the in-flight operation registry.
type Server struct {
	device *orbnet.Client // proxy/management-tuned: a busy orb's httpd can idle >0.4 s before first byte
	orb    *orbnet.Client // status-probe tuned: short timeout for a single known IP
	// ota is the upload-tuned client: app images to /api/v1/ota and .orbtheme
	// containers to /api/v1/sd/theme are minutes of flash and card writes, and
	// reusing the 8 s management client would cancel every honest transfer
	// mid-body.
	ota *orbnet.Client
	// preview is the theme-preview client: the same transport as device with the
	// patience the card read costs. previewMu guards previews, the small cache of
	// planes already fetched, so one flaky route is not re-dialed on every page
	// paint of the Manage card. dropPreviews clears an orb's rows when a theme
	// ships or goes, because the plane the cache holds is about to be a lie.
	preview   *orbnet.Client
	previewMu sync.Mutex
	previews  map[string]previewHit
	// planeCache and editorCache keep preview planes and editor regions on disk
	// across restarts (diskcache.go). Zero in tests: only main() gives them a dir.
	planeCache  diskCache
	editorCache diskCache
	// pvFly tracks the preview relays in flight, per address+id. A fetch that
	// arrives while the read-ahead pass already dials that same plane rides the
	// in-flight relay instead of opening a second one on a card that serves one
	// request at a time. Guarded by previewMu.
	pvFly map[string]chan struct{}
	// cardMu guards the session's memory of the card: cardReads, the per-orb
	// sd list and app enumeration the Theme page re-reads on every open, and
	// warmPass, the read-ahead pass each address is running or just finished.
	// Every card mutation drops the reads; see the cache block in theme.go.
	cardMu    sync.Mutex
	cardReads map[string]cardRead
	warmPass  map[string]*warmRun
	warmSeq   map[string]uint64
	// warmBoost is the face the operator pressed on each address — the hint the
	// read-ahead pass reorders its remaining work around. gate is the hub's
	// dial scheduler, kept for Interrupt: a deliberate page read closes the
	// pass's in-flight background socket instead of queueing behind it, and the
	// pass skips the strike for the abort it just bought. warm is the pass's
	// own background-class client. warmQueued counts the
	// speculative passes between "decided" and "running", so a page that pressed
	// Warm sees a listing phase instead of an idle lie. specRuns caps the fleet
	// boot's card walks; see warmSpeculative. All three live under cardMu, which
	// already guards the memory they serve.
	warmBoost  map[string]warmHint
	warmQueued map[string]int
	gate       *orbnet.DialGate
	warm       *orbnet.Client
	specRuns   int
	// pagePvAt stamps the last preview the PAGE asked for (never one the pass
	// asked for), under previewMu. It is how the pass learns a live queue is
	// fetching the same planes and stands down from them.
	pagePvAt map[string]warmStamp
	// previewBusy counts the plane relays in flight. The liveness sweeper reads it
	// and skips its tick while one runs.
	previewBusy int
	repoDir     string // the gorb-os clone root, for the Theme Editor only
	// lib is the resolved app/theme library (S6, plan §1). Set once at startup, read by
	// GET /api/library, the import, the auto-seed and the Themes face's container lookup.
	// nil means no library was resolved, which the pane reports as an empty library
	// rather than as an error — the hub still serves everything else it can.
	lib *Library
	// SA1 step 3: the doors onto the design site are gone, and with them the client that
	// dialed it, the bundle ticket store, the inbox's lock and the connect attempt that held
	// the hub's only non-loopback listener. Site content now comes in by hand, through the
	// library's own import doors; everything else the hub dials is what the owner pointed it
	// at — an orb address, or the map source the Maps row names.
	// noAutoInstall turns the join-time install off and leaves every press intact (-no-autoseed),
	// for a bench run that must not touch a board it is about to instrument.
	noAutoInstall bool
	// onlyOrb is -only-orb's canonical MAC: a development hub sees, lists and dials that
	// one board and no other. Empty — every release launch — is every orb. See onlyorb.go.
	onlyOrb string
	// held is the state file's share that belongs to other orbs while onlyOrb is set:
	// set aside at load, written back unchanged at save. See holdOthers in onlyorb.go.
	held heldState
	// maps is the map tool's tile forwarder and its source (maps.go, radar-plan §2.4).
	maps mapsFwd
	// tiles is the hosted settings page's OpenStreetMap relay (tiles.go).
	tiles tileRelay
	// fetchEditor is D37's seam onto one app's editor region. nil means "dial the
	// device", which is what every hub built by main does; a test sets it to stand a
	// board in for the network. See fetchEditor and editorFetchFn in editor.go.
	fetchEditor editorFetchFn
	// ops is the per-port operation registry: who holds which cable, doing what,
	// and how to ask that work to stop. It replaces the process-wide flashing
	// flag, which could not tell two cables apart or cancel anything.
	ops *opRegistry
	// stopCables cancels the context every background sweep runs on. quit calls
	// it BEFORE waiting for in-flight work: without it the launch probe and the
	// cable-proof loop keep re-arming fresh serial operations for the whole
	// shelter (measured on the bench: eight hard resets of one lonely board in
	// eleven minutes), and quit's wait has no chance to drain. Set in main; nil
	// means no sweeps were ever started, which is what every test hub looks like.
	stopCables func()
	// closeAppBrowser quits the browser instance on the hub's private profile
	// (window_quit.go): macOS keeps an app with no windows running, and a hub
	// that left it behind left a Chrome on its profile in the owner's Dock.
	// nil in every mode that opened no app window of its own.
	closeAppBrowser func()
	// quitDone is closed when a quit has walked all the way out, so main can wait
	// for it (serveUntilQuit); quitInit makes it on first use and quitEnd closes it
	// once, since quit runs from two paths.
	quitInit, quitEnd sync.Once
	quitDone          chan struct{}
	// fw is the firmware to flash: the bundle compiled in, replaced only by a
	// file the user picks on the Onboard card. There is no build-dir fallback —
	// an end user has no ESP-IDF and never will.
	fmu sync.RWMutex
	fw  *firmware.Bundle

	// uploads is the live state of the Wi-Fi firmware pushes, keyed by address:
	// phase, bytes sent, and the stamps at both ends. /api/orb/update writes it
	// through the PostImageProgress callback and /api/orb/update/progress reads
	// it, because an orb mid-upload answers no HTTP at all (h_ota holds the one
	// httpd task for the whole body), so the hub is the only witness with a
	// number to give. updMu guards it; see adopt.go.
	updMu   sync.Mutex
	uploads map[string]*uploadState
	// resets are the addresses whose orb said, through this hub, that it is erasing
	// itself (a LAN factory reset the knob confirmed): the tile says so until the
	// address answers again. resetMu guards it; see liveness.go.
	resetMu sync.Mutex
	resets  map[string]time.Time

	// identities caches what each port turned out to be, because a probe reboots
	// the orb and the answer must not be paid for twice.
	identities *identityCache
	// probeOrb is the reboot itself, held as a field so the launch sweep (launchprobe.go)
	// is testable without a chip on the wire. main leaves it at esprom.ProbeOrb; a test
	// scripts the answers the bench would give.
	probeOrb func(ctx context.Context, port string) (esprom.OrbInfo, error)
	// lanDial is the question asked instead of the reboot: one GET of a board's own
	// /api/v1/status. It is a field for the reason probeOrb is, and it is wired in main
	// rather than newHub for the reason s.live.probe is — a hub assembled by a test must
	// not reach a network the test never handed it, and the launch suite seeds rows at
	// documentation addresses. A nil seam means "the hub cannot ask", which every caller
	// reads as "pay the probe", the pre-existing behaviour rather than a new one.
	lanDial func(ip string) (*orbnet.Status, error)

	// token is this launch's control secret: minted once in main, handed to the
	// page it serves, and required on every request that changes something. See
	// security.go for why the loopback bind is not the thing that makes this safe.
	token string
	// editorKey is this launch's editor-token secret: one HMAC key, from which every
	// app's editor token is derived (editororigin.go). It is deliberately NOT the
	// control token and shares no bits with it, so holding one app's editor credential
	// says nothing about the hub's power to flash. Rotated with the process, like token.
	editorKey []byte
	// controlPort and editorPort are the two listeners' real bound ports, and the
	// reason the editor's CSP can name the hub that frames it. main() overwrites both
	// with the ports it actually got; newHub seeds the defaults -addr asks for so a
	// test that never binds anything still has an origin worth asserting on.
	controlPort int
	editorPort  int
	// allowRemote is -allow-remote as main read it. It is the hub's own answer to
	// "may I be addressed by a name other than loopback's", and controlHostGuard reads
	// it: a hub bound to a LAN address on purpose is asked for by name, and a hub bound
	// to loopback is not. A Server assembled by a test leaves it false, which is the
	// stricter default.
	allowRemote bool
	// editorSrv is the second listener's server, so s.quit can shut it down beside the
	// control one. Nothing else reaches it: it exists to be closed.
	editorSrv *http.Server
	// grants are the orb addresses the proxy is willing to dial. Empty means the
	// hub reaches nothing off the box.
	grants *ipGrants
	// fleet is the hub's address book: {mac, ip, port, cached name},
	// keyed on the chip and never on the lease. It is consulted before a dial, not
	// instead of one — the grant still decides whether an address may be reached at
	// all, and the fleet only ever takes a dial away (see mayDial).
	fleet *orbfleet.Store
	// orbIP mirrors the address the onboarding flow last learned, so the status
	// probe has a default target before the browser supplies one. It is a UI
	// convenience: the proxy decides with grants, never with this field.
	imu sync.Mutex
	// cmu guards read: the MACs this run has confirmed off a chip. See chipRead.
	cmu  sync.Mutex
	read map[string]bool
	// sendMu guards tsend: the one-in-flight witness of a theme this hub is pushing
	// right now — which phase, how many bytes have crossed, what the store reported.
	// GET /api/theme/upload-status reads it while the upload POST is still blocked
	// (it blocks through the store now, which is what keeps the cable claim honest),
	// so a page can paint a live line instead of the frozen button the old silent
	// stretch produced. See theme.go.
	sendMu sync.Mutex
	tsend  map[string]*themeSend
	// shelfPending holds a duplicate refusal's bytes under its commit token, so the
	// zero-byte commit that follows can still keep the theme on the shelf (K9).
	shelfPending map[string][]byte
	// commitApps remembers which app a duplicate refusal handed its commit token to, so the
	// editor listener can refuse one app's editor a commit of another app's staged copy
	// (H3-hub-1). Same lock and same bound as the hold it accompanies; see shelfkeep.go.
	commitApps map[string]string
	// kickMu guards lastPlug: the orb MACs the previous cable sweep attributed, which
	// is what lets kickLostCables (liveness.go) tell an unplug from a steady bench and
	// re-dial the unplugged board's remembered address the second the lead goes quiet.
	kickMu   sync.Mutex
	lastPlug map[string]bool
	// suspicious guards the MACs whose wired dial went quiet, pending one paid probe. See
	// noteWiredSilence (launchprobe.go): silence is grounds to ask, never grounds to claim.
	suspMu     sync.Mutex
	suspicious map[string]bool
	// explained guards the MACs whose silence the hub has just caused itself, and the
	// deadline by which that excuse expires. A theme store is acked BEFORE the device does
	// the work: the firmware answers {"state":"storing","reboot":"automatic"} and only then
	// copies the slot and restarts to draw it, which takes the board off the network for
	// tens of seconds. Silence inside that window is the install doing what it promised, not
	// a board that defected. Without this the hub reads its own reboot as evidence against
	// the board, flags it, and pulses the lead — landing inside the store's staged window,
	// which is how every theme install since this shipped could tear itself. See
	// expectSelfReboot (launchprobe.go).
	expectMu           sync.Mutex
	expectedSelfReboot map[string]time.Time
	// owed is the silence escalation for the identity pass currently running: MACs whose
	// wired dial went quiet and whose question is therefore due regardless of how fresh the
	// cached answer looks. Set and cleared inside one identifyCables pass and read only
	// by it, so identifyMu, which makes the passes one at a time, is its lock: the launch
	// identify and the watcher's first tick both start at launch, and two passes at once
	// raced on this field, the second clearing the first's silence flags mid-pass.
	identifyMu sync.Mutex
	owed       map[string]bool
	// slate holds the chips this hub has just written its FIRST gorb-os into. The
	// automatic join-time install reads it once and wipes what it found, because the
	// owner's rule is that an adopted board arrives with the shipped baseline and
	// nothing else, while an upgrade keeps the registry it finds. Nothing on the board
	// answers which of the two it is — a reflash leaves `apps` and `storage` standing by
	// design — so the mark is taken at the flash and lives here. See cleanslate.go.
	slate *cleanSlateSet
	// lonely remembers the boards this hub personally left lonely. The cable
	// sweep re-attributes a lonely board's descriptor MAC like any orb's, so
	// without this mark the forgotten fleet row would rebuild itself from the
	// sighting and the board would read as an orb again seconds after its
	// lonely flash. Evidence of orb life — an orb flash, an announcement, a
	// serial ack — clears the mark. See lonelyset.go.
	// pageAskedAt is the last inbound request from a browser, and nil until one
	// arrives. pageQuiet reads it and window.go's belt acts on it: a hub blind to
	// its window has only the page's own traffic to tell a closed window from a
	// browser DevTools cannot see. Atomic rather than mutexed because it is
	// written on the request path, where the 10 s heartbeat and a page paint must
	// not contend with anything for a lock.
	//
	// It is a *time.Time, not unix nanos, because the time must carry the
	// monotonic reading: a witness in unix nanos is wall-clock, which steps with
	// NTP and ticks as coarsely as the kernel's clocksource lets it, so a request
	// and the glance at this field right after it can read the same wall second
	// and the belt mistakes a live page for an unwitnessed one.
	pageAskedAt atomic.Pointer[time.Time]
	lonely      *lonelyMark
	orbIP       string
	// statePath is where learned orb addresses are remembered across launches
	// (state.go). stateErr holds the last failure writing or reading it, so a hub
	// that cannot persist says so once in the log instead of silently forgetting.
	statePath string
	stateErr  error
	// SA1 step 3: the installation id state.go used to mint is gone with the site link it was
	// minted for. An older state.json that still carries its key loads and the next save drops
	// it, as the stored refusals did before it (step 2).
	// pmu guards the state file's shape on both sides of a save: s.lib's swap and, once,
	// the stored refusals the Updates list kept. Those refusals are gone (SA1 step 2); the
	// lock stays because h_library and saveState still read s.lib under it.
	pmu sync.Mutex

	// browse is the _orb._tcp discovery cache, started by main and not by newHub:
	// the suite builds servers by the dozen, and one of them holding UDP 5353 makes
	// the next one's bind a coin flip. dmu guards it and nothing else, because the
	// browse runs on its own goroutine against a Server that is otherwise single-
	// gowned-per-field.
	dmu          sync.Mutex
	browse       discovery
	browseErr    string
	browseIfaces []string

	// cables is the USB half of the one list (roster.go). Like the browse, its source is
	// wired by main and not by newHub, so a test hub does not pay for a sysfs read it did
	// not ask for, and a test that wants cable rows injects the sweep rather than lying
	// about the machine it runs on.
	cables *cableCache

	// pairOrbs is this hub's half of §2's list: the orbs it is a caller of, keyed by
	// the chip MAC the pairing was done with, each holding the secret every later
	// signature is an HMAC of (pairing.go). pairPath is the file it persists to and
	// exists as a field for the same reason every other seam in this struct does: a
	// test that writes pairings must not write the operator's real ones. pairMu is
	// held across the load-modify-save, because two pairings landing at once must
	// not lose a row.
	pairMu   sync.Mutex
	pairPath string
	pairOrbs map[string]pairedOrb

	// pairSess is the LAN handshakes in flight, one per orb (§3: a second press on
	// a board this hub is already pairing with is refused, not raced).
	pairSessMu sync.Mutex
	pairSess   map[string]*pairSession

	// pairCable is the cable pairing's one line down a held port, and the seam a
	// test drives in its place: the real one opens a serial device, and the suite
	// must never open one it did not ask to open (the prover's reason, exactly).
	pairCable func(ctx context.Context, port, name string) (id, secretHex, nak string, err error)

	// prover is the throttle and the seam behind the free cable read
	// (cableproof.go): the PING the hub sends itself down a lead it already owns, so
	// an orb on a cable becomes a card with no reboot, no packet and no dial. Its
	// round trip is wired by main beside enableCables, for the cables reason: the
	// suite must never open a serial device it did not ask to open.
	prover *cableProof

	// cablesHandsOff is -probe-cables=false: no lead is opened unless the operator asks
	// for it. The free PING, the paid bootloader probe, the silence escalation and the
	// post-update serial re-read each open a lead on their own, and on a USB-Serial-JTAG
	// board the open alone moves DTR/RTS. So every one of them asks
	// mayTouchCablesUnasked first, and only a press (flash, console, name, cable pair)
	// still reaches a port. The sysfs sweep opens nothing and keeps running, so a cable
	// is still drawn as one. The zero value is the flag's default, so a hub newHub builds
	// probes the way a release launch does.
	cablesHandsOff bool

	// rereadPause spaces the post-update serial re-read from the reboot that
	// update just caused. Zero means cableAfterUpdatePause; a suite sets a
	// millisecond and stays honest about the round trip without waiting on a boot.
	rereadPause time.Duration

	// live is the answer to "does the address this row remembers still answer as an
	// orb", cached so the discovery card never dials on the path that draws it. It is
	// what makes Forget an offer only for a board that cannot come straight back; see
	// liveness.go. Its probe is wired by main, not by newHub, for the cables reason.
	live *liveCache

	// orbSubs are the open /api/orbs/stream connections, each with a one-slot wake-up
	// channel. omu guards this map and nothing else: the browser fires the wake on its own
	// reader goroutine while the handler that owns an entry is parked in a select, and the
	// lock order across the two has to stay one-way — a handler may take dmu through
	// orbCard, so the wake path must never take dmu to reach a subscriber.
	omu     sync.Mutex
	orbSubs map[chan struct{}]struct{}

	// boots holds the verdicts the flash session read off the boot console while
	// it held the port across its own HardReset, keyed by the chip MAC. /api/watch
	// consumes them: they are the only trustworthy record of whether the orb came
	// up on its provisioning AP or joined the LAN, since a later probe cannot reset
	// a chip whose app already owns the (wire-less) USB-Serial-JTAG port. Keyed by
	// MAC and not one slot, because flashing two orbs in a row is a normal bench
	// afternoon and the first verdict must survive the second.
	bmu   sync.Mutex
	boots map[string]*bootVerdict
}

// bootVerdict is the one-shot console conclusion a flash captured for a MAC.
// networks carries the PROVSCAN rows seen on the boot console while the orb sat
// in its first-boot provisioning AP, so the wired door can show a picker without
// the hub ever reaching the AP's 192.168.4.1. ip carries the DHCP lease the orb
// announced on that same console ("associated: config page at http://<ip>/"),
// so a station that self-joined at boot is known by address without any LAN
// discovery.
type bootVerdict struct {
	mac        string
	apSSID     string
	associated bool
	ip         string
	networks   []esprom.ScanNet
	at         time.Time
}

// bootFreshWindow bounds how long a recorded verdict still describes the boot
// /api/watch is following. Past it the orb has had time to do anything, and a
// stale verdict presented as a current one would send the UI down the wrong
// branch of the onboarding flow.
const bootFreshWindow = 90 * time.Second

// setBoot records this orb's boot verdict, leaving every other orb's verdict
// alone. The key is the chip MAC the flash read from eFuse, so a second flash on a
// second cable cannot overwrite the first one's answer — which is what the old
// single slot did.
func (s *Server) setBoot(mac, apSSID string, associated bool, ip string, networks []esprom.ScanNet) {
	mac = macNorm(mac)
	if mac == "" {
		return // a verdict with no MAC to answer for is not addressable later
	}
	s.bmu.Lock()
	defer s.bmu.Unlock()
	if s.boots == nil {
		s.boots = map[string]*bootVerdict{}
	}
	s.boots[mac] = &bootVerdict{mac: mac, apSSID: apSSID, associated: associated, ip: ip, networks: networks, at: time.Now()}
	for k, v := range s.boots {
		if time.Since(v.at) > bootFreshWindow {
			delete(s.boots, k) // the map is written on every flash; it must not grow forever
		}
	}
}

// forgetBoot drops a recorded boot verdict. A wipe leaves nothing to have a
// verdict about: the one-shot answer a flash captured describes a firmware that
// is no longer on the chip, and /api/watch serving it would send onboarding down
// a branch for an orb that just went blank.
func (s *Server) forgetBoot(mac string) {
	mac = macNorm(mac)
	if mac == "" {
		return
	}
	s.bmu.Lock()
	defer s.bmu.Unlock()
	delete(s.boots, mac)
}

// bootFor returns the recorded verdict for mac if it is recent enough to still
// describe the boot this watch call is following.
func (s *Server) bootFor(mac string) *bootVerdict {
	mac = macNorm(mac)
	s.bmu.Lock()
	defer s.bmu.Unlock()
	v, ok := s.boots[mac]
	if !ok {
		return nil
	}
	if time.Since(v.at) > bootFreshWindow {
		delete(s.boots, mac)
		return nil
	}
	copied := *v
	return &copied
}

// launchFlags is every value a launch flag binds into. It exists as a type so the whole flag
// surface can be registered by one function, on a FlagSet the caller chooses.
type launchFlags struct {
	addr, editorAddr, browser, repo, fwPath, orbPort, onlyOrb string
	libPath, libApps, libThemes                               string
	noAutoInstall, noWindow, allowRemote, traceOrb            bool
	allowForeignFirmware, probeCablesOnLaunch                 bool
	// noAutoSeedAlias is the deprecated spelling of -no-autoinstall, kept working.
	noAutoSeedAlias bool
}

// newFlagSet registers the hub's whole launch surface on fs and answers with the variables
// the flags bind into. main passes flag.CommandLine; a test builds the same set on a FlagSet
// of its own, which is the seam TestTheSiteFlagIsUnknown needs: the only honest way to prove
// a flag is NOT defined is to parse the set that defines all the others. SA1 step 3 removed
// the last flag that opened a door onto the design site: it is gone, not defaulted off.
func newFlagSet(fs *flag.FlagSet) *launchFlags {
	var v launchFlags
	fs.StringVar(&v.addr, "addr", fmt.Sprintf("127.0.0.1:%d", listenPort), "host:port to bind")
	fs.StringVar(&v.editorAddr, "editor-addr", "",
		"host:port of the editor listener (default 127.0.0.1:<control port + 1>; an ephemeral port if that is taken), which serves app editors on <app>.localhost and nothing else; the same loopback rules as -addr apply")
	fs.StringVar(&v.repo, "repo", "", "path to the gorb-os clone root, for the Theme Editor; empty detects it")
	fs.StringVar(&v.libPath, "library", "", "the app/theme library root (apps/ and themes/ inside it); empty resolves it: beside the executable, then the user config dir, then the clone")
	fs.StringVar(&v.libApps, "library-apps", "", "the app library directory, overriding -library and the resolution order")
	fs.StringVar(&v.libThemes, "library-themes", "", "the theme library directory, overriding -library and the resolution order")
	fs.StringVar(&v.fwPath, "firmware", "", "a firmware bundle (.zip) or whole-flash image (.bin) to flash instead of the one built into this binary")
	fs.BoolVar(&v.allowForeignFirmware, "allow-foreign", false, "accept a firmware whose image descriptor names a project other than gorb-os; with -firmware it applies to that file, and picked files still need the confirm on the card")
	fs.StringVar(&v.browser, "browser", "", "path to a Chromium/Edge binary; empty autodetects, \"browser\" opens a normal tab")
	fs.BoolVar(&v.noWindow, "no-window", false, "serve only and print the URL (bench, SSH, CI)")
	fs.BoolVar(&v.traceOrb, "trace-orb", false, "log one line per request the hub sends an orb (path, lane class, status, bytes, timing); a bench diagnostic for matching the orb's serial log to the hub's traffic")
	fs.BoolVar(&v.allowRemote, "allow-remote", false, "permit -addr to bind somewhere other than loopback; every control route still needs this launch's token")
	fs.StringVar(&v.orbPort, "orb-port", "80", "TCP port the hub dials on an orb; the device's httpd listens on 80, and only a bench run against cmd/orbfake has a reason to change it")
	fs.StringVar(&v.onlyOrb, "only-orb", "", "development: see, list and dial only the orb with this base MAC, leaving every other board to the hub that owns it (make run passes the clone's .orb-target ORB_BASE_MAC); empty is every orb")
	fs.BoolVar(&v.noAutoInstall, "no-autoinstall", false, "do not install the library clock onto a freshly joined orb; the Library card Install press still works")
	// The flag shipped its first cut named -no-autoseed; the verb the operator reads is
	// Install now, and a shortcut built against the old spelling keeps working.
	fs.BoolVar(&v.noAutoSeedAlias, "no-autoseed", false, "deprecated spelling of -no-autoinstall")
	fs.BoolVar(&v.probeCablesOnLaunch, "probe-cables", true, "at launch, identify every board on an attributable USB lead by resetting it and reading its bootloader, so the hub never decides from a MAC which firmware a cable carries; costs each wired board one reboot per hub start, and a board with no orb on it is otherwise drawn as one forever. false opens no serial port unasked: no probe, no console PING, no post-update re-read; only a press (flash, console, name, cable pair) reaches a lead")
	return &v
}

func main() {
	// The headless commands answer first (extract.go): a release pull must work while a hub
	// is running on this machine, must not bind a port, claim the one-hub lock or take a
	// flag set it does not use, and must not redirect the log a job is reading.
	if code, ok := runSubcommand(os.Args[1:], os.Stdout, os.Stderr); ok {
		os.Exit(code)
	}

	v := newFlagSet(flag.CommandLine)
	flag.Parse()
	addr, editorAddr, browser, repo, fwPath, orbPort, onlyOrb :=
		v.addr, v.editorAddr, v.browser, v.repo, v.fwPath, v.orbPort, v.onlyOrb
	libPath, libApps, libThemes := v.libPath, v.libApps, v.libThemes
	noAutoInstall, noWindow, allowRemote, allowForeignFirmware, probeCablesOnLaunch, traceOrb,
		noAutoSeedAlias := v.noAutoInstall, v.noWindow, v.allowRemote, v.allowForeignFirmware,
		v.probeCablesOnLaunch, v.traceOrb, v.noAutoSeedAlias

	// Windowed mode on Windows can start with no console (double-click on a
	// -H windowsgui build), and log output must not die with it; a console
	// launch prints on unchanged. See log_gui_windows.go. --no-window keeps
	// stderr even console-less: its contract is the printed URL.
	if !noWindow {
		redirectLogsForGUI()
	}
	if traceOrb {
		orbnet.SetTrace(log.Printf)
	}

	// Loopback is the whole of the hub's exposure story, so binding off it has to
	// be a decision someone typed. See security.go: a page on the browser's own
	// machine can already reach 127.0.0.1, so the address is not what makes the
	// control surface safe — the token and the origin check are. Binding a
	// flasher to a LAN or to 0.0.0.0 without saying so is the part worth refusing.
	if !isLoopbackHost(addr) && !allowRemote {
		host := addr
		if h, _, err := net.SplitHostPort(addr); err == nil {
			host = h
		}
		log.Fatalf("orb-manager: refusing to bind %s: that is not a loopback address, and this tool holds a flasher."+
			"\n  Use 127.0.0.1, or pass -allow-remote if you really mean to expose the hub on %s.", addr, host)
	}
	if !isLoopbackHost(addr) {
		log.Printf("orb-manager: exposed on %s at operator request - mutating routes still require the per-launch token, but anyone on that network can reach the login-free UI", addr)
	}

	// One hub, ever (instance.go). Claimed before anything below can dial an orb,
	// reset a cable or bind a port: a second launch opens the running hub's page,
	// or refuses headless, and does nothing else.
	idir, ierr := instanceDir()
	if ierr != nil {
		log.Fatalf("orb-manager: cannot place the one-hub lock: %v", ierr)
	}
	// The window's profile is chosen before the lock's refusal path can open one: a
	// second launch for this orb opens the running hub's page in that hub's profile.
	if mac, why := orbmdns.CanonicalMAC(strings.TrimSpace(onlyOrb)); onlyOrb != "" && why == "" {
		browserProfileOrb = mac
	}
	claim, other, held, ierr := claimInstance(idir)
	if ierr != nil {
		log.Fatalf("orb-manager: cannot take the one-hub lock in %s: %v", idir, ierr)
	}
	if !held {
		showRunningHub(other, noWindow, browser)
	}
	hubClaim = claim
	// Bind right behind the claim, still before any probe: an older hub binary
	// that never takes the lock can only be seen here, by the port it holds, and
	// the refusal must come before this process has reset a single cable. The
	// address is then announced for the next launch to find; serving starts at
	// the bottom of main, and connections queue in the listener until then.
	ln, url := bindHub(addr)
	hubClaim.announce(url)
	// The second listener, bound in the same breath for the same reason: it holds an
	// editor's whole world, and a hub that started without it would serve a hub page
	// whose Open Editor button leads nowhere. Loopback is not optional here even under
	// -allow-remote — an editor origin on a LAN address is a machine-wide credential
	// for whoever shares the network (editororigin.go).
	if editorAddr == "" {
		// default: the control port + 1, so -addr 127.0.0.1:4000 brings its editors to 4001
		editorAddr = fmt.Sprintf("127.0.0.1:%d", boundPort(ln)+1)
	}
	if !isLoopbackHost(editorAddr) {
		log.Fatalf("orb-manager: refusing to bind the editor listener on %s: an editor port is loopback-only,"+
			"\n  even under -allow-remote. Use 127.0.0.1, or pass -editor-addr with a loopback host.", editorAddr)
	}
	// A taken editor port must not stop the hub: unlike the control port, nothing else
	// finds it by number (the page asks /api/editor/origin), so an ephemeral port serves
	// this launch. Only the editors' browser storage, which is per origin, starts empty.
	eln, err := net.Listen("tcp", editorAddr)
	if err != nil {
		log.Printf("orb-manager: editor port %s is taken (%v); editors use an ephemeral port this launch", editorAddr, err)
		if eln, err = net.Listen("tcp", "127.0.0.1:0"); err != nil {
			log.Fatalf("orb-manager: cannot listen for the editors on 127.0.0.1: %v", err)
		}
	}
	editorURL := "http://" + eln.Addr().String()

	repoDir := strings.TrimSpace(repo)
	if repoDir == "" {
		repoDir = detectRepoDir()
	}

	// One construction site, shared with the tests through newHub(), so a field added
	// to Server cannot be wired in one and forgotten in the other — which is how the
	// boot-verdict map nearly shipped nil in the real binary.
	s := newHub()
	// The ports the CSP and every editor origin are built from are the ones actually
	// bound, not the ones the flags asked for: an -addr of 127.0.0.1:0 would otherwise
	// name a port nothing listens on, and the hub would refuse to frame its own editors.
	s.controlPort = boundPort(ln)
	s.editorPort = boundPort(eln)
	s.allowRemote = allowRemote
	// The on-disk caches live beside state.json, so clearing the hub's state dir
	// clears them too. Bounds: ~400 planes is ~43 MB; 16 editor regions ~11 MB.
	if sp, err := statePath(); err == nil {
		dir := filepath.Join(filepath.Dir(sp), "cache")
		s.planeCache = diskCache{dir: filepath.Join(dir, "planes"), max: 400}
		s.editorCache = diskCache{dir: filepath.Join(dir, "editors"), max: 16}
		s.tiles.dir = filepath.Join(dir, "tiles")
	}
	// One dial scheduler for the whole hub. The four clients below share it, so an
	// orb is dialed by at most one of them at a time however many want it — which
	// is what the device's single httpd task and short socket table can actually
	// serve. A per-transport cap cannot do this: four clients are four transports
	// pointed at the same orbs, so each would cap only itself. The status sweep,
	// the proxy relay and this hub's scan are control dials; a preview plane and a
	// firmware/theme upload are bulk and may be passed in the queue by a control
	// dial, so one slow stream never reads as a dead board to the ten-second tick.
	dial := orbnet.NewDialGate()
	// The sweep client's budget must sit above the gate's control queue budget
	// (1.5 s) or the client timeout fires first and a queue decline arrives as
	// a deadline — the silence lie ErrLaneBusy exists to prevent. 2 s is the
	// per-attempt grace orbnet's status retry already prices, and the sweep's
	// old 400 ms could never have heard a busy report at all.
	s.orb = orbnet.NewGatedClient(2*time.Second, dial, orbnet.ClassControl)
	s.device = orbnet.NewGatedClient(deviceTimeout, dial, orbnet.ClassControl)
	// The Themes face asks one question a device cannot answer alone: is the app on this
	// orb the same build as the container the hub would put on it? Containers is how the
	// answer gets its second half, and after S6 that copy is the library's, not a table of
	// two hard-coded names: whatever the resolved apps/ directory holds is what this hub
	// would send, so a first-party app an operator added is as comparable as the shipped
	// pair. A hub with no readable library leaves the face saying "cannot compare" rather
	// than "up to date" — the absence is the answer, not a bug to mask.
	s.device.Containers = func(slug string) ([]byte, error) { return s.lib.diskContainer(slug) }
	s.device.LibraryTheme = func(slug string) bool { return s.library().hasAppTheme(slug) }
	s.ota = orbnet.NewGatedClient(otaTimeout, dial, orbnet.ClassBulk)
	// The preview client streams ~100 KB planes from a single-task httpd that
	// can open the connection and then wedge mid-send-loop (45 s of zero
	// bytes, bench 2026-10-26, and every other dial to that orb starved behind
	// it). firstByte cuts a stall-before-first-byte, but it is priced against
	// what the device actually does BEFORE that first byte: h_sd_preview reads
	// the plane's extent, then the whole plane into PSRAM, and only then frames
	// its first chunk — so the header carries a complete card walk plus a
	// complete plane read. On a 32 GB card mounted at 20 MHz SPI with a dozen
	// themes on it, that walk alone runs past the 8 s this used to be pinned at,
	// and the hub cut every honest cold preview on every theme on the card. That
	// is the 2026-10-28 "nothing but question marks" report: not missing planes,
	// not a dead orb — a bound set below the device's own cold arithmetic. 30 s
	// keeps the wedge guard's teeth (a stalled send still dies inside previewTimeout
	// above) and stops charging a slow card with its own slowness.
	// Preempting: the page's queue asked for this plane, so its ticket cuts a
	// read-ahead dial in its way instead of waiting out the pass's plane or
	// editor region (seconds each, cold) behind it.
	s.preview = orbnet.NewGatedStreamClient(previewTimeout, 30*time.Second, dial, orbnet.ClassBulk).Preempting()
	// The warm client is the read-ahead pass's own transport: the stream shape
	// and first-byte patience s.preview has, under ClassBackground — the one
	// class the gate may interrupt when a deliberate page read wants the lane.
	// Every dial the pass dials rides this client, so every dial the pass dials
	// is, by construction, interruptible. theme.go's warmClients is the seam.
	s.warm = orbnet.NewGatedStreamClient(specListBudget, 30*time.Second, dial, orbnet.ClassBackground)
	s.gate = dial
	// Every orb dial this hub makes after this point is signed with this hub's own
	// pair whenever it has one (§4): the transport asks the pairing store, so the
	// doors that make pairs and the transport that spends them cannot disagree about
	// who this hub is. An orb the store has no row for is dialled unsigned, which is
	// how every hub without a pairing still behaves.
	orbnet.SetSigner(s.pairingFor)
	// The free identity question (launchprobe.go's lanProof), on the same client and the
	// same orb-shaped answer the liveness sweeper already pays for every remembered
	// address. Written as a closure over s rather than bound to the client directly
	// because main owns s.orb and may replace it; a bound method value would keep
	// dialling the client this line retired.
	//
	// The one retry is cheap insurance against a transient, not the protection it used
	// to be. The dial scheduler above (dial) is what now stops a status probe being
	// starved of a socket by a board busy streaming previews: it queues behind the
	// stream instead of losing its SYN to a full accept backlog. That removes the
	// systematic false-silence; a second dial still catches a one-off the queue cannot
	// (a rebind, a board mid-boot). A miss on both is a real silence and falls through
	// to the paid probe, which is the point — silence is grounds to ask, never to claim.
	s.lanDial = func(ip string) (*orbnet.Status, error) {
		st, err := s.orb.Status(ip)
		if err == nil {
			return st, nil
		}
		// A queue decline will still be a decline a pause later — the holder
		// is mid-transfer, not mid-boot. Return it now and let lanProof defer.
		if errors.Is(err, orbnet.ErrLaneBusy) {
			return nil, err
		}
		time.Sleep(lanProofRetryPause)
		return s.orb.Status(ip)
	}
	s.repoDir = repoDir

	// The library resolves once, here, after repoDir is known — the clone's tools/orb-manager
	// is the last rung and needs it. exeDir is where the shipped layout puts apps/ beside
	// orb-manager.exe, which is the case a double-click run has and no flag should need.
	exeDir := ""
	if exe, err := os.Executable(); err == nil {
		exeDir = filepath.Dir(exe)
	}
	userCfg, uerr := os.UserConfigDir()
	if uerr != nil {
		// Same fallback statePath() uses: a stripped HOME still gets a hub that starts,
		// and the rung it cannot offer is simply missing from the ladder.
		userCfg = ""
	}
	resolve := func() *Library {
		lib := resolveLibrary(strings.TrimSpace(libPath), strings.TrimSpace(libApps),
			strings.TrimSpace(libThemes), exeDir, userCfg, repoDir)
		// The compiled-in shelf is every library this hub reads, whatever rung answered:
		// it is what the hub ships, so it lists, it installs, and it is what the seed
		// copies from. The disk still wins where it holds a copy (library.go's appSource).
		lib.Builtin = shippedLib
		return lib
	}
	s.lib = resolve()
	// The compiled-in shelf seeds the user's own library (seed.go) for each kind no flag,
	// executable-side library or clone answers, and the ladder resolves again so that rung,
	// now present, is the one the hub reads. The pass also runs when the shelf names closed
	// apps even if it carries nothing to seed: a hub that got newer than the files it seeded
	// reclaims them the same startup it said its closed set (§11.4).
	if kinds := seedKinds(s.lib); userCfg != "" &&
		(len(kinds) > 0 || len(closedSlugs(shippedLib)) > 0) {
		lines, err := seedUserLibrary(shippedLib, filepath.Join(userCfg, "orb-manager"), kinds)
		for _, l := range lines {
			log.Printf("orb-manager: %s", l)
		}
		if err != nil {
			log.Printf("orb-manager: %v", err)
		}
		s.lib = resolve()
	}
	s.noAutoInstall = noAutoInstall || noAutoSeedAlias
	if onlyOrb = strings.TrimSpace(onlyOrb); onlyOrb != "" {
		mac, why := orbmdns.CanonicalMAC(onlyOrb)
		if why != "" {
			log.Fatalf("orb-manager: -only-orb %q is not a MAC: %s", onlyOrb, why)
		}
		s.onlyOrb = mac
		log.Printf("orb-manager: development hub for %s only; every other orb is left to its own hub", mac)
	}
	for _, l := range s.lib.LibStatusLines() {
		log.Printf("orb-manager: %s", l)
	}
	// The built-in layer's closed set, said once (docs/specs/vendored-shelf-design.md §11.3).
	// An operator who cannot find weather.orbapp on disk should read why in the line the hub
	// already wrote at startup rather than dig through a manifest.
	closed := []string{}
	for slug := range closedSlugs(shippedLib) {
		closed = append(closed, slug)
	}
	slices.Sort(closed)
	if len(closed) == 0 {
		log.Printf("orb-manager: the shelf closes no apps, so every app it carries seeds to disk and stays removable")
	} else {
		log.Printf("orb-manager: the shelf ships %s built in only: no file on disk, no way to lose them from the library", strings.Join(closed, ", "))
	}

	// The dial port is validated here rather than at first use, so a typo surfaces as
	// a startup message instead of as every orb timing out. This reads the flag itself
	// rather than asking net.LookupPort: a service name in -orb-port was never the bench
	// setting the flag describes, and the flag's own help says a number: from 1 to 65535,
	// and nothing else.
	if orbPort == "" {
		orbPort = "80"
	}
	if n, err := strconv.Atoi(orbPort); err != nil || n < 1 || n > 65535 {
		log.Fatalf("orb-manager: -orb-port %q is not a TCP port: want a number from 1 to 65535", orbPort)
	}
	s.orb.DevicePort = orbPort
	s.device.DevicePort = orbPort
	s.ota.DevicePort = orbPort
	s.preview.DevicePort = orbPort
	if orbPort != "80" {
		log.Printf("orb-manager: dialing orbs on port %s (the device's own httpd uses 80; this is a bench setting)", orbPort)
	}

	// Remembered before the first request is served: an operator who found their orb
	// last session should not have to type its address into this one, and the proxy
	// will not dial an address the hub has not learned.
	if n := s.armState(); n > 0 {
		log.Printf("orb-manager: remembered %d orb address(es) from a previous run", n)
	} else if s.stateErr != nil {
		log.Printf("orb-manager: orb address history unavailable (%v); starting with none remembered", s.stateErr)
	}

	// Discovery starts before the first request is served, so the Manage card has
	// something to show on the open-orb path and the operator never types an
	// address the LAN already announced. A failure here is a line in the log and an
	// empty list with a reason: the hub still flashes, still themes, still manages.
	listenCtx, stopListen := context.WithCancel(context.Background())
	defer stopListen()
	s.startListening(listenCtx)

	// SA1 step 3: the design site's doors are shut for good. Steps 1 and 2 took the page's
	// faces and the store, the Updates list and the release check; this one takes the import,
	// the link, the inbox, Upload and the asset doors, and the -site flag with them. What
	// listens is discovery, and what is dialed is what the owner named — no account, no
	// catalog and no release check behind any of it.

	// The cable half of the one list (roster.go). Enabled here rather than in newHub so
	// the suite never pays for a sysfs read, and watched on the same shutdown as
	// discovery: a plug-in reaches an open stream inside half the sweep TTL instead of
	// waiting for an mDNS packet that a cable-only board will never send.
	s.enableCables(s.scopedSweep(hostCableSweep), s.wakeOrbs)
	// The free cable read rides the same sweep and the same shutdown: a board on a
	// lead becomes a card here rather than by waiting for a packet it will never send
	// or paying for a reboot it does not need. cableproof.go is the whole argument.
	s.enableCableProof()
	cableCtx, stopCables := context.WithCancel(context.Background())
	defer stopCables()
	// quit stands these loops down BEFORE it waits on anything, so it must be able
	// to reach the cancel: the deferred one above only runs when main returns, and
	// main returns only after quit has already waited out the shelter.
	s.stopCables = stopCables
	s.startCableLoops(cableCtx, probeCablesOnLaunch)

	// The liveness verdicts Forget is gated on (liveness.go). The probe is the same
	// status fetch the post-flash watch uses — one GET, orb-shaped answer or nothing —
	// and it is wired here rather than in newHub so the suite never dials a LAN. The
	// sweeper shares the cable context's shutdown for the same reason the cable watcher
	// does: both exist to keep an open card current, and both are pointless without one.
	//
	// The body is not discarded. Every ten seconds and once at launch this hub already
	// pays for a full /api/v1/status from every remembered address; fw, state and the
	// board's own name come back in it, and the tile used to wait up to a full announce
	// interval for facts it was already holding. Throwing them away was the bug;
	// foldProbeStatus is the ten lines that stopped it. A dial renews facts, never the
	// presence clock — the Forget gate still reads announces only.
	// probePre is the same status read under the page's preempt mark: it cuts the hub's own
	// background work (the read-ahead pass) off the lane instead of queueing behind it.
	probePre := s.orb.Preempting()
	s.live.probe = func(ip string) (bool, bool) {
		st, err := s.orb.Status(ip)
		// The tile's present tense outranks the hub's insurance. A sweep declined busy while
		// the address has no fresh verdict asks once more and cuts a background holder: the
		// bench's factory-reset orb read "checking" for minutes because every sweep dial
		// queued behind the read-ahead pass walking a board that had gone (v1.9.16d, M7).
		if err != nil && errors.Is(err, orbnet.ErrLaneBusy) {
			if _, known := s.live.verdict(ip, time.Now()); !known {
				st, err = probePre.Status(ip)
			}
		}
		if err != nil {
			// The hub's own bus is mid-transfer with this orb. The dial never
			// reached the wire, so this tick files nothing and keeps the last
			// verdict: silence is the absence of an answer, and a queue
			// decline is the presence of the hub's own traffic on that lane.
			if errors.Is(err, orbnet.ErrLaneBusy) {
				alive, _ := s.live.verdict(ip, time.Now())
				return alive, false
			}
			// A board on a lead that stops answering the door it used to answer is the
			// only free sign that something was written to it without the hub's
			// knowledge. Silence is not a verdict — a boot-loop and a loose cable look
			// identical to a reflash — so it buys no claim about the board. It buys one
			// question, and that question is what makes the button unnecessary for a
			// plugged-in board reflashed by ESP-IDF. See noteWiredSilence.
			s.noteWiredSilence(ip)
			return false, true
		}
		// An orb that answers this door has just told the hub, in its own eFuse MAC, that
		// it is an orb running gorb-os. That is the same fact a probe buys with a reboot,
		// and the hub already paid for the dial to answer the Forget gate, so the identity
		// cache takes it: a board the network can see is never aged into a reset by the
		// TTL. Only the clock moves, never the provenance (identityCache.corroborate).
		if port, saved := s.identities.corroborate(st.MAC, time.Now()); saved {
			log.Printf("orb-manager: %s still answers as an orb, so %s keeps its verdict without a reset",
				st.MAC, port)
		}
		// The board is back and speaking. Whatever it was doing — an install it rebooted to
		// apply, a re-enumeration that cost it its cached entry — is over, so the silence
		// excuse the theme doors armed is retired here rather than left to run out. A later
		// silence with no install behind it is then judged on its own merits, which is the
		// only way the wired-reflash detection stays alive after the false alarm this one
		// would otherwise cause on every install.
		s.clearSelfReboot(st.MAC)
		s.clearReset(ip)
		s.foldProbeStatus(ip, st)
		return true, true
	}
	go s.probeLiveness(cableCtx)
	// SA1 step 3: the site inbox's minute loop (H3) is gone with the inbox itself; cableCtx
	// now carries the liveness probe and nothing else that talks to anyone.
	// The sweeper's verdict doubles as the read-ahead's starting gun: a board the
	// hub just watched answer for the first time (boot, wake, join) gets its card
	// learned before any page presses it, so the Themes face opens warm. It is a
	// goroutine because the kick's card walk is exactly the seconds-long read the
	// sweep worker must not spend its next tick waiting on, and it is capped
	// hub-wide inside warmSpeculative so a fleet boot is a queue, not a stampede.
	s.live.onLive = func(ip string) { go s.warmSpeculative(ip, false) }
	// Once at startup, before the first card is worth looking at: the file already says
	// which boards the hub knows, and this turns those addresses into answers.
	go s.probeNow(cableCtx)

	// Firmware is settled before anything is served: an Onboard card that would
	// flash nothing is worse than a hub that refuses to start.
	if err := s.startFirmware(strings.TrimSpace(fwPath), allowForeignFirmware); err != nil {
		log.Fatalf("orb-manager: %v", err)
	}

	mux := http.NewServeMux()
	s.routes(mux)

	log.Printf("orb-manager %s on %s (firmware: %s)", version, url, s.firmwareName())

	srv := &http.Server{Handler: s.log(s.controlHostGuard(mux))}
	// The editor listener rides along: same logging (its refusals are the interesting
	// lines in a debug session), its own Server so quit can close both, and its own
	// goroutine because the control Serve below is the call that blocks. A failure to
	// serve it is fatal on purpose — a hub whose editors are unreachable is half a hub,
	// and silently serving one listener is how that half goes unnoticed.
	s.editorSrv = &http.Server{Handler: s.log(s.editorHandler())}
	go func() {
		if err := s.editorSrv.Serve(eln); err != nil && err != http.ErrServerClosed {
			log.Printf("orb-manager: editor listener: %v", err)
			s.quit(srv)
		}
	}()
	log.Printf("orb-manager: editors on %s, per app (e.g. %s)", editorURL, s.editorOrigin("clock"))
	browser = strings.TrimSpace(browser)
	switch {
	case noWindow:
		log.Printf("orb-manager: headless - open %s in a browser", url)
	case strings.EqualFold(browser, browserSentinel):
		// --browser=browser: the pre-app-window behaviour, a plain tab in the
		// default browser, kept for the devtools and profile it brings along.
		go openBrowser(url)
	default:
		// App-window mode is the one mode that promises to exit with its window,
		// so it is the one mode that arms the belt: when no watcher can see that
		// window, the page's own traffic decides, and this is the clock it reads.
		// --no-window and --browser=browser make no such promise and go unwired.
		pageGoneProbe = s.pageQuiet
		w, err := startAppWindow(url, browser)
		if err != nil {
			// No Chromium, an unreadable profile dir, or an exec failure: the
			// hub is still a web app, so degrade to the old default-browser
			// path rather than refusing to serve.
			log.Printf("orb-manager: app window unavailable (%v); falling back to the default browser", err)
			go openBrowser(url)
		} else {
			s.closeAppBrowser = w.closeBrowser
			done := w.done
			go func() {
				// launchAppWindow already said why the window is gone. Closing
				// it must not pull the wire out from under a live flash, so this
				// goes through the same guarded quit the interrupt path uses.
				<-done
				s.quit(srv)
			}()
		}
	}
	s.watchSignals(srv)

	if err := s.serveUntilQuit(srv, ln); err != nil {
		log.Fatalf("listen: %v", err)
	}
}

// serveUntilQuit serves srv on ln and, once a quit has closed it, waits for that quit
// to finish before returning. srv.Shutdown makes Serve return at once, so a main that
// returned there ended the process while quit was still in Shutdown: the editor
// listener, the final state save and the browser close after it never ran. Windows
// and Linux hid the lost close (Chrome exits with its last window); on macOS the
// hub's Chrome stayed in the Dock after every quit (a Mac owner's report, v1.9.16, 2026-12-05).
func (s *Server) serveUntilQuit(srv *http.Server, ln net.Listener) error {
	if err := srv.Serve(ln); err != http.ErrServerClosed {
		return err
	}
	<-s.quitDoneCh()
	return nil
}

// quitDoneCh is the channel quit closes when it is done.
func (s *Server) quitDoneCh() chan struct{} {
	s.quitInit.Do(func() { s.quitDone = make(chan struct{}) })
	return s.quitDone
}

// opQuitBudget bounds how long a quit waits for a live FLASH WRITE to land on its
// feet. A full-manifest flash writes the 1.85 MB art partition too, so minutes
// is the right order; past it a wedged operation must not make the hub unquittable.
const opQuitBudget = 5 * time.Minute

// quietQuitBudget bounds how long a quit shelters a cancelled read or round-trip
// (identify, cmd, console, theme) while it walks out. Well-behaved ones land in a
// read-timeout tick; a wedged one — a serial driver stuck on a board that vanished
// mid-command — gets this and no more, because ending it mid-byte cannot hurt the
// board. A reader's own budget (40 s for a cmd) is no help here: the stall lives
// below the context, in an open or close that ignores it, and bench logs from
// 2026-10-26 show a cmd holding quit for the full opQuitBudget this way.
var quietQuitBudget = 10 * time.Second

// startCableLoops starts the background cable work on cableCtx: the watcher tick, one
// free read before that tick, and the launch identify. It is main's, split out so the
// suite can start a hub's loops exactly as a launch does. probeCablesOnLaunch is the
// -probe-cables flag, and false is a promise about the serial ports, not only about
// the launch sweep: the watcher keeps enumerating (sysfs, no open), and every door
// that would open a lead unasked stands down (mayTouchCablesUnasked).
func (s *Server) startCableLoops(cableCtx context.Context, probeCablesOnLaunch bool) {
	s.cablesHandsOff = !probeCablesOnLaunch
	go s.watchCables(cableCtx)
	// Once before the first tick, so a hub started with a cable already in it is not
	// three minutes late to its own bench.
	go s.proveCables(cableCtx)
	// And the paid question, once, before the card is believed (launchprobe.go). The
	// free read above can only ever say a board IS an orb: it is a PING, and a PING
	// that says nothing is indistinguishable from an asleep orb. Only a reboot reads
	// the bootloader and can say a board on this lead is running something else, which
	// is the fact the descriptor cannot supply and the one a reflash invalidates.
	if probeCablesOnLaunch {
		go s.probeCablesAtLaunch(cableCtx)
	}
}

// mayTouchCablesUnasked reports whether the hub may open a serial lead on its own,
// with no press behind it. -probe-cables=false says no to all of them: the 2026-11-19
// bench ran that way and a PING still opened Bronze's lead eight seconds after start,
// which on USB-Serial-JTAG is a DTR/RTS edge, and left it in ROM download mode.
func (s *Server) mayTouchCablesUnasked() bool { return !s.cablesHandsOff }

// quit releases the listener. Window-close and Ctrl-C both land here. The order is
// the point: srv.Shutdown waits a bounded 3 s and then returns, and main returning
// ends the process — which mid-write is exactly how an orb is left half-flashed.
// So only kinds that write flash are sheltered, and for the full budget. Everything
// else is cancelled first and given quietQuitBudget to leave on its own: a hub that
// a harmless PING can hold hostage for five minutes is a hub that trains the
// operator to kill it with the task manager, mid-flash, which is worse than any
// half-command the cancel could cost.
func (s *Server) quit(srv *http.Server) {
	// Said last, after the browser is closed: main is waiting on it (serveUntilQuit).
	defer s.quitEnd.Do(func() { close(s.quitDoneCh()) })
	// Stand the sweeps down first. The launch probe and the cable-proof loop both
	// re-arm fresh serial operations every pass, so a quit that waits on them
	// without closing their context is waiting on a queue that refills: the bench
	// saw one lonely board take eight hard resets in eleven minutes while a Ctrl-C
	// sat in the shelter, and a wedged eeprom.OpenPort on a flapping board then
	// holds waitWhere past its visible budget with the op's own cancel unable to
	// reach a syscall that ignores it. Closing cableCtx ends the loops and cancels
	// the in-flight op through its parent, so the drains below see a finite queue.
	// It is idempotent, and quit runs from two paths (browser window and signal).
	if s.stopCables != nil {
		s.stopCables()
	}
	quiet := func(o *op) bool { return !o.Kind.writesFlash() }
	if live := s.ops.cancelWhere(quiet); len(live) > 0 {
		log.Printf("orb-manager: quit cancelled %d read/round-trip operation(s): %s", len(live), opSummary(live))
	}
	ctx, cancel := context.WithTimeout(context.Background(), quietQuitBudget)
	defer cancel()
	if err := s.ops.waitWhere(ctx, quiet); err != nil {
		if wedged := s.ops.runningWhere(quiet); len(wedged) > 0 {
			log.Printf("orb-manager: quitting over %d wedged read(s) after %s (%s) - none of them writes flash",
				len(wedged), quietQuitBudget, opSummary(wedged))
		}
	}
	if live := s.ops.runningWhere((*op).writesFlashByKind); len(live) > 0 {
		log.Printf("orb-manager: %d flash write(s) live (%s); waiting up to %s for them to finish - interrupt again to cancel and quit",
			len(live), opSummary(live), opQuitBudget)
		ctx, cancel := context.WithTimeout(context.Background(), opQuitBudget)
		defer cancel()
		if err := s.ops.waitWhere(ctx, (*op).writesFlashByKind); err != nil {
			log.Printf("orb-manager: %d operation(s) still live after %s; quitting anyway",
				len(s.ops.running()), opQuitBudget)
		}
	}
	ctx3, cancel3 := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel3()
	_ = srv.Shutdown(ctx3)
	// The editor listener closes on the same clock and for the same reason: a long-lived
	// keep-alive is a page that can still send one request, and after this point its
	// credential and its routes are on their way out anyway.
	if s.editorSrv != nil {
		_ = s.editorSrv.Shutdown(ctx3)
	}
	// One final save on the guarded path. Every mutation saves as it lands, but a
	// quit is the last write that matters: the lonely mark set a second ago by an
	// erase whose stream this very shutdown interrupted must be in the file before
	// the process is gone, or the board the operator just ended is an orb again on
	// the next launch (see handleLonely's order note). Cheap when nothing moved.
	s.saveState()
	// Last, the hub's own browser: after the state is safe, so a browser slow to
	// quit can never cost the save.
	if s.closeAppBrowser != nil {
		s.closeAppBrowser()
	}
}

// writesFlashByKind is op.writesFlash in method-value shape, so it can be passed
// as a runningWhere/cancelWhere predicate without an allocating closure at call.
func (o *op) writesFlashByKind() bool { return o.Kind.writesFlash() }

// watchSignals makes Ctrl-C mean "quit when nothing is writing", and a second
// interrupt mean "cancel what is writing and quit now". The first interrupt does
// not kill a flash; the second one cancels it between blocks and lets the process
// end with the flasher's own cleanup run, not with the process yanked mid-write.
//
// Two rules shape the goroutine. SIGTERM is caught beside SIGINT: it is what a
// WSL shutdown, a systemd stop and a plain `kill` send, and left to the default
// disposition it ended the process mid-write with no quit and no state save — an
// erased board came back as an orb on the next launch because the lonely mark
// never reached the file (bench, 2026-10-28). And the second signal is raced
// against quit rather than read after it: the old shape parked the goroutine
// inside s.quit, so the interrupt that was supposed to cut a wedged five-minute
// shelter short only landed in the channel's buffer and went unread. The process
// that "sometimes does not terminate" was this handler, not the registry.
func (s *Server) watchSignals(srv *http.Server) {
	ch := make(chan os.Signal, 2)
	signal.Notify(ch, os.Interrupt, syscall.SIGTERM)
	go func() {
		<-ch
		done := make(chan struct{})
		go func() {
			s.quit(srv)
			close(done)
		}()
		select {
		case <-done:
			// The guarded walk-out finished; main returns through the closed
			// listener and the deferred stopCables is already a formality.
			return
		case <-ch:
			if live := s.ops.cancelAll(); len(live) > 0 {
				log.Printf("orb-manager: forced quit - cancelled %d operation(s): %s", len(live), opSummary(live))
			}
			// The forced path saves before the hard exit: same reason SIGTERM is
			// caught above — a state file behind the process is a fleet rebuilt
			// wrong on the next launch.
			s.saveState()
			if s.closeAppBrowser != nil {
				s.closeAppBrowser()
			}
			os.Exit(1)
		}
	}()
}

// opSummary names the live operations for a log line.
func opSummary(ops []*op) string {
	parts := make([]string, 0, len(ops))
	for _, o := range ops {
		parts = append(parts, fmt.Sprintf("%s:%s", o.Kind, o.Port))
	}
	return strings.Join(parts, ", ")
}

// bindHub listens on addr and returns the listener and the URL to hand a browser.
// It used to fall back to an ephemeral port when addr was taken, "so a second hub
// instance opens its own window" — which is exactly how two hubs came to dial one
// orb (instance.go). This process already holds the one-hub lock, so whatever
// holds addr is not a hub this build knows about: an older hub binary that never
// took the lock, or another program. Either way the answer is to stop, not to
// start beside it.
func bindHub(addr string) (net.Listener, string) {
	ln, err := net.Listen("tcp", addr)
	if err != nil {
		log.Fatalf("orb-manager: cannot listen on %s: %v\n  If an older orb-manager is still running there, stop it; "+
			"two hubs must never run at once. If another program owns the port, pass -addr.", addr, err)
	}
	return ln, "http://" + ln.Addr().String()
}

// boundPort is the numeric port a bound listener actually got, which is what an origin
// string and a CSP need (an ephemeral bind makes the flag's port a guess).
func boundPort(ln net.Listener) int {
	if t, ok := ln.Addr().(*net.TCPAddr); ok && t.Port > 0 {
		return t.Port
	}
	return 0
}

// detectRepoDir locates the gorb-os clone root so the manager finds build/ and
// the embedded Theme Editor's source without the user pointing at them.
//
// git answers this exactly, and cheaply, wherever git exists. It is not
// installed on every machine that will run this: a Windows box that only ever
// flashed through WSL has no git on PATH, and the old fallback of "just use the
// working directory" then handed the hub tools/orb-manager as the clone root, so
// the Theme Editor 404'd and the build plan came back missing. Falling back to a walk
// up from a real marker is what makes the same binary work there.
func detectRepoDir() string {
	if out, err := exec.Command("git", "rev-parse", "--show-toplevel").Output(); err == nil {
		if top := strings.TrimSpace(string(out)); top != "" {
			return top
		}
	}
	var starts []string
	if cwd, err := os.Getwd(); err == nil {
		starts = append(starts, cwd)
	}
	// The binary itself is a second vantage: double-clicking orb-manager.exe out
	// of the clone is a normal way to start it, and then cwd is wherever Windows
	// decided to launch it from.
	if exe, err := os.Executable(); err == nil {
		starts = append(starts, filepath.Dir(exe))
	}
	for _, s := range starts {
		if dir := repoFrom(s); dir != "" {
			return dir
		}
	}
	return ""
}

// repoMarkerRel is the file that says "this directory is the gorb-os clone": the
// hub's own module file, which every clone carries and nothing moves. (It was the
// Theme Editor's entry page until D43 moved the editor into the clock app.)
func repoMarkerRel() string { return filepath.Join("tools", "orb-manager", "go.mod") }

// repoFrom walks up from start until it finds the clone marker, returning "" if
// the whole chain has none.
func repoFrom(start string) string {
	marker := repoMarkerRel()
	for dir := filepath.Clean(start); ; {
		if fileExists(filepath.Join(dir, marker)) {
			return dir
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			return ""
		}
		dir = parent
	}
}

func orElse(s, alt string) string {
	if s == "" {
		return alt
	}
	return s
}

func (s *Server) log(h http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// The page-traffic witness, stamped before the handler so a long stream
		// counts as the live page it is. Only inbound HTTP arrives here: the orb
		// never calls back, so nothing but a browser with this hub open can move
		// this clock. See watchPageGone in window.go.
		asked := time.Now()
		s.pageAskedAt.Store(&asked)
		start := time.Now()
		h.ServeHTTP(w, r)
		if !strings.HasPrefix(r.URL.Path, "/web/") {
			log.Printf("%s %s -> %s", r.Method, r.URL.Path, time.Since(start).Round(time.Millisecond))
		}
	})
}

// pageQuiet reports how long the hub has heard nothing from a browser, or zero
// when nothing has ever arrived. Zero is deliberately not "forever": silence
// whose start was never witnessed is not evidence a window closed, and the belt
// stays out until it can watch the silence begin.
//
// The subtraction runs on the stored time's monotonic reading, and a witnessed
// request that the monotonic clock has not yet aged (same tick) reports a nanosecond
// rather than zero: zero means "never asked", and that stop is not true one line
// after a request arrived.
func (s *Server) pageQuiet() time.Duration {
	t := s.pageAskedAt.Load()
	if t == nil {
		return 0
	}
	if q := time.Since(*t); q > 0 {
		return q
	}
	return time.Nanosecond
}

// noStoreCache marks every embedded asset with Cache-Control: no-cache: always
// revalidate, serve from cache only on the browser's 304. FileServer answers a
// conditional GET on an embedded file, so the revalidation itself is a header
// round-trip, not a body.
func noStoreCache(h http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-cache")
		h.ServeHTTP(w, r)
	})
}

func (s *Server) routes(mux *http.ServeMux) {
	sub, err := fs.Sub(webFS, "web")
	if err != nil {
		log.Fatalf("embed web: %v", err)
	}
	// Static assets only. The document itself comes from handleIndex, which is the
	// one place that knows this launch's token.
	//
	// no-cache on every asset, not just the document: FileServer sends an embedded
	// file with no validator a browser can cheaply re-ask about, so the default is
	// a heuristic fresh copy that survives a hub rebuild — a stale app.js then
	// paints an older card and silently never calls the routes the new one added
	// (observed 2026-10-26: a Theme card with shipped planes requested no preview
	// at all, because the page running it predated the plane code). The assets are
	// a localhost fetch of ~130 KB; revalidating per load costs nothing measurable.
	mux.Handle("/web/", http.StripPrefix("/web/",
		noStoreCache(http.FileServer(http.FS(sub)))))
	mux.HandleFunc("/", s.handleIndex)

	mux.HandleFunc("/api/status", s.json(s.hello))
	// The library listing (S6, plan §1). Read-only, so it sits with the other token-free
	// reads: the Library pane cannot open at all on a page whose fetches lack a token, and
	// a listing of what the hub could seed leaks nothing worth gating — the bytes
	// themselves stay behind the upload doors.
	mux.HandleFunc("/api/library", s.json(s.h_library))
	// The seed press writes to a board, so it stands behind the launch token like every
	// other hand on a device. It streams NDJSON and so registers raw, not through s.json.
	mux.Handle("/api/library/install", s.requireControl(http.HandlerFunc(s.h_libraryInstall)))
	// Where a chip is answering right now, by MAC. Provisioning reboots the board twice and
	// the DHCP lease can move between the handshake and the moment the operator presses "Open
	// this orb"; the address that dialog has been holding is then a stale pointer. The MAC is
	// the stable handle, so the page asks the fleet this question instead of trusting the lease.
	mux.Handle("/api/orb/where", s.requireControl(http.HandlerFunc(s.h_orbWhere)))
	mux.Handle("/api/library/rm", s.requireControl(http.HandlerFunc(s.h_libraryRm)))
	// D38's filing door: one shelf file onto one card (apps stop at the card; a theme
	// push is the store the device's own door queues). It writes a board, so the token.
	mux.Handle("/api/library/push", s.requireControl(http.HandlerFunc(s.h_libraryPush)))
	// The browser file door, hub side (S6 §4): parse locally, keep optionally, install
	// through the device's own upload. It mutates a board, so it takes the token.
	mux.Handle("/api/apps/import", s.requireControl(http.HandlerFunc(s.h_appsImport)))
	mux.HandleFunc("/api/ports", s.handlePorts) // cached identity rides along, never a probe
	mux.HandleFunc("/api/build", s.json(s.describeFirmware))
	mux.HandleFunc("/api/ops", s.handleOps)
	mux.Handle("/api/orb/allow", s.requireControl(http.HandlerFunc(s.handleAllowIP)))
	mux.Handle("/api/orb/forget", s.requireControl(http.HandlerFunc(s.handleForgetIP)))
	// The typed-address door and the OTA door (adopt.go). Both mutate the hub's
	// willingness to dial, so both stand behind the launch token like every
	// other hand on the grant set.
	mux.Handle("/api/orb/add", s.requireControl(http.HandlerFunc(s.handleOrbAdd)))
	mux.Handle("/api/orb/update", s.requireControl(http.HandlerFunc(s.handleOrbUpdate)))
	// The push's shadow: a read of the hub's own tracker, answered while the
	// update POST is still open, because the orb cannot answer anything mid-flash.
	mux.Handle("/api/orb/update/progress", s.requireControl(http.HandlerFunc(s.handleOrbUpdateProgress)))
	mux.HandleFunc("/api/orb/known", s.handleRememberedIP)

	// Discovery. The list is a read of what the hub overheard, so it is unguarded
	// like /api/ports; asking the LAN again is not an action this hub takes. The
	// candidate list is a record of what arrived unasked, and the proxy still
	// decides with grants: nothing here is a dial queue.
	mux.HandleFunc("/api/orbs", s.handleDiscovered)

	// The same list, pushed: opened once by the page, held until the page goes, and
	// answered again whenever a check-in changes what the card says. Unguarded like the
	// read, and for the same reason — every frame is a byte for byte copy of what that
	// read answers, so a token here would protect nothing the poll left open while
	// costing the reconnect path its header. It costs a held goroutine per connection,
	// which is why the bind stays loopback by default and the remote bind is opt-in
	// behind a warning; a page that stops reading is dropped by the write failing, not
	// by a queue growing.
	mux.HandleFunc("/api/orbs/stream", s.handleOrbsStream)

	// The fleet: who the hub thinks is behind the addresses it will dial. The read is
	// unguarded like the candidate list; the writes change what a later credential is
	// keyed to, so they carry the token and the origin check.
	mux.HandleFunc("/api/fleet", s.handleFleet)
	// S5 deleted POST /api/orb/seed and the join-time auto-seed with it: library files
	// reached a card the way every third-party file does — the operator copied them onto
	// it, and the drop-zone Install button on the Apps face filed them. S6 (§2) puts the
	// join-time seed back, and the answer it sends is the resolved library's listing
	// rather than a build-time table of two names. What the hub never stops keeping is
	// the answer to "is the card current", which the same library now answers.

	mux.Handle("/api/fleet/set", s.requireControl(http.HandlerFunc(s.handleFleetSet)))
	mux.Handle("/api/fleet/forget", s.requireControl(http.HandlerFunc(s.handleFleetForget)))

	// Theme management for the Manage card. Each of these dials the orb itself, so
	// each passes the same learned-address gate the proxy uses, and each names a
	// route main/net/orb_net.c actually registers. They are separate endpoints rather
	// than /orb/ forwards so the theme name is checked before a byte leaves the box,
	// and so the orb `id` that docs/history/theme-identity-plan.md adds later has exactly one
	// module to land in (internal/orbnet/themes.go).
	mux.Handle("/api/theme/list", s.requireControl(http.HandlerFunc(s.handleThemeList)))
	// D37: the Themes face's app chooser. A read, so it takes ?ip= like its
	// send-status neighbour and passes the same learned-address gate, and it is what
	// lets a theme-aware app with zero themes on the card still get a pane.
	mux.Handle("/api/theme/apps", s.requireControl(http.HandlerFunc(s.handleThemeApps)))
	mux.Handle("/api/theme/install", s.requireControl(http.HandlerFunc(s.handleThemeInstall)))
	mux.Handle("/api/theme/delete", s.requireControl(http.HandlerFunc(s.handleThemeDelete)))
	mux.Handle("/api/theme/rescan", s.requireControl(http.HandlerFunc(s.handleThemeRescan)))
	// The preview plane, byte-for-byte from the card. A read like /api/v1/fb: one
	// GET, nothing written, and the same learned-address and theme-id gates as the
	// calls beside it.
	mux.Handle("/api/theme/preview", s.requireControl(http.HandlerFunc(s.handleThemePreview)))
	// A shelf theme's own preview, read off the hub's disk rather than relayed from a
	// card: same bytes, same shape, no orb involved. GET, read-only, nothing written.
	mux.Handle("/api/theme/shelf-preview", s.requireControl(http.HandlerFunc(s.handleThemeShelfPreview)))
	mux.Handle("/api/theme/design", s.requireControl(http.HandlerFunc(s.handleThemeDesign)))
	mux.Handle("/api/theme/upload", s.requireControl(http.HandlerFunc(s.handleThemeUpload)))
	// The confirmed answer to a duplicate: spend the device's one-shot commit token
	// so the replace costs an empty POST instead of a second full upload.
	mux.Handle("/api/theme/commit", s.requireControl(http.HandlerFunc(s.handleThemeCommit)))
	// The live witness of a send in flight — read-only, cheap, and the reason the
	// upload button no longer has to sit there saying nothing while megabytes move.
	mux.Handle("/api/theme/upload-status", s.requireControl(http.HandlerFunc(s.handleThemeSendStatus)))
	// The read-ahead pass: the page's word for "fill the card's answers before
	// the next press". It dials through the same lane in the same serial order
	// the page's own queue obeys, and POSTing it again while one runs is free.
	mux.Handle("/api/theme/warm", s.requireControl(http.HandlerFunc(s.handleThemeWarm)))
	// The pass's progress, for the page's quiet line. A read, so it takes ?ip=
	// and dials nothing itself, ever.
	mux.Handle("/api/theme/warm-status", s.requireControl(http.HandlerFunc(s.handleThemeWarmStatus)))
	// The stem a download should carry: the pair-hash answered server-side for a
	// composer window whose browser withheld crypto.subtle (any http:// non-localhost
	// origin). Read-only, dials nothing — see handleThemeStem in theme.go.
	mux.Handle("/api/theme/stem", s.requireControl(http.HandlerFunc(s.handleThemeStem)))

	// Everything below changes something: it resets a chip, writes a flash, drives
	// the device, or puts a file in the repo. requireControl is the whole reason a
	// page the operator never opened cannot do those things from a browser that
	// can already reach this port. See security.go.
	mux.Handle("/api/firmware", s.requireControl(http.HandlerFunc(s.handleFirmwareUpload)))
	mux.Handle("/api/firmware/reset", s.requireControl(http.HandlerFunc(s.handleFirmwareReset)))
	mux.Handle("/api/flash", s.requireControl(http.HandlerFunc(s.handleFlash))) // streaming, not s.json
	// There is no /api/wipe on this hub. The page's one end-of-orb-life door is
	// the lonely write below: it wipes the same settings a chip erase wiped, and
	// leaves a board that boots and explains itself instead of a blank chip
	// boot-looping its port. The ROM erase lives in the headless CLI.
	// The lonely image — the one destructive write the page offers, and the
	// same class of write: it ends a board's orb life and takes the fleet row,
	// the name and every credential with it. Same guard, same streaming
	// contract, its own typed word.
	mux.Handle("/api/lonely", s.requireControl(http.HandlerFunc(s.handleLonely)))
	// Cancellation and live-operation state. Cancel stops the flash at its next
	// block boundary; /api/ops says which cable is busy with what, which a
	// process-wide flag could never answer once two orbs shared a bench.
	mux.Handle("/api/flash/cancel", s.requireControl(http.HandlerFunc(s.handleCancel)))
	mux.Handle("/api/watch", s.requireControl(http.HandlerFunc(s.handleWatch)))         // streaming post-flash probe
	mux.Handle("/api/provision", s.requireControl(http.HandlerFunc(s.handleProvision))) // streaming wired-provisioning round-trip
	// Generic serial command door (name/scan/mode/reset/ping) on a configured orb:
	// the wired twin of the fleet card's write, for a board with no reachable address.
	mux.Handle("/api/orb/cmd", s.requireControl(http.HandlerFunc(s.handleOrbCmd)))
	// The pairing doors (pairing.go, §3): who this hub is paired with, how a pairing
	// starts over the LAN or down a held cable, and how a code in flight is followed.
	// All of them are this hub's own calls to the device, signed with its own pair —
	// not part of the page's proxy, and so not in the proxy's allowlist either: the
	// proxy answers /pair/* and /keys with not_over_proxy precisely because the
	// answer to those is the hub's identity, not the page's. Forgetting a caller and
	// minting a key are the orb's own settings page's (POST /api/orb/paired/remove
	// and /api/orb/keys were removed in v1.9.15; both now answer 404).
	mux.Handle("/api/orb/paired", s.requireControl(http.HandlerFunc(s.h_orbPaired)))
	mux.Handle("/api/orb/pair", s.requireControl(http.HandlerFunc(s.h_orbPair)))
	mux.Handle("/api/orb/pair/status", s.requireControl(http.HandlerFunc(s.h_orbPairStatus)))
	// Which way the Reset dialog's settings reset travels: the LAN K2b ask when the
	// orb is paired and answers, the cable otherwise (resetpath.go, F15).
	mux.Handle("/api/orb/reset/path", s.requireControl(http.HandlerFunc(s.h_orbResetPath)))
	// Read-only USB console: a port operation, because holding the cable to read it
	// must exclude a flash for the same reason writing one does.
	mux.Handle("/api/console", s.requireControl(http.HandlerFunc(s.handleConsole)))

	// Same-origin proxy for the orb's device API. The browser only ever talks
	// to us; we reach the orb. This is what the missing CORS headers force.
	// Guarded like the rest: half of the device API it exposes writes to the orb
	// (/wifi/join, /config, /reboot), and the page driving it is served by us.
	mux.Handle("/orb/", s.requireControl(http.HandlerFunc(s.proxyOrb)))

	// D43 §9: the OS theme runtime every app's editor builds with (the dc-runtime, the
	// theme builder, React, Babel, the fonts), versioned per id.
	s.routesRuntime(mux)
	// D37: an installed app's own editor, served out of its container region.
	s.routesEditor(mux)
	s.routesDesigns(mux)
	s.routesLibraryEntries(mux)
	s.routesVersions(mux)
	// SA1 step 3: nothing here is behind a flag any more. The design site's import (H1), the
	// link (H2), the inbox (H3) and Upload (H4) registered no routes, and the door that used
	// to decide whether they did is gone with them: content comes in through the library's
	// own import doors, from a file in the operator's hand.
	// radar-plan §2.4: the map tool's tile forwarder and its source.
	s.routesMaps(mux)
}

// indexMarker is the QUOTED placeholder in web/index.html that receives the launch
// token. The quotes are part of the match on purpose: replacing the bare identifier
// would rewrite `window.__ORB_TOKEN__` itself, leaving the client reading a property
// that no longer exists and sending no token at all. Replaced at serve time rather
// than baked into the embed, so the token stays per-launch and the committed HTML
// never carries a secret.
const indexMarker = `"__ORB_TOKEN__"`

func (s *Server) handleIndex(w http.ResponseWriter, r *http.Request) {
	// S2: the hub page is the one page that may drive the control API, so it must not be
	// framable by anything else. An editor's iframe is the page closest to hand that could
	// try: an app that framed the hub could size a Flash button under its own click.
	w.Header().Set("Content-Security-Policy", "frame-ancestors 'self'")
	w.Header().Set("X-Frame-Options", "SAMEORIGIN")
	if r.URL.Path != "/" {
		http.NotFound(w, r)
		return
	}
	page, err := webFS.ReadFile("web/index.html")
	if err != nil {
		http.Error(w, hubSay("hub.http.embedded-ui-missing", "err", err.Error()), http.StatusInternalServerError)
		return
	}
	// Two channels, same secret: the cookie is what the browser attaches to every
	// request it makes from this origin — including the composer page, whose JS is
	// vendor bytes this repo must not edit — and the inline assignment is what the
	// hub's own client sends explicitly. A cross-site page can neither read the
	// HttpOnly cookie nor forge the header on a simple form POST.
	setLaunchToken(w, s.token)
	body := strings.ReplaceAll(string(page), indexMarker, strconv.Quote(s.token))
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	_, _ = w.Write([]byte(body))
}
