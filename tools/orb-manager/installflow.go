package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"log"
	"net"
	"net/http"
	"path"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/firmware"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// The library install (S6, plan §2 and §3): the hub's first-party files, pushed onto a dial
// through the device's own doors.
//
// This restores what S5 deleted, with one substitution and one narrowing.
//
// The substitution is the source. S5's seed read an //go:embed tree; this reads the
// resolved Library, so the files the Library pane lists are the files an install sends —
// there is no second copy to keep in step, and an operator who edits apps/ by hand has
// changed what the hub can install with no rebuild. The gate shape is the one S5 kept and is
// kept again here for the same reasons: a firmware floor, a mounted card checked before
// anything writes, the port claim held across the whole run so the liveness sweep cannot
// pulse DTR into a board mid-store, and every step asking the device what it already has
// before it writes, so a re-press after any partial costs a read and not a second copy.
//
// The starter set is the automatic arm's whole world (plan §72). Only Clock, News and Flights
// ride a join, in that order, and each wears the face starterApps designates. S5's seed sent
// the whole pair plus the theme, and it could, because it was a fixed two-file artifact; the
// arm could equally send everything in apps/, and it does not, because a library is a
// directory an operator fills and a join that refilled a board an owner had just emptied,
// out of a directory full of experiments, would be the hub overruling the one person whose
// shelf it is. Three shipped apps with one designated face each is a promise the hub can
// keep on any board; the rest of apps/ waits for a press.

// installMinFW is the oldest firmware that reads these containers. The floor is the load-
// bearing number in this file, and it moved twice on the strength of the wrong evidence, so
// the reasoning is written down.
//
// It is v1.1.28 because the FORMAT 3 reader is THIS tree's uncommitted change: at HEAD,
// main/app/orb_app_manifest.h still says `ORBAPP_FORMAT 2u`. A format change is a change to
// what a shipped image promises, so .clinerules and docs/architecture.md both require the
// stamp to move with it — and version.txt had not moved, which is what let a floor name a
// release that could not read the files behind it. The floor is therefore the stamp this
// tree will build, not the last tag: no release out of the door today reads FORMAT 3, and
// v1.1.28 is the first release that can.
//
// The failure mode of getting this wrong is not subtle and it was paid for on hardware: with
// the floor at v1.1.27 the gate waved a format-2 board through, the hub pushed 660 KB over
// WiFi, and the device refused it with `app format 3; this build reads format 2`. A floor
// that is too HIGH refuses a board it could have served; too LOW wastes a minute and blames
// the board. TestInstallFloorNamesTheReleaseThatReadsFormat3 is the crosscheck that keeps the
// floor, the reader and the stamp from drifting apart again.
//
// v1.2.19 moved it again with FORMAT 4 (app-platform-plan §57: the settings schema region).
// An older board refuses every shelf container by number, so the floor names the release
// that reads them, and the hub says "update the firmware" before it pushes a byte.
//
// v1.2.30 is the merge of the radar line (bench builds v1.2.19-v1.2.29, never released,
// FORMAT 3 readers) with §57's: a board on one of those bench builds stamps above v1.2.21
// yet refuses FORMAT 4, so the floor is the first stamp above both that reads it.
const installMinFW = "v1.2.30"

// faceMinFW is the oldest firmware carrying the glass door (POST /api/v1/apps/face).
// The seeding arm parks the clock on the glass through that door, because an enabled,
// card-backed, themed row behind a menu is a half-set-up orb and the modal has no
// business calling it verified (owner ruling, 2026-10-29). A board behind this floor
// has no network lever for the glass at all — enable only walks a row — so the park
// says the door is missing and names the knob flick instead of refusing a board that
// cannot answer. v1.1.35 is the stamp that ships the door.
const faceMinFW = "v1.1.35"

func faceMinVersion() firmware.Version {
	v, ok := firmware.ParseVersion(faceMinFW)
	if !ok {
		panic("installflow.go: faceMinFW is not a versioned stamp: " + faceMinFW)
	}
	return v
}

// parkGlass puts the seeded clock on the glass through the firmware's face door, and waits
// the boot the door arms. It reports the second value false in the one case this hub cannot
// fix and cannot see: a dial behind faceMinFW has no glass door and no way to report the
// glass it was parked on, so the run gate drops to the five facts verifySeed reads and the
// operator hears the knob flick out loud. Refusing that board would blame it for a door the
// hub itself has not flashed. `parked` armed nothing and returns straight to the verify; the
// reboot is only the device's answer to a park it had to perform.
func (s *Server) parkGlass(ctx context.Context, ip string, send func(installStep)) (bool, error) {
	st, err := s.device.Status(ip)
	if err != nil {
		return false, refuse("hub.line.install.asking-the-dial-before-parking", "err", errWords(plainDeviceErr(err, 0)))
	}
	v, ok := firmware.ParseVersion(st.FW)
	if !ok || v.Compare(faceMinVersion()) < 0 {
		send(installStep{Step: "face", Action: "skipped"}.say("hub.line.install.no-glass-door", "fw", st.FW))
		return false, nil
	}
	send(installStep{Step: "face", Action: "parking"}.say("hub.line.install.putting-the-clock-on-the-glass"))
	body, err := s.device.AppFace(ip, "clock")
	if err != nil {
		return true, refuse("hub.line.install.the-dial-refused-the-face", "err", errWords(plainDeviceErr(err, 0)))
	}
	var ans struct {
		State string `json:"state"`
	}
	state := ""
	if json.Unmarshal(body, &ans) == nil {
		state = ans.State
	}
	if state == "parked" {
		send(installStep{Step: "face", Action: "parked"}.say("hub.line.install.the-clock-already-wore-the-glass"))
		return true, nil
	}
	// The door armed a boot 750 ms out. Wait it out on the CYCLE, the shape every
	// reboot the ladder itself caused uses, on the same reboot-shaped beat, and
	// refuse the seed if the board does not come back — the slate stays armed and
	// the next announce retries. The cycle and not the bare wait is mandatory
	// here (bench, Bronze, 2026-10-29): the firmware answers the face door while
	// it is dying, and waitOrbBack's first probe reads that corpse as the return,
	// so the verify dialed a mid-reboot ledger, found the menu still on the glass,
	// and refused a park that had actually landed.
	live, ok := s.waitOrbCycle(ctx, ip, installRebootWait,
		beatFor(send, "face", refuse("hub.line.install.waiting-through-the-park-s-reboot")))
	if !ok {
		return true, refuse("hub.line.install.no-return-after-the-face-park", "secs", int(installRebootWait/time.Second))
	}
	s.setOrbIP(live)
	send(installStep{Step: "face", Action: "parked"}.say("hub.line.install.the-clock-is-the-glass"))
	return true, nil
}

// The install poll's leash, unchanged from S5's seed for its documented reason: the door
// acks the QUEUE and never the landing, so the seed watches the ledger the way the Apps
// face does. themeStoreBudget's posture applies — a device still saying busy outruns the
// soft deadline once and dies at the hard stop, rather than at a timeout that would
// re-issue a job the worker already holds. Vars, so a test can run the ladder on a clock
// a copy cannot hide behind.
var (
	installWait = 45 * time.Second
	installPoll = 1000 * time.Millisecond
	installHard = 4 * time.Minute
	// installRebootWait is the patience every post-reboot wait spends. 75 s was
	// the first cut and it bailed on live boards: the store's own reboot cuts
	// this firmware's WiFi for longer than that, and the wait dialled only the
	// address it started with, so a board that took a fresh lease during the
	// silence was waited for at a dead address until the budget died (owner
	// report, 2026-10-29 PM: every join-time seed after the first store died
	// on "i/o timeout" against the old lease). 3 minutes covers the boot, the
	// rejoin and the DHCP round trip, and waitOrbBack re-asks WHERE the chip
	// lives on every miss, so the window follows the board instead of the lease.
	installRebootWait = 3 * time.Minute
)

// installStep is one streamed line of an install run, NDJSON the way /api/flash and
// /api/provision stream theirs — an install crosses WiFi and takes minutes, and a silent
// spinner over that is indistinguishable from a hang.
type installStep struct {
	Step   string `json:"step"`   // a slug, "theme", or "install" for the run itself
	Action string `json:"action"` // uploaded, installing, installed, enabled, uploaded-theme, storing, stored, rebooting, parking, parked, skipped, unchecked, done, refused
	Note   string `json:"note,omitempty"`
	// Phase names the plan entry the line belongs to, and Plan rides the run's first line
	// (action "plan") with every entry, so the panel can say "step 3 of 7" and give a byte
	// transfer a bar and a wait only the orb can end a timer (owner, 2026-11-06: the bar sat
	// at 100% through the slot write, the store and both reboots, saying only "waiting").
	Phase string     `json:"phase,omitempty"`
	Plan  []planStep `json:"plan,omitempty"`
	// AppMissing names, on a run's final "done" line, the theme's app that is not installed
	// on the orb the theme just landed on (§63): the theme is filed and chosen for later,
	// and the page offers the install the row could not do itself.
	AppMissing string `json:"app_missing,omitempty"`
	// Code and Vars are Note's words (P1-11c): the page draws the note from them, and Note keeps
	// the English for a reader that is not a page. say sets all three from one entry.
	Code string         `json:"code,omitempty"`
	Vars map[string]any `json:"vars,omitempty"`
}

// say is the step with its note from the hub's words: code an entry of web/words.en.js, kv its
// placeholders as name, value pairs.
func (st installStep) say(code string, kv ...any) installStep {
	r := refuse(code, kv...)
	st.Note, st.Code, st.Vars = r.Error(), r.Code, r.Vars
	return st
}

// sayErr is the step with its note from an error: a sentence of the hub's words keeps its code
// and vars, so the page draws it; any other error (an orb's own sentence, a lower layer's) is
// its text, as every note was before.
func (st installStep) sayErr(err error) installStep {
	if r, ok := err.(*hubRefusal); ok {
		st.Note, st.Code, st.Vars = r.Error(), r.Code, r.Vars
		return st
	}
	st.Note = err.Error()
	return st
}

// errWords is an error as another sentence's var: a sentence of the hub's words rides as itself
// (it marshals as {code, vars}, and said() draws it), anything else as its text, which is data.
func errWords(err error) any {
	if r, ok := err.(*hubRefusal); ok {
		return r
	}
	return err.Error()
}

// kbLine is a byte-counted stage's note, "N of M KB": the page's bar reads sent and total off
// its vars, and a reader that is not a page reads the English as it always did.
func (st installStep) kbLine(done, total int64) installStep {
	return st.say("hub.line.install.kb-of-kb", "sent", done/1024, "total", total/1024)
}

// planStep is one entry of a run's plan. Kind is "bytes" for a transfer the bar can
// measure and "wait" for one only the orb can end (a slot write, a store, a reboot);
// Budget is a wait's give-up point in seconds, so the panel can say how long it will try.
type planStep struct {
	ID     string `json:"id"`
	Label  string `json:"label"`
	Kind   string `json:"kind"`
	Budget int    `json:"budget,omitempty"`
	// Label's words, as installStep's Code and Vars are its Note's
	Code string         `json:"code,omitempty"`
	Vars map[string]any `json:"vars,omitempty"`
}

// planLabel is a plan entry whose label is the hub's words: code an entry of web/words.en.js,
// kv its placeholders as name, value pairs, after the entry's id, kind and budget
func planLabel(code, id, kind string, budget int, kv ...any) planStep {
	r := refuse(code, kv...)
	return planStep{ID: id, Label: r.Error(), Kind: kind, Budget: budget, Code: r.Code, Vars: r.Vars}
}

// runPhases stamps each line of a run with the plan entry it belongs to. The ladder's own
// sends stay as they are: their actions already say which stage spoke, and a wait inherits
// the stage it sits in. installRun names the two stages no action marks — the opening
// check and the restart behind an install — by setting cur itself.
type runPhases struct {
	cur, theme string
	chooses    bool // the orb's store chooses (themeSteps' two rows)
}

func (p *runPhases) stamp(send func(installStep)) func(installStep) {
	return func(st installStep) {
		if st.Phase == "" {
			p.cur = p.phaseOf(st)
			st.Phase = p.cur
		}
		send(st)
	}
}

func (p *runPhases) phaseOf(st installStep) string {
	switch st.Step {
	case "theme":
		if ph := themePhase(st.Action, p.chooses); ph != "" {
			return ph + ":" + p.theme
		}
	case "install", "slate", "face", "verify":
	default: // a slug
		switch st.Action {
		case "uploading":
			return "send:" + st.Step
		case "uploaded", "installing", "installed", "loaded", "skipped":
			return "install:" + st.Step
		case "restarted":
			return "restart"
		}
	}
	return p.cur
}

// installPlan is the run's plan, written before the first dial: every stage the run can
// reach, in order. A stage the orb makes unnecessary (the card already holds the file, the
// card already carries a theme) is still listed, and the panel marks it skipped, so the
// count an owner reads at the start is the count they watch finish.
//
// A theme seed's rows are listed only for an app the card does not already dress (seeded
// names the ones it does, by cardHoldsSeed's rule): on a card with themes every seed row
// read "not needed" under every app (owner, 2026-11-09). seeded nil (the card did not
// answer) lists them all.
//
// The restart row follows the same rule one step further (§63): on firmware that lands a new
// app live, a run of new apps cannot owe a restart at all, and a plan row that can only end
// "not needed" is a row the owner should never have been shown. installed names the run's
// slugs that already have a row — the updates, whose restart step C keeps owed — so live
// firmware lists the row only when the run can still reach it.
//
// spare names the starter apps whose shelf second theme the automatic arm files behind the
// run (fileStarterSecondThemes, plan §72). Each gets its own row at the end, so the list
// shows the two copies that land rather than one row carrying both (bench v1.9.16 step 1).
func installPlan(lib *Library, slugs []string, card, chooses, live bool, installed map[string]bool, seeded, keeps, spare map[string]bool) []planStep {
	titles := map[string]string{}
	p := &LibraryPayload{}
	lib.listApps(p) // both layers: a closed app's title is in the container the hub carries
	for _, a := range p.Apps {
		if a.Title != "" {
			titles[a.Slug] = a.Title
		}
	}
	title := func(slug string) string {
		if t := titles[slug]; t != "" {
			return t
		}
		return slug
	}
	secs := func(d time.Duration) int { return int(d / time.Second) }
	restart := secs(cycleQuietGrace + installRebootWait)
	// early: the seeds that go before the apps (an app already on the dial, on firmware that
	// chooses); the rest go after. The firmware's store refuses a theme for an app that is not
	// installed ("no installed app wears that theme"), so a new app's theme always follows
	// its install (owner, Gold, 2026-11-10: a first Flights install refused its seed).
	early := func(slug string) bool { return chooses && installed[slug] }
	seedRows := func(before bool) []planStep {
		var rows []planStep
		for _, slug := range slugs {
			if !seedSlug(lib, slug, seeded) || early(slug) != before {
				continue
			}
			steps := themeSteps(refuse("hub.line.install.title-s-theme", "title", title(slug)), restart, chooses)
			if keeps[slug] {
				// an update over the owner's choice only files its seed: the copy is its one
				// stage (owner B5, keepsOwners)
				steps = []planStep{planLabel("hub.line.install.plan-copying-the-new-default", "theme-send", "bytes", 0, "title", title(slug))}
			}
			for _, st := range steps {
				st.ID += ":" + slug
				rows = append(rows, st)
			}
		}
		return rows
	}
	plan := []planStep{planLabel("hub.line.install.plan-checking-the-orb", "check", "wait", restart)}
	// On firmware whose store chooses without rebooting, the seed rows come FIRST: the run
	// seeds every theme it can and installs the apps behind them, so the one restart it
	// ends with boots each app wearing its theme. The rows are listed where the run walks
	// them (owner, 2026-11-09).
	plan = append(plan, seedRows(true)...)
	for _, slug := range slugs {
		if !card {
			plan = append(plan, planLabel("hub.line.install.plan-sending-to-the-card", "send:"+slug, "bytes", 0, "title", title(slug)))
		}
		plan = append(plan, planLabel("hub.line.install.plan-installing", "install:"+slug, "wait", secs(installHard), "title", title(slug)))
	}
	if !live || owesOne(slugs, installed) {
		plan = append(plan, planLabel("hub.line.install.plan-restarting-the-orb", "restart", "wait", restart))
	}
	plan = append(plan, seedRows(false)...)
	for _, slug := range slugs {
		if spare[slug] {
			plan = append(plan, planLabel("hub.line.install.plan-copying-the-second-theme", spareThemePhase(slug), "bytes", 0, "title", title(slug)))
		}
	}
	return plan
}

// spareThemePhase is the plan row a starter app's second theme is copied under.
func spareThemePhase(slug string) string { return "theme-spare:" + slug }

// owesOne reports whether any slug in the run already has a row on the dial, which on live
// firmware is the one case that still ends in a restart: an app built this boot cannot have
// its row refilled under a live page, so its update is owed and rebooted as before §63.
func owesOne(slugs []string, installed map[string]bool) bool {
	for _, slug := range slugs {
		if installed[slug] {
			return true
		}
	}
	return false
}

// installedSet narrows a ledger to the run's own question: which of these slugs already have
// a row on this dial, and so would be an update rather than a first landing.
func installedSet(list *orbnet.AppList, slugs []string) map[string]bool {
	set := map[string]bool{}
	if list == nil {
		return set
	}
	for _, row := range list.Installed {
		for _, slug := range slugs {
			if row.Slug == slug {
				set[slug] = true
			}
		}
	}
	return set
}

// cardHoldsSeed is the seed gate's card half: does the card already carry what a seed for
// this app would bring? A card the answer did not list is the owner's, left alone. For a
// first landing any theme of the app's own is enough — the owner's shelf, not the hub's
// default. For an update (the app already has a row on the dial) the question is whether the
// card holds the shelf's default theme for the app by its container ID: an update whose
// release brings a new default puts that default on the card (Gold bench F31, owner
// 2026-11-23: weather v1.9.0 landed and Gold had no Scope until the owner loaded it by hand)
// and the app keeps wearing the theme the owner chose (owner B5, 2026-11-23: "new default on
// the card, keep the owner's choice"; installTheme files it with keep). A default the owner
// deleted comes back on the card the same way and is still never worn (keepsOwners). Once
// the default is on the card a later update asks nothing more; nothing on the card is
// deleted. A shelf with no readable default for the app answers as a first landing does.
func cardHoldsSeed(lib *Library, tl *orbnet.ThemeList, slug string, update bool) bool {
	if len(tl.Themes) == 0 && tl.CardCount > 0 {
		return true
	}
	want := ""
	if update {
		want = lib.appThemeID(slug)
	}
	for _, t := range tl.Themes {
		if app := t.App; app == slug || (app == "" && slug == "clock") {
			if want == "" || t.ID == want {
				return true
			}
		}
	}
	return false
}

// keepsOwners answers whether an update's seed for this app is filed without being worn
// (owner B5, 2026-11-23: "new default on the card, keep the owner's choice"): the card
// carries a theme of the app's that is not the seed (cardHoldsSeed already said the seed is
// absent), so the app wears the owner's choice and keeps wearing it, and a default the owner
// deleted goes back on the card unworn. A card with no theme of the app's holds no choice to
// keep: the seed is worn as a first landing's is, or the app has no face at all (the clock
// draws nothing; the join run's seed, 2026-10-29).
func keepsOwners(tl *orbnet.ThemeList, slug string) bool {
	for _, t := range tl.Themes {
		if app := t.App; app == slug || (app == "" && slug == "clock") {
			return true
		}
	}
	return false
}

// seedSlug is the seed gate, written once because the plan, the pre-app seed and the
// post-app seed all walk it: the clock always asks (a clock with no face draws nothing, and
// a library with no theme is an error worth saying); another app only when the library has
// one for it; and neither when the card already carries what the seed would bring
// (cardHoldsSeed), which is why the plan lists no rows for it either (seeded nil — the card
// did not answer — lists them all).
func seedSlug(lib *Library, slug string, seeded map[string]bool) bool {
	if slug != "clock" && !lib.hasAppTheme(slug) {
		return false
	}
	return seeded == nil || !seeded[slug]
}

// themeSteps is a theme install's stages, the same five wherever a theme goes on: the
// file crosses to the SD card (under a running dial since OS v1.6.4), the orb checks it, the theme area packs
// the other apps' themes down when this one will not fit as it stands, the copy moves the
// theme into flash, and the orb restarts to wear it (owner, 2026-11-06). Making room is
// skipped on the rows when the orb never reports it. Older firmware reports no stage at
// all, and its whole store then shows on the check row.
//
// Firmware that chooses a theme rather than storing it into flash and rebooting
// (storeNoRebootFW) has two: the copy to the card, then the check and the choice that put
// it on the dial; the move into flash is the app's fill, behind its own face, after the run
// (owner, 2026-11-09: "way too many steps that are no longer applicable").
//
// what names the theme: a name (data) or a phrase of the hub's words such as "Clock's theme"
// (a *hubRefusal, which rides the label's vars as {code, vars}).
func themeSteps(what any, restart int, chooses bool) []planStep {
	store := int(themeStoreBudget / time.Second)
	if chooses {
		return []planStep{
			planLabel("hub.line.install.plan-copying-to-the-sd-card", "theme-send", "bytes", 0, "what", what),
			planLabel("hub.line.install.plan-putting-the-theme-on-the-dial", "theme-check", "wait", store),
		}
	}
	return []planStep{
		planLabel("hub.line.install.plan-copying-to-the-sd-card", "theme-send", "bytes", 0, "what", what),
		planLabel("hub.line.install.plan-checking-the-theme-file", "theme-check", "wait", store),
		planLabel("hub.line.install.plan-making-room-in-flash", "theme-room", "bytes", 0),
		planLabel("hub.line.install.plan-moving-the-theme-into-flash", "theme-store", "bytes", 0),
		planLabel("hub.line.install.plan-putting-the-theme-on-the-dial", "theme-restart", "wait", restart),
	}
}

// themePhase maps a theme line's action to its themeSteps row; "" leaves the line on the
// row it is already on (a wait's beat).
func themePhase(action string, chooses bool) string {
	if chooses {
		switch action {
		case "uploading", "uploaded-theme", "skipped", "unchecked", "filed":
			return "theme-send"
		case "storing", "checking-file", "making-room", "moving", "stored", "rebooting", "worn":
			return "theme-check"
		}
		return ""
	}
	switch action {
	case "uploading", "uploaded-theme", "skipped", "unchecked", "filed":
		return "theme-send"
	case "storing", "checking-file":
		return "theme-check"
	case "making-room":
		return "theme-room"
	case "moving", "stored":
		return "theme-store"
	case "rebooting", "worn":
		return "theme-restart"
	}
	return ""
}

// storeStages turns the stages a running store reports into step lines: one when the
// stage changes, and one per ~5% of its bytes, so a 2.8 MB move is a bar that fills and
// not a row that sits. "rebooting" is the caller's own line.
func storeStages(send func(installStep), step string) storeStage {
	last, lastPct := "", -1
	return func(stage string, done, total uint32) {
		action := map[string]string{"checking": "checking-file", "parking": "checking-file",
			"making room": "making-room", "storing": "moving"}[stage]
		if action == "" {
			return
		}
		pct := -1
		if total > 0 {
			pct = int(uint64(done) * 100 / uint64(total))
		}
		if stage == last && (pct < 0 || (pct-lastPct < 5 && pct != 100) || pct == lastPct) {
			return
		}
		last, lastPct = stage, pct
		st := installStep{Step: step, Action: action}
		if total > 0 {
			st = st.kbLine(int64(done), int64(total))
		}
		send(st)
	}
}

// h_libraryInstall runs one install for one orb and streams the steps. It is the press, and it
// is also what the automatic arm calls, so the two paths cannot drift apart the way a
// route and its separate caller could.
//
// The gates are every device-dialing route's: the address must be one this hub learned
// (checkedTarget), and the route stands behind the launch token at registration because
// it writes to somebody's board.
func (s *Server) h_libraryInstall(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, hubSay("hub.http.post-only"), http.StatusMethodNotAllowed)
		return
	}
	ip := strings.TrimSpace(r.URL.Query().Get("ip"))
	only := strings.TrimSpace(r.URL.Query().Get("only"))
	automatic := r.URL.Query().Get("auto") == "1"
	// D38: the row's Update press. The shelf's copy rides to the card even when
	// the card already holds a readable file and the dial already runs the slug:
	// the press was earned by the shelf being NEWER, and a run that skipped its
	// way to nothing would let the button lie.
	force := r.URL.Query().Get("force") == "1"
	// D38: the row's Install press when the CARD already holds a readable copy. The
	// shelf's bytes need not cross the room a second time to install a file the card
	// already holds, but the press still runs the streamed ladder so the owner sees
	// installing / installed / enabled instead of a silent POST and a spinner.
	card := r.URL.Query().Get("card") == "1"
	if _, ok := s.checkedTarget(w, ip, "", false); !ok {
		return
	}
	if automatic && s.noAutoInstall {
		s.jsonErrOf(w, refuse("hub.refuse.the-automatic-install-is-off"))
		return
	}
	release, rerr := s.holdDevicePort(r.Context(), ip, deviceTimeout)
	if rerr != nil {
		s.jsonErr(w, rerr.Error())
		return
	}
	defer release()

	flusher, _ := w.(http.Flusher)
	send := func(st installStep) {
		b, _ := json.Marshal(st)
		w.Write(append(b, "\n"...))
		if flusher != nil {
			flusher.Flush()
		}
	}

	// The automatic arm keeps its own ledger of the run it is watching: which starter apps
	// reached the dial and which dressed themselves, so the second-theme filing behind the
	// run answers to the lines the operator watched rather than to a flag the ladder could
	// forget to set. A hand press is not watched; it files nothing.
	run2 := (*automaticRunTrack)(nil)
	if automatic {
		run2 = newAutomaticRunTrack()
		raw := send
		send = func(st installStep) {
			run2.observe(st)
			raw(st)
		}
	}

	// A join-time run carries three apps and three faces, with a reboot and a verify behind
	// them: 12 minutes was the clock's leash, and the starter set needs roughly the same
	// again over and above it. A hand press keeps the old number; it never runs more than a
	// batch of apps it was asked for.
	ctx, cancel := context.WithTimeout(r.Context(), time.Duration(runMinutesFor(automatic))*time.Minute)
	defer cancel()
	// The join-time seed ends in a park and a verify after the run, and those are a stage
	// the owner waits through too: the plan names it, and every line after the run is its.
	verifying := false
	if automatic {
		raw := send
		send = func(st installStep) {
			if st.Action == "plan" {
				st.Plan = append(st.Plan, planLabel("hub.line.install.plan-checking-the-orb-is-ready",
					"verify", "wait", int(installRebootWait/time.Second)))
			}
			if verifying && st.Phase == "" {
				st.Phase = "verify"
			}
			raw(st)
		}
	}
	// A board this hub just adopted arrives wearing the shipped baseline and nothing
	// else, so what it carries is erased before the baseline goes on. Only the automatic
	// arm wipes: a hand press means an operator is holding the shelf, and an operator who
	// pressed Install on their own orb never asked for a wipe (see cleanslate.go).
	slateMAC := ""
	if automatic {
		slateMAC = s.slateForIP(ip)
		if s.seedEndsWithoutCard(ctx, ip, slateMAC, send) {
			return
		}
		// D38's leave-the-owner's-shelf-alone rule used to live in the page, ahead of this
		// route, and it gated out the one case it must not: a board whose SD card still
		// carries the last orb life's containers — which is every lonely-erased board, since
		// a ROM chip erase does not touch the card. The leftovers read as the owner's doing,
		// the seed never ran, and the first flash of a new orb kept a shelf of stale apps and
		// got no face (bench, 2026-10-29). The gate now reads the same ledger from the same
		// place the wipe does, so an adoption outranks it and an owner's curated shelf still
		// stands. An unreadable ledger falls through and lets the ladder decide, as before.
		if !s.slate.pending(slateMAC) {
			if held, err := s.shelfHoldsOwnersContent(ip); err == nil && held {
				// A standing shelf only outranks the seed when the shelf WORKS. The bench
				// (2026-10-29, Bronze): a leftover hollow row read as owner content, this
				// run skipped to done, and the page headline claimed the clock was on the
				// glass while the card held zero files. A skip must earn its `done` on the
				// same post-read the ladder earns on; a shelf that cannot answer it is
				// reseeded, not skipped — the ladder's own hollow-row gate refills a dead
				// promise and installTheme stands down the moment the card carries themes.
				if verr := s.verifySeedRun(ctx, ip, send); verr == nil {
					send(installStep{Step: "install", Action: "skipped"}.say("hub.line.install.the-owner-s-shelf-stands"))
					send(installStep{Step: "install", Action: "done"})
					return
				} else {
					log.Printf("orb-manager: the standing shelf on %s did not verify (%s); reseeding the baseline", ip, verr.Error())
					send(installStep{Step: "install", Action: "reseeding"}.say("hub.line.install.refilling-it-from-the-library", "why", errWords(verr)))
				}
			}
		}
	}
	if slateMAC != "" && s.slate.pending(slateMAC) {
		send(installStep{Step: "slate", Action: "wiping"}.say("hub.line.install.first-flash-of-a-new-orb"))
		if err := s.cleanSlate(ctx, ip, send); err != nil {
			log.Printf("orb-manager: the clean slate on %s was refused: %s", ip, err.Error())
			send(installStep{Step: "slate", Action: "refused"}.sayErr(err))
			s.jsonErrOf(w, err)
			return
		}
	}
	// The automatic arm answers for the starter set, not for whatever `only` the page
	// happened to hold: three fixed apps with one designated face each (seed.go's
	// starterApps), and an operator's library additions wait for a press. A slug the library
	// cannot install is said as a skip line rather than refused: a hub whose shelf lost
	// News still clothes a new orb's clock and flights, and the row tells the owner which
	// one did not go out. Nothing loadable is the one ending that must be loud.
	if automatic {
		only = strings.Join(starterAppSlugs(s.library(), send), ",")
		if only == "" {
			err := refuse("hub.line.install.no-loadable-app", "dir", s.library().AppsDir)
			log.Printf("orb-manager: the join seed on %s had no starter app to send: %s", ip, err.Error())
			send(installStep{Step: "install", Action: "refused"}.sayErr(err))
			return
		}
	}
	if err := s.installRunWith(ctx, ip, only, force, card, automatic, send); err != nil {
		// The step goes to the browser AND the log. A run that fails after a reboot
		// can leave the page before the line does — the whole ladder then disappears
		// with the tab, and the hub's log shows only the probe exemption that said
		// "installing" (bench, new board, 2026-10-29). The operator needs the reason
		// after the tab is gone.
		log.Printf("orb-manager: the library install on %s was refused (only=%q force=%v card=%v): %s",
			ip, only, force, card, err.Error())
		send(installStep{Step: "install", Action: "refused"}.sayErr(err))
		return
	}
	// Every starter app that reached the dial in this run also files its shelf's second
	// theme, unworn (plan §72): a new orb arrives with a choice on its card, not a single
	// face. This sits behind the run rather than inside it because a per-row press must not
	// file anything it was never asked for, and because the filing owes a step to each app
	// the run dressed.
	s.fileStarterSecondThemes(ctx, ip, run2, send)
	// On the automatic arm the run's `done` is not the end of the story. installRun reports
	// installed off the ledger row and the theme step, and a row is a promise rather than the
	// bytes behind it — the bench caught a hub printing installed with nothing on the card
	// twice on 2026-10-29. verifySeed re-reads the device's own answers and only a clean
	// verdict lets the adoption finish. A failure here leaves the slate armed, so the next
	// announce retries the whole seed rather than leaving a board half-installed and marked
	// done (see cleanslate.go and the retry note below). The gate is NOT conditioned on the
	// slate mark: a board this hub adopts from a row it cannot map (a lease moved, a grants
	// row lost) is exactly a board whose green must be earned, and verify reads only.
	if automatic {
		verifying = true
		send(installStep{Step: "verify", Action: "checking"}.say("hub.line.install.reading-back-the-apps-their-faces-and-the-glass"))
		// The ladder's last steps reboot the board, and the chip may answer at a
		// different address when it comes back. Verify the CHIP, not the address
		// the run happened to start on.
		if live, ok := s.waitOrbBack(ctx, ip, installRebootWait); ok {
			ip = live
		}
		// Park the glass, then wait out the boot the park armed, then read the ledger
		// again. The order is the fix: installTheme stands down on a card that already
		// carries themes, and the theme store was the only network path that ever wrote
		// the resume record — so a seeded clock could finish enabled, backed and themed
		// with the menu still on the glass (owner ruling, 2026-10-29). A park that comes
		// back `parked` armed no boot and costs nothing. A dial too old for the door
		// drops the gate to the five facts and says the knob flick out loud, because the
		// hub cannot move a glass it has no handle on and must not call that a green.
		gated, prerr := s.parkGlass(ctx, ip, send)
		if prerr != nil {
			log.Printf("orb-manager: the join seed on %s could not park the glass: %s", ip, prerr.Error())
			send(installStep{Step: "install", Action: "refused"}.sayErr(prerr))
			return
		}
		var verr error
		if gated {
			verr = s.verifySeededGlass(ctx, ip, send)
		} else {
			verr = s.verifySeedRun(ctx, ip, send)
		}
		if verr != nil {
			log.Printf("orb-manager: the join seed on %s did not verify: %s", ip, verr.Error())
			send(installStep{Step: "install", Action: "refused"}.sayErr(verr))
			return
		}
	}
	send(installStep{Step: "install", Action: "done"})
	// The adoption is only over when the baseline landed on top of the wipe. Consuming
	// the mark here means a run that died midway is retried on the next announce rather
	// than leaving a board half-seeded and marked done.
	if slateMAC != "" {
		s.slate.clear(slateMAC)
	}
	log.Printf("orb-manager: installed the library on %s (only=%q auto=%v)", ip, only, automatic)
}

// seedEndsWithoutCard is the join seed's first read. A new orb with no SD card is a finished
// setup, not a failed one: the firmware and the WiFi are on it, and only the apps wait for a
// card (owner, 2026-11-07: the seed "errored out on the app copy" with no word that things
// were fine). It streams `nocard` with the next step and a `done`, and the page words the
// ending. The slate mark goes with it, because a board with no card has nothing for a wipe to
// clear, and a mark left standing would wipe the apps the owner installs by hand on the next
// join. A card the orb cannot read is the same ending with the orb's own reason in front: the
// fix is the card, and the apps follow it. A ledger that does not answer decides nothing here;
// the ladder's own patient reads take it from there.
//
// "No card in the socket" is not a verdict: orb_sd_why says it before the boot's first try at
// the socket, and a setup boot never tries (sdw §4.3), so it says it for the whole 120 s the
// hotspot stays up after the lease. Setup over the cable reaches this read inside that window,
// and a clean install with a card in ended "no SD card" (bench, 2026-12-05). So that answer is
// waited out (awaitCardRead) through the restart into the dial, which reads the card.
func (s *Server) seedEndsWithoutCard(ctx context.Context, ip, slateMAC string, send func(installStep)) bool {
	listing, err := s.awaitCardRead(ctx, ip, send)
	if err != nil || listing.Mounted {
		return false
	}
	log.Printf("orb-manager: the join seed on %s found no usable SD card (%s); setup ends without apps", ip, listing.Why)
	if slateMAC != "" {
		s.slate.clear(slateMAC)
	}
	send(installStep{Step: "install", Action: "nocard"}.sayErr(noCardSentence(listing.Why)))
	send(installStep{Step: "install", Action: "done"})
	return true
}

// cardNotReadYet is orb_sd_why's answer before the boot's first try at the socket (orb_sd.c):
// a setup boot's for its whole life, and a dial boot's for the moment before orb_sd_init.
const cardNotReadYet = "no card in the socket"

// seedCardWait bounds the wait for an orb to read its card: a setup boot holds its hotspot
// 120 s after the lease (CONFIG_ORB_NET_AP_HOLD_S) and the restart takes seconds more.
// seedCardBeat is how often the wait says so: the join page gives a silent seed four minutes.
var (
	seedCardWait = 4 * time.Minute
	seedCardPoll = 2 * time.Second
	seedCardBeat = time.Minute
)

// awaitCardRead is the ledger once the orb has tried its card. A first read that fails is
// returned as it is (the ladder decides). After that, a read the restart interrupts is part
// of the wait, and the wait ending without a verdict returns the last answer it had.
func (s *Server) awaitCardRead(ctx context.Context, ip string, send func(installStep)) (*orbnet.AppList, error) {
	listing, err := s.device.AppsList(ip)
	if err != nil || listing.Mounted || listing.Why != cardNotReadYet {
		return listing, err
	}
	log.Printf("orb-manager: %s has not read its SD card yet this boot; waiting up to %s for it", ip, seedCardWait)
	deadline := time.Now().Add(seedCardWait)
	var said time.Time
	for {
		if time.Since(said) >= seedCardBeat {
			send(installStep{Step: "install", Action: "waiting"}.say("hub.line.install.waiting-for-the-restart-after-wifi"))
			said = time.Now()
		}
		select {
		case <-ctx.Done():
			return listing, nil
		case <-time.After(seedCardPoll):
		}
		if l, e := s.device.AppsList(ip); e == nil {
			listing = l
			if l.Mounted || l.Why != cardNotReadYet {
				log.Printf("orb-manager: %s read its SD card (mounted %v)", ip, l.Mounted)
				return l, nil
			}
		}
		if time.Now().After(deadline) {
			return listing, nil
		}
	}
}

// noCardSentence is the join seed's word for a new orb with no usable SD card: setup is
// done, and the apps follow once a card is in. why is the orb's own reason (orb_sd_why):
// an empty socket answers "no card answered" after its boot try, a card in a format the orb
// cannot read names the format. The Apps tab's Install press is the same ladder the seed
// runs, and a clock install brings its face with it.
func noCardSentence(why string) *hubRefusal {
	if why != "" && !strings.HasPrefix(why, "no card") {
		return refuse("hub.line.install.cannot-use-the-sd-card", "why", why)
	}
	return refuse("hub.line.install.no-sd-card")
}

// installRun is the route's body. With only set it sends exactly the comma list it names
// and nothing else: the automatic arm's shape (the starter set, one list), and also what a
// per-row press asks for. With only empty it
// walks the library's app listing in slug order. Either way a theme step follows the app it
// themes once that app is live on the dial (D36's rule: a theme rides with its app, so a
// board whose owner keeps only the picker never takes a theme nobody asked for). The rule is
// written for one app because D36 met one app: its skeleton-riding-clause has stood for the
// whole seed since. It does not now. The join run asks for the starter list with the clock at
// its head, and the theme step runs for each dressed app that wears no seed, so News and
// Flights dress in theirs exactly as the clock dresses in skeleton; the one board with no
// face yet, the owner's own picker-only press, still reaches no theme step at all. force
// belongs to a single-slug press only; the full run stays ask-first, because the run is a
// refill and the refill does not overwrite a shelf the owner curated (D38). card (D38's
// Install press on a card-resident row) pairs with exactly one only: the ladder runs with
// NO shelf blob at all, so nothing re-uploads and the card's own readable copy installs —
// but every step still streams, because a press without visible steps is a press the
// owner cannot trust.
func (s *Server) installRun(ctx context.Context, ip, only string, force, card bool, send func(installStep)) error {
	return s.installRunWith(ctx, ip, only, force, card, false, send)
}

// installRunWith is installRun with the automatic arm's one extra: spares lists the starter
// apps' second-theme copies in the plan (fileStarterSecondThemes files them behind the run).
func (s *Server) installRunWith(ctx context.Context, ip, only string, force, card, spares bool, send func(installStep)) error {
	lib := s.library()
	slugs := []string{}
	if only != "" {
		// a comma list is Update everything's batch: every app in one run, one restart
		for _, s := range strings.Split(only, ",") {
			if s = strings.TrimSpace(s); s != "" && !slices.Contains(slugs, s) {
				slugs = append(slugs, s)
			}
		}
	} else {
		p := &LibraryPayload{}
		lib.listApps(p)
		for _, a := range p.Apps {
			slugs = append(slugs, a.Slug)
		}
		if len(slugs) == 0 {
			return refuse("hub.line.install.no-loadable-app", "dir", lib.AppsDir)
		}
	}
	if card && len(slugs) != 1 {
		return refuse("hub.line.install.card-only-names-one-slug")
	}
	phases := &runPhases{cur: "check", chooses: !s.storeReboots(ip)}
	// The plan's restart row is decided by the same fact the run's waits are gated on, and the
	// plan is the run's first streamed line, so the ledger is asked before the plan is written.
	// The read below stays the run's authority — it is the one that waits a boot out and
	// refuses an unusable card — and this one answers only the question the plan must already
	// answer: a board that will not say is read as the firmware that reboots.
	preRead, preErr := s.device.AppsList(ip)
	live := preErr == nil && preRead.LandsLive()
	var installed map[string]bool
	if preErr == nil {
		installed = installedSet(preRead, slugs)
	}
	// Which slugs the card already dresses, read after the ledger because an update asks a
	// different question than a first landing (cardHoldsSeed).
	// keeps names the updates whose seed is filed without being chosen (keepsOwners), which
	// an orb before removeNoRebootFW cannot do: there such an update brings no theme rather
	// than one the app would then wear (owner B5).
	var seeded, keeps map[string]bool
	if tl, terr := s.themeListRidingOutLane(ip); terr == nil {
		files := !s.firmwareBefore(ip, removeNoRebootFW)
		seeded, keeps = map[string]bool{}, map[string]bool{}
		for _, slug := range slugs {
			keeps[slug] = installed[slug] && keepsOwners(tl, slug)
			seeded[slug] = cardHoldsSeed(lib, tl, slug, installed[slug]) || (keeps[slug] && !files)
		}
	}
	// spares (the automatic arm): the starter apps whose second theme is filed behind the run,
	// by the very rules fileSecondTheme stands down on that the plan can know before a dial.
	var spare map[string]bool
	if spares && !s.firmwareBefore(ip, removeNoRebootFW) {
		spare = map[string]bool{}
		for _, slug := range slugs {
			spare[slug] = lib.secondTheme(slug, starterWears(slug)) != ""
		}
	}
	send(installStep{Step: "install", Action: "plan", Phase: "check", Plan: installPlan(lib, slugs, card, phases.chooses, live, installed, seeded, keeps, spare)})
	send = phases.stamp(send)
	st, err := s.device.Status(ip)
	if err != nil {
		// A board that does not answer the ladder's first dial is usually mid-boot
		// from the commit its own join just made — the seed fires seconds after the
		// join dialog sees one status line, and the config apply reboots right
		// behind it (owner report, 2026-10-29 PM: every join seed died here, and
		// the clock and theme never went out). Wait the boot out on the CHIP —
		// following its lease — and only then call the run refused.
		send(installStep{Step: "install", Action: "waiting"}.say("hub.line.install.waiting-through-its-boot-before-the-run"))
		var back bool
		ip, back = s.waitOrbBack(ctx, ip, installRebootWait,
			beatFor(send, "install", refuse("hub.line.install.waiting-through-its-boot")))
		if !back {
			return refuse("hub.line.install.no-status", "err", errWords(err))
		}
		if st, err = s.device.Status(ip); err != nil {
			return refuse("hub.line.install.no-status", "err", errWords(err))
		}
	}
	if v, ok := firmware.ParseVersion(st.FW); !ok {
		return refuse("hub.line.install.not-a-versioned-firmware", "fw", strconv.Quote(st.FW), "need", installMinFW)
	} else if v.Compare(installMinVersion()) < 0 {
		return refuse("hub.line.install.firmware-too-old", "fw", st.FW, "need", installMinFW)
	}
	listing, err := s.device.AppsList(ip)
	if err != nil {
		// A status line can come from a board that is already dying — the reboot
		// door answers its last request while it shuts its WiFi down — and a
		// freshly booted board takes longer to re-scan its card than the 8 s a
		// control dial allows. The read that opens the run gets one silence-first
		// wait and one re-hand (bench, 2026-10-29 PM: a seed died on exactly this
		// ledger dial thirty seconds into a boot it was otherwise surviving).
		send(installStep{Step: "install", Action: "waiting"}.say("hub.line.install.no-ledger-waiting-through-its-boot"))
		var back bool
		ip, back = s.waitOrbCycle(ctx, ip, installRebootWait,
			beatFor(send, "install", refuse("hub.line.install.waiting-through-its-boot-for-the-ledger")))
		if back {
			listing, err = s.device.AppsList(ip)
		}
		if err != nil {
			return refuse("hub.line.install.no-app-ledger", "err", errWords(err))
		}
	}
	if !listing.Mounted {
		if listing.Why != "" && listing.Why != "no card in the socket" {
			return refuse("hub.line.install.the-sd-card-is-not-usable", "why", listing.Why)
		}
		return refuse("hub.line.install.no-card-in-the-socket")
	}

	// The theme goes on BEFORE the apps whenever the store chooses rather than reboots
	// (owner, 2026-11-09: "We install the app, we reboot, then we install the theme. Why
	// don't we just install the app, we install the theme and then reboot as the last
	// thing?"). The firmware's store files a choice for an app that is not installed yet —
	// it records it and builds the voice bank, and the app reads its choice when it boots —
	// so installAppLive is deliberately NOT asked here: the app is not on the dial yet, and
	// waiting for it is the ordering this step exists to remove. The run's one restart then
	// lands every app already wearing its face. Older firmware reboots on the store itself,
	// so it keeps the old order: install, restart, then seed.
	//
	// A seed that fails here is still the run's error, but it is no longer the run's end. At
	// the old position the apps had already landed when the seed's complaint came, and a pass
	// in front of them that returned at once would take the install down with it — the owner
	// asked for the app, and the theme only dresses it. The first refusal is kept, said on the
	// seed's own row, and returned once the run is through.
	// Bench integration-9b F29: whether each app will install is asked BEFORE anything goes
	// on, not learned from the install's refusal after the theme was stored and the app was
	// on the card. The half the hub can read is the signature's frame against the orb's
	// developer mode (preflightRefusal); a refusal here moves no byte.
	if !card {
		for _, slug := range slugs {
			b, _, err := runBlob(lib, slug)
			if err != nil {
				return err
			}
			if why := preflightRefusal(slug, b, st, preRead); why != nil {
				return why
			}
		}
	}

	var seedErr error
	if phases.chooses {
		for _, slug := range slugs {
			if !seedSlug(lib, slug, seeded) || !installed[slug] {
				continue // a new app's theme follows its install (below)
			}
			phases.theme = slug
			phases.cur = "theme-send:" + slug
			if err := s.installTheme(ctx, ip, slug, true, send); err != nil {
				if seedErr == nil {
					seedErr = err
				}
				log.Printf("orb-manager: %s: seeding %s before the apps: %v", ip, slug, err)
				send(installStep{Step: "theme", Action: "refused"}.sayErr(err))
				continue
			}
		}
	}

	fwv, _ := firmware.ParseVersion(st.FW)
	rebooted := false
	cycled := false // the last install's reboot was seen through to the board's return
	// Several apps on firmware that takes ?defer=1 copy without a restart each, and the
	// run restarts the orb once when the last has landed (owner, 2026-11-09: Update
	// everything restarted the orb after every app). Older firmware restarts per app.
	batch := len(slugs) > 1 && listing.Defers()
	live = listing.LandsLive() // the run's own word, from the read that gates the batch too
	owed := 0                  // deferred installs that landed and wait on the one restart
	restartOwed := func() error {
		if owed == 0 {
			return nil
		}
		owed = 0
		log.Printf("orb-manager: %s took its apps without a restart each; restarting it once", ip)
		if _, err := s.device.Reboot(ip); err != nil {
			return refuse("hub.line.install.refused-the-restart", "err", errWords(err))
		}
		rebooted, cycled = true, false
		return nil
	}
	for _, slug := range slugs {
		var blob []byte
		if !card {
			b, shipped, err := runBlob(lib, slug)
			if err != nil {
				return err
			}
			if shipped {
				send(installStep{Step: slug, Action: "checking"}.say("hub.line.install.sending-the-built-in-copy"))
			}
			// The app's own floor (app.json os_min): an older OS loads it as a failed row
			// with no reason (Gold, 2026-11-04), so the hub says it before a byte moves.
			if need := appOSMin(b); need != "" {
				if nv, ok := firmware.ParseVersion(need); ok && fwv.Compare(nv) < 0 {
					return refuse("hub.line.install.app-needs-newer-firmware", "slug", slug, "need", need, "fw", st.FW)
				}
			}
			if len(b) == 0 {
				return refuse("hub.line.install.not-in-the-library", "slug", slug, "dir", lib.AppsDir)
			}
			blob = b
		}
		landed := false // an install that wrote a slot reboots the orb; a skip does not
		sendOne := func(st installStep) {
			if st.Step == slug && st.Action == "installed" {
				landed = true
				cycled = false
			}
			if st.Step == slug && st.Action == "restarted" {
				cycled = true
			}
			send(st)
		}
		if err := s.installOneApp(ctx, ip, slug, blob, force && only != "", batch, sendOne); err != nil {
			// what already landed still loads: a run that stops half way restarts onto it
			if rerr := restartOwed(); rerr != nil {
				log.Printf("orb-manager: %s: %v", ip, rerr)
			}
			return err
		}
		if batch {
			if landed {
				owed++
			}
			continue
		}
		rebooted = rebooted || landed
	}
	if err := restartOwed(); err != nil {
		return err
	}
	// The theme rides the CLOCK, not the full-library run. The join-time install asks for
	// the starter set (`only=clock,news,flights`), and a clock with no theme on the card has
	// no face to wear: the shell keeps the glass, the row reports installed
	// and enabled, and the owner sees no clock on the dial (bench, new board,
	// 2026-10-29: clean flash plus Wi-Fi setup drew no clock, and the card held zero
	// themes because this step sat behind a gate the join path never opens). D36's
	// rule stands underneath this one: the theme goes only onto a dial the clock is
	// actually on, so a lone color_picker press still seeds nothing. installTheme
	// skips on its own whenever the card already carries themes, so riding every
	// clock run cannot tread on an owner's shelf.
	//
	// Every themed app, not the clock alone (owner, 2026-11-04: flights installed on Gold
	// with no theme): each app this run installed that has a default in the library gets it
	// when the card holds no theme of its own, and only once the app is live on the dial.
	//
	// Every new app's theme goes here, after its install: the store refuses a theme for an app
	// that is not installed. On firmware that chooses, an app already on the dial was seeded
	// above the apps and is skipped here; on older firmware every seed goes here.
	waited := !rebooted || cycled // nothing landed, or its reboot is already behind the run
	{
		for _, slug := range slugs {
			if !seedSlug(lib, slug, seeded) || phases.chooses && installed[slug] {
				continue // seeded before the apps
			}
			// An install ends with the orb rebooting to load the app, and a ledger read in that
			// gap answers nothing; the seed waits the boot out and asks again rather than read
			// silence as "not installed" (Gold, 2026-11-04: flights landed and got no theme).
			// The orb also answers for a beat while it goes down, so the wait is the cycle-shaped
			// one, once per run, before the first seed's question.
			if !waited {
				waited = true
				phases.cur = "restart"
				send(installStep{Step: "install", Action: "restarting"}.say("hub.line.install.the-orb-restarts-to-load-the-app"))
				if back, ok := s.waitOrbCycle(ctx, ip, installRebootWait,
					beatFor(send, "theme", refuse("hub.line.install.waiting-for-the-orb-before-its-theme"))); ok {
					ip = back
				}
			}
			if !s.installAppLive(ip, slug) {
				continue
			}
			phases.theme = slug
			phases.cur = "theme-send:" + slug
			if err := s.installTheme(ctx, ip, slug, installed[slug], send); err != nil {
				return err
			}
		}
	}
	// An install with no theme behind it still reboots the orb, and a run that said done
	// into that gap let the page re-read a board that was mid-boot (owner, 2026-11-06: done
	// means the orb is back). The same cycle-shaped wait, once.
	//
	// A live run never reaches this line, and the load-bearing inch of §63 is which step word
	// lets it: waited is !rebooted || cycled, rebooted is set only by sendOne reading an
	// "installed" line as a slot written, and installOneApp answers a live landing with
	// "loaded". Had it said "installed" — the honest word on every firmware before step C —
	// the run would have spent the cycle wait's whole patience here for a reboot the firmware
	// deliberately did not start. Nothing here needs to know about live installs; the word
	// keeps the wait off the run, and restartOwed above no-ops on owed == 0, which is exactly
	// the live-new-app case.
	if !waited {
		phases.cur = "restart"
		send(installStep{Step: "install", Action: "restarting"}.say("hub.line.install.the-orb-restarts-to-load-the-app"))
		if _, ok := s.waitOrbCycle(ctx, ip, installRebootWait,
			beatFor(send, "install", refuse("hub.line.install.waiting-for-the-orb-with-the-app"))); !ok {
			return refuse("hub.line.install.no-answer-after-the-app", "wait", installRebootWait.String())
		}
	}
	// The apps landed and the orb is back wearing them; a seed the run could not dress them
	// with is the last thing the run says, so the page reports the run as the failed seeding it
	// was without un-installing anything the owner paid for.
	return seedErr
}

// library answers the one question a nil field would otherwise make a runtime surprise:
// every route and every install path asks the same way, and a hub that resolved nothing gets
// an empty Library rather than a panic three calls into a streamed run.
func (s *Server) library() *Library {
	s.pmu.Lock()
	lib := s.lib
	s.pmu.Unlock()
	if lib == nil {
		return &Library{}
	}
	return lib
}

// installMinVersion parses installMinFW, which is a constant written in the scheme; a failure is
// a source bug and must crash at startup rather than negotiate at runtime.
func installMinVersion() firmware.Version {
	v, ok := firmware.ParseVersion(installMinFW)
	if !ok {
		panic("installflow.go: installMinFW is not a versioned stamp: " + installMinFW)
	}
	return v
}

// runBlob is the bytes a run sends for slug: the library's copy, or the copy compiled into
// this hub when the library's is of an older FORMAT — a release no firmware this hub installs
// onto can run, where the shipped copy is the same app, current (owner, 2026-11-08: a
// re-flashed orb's setup died on "writing clock to the card: rejected: app format 3; this
// build reads format 4"). shipped says which, so the run can say so.
func runBlob(lib *Library, slug string) ([]byte, bool, error) {
	b, err := lib.Container(slug)
	if err != nil {
		return nil, false, refuse("hub.line.install.reading-from-the-library", "slug", slug, "err", errWords(err))
	}
	if orbnet.AppFormatOlder(b) {
		if sb, serr := fs.ReadFile(shippedLib, path.Join(libAppsSubdir, slug+".orbapp")); serr == nil {
			if _, perr := orbnet.ParseApp(sb); perr == nil {
				return sb, true, nil
			}
		}
	}
	return b, false, nil
}

// preflightRefusal is the install's answer the hub can know before a byte moves (bench
// integration-9b F29), in the words the run ends with, or nil. A damaged signature trailer is
// refused on every orb; an unsigned app is refused by an orb whose status says developer mode
// is off (an orb older than K1 sends no dev_mode and checks nothing). A row that already runs
// these very bytes' version is skipped by the run, not installed, so nothing is asked of it.
// A trailer whose key the orb does not trust cannot be told from here — the orb lists no keys
// — so that refusal still comes from the orb, and installOneApp takes the copy back off.
func preflightRefusal(slug string, blob []byte, st *orbnet.Status, listing *orbnet.AppList) *hubRefusal {
	if len(blob) == 0 {
		return nil
	}
	if listing != nil {
		if hdr, err := orbnet.ParseApp(blob); err == nil && hdr.Version != "" {
			if row, found := installedRow(listing, slug); found && row.Version != "" &&
				firmware.Order(row.Version, strings.TrimSpace(hdr.Version)) == firmware.OrderIdentical {
				return nil
			}
		}
	}
	switch orbnet.AppSignature(blob) {
	case orbnet.AppSigDamaged:
		return refuse("hub.line.install.damaged-signature", "slug", slug)
	case orbnet.AppSigUnsigned:
		if st != nil && st.DevMode != nil && !*st.DevMode {
			return refuse("hub.line.install.not-signed", "slug", slug)
		}
	}
	return nil
}

// installOneApp brings one library slug onto the dial: on the card, in a slot, turned on.
// Each half asks the device first, so a re-press after any partial costs a read and not a
// second copy, and an owner's hand-installed clock is honoured untouched — only its
// enable word may get written, and only from off. force (D38's Update press) inverts
// both asks: the shelf's bytes cross again even where a readable card file and a live
// slot already stand, because the press was made precisely because those copies are
// older than the shelf.
func (s *Server) installOneApp(ctx context.Context, ip, slug string, blob []byte, force, deferred bool, send func(installStep)) error {
	listing, err := s.device.AppsList(ip)
	if err != nil {
		return refuse("hub.line.install.no-app-ledger", "err", errWords(err))
	}
	// §63's fact, from the ledger this run already read and before anything was touched: an
	// orb that answers no live_install is the firmware that reboots for a new app, and the
	// read that failed above is not a claim of live landing either. Every wait below is
	// chosen by that word and never by a version constant.
	live := listing.LandsLive()
	// The version order (docs/signing.md §5, ruling 56), between this blob's declared
	// version and the row the orb itself lists. Either half missing is not a verdict:
	// a pre-K1 row carries no `version`, and a card-only press has no blob to read, and
	// both keep the behaviour of the row loop below untouched. A row whose version equals
	// the blob's, though — that is refused with or without `force`, which inverts every
	// other ask on this route: an identical install is the reboot an orb pays for bytes
	// it already has.
	blobVer := ""
	if hdr, perr := orbnet.ParseApp(blob); perr == nil {
		blobVer = strings.TrimSpace(hdr.Version)
	}
	rowVer := ""
	order := firmware.OrderVerdict("")
	if row, found := installedRow(listing, slug); found && row.Version != "" && blobVer != "" {
		rowVer = row.Version
		order = firmware.Order(rowVer, blobVer)
	}
	// restoreOnly is the identical row's one permitted act: the card copy of the very
	// version the row already names, back on the card.
	restoreOnly := false
	switch {
	case order == firmware.OrderIdentical:
		if row, found := installedRow(listing, slug); found && needsCardBytes(row) && !cardHolds(listing, slug) {
			send(installStep{Step: slug, Action: "installing"}.say("hub.line.install.the-card-copy-is-gone"))
			restoreOnly = true
		} else {
			send(installStep{Step: slug, Action: "skipped"}.say("hub.line.install.already-runs", "version", rowVer))
			return nil
		}
	case order == firmware.OrderAsk && force:
		// The press that says "cross it anyway" does not own the yes: the orb paints a
		// card and waits for the knob (k1-2, k1-3). The hub logs its half of the
		// downgrade and says out loud what the next wait on this step now is for.
		log.Printf("orb-manager: app downgrade %s on %s: %s -> %s (forced; the orb asks for a knob press)",
			slug, ip, rowVer, blobVer)
		send(installStep{Step: slug, Action: "installing"}.say("hub.line.install.knob-press-to-install", "to", blobVer, "from", rowVer))
	case !force:
		for _, row := range listing.Installed {
			if row.Slug != slug {
				continue
			}
			// A row is not the bytes. The dial resolves an installed row from its
			// `apps` partition header, and a card-tier app keeps its code on the card
			// (the firmware reports code_size 0 for such a row), so the row can stand
			// with nothing behind it: a remove-from-card, a card swapped out, or a
			// store that died mid-write each leaves a row that never reaches the glass, and answers "installed" to a hub that skipped on the row
			// alone (bench, new board, 2026-10-29: clean flash then Wi-Fi setup, and
			// the hub printed installed while no byte had ever crossed). A built-in
			// row carries its code in the image and has no card copy to miss.
			if needsCardBytes(row) && !cardHolds(listing, slug) {
				send(installStep{Step: slug, Action: "installing"}.say("hub.line.install.the-card-copy-is-gone"))
				break
			}
			send(installStep{Step: slug, Action: "skipped"}.say("hub.line.install.already-on-the-dial"))
			return nil
		}
	}

	// The card write, unless the file already sits there clean. A row the dial refuses
	// (bad CRC, foreign slug) is the operator's fact to read, not the install's to
	// overwrite — unless the press itself said overwrite: the Update press exists
	// because the shelf is newer than both copies, and it pushes the shelf's bytes
	// over a readable card file and a refused one alike (D38).
	onCard := false
	// uploaded: this press put the card copy there. A refusal of the install then takes it
	// back off (bench integration-9b F29): an .orbapp the orb will not install, left on the
	// card, is a file the Apps face lists as installable and the next press fails on again.
	uploaded := false
	refused := func(err error) error {
		if uploaded {
			s.takeBackRefused(ip, slug, send)
		}
		return err
	}
	if !force {
		for _, row := range listing.Apps {
			if row.Stem == slug {
				// A card copy refused only for its FORMAT is a release the firmware has
				// moved past (orb_app_manifest.c's "app format N; this build reads format
				// M"): the library's bytes are its replacement, so they go over it. Every
				// orb that took v1.2.32's firmware from v1.2.16 held four (owner,
				// 2026-11-08). Any other refusal stays the operator's fact to read.
				if !row.OK && len(blob) > 0 && strings.HasPrefix(row.Why, "app format ") {
					send(installStep{Step: slug, Action: "installing"}.say("hub.line.install.the-card-copy-is-for-older-firmware", "why", row.Why))
					break
				}
				if !row.OK {
					return refuse("hub.line.install.the-dial-refuses-the-card-copy", "slug", slug, "why", row.Why)
				}
				onCard = true
				break
			}
		}
	}
	// A card-only press (empty blob) with no readable card copy under it is a race
	// between the ledger read the face painted from and this one — the file moved
	// out from under the button. Name that, do not "upload" zero bytes.
	if len(blob) == 0 && !onCard {
		return refuse("hub.line.install.no-longer-readable-on-the-card", "slug", slug)
	}
	if !onCard {
		// The bulk client, not the control client. h_app_upload writes the whole container
		// to the card inside the request and answers only at the end, and the firmware's own
		// page allows 900 seconds for it; the 8-second management budget cut a healthy board
		// at roughly the 50 KB mark and the refusal blamed the orb. The progress callback
		// turns the same stretch into the one fact the screen can honestly state: how many
		// bytes the transport has written.
		total := len(blob)
		var uerr error
		sentLast := int64(0)
		for try := 1; ; try++ {
			last := 0
			sentLast = 0
			_, uerr = s.ota.AppUploadProgress(ip, blob, true, func(sent int64) {
				sentLast = sent
				// One line per ~10 percent: a line per chunk is the noise the watch loop's
				// every-other-tick rule exists to prevent, and a percent is all a bar needs.
				pct := int(sent * 100 / int64(total))
				if pct-last < 10 && int(sent) != total {
					return
				}
				last = pct
				send(installStep{Step: slug, Action: "uploading"}.kbLine(sent, int64(total)))
			})
			// A refused card write is the driver's moment, not the file's: the orb deletes
			// the part file and a second crossing usually lands (Gold 2026-11-08 went
			// through on the third; 2026-11-09 radar once under a live dial, then 13 of 13).
			if uerr == nil || try == cardWriteTries || !cardWriteRefused(uerr) {
				break
			}
			send(installStep{Step: slug, Action: "uploading"}.say("hub.line.install.the-card-refused-the-write", "try", try+1, "tries", cardWriteTries))
			time.Sleep(cardWriteRetryPause)
		}
		if uerr != nil {
			// sentLast, not total: a refusal that claims the whole file crossed when it
			// stalled at a fifth of it sends the operator to blame the wrong thing.
			return refuse("hub.line.install.writing-to-the-card", "name", slug, "err", errWords(plainDeviceErr(uerr, int(sentLast))))
		}
		send(installStep{Step: slug, Action: "uploaded"})
		uploaded = true
	}
	if restoreOnly {
		// The file the row already names is back on the card, and that is the whole
		// of what this press may do: the dial runs this version already, so no
		// install request follows and the orb keeps its slot and its uptime.
		send(installStep{Step: slug, Action: "skipped"}.say("hub.line.install.restored-the-card-copy", "version", rowVer))
		return nil
	}

	// The install: queue it, then watch the ledger for the row.
	// A busy worker (a theme fill or a card reconcile, v1.6.0) answers 409: wait it
	// out on the install's own hard leash, saying so, instead of failing the run.
	busyUntil := time.Now().Add(installHard)
	var answer orbnet.InstallAnswer
	for told := false; ; {
		var err error
		var raw json.RawMessage
		if deferred {
			raw, err = s.device.AppInstallCardDeferred(ip, slug)
		} else {
			raw, err = s.device.AppInstallCard(ip, slug)
		}
		if err == nil {
			// F7: the door's first decision. A body this hub cannot read is the old
			// "installing": the ledger poll below decides either way.
			answer, _ = orbnet.ParseInstallAnswer(raw)
			break
		}
		var de *orbnet.DeviceError
		// F7 (i6-1): a refusal decided before the copy comes back in the reply, with the
		// code and the very sentence the ledger's try_why would carry, so it is reported
		// now in the words the poll below reports it in — no ledger read, no busy wait,
		// and a 409 same_version is never taken for the worker's 409.
		if errors.As(err, &de) {
			if _, detail, ok := de.AppRefusal(); ok {
				return refused(refuse("hub.line.install.the-dial-refused", "slug", slug, "why", detail))
			}
		}
		if !errors.As(err, &de) || !de.CardJobBusy() || time.Now().After(busyUntil) {
			return refuse("hub.line.install.installing-failed", "slug", slug, "err", errWords(plainDeviceErr(err, 0)))
		}
		if !told {
			send(installStep{Step: slug, Action: "waiting"}.say("hub.line.install.finishing-another-card-job"))
			told = true
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(installPoll):
		}
	}
	if answer.Confirming() && !(order == firmware.OrderAsk && force) {
		// The orb raised the knob card where the hub's own read of the versions did not
		// expect one (a row with no stamp in the listing, or a listing older than the
		// slot), so the forced branch above has not said what this wait is for. The
		// card's outcome comes from the ledger poll, like anything after the reply.
		send(installStep{Step: slug, Action: "installing"}.say("hub.line.install.knob-press-to-install", "to", answer.To, "from", answer.From))
	} else {
		send(installStep{Step: slug, Action: "installing"})
	}
	deadline := time.Now().Add(installWait)
	hard := time.Now().Add(installHard)
	// The dial reboots 750 ms after the slot write (orb_jobs_reboot_soon), so this poll
	// usually rides the whole reboot: the ledger goes silent, and the row appears on the
	// board that came back. A row seen after a silence is a reboot already over, and the
	// run says so instead of then spending the cycle wait's 20 s of quiet proving it
	// (owner, 2026-11-06: "restarting" lit up long after the orb was back).
	silent := false
	// A live landing (§63, step C) is a load in flight: the copy crossed, the row stands, and
	// the dial still says built:false. waitBuilt names that state at the moment the hard leash
	// runs out, so the refusal can tell "never copied" from "copied and never loaded" — and
	// toldLoad keeps the wait to one line, the way the busy worker's `told` above does. No new
	// timing constant joins them: the extension and the hard stop already bound a reboot, and
	// a live load is seconds on a healthy board.
	waitBuilt, toldLoad := false, false
	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(installPoll):
		}
		list, err := s.device.AppsList(ip)
		if err != nil {
			silent = true
		}
		if err == nil {
			waitBuilt = false
		}
		// The job's answer, for either ladder: the post cleared the pair first, so a
		// naming here is THIS press refused, not an earlier one remembered. The
		// row-present success below cannot be trusted to mean this install landed —
		// a rejected push over an installed row leaves that row standing, and a hub
		// that read its presence as success would report installed over the dial's
		// own sentence (k1-3's refusals are the whole point of the pair).
		if err == nil && list.TryStem == slug && list.TryWhy != "" {
			return refused(refuse("hub.line.install.the-dial-refused", "slug", slug, "why", list.TryWhy))
		}
		if err == nil && deferred {
			// the old row stands until the restart, so only the owed list says it copied
			if list.Owes(slug) {
				send(installStep{Step: slug, Action: "installed"}.say("hub.line.install.copied-restarts-once-the-rest-are-in"))
				return nil
			}
			// On live firmware a NEW app is deliberately not in restart_owed — step C's item 5
			// keeps an install that owes nothing out of the list — so the row's own built word
			// is the only thing that can end this wait. The refusal above still answers first:
			// a card the ladder rejected is reported, not waited on.
			if row, found := installedRow(list, slug); live && found {
				if row.IsBuilt() {
					send(installStep{Step: slug, Action: "loaded"}.say("hub.line.install.loaded-without-a-restart"))
					return nil
				}
				waitBuilt = true
				if !toldLoad {
					send(installStep{Step: slug, Action: "installing"}.say("hub.line.install.loading-it-on-the-glass"))
					toldLoad = true
				}
			}
		} else if err == nil {
			for _, row := range list.Installed {
				if row.Slug != slug {
					continue
				}
				// A row on live firmware with no built key is a firmware that claimed live and
				// cannot show its work: take it as it is taken today.
				if live && row.Built != nil && !row.IsBuilt() {
					waitBuilt = true
					if !toldLoad {
						send(installStep{Step: slug, Action: "installing"}.say("hub.line.install.loading-it-on-the-glass"))
						toldLoad = true
					}
					break
				}
				if live {
					// "loaded" and never "installed": installRun reads an "installed" line as
					// a slot written and a reboot owed, which is the wait this landing does not
					// owe. The sub-step's "restarted" is a claim about a reboot that did not
					// happen, so it goes too.
					send(installStep{Step: slug, Action: "loaded"}.say("hub.line.install.loaded-without-a-restart"))
					return nil
				}
				send(installStep{Step: slug, Action: "installed"})
				if silent {
					send(installStep{Step: slug, Action: "restarted"}.say("hub.line.install.restarted-while-it-installed"))
				}
				return nil
			}
			// A row that failed the ladder's own gates shows up refused on the card with a
			// fresh install refusing to appear: name it rather than let the poll run blind
			// on a board that has already said no.
			for _, row := range list.Apps {
				if row.Stem == slug && !row.OK {
					return refused(refuse("hub.line.install.the-dial-refused-after-the-install", "slug", slug, "why", row.Why))
				}
			}
		}
		if time.Now().After(hard) {
			if waitBuilt {
				return refuse("hub.line.install.copied-but-never-loaded", "slug", slug)
			}
			return refuse("hub.line.install.did-not-land", "slug", slug, "wait", installHard.String())
		}
		if time.Now().After(deadline) {
			deadline = time.Now().Add(installWait) // one full extension, then the hard stop
		}
	}
}

// takeBackRefused erases the card copy of slug that this press uploaded and the orb then
// refused to install (bench integration-9b F29), and says so on the run. A copy the erase
// could not reach is said too: the owner removes it from the Apps face.
func (s *Server) takeBackRefused(ip, slug string, send func(installStep)) {
	card := "apps/" + slug + ".orbapp"
	if _, err := s.device.SDRemove(ip, card, false); err != nil {
		log.Printf("orb-manager: %s: the refused %s stays on the card: %s", ip, card, plainDeviceErr(err, 0))
		send(installStep{Step: slug, Action: "checking"}.say("hub.line.install.the-refused-copy-stays", "slug", slug, "err", errWords(plainDeviceErr(err, 0))))
		return
	}
	send(installStep{Step: slug, Action: "checking"}.say("hub.line.install.took-the-refused-copy-back", "slug", slug))
}

// installedRow is the ledger's row for one slug, and the bool that says whether the ledger
// named it at all — the two are not the same question, because "no row" and "a row that says
// nothing about its load" answer a live install differently.
func installedRow(list *orbnet.AppList, slug string) (orbnet.AppInstalledRow, bool) {
	if list == nil {
		return orbnet.AppInstalledRow{}, false
	}
	for _, row := range list.Installed {
		if row.Slug == slug {
			return row, true
		}
	}
	return orbnet.AppInstalledRow{}, false
}

// needsCardBytes reports whether an installed row can only run from a card copy.
// The firmware emits exactly one built-in row (the shell, `compiled:true`) and it
// carries its code inside the image, so an empty card costs it nothing. Every
// other row the dial reports is card-tier: orb_app_install_resolve_boot rebuilt it
// from an `apps` partition HEADER, and for the native apps that exist today the
// header carries no code_size to point at, so the bytes live only in card/apps.
// The row is the promise; the card file is the substance.
func needsCardBytes(row orbnet.AppInstalledRow) bool {
	return !row.Compiled
}

// cardHolds reports whether the card tier of a fresh ledger listing carries a
// readable copy of one slug. The installed tier and the card tier answer
// different questions — "the dial has a row" and "the card has the bytes" — and
// an install may satisfy only the first. installOneApp asks this before it
// believes an installed row, and the dial's own remove-from-card is what empties
// the answer while the row stays.
func cardHolds(listing *orbnet.AppList, slug string) bool {
	for _, row := range listing.Apps {
		if row.Stem == slug {
			return row.OK
		}
	}
	return false
}

// cleanSlate empties a board this hub is adopting: every app row off the dial, and the
// library's own card trees erased so the seed that follows lands on a card nobody has
// curated. It runs before installRun and only for the automatic arm, and it is the only
// hub path that erases a card tree the operator did not name.
//
// Uninstall first, then the card. The order is the firmware's: a row whose card file is
// gone still resolves from its header and still holds its NVS words, while an uninstalled
// app leaves the card copy where the owner can see it. Erasing the card under a live row
// is precisely the hollow state bug 9 documents, so a wipe that took the files first
// would manufacture the very thing it is meant to prevent.
//
// The shell row is not touched. `compiled:true` is the firmware's own word for the built
// into the image, the dial cannot run without it, and no verb the hub can dial removes it.
func (s *Server) cleanSlate(ctx context.Context, ip string, send func(installStep)) error {
	list, err := s.device.AppsList(ip)
	if err != nil {
		return refuse("hub.line.install.no-app-ledger", "err", errWords(err))
	}
	if !list.Mounted {
		return refuse("hub.line.install.a-clean-slate-needs-a-card")
	}
	for _, row := range list.Installed {
		if row.Compiled {
			continue
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		default:
		}
		if _, e := s.device.AppUninstall(ip, row.Slug); e != nil {
			// A silent board behind an uninstall is the boot the previous row's
			// dial-rebuild took, not a refusal: wait it out once, at wherever the
			// chip answers now, and hand the call back before calling the slate a
			// failure (owner report, 2026-10-29 PM: i/o timeout killed slates
			// mid-erase on boards that were simply rebooting).
			var back bool
			if ip, back = s.waitOrbBack(ctx, ip, installRebootWait,
				beatFor(send, "install", refuse("hub.line.install.re-handing-the-uninstall", "slug", row.Slug))); back {
				_, e = s.device.AppUninstall(ip, row.Slug)
			}
			if e != nil {
				return refuse("hub.line.install.clearing-failed", "slug", row.Slug, "err", errWords(plainDeviceErr(e, 0)))
			}
		}
		s.grants.learnAs(ip, s.macFor(ip))
		send(installStep{Step: row.Slug, Action: "uninstalled"}.say("hub.line.install.clean-slate"))
	}
	// Both library trees, by the names the device files them under. A card that holds
	// neither answers an error, which the caller reads as nothing to erase: a brand-new
	// board lands here with an empty card and must not be refused for it. A dial that
	// times out is a board mid-boot more often than a card refusing, and the ladder
	// died on exactly that reading (owner report, 2026-10-29 PM): the failure waits
	// the boot out once, at wherever the chip answers now, and hands the call back
	// before the tree is called unerasable.
	for _, tree := range []string{"apps", "themes"} {
		select {
		case <-ctx.Done():
			return ctx.Err()
		default:
		}
		if _, e := s.device.SDRemove(ip, tree, true); e != nil {
			var back bool
			if ip, back = s.waitOrbBack(ctx, ip, installRebootWait,
				beatFor(send, "install", refuse("hub.line.install.re-handing-the-erase", "tree", tree))); back {
				_, e = s.device.SDRemove(ip, tree, true)
			}
			if e != nil {
				log.Printf("orb-manager: clean slate on %s left %s alone: %s", ip, tree, plainDeviceErr(e, 0))
				send(installStep{Step: tree, Action: "skipped"}.say("hub.line.install.nothing-to-erase"))
				continue
			}
		}
		s.grants.learnAs(ip, s.macFor(ip))
		send(installStep{Step: tree, Action: "erased"}.say("hub.line.install.clean-slate"))
	}
	// The rows the hub remembered are now false on every count, and the card list with
	// them. Same law the theme store obeys after a write: the next read must be a dial.
	s.dropThemeCache(ip)
	return nil
}

// slateForIP answers the one question the automatic arm cannot ask a board: was THIS
// address the chip that left a first flash. It is a MAC lookup and not a device read,
// because no device answer separates an adoption from an upgrade (see cleanslate.go).
func (s *Server) slateForIP(ip string) string {
	if s.fleet == nil {
		return ""
	}
	rows := s.fleet.ClaimedBy(ip)
	switch len(rows) {
	case 1:
		return rows[0].MAC
	case 0:
		// No live row yet: the lonely write forgot the chip's row, and a board seconds
		// out of its join may not have re-earned one when the page asks for the seed.
		// The board at the address names itself, and a mark only ever exists for a chip
		// this hub just flashed, so its own word is enough to find that mark.
		if st, err := s.device.Status(ip); err == nil && st != nil {
			return st.MAC
		}
		return ""
	default:
		// Two boards on one address is a contention the fleet already reports, and the
		// hub will not wipe on behalf of an address it cannot attribute.
		return ""
	}
}

// shelfHoldsOwnersContent is the hub's copy of the D38 gate: did the owner put anything on
// this board. Either tier counts — a container readable on the card, or a row in a slot — and
// the built-in shell row never counts, because the firmware wrote it and the owner cannot take
// it off. Counting it would mean no dial ever read as empty and a board out of the box sat
// uninstalled forever.
//
// It lives here rather than in the page for the reason installflow's own header gives: the
// page could not see the adoption mark, so a card of leftovers outranked a first flash.
func (s *Server) shelfHoldsOwnersContent(ip string) (bool, error) {
	list, err := s.device.AppsList(ip)
	if err != nil {
		return false, err
	}
	for _, r := range list.Installed {
		if r.Compiled || r.Failed {
			continue
		}
		// A row is a promise; the bytes behind it are the substance. A row that needs
		// a card copy and has none is leftover from a broken orb life, not a shelf anybody curated — counting it as the owner's is how an
		// adoption skipped over a zero-file card while the page said installed (bench,
		// 2026-10-29, Bronze). The ladder's hollow-row gate refills exactly this row.
		if needsCardBytes(r) && !cardHolds(list, r.Slug) {
			continue
		}
		return true, nil
	}
	// BF8 (bf-v191 firmware §8.4, owner Q8): a row the load rule holds for want of a signature
	// is not the owner's app — it cannot run — so its container on the card is not the owner's
	// shelf either, and the seed replaces it (the dial keeps the old file as .held). A damaged
	// seal is not one of those holds, and stands as the firmware's own rule says.
	held := map[string]bool{}
	for _, r := range list.Installed {
		if heldNotOwners(r) {
			held[r.Slug] = true
		}
	}
	owners := 0
	for _, a := range list.Apps {
		if !held[a.Stem] {
			owners++
		}
	}
	return owners > 0, nil
}

// heldNotOwners mirrors orb_seal_held_replaceable: held for developer mode, for no recorded
// signature check, or for a seal that does not match — never for a damaged seal.
func heldNotOwners(r orbnet.AppInstalledRow) bool {
	return r.Sig == "held" && !strings.Contains(r.Held, "damaged seal")
}

// installClockLive asks the ledger the one question the theme gate needs, at the moment it
// needs it: is a clock row on the dial right now.
func (s *Server) installAppLive(ip, slug string) bool {
	list, err := s.device.AppsList(ip)
	if err != nil {
		return false
	}
	for _, row := range list.Installed {
		if row.Slug == slug && !row.Failed {
			return true
		}
	}
	return false
}

// runMinutesFor is the arm's leash: 25 minutes for a join-time run, which carries three apps
// and three faces with a reboot, a park and a verify behind them; 12 for a hand press, which
// never runs more than the batch the operator asked for. 12 was the clock's leash, and the
// starter set needs roughly the same again over and above it.
func runMinutesFor(automatic bool) int {
	if automatic {
		return 25
	}
	return 12
}

// starterAppSlugs is the automatic arm's list, in starterApps order: the slugs this hub's
// library can actually install. A starter app the library does not carry is said on its own
// skipped line and left out, because the other two still deserve to reach the board.
func starterAppSlugs(lib *Library, send func(installStep)) []string {
	var out []string
	for _, a := range starterApps {
		b, err := lib.Container(a.slug)
		if err != nil || len(b) == 0 {
			send(installStep{Step: a.slug, Action: "skipped"}.say("hub.line.install.starter-app-not-in-the-library", "slug", a.slug))
			continue
		}
		out = append(out, a.slug)
	}
	return out
}

// fileStarterSecondThemes files the second shelf theme of every starter app this run put on
// the dial (plan §72): the card gains a face the owner can choose, and the glass keeps
// wearing the one starterApps designates. It runs only behind a finished automatic run, so a
// per-row press never files a theme nobody asked for.
//
// The filing is a courtesy, never a verdict: every soft ending (no second theme in the
// shelf, firmware that cannot file without rebooting, a card already holding the file or
// holding an owner's shelf the run never dressed) stands down silently, and a door that
// refuses is said on its own line and logged without failing a run whose apps and faces all
// landed. The join's verify stays the gate on what the arm promises, and a spare face is not
// one of them.
func (s *Server) fileStarterSecondThemes(ctx context.Context, ip string, run *automaticRunTrack, send func(installStep)) {
	if run == nil {
		return
	}
	for _, a := range starterApps {
		if !run.filed(a.slug) {
			continue
		}
		s.fileSecondTheme(ctx, ip, a.slug, send)
	}
}

// automaticRunTrack reads an automatic run off its own step lines: which starter apps
// reached the dial with their designated face on (or already wore it), and which were
// refused. It is a step observer rather than a flag the ladder sets, so the arm's
// bookkeeping cannot disagree with what the operator watched, and so a re-join over a board
// the last join already clothed files the spares again rather than skipping them.
type automaticRunTrack struct {
	dressed map[string]bool // worn-theme step landed, or was skipped as already on the card
	off     map[string]bool // the app or its face was refused, or the whole run died
}

func newAutomaticRunTrack() *automaticRunTrack {
	return &automaticRunTrack{dressed: map[string]bool{}, off: map[string]bool{}}
}

// observe records one line of the run. An app's theme lines name their app in their phase
// ("theme-send:clock"), which is the same pairing the plan's rows use.
func (t *automaticRunTrack) observe(st installStep) {
	if st.Step == "install" && st.Action == "refused" {
		for slug := range t.dressed {
			t.off[slug] = true
		}
		t.dressed = map[string]bool{}
		return
	}
	if st.Step != "theme" {
		return
	}
	slug := strings.TrimPrefix(st.Phase, "theme-send:")
	if slug == st.Phase || slug == "" {
		return
	}
	switch st.Action {
	case "refused":
		t.off[slug] = true
	case "skipped":
		// "the card already carries themes for it" and "the card carries the owner's
		// themes" both leave a dressed row; "the new default stays off the card" (old
		// firmware with the owner's choice standing) says the shelf's own seed was
		// withheld, and the spare goes withheld with it.
		if !strings.Contains(st.Note, "stays off the card") {
			t.dressed[slug] = true
		}
	case "uploaded-theme", "filed", "unchecked":
		// unchecked is an unread card: the app is on the dial, only the theme question
		// went unasked.
		t.dressed[slug] = true
	}
}

// filed answers whether one starter app reached the dial with a face, which is the arm's
// test for owing a second theme.
func (t *automaticRunTrack) filed(slug string) bool {
	return t.dressed[slug] && !t.off[slug]
}

// cardHoldsThemeID asks the card's own list whether it carries one container ID. The spare
// filing needs the question by ID alone: unlike cardHoldsSeed, it asks about a file the app
// does not wear, so the app's row proves nothing about it.
func cardHoldsThemeID(tl *orbnet.ThemeList, id string) bool {
	if id == "" {
		return false
	}
	for _, t := range tl.Themes {
		if t.ID == id {
			return true
		}
	}
	return false
}

// fileSecondTheme files one starter app's spare theme onto the card without choosing it: the
// same door installTheme's keep branch uses (POST /api/v1/sd/theme?overwrite=1&keep=1), for
// the same reason: a file the store files and does not wear.
func (s *Server) fileSecondTheme(ctx context.Context, ip, slug string, sendRaw func(installStep)) {
	// Every line of the filing lands on its own plan row (spareThemePhase), not on the
	// app's main theme row, which used to carry both copies' bytes and time.
	send := func(st installStep) {
		st.Phase = spareThemePhase(slug)
		sendRaw(st)
	}
	lib := s.library()
	file := lib.secondTheme(slug, starterWears(slug))
	if file == "" {
		return // the shelf holds one theme for this app: there is nothing spare to file
	}
	if s.firmwareBefore(ip, removeNoRebootFW) {
		return // firmware that can only file by choosing would put the spare on the glass
	}
	blob, ok := lib.starterThemeBytes(file)
	if !ok {
		return // the named file is not in the resolved shelf: the walk saw it, the door cannot read it
	}
	// The same card manners installTheme keeps: a card mid-store, unreadable, or holding a
	// count with no rows is the owner's shelf, and a hub that cannot read it files nothing.
	tl, err := s.themeListRidingOutLane(ip)
	if err != nil || tl.Uploading || tl.JobBusy || tl.CardCount == 0 || len(tl.Themes) == 0 {
		return
	}
	id := ""
	if c, cerr := orbnet.ContainerName(blob); cerr == nil {
		id = c.ID
	}
	if id == "" {
		return // the shelf's own file does not parse: the Library pane names it, this line would only echo
	}
	if cardHoldsThemeID(tl, id) {
		return // the card already holds this exact file
	}
	total, last := len(blob), 0
	progress := func(sent int64) {
		pct := int(sent * 100 / int64(total))
		if pct-last < 10 && int(sent) != total {
			return
		}
		last = pct
		send(installStep{Step: "theme", Action: "uploading"}.kbLine(sent, int64(total)))
	}
	raw, terr := s.ota.ThemeUpgradeProgress(ip, blob, progress)
	if terr != nil {
		log.Printf("orb-manager: %s filed no spare theme for %s: %s", ip, slug, terr.Error())
		send(installStep{Step: "theme", Action: "refused"}.say("hub.line.theme.the-second-theme-was-not-filed",
			"slug", slug, "name", file, "err", errWords(plainDeviceErr(terr, 0))))
		return
	}
	s.dropThemeCache(ip)
	var ans struct {
		State string `json:"state"`
	}
	if json.Unmarshal(raw, &ans) == nil && ans.State == "stored" {
		return // the door stored rather than filed: the card wore the spare already, by its own word
	}
	log.Printf("orb-manager: %s wears %s; %s is filed on the card beside it", slug, starterWears(slug), file)
	send(installStep{Step: "theme", Action: "filed"}.say("hub.line.theme.the-second-theme-is-on-the-card",
		"slug", slug, "name", file))
}

// installTheme offers the library's first theme onto a dial that has no face. An owner's
// themes on the card, or an installed theme already in the slot, both stop the step cold:
// the shelf is the owner's. The store door reboots the board by design (the single-slot
// store IS the theme change), so the run watches the landing through waitForStore and then
// waits for the dial to answer again.
//
// S6's change from S5 here is only where the bytes come from: the first .orbtheme the
// resolved themes/ directory holds. There is no built-in theme any more, and that is the
// point — a hub whose library has no theme says so instead of quietly sending the one a
// build embedded.
func (s *Server) installTheme(ctx context.Context, ip, slug string, update bool, send func(installStep)) error {
	// The card walk gets the page's ride, not a bare 8 s control dial: a board that
	// has just rebuilt an app re-walks a cold card, and an orb short on internal RAM
	// answered /api/v1/sd in 16 s idle (bench, 2026-10-31). And an unanswered list
	// is not a failed run. This step only SEEDS a face onto a card that has none;
	// the apps this run came for have already landed, and refusing the whole run
	// over the seed's own gate printed "update failed" over a clock that updated.
	// Unread, the card might be the owner's shelf, so nothing is written; the join
	// flow's verify still catches a board left with no theme (seedverify.go).
	tl, err := s.themeListRidingOutLane(ip)
	if err != nil {
		send(installStep{Step: "theme", Action: "unchecked"}.say("hub.line.theme.no-theme-list", "err", errWords(err)))
		return nil
	}
	// An upload or a store in flight owns the card, and the orb answers the list
	// without walking it: card_count reads 0 for a card that may be full. That is
	// "not read", never "empty" — seeding on it would push a theme over the owner's.
	if tl.Uploading || tl.JobBusy {
		send(installStep{Step: "theme", Action: "unchecked"}.say("hub.line.theme.the-card-is-busy"))
		return nil
	}
	// The seed's question is "does the CARD carry themes", and card_count is the
	// firmware's own answer. It is NOT `active`: a fresh board boots the factory
	// bundle baked into its assets slot, so active reads "Aviator" before the card
	// holds a single file, and a gate on active skipped the seed on exactly the
	// board the seed exists for (bench, owner, 2026-10-29: first flash drew the
	// Aviator, not the skeleton). An owner's card copy is the fact that stands;
	// the factory slot is not a choice anybody made.
	// Per app since the theme pool: each app wears its own theme, so the question is
	// whether the card carries one of THIS app's (a row with no app is an old clock row).
	// A count with no rows is a card the answer did not list: the owner's, left alone.
	//
	// update is the run's word that the app already had a row: the card is then asked for
	// the shelf's default by ID, not for any theme of the app's (cardHoldsSeed).
	lib := s.library()
	if len(tl.Themes) == 0 && tl.CardCount > 0 {
		send(installStep{Step: "theme", Action: "skipped"}.say("hub.line.theme.the-card-already-carries-themes"))
		return nil
	}
	if cardHoldsSeed(lib, tl, slug, update) {
		send(installStep{Step: "theme", Action: "skipped"}.say("hub.line.theme.the-card-already-carries-themes-for", "slug", slug))
		return nil
	}
	// An update over a theme the owner chose files its new default and leaves the face
	// alone (owner B5, keepsOwners): an orb that cannot file without choosing gets nothing,
	// as installRun's gate already planned.
	keep := update && keepsOwners(tl, slug)
	if keep && s.firmwareBefore(ip, removeNoRebootFW) {
		send(installStep{Step: "theme", Action: "skipped"}.say("hub.line.theme.the-new-default-stays-off-the-card", "slug", slug))
		return nil
	}
	name, blob, err := lib.appTheme(slug)
	if err != nil {
		return err
	}
	c, err := orbnet.ContainerName(blob)
	if err != nil {
		return refuse("hub.line.theme.does-not-parse", "name", name, "err", errWords(err))
	}
	// The theme is the largest single file in the library, so it gets the same live byte
	// count the app does rather than the older silent stretch.
	tTotal, tLast := len(blob), 0
	progress := func(sent int64) {
		pct := int(sent * 100 / int64(tTotal))
		if pct-tLast < 10 && int(sent) != tTotal {
			return
		}
		tLast = pct
		send(installStep{Step: "theme", Action: "uploading"}.kbLine(sent, int64(tTotal)))
	}
	doUp := func() (json.RawMessage, error) {
		if keep {
			return s.ota.ThemeUpgradeProgress(ip, blob, progress)
		}
		return s.ota.ThemeUploadProgress(ip, blob, false, progress)
	}
	raw, terr := doUp()
	if terr != nil && storeJobRefused(terr) {
		if keep {
			// the file is on the card, which is all an update promises: a store pressed
			// after the busy worker would choose it, so none is
			s.dropThemeCache(ip)
			send(installStep{Step: "theme", Action: "filed"}.say("hub.line.theme.the-new-default-is-on-the-card", "slug", slug))
			return nil
		}
		// the file is on the card; only the store's queueing lost to a busy worker
		terr = s.storeAfterBusy(ctx, ip, c.ID, send, "theme")
	}
	// No reboot-retry here, and none is coming back. The door used to speak one
	// sentence for two failures — upload_begin resolved the themes dir through the
	// CLOCK app's boot-only file-source registry, so a clock this run installed and
	// enabled answered NOT_FOUND as "no card in the socket" over a mounted card
	// (bench, Bronze, 2026-10-29) — and this step paid a full reboot to disarm the
	// lie. Firmware v1.1.33 registers that source on the theme boot rung and gives
	// the refusal its own sentence, so a 503 here is a card genuinely absent, and
	// the owner's ruling retires the mitigation with it: no pre-1.1.33 board stays
	// in the fleet, so nothing left on this path needs a boot the enable never got.
	// A real no-card failure is the honest error below, untouched.
	if terr != nil {
		return refuse("hub.line.install.writing-to-the-card", "name", name, "err", errWords(plainDeviceErr(terr, 0)))
	}
	// The card gained a file, so everything the hub remembers about it is retired —
	// not just the ID photos. A push ends at the device's own upload door, which never
	// comes back as the board you asked about, and a remembered card list answers
	// /api/theme/list for two minutes without dialing. That is the stale answer this
	// face would otherwise read as "the install did nothing", and it is the one hole
	// the delete door never had because it drops the whole memory (theme.go's
	// h_theme_delete). Same law, same verb; dropPreviews alone left the list standing.
	s.dropThemeCache(ip)
	send(installStep{Step: "theme", Action: "uploaded-theme"})
	// keep answers "filed" when the app wears another theme, which is the update's whole
	// promise; "stored" means the app already wore this ID, and the store is followed below.
	var ans struct {
		State string `json:"state"`
	}
	if keep && json.Unmarshal(raw, &ans) == nil && ans.State == "filed" {
		send(installStep{Step: "theme", Action: "filed"}.say("hub.line.theme.the-new-default-is-on-the-card", "slug", slug))
		return nil
	}
	// The upload door files the bytes and queues the store itself (h_theme_upload's
	// post_bundle tail) — a second ThemeStore press here would be a second copy for the
	// same promise, so the wait starts at the door's ack where handleThemeUpload's does.
	send(installStep{Step: "theme", Action: "storing"})
	outcome, note := s.waitForStoreStaged(ctx, ip, c.ID, storeStages(send, "theme"),
		beatFor(send, "theme", refuse("hub.line.theme.waiting-for-the-store")))
	if outcome != "stored" {
		return refuse("hub.line.theme.the-store-did-not-land", "why", note)
	}
	send(installStep{Step: "theme", Action: "stored"})
	if !s.storeReboots(ip) {
		send(installStep{Step: "theme", Action: "worn"}.say("hub.line.theme.worn-without-a-restart"))
		s.dropThemeCache(ip)
		return nil
	}
	send(installStep{Step: "theme", Action: "rebooting"})
	live, back := s.installWaitBack(ip, beatFor(send, "theme", refuse("hub.line.theme.waiting-for-the-new-face")))
	if !back {
		return refuse("hub.line.theme.the-dial-stored-no-answer", "wait", installRebootWait.String())
	}
	ip = live
	// Back on the network and wearing the new face — and the reads the reboot's own
	// gap took could have refilled the memory with the card as it was BEFORE the
	// store. Retire it once more so the first read this run is followed by a dial
	// rather than an echo.
	s.dropThemeCache(ip)
	return nil
}

// h_libraryPush answers POST /api/library/push?kind=app|theme&name=<stem>&ip=. D38's
// card-side door: it moves ONE shelf file onto the orb's card and stops there for apps —
// no slot write, no reboot, no enable word — because "add to card" is a filing press, and
// filing is not installing. A theme has no such half-step: the device's own theme upload
// door queues the store the moment the file verifies (h_theme_upload's post_bundle tail),
// so pushing a shelf theme IS installing it, and the Themes face words the button that way.
//
// The response is the SAME NDJSON step-stream the install ladder sends (step/action/note),
// not one JSON line at the end: a push crosses the room and takes seconds, and the owner
// who pressed it is owed a moving bar and a plain verdict exactly as much as an installer
// is. It streams `uploading` with the running byte count, then `done`, or `refused` with
// the hub's own reason. The face's streamSteps reader drives the progress panel from these.
func (s *Server) h_libraryPush(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, hubSay("hub.http.post-only"), http.StatusMethodNotAllowed)
		return
	}
	q := r.URL.Query()
	ip := strings.TrimSpace(q.Get("ip"))
	kind := strings.TrimSpace(q.Get("kind"))
	name := strings.TrimSpace(q.Get("name"))
	if _, ok := s.checkedTarget(w, ip, "", false); !ok {
		return
	}
	if kind != "app" && kind != "theme" {
		s.jsonErrOf(w, refuse("hub.refuse.kind-must-be-app-or-theme", "kind", kind))
		return
	}
	w.Header().Set("Content-Type", "application/x-ndjson")
	flusher, _ := w.(http.Flusher)
	send := func(st installStep) {
		b, _ := json.Marshal(st)
		w.Write(append(b, "\n"...))
		if flusher != nil {
			flusher.Flush()
		}
	}
	lib := s.library()
	// The push's plan: one byte transfer for an app, and for a theme the store and the
	// reboot the device's upload door sets off behind it. Each line names its stage by
	// its action, the way an install run's do.
	if kind == "theme" && r.URL.Query().Get("keep") == "1" {
		// an upgrade of a theme its app does not wear: the copy is the whole of it
		send(installStep{Step: kind, Action: "plan", Phase: "theme-send",
			Plan: []planStep{planLabel("hub.line.install.plan-copying-the-newer-to-the-sd-card", "theme-send", "bytes", 0, "name", name)}})
		raw := send
		send = func(st installStep) { st.Phase = "theme-send"; raw(st) }
	} else if kind == "theme" {
		send = themeRunSend(send, name, !s.storeReboots(ip))
	} else {
		send(installStep{Step: kind, Action: "plan", Phase: "send",
			Plan: []planStep{planLabel("hub.line.install.plan-copying-to-the-sd-card", "send", "bytes", 0, "what", name)}})
		raw := send
		send = func(st installStep) { st.Phase = "send"; raw(st) }
	}
	release, rerr := s.holdDevicePort(r.Context(), ip, deviceTimeout)
	if rerr != nil {
		send(installStep{Step: kind, Action: "refused"}.sayErr(rerr))
		return
	}
	defer release()
	if kind == "app" {
		blob, err := lib.Container(name)
		if err != nil {
			send(installStep{Step: name, Action: "refused"}.sayErr(err))
			return
		}
		if len(blob) == 0 {
			send(installStep{Step: name, Action: "refused"}.say("hub.line.install.orbapp-not-in-the-library", "name", name, "dir", lib.AppsDir))
			return
		}
		total := len(blob)
		last, sentLast := 0, int64(0)
		_, uerr := s.ota.AppUploadProgress(ip, blob, true, func(sent int64) {
			sentLast = sent
			pct := int(sent * 100 / int64(total))
			if pct-last < 10 && int(sent) != total {
				return
			}
			last = pct
			send(installStep{Step: name, Action: "uploading"}.kbLine(sent, int64(total)))
		})
		if uerr != nil {
			send(installStep{Step: name, Action: "refused"}.say("hub.line.install.writing-to-the-card", "name", name, "err", errWords(plainDeviceErr(uerr, int(sentLast)))))
			return
		}
		// A file on the card is a changed card, whatever kind it was: the Themes
		// face's chooser counts themes per app from the card enumeration, and the
		// Apps face lists what the card holds. Both would ride this two-minute echo.
		s.dropThemeCache(ip)
		send(installStep{Step: name, Action: "done"}.say("hub.line.install.file-on-the-card-nothing-installed"))
		return
	}
	body, err := lib.namedTheme(name)
	if err != nil {
		send(installStep{Step: name, Action: "refused"}.sayErr(err))
		return
	}
	c, err := orbnet.ContainerName(body.blob)
	if err != nil {
		send(installStep{Step: name, Action: "refused"}.say("hub.line.theme.does-not-parse", "name", body.name, "err", err.Error()))
		return
	}
	// overwrite=1 is the Themes face's Update: the card holds an older bake under this
	// name, and the shelf's copy replaces it (the device refuses a same-name file without it)
	s.streamThemeStore(r.Context(), ip, body.blob, body.name, c, r.URL.Query().Get("overwrite") == "1",
		r.URL.Query().Get("keep") == "1", send)
}

// themeRunSend opens a theme store's streamed run: it sends the plan (themeSteps, named for
// what is going on) and returns the send that stamps each later line with its row. The
// Themes face's push and the theme editor's send both run through it, so the two show the
// same five steps (owner, 2026-11-06).
func themeRunSend(send func(installStep), what any, chooses bool) func(installStep) {
	restart := int((cycleQuietGrace + installRebootWait) / time.Second)
	send(installStep{Step: "theme", Action: "plan", Phase: "theme-send", Plan: themeSteps(what, restart, chooses)})
	phase := "theme-send"
	return func(st installStep) {
		if ph := themePhase(st.Action, chooses); ph != "" {
			phase = ph
		}
		st.Phase = phase
		send(st)
	}
}

// streamThemeStore sends one theme container to the orb's card and follows the store the
// device's upload door queues, through the reboot, to the orb answering again, speaking
// each stage as a step. It answers whether the run said done. label names the file in a
// refusal; the caller holds the device port.
//
// keep is an upgrade (owner, 2026-11-09: "we're talking about upgrading them"): the newer
// bake replaces the card copy and the app keeps the theme it wears; only the worn one is
// stored again. An orb before removeNoRebootFW cannot file without choosing, so it is left.
// themeAppMissing is §63's "added, its app not installed" half, asked after a push that
// landed: the theme is filed and chosen for the day the app arrives, and the operator
// deserves to know the dial cannot wear it yet. It returns the app's slug and its title
// when ALL THREE of these hold — the orb's installed ledger has no such row, the hub's
// own shelf holds the .orbapp the offer would send, and the theme names an app at all —
// and the empty pair otherwise, including for an app list that would not read: a theme
// is never reported missing on the strength of one failed GET.
func (s *Server) themeAppMissing(ip string, c *orbnet.ThemeContainer) (string, string) {
	app := "clock"
	if len(c.Sections) > 0 {
		app = c.Sections[0]
	}
	apps, err := s.device.AppsList(ip)
	if err != nil {
		return "", ""
	}
	for _, row := range apps.Installed {
		if row.Slug == app {
			return "", ""
		}
	}
	lib := s.library()
	p := &LibraryPayload{}
	lib.listApps(p) // both layers, so a closed app is as installable here as any other
	for _, a := range p.Apps {
		if a.Slug == app {
			return app, a.Title
		}
	}
	return "", ""
}

// themeDone is a run's final line on a theme that landed, with §63's offer riding it when
// the theme's app is not on the orb: the same note, the title of the missing app said in
// it, and the slug in AppMissing for the page to install.
func (s *Server) themeDone(ip string, c *orbnet.ThemeContainer, send func(installStep), note *hubRefusal) {
	st := installStep{Step: c.ID, Action: "done"}.sayErr(note)
	if slug, title := s.themeAppMissing(ip, c); slug != "" {
		if title == "" {
			title = slug
		}
		st.AppMissing = slug
		st = st.say("hub.line.theme.done-its-app-is-not-installed", "note", note, "title", title)
	}
	send(st)
}

func (s *Server) streamThemeStore(ctx context.Context, ip string, blob []byte, label string, c *orbnet.ThemeContainer, overwrite, keep bool, send func(installStep)) bool {
	if keep && s.firmwareBefore(ip, removeNoRebootFW) {
		send(installStep{Step: c.ID, Action: "skipped"}.say("hub.line.theme.updates-after-the-firmware"))
		return true
	}
	total := len(blob)
	last, sentLast := 0, int64(0)
	upload := func(p func(int64)) (json.RawMessage, error) {
		if keep {
			return s.ota.ThemeUpgradeProgress(ip, blob, p)
		}
		return s.ota.ThemeUploadProgress(ip, blob, overwrite, p)
	}
	raw, uerr := upload(func(sent int64) {
		sentLast = sent
		pct := int(sent * 100 / int64(total))
		if pct-last < 10 && int(sent) != total {
			return
		}
		last = pct
		send(installStep{Step: c.ID, Action: "uploading"}.kbLine(sent, int64(total)))
	})
	if uerr != nil && storeJobRefused(uerr) {
		uerr = s.storeAfterBusy(ctx, ip, c.ID, send, c.ID)
	}
	if uerr != nil {
		send(installStep{Step: c.ID, Action: "refused"}.say("hub.line.install.writing-to-the-card", "name", label, "err", errWords(plainDeviceErr(uerr, int(sentLast)))))
		return false
	}
	// Retire the whole card memory, not just the ID photos: the list the hub remembered
	// from before the push would answer /api/theme/list for two minutes and paint the
	// shelf row it already showed. h_theme_delete does the same for the same reason.
	s.dropThemeCache(ip)
	var ans struct {
		State string `json:"state"`
	}
	if keep && json.Unmarshal(raw, &ans) == nil && ans.State == "filed" {
		s.themeDone(ip, c, send, refuse("hub.line.theme.the-newer-bake-is-on-the-card"))
		return true
	}
	// The upload door queued the store itself (h_theme_upload's post_bundle tail): the
	// orb now copies the file from card to flash and reboots onto it. The push follows
	// that to the end, as the install run's theme step does, and holds the lead through
	// it. It used to answer `done` here, and the page then read the theme list while
	// the orb was mid-copy and mid-reboot, and timed out (owner report, 2026-11-03).
	send(installStep{Step: c.ID, Action: "storing"}.say("hub.line.theme.copying-it-to-flash"))
	restarted := false
	outcome, note, back := s.followStoreStaged(ctx, ip, c.ID, storeStages(send, c.ID), func() {
		restarted = true
		send(installStep{Step: c.ID, Action: "stored"})
		send(installStep{Step: c.ID, Action: "rebooting"}.say("hub.line.theme.stored-the-orb-reboots-onto-it"))
	}, beatFor(send, c.ID, refuse("hub.line.theme.waiting-for-the-store-and-the-return")))
	if outcome == "stored" && !restarted {
		// firmware whose store chooses and does not reboot (storeNoRebootFW)
		send(installStep{Step: c.ID, Action: "stored"})
		s.themeDone(ip, c, send, refuse("hub.line.theme.stored-worn-without-a-restart"))
		return true
	}
	if outcome != "stored" {
		send(installStep{Step: c.ID, Action: "refused"}.say("hub.line.theme.the-store-did-not-land", "why", note))
		return false
	}
	if !back {
		send(installStep{Step: c.ID, Action: "refused"}.say("hub.line.theme.the-orb-stored-no-answer", "wait", installRebootWait.String()))
		return false
	}
	s.themeDone(ip, c, send, refuse("hub.line.theme.stored-and-back-drawing-it"))
	return true
}

// beatFor turns one silent round of a patient wait into a step the screen can show. The
// operator report of 2026-10-29 PM was a provisioning window that showed one frozen sentence
// "for a really long time" while the hub sat inside a legitimate multi-minute wait; the fix is
// to say the wait is alive and how far it has gone, on the step the run is already on. It
// claims the WAIT, never the board: only a real answer earns a coming-back step.
func beatFor(send func(installStep), step string, doing *hubRefusal) waitBeat {
	return func(elapsed, budget time.Duration, lastErr error) {
		kv := []any{"doing", doing, "elapsed", int(elapsed / time.Second), "budget", int(budget / time.Second)}
		st := installStep{Step: step, Action: "waiting"}.say("hub.line.install.still-waiting", kv...)
		// A probe that misses inside a wait is the wait working, not a failure: the orb is
		// rebooting or busy moving flash. Quoting the miss as plainDeviceErr's sentence told
		// an owner the upload had failed while the store was making room (2026-11-06), so
		// the panel hears that silence is expected and the raw error goes to the hub's log.
		if lastErr != nil {
			st = st.say("hub.line.install.still-waiting-silent", kv...)
			log.Printf("orb-manager: %s: %s", doing.Error(), lastErr.Error())
		}
		send(st)
	}
}

// installWaitBack is the post-reboot wait the theme step uses at both of its
// reboots: the cycle-shaped one, because a board answers its last request for a
// beat while it is dying.
func (s *Server) installWaitBack(ip string, beats ...waitBeat) (string, bool) {
	return s.waitOrbCycle(context.Background(), ip, installRebootWait, beats...)
}

// waitOrbCycle is waitOrbBack for the waits that sit directly behind a reboot the
// ladder itself caused. The firmware answers the reboot door — and the beat of
// traffic that follows it — while it is dying, so a wait that probes first reads
// that corpse as the return and hands the next dial to a board mid-reboot (bench,
// 2026-10-29 PM: the theme door's retry ate a second "no card" from a shutting-down
// board this way). The cycle is proved by SILENCE first: up to the quiet grace of
// it, and only the answer that follows a silence counts as the return. A board that
// never goes quiet inside the grace is a board whose reboot did not take, and the
// wait hands it back answering so the caller reports what it actually finds.
// waitBeat is one spoken round of a patient wait: how long it has been missing the board, the
// whole budget it has, and the error its last probe took. A caller that streams steps hands one
// in so a multi-minute wait never shows an operator a frozen screen.
type waitBeat func(elapsed, budget time.Duration, lastErr error)

// waitBeatEvery is how often a missing board gets reported. It is long enough that a beat is
// never the only thing on a screen and short enough that no operator ever watches ten blank
// seconds go by (owner report, 2026-10-29 PM: the provisioning window "shows nothing for a
// really long time").
const waitBeatEvery = 20 * time.Second

// cycleQuietGrace bounds the silence a caused reboot must show before an answer counts
// as the return. A variable so the tests that pin the corpse race do not spend 20 s on
// the clock a faked board cannot beat.
var cycleQuietGrace = 20 * time.Second

func (s *Server) waitOrbCycle(ctx context.Context, ip string, budget time.Duration, beats ...waitBeat) (string, bool) {
	quiet := time.NewTimer(cycleQuietGrace)
	defer quiet.Stop()
	start := time.Now()
	for alive := true; alive; {
		select {
		case <-ctx.Done():
			return ip, false
		case <-quiet.C:
			alive = false // the reboot never took; the board is stable and answering
		default:
		}
		if _, err := s.orb.Status(ip); err != nil {
			alive = false // gone: now the honest wait begins
			break
		}
		// The silence demand is itself up to 20 s of staring at a board that answers while
		// it dies, so it speaks on the same beat as the wait behind it.
		if elapsed := time.Since(start); len(beats) > 0 && elapsed >= waitBeatEvery {
			for _, beat := range beats {
				beat(elapsed, budget, nil)
			}
		}
		select {
		case <-ctx.Done():
			return ip, false
		case <-time.After(time.Second):
		}
	}
	return s.waitOrbBack(ctx, ip, budget, beats...)
}

// dialLive answers where the chip that lives at this address lives NOW: the MAC the
// grant or the fleet row carries for it, then the fleet's live answer for that chip.
// "" means no fresher answer than the address the caller already holds.
func (s *Server) dialLive(ip string) string {
	mac := s.macFor(ip)
	if mac == "" {
		return ""
	}
	return s.liveIPforMAC(mac)
}

// waitOrbBack waits a self-inflicted reboot out on the CHIP rather than the address.
// Every miss re-asks the fleet where the chip lives, so a board that takes a fresh
// lease through its own boot is found at the new number instead of died on at the
// old one (owner report, 2026-10-29 PM: the join-time seed bailed on "i/o timeout"
// against the pre-reboot address while the board lived happily under a new lease).
// The self-reboot excuse rides every probe so the cable sweep reads the silence as
// ours and stays off the port. The short status client carries the probes; the
// returned address is where the board answered, and every caller that dials again
// must dial THAT one. A ctx end answers false so a departed browser never strands a
// claim; budget exhaustion answers false too, and the caller refuses with it.
func (s *Server) waitOrbBack(ctx context.Context, ip string, budget time.Duration, beats ...waitBeat) (string, bool) {
	start := time.Now()
	deadline := start.Add(budget)
	nextBeat := waitBeatEvery
	mac := s.macFor(ip)
	for {
		if mac == "" {
			mac = s.macFor(ip)
		}
		if mac != "" {
			if live := s.liveIPforMAC(mac); live != "" && live != ip {
				ip = live
			}
			s.expectSelfReboot(mac)
		} else {
			s.armSelfRebootFor(ip)
		}
		_, err := s.orb.Status(ip)
		if err == nil {
			return ip, true
		}
		// The wait speaks. Three minutes of nothing reads to an operator as a hang — the
		// owner report of 2026-10-29 PM was exactly this window, "zero visible feedback for
		// a really long time" — so every ~20 s of miss reports the elapsed, the budget and
		// the error the last probe took. It claims only that the wait is alive; it never
		// claims the board is back.
		if elapsed := time.Since(start); len(beats) > 0 && elapsed >= nextBeat {
			for _, beat := range beats {
				beat(elapsed, budget, err)
			}
			for nextBeat <= elapsed {
				nextBeat += waitBeatEvery
			}
		}
		if !time.Now().Before(deadline) {
			return ip, false
		}
		select {
		case <-ctx.Done():
			return ip, false
		case <-time.After(2 * time.Second):
		}
	}
}

// deviceSentence unwraps an orbnet.DeviceError to the firmware's own words, so a refusal
// streamed here is the sentence the door gave and not Go's.
func deviceSentence(err error) error {
	if r, ok := glassBusyRefusal(err); ok {
		return r
	}
	if de, ok := err.(*orbnet.DeviceError); ok {
		var env struct {
			Error  string `json:"error"`
			Detail string `json:"detail"`
		}
		if json.Unmarshal(de.Body, &env) == nil && env.Error != "" {
			msg := env.Error
			if env.Detail != "" {
				msg += ": " + env.Detail
			}
			return fmt.Errorf("%s", msg)
		}
	}
	return err
}

// glassBusySentence is F18's refusal in the words F14's install refusal uses ("the dial refused
// …: <the orb's sentence>"), for every door a question card on the glass closes.
func glassBusySentence(err error) (string, bool) {
	r, ok := glassBusyRefusal(err)
	if !ok {
		return "", false
	}
	return r.Error(), true
}

// glassBusyRefusal is glassBusySentence as the hub's words, for a door that answers it coded.
func glassBusyRefusal(err error) (*hubRefusal, bool) {
	var de *orbnet.DeviceError
	if !errors.As(err, &de) {
		return nil, false
	}
	detail, ok := de.GlassBusy()
	if !ok {
		return nil, false
	}
	return refuse("hub.refuse.the-dial-refused-it", "why", detail), true
}

// plainDeviceErr words a failed device call for a screen instead of a log. deviceSentence
// handles the case where the orb answered and said something; this handles the case where
// it answered with nothing, which is where the Go error text used to reach the operator
// whole — "Post \"http://192.168.2.32:80/api/v1/sd/app?overwrite=1\": context deadline
// exceeded (Client.Timeout exceeded while awaiting headers)" names a transport, a URL and
// an internal error value, and tells a person nothing about the board.
//
// A timeout on an upload is the load-bearing case, and the sentence says what actually
// happened rather than implying failure: the bytes crossed the room slowly, and the card
// write may well have finished after the hub stopped waiting. The honest instruction is to
// read the ledger before re-pressing, because installOneApp asks the ledger first and a
// re-press costs one read when the file did land.
//
// sent is the byte count the transport had written when the wait ended; pass 0 where the
// call carried no progress.
// storeJobRefused says whether a theme upload reached the card but its store could not be
// queued because the orb's one job worker was busy (h_theme_upload: "stored on the card,
// store job refused: ESP_ERR_INVALID_STATE"; owner, setting up Gold, 2026-11-09: the boot's
// theme check held the worker as the seed landed).
func storeJobRefused(err error) bool {
	return strings.Contains(err.Error(), "store job refused")
}

// storeAfterBusy waits for the orb's job worker to go idle (up to a minute) and then asks for
// the store of the file the upload already put on the card: one request, not a second crossing.
func (s *Server) storeAfterBusy(ctx context.Context, ip, id string, send func(installStep), step string) error {
	send(installStep{Step: step, Action: "waiting"}.say("hub.line.theme.the-store-waits-its-turn"))
	deadline := time.Now().Add(time.Minute)
	for time.Now().Before(deadline) {
		if tl, err := s.device.ThemeList(ip); err == nil && !tl.JobBusy {
			_, serr := s.device.ThemeStore(ip, id)
			if serr == nil {
				return nil
			}
			if _, glass := glassBusySentence(serr); glass { // F18: a card's question, not the worker
				return serr
			}
			if !strings.Contains(serr.Error(), "INVALID_STATE") && !strings.Contains(serr.Error(), "busy") {
				return serr
			}
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(2 * time.Second):
		}
	}
	return refuse("hub.line.theme.the-orb-stayed-busy")
}

// cardWriteTries is how many times an app crosses to the card when the orb refuses the
// write; cardWriteRetryPause lets whatever held its DMA memory finish first.
const cardWriteTries = 3

var cardWriteRetryPause = 2 * time.Second

// cardWriteRefused says whether an upload failed in the orb's card write itself (its 500
// or 507 from h_app_upload), the one refusal a second crossing can cure.
func cardWriteRefused(err error) bool {
	s := err.Error()
	return strings.Contains(s, "the card refused the write") ||
		strings.Contains(s, "out of memory for the card write buffer")
}

// isTimeout says whether err is a wait that ran out, by its type first (net.Error's Timeout,
// a context deadline) and by Go's wording when a wrapper flattened it to text. The wording
// varies with where the wait ran out: "request canceled while waiting for connection
// (Client.Timeout exceeded while awaiting headers)" is the dial's, and it slipped past the
// text-only test into the operator's sentence.
func isTimeout(err error) bool {
	var ne net.Error
	if errors.As(err, &ne) && ne.Timeout() {
		return true
	}
	if errors.Is(err, context.DeadlineExceeded) {
		return true
	}
	s := err.Error()
	return strings.Contains(s, "deadline exceeded") || strings.Contains(s, "timeout awaiting") ||
		strings.Contains(s, "Client.Timeout")
}

func plainDeviceErr(err error, sent int) error {
	s := err.Error()
	switch {
	case isTimeout(err):
		if sent > 0 {
			return refuse("hub.line.device.stopped-answering-after-kb", "kb", sent/1024)
		}
		return refuse("hub.line.device.stopped-answering-mid-request")
	case strings.Contains(s, "connection refused"):
		return refuse("hub.line.device.refused-the-connection")
	case strings.Contains(s, "no such host"), strings.Contains(s, "unreachable"):
		return refuse("hub.line.device.not-answering-on-the-network")
	}
	return deviceSentence(err)
}
