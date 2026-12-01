// auth.go is the enforcing mode: the same double answering the same routes with design §3
// through §11's gate in front of them, which is what makes it the orb a client test can be run
// against. Without it every K2 test would need a board, and a suite cannot press a knob.
//
// It is off by default and New does not turn it on: the hub's whole test suite drives this package
// over the pre-K2 surface, and a double that demanded a signature by default would fail those
// tests for a reason that has nothing to do with what they are about. The firmware has no such
// mode — a device always enforces — so the mode's whole job is to keep the pre-K2 answers
// byte-identical while the gate is down.
package orbfake

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbauth"
)

// k2 is one boot's pairing state, the glass as §7 sees it, and the two things the command line can
// ask about: the pairing code on the display, and whether to press for a run with no hand in it.
type k2 struct {
	v      *orbauth.Verifier
	ip     string // the station address §8 step 1 names alongside the mDNS one
	mac    string
	file   string // -paired-file: the list's home across boots, "" for a list that dies with the run
	listen string // -addr's host: the address the double binds is one of its own names (§8 step 1)
	lport  int    // -addr's port; 0 says nobody told the double where it listens

	shown []string  // §7: every show that got through, oldest first
	knobs []string  // §7: every knob event that got through, oldest first
	knob  chan bool // the hand on the dial: one value per press, so a hold can wait on it
	on    string    // the app on the display, "" for one of the orb's own pages
	armed bool      // a press has given the knob to whatever is on the display

	own    *Orb       // the device this state is, for the one timer the mode runs
	press  bool       // -autopress: presses a pairing code a second after it lands, a reset card two s later
	sum    string     // the list as last written, so a save that changed nothing writes nothing
	saveMu sync.Mutex // one save at a time: k.sum and the .tmp file are shared
}

// gateBodyMax is the ceiling on what the gate holds in memory long enough to hash: above every body
// any door on this double takes, so the gate's own 413 is the answer a hostile size gets while each
// route's own limit stays the answer an honest caller exceeds.
const gateBodyMax = 8 << 20

// statusEpoch is the frozen synced epoch serveStatus prints (device.go, and pinned there by the
// hub's contract tests). Under enforcement the gate's clock starts from it too — see Enforce.
const statusEpoch = 1760000000

// Enforce turns the gate on or off, and is idempotent either way. On, it is a boot: the boot id is
// fresh (§4), the paired list is the one -paired-file named if that flag named one, and the pairing
// state starts as a device's does.
func (o *Orb) Enforce(on bool) {
	o.mu.Lock()
	defer o.mu.Unlock()
	if on == (o.k2 != nil) {
		return
	}
	if !on {
		o.k2 = nil
		return
	}
	k := &k2{ip: o.devIPLocked(), mac: o.devMACLocked(), press: o.autoPress, file: o.k2file,
		listen: o.k2listen, lport: o.k2port, knob: make(chan bool, 8)}
	boot, err := orbauth.NewBootID()
	if err != nil { // a platform with no random source has no business signing anything
		panic("orbfake: no boot id: " + err.Error())
	}
	s, err := orbauth.NewSession(boot)
	if err != nil {
		panic("orbfake: " + err.Error())
	}
	// §4 signs with the orb's clock, whatever the orb says it is — and this double says it is
	// statusEpoch plus uptime, because that is the epoch its status line has always reported
	// and the hub's contract pins the number. A gate that judged on wall time while serving a
	// frozen epoch would stale_time every honest caller that syncs, which is the whole point
	// of the epoch field. So the session clock rides the claim.
	base := time.Now()
	s.SetClock(func() int64 { return statusEpoch + int64(time.Since(base)/time.Second) })
	k.v = &orbauth.Verifier{S: s, Debug: true, Glass: orbGlass{k: k, o: o}}
	k.v.Pages = o.pageHas // page-auth §3.1: the open route's orb_page_has
	// A boot takes the glass clean, and that includes a confirm card a gate with the auth down
	// had left on it: the slot it belonged to is a new one.
	o.confirmTitle, o.confirmBody = "", ""
	k.own = o
	o.k2 = k
	if k.file != "" {
		k.load()
	}
}

// SetAutoPress stands for the hand that is not there: after a reveal that put a code on the glass the
// knob gets pressed one second later, which is what §3 step 3 asks a person to do, and after a reset
// request that put K2b's card on the glass two seconds later, past the arm delay. The code and the
// card are still printed, because the flag replaces the press and not the looking.
func (o *Orb) SetAutoPress(on bool) {
	o.mu.Lock()
	defer o.mu.Unlock()
	o.autoPress = on
	if o.k2 != nil {
		o.k2.press = on
	}
}

// SetPairedFile is -paired-file: where the list lives. It loads now when the gate is already up and is
// remembered for the boot Enforce starts when it is not; the list is saved whenever it changes.
func (o *Orb) SetPairedFile(path string) {
	o.mu.Lock()
	defer o.mu.Unlock()
	if path == "" {
		return
	}
	o.k2file = path
	if o.k2 != nil {
		o.k2.file = path
		o.k2.load()
	}
}

// SetListener is -addr as §8 step 1 reads it: the address the double binds is one of the names it
// answers to, next to the station IP and the mDNS name. A test's httptest listener is named here too,
// after the serve has chosen the port. Like the paired file, it works before or after Enforce.
func (o *Orb) SetListener(hostPort string) {
	host, port := hostOnly(hostPort)
	o.mu.Lock()
	defer o.mu.Unlock()
	o.k2listen, o.k2port = host, port
	if o.k2 != nil {
		o.k2.listen, o.k2.lport = host, port
	}
}

// hostOnly splits host:port the way an -addr or a listener address is written, and says port 0 when
// the text names no port or a port that is not a port: 0 is the value that leaves the port rule
// self-matching rather than guessing eighty.
func hostOnly(hostPort string) (string, int) {
	n := strings.TrimPrefix(hostPort, "http://")
	n = strings.TrimPrefix(n, "https://")
	i := strings.LastIndexByte(n, ':')
	if i < 0 || !onlyDigits(n[i+1:]) {
		return n, 0
	}
	p, err := strconv.Atoi(n[i+1:])
	if err != nil || p < 1 || p > 65535 {
		return n, 0
	}
	return n[:i], p
}

// Boot is this boot's id, which §4 makes once per boot and every signature names. Empty with the gate
// down, which is the zero status's boot reports.
func (o *Orb) Boot() string {
	o.mu.Lock()
	defer o.mu.Unlock()
	if o.k2 == nil {
		return ""
	}
	return o.k2.v.Boot()
}

// Paired is §9's list as the device's own PAIRED page reads it: the hook a test and the command's exit
// report both use. Nil with the gate down, which is what an orb with no list is.
func (o *Orb) Paired() []orbauth.PairedCaller {
	o.mu.Lock()
	k := o.k2
	o.mu.Unlock()
	if k == nil {
		return nil
	}
	return k.v.Paired()
}

// PairOnGlass is §3 step 3's question: the six digits, the name they are for, and whether there is a
// pairing up at all to compare them with.
func (o *Orb) PairOnGlass() (code, name string, ok bool) {
	o.mu.Lock()
	k := o.k2
	o.mu.Unlock()
	if k == nil {
		return "", "", false
	}
	return k.v.PairOnGlass()
}

// LastPairing is the code and name the glass held last, kept after the pairing is gone so the command
// can say what it pressed and a log of one run can say what a person was asked.
func (o *Orb) LastPairing() (code, name string, ok bool) {
	o.mu.Lock()
	k := o.k2
	o.mu.Unlock()
	if k == nil {
		return "", "", false
	}
	return k.v.LastPairing()
}

// ResetOnGlass is K2b §3.3's question with the gate down answered false: the requester's name
// and kind, whether the card says confirm or resetting, and whether one is up at all.
func (o *Orb) ResetOnGlass() (name, kind, state string, ok bool) {
	o.mu.Lock()
	k := o.k2
	o.mu.Unlock()
	if k == nil {
		return "", "", "", false
	}
	return k.v.ResetOnGlass()
}

// Knob is the orb's own knob arriving from outside the HTTP surface: the press §3 step 3 asks for while
// a pairing waits, the press K2b §3.2 asks for while a reset card waits, and otherwise a press that
// arms the app on the display for the turns §7 sends it. A pairing card first if somehow both —
// only one card is ever up, and the pairing answers to a turn exactly like the reset does.
func (o *Orb) Knob(press bool) {
	o.mu.Lock()
	k := o.k2
	// ki-2 contract 12: K1's confirm card owns the dial before the pairing card does, before the reset
	// card does, and before the app on the display — the same precedence the firmware's router
	// gives it. Either mode can hold the card: the enforcing one in the auth session, the gate
	// down double in its stash, and the hand at the glass cannot tell them apart.
	var onGlass bool
	switch {
	case k != nil && k.v != nil:
		_, _, onGlass = k.v.ConfirmOnGlass()
	case o.confirmTitle != "" || o.confirmBody != "":
		onGlass = true
	}
	if onGlass {
		if k != nil {
			k.armed = false // the dial belongs to the card, not to whatever is behind it
			select {
			case k.knob <- press:
			default: // no waiter: the press is the card's own dismissal, and nothing more
			}
		} else if o.confirmKnob != nil {
			select {
			case o.confirmKnob <- press:
			default:
			}
		} else {
			o.confirmTitle, o.confirmBody = "", ""
		}
		o.mu.Unlock()
		if press {
			fmt.Println("confirm card pressed")
		}
		return
	}
	o.mu.Unlock()
	if k == nil {
		return
	}
	if _, _, ok := k.v.PairOnGlass(); ok {
		_ = k.v.PairKnob(press)
		return
	}
	if _, _, _, ok := k.v.ResetOnGlass(); ok {
		if k.v.ResetKnob(press) { // true exactly once: this press erases the orb, in 2 s
			time.AfterFunc(2*time.Second, func() { k.applyReset() })
		}
		return
	}
	k.armed = true
	k.note(orbauth.KnobEvent{Press: press})
}

// Shown and KnobEvents are §7's two recorders: what got through, oldest first, an event in the words
// KnobEvent.String gives it.
func (o *Orb) Shown() []string {
	o.mu.Lock()
	defer o.mu.Unlock()
	if o.k2 == nil {
		return nil
	}
	return append([]string(nil), o.k2.shown...)
}

func (o *Orb) KnobEvents() []string {
	o.mu.Lock()
	defer o.mu.Unlock()
	if o.k2 == nil {
		return nil
	}
	return append([]string(nil), o.k2.knobs...)
}

// FactoryReset is §11's last row through the door that owns it: the orb's own menu, or the cable.
// K2b's LAN door asks the glass first — this is the press-free half: the menu's second press, emptying
// the list and the card with it, which is how a test resets a double between rows.
func (o *Orb) FactoryReset() {
	o.mu.Lock()
	k := o.k2
	o.mu.Unlock()
	if k == nil {
		return
	}
	k.v.FactoryReset()
	k.save(true)
}

// applyReset is K2b §8's delayed apply: the two seconds the firmware spends logging the intent
// and arming its restart, spent here emptying the list, rewriting the -paired-file with it, and
// putting back the device state serveFactory leaves. Until this runs the confirmed card is still
// up and wait still answers resetting.
func (k *k2) applyReset() {
	k.v.FactoryReset()
	k.save(true)
	o := k.own
	o.mu.Lock()
	d := o.deviceLocked()
	d.Name = "The Orb" // the word a factory reset leaves behind
	d.TZ = ""
	o.mu.Unlock()
}

// serveGate is §8 in front of the switch. It reads the body the way the design wants it read — whole,
// and hashed before any route runs — asks the gate, and answers or steps aside. It reports whether it
// answered, which is every case except a device route the gate let through.
//
// The body goes back on the request when it steps aside: the device's own handlers read it again
// through readBoundedBody, and a gate that ate it would leave every one of them facing an empty reader.
// The two rejections those handlers make stay theirs, which is where the firmware keeps them.
func (o *Orb) serveGate(w http.ResponseWriter, r *http.Request) bool {
	o.mu.Lock()
	k := o.k2
	o.mu.Unlock()
	if k == nil {
		return false
	}
	body, err := readWhole(r, gateBodyMax)
	if err != nil {
		writeAnswer(w, orbauth.AnswerFor(orbauth.Refuse("too_large")))
		return true
	}
	if len(body) > 0 {
		r.Body = io.NopCloser(strings.NewReader(string(body)))
	}
	v := k.v
	v.Hosts, v.Port = k.hostnames(), k.listenPort(r.Host)
	v.Hotspot = o.hotspot()
	req := orbauth.RequestOf(r, body, o.setupBoot(), v.Debug)
	// An unknown path is answered here rather than by the gate, because that is the order a device
	// answers in: httpd has no handler at all for a path its uri table does not name, so that 404 is
	// older than the signature check. A path the table names with some other method is the gate's
	// business and gets the 403 §8 step 4 writes.
	if orbauth.ClassOf(req.Target, req.Method) == orbauth.ClassNever &&
		!orbauth.KnownPath(pathOnly(req.Target)) {
		writeJSON(w, http.StatusNotFound, `{"error":"no such route on this orb"}`)
		return true
	}
	d := v.Gate(req)
	if d.Portal != "" {
		// F16: the setup hotspot's captive page, answered the way h_gate answers it.
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Location", d.Portal)
		w.WriteHeader(http.StatusFound)
		return true
	}
	if d.Err != nil {
		writeAnswer(w, orbauth.AnswerFor(d.Err))
		return true
	}
	a, handled := v.Respond(d, req)
	if !handled {
		return false
	}
	writeAnswer(w, a)
	k.after(d, pathOnly(req.Target), a)
	return true
}

// after is the two things the device does once the protocol's own routes have answered: §3's press
// with no hand behind it, and the list's copy on disk. Both are about a 2xx only, because a refusal
// changed nothing to press for or to write down.
func (k *k2) after(d orbauth.Verdict, path string, a orbauth.Answer) {
	if a.Status >= 300 {
		return
	}
	if d.Class == orbauth.ClassPairing && path == "/api/v1/pair/reveal" {
		k.armed = false
		// wm-design §3.2: an invite pairing prints its one-line note instead of
		// raising a card, and there is nothing for -autopress to press — the proof
		// already answered.
		if bytes.Contains(a.Body, []byte(`"state":"paired"`)) {
			if name, ok := k.v.S.InviteNoteTake(); ok {
				fmt.Printf("paired by invite: %q\n", name)
			}
			k.save(false)
			return
		}
		if k.press {
			// One second, which is the pause §3 step 3 describes as a person reading six digits,
			// and not sooner: a press that lands before the reveal answer is back is the race that
			// makes a pairing look broken when it is only fast.
			time.AfterFunc(time.Second, func() { k.own.Knob(true) })
		}
	}
	if d.Class == orbauth.ClassReset && path == "/api/v1/factory" && k.press {
		// K2b §8: the card line the glass would show, and the press two seconds later — past
		// the 1500 ms arm delay, so it is the confirm the design asks for and not the ignored
		// kind. The confirmed line prints only when that press is the one that landed.
		name, kind, _, _ := k.v.ResetOnGlass()
		fmt.Printf("factory reset card: %q (%s)\n", name, kind)
		time.AfterFunc(2*time.Second, func() {
			k.own.Knob(true)
			if _, _, state, ok := k.v.ResetOnGlass(); ok && state == "resetting" {
				fmt.Println("factory reset confirmed")
			}
		})
	}
	if d.Class == orbauth.ClassPairing || d.Class == orbauth.ClassPairAdmin {
		k.save(false)
	}
}

// pageHas is orb_page_has for the open route (page-auth-design §3.1): 1 when an installed card
// row's editor region holds page/index.html, -1 while a job holds the card (the device's 503
// sd_busy), 0 for anything else (404 no_page). The double serves no page files itself.
func (o *Orb) pageHas(slug string) int {
	o.mu.Lock()
	defer o.mu.Unlock()
	if o.JobBusy {
		return -1
	}
	for _, row := range o.apps {
		if row == nil || row.Slug != slug || !row.Installed || len(row.Editor) == 0 {
			continue
		}
		z, err := zip.NewReader(bytes.NewReader(row.Editor), int64(len(row.Editor)))
		if err != nil {
			return 0
		}
		for _, f := range z.File {
			if f.Name == "page/index.html" {
				return 1
			}
		}
		return 0
	}
	return 0
}

// setupBoot is the flag §8 step 3 reads: while the SoftAP is the only way onto this orb, the set-up's
// Wi-Fi doors must answer a caller that has not joined the network it is being told about.
func (o *Orb) setupBoot() bool {
	o.mu.Lock()
	defer o.mu.Unlock()
	if o.dev == nil {
		return false
	}
	return o.dev.APOpen || o.dev.State == "provisioning"
}

// hotspot is the firmware's ap_ip: the hotspot's address while it is up, "" otherwise.
func (o *Orb) hotspot() string {
	o.mu.Lock()
	defer o.mu.Unlock()
	if o.dev == nil || !o.dev.APOpen {
		return ""
	}
	return o.dev.ApIP
}

// hostnames is §8 step 1's allowed list: the device's own names — the station address it was told,
// the mDNS name derived from its mac, and the address it listens on (a device listens where its
// station address is; a double listens where -addr or a test listener put it). Never the request's
// own Host: this step exists to answer no to a name the orb did not choose, which the firmware's
// orb_auth_host_ok states outright with its {sta, ap, mdns} triple.
func (k *k2) hostnames() []string {
	var hosts []string
	if k.listen != "" {
		hosts = append(hosts, k.listen)
	}
	if k.ip != "" {
		hosts = append(hosts, k.ip)
	}
	if m := mdnsHost(k.mac); m != "" {
		hosts = append(hosts, m)
	}
	return hosts
}

// listenPort is the port a ":<port>" suffix on the Host header must match: the one the double was
// told to bind, when something told it. With no listener named the suffix rule is only the syntax
// rule host_name enforces, which is what a test's httptest port needs before the helper names it.
func (k *k2) listenPort(hostHeader string) int {
	if k.lport > 0 {
		return k.lport
	}
	return portOf(hostHeader)
}

// portOf is the port a ":<port>" suffix on the Host header is allowed to name, which §8 step 1 checks
// before it compares the name: this request's own, or 80 for a Host that names none. A fake that let
// any port through would pass a rebinding test that names a port nothing is listening on.
func portOf(host string) int {
	n := strings.ToLower(host)
	i := strings.LastIndexByte(n, ':')
	if i < 0 || !onlyDigits(n[i+1:]) {
		return 80
	}
	p, err := strconv.Atoi(n[i+1:])
	if err != nil || p < 1 || p > 65535 {
		return 80
	}
	return p
}

func onlyDigits(s string) bool {
	if s == "" {
		return false
	}
	for i := 0; i < len(s); i++ {
		if s[i] < '0' || s[i] > '9' {
			return false
		}
	}
	return true
}

// mdnsHost is the name §8 step 1 lets through next to the two addresses: orb-<last six of mac>.local,
// cut from the same twelve hex characters the fake's own responder advertises.
func mdnsHost(mac string) string {
	m := strings.ToLower(strings.ReplaceAll(mac, ":", ""))
	if len(m) < 6 {
		return ""
	}
	return "orb-" + m[len(m)-6:] + ".local"
}

// pathOnly is a request-target without its query, which is the shape the route table matches.
func pathOnly(target string) string {
	if i := strings.IndexByte(target, '?'); i >= 0 {
		return target[:i]
	}
	return target
}

// readWhole is the body in one piece, or nothing at all for a request that declared none: the nil the
// gate hashes as the empty hash. Over max is an error rather than a truncation, because §8's answer to
// a body nobody could hold is 413 and not a shorter request.
func readWhole(r *http.Request, max int) ([]byte, error) {
	if r.ContentLength == 0 {
		return nil, nil
	}
	b, err := io.ReadAll(io.LimitReader(r.Body, int64(max)+1))
	if err != nil {
		return nil, err
	}
	if len(b) > max {
		return nil, fmt.Errorf("orbfake: body over %d bytes", max)
	}
	return b, nil
}

// writeAnswer is an orbauth.Answer on the wire: the status, the headers a row names, and the body in
// the field order the design writes it.
func writeAnswer(w http.ResponseWriter, a orbauth.Answer) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	for k, v := range a.Header {
		w.Header().Set(k, v) // §7's Retry-After, and §2.1's invite echo of X-Orb-Nonce
	}
	w.WriteHeader(a.Status)
	_, _ = io.WriteString(w, string(a.Body))
}

// devIPLocked and devMACLocked are the two words the host check needs off the device state, which is
// defaulted lazily. Callers hold o.mu.
func (o *Orb) devIPLocked() string {
	if o.dev == nil {
		o.deviceLocked()
	}
	return o.dev.IP
}

func (o *Orb) devMACLocked() string {
	if o.dev == nil {
		o.deviceLocked()
	}
	return o.dev.MAC
}

// --- §7's glass -------------------------------------------------------------------

// An orbGlass is the device's display as §7 sees it: what is on it, whether the knob is armed for it,
// whether a slug could be put on it at all, and the two lists that record what got through. It is a
// separate type rather than methods on Orb because the words the interface uses — Show, Knob — are
// already the device's own for other things.
type orbGlass struct {
	k *k2
	o *Orb
}

func (g orbGlass) OnGlass() string {
	g.o.mu.Lock()
	defer g.o.mu.Unlock()
	return g.k.on
}

func (g orbGlass) Armed() bool {
	g.o.mu.Lock()
	defer g.o.mu.Unlock()
	return g.k.armed
}

// App is §7's question in two parts. The registry answers the first: a slug it holds an installed row
// for is on this orb, and the shell's own pages answer the same way for the second half — they are
// reachable and are not something a signed request walks to, which is why they come back not walkable
// rather than unknown. Everything else is what an orb calls a path it has never heard of.
func (g orbGlass) App(slug string) (exists, walkable bool) {
	g.o.mu.Lock()
	defer g.o.mu.Unlock()
	if a := g.o.apps[slug]; a != nil && a.Installed {
		if a.Builtin || a.NoIface {
			return true, false // the shell menu, and a card no firmware module can show
		}
		return true, true
	}
	if uiPage(slug) {
		return true, false
	}
	return false, false
}

// uiPage names the orb's own screens, which answer through the pages that are already there and are
// not rows a caller could install or uninstall.
func uiPage(slug string) bool {
	switch slug {
	case "menu", "settings", "setup", "paired":
		return true
	}
	return false
}

// Show puts the slug on the display and records that it got there: §7's answer is a 200 the caller
// reads as the app coming up, and a test reads as one more row in Shown().
func (g orbGlass) Show(slug string) {
	g.o.mu.Lock()
	defer g.o.mu.Unlock()
	g.k.on = slug
	g.k.shown = append(g.k.shown, slug)
	g.k.armed = false // a new app on the glass is a knob nobody has given away yet
}

// Knob records one event that reached the app. A press also does what a press does on a device: it
// gives the knob to whatever is showing, which is what §7's turn refusal is about.
func (g orbGlass) Knob(e orbauth.KnobEvent) {
	g.o.mu.Lock()
	defer g.o.mu.Unlock()
	g.k.note(e)
}

// note is the recorder, for the two paths an event arrives by — §7's route and the orb's own knob.
// Callers hold o.mu.
func (k *k2) note(e orbauth.KnobEvent) {
	k.knobs = append(k.knobs, e.String())
	if e.Press {
		k.armed = true
	}
}

// --- the list across boots --------------------------------------------------------

// pairedFile is -paired-file's shape: this boot's id, and the list with its secrets. The file is the
// orb's pairings and nothing else — no nonces, no pairing in flight — and it is 0600 because every row
// in it is a key to the door.
type pairedFile struct {
	Boot    string                `json:"boot"`
	Callers []orbauth.SavedCaller `json:"callers"`
}

// load reads the list back. A file from another boot is the normal case, not the broken one: §4's boot
// id changes every boot and the pairings must not, which is the whole reason this file exists. A file
// that is not there yet, or is not readable, or is not JSON, leaves the orb with no list — which is
// also what a device with nothing in NVS has.
func (k *k2) load() {
	b, err := os.ReadFile(k.file)
	if err != nil {
		return
	}
	var pf pairedFile
	if json.Unmarshal(b, &pf) != nil {
		return
	}
	k.v.S.Restore(pf.Callers)
	k.sum = digest(pf)
}

// save writes the list when it is not the list already on disk. force is for the one change a person
// has to see land: the reset that empties it.
//
// One save at a time, for the whole body: k.sum is read and written here and the .tmp file has one
// name, so two saves at once would race on both and could leave the file holding the older list.
// The callers are the HTTP handlers (after), the reset's own timer (applyReset) and the menu's
// FactoryReset, and none of them holds o.mu here — keep it that way, because applyReset takes o.mu
// after this returns.
func (k *k2) save(force bool) {
	if k.file == "" {
		return
	}
	k.saveMu.Lock()
	defer k.saveMu.Unlock()
	pf := pairedFile{Boot: k.v.Boot(), Callers: k.v.S.Save()}
	sum := digest(pf)
	if sum == k.sum && !force {
		return
	}
	b, err := json.MarshalIndent(pf, "", "  ")
	if err != nil {
		return
	}
	// The directory first and 0700: the file is a key ring, and the directory it sits in is the
	// other half of who can read it.
	if d := filepath.Dir(k.file); d != "" && d != "." {
		if err := os.MkdirAll(d, 0o700); err != nil {
			return
		}
	}
	tmp := k.file + ".tmp"
	if os.WriteFile(tmp, append(b, '\n'), 0o600) != nil {
		return
	}
	if err := os.Rename(tmp, k.file); err != nil {
		os.Remove(tmp)
		return
	}
	k.sum = sum
}

// digest is the list as one string, so a save can tell a change from a re-write. The boot is in it,
// which means the first save after a boot writes the file even when nobody paired: the id in the header
// is the one the current signatures name.
func digest(pf pairedFile) string {
	h := sha256.New()
	h.Write([]byte(pf.Boot))
	for _, c := range pf.Callers {
		fmt.Fprintf(h, "\x00%s\x00%s\x00%s\x00%s\x00%d\x00%d\x00",
			c.ID, c.Name, c.Kind, c.Type, c.Created, c.LastUse)
		h.Write(c.Secret)
		h.Write([]byte{byte(c.Scopes)})
	}
	return hex.EncodeToString(h.Sum(nil))
}

// statusAuth is §10's pair of additions to both status bodies: the flag a client reads before it
// signs anything, and the boot id every signature names. With the gate down it is the pre-K2 answer —
// zero and the zeros — so a caller that has not been paired is told so by the one read it can always
// make.
func (o *Orb) statusAuth() (flag, boot string, epoch int64) {
	o.mu.Lock()
	defer o.mu.Unlock()
	if o.k2 == nil {
		return "0", "", statusEpoch
	}
	// The epoch status reports is the clock the gate judges X-Orb-Time by, as on the
	// device (h_status prints time(NULL)): a frozen number here would drift from the
	// gate by the fake's uptime and stale_time every client's first try after 5 minutes.
	return "1", o.k2.v.Boot(), o.k2.v.S.Now()
}

// enforcing says whether the gate stands in front of this double's routes, which is the one question
// ServeHTTP asks before it decides whether anything below it needs a signature.
func (o *Orb) enforcing() bool {
	o.mu.Lock()
	defer o.mu.Unlock()
	return o.k2 != nil
}
