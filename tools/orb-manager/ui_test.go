package main

import (
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

// There is no JavaScript engine on the machine this suite runs on — no node, deno,
// bun, or d8 — so app.js cannot be handed to a real parser. That gap is stated in the
// README rather than hidden. What CAN be checked here is what has actually bitten this
// client before: a handler wired to a control that is not in the page, which fails as
// silently in a browser as the payload-shape bug that once blanked the port picker.

func readWebFile(t *testing.T, name string) string {
	t.Helper()
	b, err := os.ReadFile(filepath.Join("web", name))
	if err != nil {
		t.Fatalf("read web/%s: %v", name, err)
	}
	return string(b)
}

var (
	selRe     = regexp.MustCompile(`\$\("#([A-Za-z0-9_-]+)"`)
	idRe      = regexp.MustCompile(`id="([A-Za-z0-9_-]+)"`)
	templateS = regexp.MustCompile(`(?s)<template[^>]*>(.*?)</template>`)
)

// Every element the client reaches for must exist in the page, including the ids the
// runtime templates declare. A one-sided rename is invisible in a browser: the button
// is simply never wired.
func TestAppJSOnlyReferencesElementsThePageHas(t *testing.T) {
	page := readWebFile(t, "index.html")
	ids := map[string]bool{}
	for _, m := range idRe.FindAllStringSubmatch(page, -1) {
		ids[m[1]] = true
	}
	if len(ids) == 0 {
		t.Fatal("index.html has no ids; this test's regex or the page changed underneath it")
	}
	for _, m := range selRe.FindAllStringSubmatch(readAppJS(t), -1) {
		if !ids[m[1]] {
			t.Errorf(`app.js reaches for $("#%s") but index.html has no such id`, m[1])
		}
	}
}

// The buttons iteration 5 promised. Pinning them by id keeps a refactor from deleting
// a card and its handler one at a time, which is how a feature quietly becomes half a
// feature.
func TestManageViewHasThemeAndConsoleControls(t *testing.T) {
	page := readWebFile(t, "index.html")
	for _, id := range []string{
		"mn-themecard", "mn-themes", "mn-themestate", "mn-rescan",
		"mn-fw-file", "mn-up-btn", "mn-up-state",
		"mn-consolecard", "mn-con-port", "mn-con-go", "mn-con-stop", "mn-con-state", "mn-con-log",
		"ob-cancel", "ob-op",
		// The flash panel's two status lines, pinned separately on purpose. The
		// percentage and the hub's "flash running (12s)" report are written by two
		// different timers, and sharing one element made them alternate on screen
		// twice a second; the bar jumped because the row grew. If either id goes
		// away the panel is back to flickering, so this is a contract and not
		// decoration.
		"ob-liveop", "ob-bar", "nf-liveop", "nf-op", "nf-bar",
		// Item 5's LAN list. Pinned by id for the same reason as the rest: a
		// one-sided rename leaves the browse card rendering an empty <ul> forever
		// and nothing else in the suite notices. There is no mn-find-go any more: the
		// card is pushed, and TestTheDiscoveryCardIsPushedNotPolled fails the build if
		// the button or the timer that replaced it come back.
		"mn-findcard", "mn-find", "mn-find-state", "mn-find-note",
	} {
		if !strings.Contains(page, `id="`+id+`"`) {
			t.Errorf("index.html is missing #%s", id)
		}
	}
	src := readAppJS(t)
	for _, want := range []string{
		"/api/theme/list", "/api/theme/install", "/api/theme/delete",
		"/api/theme/rescan", "/api/theme/upload", "/api/theme/upload-status", "/api/console", "/api/orb/known",
		"/api/orbs", "function applyFound", "function watchOrbs", "function paintFound",
		// Bug 6's shelf preview, pinned the same way as the card paths: the shelf
		// row's own endpoint and the drawer that reads it. If either goes away the
		// Themes face is back to showing a library theme with no face (docs
		// bugfix-batch-2026-10-29.md #6), and nothing else in the suite notices.
		"/api/theme/shelf-preview", "function shelfPreviewPlane",
		// The fleet controls, pinned by the same rule as the rest. /api/fleet/set
		// is deliberately NOT one of them: naming on this page is display-only,
		// so a card that posts a rename is the bug now, not the feature. The live
		// row's ending goes through the forget dialog instead.
		"/api/fleet", "/api/fleet/forget", "function foundRow", "openForgetDialog",
		"function startPolling", "function loadThemes", "function readConsole",
	} {
		if !strings.Contains(src, want) {
			t.Errorf("app.js never contains %q, so that part of the card is not wired", want)
		}
	}
}

// The Wi-Fi join card is a face of its own, not a guest on the Orb face. It was
// originally placed there because the card looked small; the reason it moves is
// the request underneath it. The scan/join pair is the only part of the page
// that drives a radio, and dormancy means the operator's press, not the page's
// load, is what asks for it — so the card needs a boundary the page can be read
// against. Pinned in both directions: the card carries the wifi tab, and nothing
// on the orb tab still looks like a join form.
func TestWifiIsItsOwnFace(t *testing.T) {
	page := readWebFile(t, "index.html")
	tabs := readWebFile(t, "tabs.js")
	// The join controls belong to THIS card, and to exactly one card: a second
	// copy of the button somewhere else is the bug this face split could leave
	// behind, and two doors writing one join is a real hazard.
	card := cardMarkup(page, "mn-wificard")
	if section(card, "data-tab") != "wifi" {
		t.Errorf(`the Wi-Fi card is on face %q, not its own: it drives the radio and must open on a press`, section(card, "data-tab"))
	}
	for _, id := range []string{"j-go", "j-ssid", "j-rescan"} {
		if !strings.Contains(card, `id="`+id+`"`) {
			t.Errorf("the join control #%s is no longer on the Wi-Fi card", id)
		}
		if n := strings.Count(page, `id="`+id+`"`); n != 1 {
			t.Errorf("join control #%s appears %d times on the page; the join form must exist once", id, n)
		}
	}
	if !strings.Contains(page, `data-tab="wifi" role="tab"`) {
		t.Error("index.html lost the Wi-Fi tab button")
	}
	// The write-in is the face's standing answer, same sentinel the New Orb
	// flow uses, and the join reads it: an empty scan must never dead-end.
	if !strings.Contains(card, `id="j-manual"`) {
		t.Error("the Wi-Fi card lost its write-in input; a hidden network has no other door")
	}
	if !strings.Contains(readAppJS(t), `"__manual__"`) {
		t.Error(`app.js no longer handles the "__manual__" sentinel on this card's picker`)
	}
	// The zone field is gone and stays gone: the Orb face's picker is the only
	// door that sets it, and a second one is how drift starts.
	for _, gone := range []string{"j-tz"} {
		if strings.Contains(page, gone) || strings.Contains(readAppJS(t), gone) {
			t.Errorf("%s is back — the time zone has one door (the Orb face's picker)", gone)
		}
	}
	// The face is withdrawn, not left standing, for a board with no address.
	if !strings.Contains(tabs, `name === "wifi"`) || !strings.Contains(tabs, "current.ip") {
		t.Error("tabs.js no longer gates the Wi-Fi face on the board having an address")
	}
	// And opening it asks for the cached table, not a fresh sweep of the air.
	if !strings.Contains(tabs, "loadNetworks(false)") {
		t.Error("tabs.js opens the Wi-Fi face with a forced rescan; the first read must take the board's cache")
	}
}

// Two owner-visible bugs this test keeps out of the code, both found on the
// live board 2026-10-26.
//
// First: GET /api/v1/apps answers with two arrays. `installed` is the ledger —
// what stands on the dial, built-in shell rows included. `apps` is only the
// /sd/apps drop zone, empty precisely when the dial is full. The first cut of
// the Apps face rendered `apps` as the ledger, so a board running clock, HSB
// and menu told its owner "0 installed apps". The face must read d.installed.
//
// Second: theming is a face of its own. It was written as the clock sub-tab's
// guest, and the split that gave Wi-Fi its tab left it there; the owner's word
// is a Themes tab that sets and deletes themes, one sub-tab per themable app.
// The card, the tab button and the lazy load must all say "themes".
func TestAppsFaceReadsTheLedgerAndThemesIsItsOwnFace(t *testing.T) {
	page := readWebFile(t, "index.html")
	tabs := readWebFile(t, "tabs.js")
	app := readWebFile(t, "app.js")
	if !strings.Contains(tabs, "d.installed") {
		t.Error("the apps face no longer reads d.installed as the ledger; reading d.apps shows the drop zone and reports a full dial as empty")
	}
	if !strings.Contains(tabs, "Array.isArray(d.apps)") {
		t.Error("the apps face lost its drop-zone tier; card candidates with their refusal sentences must still be listed")
	}
	// D38's install door is the hub's STREAMED ladder, not a raw POST at the
	// device: every Install press — a card-resident one included — runs through
	// /api/library/install so the progress panel gets its steps. The route
	// literal lives in app.js's streamInstall, which the row's press calls.
	for _, door := range []string{"/api/v1/apps/uninstall", "/api/v1/apps/clear"} {
		if !strings.Contains(tabs, door) {
			t.Errorf("the apps face lost its %s door", door)
		}
	}
	if !strings.Contains(app, "/api/library/install") {
		t.Error("app.js names no /api/library/install door — the apps face has no install path")
	}
	if !strings.Contains(tabs, "streamInstall(orbIP") {
		t.Error("tabs.js never dials the streamed ladder, so a press would run the raw door again")
	}
	if strings.Contains(tabs, "appPost(\"/api/v1/apps/install") {
		t.Error("a press POSTs the raw device install door again: the silent shortcut that " +
			"leaves an install with no steps and no enable word")
	}
	// Three states, by ruling. The device still answers /apps/enable and the hub still
	// proxies whatever a board offers, but this face must never ASK: an app is installed
	// (in flash, in a slot, on the carousel) or it is not, and a toggle that hid an
	// installed row off the carousel re-introduced the fourth state the operator rejected.
	// Pinning the absence is the point — a future "convenience" switch restored the bug
	// once already by looking like the device's own page.
	if strings.Contains(tabs, "/api/v1/apps/enable") {
		t.Error("the apps face offers an enable toggle again; a row is installed or it is not")
	}
	// The wording is checked where it would actually appear: as a button label. The face's
	// own comment names the removed control in prose, and a gate that could not tell those
	// apart would fail on the very fix it exists to protect.
	if strings.Contains(tabs, "On the carousel") || strings.Contains(tabs, "Turned off") {
		t.Error("the apps face grew a carousel-toggle button again; a row is installed or it is not")
	}
	// The erase that finishes a removal walks BOTH device doors, in this order: free the
	// slot, then delete the container. An uninstall-only button was half the verb and
	// silently left a card file the operator believed gone.
	for _, leg := range []string{"/api/v1/apps/uninstall", "/api/v1/sd/rm"} {
		if !strings.Contains(tabs, leg) {
			t.Errorf("Remove from card no longer walks %s, so it erases less than its label says", leg)
		}
	}
	// S5 deleted the embedded seed and pinned its own deletion; S6 restores the seed from
	// the library under new names, so the assertions below pin the SHAPE the ruling left
	// behind rather than the absence. The old route stays gone (the hub has no /api/orb/seed
	// any more and never re-adds one), and what replaced it must be the library's own route
	// backed by a real pane — a seed that silently reverted to shipped bytes would be the
	// failure this block exists to catch, and it would look exactly like a working feature.
	if strings.Contains(tabs, "/api/orb/seed") || strings.Contains(app, "/api/orb/seed") {
		t.Error("the hub has no /api/orb/seed route; the install is /api/library/install (S6)")
	}
	if strings.Contains(app, "joinSeedApps") || strings.Contains(app, "seedFS") {
		t.Error("app.js references an embedded seed; S6 seeds from the resolved library")
	}
	if !strings.Contains(app, "/api/library/install") {
		t.Error("app.js never dials /api/library/install, so no Library press and no join-time run")
	}
	if !strings.Contains(app, "function autoInstall(") || !strings.Contains(app, "autoInstall(ip)") {
		t.Error("the join no longer arms the seed; a fresh orb boots to an empty shell (S6 §2)")
	}
	if !strings.Contains(app, "installTried") {
		t.Error("the join seed has no once-per-board guard, so a renewing DHCP lease re-seeds a used card")
	}
	if !strings.Contains(tabs, "function renderLibrary(") {
		t.Error("the apps face has no library pane; the seed press has nothing to be pressed from")
	}
	// The invariant //go:embed broke, pinned on the client side: the refusal tier is drawn
	// as its own list, so a file that will not load can never simply be absent.
	if !strings.Contains(tabs, "libCache.refused") {
		t.Error("the library pane hides refusals; an unparseable file must be named on the card")
	}
	// The owner read the resolved-directory line exactly once and called it
	// noise (2026-10-28): a path no button dials and a count that restates the
	// list above. Pinning the ABSENCE is the point — provenance lives in the
	// hub's log, not on an action face. Scoped to renderLibrary: the shelf
	// delete's confirm box NAMING the directory it wipes is not decoration.
	if strings.Contains(tabs, "resolved from") {
		t.Error("the apps face printed the library's resolved directories again")
	}
	rl := tabs[strings.Index(tabs, "async function renderLibrary("):]
	if n := strings.Index(rl, "\n}\n"); n > 0 {
		rl = rl[:n]
	}
	if strings.Contains(rl, "libCache.appsDir") || strings.Contains(rl, "libCache.themesDir") {
		t.Error("renderLibrary prints library directory paths again — the face shows refusals, not paths")
	}
	if strings.Contains(rl, "libCache.apps) || []).length") {
		t.Error("renderLibrary counts apps again; the list above already is the count")
	}
	if !strings.Contains(tabs, "\"version\"") && !strings.Contains(tabs, "a.version") {
		t.Error("the library rows dropped the version stamp, which is the whole point of FORMAT 3")
	}
	// D38: the drop-zone zone and the library section are folded into one row per
	// app. The unified list is the third-party path's home now — the row that
	// names a card file is the row that installs and erases it.
	if !strings.Contains(tabs, "function appRow(") {
		t.Error("the apps face lost its unified row; the card tier's verbs need a home on the list")
	}
	if strings.Contains(tabs, "/api/v1/apps/factory") || strings.Contains(tabs, "factory_missing") {
		t.Error("the apps face speaks a factory tier that exists neither in firmware nor in the hub")
	}
	if card := cardMarkup(page, "mn-themecard"); section(card, "data-tab") != "themes" {
		t.Errorf("the theme card is on face %q, not its own: theming is a press of its own", section(card, "data-tab"))
	}
	if !strings.Contains(page, `data-tab="themes" role="tab"`) {
		t.Error("index.html has no Themes tab button")
	}
	if !strings.Contains(page, `id="mn-themes-tabs"`) {
		t.Error("the Themes face lost its per-app chooser; a themable app other than the clock has no way to be shown")
	}
	if !strings.Contains(tabs, `lazyTab("themes", themeOpen)`) {
		t.Error(`the Themes face never lazy-loads: opening it must fetch the listing on a press, like every other face`)
	}
	if strings.Contains(tabs, "themesVisible") {
		t.Error("the clock sub-tab's theme reveal is back; the Themes face owns that card now")
	}
	if !strings.Contains(readAppJS(t), "function themeFaceReset") {
		t.Error("app.js lost themeFaceReset, so switching boards would keep the last board's theme app selection")
	}
	// D37: the chooser's membership is the LEDGER's answer. Deriving it from the
	// theme rows is the bug this slice removes — it made a theme-aware app with no
	// themes written yet look theme-blind, to the person trying to author the first.
	if !strings.Contains(app, "function loadThemeApps(") || !strings.Contains(app, `"/api/theme/apps`) {
		t.Error("the Themes face never dials /api/theme/apps, so its app chooser is back to guessing from installed themes")
	}
	if strings.Contains(app, "for (const t of themeRowsAll)") {
		t.Error("renderThemeTabs derives its apps from themeRowsAll again; the enumeration is the source now")
	}
	if !strings.Contains(app, "function themeEmptyPane(") {
		t.Error("the Themes face lost its per-app empty state, so an app with no themes has nothing to draw in its pane")
	}
	if !strings.Contains(app, "has_editor") {
		t.Error("the Themes face shows an editor button without asking the hub whether one exists")
	}
	if strings.Contains(app, `"color_picker": "HSB"`) {
		t.Error("app.js hard-codes app labels again; titles come off the device's ledger row")
	}
}

// The editor is app-owned (D37): it rides in the container, opens INSIDE the
// Themes pane, and belongs to whichever app its region names. The header's old
// global "Theme Editor" link is the shape this retires — it advertised a global
// editor the system no longer has, and the first bench pass found the real per-app
// door doubly broken: it only painted on an empty pane, and its URL named no board
// so the loader route 400'd. Three pins, one per broken thing.
func TestThemeEditorIsAppOwnedNotAGlobalLink(t *testing.T) {
	page := readWebFile(t, "index.html")
	app := readAppJS(t)
	if strings.Contains(page, `id="composer-link"`) {
		t.Error("the header carries a global Theme Editor link again; the editor belongs to an app and opens in the Themes pane")
	}
	if !strings.Contains(page, `id="mn-theme-editrow"`) {
		t.Error("the Themes pane lost its toolbar Edit slot, so an app that already has themes has no door to its editor")
	}
	if !strings.Contains(app, "function themeEditButton(") || !strings.Contains(app, "function renderThemeEditRow(") {
		t.Error("the Themes pane's Edit door is back to living only inside the empty-pane branch")
	}
	// The argument is the resolved scope, not the raw pressed tab: a one-app dial has no
	// pressed tab and still has one right app to open the editor for.
	if !strings.Contains(app, "renderThemeEditRow(scope)") {
		t.Error("loadThemes never fills the toolbar Edit slot, so the door is only real on an empty card")
	}
}

// A board rebooting mid-afternoon is the hub's own doing most of the time, and
// the page has to survive it in the open. Live on 2026-10-26: the operator ran
// a firmware update, the Orb face's zone fetch died against a dial that was
// busy booting, and the card sat reading "reading the board's zone table..."
// forever (the zone table left the face on 2026-11-01; the home read
// inherited its ladder) — the exact frozen-page costume the update overlay used to wear. Two
// sentences keep that class out of the code:
//
//   - loadHome names its failure in the card's own line instead of
//     leaving the fetch's silence painted as progress, re-throws so the
//     lazy ledger drops the key and a later press reloads, and re-dials the
//     read itself on a bounded boot-clock ladder: a board that answers
//     status and starves config has no other mechanism that owns the
//     reload (owner, 2026-10-28, onto an orb mid-boot after a theme store).
//   - The page's return-from-silence path — a wake retry that answers, an
//     update's boot wait, an mDNS frame saying the board is back — calls
//     tabRearm, so the faces the board was showing reload on their own.
func TestZoneFaceTellsTheTruthAndFacesRearmOnReturn(t *testing.T) {
	tabs := readWebFile(t, "tabs.js")
	app := readAppJS(t)
	if !strings.Contains(tabs, "the location did not load: ") {
		t.Error("loadHome is back to leaving the card parked on its loading line when the fetch dies")
	}
	if !strings.Contains(tabs, "throw e;") {
		t.Error("loadHome swallows its failure; lazyTab can no longer re-arm the key for a retry")
	}
	// The old line promised "it reloads when the board answers again" while no
	// mechanism owned that reload; the sentence may only return with a ladder
	// behind it, and this pair is the ladder.
	if !strings.Contains(tabs, "homeWakeTmr = setTimeout(") || !strings.Contains(tabs, "HOME_WAKE_MAX") {
		t.Error("loadHome's failure line is back to promising a reload it never schedules")
	}
	if !strings.Contains(tabs, "stopHomeWake()") {
		t.Error("the home wake ladder is no longer retired when a different board opens")
	}
	if strings.Contains(tabs, "it reloads when the board answers again") {
		t.Error("the false reload promise is back in the zone card's failure line")
	}
	if !strings.Contains(tabs, "function tabRearm()") {
		t.Error("tabs.js lost tabRearm, so a board that rebooted could not have its faces re-armed")
	}
	if !strings.Contains(app, "if (wasBack) tabRearm();") {
		t.Error("app.js no longer re-arms the faces when a silent board answers again")
	}
	if !strings.Contains(app, "loadOrb(true); pullFound()") {
		t.Error("the update's boot wait stopped declaring itself a return; faces would reload stale")
	}
}

// Found live on 2026-10-26: the operator pressed Flash while the bench board sat
// on a lead, watched it succeed, and reported two bugs — the dial never showed
// the updating overlay, and nobody could say whether the write went over the
// cable or the air. Neither is the firmware's fault. A board on a cable is
// always flashed by the cable (app.js's press handler checks current.port
// first), and a cable write runs esptool INSTEAD of the app: the firmware that
// draws the overlay is the thing being overwritten, so the glass is dark by
// physics, not by bug. The dialog's own note said "over the cable" in small
// type and the button said only "Flash" — the channel must be named where the
// hand goes, on the button, on the card's headline, and in the note about the
// dark dial.
func TestFlashNamesItsChannelBeforeThePress(t *testing.T) {
	app := readAppJS(t)
	for _, want := range []string{
		`current.port ? "Flash over cable" : "Update over Wi-Fi"`, // the button, before the press
		`"Flash anyway over Wi-Fi"`,                               // the forced second press keeps the channel
		`flashed over the cable on `,                              // the card's headline after a cable write
		`staged and rebooting over Wi-Fi: `,                       // and after a wireless one
		`The dial shows nothing through a cable write`,            // why the glass stays dark on the lead
	} {
		if !strings.Contains(app, want) {
			t.Errorf("app.js no longer says %q; the operator cannot tell cable from Wi-Fi before pressing", want)
		}
	}
	if strings.Contains(app, `go.textContent = ffForced ? "Flash anyway" : "Flash";`) {
		t.Error("ffGate is back to the channel-blind label")
	}
}

// cardMarkup returns the article element whose id is wanted, or "" — enough of
// the page to read one card's own attributes and controls without the whole
// document's contents answering a question about one card.
func cardMarkup(page, want string) string {
	const open = `<article`
	at := strings.Index(page, `id="`+want+`"`)
	if at < 0 {
		return ""
	}
	start := strings.LastIndex(page[:at], open)
	end := strings.Index(page[at:], "</article>")
	if start < 0 || end < 0 {
		return ""
	}
	return page[start : at+end+len("</article>")]
}

// section reads one attribute's quoted value out of a fragment of markup.
func section(fragment, attr string) string {
	at := strings.Index(fragment, attr+`="`)
	if at < 0 {
		return ""
	}
	rest := fragment[at+len(attr)+2:]
	end := strings.Index(rest, `"`)
	if end < 0 {
		return ""
	}
	return rest[:end]
}

// The chip erase is gone from this page and stays gone: a blank S3 boot-loops,
// flaps its port, and reads as a broken cable to everyone but a bench script.
// The lonely write is the only end of orb life the manager page offers. The
// name half of this pin changed 2026-10-26 by owner request: the manager can
// rename, and the save goes to the board's own /api/v1/name (which still holds
// the veto) — never to /api/fleet/set, which would make the hub's cache row the
// authority. What stays forbidden is a control that cannot save: a readonly box
// beside a live button is the bug this pins shut from both directions.
func TestPageNeverOffersChipEraseAndTheNameIsEditable(t *testing.T) {
	page := readWebFile(t, "index.html")
	src := readAppJS(t)
	tabs := readWebFile(t, "tabs.js")
	for _, gone := range []string{"ob-chipwipe", "/api/wipe", "wipeArm"} {
		if strings.Contains(page, gone) || strings.Contains(src, gone) || strings.Contains(tabs, gone) {
			t.Errorf("%s is back on the manager page — the hub offers lonely, never a chip erase", gone)
		}
	}
	// The orb's name, sound, units and app settings are the orb's own page's (owner,
	// 2026-11-21; plan §67.11): the manager keeps no second copy to drift from it.
	for _, gone := range []string{`id="mn-name-go"`, `id="snd-go"`, `id="un-go"`, `id="aps-tabs"`, `data-tab="files"`} {
		if strings.Contains(page, gone) {
			t.Errorf("index.html carries %s again; it is the orb's page's now", gone)
		}
	}
	if strings.Contains(tabs, `"/api/v1/name"`) {
		t.Error("tabs.js posts /api/v1/name again; the orb's page names the orb")
	}
	b, err := os.ReadFile(filepath.Join("..", "..", "main", "net", "settings.html"))
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(b), `postJSON("/api/v1/name"`) {
		t.Error("the orb's page no longer names the orb, so nothing does")
	}
	if strings.Contains(src, `"/api/fleet/set"`) || strings.Contains(tabs, `"/api/fleet/set"`) {
		t.Error("the page posts /api/fleet/set again; renames go to the board, not the hub's cache")
	}
}

// The discovery card is pushed, not polled, and has no button. Both halves are load-bearing:
// a hub that pushes nothing needs a timer, and a page with a timer and a button is the
// previous design wearing this one's markup. A JavaScript engine is not on this machine, so
// the check is over the source, in the direction that a later edit could realistically break.
func TestTheDiscoveryCardIsPushedNotPolled(t *testing.T) {
	page := readWebFile(t, "index.html")
	src := readAppJS(t)
	for _, gone := range []string{"mn-find-go", "function readFound"} {
		if strings.Contains(page, gone) || strings.Contains(src, gone) {
			t.Errorf("%s is back: the card is pushed, so it has no refresh control and no reader of that name", gone)
		}
	}
	for _, want := range []string{"/api/orbs/stream", "foundRows.get(", "if (li._shown !== shown)", "dataset.mac", "foundRows.clear()"} {
		if !strings.Contains(src, want) {
			t.Errorf("app.js no longer contains %q: the card stopped being live, patched in place, keyed by mac, or cleared when the listener died", want)
		}
	}
	// No timer may re-read the card. The watchdog interval is allowed to exist and must not
	// fetch: a card that re-reads on a clock is the design this replaced, and it fails closed
	// as a stale card the moment the hub stops answering rather than as a dead connection.
	for _, body := range setIntervalBodies(src) {
		for _, banned := range []string{"pullFound", "applyFound", "watchOrbs"} {
			if strings.Contains(body, banned) {
				t.Errorf("a setInterval re-reads the card through %s: the discovery stream is the only thing that moves this card\n%s", banned, body)
			}
		}
	}
}

// setIntervalBodies returns the text of every setInterval(...) call in app.js. Hand-rolled and
// bracket-counting, because there is no parser here: the point is to see what a timer does, not
// to parse JavaScript.
func setIntervalBodies(src string) []string {
	var out []string
	for i := 0; ; {
		j := strings.Index(src[i:], "setInterval(")
		if j < 0 {
			return out
		}
		start := i + j + len("setInterval(")
		depth, k := 1, start
		for ; k < len(src) && depth > 0; k++ {
			switch src[k] {
			case '(':
				depth++
			case ')':
				depth--
			}
		}
		if depth != 0 {
			return out
		}
		out = append(out, src[start:k-1])
		i = k
	}
}

// The theme list arrives from the orb's SD card, so its names are device-supplied bytes.
// They must be built with DOM APIs, never interpolated into markup — the same rule the
// firmware panel's escaping test enforces server-side, and the one a "simplification"
// would quietly undo.
func TestThemeRowsAreBuiltWithoutMarkupInterpolation(t *testing.T) {
	body := blockOf(t, readAppJS(t), "function themeRow")
	for _, bad := range []string{"innerHTML", "insertAdjacentHTML", "${", "outerHTML"} {
		if strings.Contains(body, bad) {
			t.Errorf("themeRow uses %s; theme names are device-supplied bytes and must go through textContent", bad)
		}
	}
	if !strings.Contains(body, "createElement") || !strings.Contains(body, "textContent") {
		t.Error("themeRow must build its row with createElement/textContent")
	}
}

// FORMAT 2 leaves a theme exactly one identifier a caller may address: the 12-hex id the
// orb derived from the name baked inside the container. The device has no route that
// takes a name, so every pin here is the difference between a card that works and one
// where every button answers "id is missing or not a theme id" — the state this client
// shipped in, green, because the only thing it was ever tested against was a fake that
// agreed with it.
func TestThemeCardAddressesThemesByID(t *testing.T) {
	row := blockOf(t, readAppJS(t), "function themeRow")

	for _, want := range []string{"t.id", "/api/theme/install", "/api/theme/delete"} {
		if !strings.Contains(row, want) {
			t.Errorf("themeRow never mentions %s, so the row is not addressing the orb's way", want)
		}
	}
	// The buttons must hand over the id, and must not hand over a name: the hub has no
	// route that would accept one, and the old card did exactly this.
	for _, gone := range []string{"name: t.name", "title: t.title", "?name="} {
		if strings.Contains(row, gone) {
			t.Errorf("themeRow sends %s; a theme is addressed by the id the orb listed, not by a name", gone)
		}
	}
	// FORMAT 1's separate display title is gone: one field is the name and the label.
	if strings.Contains(row, "t.title") {
		t.Error("themeRow reads t.title; FORMAT 2 headers carry one name and no title")
	}
	// The label is the name — the human-facing half of the identity.
	if !strings.Contains(row, "label.textContent = t.name") {
		t.Error("themeRow no longer labels the row with the theme's name, which is the identity an owner reads")
	}

	// An upload is named by its bytes. A box that asks the operator to type one lies to
	// them: the device reads no such argument and files the theme under the name inside
	// the file, so what it shows afterwards would not be what the card did.
	src := readAppJS(t)
	if strings.Contains(src, "mn-up-name") {
		t.Error("app.js still asks the operator to name an upload; the name lives inside the container")
	}
	upload := blockOf(t, src, `$("#mn-fw-file").onchange`)
	if strings.Contains(upload, "&name=") {
		t.Error("the upload posts a name; h_theme_upload reads none")
	}
	// The replace decision is a second send with the firmware's flag on it: the card has
	// to reach it from the refusal, and the flag has to be the one string the device
	// reads. §32 moved the second press from a browser dialog inside onchange onto the
	// button itself — the precheck stops a duplicate before bytes move, the button's
	// next press ships the same file with the flag. Same rule, steadier shape.
	if !strings.Contains(blockOf(t, src, `$("#mn-up-btn").onclick`), "uploadTheme(f, true") {
		t.Error("the upload has no path that retries with the replace flag, so a same-name re-bake dead-ends")
	}
	// The dialog-era confirm() on an upload refusal is gone by rule, not by taste: it
	// arrived after the whole file had crossed the room and re-sent it in full.
	if strings.Contains(upload, "confirm(") {
		t.Error("the upload path still calls confirm(); the replace prompt is inline since §32")
	}
	if !strings.Contains(blockOf(t, src, "async function uploadTheme"), "overwrite=1") {
		t.Error("the retry never sets ?overwrite=1, the only upload argument the firmware reads")
	}
}

// The orb keys the two failure sentences it reports — the install it refused and the
// store that tore before its header — on the theme id. They have to reach the row they
// belong to, or a press that did nothing is indistinguishable from one that worked,
// which is the C8 lesson the firmware's own panel applies the same way.
func TestThemeCardSurfacesTheOrbsOwnRefusals(t *testing.T) {
	row := blockOf(t, readAppJS(t), "function themeRow")
	for _, want := range []string{"try_id", "try_why", "staged_id", "staged_why"} {
		if !strings.Contains(row, want) {
			t.Errorf("themeRow ignores %s, so a refused install stays silent on the card", want)
		}
	}
	// An overwrite keeps the name and so the id: without the changed flag the row claims
	// to be the face on the glass after the card moved on underneath it.
	if !strings.Contains(row, "t.changed") {
		t.Error("themeRow drops changed, so an overwritten theme keeps reporting itself as drawn")
	}
}

// Deleting a theme is the one card action with no undo available from the hub, so the
// card asks first. An ask that goes missing turns an accidental click into a deleted
// theme, and an ask the browser owns is an ask that cannot name what it costs.
func TestThemeDeleteAsksBeforeRemoving(t *testing.T) {
	body := blockOf(t, readAppJS(t), "function themeRow")
	if !strings.Contains(body, "askConfirm(") {
		t.Error("the delete button must ask through the hub's modal before calling /api/theme/delete")
	}
	// The modal exists to retire the browser dialog: it cannot be styled, cannot say
	// what the press costs, and lands focus on OK so a stray Enter approves a deletion.
	if n := strings.Count(body, " confirm(") + strings.Count(body, "(!confirm("); n != 0 {
		t.Errorf("the theme row reaches for a native confirm() %d times; the hub's own modal "+
			"is the one ask this face may make", n)
	}
	if !strings.Contains(body, "/api/theme/delete") {
		t.Error("themeRow is expected to be the only caller of /api/theme/delete")
	}
	// D38: deleting the ACTIVE theme now clears the wall too — the slot is erased
	// and the dial reboots to its no-theme face. The confirm has to say so BEFORE
	// the press (the rule lives in the firmware; the face must not be surprised),
	// and the answer's deactivated word drives the reboot wait after it.
	if !strings.Contains(body, "no-theme face") {
		t.Error("the remove confirm does not name the deactivation the active theme's press causes")
	}
	if !strings.Contains(body, "d.deactivated") {
		t.Error("the row ignores the device's deactivated answer, so the reboot wait never runs")
	}
}

// Three of this face's captions described the wrong thing, and a button's label is the
// whole of its documentation. "Edit Clock themes…" sat over a window that composes a
// theme, and on an orb with none it had nothing to edit. "Add a theme…" put a file on
// the hub's shelf — an import — while the install that follows it is a different press
// on a different row. "Re-read card" described a reread of something the hub was
// already holding, when the press dials the orb and asks it to re-scan its own card.
func TestThemeCardCaptionsSayWhatTheyDo(t *testing.T) {
	app := readAppJS(t)
	html := readWebFile(t, "index.html")
	edit := blockOf(t, app, "function themeEditButton(")
	if !strings.Contains(edit, `btn.textContent = "Compose new theme"`) {
		t.Error(`the authoring door is not labelled "Compose new theme"`)
	}
	if !strings.Contains(edit, "themeAppTitle(") {
		t.Error("the authoring door no longer says which app's editor it opens")
	}
	if !strings.Contains(app, "Use Compose new theme above") {
		t.Error("the empty pane tells the operator to use a door with a different name")
	}
	for _, c := range []struct{ id, want, why string }{
		{"mn-rescan", "Refresh from Orb",
			"the press dials the orb and asks it to re-scan its card"},
		{"mn-up-btn", "Import a theme",
			"the press puts a file the hub did not have onto the hub's shelf"},
	} {
		at := strings.Index(html, `id="`+c.id+`"`)
		if at < 0 {
			t.Fatalf("index.html lost #%s", c.id)
		}
		end := strings.Index(html[at:], "</button>")
		if end < 0 || end > 600 {
			t.Fatalf("#%s is no longer a captioned button", c.id)
		}
		if !strings.Contains(html[at:at+end], c.want) {
			t.Errorf("#%s does not read %q: %s", c.id, c.want, c.why)
		}
	}
	for _, gone := range []string{"Add a theme", "Re-read card", "Upload theme"} {
		if strings.Contains(html, gone) || strings.Contains(app, "press "+gone) {
			t.Errorf("%q is back: a prompt and the caption it names must be the same words", gone)
		}
	}
	if n := strings.Count(app, "press Import a theme again"); n != 2 {
		t.Errorf("%d second-press prompts name the import door; both refusal paths must", n)
	}
}

// D38: the Themes face follows the Apps face's pattern — one list of everything
// the hub can see (the orb's card AND the hub's folder), and three verbs:
// activate a card file, install a shelf file, remove a card file from the card.
// Themes are gone from the Apps page entirely: the tabs check is the same one
// the shelf row used to be reachable by, now pinned against tabs.js.
func TestThemesFaceFollowsTheAppsPattern(t *testing.T) {
	app := readAppJS(t)
	tabs := readWebFile(t, "tabs.js")
	row := blockOf(t, app, "function themeRow")
	for _, want := range []string{`use.textContent = "Activate"`, `del.textContent = "Remove from card"`} {
		if !strings.Contains(row, want) {
			t.Errorf("the orb theme row has no %s; the row's verbs are activate and remove-from-card", want)
		}
	}
	shelf := blockOf(t, app, "function themeLibraryRows")
	for _, want := range []string{`newer ? "Update" : unsure ? "Replace" : "Install"`, "Remove from hub library", "/api/library/push?kind=theme"} {
		if !strings.Contains(shelf, want) {
			t.Errorf("the shelf theme row has no %s; a hub-folder theme must be installable from this face", want)
		}
	}
	if strings.Contains(tabs, "libThemeRow") || strings.Contains(tabs, "Install theme") {
		t.Error("theme rows are back on the Apps page; the Themes face owns themes")
	}
}

// blockOf returns one function's source, for the targeted textual pins above.
func blockOf(t *testing.T, src, marker string) string {
	t.Helper()
	i := strings.Index(src, marker)
	if i < 0 {
		t.Fatalf("app.js has no %q — the control was renamed or removed and this pin is now meaningless", marker)
	}
	open := strings.Index(src[i:], "{")
	if open < 0 {
		t.Fatalf("unterminated block at %q", marker)
	}
	depth := 0
	for k := i + open; k < len(src); k++ {
		switch src[k] {
		case '{':
			depth++
		case '}':
			depth--
			if depth == 0 {
				return src[i : k+1]
			}
		}
	}
	t.Fatalf("%q never closes", marker)
	return ""
}

// blockOfLine returns the one source line that mentions marker. An HTML attribute
// has no brace block to lift, and pinning against the whole page lets a claim about
// one element pass on text that lives in another.
func blockOfLine(t *testing.T, src, marker string) string {
	t.Helper()
	for _, line := range strings.Split(src, "\n") {
		if strings.Contains(line, marker) {
			return line
		}
	}
	t.Fatalf("no line mentions %q — the control was renamed or removed and this pin is now meaningless", marker)
	return ""
}

// Naming a board is the one part of the fleet the operator types into, and the row is
// built from bytes that arrived over UDP plus a file the hub wrote. So the same two
// rules the theme card applies to device names apply here: build with DOM APIs, and let
// the hub's own refusal be what the card shows.
func TestFleetRowsAreBuiltWithoutMarkupInterpolation(t *testing.T) {
	// The row is built in one function and written to in the other, because the card is pushed:
	// foundRow makes the controls once and paintFound updates them on every frame. The pins below
	// are about the row a person ends up looking at, so they read across both.
	row := blockOf(t, readAppJS(t), "function foundRow") + blockOf(t, readAppJS(t), "function paintFound")
	// The Forget press lives in the dialog's drop body now, not in the row: the row is the
	// question and the dialog is the asking. The pins that follow read the two together.
	asked := row + blockOf(t, readAppJS(t), `$("#fj-forget").onclick`)
	for _, bad := range []string{"innerHTML", "insertAdjacentHTML", "outerHTML"} {
		if strings.Contains(row, bad) {
			t.Errorf("the found row uses %s; an announced instance name is device-supplied bytes", bad)
		}
	}
	for _, want := range []string{"document.createElement", "textContent"} {
		if !strings.Contains(row, want) {
			t.Errorf("the found row no longer builds with %s", want)
		}
	}
	// The refusal is the hub's sentence, not the card's guess: a row that says "no"
	// without saying why is the row an operator clicks again and blames the orb for.
	if !strings.Contains(row, "o.refusal") {
		t.Error("the found row drops the hub's refusal, so a row that cannot be dialed has no explanation")
	}
	// The identity is keyed on the MAC, and the row carries it as its own key rather than as
	// whatever the last frame happened to say. A rename that posted the address would rename
	// whatever held the lease tomorrow.
	if !strings.Contains(row, "li.dataset.mac = o.mac") || !strings.Contains(asked, "mac: li.dataset.mac") {
		t.Error("the found row no longer posts the MAC as the identity it is renaming")
	}
	if strings.Contains(row, "ip: o.ip") {
		t.Error("the found row names a board by its address; the fleet keys on the MAC")
	}
	// Forgetting revokes the hub's willingness to dial, so it asks first — and the asking is
	// the page's own dialog, never a browser popup. A popup cannot show which of the hub's
	// three verdicts it is answering, and it kept offering a dead board's delete beside a
	// live board's cable endings as if the page, not the hub, had decided the difference.
	if !strings.Contains(row, "openForgetDialog(li)") {
		t.Error("Forget no longer asks through the page's own dialog before dropping a name and revoking an address")
	}
	if strings.Contains(row, "confirm(") {
		t.Error("the fleet row raises a browser popup; the forget dialog is the only ask this card has")
	}
	// Forget is the hub's verdict, not the card's guess: the row carries whether the board
	// can be reached, and the button is enabled or opened from that field. A card that
	// decided this locally would offer a plain delete to an announcing orb, whose next
	// check-in puts the row straight back — the failure this gate exists to prevent. A
	// liveForget verdict opens the dialog instead of the delete.
	if !strings.Contains(row, "o.forgettable === true") || !strings.Contains(row, "o.liveForget === true") {
		t.Error("the found row no longer requires the hub's forget and live-forget verdicts before it lights Forget")
	}
	// The exact shape of those comparisons is the bug this pin keeps out. Written "=== false"
	// it reads an ABSENT field as permission, and an absent field is what a hub that refuses
	// sends if the bool carries an omitempty: every refusal, cable included, becomes a live
	// button. The page must be able to tell "no" from "not told", and treat both as no.
	if strings.Contains(row, "o.forgettable === false") || strings.Contains(row, "o.forgettable != true") {
		t.Error("the Forget button treats a missing verdict as permission; only a literal true may enable it")
	}
	if !strings.Contains(row, "forget.disabled") {
		t.Error("the Forget button is never disabled, so the verdict is read and ignored")
	}
	if !strings.Contains(row, "o.forgetWhy") {
		t.Error("a disabled Forget carries no reason, so the button is a mystery to the operator")
	}
	// The reason is text on the row, not only a hover. A greyed button whose explanation is
	// reachable only by pointing at it reads as a broken button, and an operator who cannot
	// see which of the three facts refused cannot act on it.
	if !strings.Contains(row, "_fwhy") {
		t.Error("the Forget refusal is a tooltip only, so the row cannot explain itself")
	}
	// The door can still refuse a button the card drew a frame too early, and the press must
	// show that rather than redraw as if it worked. It answers in the dialog the operator is
	// looking at, and it re-reads the row the refusal belongs to.
	if !strings.Contains(asked, "refusal") || !strings.Contains(asked, "pullFound") {
		t.Error("a refused forget is silent: the dialog leaves no word and the row is never re-read")
	}
}

// The tile is the door on the fleet page. The redesign moved the press, the hover and the
// cursor onto the row itself and deleted the read-only name box that only repeated the
// title, so three things now carry the design and none of them is visible to a Go test
// unless it is pinned: the container around the grid must not be a card, the hover must
// belong to the row rather than to a box that opens nothing, and a row the hub will not
// dial must neither point nor light. A later edit that re-frames the list or re-uses
// .card:hover restores the page where every box looked clickable and two of them were not.
func TestTheFleetTileIsTheDoorAndNothingAroundItIs(t *testing.T) {
	page := readWebFile(t, "index.html")
	src := readAppJS(t)
	css := readWebFile(t, "app.css")

	if strings.Contains(page, `id="mn-findcard" class="card"`) || strings.Contains(page, `class="card" id="mn-findcard"`) {
		t.Error("the fleet list is framed as a card again: the grid is a wall of doors, not one door")
	}
	// The only hovers in the stylesheet are a link-card's and a fleet row's. A bare
	// .card:hover puts the highlight back onto containers that open nothing.
	if strings.Contains(css, ".card:hover") && !strings.Contains(css, "a.card:hover") {
		t.Error("app.css highlights a plain .card on hover again, and most .card elements are containers")
	}
	for _, want := range []string{
		".orbgrid li.found:not(.refused):not(.noclick):hover",
		".orbgrid li.found:not(.refused):not(.noclick){cursor:pointer}",
		`li.classList.toggle("noclick", !!o.contended)`,
		`if (e.target.closest("button")) return;`,
		`if (sel && String(sel).length) return;`,
	} {
		if !strings.Contains(css, want) && !strings.Contains(src, want) {
			t.Errorf("the fleet page no longer contains %q: a press anywhere on a tile, or its refusal, is no longer wired", want)
		}
	}
	// The title button is the keyboard's way to the same door the tile opens, so it must
	// inherit the tile's cursor rather than set its own, and must not draw a box inside
	// the tile. A press on it goes through the row's own door, which is the same action.
	pick := css[strings.Index(css, ".orbgrid .found-pick{"):strings.Index(css, ".orbgrid .found-pick:disabled")]
	for _, banned := range []string{"background:var", "border:1px", "cursor:pointer"} {
		if strings.Contains(pick, banned) {
			t.Errorf("the row's title button carries %q: the tile is the button's frame, not the other way round", banned)
		}
	}
	// The tile has no text field, so the row cannot be left showing one name while the
	// operator is typing another.
	if strings.Contains(blockOf(t, src, "function foundRow"), `document.createElement("input")`) {
		t.Error("foundRow builds a text field again: a name box on a tile repeats the tile's own title")
	}
}

var joinCallRe = regexp.MustCompile(`openJoinDialog\(([^)]*)\)`)

// The third parameter of openJoinDialog is the /api/watch skip_ap flag, and a
// truthy value there drops Phase A: the boot verdict, the provisioning AP, and
// the boot scan. On 2026-10-15 the New Orb path passed the orb's NAME into that
// slot, so every fresh flash came back "the scan produced nothing — it came up
// with nothing": a name is a truthy string, Phase A was skipped, and the picker
// was never filled. A call site cannot be trusted to remember which positional
// slot is which, so the call sites are pinned instead.
func TestJoinDialogIsNeverOpenedWithANameInTheSkipFlag(t *testing.T) {
	src := readWebFile(t, "app.js")
	allowed := map[string]bool{`""`: true, "true": true, "false": true, "skipAp": true}
	calls := 0
	for _, line := range strings.Split(src, "\n") {
		trimmed := strings.TrimSpace(line)
		if strings.HasPrefix(trimmed, "function openJoinDialog") {
			continue
		}
		m := joinCallRe.FindStringSubmatch(trimmed)
		if m == nil {
			continue
		}
		calls++
		args := strings.Split(m[1], ",")
		if len(args) != 3 {
			t.Errorf("openJoinDialog wants three arguments, skip flag last: %q", trimmed)
			continue
		}
		if flag := strings.TrimSpace(args[2]); !allowed[flag] {
			t.Errorf("the skip_ap slot got %q, which is not a flag; a name here silences the boot scan: %q",
				flag, trimmed)
		}
	}
	if calls < 2 {
		t.Errorf("only %d join-dialog call sites found; the pin stopped seeing them", calls)
	}
}

// Phase B dials one address for the whole watchLanBudget and used to emit
// nothing at all while it did, behind a dialog whose only text is a fixed
// sentence about rebooting. A wait that sends no news looks exactly like a hung
// tool, and that is what got reported. The loop must speak before it can be
// silent for a budget.
func TestWatchReportsWhileItWaitsForTheOrb(t *testing.T) {
	src := readWebFile(t, "../watch.go")
	loop := src[strings.Index(src, "watchStart := time.Now()"):]
	body := loop[:strings.Index(loop, "unknown\"")]
	if !strings.Contains(body, `"log"`) {
		t.Error("the Phase B poll loop emits no progress event; the join dialog sits on a static sentence for up to 45 s")
	}
	if !strings.Contains(body, "watchStart") {
		t.Error("the Phase B progress event does not say how long it has been waiting")
	}
}

// The hub takes two firmware shapes, and the picker is the only place an operator
// finds that out. A file input that lists .zip alone hides the .bin sitting on the
// desktop, and a panel that reports "1 image(s) @0x0" without saying what that write
// costs is a warning nobody reads.
// The hub takes two firmware shapes, and the modal is the only place an operator
// finds that out. A file input that lists .zip alone hides the .bin sitting on the
// desktop, and a row that reports a filename without naming the project inside it
// leaves the wrong-file catch to happen after the write.
func TestFirmwarePickerAcceptsBothShapes(t *testing.T) {
	page := readWebFile(t, "index.html")
	input := blockOfLine(t, page, `id="ob-fwfile"`)
	for _, want := range []string{".zip", ".bin"} {
		if !strings.Contains(input, want) {
			t.Errorf("the firmware input does not accept %s, so the dialog hides half of what the hub takes", want)
		}
	}
	// Both shapes live behind one choice. The hub decides which it got by reading
	// the file, so the modal must not ask the operator to declare it up front.
	for _, want := range []string{`id="ff-pick"`, `id="ff-file"`, `id="ff-go"`} {
		if !strings.Contains(page, want) {
			t.Errorf("the flash modal is missing %s", want)
		}
	}

	src := readAppJS(t)
	// The probe reply drives the file row, so the project name the hub read is what
	// the operator sees. A row that showed only the filename would let a mislabelled
	// vendor download look exactly like the release it was saved next to.
	picked := blockContaining(t, src, `$("#ob-fwfile").onchange`)
	for _, want := range []string{"r.foreign", "r.project", "r.version"} {
		if !strings.Contains(picked, want) {
			t.Errorf("the file row ignores %s, so a picked file is not identified before it is flashed", want)
		}
	}
	// The build panel still says what the hub carries, in two tags rather than two
	// paragraphs, and still guards the array it takes .map on.
	panel := blockOf(t, src, "async function refreshBuild")
	for _, want := range []string{"b.merged", "b.foreign", "whole-flash", "not gorb-os", "Array.isArray(b.images)"} {
		if !strings.Contains(panel, want) {
			t.Errorf("the firmware panel ignores %s", want)
		}
	}
}

// A foreign blob is a cable-only choice. The gate that used to refuse it existed to
// stop a silent wireless push of a blob nobody owned; over a lead an operator picked
// up, choosing the file and pressing Flash is the confirmation, so the modal sends
// the flag on the first request instead of refusing and offering a retry. These pins
// hold that arrangement: it stays cable-only, and it stays explicit.
func TestForeignBlobIsACableOnlyChoice(t *testing.T) {
	src := readAppJS(t)
	modal := blockOf(t, src, "function openFlashModal")
	// The disk row is hidden unless a cable is in. This is the whole gate now.
	if !strings.Contains(modal, `$("#ff-disk-row").hidden = !port`) {
		t.Error("the disk choice is not gated on a cable, so a foreign blob could reach the wireless path")
	}
	probe := blockOf(t, src, "async function ffProbe")
	if !strings.Contains(probe, `form.append("allow_foreign", "1")`) {
		t.Error("the cable probe does not carry the flag, so a vendor .bin would be refused before it could be shown")
	}
	// The hub still owns the decision: the page never inspects the bytes itself.
	if !strings.Contains(probe, "/api/firmware") {
		t.Error("the file is not handed to the hub, so its shape would be guessed from the suffix")
	}
	commit := blockContaining(t, src, `$("#ff-go").onclick`)
	if !strings.Contains(commit, `form.append("allow_foreign", "1")`) {
		t.Error("the committing upload drops the flag, so the flash the modal promised would be refused")
	}
	// A blob the hub could not identify stays refused: no project name means no
	// label, and an unlabelled confirmation asks for trust rather than attention.
	hub := readFile(t, "firmware.go")
	if !strings.Contains(hub, "func foreignProjectName") {
		t.Error("the hub lost the typed refusal that names a foreign project")
	}
}
func TestFlashDonePanelCanDismissItself(t *testing.T) {
	page := readWebFile(t, "index.html")
	start := strings.Index(page, `id="ob-done"`)
	if start < 0 {
		t.Fatal("the flash-done panel is gone, and with it every exit from a finished flash")
	}
	// The panel spans several lines, so read its element rather than one line.
	end := strings.Index(page[start:], "</div>")
	if end < 0 {
		t.Fatal("the flash-done panel does not close")
	}
	done := page[start : start+end]
	if !strings.Contains(done, `id="ob-close"`) {
		t.Fatal("the flash-done panel offers no way to acknowledge a finished flash and stay on the hub")
	}
	if !strings.Contains(done, "Done") {
		t.Error("the done control is not labelled as finishing the job")
	}
	src := readAppJS(t)
	handler := blockOfLine(t, src, `$("#ob-close").onclick`)
	// It must actually close the dialog, and must not navigate anywhere.
	if !strings.Contains(handler, "closeJoinDialog()") {
		t.Error("Done does not close the join dialog")
	}
	if strings.Contains(handler, "openOrbByIP") {
		t.Error("Done navigates to the orb, which is what the other button already does")
	}
}

// A control whose class matches no rule renders as unstyled text: it is present, it
// works, and it reads as broken. Nothing else in this suite looks at the stylesheet for
// a class the markup invented, which is how the flash modal's two shape tags and the
// card's update badge nearly shipped invisible.
func TestFlashModalClassesAreStyled(t *testing.T) {
	page := readWebFile(t, "index.html")
	css := readWebFile(t, "app.css")
	// Only the two dialogs this change added, and the card row that opens them.
	var markup strings.Builder
	// Only the two dialogs. Each closes at column zero, which is what makes the
	// boundary below exact; an indented element would sweep the region past itself
	// into whichever dialog happens to close next, and accuse this change of classes
	// it never introduced.
	for _, id := range []string{`id="ff-mask"`, `id="rt-mask"`} {
		start := strings.Index(page, id)
		if start < 0 {
			t.Fatalf("%s is gone from the page", id)
		}
		// The dialog's own closing tag is the boundary: the outer one sits alone on its
		// line, so an inner div cannot end the region early and the scan cannot run on
		// into the next dialog's controls, which this change did not add.
		end := strings.Index(page[start:], "\n</div>")
		if end < 0 {
			t.Fatalf("%s does not close", id)
		}
		markup.WriteString(page[start : start+end])
		markup.WriteString("\n")
	}
	used := map[string]bool{}
	for _, m := range regexp.MustCompile(`class="([^"]+)"`).FindAllStringSubmatch(markup.String(), -1) {
		for _, c := range strings.Fields(m[1]) {
			used[c] = true
		}
	}
	if len(used) == 0 {
		t.Fatal("no classes found in the new dialogs, so this test asserts nothing")
	}
	for class := range used {
		// .mask and .dialog are the page's existing shell; .hint and .check the
		// existing form idioms. Each must still have a rule somewhere.
		if !strings.Contains(css, "."+class) {
			t.Errorf("class %q is used by the new dialogs and matched by no rule in app.css", class)
		}
	}
	// The card row's badge and the build panel's shape tags are carried by id
	// selectors, named rather than left to the loop, because an id is not a class.
	for _, sel := range []string{"#ob-build .tag", "#mn-updatebadge"} {
		if !strings.Contains(css, sel) {
			t.Errorf("app.css has no %s rule, so that control renders unstyled", sel)
		}
	}
}

// The library card's two Install presses are the only mutating controls on the face, and a
// press that reaches no route is indistinguishable from a card that did nothing. This is the
// same class of bug the selector check above exists for: it fails silently in a browser.
func TestLibraryPressesReachRoutesTheHubServes(t *testing.T) {
	// The routes are posted by app.js's helper and tabs.js's picker; both sides are named so a
	// rename on either one fails here rather than silently in a browser.
	app := readWebFile(t, "app.js")
	tabs := readWebFile(t, "tabs.js")
	if !strings.Contains(app, "/api/library/install?ip=") {
		t.Error("app.js never posts to /api/library/install, so the Install presses answer nothing")
	}
	// Import files the shelf and stops: it always keeps, and it never installs. The install
	// flag leaving this call site is the point — the row that results carries the Install
	// button, so an imported app travels the same deliberate path as one already on the hub.
	if !strings.Contains(tabs, "/api/apps/import?keep=1") {
		t.Error("the import press no longer asks the hub to keep the file")
	}
	if strings.Contains(tabs, "install=1&ip=") {
		t.Error("the import still installs onto the orb in hand; that is the row's job now")
	}
	// The delete button reaches the hub's one library-removal door.
	if !strings.Contains(tabs, "/api/library/rm?") {
		t.Error("the library row offers Remove from hub library and posts to no route")
	}

	if !strings.Contains(tabs, "streamInstall(orbIP, e.slug") {
		t.Error("tabs.js never calls streamInstall(orbIP, e.slug, so the row's Install/Update presses are wired to nothing")
	}
	// D38: a theme has no card-only half-step. The shelf's theme reaches the dial
	// through /api/library/push, whose upload door stores on the device's own
	// promise — the Themes face's Install press dials exactly that route.
	if !strings.Contains(app, "/api/library/push?kind=theme") {
		t.Error("app.js never posts kind=theme to /api/library/push, so a shelf theme has no Install door")
	}
	if !strings.Contains(tabs, "/api/library/push?kind=app&name=") {
		t.Error("the unified row's Add to card button reaches no route; the filing verb is decoration")
	}
	if strings.Contains(tabs, "/api/library/seed") || strings.Contains(app, "/api/library/seed") {
		t.Error("the client still posts to the renamed /api/library/seed route")
	}
	if !strings.Contains(app, "async function streamInstall(") {
		t.Error("no streamInstall reader in app.js")
	}
}

// The complaint this mandate pins: a press wrote one line into a <pre> beneath the row and
// then said nothing until the whole run finished, which for a FORMAT 3 container over WiFi
// reads as a hang. The press now opens the shared flash panel before the first byte leaves
// and streams the hub's steps into it.
func TestLibraryInstallOpensTheSharedProgressPanel(t *testing.T) {
	tabs := readWebFile(t, "tabs.js")
	app := readWebFile(t, "app.js")
	// Each press handler is checked inside its own body: counting fpOpen calls file-wide would
	// pass on the manage face's unrelated flash panel and miss a Library press that stayed
	// silent, which is the exact bug this mandate exists for.
	for _, probe := range []struct {
		label string
		mark  string
	}{
		// The app press moved into installLibButton, which serves Install and Upgrade from
		// one body: the label arrives as the `name` parameter, so the probe is the parameter
		// assignment rather than a literal that no longer appears. A1 step 3 lifted that body
		// into installRun so the site Update (§7.4) walks the SAME run after the add door;
		// the probe follows the body, and every app press still funnels through it.
		{"the app row's Install press", "async function installRun(e, btn, txt, name, force)"},
		// D38: a theme's Install press is the library row in app.js's themeLibraryRows,
		// and its progress is one bar that fills while the push streams — the push
		// route speaks the install ladder's own NDJSON dialect, so the bar moves
		// with real bytes.
		{"the theme row's Install press", `inst.textContent = newer ? "Update" : unsure ? "Replace" : "Install";`},
	} {
		src := tabs
		if probe.label == "the theme row's Install press" {
			src = app
		}
		at := strings.Index(src, probe.mark)
		if at < 0 {
			t.Errorf("%s is not in its file at all", probe.label)
			continue
		}
		// The body is the handler alone: from its own `btn.onclick` to the two-space-indented
		// brace that closes it. A looser cut ran past the app press into the theme press and
		// let a silent app button pass on the theme's fpOpen.
		onslice := "async function installRun(e, btn, txt, name, force)"
		verdict := "if (ok) fpClose();"
		wants := []string{"fpOpen();", "fpUI()", "streamInstall(orbIP"}
		if probe.label == "the theme row's Install press" {
			onslice = "inst.onclick = async () =>"
			verdict = "fpClose();"
			wants = []string{"fpOpen();", "fpUI()", "/api/library/push?kind=theme"}
		}
		onclick := strings.Index(src[at:], onslice)
		if onclick < 0 {
			t.Errorf("%s has no click handler", probe.label)
			continue
		}
		body := src[at+onclick:]
		if n := strings.Index(body, "\n  };"); n > 0 {
			body = body[:n]
		} else if n := strings.Index(body, "\n    };"); n > 0 {
			body = body[:n]
		} else if n := strings.Index(body, "\n  return ok;\n}"); n > 0 {
			body = body[:n]
		}
		for _, want := range wants {
			if !strings.Contains(body, want) {
				t.Errorf("%s does no %s, so the press has no window while the container crosses the room",
					probe.label, want)
			}
		}
		// Success may close the panel; a refusal may not, because the refusal IS the panel's
		// last word and Close is the operator's decision.
		if !strings.Contains(body, verdict) {
			t.Errorf("%s does not close the panel on success, or the close is not scoped to it",
				probe.label)
		}
	}
	// The bar is fed by the hub's byte-progress steps, and the headline by every step.
	// The bar and the step rows live in stepList now, which the panel's frame hands its bar.
	for _, want := range []string{`action === "uploading"`, "frame.doing.textContent", "sl.bytes(j.note)", "ui.bar.style.width"} {
		if !strings.Contains(app, want) {
			t.Errorf("app.js has no %s, so a mid-upload step cannot move the panel", want)
		}
	}
	if !strings.Contains(app, "frame && frame.log ? frame.log : out") {
		t.Error("the install steps no longer reach a visible frame")
	}
}

// The post-flash wait is one line per tick, and two sentences was the reported verbosity.
func TestPostFlashWaitLinesAreOneSentence(t *testing.T) {
	app := readWebFile(t, "app.js")
	if !strings.Contains(app, "of ") || !strings.Contains(app, "waiting for the orb to restart") {
		t.Error("the post-flash wait lost its elapsed-of-total or its next-action half")
	}
	for _, gone := range []string{"and will announce itself when it is back", "if it goes quiet for too long"} {
		if strings.Contains(app, gone) {
			t.Errorf("the post-flash wait carries the removed tail %q", gone)
		}
	}
}

// D36 §7: the shell is not an app the face offers. Two separate things kept naming it —
// APP_TITLES carried a label for it, and loadApps drew every row the ledger returned,
// compiled ones included, so the operator got a fourth sub-tab whose whole body was the
// sentence "built into the firmware — always on". A row with no verb on it is not an app.
func TestAppsFaceNeverListsTheBuiltInShell(t *testing.T) {
	tabs := readWebFile(t, "tabs.js")
	at := strings.Index(tabs, "const APP_TITLES")
	if at < 0 {
		t.Fatal("APP_TITLES is gone from tabs.js")
	}
	line := tabs[at:]
	if n := strings.Index(line, "\n"); n > 0 {
		line = line[:n]
	}
	if strings.Contains(line, "menu") {
		t.Errorf("the shell is back in the face's label table: %s", strings.TrimSpace(line))
	}
	// The filter lives in the load itself, not in one caller: a later face that reads
	// appList inherits the decision rather than re-deriving it.
	load := tabs[strings.Index(tabs, "async function loadApps("):]
	if n := strings.Index(load, "\n}\n"); n > 0 {
		load = load[:n]
	}
	if !strings.Contains(load, ".compiled") {
		t.Error("loadApps no longer filters on compiled, so the shell is listed again")
	}
	// A quarantined built-in is the one compiled state with a verb on it — Clear fault —
	// and dropping it would hide the only row explaining a half-drawing dial.
	if !strings.Contains(load, "a.failed") {
		t.Error("loadApps drops failed built-ins, so a quarantined shell has no Clear fault door")
	}
	// And the header stays quiet about what it filtered. The one compiled row
	// every board carries is the shell, and a permanent "1 built-in not listed"
	// on every load is the noise an owner called unnecessary (2026-10-28): a
	// row with no verb and no question has no business in a count.
	if strings.Contains(load, "built-in") {
		t.Error("the Apps state line counts built-ins again; a filtered row with no verb is not a fact to print")
	}
}

// The report this mandate exists for: Install said "installed on the orb in hand" and the
// list beside it still had no such app — no sub-tab, no On/Off toggle, no Uninstall door
// for the thing the operator had just spent sixty seconds putting on the dial. The press
// owns the re-read; nothing else on this face refreshes the ledger by itself.
func TestLibraryInstallRefetchesTheLedgerItJustChanged(t *testing.T) {
	tabs := readWebFile(t, "tabs.js")
	for _, probe := range []struct {
		label  string
		file   string // "tabs" or "app"
		mark   string
		want   string
		surviv string
	}{
		{"the app row's Install press", "tabs", "btn.textContent = name;", "loadApps()", "libVerdict"},
		// D38: the shelf theme's Install re-reads through loadThemes, and its own
		// refusal line is the survivor sentence — the push has no row verdict to keep.
		{"the theme row's Install press", "app", `inst.textContent = newer ? "Update" : unsure ? "Replace" : "Install";`, "loadThemes(themeIP)", "install refused"},
	} {
		src := tabs
		if probe.file == "app" {
			src = readWebFile(t, "app.js")
		}
		at := strings.Index(src, probe.mark)
		if at < 0 {
			t.Errorf("%s is not in %s.js at all", probe.label, probe.file)
			continue
		}
		body := src[at:]
		if n := strings.Index(body, "\n  };"); n > 0 {
			body = body[:n]
		} else if n := strings.Index(body, "\n    };"); n > 0 {
			body = body[:n]
		}
		if !strings.Contains(body, probe.want) {
			t.Errorf("%s never re-reads %s, so the dial's new row waits for a tab press to appear",
				probe.label, probe.want)
		}
		// The verdict the press earned has to survive that re-render, or the re-read
		// deletes the only sentence answering the press.
		if !strings.Contains(body, probe.surviv) {
			t.Errorf("%s re-renders straight over its own answer", probe.label)
		}
	}
	// A row the ledger lists says so wherever it is drawn, not only after a press.
	if !strings.Contains(tabs, "on the dial\"") {
		t.Error("library rows no longer mark the containers the ledger says are installed")
	}
}

// Uninstall leaves the container on the card by the device's own design, so the drop zone
// is the only place an operator can finish the job, reclaim the space, or clear a file the
// dial refuses. The verb is the device's file-manager door, the same one Files drives.
// Uninstall leaves the container on the card by the device's own design, so the
// unified row is the only place an operator can finish the job, reclaim the space,
// or clear a file the dial refuses. The verb is the device's file-manager door,
// the same one Files drives — and since D38 it hangs off the same row that owns
// the card chip, not off a separate drop-zone pane.
func TestCardDropZoneCanEraseAContainer(t *testing.T) {
	tabs := readWebFile(t, "tabs.js")
	at := strings.Index(tabs, "function eraseCardButton(")
	if at < 0 {
		t.Fatal("eraseCardButton is gone from tabs.js")
	}
	zone := tabs[at:]
	if n := strings.Index(zone, "\nfunction "); n > 0 {
		zone = zone[:n]
	}
	for _, want := range []string{"Remove from card", "/api/v1/sd/rm?path=", "askConfirm("} {
		if !strings.Contains(zone, want) {
			t.Errorf("the card row has no %s, so a card container cannot be erased from this face", want)
		}
	}
	// The path is the device's own filed name: apps/, .orbapp, and the listing's
	// OWN stem — a file that arrived under a stem other than its slug is erased
	// under the name the card actually holds, not the one the slug hopes for.
	if !strings.Contains(zone, `"apps/" + stem + ".orbapp"`) {
		t.Error("the delete does not name the card path the listing filed the file at")
	}
	// The door hangs off the bare card fact, not the ok-only branch: a refused
	// row is the likeliest one to want erasing.
	rw := tabs[strings.Index(tabs, "function appRow("):]
	if n := strings.Index(rw, "\nfunction "); n > 0 {
		rw = rw[:n]
	}
	if strings.Contains(rw, "if (c.ok)") && strings.Index(rw, "if (c.ok)") < strings.Index(rw, "eraseCardButton(") {
		t.Error("the remove door sits behind an ok-only guard, so a refused container cannot be cleared")
	}
	if !strings.Contains(rw, "if (c)") || strings.Index(rw, "if (c)") > strings.Index(rw, "eraseCardButton(") {
		t.Error("the row no longer offers Remove from card on the bare fact that the card holds it")
	}
}

// The Themes face drew its chooser only above one app, so a dial with a single
// theme-capable app — every dial in the fleet today — showed a list of themes belonging to
// nobody. The chooser names the pane; one app still has exactly one right name.
func TestThemesFaceNamesItsAppEvenWithOnlyOne(t *testing.T) {
	app := readWebFile(t, "app.js")
	at := strings.Index(app, "function renderThemeTabs(")
	if at < 0 {
		t.Fatal("renderThemeTabs is gone from app.js")
	}
	tabs := app[at:]
	if n := strings.Index(tabs, "\n}\n"); n > 0 {
		tabs = tabs[:n]
	}
	if strings.Contains(tabs, "apps.length < 2") {
		t.Error("renderThemeTabs still bails below two apps, so a one-app orb names nothing")
	}
	if !strings.Contains(tabs, "apps.length === 1") {
		t.Error("renderThemeTabs has no single-app branch")
	}
	if !strings.Contains(tabs, `" themes"`) {
		t.Error("the single-app tab does not say themes, so the pane wears no label")
	}
	// The single-app branch drew a BUTTON whose click re-read the list already on
	// screen, which is a second door into the room the operator is standing in and a
	// card read priced as a no-op. One theme-capable app has nothing to choose, so the
	// pane wears a heading.
	if strings.Contains(tabs, "mk(apps[0].slug") {
		t.Error("the one-app pane is back to a button whose only act is to re-read what it shows")
	}
	if !strings.Contains(tabs, `"tablabel"`) {
		t.Error("the one-app pane has no static label to name itself with")
	}
	// One answer, shared by the chooser, the state line, the empty pane and the Edit row.
	// Four private guesses is the shape the bug had.
	if !strings.Contains(app, "function themeFaceScope(") {
		t.Error("no themeFaceScope: the face is back to inferring its app in four places")
	}
	if n := strings.Count(app, "themeAppsRows.length === 1 ? themeAppsRows[0].slug"); n > 1 {
		t.Errorf("%d sites still re-derive the one-app answer beside themeFaceScope", n)
	}
	if !strings.Contains(app, "themeAppTitle(scope)") {
		t.Error("the Themes state line does not name the app whose themes it counted")
	}
}

// H1 (owner, 2026-11-03): under Themes each app has its own tab with its own themes and its
// own editor. Since the theme pool every app wears its own theme, so there is no pane of
// everyone's rows, and the state line says what the app in view wears, not the one OS-wide
// name. Which app is on the glass is not shown and does not pick the tab (owner, 2026-11-05):
// a theme does not depend on it, and the mark went stale as soon as the orb changed app.
func TestThemesFaceIsOneTabPerApp(t *testing.T) {
	app := readWebFile(t, "app.js")
	at := strings.Index(app, "function renderThemeTabs(")
	if at < 0 {
		t.Fatal("renderThemeTabs is gone from app.js")
	}
	tabs := app[at:]
	if n := strings.Index(tabs, "\n}\n"); n > 0 {
		tabs = tabs[:n]
	}
	if strings.Contains(tabs, `"All"`) {
		t.Error("the Themes face offers an All tab again: a pane of every app's rows has no one answer to what it wears")
	}
	if strings.Contains(tabs, "on_glass") || strings.Contains(tabs, "on the glass") {
		t.Error("the Themes tabs mark the app on the glass again: it goes stale when the orb changes app")
	}
	sc := app[strings.Index(app, "function themeFaceScope("):]
	if n := strings.Index(sc, "\n}\n"); n > 0 {
		sc = sc[:n]
	}
	if strings.Contains(sc, "on_glass") {
		t.Error("with no tab pressed the face opens on the app on the glass again, not the first tab")
	}
	if !strings.Contains(app, "scopeRow.wearing") || !strings.Contains(app, `" wears \""`) {
		t.Error("the Themes state line no longer says what the app in view wears")
	}
}

// The join-time seed is supposed to leave a shelf the owner emptied alone. It read the
// count off /api/fleet, and the store became an address book that carries no such field,
// so the guard became `if (undefined) return` and every rejoin refilled the board. The
// mandate is the read itself and the built-in exclusion: h_apps_list's installed tier
// carries the shell, so a count that includes it never reads empty and the seed dies.
//
// The gate moved hubs on 2026-10-29. Held by the page, it sat ahead of the install route and
// could not see the adoption mark, so a lonely-erased board — whose SD card keeps every
// container the last orb life wrote, because a ROM chip erase does not touch the card — read
// as an owner's shelf and was never seeded. The rule is the same one, in shelfHoldsOwnersContent,
// now behind the slate check instead of in front of the run.
func TestAutoInstallGatesOnTheLedgerNotOnAVanishedField(t *testing.T) {
	app := readWebFile(t, "app.js")
	at := strings.Index(app, "async function autoInstall(")
	if at < 0 {
		t.Fatal("autoInstall is gone from app.js")
	}
	body := app[at:]
	if n := strings.Index(body, "\n}\n"); n > 0 {
		body = body[:n]
	}
	if strings.Contains(body, `getJSON("/api/fleet")`) {
		t.Error("the join gate still reads /api/fleet, whose rows carry no app count")
	}
	if !strings.Contains(body, "installTried.has(ip)") {
		t.Error("the join gate lost its one-attempt-per-address memory")
	}

	// The gate is a hub rule now, and it still reads a real ledger with the built-in
	// excluded. A hub-side gate that counted the shell would never see an empty board.
	src, err := os.ReadFile("installflow.go")
	if err != nil {
		t.Fatalf("installflow.go: %v", err)
	}
	fn := string(src)
	at = strings.Index(fn, "func (s *Server) shelfHoldsOwnersContent")
	if at < 0 {
		t.Fatal("the join-time shelf gate is gone from the hub, so nothing protects an owner's shelf")
	}
	fn = fn[at:]
	if n := strings.Index(fn, "\n}\n"); n > 0 {
		fn = fn[:n]
	}
	if !strings.Contains(fn, "AppsList") {
		t.Error("the hub's shelf gate reads no ledger, so it cannot know whether the shelf is empty")
	}
	if !strings.Contains(fn, "Compiled") {
		t.Error("the hub's shelf gate counts built-ins, so no dial ever answers as empty")
	}
}

// §1–§3 of the library-install ruling: three app states, a version-aware library row, and
// an import that imports. Every one of these is a text gate on the shipped face, because
// the failure mode the operator named was the face offering a verb the product decided not
// to have, and no amount of Go-side correctness shows up in a browser.
func TestAppsFaceOffersThreeStatesAndNoToggle(t *testing.T) {
	tabs := readWebFile(t, "tabs.js")

	// The erase that finishes a removal walks the device's two doors in order: free the
	// slot, then delete the container. Reversed, the sd rm erases the only copy the
	// uninstall still points at and the row cannot be reinstalled from the card.
	free := strings.Index(tabs, `/api/v1/apps/uninstall?id=`)
	rm := strings.Index(tabs, `/api/v1/sd/rm?path=`+`"+enc`)
	if free < 0 {
		free = strings.Index(tabs, "/api/v1/apps/uninstall?id=")
	}
	if rm < 0 {
		rm = strings.Index(tabs, "/api/v1/sd/rm?path=")
	}
	if free < 0 || rm < 0 {
		t.Fatalf("the erase button lost a leg (uninstall=%d sd/rm=%d)", free, rm)
	}
	// The order test runs inside eraseCardButton only, so the whole file matching is not
	// enough — scope the window to that function.
	start := strings.Index(tabs, "function eraseCardButton")
	if start < 0 {
		t.Fatal("eraseCardButton is gone; the one button that finishes a removal is the point of §1")
	}
	end := strings.Index(tabs[start:], "\nfunction ")
	body := tabs[start:]
	if end > 0 {
		body = tabs[start : start+end]
	}
	u := strings.Index(body, "/api/v1/apps/uninstall?id=")
	r := strings.Index(body, "/api/v1/sd/rm?path=")
	if u < 0 || r < 0 || u > r {
		t.Errorf("eraseCardButton must uninstall before it erases the container (uninstall at %d, sd/rm at %d)", u, r)
	}
	// The state the button exists for: installed AND still on the card, which is what an
	// ordinary Uninstall leaves behind. The button has to be offered on an installed row.
	face := tabs[strings.Index(tabs, "function appRow("):]
	if next := strings.Index(face, "\nfunction "); next > 0 {
		face = face[:next]
	}
	if !strings.Contains(face, "eraseCardButton(") {
		t.Error("the installed row offers no Remove from card, so no button finishes a removal")
	}
	if strings.Contains(face, "/api/v1/apps/enable") {
		t.Error("the installed row grew an enable toggle again")
	}
}

// The unified row (D38) is the face's whole verb table, and the ruling it has
// to carry is mutual exclusion: the dial holds a slot or it does not, and one
// row never shows Install and Uninstall at once. An owner pressed Install on a
// row the hub had marked "installed, switched off" and the row answered
// "installed" while nothing moved — the state between the two verbs is not a
// state this face keeps. Update appears only on the ordinals' say-so, and a
// shelf copy can always be deleted.
func TestLibraryRowYieldsToWhatTheDialAlreadyRuns(t *testing.T) {
	tabs := readWebFile(t, "tabs.js")
	start := strings.Index(tabs, "function appRow(")
	if start < 0 {
		t.Fatal("appRow is gone")
	}
	end := strings.Index(tabs[start:], "\nfunction ")
	body := tabs[start:]
	if end > 0 {
		body = tabs[start : start+end]
	}

	// Install requires the ABSENCE of a slot (not a) — that is what makes the
	// two doors mutually exclusive by construction, and it is also why a
	// current app never offers to reinstall: a slot's presence hides the door.
	// A1 §7.4 adds one more suppressor with the same polarity: a row the store
	// can Update shows Update, never a second verb for the same question.
	if !strings.Contains(body, "if (!a && (f || (c && c.ok)) && !updateGate(e) && !su)") {
		t.Error("appRow's Install door is not gated on the absence of a slot, so one row " +
			"can offer Install and Uninstall at once")
	}
	// Uninstall is the exact complement: a slot, not built in.
	if !strings.Contains(body, "if (a && !a.compiled)") {
		t.Error("appRow's Uninstall door no longer keys on the slot alone")
	}
	// Update is the same door with newer bytes behind it, and only when the ordinals
	// say so. The gate lives in updateGate, and it must refuse both a same-release
	// card (>= 0 comparison) and a row where nothing was ever present.
	ug := tabs[strings.Index(tabs, "function updateGate("):]
	if n := strings.Index(ug, "\nfunction "); n > 0 {
		ug = ug[:n]
	}
	if !strings.Contains(ug, "verCompare(e.card.version, e.lib.version) >= 0") ||
		!strings.Contains(ug, "verCompare(e.installed.version, e.lib.version) >= 0") {
		t.Error("updateGate does not refuse same-or-newer stamps; an unstamped or current pair would read as an update")
	}
	// Another build of the same release (the +hash differs) is how a rebuild between
	// releases reaches the dial: Update is offered for it, before the ordering refusals.
	if i, j := strings.Index(ug, "if (sameRelease(have, e.lib.version)) return true;"), strings.Index(ug, "verCompare(e.card.version"); i < 0 || i > j {
		t.Error("updateGate does not offer another build of the same release ahead of the ordering refusals")
	}
	if !strings.Contains(ug, "if (!e.card && !e.installed) return false") {
		t.Error("updateGate offers an Update for an app that is nowhere — that row's verb is Install")
	}
	if !strings.Contains(body, "removeFromLibraryButton") {
		t.Error("appRow no longer offers to delete the hub's own copy")
	}
	if !strings.Contains(tabs, "/api/library/rm?kind=app") {
		t.Error("the library delete never dials /api/library/rm, so the button is decoration")
	}
}

func TestImportImportsAndNeverInstalls(t *testing.T) {
	page := readWebFile(t, "index.html")
	tabs := readWebFile(t, "tabs.js")

	if strings.Contains(page, `id="lib-keep"`) || strings.Contains(page, `id="lib-install"`) {
		t.Error("the import row grew its checkboxes back; import files the library and the row's Install moves it onto a board")
	}
	if !strings.Contains(page, "Import an app") {
		t.Error("the button still says \"Add an app\"; the verb that matters is that nothing installs")
	}
	// The press must send keep and must NOT send install, in either direction: a face that
	// quietly installed would do the thing the operator just asked it to stop doing.
	start := strings.Index(tabs, "function wireLibraryImport")
	if start < 0 {
		t.Fatal("wireLibraryImport is gone")
	}
	end := strings.Index(tabs[start:], "\nfunction ")
	body := tabs[start:]
	if end > 0 {
		body = tabs[start : start+end]
	}
	if !strings.Contains(body, "/api/apps/import?keep=1") {
		t.Error("the import no longer asks the hub to keep the file")
	}
	if strings.Contains(body, "install=1") {
		t.Error("the import sends install=1; it files into the library and stops there")
	}
}

// An import picker names its own extension and nothing else: a MIME type such as
// application/octet-stream makes the dialog offer every binary (.exe, .zip), and the
// handler checks the picked name too, since the dialog's "All files" escapes the list.
func TestImportPickersOfferOnlyTheirOwnFiles(t *testing.T) {
	page := readWebFile(t, "index.html")
	app := readWebFile(t, "app.js")
	tabs := readWebFile(t, "tabs.js")
	for id, accept := range map[string]string{"mn-fw-file": ".orbtheme", "lib-file": ".orbapp", "ob-fwfile": ".zip,.bin"} {
		want := `id="` + id + `" accept="` + accept + `"`
		if !strings.Contains(page, want) {
			t.Errorf("index.html: want %s", want)
		}
	}
	if strings.Contains(page, "application/octet-stream") {
		t.Errorf("index.html: an accept list names application/octet-stream, which offers every binary")
	}
	for src, want := range map[string]string{
		app:  `pickedAs(f, [".orbtheme"], "a theme")`,
		tabs: `pickedAs(f, [".orbapp"], "an app")`,
	} {
		if !strings.Contains(src, want) {
			t.Errorf("want the handler to check the picked name: %s", want)
		}
	}
	if !strings.Contains(app, `pickedAs(f, [".zip", ".bin"], "a firmware image")`) {
		t.Errorf("want the firmware picker to check the picked name")
	}
}

// K10: the Themes face is two lists, the orb's card and the app's library on the hub, and
// the library rows are the entries: drafts, themes, unsent changes, stale bakes, each opening
// in the editor by name, and Rebake all opening the editor to rebake.
func TestThemesFaceListsTheLibraryByEntry(t *testing.T) {
	app := readAppJS(t)
	load := blockOf(t, app, "async function loadThemes(ip)")
	for _, want := range []string{`themeSection("On "`, `/api/library/entries?app=`} {
		if !strings.Contains(load, want) {
			t.Errorf("loadThemes has no %s", want)
		}
	}
	if strings.Contains(load, `getJSON("/api/library")`) {
		t.Error("loadThemes still reads the shelf listing; the library rows come from the entries")
	}
	rows := blockOf(t, app, "function themeLibraryRows")
	for _, want := range []string{`themeSection("In the hub library"`, `"Rebake all (`, `{ rebake: true }`, `{ entry: e.name }`,
		`"Discard changes"`, `forget(e, "draft"`, `forget(e, "all"`, `"needs a rebake"`, "\"theme \\u00b7 unsent changes\"", `"made with "`, `tag("draft"`} {
		if !strings.Contains(rows, want) {
			t.Errorf("the library rows have no %s", want)
		}
	}
	door := blockOf(t, app, "function openThemeEditor")
	for _, want := range []string{`"&entry="`, `"&rebake=1"`} {
		if !strings.Contains(door, want) {
			t.Errorf("the editor door does not pass %s", want)
		}
	}
}

// TestInstallStepsWordALiveLanding: on step C firmware a new app lands without a reboot, and the
// hub sends a `loaded` step for it. The page must have a word for that action — otherwise it
// renders the raw action and an owner reading "loaded" has no idea the orb did not restart — and
// it must show the hub's own note when a step is skipped rather than inventing "not checked".
func TestInstallStepsWordALiveLanding(t *testing.T) {
	app := readAppJS(t)
	for _, want := range []string{
		`case "loaded":`,
		"no restart",
		`sl.skip(j.note ||`,
	} {
		if !strings.Contains(app, want) {
			t.Errorf("app.js never contains %q, so the live landing is not worded on the page", want)
		}
	}
}

// H1b-3 (design ruling 32): the door onto orb-studio.net is Orb Manager's own, so it stands
// on the home view's Theme library rather than in an orb's Themes tab, and it asks for no
// board. The hub's half (h1b-1) and the editor's half (h1b-2) are tested where they live;
// what is at stake here is the seam between them — the markup the press needs, the fetch
// the press makes, the ticket Orb Manager's own copy of an editor is opened on, and the
// one message that says a bake landed. Every pin below is the difference between a button
// that imports a theme and a button that fetches a bundle and then says nothing at all.
func TestSiteImportDoorInTheLibrary(t *testing.T) {
	page := readWebFile(t, "index.html")
	app := readAppJS(t)
	// The door and its list are the home view's: an import needs no orb, so neither does
	// the shelf the import fills.
	home := regionOf(t, page, `<main id="manage"`, "</main>")
	for _, id := range []string{"mn-libthemes", "mn-site-btn", "mn-site-row", "mn-site-link", "mn-site-go", "mn-site-state", "mn-lib-list", "mn-site-connect", "mn-site-conn", "mn-site-designs", "mn-site-disconnect"} {
		if !strings.Contains(home, `id="`+id+`"`) {
			t.Errorf(`#%s is not inside <main id="manage">: the Theme library is the home view's, and so is its door`, id)
		}
	}
	// The link row starts folded: a door that stands open over the toolbar every
	// time the page loads is a field the operator has to dismiss, not a door.
	row := blockOfLine(t, home, `id="mn-site-row"`)
	if !strings.Contains(row, "hidden") {
		t.Error(`#mn-site-row is not hidden in the markup, so the link field is open before it is asked for`)
	}
	// H4 step 3 turned this door on: the button is labelled and no longer dead, and it is
	// still hidden in markup so it shows only once the hub says the site door is open. Its
	// life after that is a fact of the link's scopes, drawn by drawSiteLink — see
	// TestSiteUploadButtonIsEnabledByScopesOnly, which is this pin's successor.
	upload := blockOfLine(t, home, `id="mn-lib-upload"`)
	if !strings.Contains(upload, "hidden") {
		t.Error(`#mn-lib-upload is not hidden in the markup, so it shows before the hub says the site is open`)
	}
	if strings.Contains(upload, "disabled") {
		t.Error(`#mn-lib-upload carries a disabled attribute again: a -site hub with designs:write can upload now`)
	}
	// The Themes card keeps its own import (a file onto an orb) and loses the site's,
	// which is the one thing about that tab this step changes.
	card := cardMarkup(page, "mn-themecard")
	if card == "" {
		t.Fatal("index.html has no #mn-themecard to read")
	}
	for _, gone := range []string{"mn-site-btn", "mn-site-row"} {
		if strings.Contains(card, `id="`+gone+`"`) {
			t.Errorf("#%s is still in the Themes card, where it can only be pressed with an orb in hand", gone)
		}
	}
	// The editor pane fills the window from outside BOTH views, because the home view
	// opens it too: a pane inside the hidden #orb view is display:none there whatever
	// the class says.
	if strings.Contains(card, `id="mn-theme-editor"`) {
		t.Error("#mn-theme-editor is back inside the Themes card, where the home view cannot show it")
	}
	if strings.Contains(regionOf(t, page, `<section id="orb"`, "</section>"), `id="mn-theme-editor"`) {
		t.Error(`#mn-theme-editor is inside <section id="orb">, so it cannot open on the home view`)
	}
	// The paste, the press and the Enter in the field all reach the same act.
	press := blockOf(t, app, "async function siteImportPress()")
	if !strings.Contains(press, `"/api/site/import"`) {
		t.Error("the import does not post to /api/site/import: the hub's door is the only thing that dials the site")
	}
	if !strings.Contains(press, `body: JSON.stringify({ link: text })`) {
		t.Error("the import does not send the pasted text as {link} — the field's value never reaches the hub")
	}
	if !strings.Contains(press, `.trim()`) {
		t.Error("the import fetches what was typed without trimming it: a trailing space is a refused link")
	}
	if !strings.Contains(press, "go.disabled = true") {
		t.Error("a press does not disable its own button, so the second one fetches a second ticket for the same link")
	}
	// No orb, and no orb's app listing either: the shelf's own rows are what says
	// whether an editor for this app is on this machine.
	for _, gone := range []string{"themeIP", "openThemeEditor(", "themeAppsRows"} {
		if strings.Contains(press, gone) {
			t.Errorf("the import still reaches for %s: an import needs no board and no board's apps", gone)
		}
	}
	// The empty field is refused in the door's own words and not by the hub: an empty
	// POST buys an error sentence from the far end for nothing.
	if !strings.Contains(press, `"paste a theme\u2019s link from orb-studio.net first"`) {
		t.Error("an empty field is not refused in the door's own words")
	}
	if !strings.Contains(press, `"the hub did not answer: "`) {
		t.Error("a hub that never answers is reported as a hub that never answers, not as its own error")
	}
	for _, want := range []string{"siteImportEnded()", "siteImportLanded(", "siteImportClosed()"} {
		if !strings.Contains(app, want) {
			t.Errorf("app.js has no %s: the door is missing one of its three endings", want)
		}
	}
	// The ticket reaches the frame that reads it, and that frame is Orb Manager's own
	// editor: the hub's copy of the app, at the hub's own address, with no orb named.
	hubDoor := blockOf(t, app, "function openLibraryEditor")
	if !strings.Contains(hubDoor, `"/editor/hub/"`) {
		t.Error("openLibraryEditor does not open /editor/hub/, so the import is baked by an orb's editor after all")
	}
	if !strings.Contains(hubDoor, `"&import="`) {
		t.Error("openLibraryEditor never appends &import=, so the fetched bundle is never shown to an editor")
	}
	if strings.Contains(hubDoor, "?orb=") {
		t.Error("openLibraryEditor names an orb: the hub's own editor has none, and dialing a board is how a board gets blamed for a failed import")
	}
	// The tail that opens the editor is shared, not copied. H2 grew a second door onto
	// the same judgement (the signed-in owner's own design, imported by id), so the paste
	// door hands its fetched data to finishSiteImport, and finishSiteImport is where the
	// hub's own editor opens on the ticket. A copy would be two doors that drift apart.
	if !strings.Contains(press, "finishSiteImport(data)") {
		t.Error("siteImportPress does not hand its fetched data to the shared finishSiteImport tail: the two import doors would carry two copies of this judgement")
	}
	finish := blockOf(t, app, "async function finishSiteImport(data)")
	if !strings.Contains(finish, "openLibraryEditor(") {
		t.Error("finishSiteImport never opens Orb Manager's own editor on the ticket it fetched")
	}
	door := blockOf(t, app, "function openThemeEditor")
	if strings.Contains(door, `"&import="`) {
		t.Error("openThemeEditor still carries an import ticket: the Themes tab no longer imports, and a stale clause there is a door that half-works")
	}
	// The one message that says it worked, and the guard that makes it the RIGHT
	// frame's message: an editor for another app must not colour this import's line.
	bridge := blockOf(t, app, "async function themeBridge(ev)")
	at := strings.Index(bridge, `m.type === "theme.imported"`)
	if at < 0 {
		t.Fatal("the bridge ignores theme.imported, so a landed bake leaves the door saying \"+baking\" forever")
	}
	if !strings.Contains(bridge[at:min(at+200, len(bridge))], "m.app !== themeEditorApp") {
		t.Error("theme.imported is accepted from any app, so a replaced frame can report an import it never made")
	}
	// A hub editor has no card to write and no firmware to update, and says so rather
	// than dialing whatever address this page happens to be remembering.
	at = strings.Index(bridge, `themeEditorFrom === "hub"`)
	if at < 0 {
		t.Fatal("the bridge never asks whose editor the frame is, so a hub editor is offering to send to an orb")
	}
	if hubGate := bridge[at:min(at+400, len(bridge))]; !strings.Contains(hubGate, `m.type === "theme.save"`) ||
		!strings.Contains(hubGate, "this editor has no orb") {
		t.Error("a hub editor's theme.save is not refused in the door's own words")
	}
	// Closing without the message is its own answer, and a ✓ already standing is not
	// overwritten by it.
	closed := blockOf(t, app, "function siteImportClosed()")
	for _, want := range []string{`"the editor closed without importing: its status line said why"`, "\"\\u2713\"", "siteImportEnded()"} {
		if !strings.Contains(closed, want) {
			t.Errorf("siteImportClosed has no %s", want)
		}
	}
	closer := blockOf(t, app, "function closeThemeEditor()")
	if !strings.Contains(closer, "loadLibThemes()") {
		t.Error("closing an editor opened from the library never re-reads the library, so the theme the operator just baked is not on the list they return to")
	}
	if !strings.Contains(closer, `themeEditorFrom === "hub"`) {
		t.Error("closing the editor never asks whose editor it was, so a hub close re-reads an orb's card and the shelf the operator is looking at goes stale")
	}
	if !strings.Contains(app, "if (wasImport) siteImportClosed();") {
		t.Error("closing the editor never tells the import it ended, so the button stays disabled forever")
	}
	// The library row says where it came from, on both views that list themes, built the
	// way every other tag on the row is built: through the DOM, from bytes the hub wrote.
	rows := blockOf(t, app, "function themeLibraryRows")
	if !strings.Contains(rows, "th.origin") || !strings.Contains(rows, `tag("from "`) {
		t.Error("an imported theme's Themes-tab row carries no origin tag")
	}
	lib := blockOf(t, app, "async function loadLibThemes()")
	if !strings.Contains(lib, "t.origin") || !strings.Contains(lib, `"from "`) {
		t.Error("an imported theme's home-view row carries no origin tag")
	}
}

// H2 hub step 3 (design §5, §7.2): the human half of the site link is My orb-studio.net, and it
// lives in the Theme library right where Import lives — not as a new view. The binding is
// the four-state sentence drawn straight from link-status, and the fact that the whole thing
// waits behind the SAME door the closed hub already hides: every new id is inside #mn-site-row,
// so a hub built without -site (every release to date) hides the connect block without a new
// hiding line, and none of it reaches the DOM. These pins are the contract minus the pixels.
func TestSiteUISectionIsThereAndShut(t *testing.T) {
	page := readWebFile(t, "index.html")
	app := readAppJS(t)
	home := regionOf(t, page, `<main id="manage"`, "</main>")

	// (a) The new ids exist and stand inside the home view.
	for _, id := range []string{"mn-site-connect", "mn-site-conn", "mn-site-designs", "mn-site-disconnect", "mn-site-connect-block", "mn-site-designs-block"} {
		if !strings.Contains(home, `id="`+id+`"`) {
			t.Errorf(`#%s is missing from the home view: My orb-studio.net is half built`, id)
		}
	}

	// (b) The connect block is INSIDE #mn-site-row, not merely next to it, so the existing
	// closed-hub hiding (row.hidden = true) puts it away with the paste door — a sibling
	// would leak a Connect button onto a hub that cannot answer it. #mn-site-row closes at
	// its first </div>, and every block here is a <span>, so that first </div> is the row's
	// own end and the region is exactly its contents.
	rowRegion := regionOf(t, page, `id="mn-site-row"`, "</div>")
	for _, id := range []string{"mn-site-connect-block", "mn-site-designs-block"} {
		if !strings.Contains(rowRegion, `id="`+id+`"`) {
			t.Errorf(`#%s is not inside #mn-site-row, so a closed hub's hiding of that row does not hide it`, id)
		}
	}

	// (c) The row is still hidden in markup, and loadLibThemes still hides the whole row for
	// a closed hub (blockOfLine reads the one line the pin is about, as the existing door test does).
	if b := blockOfLine(t, page, `id="mn-site-row"`); !strings.Contains(b, "hidden") {
		t.Error(`#mn-site-row is not hidden in markup, so a closed hub would show the connect block at load`)
	}
	if !strings.Contains(app, `$("#mn-site-row").hidden = true`) {
		t.Error("loadLibThemes no longer hides #mn-site-row for a closed hub, so the new block would show there")
	}
	// The manage render reads the link — and only for an open hub, so a shut hub's page
	// never dials a route it does not register.
	lib := blockOf(t, app, "async function loadLibThemes()")
	if !strings.Contains(lib, "if (site) loadSiteLink()") {
		t.Error("loadLibThemes's manage render does not read the site link for an open hub")
	}

	// (d) The four binding sentences and the two fallback lines, drawn from link-status.state.
	for _, want := range []string{
		"Connect to orb-studio.net",        // none
		"Waiting for orb-studio.net",       // pending (the ellipsis is a \u2026 escape in source)
		"Connected as @",               // linked, with a handle
		"Connected to orb-studio.net",      // linked, no handle
		"Disconnected from orb-studio.net", // disconnected
		"Reconnect",                    // the disconnected button, which IS connect
	} {
		if !strings.Contains(app, want) {
			t.Errorf("app.js never words the %q state the lead review bound", want)
		}
	}
	// The empty list and the press fallback line the spec pinned.
	for _, want := range []string{"Nothing saved on orb-studio.net yet.", "open the link the hub printed if your browser stayed shut"} {
		if !strings.Contains(app, want) {
			t.Errorf("app.js is missing the pinned line %q", want)
		}
	}

	// (e) The three reads and two presses go through the hub's own doors, never to the site.
	for _, want := range []string{`"/api/site/link-status"`, `"/api/site/designs"`, `"/api/site/connect"`, `"/api/site/disconnect"`, `"/api/site/import"`} {
		if !strings.Contains(app, want) {
			t.Errorf("the section never reaches %s", want)
		}
	}
	// The Import on a design row rides the SAME designId door step 2 opened, and feeds the
	// SAME shared tail — the paste door's body stays {link}, the design door's is {designId}.
	di := blockOf(t, app, "async function siteDesignImport(btn, designId)")
	if !strings.Contains(di, `body: JSON.stringify({ designId: designId })`) {
		t.Error("a design Import does not post {designId} to the hub's door")
	}
	if !strings.Contains(di, "finishSiteImport(data)") {
		t.Error("a design Import does not feed its result to the shared finishSiteImport tail: the two doors would diverge")
	}

	// (f) No site word reaches the DOM unescaped: the list builds through the DOM, exactly
	// like the shelf — a name only ever in textContent, never a += or an innerHTML.
	draw := blockOf(t, app, "function siteDesignRow(d)")
	if !strings.Contains(draw, "createElement") || !strings.Contains(draw, ".textContent") {
		t.Error("a design row is not built through createElement/textContent: a design's name is foreign bytes")
	}
	if strings.Contains(draw, "innerHTML") {
		t.Error("a design row uses innerHTML: foreign bytes must never become markup")
	}

	// (g) One named poll interval and one named stop function — the forever-poll bug a UI
	// test cannot see, pinned by shape instead.
	if !strings.Contains(app, "const SITE_LINK_POLL_MS = 2000") {
		t.Error("the link poll's interval is not the one named constant SITE_LINK_POLL_MS")
	}
	if !strings.Contains(app, "const SITE_LINK_POLL_MAX_MS = 10 * 60 * 1000") {
		t.Error("the link poll has no named ten-minute deadline constant")
	}
	stop := blockOf(t, app, "function stopSiteLinkPoll()")
	if !strings.Contains(stop, "clearInterval(siteLinkPollTimer)") {
		t.Error("the link poll's stop conditions are not funnelled through one stopSiteLinkPoll function")
	}
	// Leaving the manage view must stop the wait: an orb opened over the library cannot be
	// the reason the hub keeps dialing a status endpoint nobody can see.
	sh := blockOf(t, app, "function show(view)")
	if !strings.Contains(sh, "stopSiteLinkPoll()") {
		t.Error("leaving the manage view never stops the connect poll")
	}
}

// upDialogRegion is the upload dialog's own markup: the mask through the panel it wraps.
// regionOf closes at the sequence that ends a wrapped panel rather than at the first </div>,
// because every row inside the panel is a div and the first one is a row's end, not the
// dialog's. The closing sequence is itself the nesting pin: mask, panel, rows.
func upDialogRegion(t *testing.T, page string) string {
	t.Helper()
	return regionOf(t, page, `<div class="mask" id="up-mask"`, "</div>\n  </div>\n</div>")
}

// buttonBlock is a button's opening attributes through its caption. A wrapped title — the
// upload button's is a ruling's whole sentence — breaks onto its own line, where the single
// line blockOfLine answers with cuts the words a pin needs in half. The end sequence is the
// same one the toolbar pins at the compose buttons use, bounds and all.
func buttonBlock(t *testing.T, page, id string) string {
	t.Helper()
	at := strings.Index(page, `id="`+id+`"`)
	if at < 0 {
		t.Fatalf("index.html lost #%s", id)
	}
	end := strings.Index(page[at:], "</button>")
	if end < 0 || end > 600 {
		t.Fatalf("#%s is no longer a captioned button", id)
	}
	return page[at : at+end]
}

// H4 hub step 3 (design §6's dialog, §7's hub rows): the button H2's UI reserved becomes the
// upload dialog, and its life is a fact of the scopes the SITE answered — not of the scopes
// this hub asked for, and not of the state file's shape. The pins are the contract minus the
// pixels: this page has no DOM in this binary, so what is checked is that the one place
// deciding the button's state reads the scopes, that the sentence the ruling fixed is the one
// that explains a read-only link, and that the toolbar's line is the only place upload is
// mentioned to a hub that cannot upload.
func TestSiteUploadButtonIsEnabledByScopesOnly(t *testing.T) {
	page := readWebFile(t, "index.html")
	app := readAppJS(t)
	home := regionOf(t, page, `<main id="manage"`, "</main>")

	// (a) Markup: enabled, still hidden until the hub says the site door is open. The title is
	// the new one — the button no longer promises a later release, it says what the upload does.
	// The title wraps to its own line, so the block is the button through its caption.
	upload := buttonBlock(t, home, "mn-lib-upload")
	if strings.Contains(upload, "disabled") {
		t.Error(`#mn-lib-upload carries a disabled attribute: only the link's scopes decide it now`)
	}
	if !strings.Contains(upload, "hidden") {
		t.Error(`#mn-lib-upload is not hidden in markup, so it shows on a hub with no -site door`)
	}
	if !strings.Contains(upload, "Send a design from this hub") || !strings.Contains(upload, "nothing on the site is changed") {
		t.Error(`#mn-lib-upload's title is not the ruling's: the button must say the upload lands in the library and changes nothing`)
	}
	if strings.Contains(upload, "later release") {
		t.Error(`#mn-lib-upload still promises a later release while H4 ships the dialog`)
	}
	// The Reconnect door for a read-only link: beside the button, hidden until it is needed.
	again := buttonBlock(t, home, "mn-lib-reconnect")
	if !strings.Contains(again, "hidden") {
		t.Error(`#mn-lib-reconnect is not hidden in markup, so it stands on a toolbar whose link can write`)
	}
	if !strings.Contains(again, "approve the two scopes") {
		t.Error(`#mn-lib-reconnect's title does not say the reconnect is about the two scopes`)
	}

	// (b) The -site show/hide still lists the button: a hub built without the door never
	// reaches the state that enables it.
	lib := blockOf(t, app, "async function loadLibThemes()")
	if !strings.Contains(lib, `["#mn-site-btn", "#mn-lib-upload"]`) {
		t.Error("loadLibThemes no longer hides #mn-lib-upload for a hub with no -site door")
	}

	// (c) The one function that decides the button's state reads the scopes it was handed and
	// records the ruling it draws from them; the line-drawing function it calls is pinned below.
	draw := jsFuncBody(t, app, "function drawSiteLink(data)")
	for _, want := range []string{"designs:write", "siteWritable", "siteUploadLinkLine(", "Array.isArray(data.scopes)"} {
		if !strings.Contains(draw, want) {
			t.Errorf("drawSiteLink does not read %s: the button's state would be invented rather than answered", want)
		}
	}
	line := jsFuncBody(t, app, "function siteUploadLinkLine(readOnly)")
	if !strings.Contains(line, "Reconnect to allow uploads") {
		t.Error("the read-only link's sentence is not the ruling's, in the toolbar's own line")
	}
	for _, want := range []string{`#mn-lib-upload`, `#mn-lib-state`, `#mn-lib-reconnect`} {
		if !strings.Contains(line, want) {
			t.Errorf("the read-only draw does not reach %s: the refusal, its sentence and its way out belong together", want)
		}
	}
	// A writable link empties the line rather than decorating it, and the four bound link
	// sentences are nowhere near this function: the ruling's sentence is the only place upload
	// is mentioned to a hub that cannot upload.
	if !strings.Contains(line, `st.textContent = ""`) {
		t.Error("a writable link leaves the toolbar's line unemptied, so a stale refusal outlives the relink")
	}
	if strings.Contains(line, "Waiting for orb-studio.net") || strings.Contains(line, "Disconnected from orb-studio.net") ||
		strings.Contains(line, "Connected as @") || strings.Contains(line, "#mn-site-conn") {
		t.Error("the toolbar's upload line reaches into the connect row's four bound sentences")
	}
	// One named handler for both Reconnect doors: the connect block's and the toolbar's.
	if !strings.Contains(app, `$("#mn-lib-reconnect").onclick = siteLinkReconnectPress`) {
		t.Error("#mn-lib-reconnect is not wired to the named connect handler")
	}
	if !strings.Contains(jsFuncBody(t, app, "function siteLinkWire()"), "siteLinkReconnectPress") {
		t.Error("#mn-site-connect no longer presses the same named handler the toolbar's Reconnect does")
	}
}

// The upload dialog is a modal the way the flash panel is one — the four assertions
// jscheck_test.go makes of that panel, for this panel — because a dialog that floats beside the
// page rather than over it is a suggestion. The rule that decides it is the mask contract: the
// mask wraps, the panel is the dialog, and the panel's own CSS does not re-position itself.
func TestSiteUploadDialogIsModalHonest(t *testing.T) {
	page, app, css := readWebFile(t, "index.html"), readAppJS(t), readWebFile(t, "app.css")

	mask := strings.Index(page, `class="mask" id="up-mask"`)
	panel := strings.Index(page, `id="up-panel"`)
	if mask < 0 || panel < 0 || mask > panel {
		t.Error("#up-panel is not wrapped in #up-mask: the upload dialog must ride the page mask, not float beside it")
	}
	if !strings.Contains(page, `id="up-panel" role="dialog" aria-modal="true"`) {
		t.Error("#up-panel lost its dialog role: a modal a reader cannot see is not modal")
	}
	at := strings.Index(css, ".uppanel{")
	if at < 0 {
		t.Error("app.css has no .uppanel rule, so the panel has no layout of its own")
	} else if end := strings.Index(css[at:], "}"); end > 0 {
		if rule := css[at : at+end+1]; strings.Contains(rule, "position:fixed") {
			t.Error(".uppanel positions itself: the mask centers it, and a panel that re-positions itself escapes the scrim")
		}
	}
	for _, sig := range []string{"async function siteUploadOpen()", "function siteUploadClose()"} {
		body := jsFuncBody(t, app, sig)
		if !strings.Contains(body, "#up-mask") {
			t.Errorf("%s does not drive the mask", sig)
		}
		if strings.Contains(body, "#up-panel") {
			t.Errorf("%s drives the panel inside the mask; the mask is the thing that opens and closes", sig)
		}
	}
	// Every control the dialog names is inside the mask rather than loose in the page, so one
	// closed mask takes the whole dialog away.
	region := upDialogRegion(t, page)
	for _, id := range []string{"up-title", "up-app", "up-name", "up-vis", "up-clash", "up-clash-line",
		"up-replace", "up-new", "up-cancel", "up-replace-ask", "up-replace-line", "up-replace-yes",
		"up-replace-no", "up-newname", "up-state", "up-close", "up-go"} {
		if !strings.Contains(region, `id="`+id+`"`) && !strings.Contains(region, `name="`+id+`"`) {
			t.Errorf("#%s is not inside the upload dialog's mask", id)
		}
	}
	// Three radios, one word each, with private the answer that stands by default.
	for _, want := range []string{`value="private" checked`, `value="unlisted"`, `value="public"`} {
		if !strings.Contains(region, want) {
			t.Errorf("the dialog's visibility radios do not carry %s", want)
		}
	}
	if n := strings.Count(region, `name="up-vis"`); n != 3 {
		t.Errorf("the dialog carries %d up-vis inputs; the answer is one choice of three", n)
	}
	// The new-name field is the hub's own bound: 64 characters, hidden until it is asked for.
	field := blockOfLine(t, region, `id="up-newname"`)
	if !strings.Contains(field, `maxlength="64"`) || !strings.Contains(field, "hidden") {
		t.Error("#up-newname is not a hidden field bounded at 64 characters: designName's own bound belongs in the form")
	}
}

// Everything the site answers is foreign bytes: a design's name, a sentence, a URL. The upload
// path therefore builds its lines through textContent and href properties and never through
// markup, as the design rows and the connect fallback already do — a site answering
// "<img src=x onerror=alert(1)>" as a name must produce a label saying that and no request.
func TestSiteUploadSendsForeignBytesAsTextOnly(t *testing.T) {
	app := readAppJS(t)
	drawn := ""
	for _, sig := range []string{
		"function siteUploadAnswer(j)", "function siteUploadSay(line)", "function siteUploadSuccess(data)",
		"function siteUploadClash(j)", "function siteUploadReplaceAsk()", "function siteUploadVisCheck()",
		"function siteUploadLinkLine(readOnly)", "function siteUploadFillApps()", "function siteUploadFillNames()",
	} {
		drawn += jsFuncBody(t, app, sig)
	}
	for _, bad := range []string{"innerHTML", "insertAdjacentHTML", "outerHTML", "document.write"} {
		if strings.Contains(drawn, bad) {
			t.Errorf("the upload answer path uses %s: site bytes must never become markup", bad)
		}
	}
	for _, want := range []string{"textContent", ".href =", "createElement"} {
		if !strings.Contains(drawn, want) {
			t.Errorf("the upload answer path never uses %s: an answer has to reach the page some honest way", want)
		}
	}
	// The success anchor's label is the SITE's name, so a hostile name can only ever be a
	// label, and its href is assigned as a property rather than concatenated into an attribute.
	succ := jsFuncBody(t, app, "function siteUploadSuccess(data)")
	if !strings.Contains(succ, `"Open " + String((data && data.name) || "") + " on orb-studio.net"`) {
		t.Error("the success anchor's label is not built from the answer's name: the local spelling would name a design the site never stored")
	}
	for _, want := range []string{"a.href = url", `a.rel = "noopener noreferrer"`, `a.target = "_blank"`} {
		if !strings.Contains(succ, want) {
			t.Errorf("the success anchor does not set %s, of the three guards appendSiteFallback sets", want)
		}
	}
	if strings.Contains(succ, "#up-name") || strings.Contains(succ, "#up-newname") {
		t.Error("the success line reads the local picker: the site answered a name and the page shows that one")
	}
	// A refusal is the hub's sentence, verbatim, in textContent.
	say := jsFuncBody(t, app, "function siteUploadSay(line)") + jsFuncBody(t, app, "function siteUploadAnswer(j)")
	if !strings.Contains(say, "st.textContent = line") || !strings.Contains(say, "j.error") {
		t.Error("a refusal is not drawn as the hub's own sentence in textContent")
	}
	// In flight: the button is off and the line names the design; and the button comes back on
	// every ending, a stall included, so no answer leaves a dead press over an open dialog.
	send := jsFuncBody(t, app, "async function siteUploadSend(replaceId, replaceName)")
	if !strings.Contains(send, "go.disabled = true") || !strings.Contains(send, "go.disabled = false") {
		t.Error("the upload button is not both disabled in flight and put back on an answer")
	}
	if !strings.Contains(send, `"Uploading " + name + "\u2026"`) {
		t.Error("an upload in flight does not say which design it is sending")
	}
	if strings.Contains(jsFuncBody(t, app, "function siteUploadSay(line)"), "#up-mask") {
		t.Error("a refused upload closes its own dialog: the sentence is the answer, and the human corrects the choice")
	}
}

// A name_taken answer is a question with exactly three answers, and the hub's dialog keeps the
// site's own object rather than this hub's spelling of it: §4's replace_mismatch refuses a
// Replace whose name differs from the stored one even by case, so the id and the name the
// confirm sends must be the answer's, and the clash with no existing object — the race §3.2
// names — must draw the site's sentence alone, with no Replace button offered against nothing.
func TestSiteUploadClashOffersThreeAnswers(t *testing.T) {
	app, page := readAppJS(t), readWebFile(t, "index.html")
	clash := jsFuncBody(t, app, "function siteUploadClash(j)")
	for _, want := range []string{"j.nameTaken", "nameTaken = existing", `\u201c" + String(existing.name) + "\u201d`} {
		if !strings.Contains(clash, want) {
			t.Errorf("the clash does not hold the answer's own object the way %s requires", want)
		}
	}
	// The guard returns before the row is shown, so a name_taken answering bare never offers
	// an answer to Replace against.
	guard := strings.Index(clash, "if (!existing || !existing.id)")
	if guard < 0 || guard > strings.Index(clash, `#up-clash`) {
		t.Error("a clash with no existing object would still show the three answers")
	}
	// The three answers stand wired, each to one named handler.
	for _, w := range []string{`$("#up-replace").onclick = siteUploadReplaceAsk`, `$("#up-new").onclick = siteUploadNewDesign`, `$("#up-cancel").onclick = siteUploadCancel`} {
		if !strings.Contains(app, w) {
			t.Errorf("the clash row is missing its door: %s", w)
		}
	}
	// Replace presses with the answer's id and the answer's stored name, never the picker's.
	yes := jsFuncBody(t, app, "function siteUploadReplaceYes()")
	if !strings.Contains(yes, "siteUploadSend(existing.id, existing.name)") {
		t.Error("a confirmed Replace does not send the clash answer's own id and stored name")
	}
	// Cancel leaves the design on both sides untouched and the human where they stood: it puts
	// the row away and nothing more — no fetch, no close.
	cancel := jsFuncBody(t, app, "function siteUploadCancel()")
	if strings.Contains(cancel, "hubFetch") || strings.Contains(cancel, "#up-mask") {
		t.Error("the clash's Cancel sends bytes or closes the dialog; it is supposed to do neither")
	}
	// Upload-as-new prefills from the picker's current choice, so the edit starts where the
	// human was, and shows the field the send then reads.
	neu := jsFuncBody(t, app, "function siteUploadNewDesign()")
	for _, want := range []string{"nn.value = sel ? String(sel.value)", "nn.hidden = false"} {
		if !strings.Contains(neu, want) {
			t.Errorf("Upload-as-a-new-design does not open the name field from the picker: %s", want)
		}
	}
	// The field itself: the clash region pins where it lives; here, that it is the page's only
	// text input inside the dialog and carries the placeholder that says what it is for.
	region := upDialogRegion(t, page)
	if !strings.Contains(region, `placeholder="upload under this name"`) {
		t.Error("#up-newname has no placeholder: a bare field in a clash row is a guess")
	}
}

// H4 hub step 4: "Upload as a new design" is the same design going out under a second name, so
// the body has to carry two. The picker's entry is the only thing the hub can read a file from
// and the typed field is the only thing the site is asked to store; the dialog that put the typed
// name in the one `name` field answered itself with `no “Aurora 2” in the clock library on this
// hub`, which is the feature refusing to exist. The pin is the shape of the object the send path
// builds, since this page has no DOM in this binary.
func TestSiteUploadAsNewSendsBothNames(t *testing.T) {
	app := readAppJS(t)

	// The entry name is the picker's and only the picker's: reading the typed field here is
	// exactly how the hub ends up hunting for a draft the typing never wrote.
	entry := jsFuncBody(t, app, "function siteUploadEntryName()")
	if !strings.Contains(entry, `$("#up-name")`) {
		t.Error("siteUploadEntryName no longer reads the picker's own entry")
	}
	if strings.Contains(entry, "#up-newname") {
		t.Error("the entry's name reads the typed field: the hub would look for a file that does not exist")
	}

	// The site's name is the confirmed Replace's spelling, then the visible typed field, then
	// nothing — and "nothing" is a null the send can tell from a name, not an empty string that
	// would read back as an upload under the entry's own name.
	site := jsFuncBody(t, app, "function siteUploadSiteName(replaceName)")
	for _, want := range []string{"if (replaceName) return String(replaceName)", `$("#up-newname")`,
		"if (nn && !nn.hidden) return String(nn.value)", "return null"} {
		if !strings.Contains(site, want) {
			t.Errorf("the site's name is not the replace spelling, then the visible field, then nothing: %s", want)
		}
	}

	send := jsFuncBody(t, app, "async function siteUploadSend(replaceId, replaceName)")
	if !strings.Contains(send, "const entry = siteUploadEntryName()") ||
		!strings.Contains(send, "const siteName = siteUploadSiteName(replaceName)") {
		t.Error("the send path does not ask both name doors before it builds the body")
	}
	if !strings.Contains(send, "const body = { app: String(app.value), name: entry }") {
		t.Error("the upload body's name is no longer the picked entry, whatever the human typed")
	}
	if strings.Contains(send, "body.name") {
		t.Error("the body's name is rewritten after the entry went in: the typed name may only ever ride as siteName")
	}
	if !strings.Contains(send, "if (siteName !== null) body.siteName = siteName") {
		t.Error("a chosen second name is not sent as siteName: the hub would read the upload as a plain one")
	}
	// A typed-and-erased field is still a name the human gave: it rides as the empty string the
	// door refuses with designName's own sentence, rather than quietly uploading under the name
	// that just clashed.
	if strings.Contains(send, "if (siteName) body.siteName") {
		t.Error("an emptied name field is dropped instead of sent, so the upload would retry the clash")
	}
	// A plain press carries neither: the two fields §6 names and nothing else, so the site's own
	// default for the name is never second-guessed by a hub that has nothing to say.
	if n := strings.Count(jsFuncBody(t, app, "function siteUploadGo()"), "siteName"); n != 0 {
		t.Error("the plain Upload press knows about site names")
	}
	// The line the human watches while the bytes move names the design as they asked for it.
	if !strings.Contains(send, "const name = siteName === null ? entry : siteName") ||
		!strings.Contains(send, `"Uploading " + name + "\u2026"`) {
		t.Error("an upload in flight does not name the design the site is being asked for")
	}
	// A confirmed Replace still dials with the clash answer's id and stored name, and the stored
	// name is what the site hears.
	yes := jsFuncBody(t, app, "function siteUploadReplaceYes()")
	if !strings.Contains(yes, "siteUploadSend(existing.id, existing.name)") {
		t.Error("a confirmed Replace no longer sends the clash answer's own id and stored name")
	}
}

// A Replace changes something already on the site, so it is the one clash answer the dialog
// makes the human confirm before anything moves: the first press only draws the sentence about
// versions, restoration and kept visibility; the second press is the only door through which
// siteUploadSend ever sees a replace id.
func TestSiteUploadReplaceConfirmsBeforeItSends(t *testing.T) {
	app := readAppJS(t)
	ask := jsFuncBody(t, app, "function siteUploadReplaceAsk()")
	if strings.Contains(ask, "hubFetch") || strings.Contains(ask, "siteUploadSend(") {
		t.Error("Replace's first press sends bytes: the confirm must draw before anything moves")
	}
	for _, want := range []string{"adds a new version of", "can be restored on the site", "ask.hidden = false", "String(existing.visibility)"} {
		if !strings.Contains(ask, want) {
			t.Errorf("the Replace confirm does not say %s: the sentence is what the human confirms against", want)
		}
	}
	// The id rides only a confirmed press, and only ever one: no retry on the send path.
	send := jsFuncBody(t, app, "async function siteUploadSend(replaceId, replaceName)")
	if !strings.Contains(send, "if (replaceId) body.replaceId = String(replaceId)") {
		t.Error("a plain upload could carry a replace id: only a confirmed Replace may")
	}
	if n := strings.Count(send, "hubFetch("); n != 1 {
		t.Errorf("the upload path dials %d times; a retry could turn one confirmed Replace into two versions", n)
	}
	if strings.Contains(jsFuncBody(t, app, "function siteUploadGo()"), "replaceId") {
		t.Error("the plain Upload press knows about replace ids")
	}
	// No leaves the confirm without an answer: Decline puts the ask away and keeps the clash
	// standing, and nothing but the yes button dials.
	if strings.Contains(jsFuncBody(t, app, "function siteUploadReplaceNo()"), "hubFetch") {
		t.Error("Declining a Replace confirm sends anything")
	}
	dialers := 0
	for _, sig := range []string{"function siteUploadGo()", "function siteUploadReplaceYes()"} {
		if strings.Contains(jsFuncBody(t, app, sig), "siteUploadSend(") {
			dialers++
		}
	}
	if dialers != 2 {
		t.Error("the two presses that may dial an upload are no longer exactly Go and the confirmed Replace")
	}
}

// The success line is the site's answer, not the form's: the visibility word is the one the
// 201 carried — a Replace's answer says public whatever the radio said — and the link the line
// grows points at the site's url and names the site's spelling of the design. A shareRefused is
// the one answer that is both a success and a warning, and it says so in one line.
func TestSiteUploadSuccessNamesTheVisibility(t *testing.T) {
	app := readAppJS(t)
	succ := jsFuncBody(t, app, "function siteUploadSuccess(data)")
	if !strings.Contains(succ, "data.visibility") || strings.Contains(succ, "siteUploadVis()") {
		t.Error("the success line reads the radio instead of the answer: the site decides the word")
	}
	if !strings.Contains(succ, `"Uploaded to orb-studio.net as " + vis`) {
		t.Error("the success line is not the §7 sentence naming the visibility")
	}
	// A Replace against a public design must be able to say public: the word rides the answer,
	// so no branch of the drawing may hard-code private into the plain case.
	if strings.Contains(succ, `= "Uploaded to orb-studio.net as private"`) {
		t.Error("the plain success line hard-codes private: a Replace keeping public would be reported wrongly")
	}
	// shareRefused: the design landed, only its share failed, and the line carries the site's
	// own reason after the fact.
	if !strings.Contains(succ, `"Uploaded to orb-studio.net as private: "`) || !strings.Contains(succ, "shareRefused") {
		t.Error("shareRefused is not drawn as upload-plus-site-sentence in one line")
	}
	// The link rides only an answered url, and the dialog stays open on success: closing it
	// would take the line the human has not read yet off the page.
	if !strings.Contains(succ, "if (!st || !url) return") {
		t.Error("the success anchor is grown without the url guard: a 201 with no url must draw the line alone")
	}
	if strings.Contains(succ, "#up-mask") {
		t.Error("success closes the dialog: the line and its link are the point of the answer")
	}
}

// Unlisted and public need a handle, and the handle is a fact about the account, not about this
// form: the check runs before the door is dialed — the hub would refuse it anyway, and the
// person would wait for a round trip to be told what was knowable locally — and what it draws
// points at the site's own profile page, assembled from the site base the link answered with.
func TestSiteUploadNoHandleIsLocal(t *testing.T) {
	app := readAppJS(t)
	check := jsFuncBody(t, app, "function siteUploadVisCheck()")
	for _, want := range []string{"siteLinkHandle", `siteLinkSite + "/me"`, "need a handle"} {
		if !strings.Contains(check, want) {
			t.Errorf("the no-handle check is missing %s", want)
		}
	}
	if strings.Contains(check, "hubFetch") {
		t.Error("the handle check dials the hub: the handle was answered by the link draw already")
	}
	// The check runs before the fetch inside the send path, and private passes straight through
	// it so the default answer costs nothing.
	send := jsFuncBody(t, app, "async function siteUploadSend(replaceId, replaceName)")
	block := strings.Index(send, "if (siteUploadVisCheck()) return")
	if block < 0 || block > strings.Index(send, `hubFetch("/api/site/upload"`) {
		t.Error("the send path dials the door before checking the handle")
	}
	if !strings.Contains(check, `if (v !== "unlisted" && v !== "public") return false`) {
		t.Error("the check does not pass private through untouched: the default answer must never be blocked")
	}
}

// Opening the dialog reads the hub's shelf once — not on every app change, not on a second open
// while the first read is still up — and each open arrives clean of the last one's clash,
// sentence, typed name and answer. The failure path leaves the dialog standing open with the
// hub's reason and the press dead, because an empty shelf and a shelf that could not be read
// are different facts and the human must be able to tell which one they are looking at.
func TestSiteUploadReadsThePicker(t *testing.T) {
	app := readAppJS(t)
	open := jsFuncBody(t, app, "async function siteUploadOpen()")
	if n := strings.Count(open, `hubFetch("/api/site/local-designs"`); n != 1 {
		t.Errorf("the dialog reads the shelf %d times on open; one press is one read", n)
	}
	if n := strings.Count(app, `hubFetch("/api/site/local-designs"`); n != 1 {
		t.Errorf("the shelf is read from %d places; the picker has one source", n)
	}
	if !strings.Contains(open, "if (!mask.hidden) return") {
		t.Error("open re-reads over an open dialog: a double press would replace the state of a read in flight")
	}
	// Clean on every open: clash away, field away and emptied, line emptied, press live again,
	// and the answer back at the default.
	for _, want := range []string{"siteUploadClashAway()", "nn.hidden = true", `nn.value = ""`,
		`st.textContent = ""`, "go.disabled = false", `siteUploadVisSet("private")`} {
		if !strings.Contains(open, want) {
			t.Errorf("open does not clear the previous visit through %s", want)
		}
	}
	// Empty shelf: named for what it is, and the press is off, not left to be refused remotely.
	empty := strings.Index(open, "This hub has no designs to upload.")
	if empty < 0 || !strings.Contains(open[empty:], "go.disabled = true") {
		t.Error("an empty shelf still offers an upload press")
	}
	// Unreadable shelf: the hub's reason, the press off, and the dialog standing open.
	if !strings.Contains(open, "the library could not be read: ") {
		t.Error("a failed shelf read is not drawn with the hub's reason")
	}
	catch := open[strings.Index(open, "catch (e)"):]
	if !strings.Contains(catch, "go.disabled = true") || strings.Contains(catch, "mask.hidden = true") {
		t.Error("a failed shelf read closes the dialog or leaves the press live")
	}
	// The app select drives only the name select, and neither picker change dials again: the
	// open read is the shelf's only source.
	if strings.Contains(jsFuncBody(t, app, "function siteUploadFillNames()"), "hubFetch") ||
		strings.Contains(jsFuncBody(t, app, "function siteUploadFillApps()"), "hubFetch") {
		t.Error("the picker dials the hub again on a change; the open read is its only source")
	}
	if !strings.Contains(app, `$("#up-app").onchange = siteUploadFillNames`) {
		t.Error("the app select no longer drives the name select")
	}
}

// S2-3: an app's editor is a document on its own origin (editororigin.go), so the hub page
// asks where it lives before it frames anything, and the bridge trusts the address it was
// given rather than its own. These pins are the shape of that boundary: the ask, the two
// doors that go through it, the word the person gets when the answer never comes, and the
// one origin comparison the bridge is allowed to make.
func TestEditorFrameCrossesItsOwnOrigin(t *testing.T) {
	app := readAppJS(t)
	// The hub's answer is the only source of an editor's address and token, and the page
	// asks for it on every open: a token belongs to one launch, so a cache here is a
	// credential outliving the hub that minted it.
	srcDoor := blockOf(t, app, "async function editorFrameSrc")
	for _, want := range []string{`hubFetch("/api/editor/origin?app="`, "data.origin", "et="} {
		if !strings.Contains(srcDoor, want) {
			t.Errorf("editorFrameSrc has no %s: the frame's URL is not built off the hub's answer", want)
		}
	}
	if strings.Contains(srcDoor, "editorOriginCache") {
		t.Error("editorFrameSrc caches an editor token: a token is per hub launch")
	}
	// Both doors reach their frame src through it, so neither can assemble an origin or a
	// token by hand, and neither frames anything before the hub has answered.
	for _, marker := range []string{"function openThemeEditor", "function openLibraryEditor"} {
		door := blockOf(t, app, marker)
		if !strings.Contains(door, "editorFrameSrc(") {
			t.Errorf("%s sets a frame src without editorFrameSrc, so it frames an address the hub never named", marker)
		}
		if !strings.Contains(door, "themeEditorOrigin = ") {
			t.Errorf("%s never records the origin it opened, so the bridge has nothing to check an answer against", marker)
		}
	}
	// The bridge answers at the origin this page opened for this app — never at its own,
	// which since S2 is the origin the editor is NOT on.
	bridge := blockOf(t, app, "async function themeBridge(ev)")
	if !strings.Contains(bridge, "ev.origin !== themeEditorOrigin") {
		t.Error("themeBridge does not compare the message's origin with themeEditorOrigin")
	}
	if strings.Contains(bridge, "window.location.origin") {
		t.Error("themeBridge still trusts its own origin, which is no longer the editor's (S2)")
	}
	// A frame across the boundary is untrusted content, so the act that writes a board is
	// asked of the person before it is started.
	at := strings.Index(bridge, `m.type === "theme.update"`)
	if at < 0 {
		t.Fatal("the bridge no longer answers theme.update")
	}
	askTo := strings.Index(bridge[at:], "streamInstall")
	if askTo < 0 {
		t.Fatal("theme.update no longer installs anything: the branch has nothing left to ask before")
	}
	ask := bridge[at : at+askTo]
	if !strings.Contains(ask, "askConfirm(") {
		t.Error("theme.update reaches streamInstall without asking the person first")
	}
	if !strings.Contains(ask, `"The editor asked for it.`) || !strings.Contains(ask, "m.app") {
		t.Error("the update ask does not name the app, the orb and who asked")
	}
	if !strings.Contains(ask, `"update not started"`) {
		t.Error("a refused update ask leaves the pane saying nothing")
	}
	// The veil's release survives the boundary: a cross-origin frame's contentDocument is
	// null, and null is the answer that says an editor document arrived.
	veil := blockOf(t, app, "function edVeil()")
	if !strings.Contains(veil, "contentDocument") {
		t.Error("edVeil no longer looks at the document that loaded")
	}
	if strings.Contains(veil, "if (!doc || !doc.body") {
		t.Error("edVeil still treats a cross-origin frame (contentDocument null) as a stray load")
	}
	if !strings.Contains(veil, "if (doc && (!doc.body") {
		t.Error("edVeil no longer ignores the about:blank stray by its content")
	}
	// Closing untrusts the origin and outranks the open still on its way.
	closer := blockOf(t, app, "function closeThemeEditor()")
	if !strings.Contains(closer, `themeEditorOrigin = ""`) {
		t.Error("closeThemeEditor leaves the closed frame's origin trusted")
	}
	if !strings.Contains(closer, "editorOpenGen++") {
		t.Error("closeThemeEditor does not outrank an open whose answer is still on its way")
	}
	// An open that never got an address says so in the pane rather than spinning forever,
	// and an import that failed that way frees its own door.
	hubDoor := blockOf(t, app, "function openLibraryEditor")
	if !strings.Contains(hubDoor, "siteImportClosed()") {
		t.Error("an import whose editor never opened leaves the door shut and the button disabled")
	}
	refused := blockOf(t, app, "function editorOpenRefused(")
	if !strings.Contains(refused, `"The editor could not be opened: "`) || !strings.Contains(refused, `pane.classList.remove("loading")`) {
		t.Error("a failed open leaves the veil standing or says nothing about why")
	}
}

// regionOf returns the slice of a document from the first occurrence of open through the
// first close tag after it, for the two questions a moved element raises: is this id
// inside that container, and is it not inside the one it left. cardMarkup answers them for
// an <article>; the home view is a <main> and the orb face is a <section>.
func regionOf(t *testing.T, src, open, close string) string {
	t.Helper()
	i := strings.Index(src, open)
	if i < 0 {
		t.Fatalf("the page has no %q — the container this pin asks about is gone", open)
	}
	j := strings.Index(src[i:], close)
	if j < 0 {
		t.Fatalf("%q never closes", open)
	}
	return src[i : i+j+len(close)]
}

// The one Updates list (orb-os-net design §7.6, ruling 26) is a home-view section, and it
// is read on the way into that view rather than cached: a keep pressed on one row changes
// what both this section and the Theme library beside it draw.
func TestUpdatesListOnHome(t *testing.T) {
	page := readWebFile(t, "index.html")
	app := readAppJS(t)
	home := regionOf(t, page, `<main id="manage"`, "</main>")
	// It sits after the Theme library and inside the home view, which is where a list whose
	// release row needs no orb belongs.
	i, j := strings.Index(home, `id="mn-libthemes"`), strings.Index(home, `id="mn-updates"`)
	if i < 0 || j < 0 {
		t.Fatal(`the home view has no #mn-libthemes or no #mn-updates to order`)
	}
	if j < i {
		t.Error("#mn-updates is before #mn-libthemes: the shelf the updates come from is read first")
	}
	section := regionOf(t, home, `<section id="mn-updates"`, "</section>")
	for _, id := range []string{"mn-updates-count", "mn-updates-list", "mn-updates-state"} {
		if !strings.Contains(section, `id="`+id+`"`) {
			t.Errorf("#%s is not inside #mn-updates", id)
		}
	}
	if !strings.Contains(section, `class="count"`) {
		t.Error("the count is not in the heading's span.count, so the header carries no number")
	}
	if !strings.Contains(section, "<h3>Updates") {
		t.Error("#mn-updates has no Updates heading of its own")
	}
	// The read, and the two refusals beside it. Every one of them goes through hubFetch,
	// because a keep rewrites the state file and a skip rewrites what the page shows.
	read := blockOf(t, app, "async function loadUpdates()")
	for _, want := range []string{`hubFetch("/api/updates")`, "Nothing to update.", "#mn-updates-list", "#mn-updates-state", "the update list could not be read: "} {
		if !strings.Contains(read, want) {
			t.Errorf("loadUpdates does not contain %q", want)
		}
	}
	posted := blockOf(t, app, "async function skipUpdate(") + blockOf(t, app, "async function keepUpdate(") + blockOf(t, app, "async function postUpdate(")
	for _, want := range []string{`"/api/updates/skip"`, `"/api/updates/keep"`} {
		if !strings.Contains(posted, want) {
			t.Errorf("the refusals never post to %s", want)
		}
	}
	if strings.Contains(posted, "innerHTML") {
		t.Error("the update rows are built by interpolating markup")
	}
	// The view that shows the section re-reads it, beside the shelf it sits under.
	show := blockOf(t, app, "function show(view)")
	if !strings.Contains(show, "loadLibThemes()") || !strings.Contains(show, "loadUpdates()") {
		t.Error("show's manage branch does not read both the shelf and the update list")
	}
	// g3-3 lights the button g3-2 pinned disabled: the same kind and key the row was labelled
	// with, now pressed against the apply door. TestUpdateButtonIsLive is the pin.
	actions := blockOf(t, app, "function updateRowActions(")
	if !strings.Contains(actions, `c === "update"`) {
		t.Error("the update choice draws no button, so the row hides what it is offering")
	}
	if strings.Contains(actions, "disabled = true") {
		t.Error("the Update button is disabled again: an apply door exists, and a dead button on it lies")
	}
	if !strings.Contains(actions, `dataset.kind`) || !strings.Contains(actions, `dataset.key`) {
		t.Error("the Update button names no kind or key for g3-3 to wire")
	}
	// Keep my version is stated in the button's own title rather than in a dialog, and it
	// says what it costs: the theme stays, the tracking stops, for good.
	keep := blockOfLine(t, actions, "Keep this copy exactly as it is")
	if !strings.Contains(keep, "title") || !strings.Contains(keep, "for good") {
		t.Errorf("Keep my version is not confirmed by its own title: %s", keep)
	}
	// §7.4's sentence is the page's, not a bare tag: a retired design is explained.
	line := blockOf(t, app, "function updateRowLine(")
	if !strings.Contains(line, "is no longer shared on orb-studio.net; the theme stays, and Orb Manager will stop checking it.") {
		t.Error("the gone row does not say §7.4's sentence")
	}
	// A row with no choices at all draws no buttons, and the empty list says so plainly.
	if !strings.Contains(read, `className = "hint"`) {
		t.Error("the empty list is not drawn as a hint row")
	}
}

// TestUpdatesNotYetRowIsInformation is fu2-6's page half. A site that has no resolve door
// to answer with sends the hub a note and no choices, and the row it draws must be plain
// information: the muted note path an unchecked row already uses, no warning colour, and
// nothing that reads as the theme having been retired — the "no longer shared" sentence and
// its retiring OK stay behind the gone flag alone.
func TestUpdatesNotYetRowIsInformation(t *testing.T) {
	app := readAppJS(t)
	// The hub's sentence is drawn on its own line, in the list's plain note class.
	note := blockOf(t, app, "if (it.note)")
	if !strings.Contains(note, `className = "upnote"`) || !strings.Contains(note, "it.note") {
		t.Errorf("a row carrying a note no longer draws it as a note: %s", note)
	}
	for _, bad := range []string{"warn", "gone"} {
		if strings.Contains(note, bad) {
			t.Errorf("the note path mentions %q, so a site that cannot answer yet is drawn as a warning: %s", bad, note)
		}
	}
	// §7.4's retirement sentence and its OK are the gone row's, and the page's only copy
	// of each: a row the hub did not flag gone cannot reach either of them.
	if n := strings.Count(app, "will stop checking it"); n != 1 {
		t.Errorf("the stop-checking sentence appears %d times, want the gone row's one copy", n)
	}
	line := blockOf(t, app, "function updateRowLine(")
	if i := strings.Index(line, "will stop checking it"); i >= 0 {
		head := line[:i]
		if j := strings.LastIndex(head, "it.gone === true"); j < 0 {
			t.Error("the stop-checking sentence is no longer under the gone flag alone")
		}
	} else {
		t.Error("the gone row does not say §7.4's sentence any more")
	}
	acts := blockOf(t, app, "function updateRowActions(")
	if !strings.Contains(acts, `if (it.gone === true)`) {
		t.Error("the OK that retires an origin is no longer drawn only for a gone row")
	}
	// And the class itself is the list's muted ink: an informational row is not an amber one.
	css := readWebFile(t, "app.css")
	rule := blockOfLine(t, css, "#mn-updates-list .upnote")
	if !strings.Contains(rule, "var(--mut)") || strings.Contains(rule, "var(--warn)") {
		t.Errorf("the update note rule is %s, want the muted colour and no warning colour", rule)
	}
}

// TestUpdateButtonIsLive is g3-3's half of an Updates row. g3-2 pinned the Update button
// disabled because no apply door existed; the door exists now, so the pin is inverted here
// rather than left standing: a dead button over a live endpoint is a list that lies about
// what the hub can do. What the row must still never do is interpolate a shared name into
// markup, which the pin in TestUpdatesListOnHome keeps covering.
func TestUpdateButtonIsLive(t *testing.T) {
	app := readAppJS(t)
	goSrc, err := os.ReadFile("updates.go")
	if err != nil {
		t.Fatalf("updates.go could not be read: %v", err)
	}
	hub := string(goSrc)

	actions := blockOf(t, app, "function updateRowActions(")
	if !strings.Contains(actions, `c === "update"`) {
		t.Error("the update choice draws no button")
	}
	if strings.Contains(actions, "disabled = true") {
		t.Error("the Update button is disabled where it is drawn, so the row is dead before it is pressed")
	}
	if !strings.Contains(actions, "applyUpdate(it, u") {
		t.Error("the Update button has no press behind it")
	}
	if !strings.Contains(actions, "renames to") {
		t.Error("a renaming update is offered without saying the theme's name changes")
	}

	// The press itself: the apply door, posted, with the answer's three shapes all handled —
	// an outcome, a bake held for the editor, and a refusal that hands the button back.
	press := blockOf(t, app, "async function applyUpdate(")
	for _, want := range []string{`hubFetch("/api/updates/apply"`, `method: "POST"`, "body.baked", "data.needBake",
		"applyStart(it, data)", "updateApplied(data, state)", "u.disabled = true", "u.disabled = false"} {
		if !strings.Contains(press, want) {
			t.Errorf("the Update press does not contain %q", want)
		}
	}
	if strings.Contains(press, "innerHTML") {
		t.Error("the apply answer is painted as markup, and a shared name is bytes off a site")
	}

	// A hub whose baker is a browser answers with a held design. The hand-off is the editor
	// door the import already uses — including the import's own two refusals — and the resume
	// is the frame's imported word pressing the same door with the name the bake kept.
	start := blockOf(t, app, "function applyStart(")
	for _, want := range []string{"openLibraryEditor(data.app, data.ticket)", "has_editor", "applyRefused("} {
		if !strings.Contains(start, want) {
			t.Errorf("the bake hand-off does not contain %q", want)
		}
	}
	resume := blockOf(t, app, "function applyLanded(")
	if !strings.Contains(resume, "applyUpdate(") || !strings.Contains(resume, "p.key") {
		t.Error("a kept bake does not re-press the apply door for the design it was held under")
	}
	bridge := blockOf(t, app, `if (m.type === "theme.imported")`)
	if !strings.Contains(bridge, "applyLanded(kept)") {
		t.Error("the editor's imported word never reaches an Update press waiting on it")
	}
	closed := blockOf(t, app, "function closeThemeEditor()")
	if !strings.Contains(closed, "applyClosed()") {
		t.Error("an editor closed mid-update leaves the press standing, so the next bake finishes an update nobody asked for")
	}

	// The two sides of the door agree on its shape, which is the failure this suite exists for.
	for _, want := range []string{`json:"oldName"`, `json:"newName"`, `json:"renamed"`, `json:"installedOn"`,
		`json:"needBake`, `json:"ticket`, `json:"app`, `json:"note`, `json:"kind"`, `json:"key"`, `json:"baked"`} {
		if !strings.Contains(hub, want) {
			t.Errorf("POST /api/updates/apply does not carry %s", want)
		}
	}
	for _, want := range []string{"data.oldName", "data.newName", "data.renamed", "data.installedOn", "data.note", "kind: it.kind"} {
		if !strings.Contains(app, want) {
			t.Errorf("app.js never reads %s off the apply answer", want)
		}
	}
}

// TestSafariIsWarnedAboutEditors: S2 puts editors on <app>.localhost, which Safari doesn't
// open; the page says so once, up front (ruling 33), and only to Safari.
func TestSafariIsWarnedAboutEditors(t *testing.T) {
	app := readAppJS(t)
	for _, want := range []string{"function isSafariBrowser()", "Theme editors don't open in Safari", `Chrome|Chromium|CriOS|Edg|OPR|Firefox|FxiOS`} {
		if !strings.Contains(app, want) {
			t.Errorf("app.js never contains %q, so a Safari user is not told editors won't open", want)
		}
	}
}

// §64.2 (ring-3): a `color` setting is a C9 int on the wire and a colour on the face. The
// App settings page must therefore offer a picker (any 0xRRGGBB, the hub is not
// palette-restricted), print the stored int as #rrggbb, name it when it is one of the
// dial's twelve palette colours and say "custom" when it is not, and offer the app's own
// named specials beside the picker. There is no JavaScript engine here, so this is the
// same text gate the rest of this suite uses for a face: the branch, its save path, and
// the palette copied name-for-name from orb_setui.c — which host_setui_test.py mirrors.
func TestAppSettingsColourPickerIsWiredInTheFace(t *testing.T) {
	// The App settings face is the orb's own page now (owner, 2026-11-21; plan §67.11): its
	// colour row is held there, and the hub keeps no copy of it.
	b, err := os.ReadFile(filepath.Join("..", "..", "main", "net", "settings.html"))
	if err != nil {
		t.Fatal(err)
	}
	page := string(b)
	for _, want := range []string{
		`s.type === "color"`,
		`pick.type = "color"`,
		`pick.value = "#" + pad6(now < 0 ? 0 : now)`,
		`write(-(i + 1)).then(mark)`,
		`(s.specials || []).slice(0, 4)`,
		`["Ruby", 0xd62828]`,
		`["Pearl", 0xededf3]`,
		`"custom"`,
	} {
		if !strings.Contains(page, want) {
			t.Errorf(`the orb's page lost %q: its App settings no longer draw a colour row`, want)
		}
	}
	if n := strings.Count(page, `", 0x`); n != 12 {
		t.Errorf("the orb's page copies %d palette colours and the dial steps 12 (ring-design §9.1)", n)
	}
	if tabs := readWebFile(t, "tabs.js"); strings.Contains(tabs, `s.type === "color"`) {
		t.Error("tabs.js draws app settings again; they are the orb's page's (plan §67.11)")
	}
}

// TestOrbOnlySubBlockIsWiredIntoTheTray: §7.3's enumeration lives INSIDE the From orb-studio.net
// block, on the block's own refresh, and its rows are names that came off an orb's card — so the
// row is built with DOM APIs, the gone entry carries no button, and the press that adopts goes
// through the apply door's own half-finished-bake path with the card's name as the key the settle
// must come back with. The hub side is pinned too: the two-sided shape is what this suite exists
// for, and a renamed door is invisible until the button is pressed.
func TestOrbOnlySubBlockIsWiredIntoTheTray(t *testing.T) {
	app := readAppJS(t)
	build := blockOf(t, app, "function siteInboxSection()")
	for _, want := range []string{`"mn-orbonly"`, `"mn-orbonly-list"`, "Themes on orbs only"} {
		if !strings.Contains(build, want) {
			t.Errorf("the From orb-studio.net block never builds %s; §7.3's sub-list is not inside it", want)
		}
	}
	// The refresh is the tray's, not a loop of its own: the enumeration dials orbs and the site,
	// so it runs exactly where loadSiteInbox already runs.
	tray := blockOf(t, app, "async function loadSiteInbox()")
	if !strings.Contains(tray, "loadOrbOnlyThemes()") {
		t.Error("loadSiteInbox never refreshes the orb-only sub-list, so the block is built and never read")
	}
	read := blockOf(t, app, "async function loadOrbOnlyThemes()")
	if !strings.Contains(read, `"/api/site/orb-themes"`) {
		t.Error("the orb-only sub-list never reads /api/site/orb-themes")
	}
	if !strings.Contains(read, "Nothing untracked.") {
		t.Error("an empty enumeration does not say \"Nothing untracked.\"")
	}
	row := blockOf(t, app, "function orbOnlyRow(")
	for _, bad := range []string{"innerHTML", "insertAdjacentHTML", "${", "outerHTML"} {
		if strings.Contains(row, bad) {
			t.Errorf("the orb-only row uses %s; card names are device-supplied bytes and must go through textContent", bad)
		}
	}
	if !strings.Contains(row, "createElement") || !strings.Contains(row, "textContent") {
		t.Error("the orb-only row must build with createElement/textContent")
	}
	if !strings.Contains(row, " is gone from the site.") {
		t.Error("a gone entry does not print §8's \"<name> is gone from the site.\"")
	}
	if !strings.Contains(row, "Track this theme") {
		t.Error("the orb-only row offers no Track this theme press")
	}
	// A gone entry is news, not an offer: the sentence is written before any button is built.
	if strings.Index(row, " is gone from the site.") > strings.Index(row, "Track this theme") {
		t.Error("the gone entry is drawn after the button, so a retired name is still offered as an adoption")
	}
	press := blockOf(t, app, "async function orbOnlyAdopt(")
	for _, want := range []string{`"/api/site/orb-themes/adopt"`, "applyStart(", "needBake", "updateApplied("} {
		if !strings.Contains(press, want) {
			t.Errorf("the Track this theme press does not carry %s; an adoption is not rendered the way an update row's apply result is", want)
		}
	}
	// The two sides agree on the door, which is the failure this suite exists for.
	hub, err := os.ReadFile("orbonly.go")
	if err != nil {
		t.Fatalf("read orbonly.go: %v", err)
	}
	for _, want := range []string{`"/api/site/orb-themes"`, `"/api/site/orb-themes/adopt"`} {
		if !strings.Contains(string(hub), want) {
			t.Errorf("the hub registers no %s door, so app.js presses a route that is not there", want)
		}
	}
}
