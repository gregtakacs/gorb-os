package main

// Two questions this file answers, both of them about the end of a provisioning run.
//
// The first is whether a clock the hub just reported as installed is actually on the glass.
// The install ladder reports `installed` off the ledger row and `done` off the row plus the
// theme step, and a row is a promise rather than the bytes behind it: installOneApp says so at
// its own skip gate, and the bench showed the failure twice on 2026-10-29 — once where the hub
// printed installed with no byte having crossed, and once where the operator's card held
// nothing at all while the Apps face still offered Uninstall. `done` was therefore not evidence.
// verifySeed reads the two facts that would have caught both: the ledger row's own enable and
// failed bits, whether a card-tier row still has its card copy, and the card's theme count.
//
// The second is where a chip is answering right now. A provisioning run reboots the board at
// the theme store (D32), and a DHCP renew inside that window moves the address the join dialog
// has been holding since the handshake. The MAC is the only stable handle, and the fleet is the
// only thing that has seen the board since, so the page asks rather than guessing.

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbmdns"
)

// seedFacts is what verifySeed found, in the words the refusal uses. It is a struct and not an
// error so the caller can log the whole picture and still send one sentence.
type seedFacts struct {
	RowFound  bool
	Failed    bool
	OnGlass   bool
	CardBytes bool
	CardCount int
	Mounted   bool
}

// verifySeed checks the seeded starter set against the device's own answers. It is called
// only after a run that reported success, and only on the automatic arm, where nothing stood
// between the hub and a false green. The clock's own sentences come first: its row is the one
// the glass wears, and the fleet's memory of a join refusal names them. The other two starter
// apps are held to the same three facts a clock row is (a row, an unfailed row, card bytes
// behind it) as soon as the ledger shows the set landed at all: a run that dressed a clock
// and a flights row and lost News made a promise it did not keep. On a ledger with no starter
// row whatever the arm installed nothing, and the clock's own missing row is the sentence.
// verifySeed is a gate on a claim, not a refill: the owner's own apps are its silence.
func (s *Server) verifySeed(ctx context.Context, ip string) (seedFacts, error) {
	var f seedFacts
	list, err := s.device.AppsList(ip)
	if err != nil {
		return f, err
	}
	f.Mounted = list.Mounted
	f.CardCount = s.cardThemeCount(ctx, ip)
	anyStarter := false
	// brokenSlay records, per starter app the ledger shows, the sentence its row deserves:
	// a dial that refused one app and one that lost a card copy must be named in the table's
	// order, not the row walk's, when several rows are hurt at once.
	broken := map[string]error{}
	for _, row := range list.Installed {
		if starterWears(row.Slug) == "" {
			continue // the owner's own apps are the owner's business
		}
		// A clock row on its own is not this arm's doing: that is what an owner's shelf looks
		// like, and what the skip arm leaves on a board that already has one app. Once the
		// ledger shows one of the apps the starter set adds, the run that put it there is
		// claiming the set, and a missing row for another is a half-set-up dial behind a green
		// light, which is what this gate exists to refuse.
		if row.Slug != "clock" {
			anyStarter = true
		}
		if row.Slug == "clock" {
			f.RowFound = true
			f.Failed = row.Failed
			f.OnGlass = row.OnGlass
			f.CardBytes = !needsCardBytes(row) || cardHolds(list, "clock")
			continue
		}
		if row.Failed {
			broken[row.Slug] = errSeed("hub.line.seed.dial-refused", "slug", row.Slug)
			continue
		}
		if needsCardBytes(row) && !cardHolds(list, row.Slug) {
			broken[row.Slug] = errSeed("hub.line.seed.card-copy-gone")
			continue
		}
	}
	// The clock's own four facts are answered first, in the sentences the fleet and the
	// page already quote: a board with no clock row at all installs nothing else off this
	// arm's green, whatever else its ledger happens to hold.
	switch {
	case !f.RowFound:
		return f, errSeed("hub.line.seed.no-clock-row")
	case f.Failed:
		return f, errSeed("hub.line.seed.dial-refused-the-clock")
	case !f.CardBytes:
		return f, errSeed("hub.line.seed.card-copy-gone")
	case f.CardCount == 0:
		return f, errSeed("hub.line.seed.card-holds-no-theme")
	}
	// A starter row that failed or lost its card copy is the next question, in the order the
	// set's table names its apps: the clock's sentence outranks it because the clock is the
	// face the glass wears, and News' outranks Flights' because the run dressed them in that
	// order. The row walk can report them out of that order; this one cannot.
	for _, a := range starterApps {
		if err := broken[a.slug]; err != nil {
			return f, err
		}
	}
	if anyStarter {
		lib := s.library()
		for _, a := range starterApps {
			if a.slug == "clock" {
				continue
			}
			if _, ok := installedRow(list, a.slug); ok {
				continue
			}
			// A starter app this hub's shelf does not carry was never in the run's plan, and
			// its skip line is the run's own report of that. The gate asks for the rows a run
			// could have dialed, not for a table the operator's shelf never had.
			if b, err := lib.Container(a.slug); err != nil || len(b) == 0 {
				continue
			}
			return f, errSeed("hub.line.seed.no-row-for", "slug", a.slug)
		}
	}
	return f, nil
}

// cardThemeCount asks the device how many themes its card carries. A read that fails counts as
// zero: verifySeed is a gate on a claim of success, and an unreadable card does not support one.
//
// An answer that did not read the card (listed:false, the orb's own Retry-After) and a read that
// failed are asked again, every seedListPoll for up to seedListWait, before they count as zero:
// the verify runs seconds after the last theme is filed, while the orb's card work from it can
// still hold the card, and a setup whose every step landed ended "the card holds no theme"
// (bench, Bronze, 2026-12-05).
func (s *Server) cardThemeCount(ctx context.Context, ip string) int {
	deadline := time.Now().Add(seedListWait)
	for {
		tl, err := s.device.ThemeList(ip)
		if err == nil && !tl.Unread() {
			return tl.CardCount
		}
		if time.Now().After(deadline) {
			return 0
		}
		select {
		case <-ctx.Done():
			return 0
		case <-time.After(seedListPoll):
		}
	}
}

// seedListWait and seedListPoll bound cardThemeCount's asking again; the poll is the orb's own
// Retry-After for an unread listing.
var (
	seedListWait = 30 * time.Second
	seedListPoll = 2 * time.Second
)

// errSeed is a verification refusal, named so h_libraryInstall can tell its own "the baseline
// did not land" from a device refusal and retry the whole adoption instead.
// Its sentence is the hub's words: the run's verify line says it with its code (seedStep).
type seedError struct{ r *hubRefusal }

func (e *seedError) Error() string { return e.r.Error() }
func (e *seedError) Unwrap() error { return e.r }

func errSeed(code string, kv ...any) error { return &seedError{r: refuse(code, kv...)} }

// seedStep is the run's verify line saying a sentence: its English as the note, its code and
// vars beside it, which the page draws through said(ev, "note").
func seedStep(action string, r *hubRefusal) installStep {
	return installStep{Step: "verify", Action: action, Note: r.Error(), Code: r.Code, Vars: r.Vars}
}

// seedStepOf is the refused verify line for verifySeed's error: its own words when it is one
// of the gate's sentences, the device's error as its note when the read itself failed.
func seedStepOf(err error) installStep {
	var se *seedError
	if errors.As(err, &se) {
		return seedStep("refused", se.r)
	}
	return installStep{Step: "verify", Action: "refused", Note: err.Error()}
}

// verifySeedRun wraps verifySeed with the step stream the run speaks, so a seed that verified
// shows the operator "verified" and one that did not shows the sentence the caller refuses with.
// It reads the ledger once more after installRun's theme reboot, which is the whole point: the
// claims made during the ladder are before the last reboot, and this is after it.
func (s *Server) verifySeedRun(ctx context.Context, ip string, send func(installStep)) error {
	f, err := s.verifySeed(ctx, ip)
	if err != nil {
		send(seedStepOf(err))
		return err
	}
	send(seedStep("verified", seedNote(f)))
	return nil
}

// verifySeededGlass is the seeding arm's gate: the five facts verifySeed checks, and on
// top of them the one fact seedNote used to wave away. A clock the hub just seeded must be
// the face the dial is showing, not merely eligible to be — an enabled, card-backed,
// themed row behind a menu is a half-set-up board wearing a green light (owner ruling,
// 2026-10-29). The caller parks the glass before it asks, so a refusal here means the dial
// was told and did not comply, which is the only version of this sentence an operator can
// act on. verifySeedRun stays the SKIP arm's gate: there the shelf is the owner's and so
// is the face, and nothing this run does gets to move it.
func (s *Server) verifySeededGlass(ctx context.Context, ip string, send func(installStep)) error {
	f, err := s.verifySeed(ctx, ip)
	if err != nil {
		send(seedStepOf(err))
		return err
	}
	if !f.OnGlass {
		why := errSeed("hub.line.seed.not-on-glass")
		send(seedStepOf(why))
		return why
	}
	send(seedStep("verified", seedNote(f)))
	return nil
}

// seedNote words the verified step from the facts. The off-glass branch is the tolerated
// shape: the hub read five true facts, could not move the glass, and did not try. It reaches
// the operator two ways — the owner-shelf skip, where the face is the owner's own, and a
// seeding run on a dial behind faceMinFW, where parkGlass said the door is missing — so it
// claims neither cause and names the only lever left. verifySeededGlass never reaches this
// branch: the seeding arm on a dial with a door refuses instead.
//
// The refusal sentence carries that same lever. An owner report of 2026-10-29 caught the
// hub refusing a seed its own park had just landed (the corpse race below): the run said
// "not showing it — open the orb to retry" while the fix was one knob flick, and a verdict
// an operator cannot act on is an alarm, not a sentence. The flick is named even though the
// retry button sits next to it, because the flick finishes the orb either way and the retry
// only re-asks a dial that may already be compliant.
func seedNote(f seedFacts) *hubRefusal {
	if f.OnGlass {
		return refuse("hub.line.seed.verified-on-glass")
	}
	return refuse("hub.line.seed.verified-off-glass")
}

// isSeedFailure names the refusal class that must leave the adoption mark standing.
func isSeedFailure(err error) bool {
	_, ok := err.(*seedError)
	return ok
}

// h_orbWhere answers GET /api/orb/where?mac=<mac> with the address that chip is live at.
//
// It exists because every caller that held an IP from a handshake holds a lease, and because
// the page's own fleet scan is the slowest possible way to notice the lease moved. The fleet is
// the hub's live answer; the state file is the fallback for a board that has not announced to
// THIS run. A MAC the hub has never met is a 404 with a sentence, not an empty IP: the caller
// has to be able to tell "this chip is not on the LAN" from "the hub lost the row".
func (s *Server) h_orbWhere(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, hubSay("hub.http.get-only"), http.StatusMethodNotAllowed)
		return
	}
	want, why := orbmdns.CanonicalMAC(r.URL.Query().Get("mac"))
	if want == "" {
		// A join over the wired door can finish holding an address and no MAC, and
		// the page's only handle is then the fleet itself: asked by ip, the route
		// answers the chip that lives at that address — the same reverse lookup
		// cleanSlate consults before it wipes. ClaimedBy answers live rows only, so
		// a stale address refuses rather than pointing at the wrong board.
		if at := r.URL.Query().Get("ip"); at != "" && s.fleet != nil {
			if rows := s.fleet.ClaimedBy(at); len(rows) == 1 && rows[0].MAC != "" {
				want = rows[0].MAC
			}
		}
	}
	if want == "" {
		s.jsonErrOf(w, refuse("hub.refuse.no-usable-mac", "why", why))
		return
	}
	// try=<ip>[,<ip>…] asks for a live answer, not a remembered one: after a Wi-Fi move the
	// page names the address the orb itself reported and the one it left, and the hub dials
	// them (and the fleet's address for the chip) for a status that carries this MAC.
	if tries := r.URL.Query().Get("try"); r.URL.Query().Has("try") {
		if hit := s.whereAnswering(want, tries); hit != nil {
			s.jsonOK(w, hit)
			return
		}
		s.jsonErrOf(w, refuse("hub.refuse.no-live-address-yet", "mac", want))
		return
	}
	if ip := s.liveIPforMAC(want); ip != "" {
		s.jsonOK(w, map[string]any{"ip": ip, "mac": want})
		return
	}
	s.jsonErrOf(w, refuse("hub.refuse.no-live-address-yet", "mac", want))
}

// liveIPforMAC resolves a canonical MAC to the address the board answers at right now. Fleet
// first — ByMAC is the store's live answer — then the every-row tier for a board that has not
// refreshed its liveness bit this instant, then the grants map as the last memory of a chip this
// hub committed to dial. It returns "" for a chip the hub has no current address for.
func (s *Server) liveIPforMAC(mac string) string {
	want, _ := orbmdns.CanonicalMAC(mac)
	if want == "" {
		return ""
	}
	if s.fleet != nil {
		if o, ok := s.fleet.ByMAC(want); ok && o.IP != "" {
			return o.IP
		}
		for _, o := range s.fleet.Every() {
			if c, _ := orbmdns.CanonicalMAC(o.MAC); c == want && o.IP != "" {
				return o.IP
			}
		}
	}
	if s.grants != nil {
		for _, ip := range s.grants.list() {
			if c, _ := orbmdns.CanonicalMAC(s.grants.bound(ip)); c == want && ip != "" {
				return ip
			}
		}
	}
	return ""
}

// whereTryMax bounds how many addresses one try= question may name.
const whereTryMax = 4

// whereAnswering dials each named address and the fleet's address for the chip at once,
// and answers the first to reply whose /api/v1/status carries want as its MAC
// (bench v1.9.16d, M5/M6: after a move the orb answered at the same address in 0.2 s while
// the page hunted the fleet for a minute and a half). An address that answers as this chip
// is one the hub has now proven, so it is granted and filed alive. nil when none answers.
func (s *Server) whereAnswering(want, tries string) map[string]any {
	var cands []string
	seen := map[string]bool{}
	add := func(ip string) {
		ip = strings.TrimSpace(ip)
		if ip == "" || seen[ip] || !isIPv4(ip) || softAPAddr(ip) || len(cands) >= whereTryMax {
			return
		}
		seen[ip] = true
		cands = append(cands, ip)
	}
	for _, ip := range strings.Split(tries, ",") {
		add(ip)
	}
	add(s.liveIPforMAC(want))
	if len(cands) == 0 || s.orb == nil {
		return nil
	}
	// The first address to answer as this chip wins, in the order of arrival: every name
	// here is a candidate for the same board, so waiting on a dead one (an address on a
	// network the orb has left, which drops the dial for the whole device budget) after
	// another has answered was the slow path of bench v1.9.16e (M5: joined at 16:09:43, the
	// panel moved on at 16:10:15).
	type answer struct {
		ip, ssid string
		ok       bool
	}
	ch := make(chan answer, len(cands))
	for _, ip := range cands {
		go func(ip string) {
			st, err := s.orb.Status(ip)
			if err != nil || st == nil {
				ch <- answer{}
				return
			}
			if mac, _ := orbmdns.CanonicalMAC(st.MAC); mac == want {
				ch <- answer{ip: ip, ssid: st.SSID, ok: true}
				return
			}
			ch <- answer{}
		}(ip)
	}
	for range cands {
		a := <-ch
		if !a.ok {
			continue
		}
		ip := a.ip
		if s.grants != nil {
			s.grants.learnAs(ip, want)
		}
		if s.live != nil && s.live.record(ip, true, time.Now()) {
			s.wakeOrbs()
		}
		out := map[string]any{"ip": ip, "mac": want, "answered": true}
		if a.ssid != "" {
			out["ssid"] = a.ssid
		}
		return out
	}
	return nil
}
