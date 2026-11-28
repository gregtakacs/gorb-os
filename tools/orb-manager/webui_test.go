package main

import (
	"os"
	"regexp"
	"strings"
	"testing"
)

// The page script and the shipped markup are one program with two files, and
// nothing compiled them together: an id renamed in one and not the other fails
// at click time, in the dialog, with the hub nowhere near the error. The join
// dialog's boot lock learned this the hard way — a missing #wj-lock makes
// joinLock() throw, and the dialog then opens locked open forever.

func TestPageScriptIdsAllExistInTheMarkup(t *testing.T) {
	js, err := readPage("web/app.js")
	if err != nil {
		t.Fatalf("app.js: %v", err)
	}
	html, err := readPage("web/index.html")
	if err != nil {
		t.Fatalf("index.html: %v", err)
	}
	page := string(html)
	seen := map[string]bool{}
	for _, m := range regexp.MustCompile(`\$\("#([a-z0-9-]+)"\)`).FindAllStringSubmatch(string(js), -1) {
		id := m[1]
		if seen[id] {
			continue
		}
		seen[id] = true
		if !strings.Contains(page, `id="`+id+`"`) {
			t.Errorf(`app.js drives $("#%s") but index.html has no id="%s"`, id, id)
		}
	}
	if len(seen) < 40 {
		t.Errorf("only %d ids scraped — the pattern stopped matching the file", len(seen))
	}
}

// The join dialog's boot phase is a lock with three parts: the spinner block,
// the form it replaces, and the exits (Cancel, backdrop, Escape) that must
// stay live through both. Pin the ones a partial rewrite once left unhooked.
func TestJoinDialogBootPhaseIsWired(t *testing.T) {
	js, err := readPage("web/app.js")
	if err != nil {
		t.Fatalf("app.js: %v", err)
	}
	src := string(js)
	for _, want := range []string{
		`function joinLock(`,
		`$("#wj-lock")`,
		`$("#sp-rescan").onclick`,
		`command: "scan"`,
		`async function serialRescan(`,
		`#sp-pass-show`,
		`#j-pass-show`,
		// The join asks where the orb is, and the hub sets that home on the LAN before
		// the seed; Connect refuses without one (owner ruling 2026-11-01: the location
		// drives the zone).
		`async function setJoinHome(`,
		`"/api/v1/home"`,
		`setJoinHome(ip).then(`,
		`if (!joinHome) {`,
	} {
		if !strings.Contains(src, want) {
			t.Errorf("app.js lost %q — the boot-locked join form depends on it", want)
		}
	}
	// No zone picker, no zone on the wire: the zone comes from the home.
	page, err := readPage("web/index.html")
	if err != nil {
		t.Fatalf("index.html: %v", err)
	}
	for _, gone := range []string{`/api/tz`, `sp-tz`, `pass: $("#sp-pass").value, tz`} {
		if strings.Contains(src, gone) || strings.Contains(string(page), gone) {
			t.Errorf("the join form carries %q again; the zone follows the home location", gone)
		}
	}
}

// The forget dialog is one mask with three bodies, and the body it shows is chosen from
// the row's CURRENT frame — that is what keeps an open dialog honest when the board it
// names leaves the bench. Pin the three bodies, the repaint hook, and the two things that
// must stay gone: the browser popup, and the frozen port a stale dialog once flashed on.
func TestForgetDialogFollowsTheRowItCameFrom(t *testing.T) {
	js, err := readPage("web/app.js")
	if err != nil {
		t.Fatalf("app.js: %v", err)
	}
	src := string(js)
	page, err := readPage("web/index.html")
	if err != nil {
		t.Fatalf("index.html: %v", err)
	}
	markup := string(page)
	for _, id := range []string{"fj-mask", "fj-title", "fj-who", "fj-cable", "fj-gone", "fj-gone-what",
		"fj-wait", "fj-note", "fj-log", "fj-cancel", "fj-lonely", "fj-reset", "fj-forget"} {
		if !strings.Contains(markup, `id="`+id+`"`) {
			t.Errorf("index.html lost the forget dialog's #%s", id)
		}
	}
	for _, want := range []string{
		`function forgetMode(`,                              // the one place the body is chosen
		`function paintForgetDialog(`,                       // the one place the body is written
		`if (fjRow === li && !fjBusy) paintForgetDialog();`, // an open dialog follows its row
		`if (entry[1] === fjRow) closeForgetDialog();`,      // a row that leaves closes the dialog
		`$("#fj-mask").hidden = false;`,
	} {
		if !strings.Contains(src, want) {
			t.Errorf("app.js lost %q — the forget dialog is no longer driven by the row it opened on", want)
		}
	}
	// The two ways this dialog used to lie about a board that is no longer plugged in.
	// The port it names may only come from livePort, so a frame that carries no lead can
	// never leave an old one on screen; and the cable endings may only be sent to the port
	// the hub reports at press time, which the frozen dataset.port made impossible.
	if strings.Contains(src, "_livePort || (li._port") || strings.Contains(src, "dataset.port") {
		t.Error("the forget dialog can name a port the hub no longer sees")
	}
	// Forget is the hub's verdict and the page's dialog. Across the whole forget section —
	// the dialog, its three bodies and the row's press — no native popup may appear. The
	// theme card keeps its own confirm for a file on an SD card, which is a different
	// question with no hub verdict behind it, so the pin is scoped to this section.
	start := strings.Index(src, "// ---- the forget dialog")
	finish := strings.Index(src, "// ---- post-flash onboarding")
	if start < 0 || finish < 0 || finish <= start {
		t.Fatal("the forget dialog section cannot be located — its marker moved")
	}
	if section := src[start:finish]; strings.Contains(section, "confirm(") {
		t.Error("the forget section raises a browser popup; the dialog is the only ask it has")
	}
}

// The hub asks a board on a lead the free question, and the page is the half that has to
// say the result honestly in both directions: an answer is a card, and a silence is a
// named silence rather than the old "none on a cable" that sent an operator to check a
// wire that was fine.
func TestTheFleetHeaderSaysWhatHappenedOnTheCable(t *testing.T) {
	src := readAppJS(t)
	for _, want := range []string{
		// The count of rows the hub could not prove, taken before the filter drops them.
		`const unproven = raw.filter((o) => isBlankRow(o) && o && o.onCable).length;`,
		`silent when asked`, // a lead with a silent chip on it
		`"no orb seen: none announced, and none on a cable"`, // and a bench with no lead at all
	} {
		if !strings.Contains(src, want) {
			t.Errorf("app.js lost %q — the empty fleet list can lie about the cable again", want)
		}
	}
	// The two sentences must stay in the order that chooses them: the silent-board line is
	// picked on `unproven`, ahead of the no-cable-at-all fallback.
	if strings.Index(src, "? unproven +") > strings.Index(src, `"no orb seen: none announced`) {
		t.Error("the silent-cable sentence is no longer chosen before the no-cable fallback")
	}
	// The promise the card makes in prose has to match the code above it.
	page, err := readPage("web/index.html")
	if err != nil {
		t.Fatalf("index.html: %v", err)
	}
	if !strings.Contains(string(page), "asked what it is the moment the") {
		t.Error("index.html no longer tells the operator the hub asks a board on a lead")
	}
}

// The lonely door says goodbye once, in the dialog's own log, and never again on the
// card. The sentence removed here (bench, 2026-10-15: "it is stupid and doesn't mean
// anything") narrated a screen the hub cannot see, and the same words existed to say it:
// the row left the list, and the lead went blank on the picker. Pin the endings clear the
// note rather than leaving last action's sentence on screen.
func TestALonelyEndingLeavesNoStoryOnTheFleetCard(t *testing.T) {
	src := readAppJS(t)
	for _, gone := range []string{"that board is lonely now", "wiped its own settings, and waits",
		"New Orb takes it back"} {
		if strings.Contains(src, gone) {
			t.Errorf("app.js is telling the lonely story on the card again: %q", gone)
		}
	}
	tabs := readTabsJS(t)
	for _, marker := range []string{`$("#rt-go").onclick`, `$("#fj-lonely").onclick`} {
		src := src
		if marker == `$("#rt-go").onclick` {
			src = tabs // the reset press is bound in tabs.js
		}
		i := strings.Index(src, marker)
		if i < 0 {
			t.Fatalf("the web UI has no %s — the lonely door's press handler was renamed", marker)
		}
		// The handler, not the handler and everything after it: these are assigned
		// arrow functions ending in "};" rather than a block-closing "}", so the
		// block helper other pins use would carry the segment into the next door.
		body := src[i:]
		if j := strings.Index(body[1:], "\n$(\""); j >= 0 {
			body = body[:j+1]
		}
		if !strings.Contains(body, `$("#mn-find-note").textContent = "";`) {
			t.Errorf("%s leaves the note holding whatever the last action wrote", marker)
		}
	}
	// The hub's own line, read once in the log the operator watched the write through, is
	// the other half of this and stays.
	hub, err := os.ReadFile("lonely.go")
	if err != nil {
		t.Fatalf("lonely.go: %v", err)
	}
	// The line is a sentence of the hub's words now: the door names its entry, and the
	// entry still says what the write did.
	if !strings.Contains(string(hub), `sayFrame("done", "hub.line.lonely.erased")`) ||
		!strings.HasPrefix(hubSay("hub.line.lonely.erased"), "the flash is erased: its settings, name and credentials went with it") {
		t.Error("the erase door no longer reports what it did in the log it streams")
	}
}

// A cable answer is not a probe. The port label may say the chip is an orb, may not say
// anything about the firmware it never read, and may not claim a reboot.
func TestACableAnswerIsLabelledAsWhatItCost(t *testing.T) {
	src := readAppJS(t)
	label := blockContaining(t, src, "function portLabel")
	atProbed := strings.Index(label, "entry.probed")
	atProof := strings.Index(label, "entry.cableProof")
	if atProbed < 0 || atProof < 0 {
		t.Fatal("portLabel lost one of its two identification branches")
	}
	if atProof < atProbed {
		t.Error("portLabel reads cableProof ahead of probed, so a probe's version string loses to a PING")
	}
	if !strings.Contains(label, "an orb, answered over the cable") {
		t.Error("portLabel has no words for a console answer, so the picker calls it unidentified")
	}
	if proof := label[atProof:]; strings.Contains(proof, "entry.version") || strings.Contains(proof, "entry.verdict") {
		t.Error("portLabel prints a firmware stamp for a chip that was only ever pinged")
	}
}

// Reset → Firmware borrows the flash progress panel, and the panel must close with the
// reset modal on success like every other flash door's (owner report, 2026-11-03: the
// erase finished and the dialog stayed up until closed by hand). The press is bound
// once, in tabs.js: the first fix went into a second binding in app.js that tabs.js
// replaced, so it never ran, and this test read that dead copy.
func TestResetEraseClosesItsProgressPanel(t *testing.T) {
	app, err := readPage("web/app.js")
	if err != nil {
		t.Fatalf("app.js: %v", err)
	}
	if strings.Contains(string(app), `$("#rt-go").onclick`) {
		t.Error("app.js binds the reset press again; tabs.js's binding replaces it, so it is dead code")
	}
	js, err := readPage("web/tabs.js")
	if err != nil {
		t.Fatalf("tabs.js: %v", err)
	}
	src := string(js)
	if strings.Count(src, `$("#rt-go").onclick`) != 1 {
		t.Fatal("tabs.js should bind the reset modal's press exactly once")
	}
	i := strings.Index(src, `$("#rt-go").onclick`)
	body := src[i:]
	if j := strings.Index(body, "\n};"); j > 0 {
		body = body[:j]
	}
	ok := strings.Index(body, "if (ok) {")
	if ok < 0 || !strings.Contains(body[ok:], "fpClose()") {
		t.Error("the firmware erase's success branch no longer closes the progress panel")
	}
	// And the fold comes down first: the hub stopped knowing this board the
	// moment it wiped, and a stale fold must not re-advertise the lost orb after
	// the panel closes. The card itself goes with the panel.
	succ := body[ok:]
	pf, fc := strings.Index(succ, "pullFound()"), strings.Index(succ, "fpClose()")
	if pf < 0 || fc < 0 || pf > fc {
		t.Error("the erase success path must run pullFound() before fpClose()")
	}
	if !strings.Contains(succ[fc:], `$("#rt-mask").hidden = true`) {
		t.Error("the erase success path must close #rt-mask after the panel")
	}
}

// A join dialog opens only after a flash, and a flash starts a new life for the board, so
// the once-per-address install memo must not outlive it. Bench, 2026-11-03: Gold erased and
// flashed again in one page load came back on the same lease, the memo answered "already
// seeded", and the clean slate the hub was holding never ran.
func TestAJoinAfterAFlashIsNotAnsweredByTheLastSeed(t *testing.T) {
	src := readAppJS(t)
	i := strings.Index(src, "function openJoinDialog(")
	if i < 0 {
		t.Fatal("openJoinDialog is gone")
	}
	body := src[i:]
	if j := strings.Index(body, "\n}\n"); j > 0 {
		body = body[:j]
	}
	if !strings.Contains(body, "installTried.clear()") {
		t.Error("openJoinDialog keeps the install memo, so a re-flashed orb on the same lease is never seeded")
	}
	if n := strings.Count(src, "openJoinDialog("); n != 3 { // the definition and the two flash endings
		t.Errorf("openJoinDialog has %d mentions, want 3: a caller that is not a flash ending would now clear the memo", n)
	}
}

// The editor's send is modal and the pane honours it (owner report, 2026-11-03: a send
// could be walked away from mid-upload, and the list under the pane stayed stale after
// one landed). The bridge takes the editor's busy word, closing the pane refuses while
// it stands, a real close re-reads the card, and a freshly loaded frame clears the word.
func TestTheEditorPaneHoldsASendAndRereadsTheCardOnClose(t *testing.T) {
	src := readAppJS(t)
	if !strings.Contains(src, `if (m.type === "theme.busy") { themeEditorBusy = !!m.on; return; }`) {
		t.Error("the bridge ignores the editor's theme.busy word, so the pane cannot know a send is under way")
	}
	i := strings.Index(src, "function closeThemeEditor() {")
	if i < 0 {
		t.Fatal("closeThemeEditor is gone")
	}
	body := src[i:]
	if j := strings.Index(body, "\n}\n"); j > 0 {
		body = body[:j]
	}
	if !strings.Contains(body, "if (themeEditorBusy) return;") {
		t.Error("closeThemeEditor closes mid-send; blanking the frame drops the upload wherever it had got to")
	}
	if !strings.Contains(body, "if (wasOpen && themeIP) loadThemes(themeIP);") {
		t.Error("closing the editor does not re-read the card, so a theme it sent is missing from the list")
	}
	if !strings.Contains(src, "themeEditorBusy = false;   // a document that just loaded has no send under way") {
		t.Error("a frame that reloads mid-send would leave the pane unclosable")
	}
}

// The Places card (radar-plan §2.1) is the Orb tab's: the OS's three places, posted to
// /api/v1/places with the searcher the App settings page built, never as an app setting.
func TestPlacesCardIsTheOrbs(t *testing.T) {
	js, err := readPage("web/tabs.js")
	if err != nil {
		t.Fatalf("tabs.js: %v", err)
	}
	page, err := readPage("web/index.html")
	if err != nil {
		t.Fatalf("index.html: %v", err)
	}
	for _, want := range []string{`async function loadPlaces(`, `"/api/v1/places"`, `loadPlaces().catch(`,
		`function placeSearch(app, id, help, write, msg, encode)`} {
		if !strings.Contains(string(js), want) {
			t.Errorf("tabs.js lost %q", want)
		}
	}
	if !strings.Contains(string(page), `id="places"`) {
		t.Error(`index.html lost the Places card's id="places"`)
	}
	if _, ok := deviceRoutes["/api/v1/places"]; !ok {
		t.Error("the allowlist does not let the hub reach /api/v1/places")
	}
}

// The Pairing face (K2, ruling 55) is driven from tabs.js, which the id scraper
// above does not read, so its ids get their own pin: every `$("#…")` the pairing
// code touches must exist in the markup, the router must load the face, and the
// switch-over bar must ship hidden — the status read decides whether it is true.
// v1.9.8 (owner, 2026-11-28): API keys are off in the orb's firmware by default, so the Pairing
// face offers New API key only to an orb whose status says "keys": true. The button starts hidden
// in the markup, every board change hides it again, and the status hook is the one place that
// shows it, on keys === true and nothing looser (an older orb says nothing: no button).
func TestNewAPIKeyIsOfferedOnlyWhenTheOrbSaysKeysAreOn(t *testing.T) {
	js, err := readPage("web/tabs.js")
	if err != nil {
		t.Fatalf("tabs.js: %v", err)
	}
	page, err := readPage("web/index.html")
	if err != nil {
		t.Fatalf("index.html: %v", err)
	}
	if !regexp.MustCompile(`<button id="pr-newkey"[^>]*\shidden[\s>]`).Match(page) {
		t.Error(`index.html's #pr-newkey is not hidden until the orb says its keys are on`)
	}
	src := string(js)
	for _, want := range []string{
		"function pairKeysSeen(on) {\n  $(\"#pr-newkey\").hidden = !on;\n  if (!on) $(\"#pr-form\").hidden = true;\n}",
		`pairKeysSeen(!!(st && st.keys === true));`,
	} {
		if !strings.Contains(src, want) {
			t.Errorf("tabs.js lost %q: New API key would show for an orb that does not answer to keys", want)
		}
	}
	reset := src[strings.Index(src, "function orbTabsReset()"):]
	reset = reset[:strings.Index(reset, "\n}\n")]
	if !strings.Contains(reset, `$("#pr-newkey").hidden = true;`) {
		t.Error("orbTabsReset leaves New API key showing for the next board")
	}
	if n := strings.Count(src, `$("#pr-newkey").hidden =`); n != 2 {
		t.Errorf("#pr-newkey's hidden is set in %d places; pairKeysSeen and orbTabsReset are the two", n)
	}
}

func TestPairingFaceIdsAreAllInTheMarkupAndTheRouterLoadsThem(t *testing.T) {
	js, err := readPage("web/tabs.js")
	if err != nil {
		t.Fatalf("tabs.js: %v", err)
	}
	app, err := readPage("web/app.js")
	if err != nil {
		t.Fatalf("app.js: %v", err)
	}
	page, err := readPage("web/index.html")
	if err != nil {
		t.Fatalf("index.html: %v", err)
	}
	src := string(js)
	for _, want := range []string{
		`else if (name === "pair") lazyTab("pair", pairOpen);`,
		`async function pairReadList(`,
		`async function pairStart(`,
		`function pairWatch()`,
		`async function pairMint(`,
		`function pairAuthSeen(on)`,
		`function pairNoticed(say)`,
	} {
		if !strings.Contains(src, want) {
			t.Errorf("tabs.js lost %q — the Pairing face is wired through it", want)
		}
	}
	for _, id := range []string{"pr-state", "pr-pair", "pr-cable", "pr-newkey", "pr-code", "pr-code-what",
		"pr-code-state", "pr-msg", "pr-list", "pr-key", "pr-key-name", "pr-key-kind", "pr-key-value",
		"pr-key-done", "pr-form", "pk-name", "pk-type", "pk-go", "pk-cancel", "pk-msg",
		"mn-pairbar", "mn-pairbar-go"} {
		if !strings.Contains(src, `$("#`+id+`")`) {
			t.Errorf("tabs.js no longer touches #%s, which the Pairing face draws", id)
		}
		if !strings.Contains(string(page), `id="`+id+`"`) {
			t.Errorf(`index.html has no id="%s" for the Pairing face`, id)
		}
	}
	// The three the face reads by class or never rewires: present in markup, and
	// touched (if at all) through a selector the pin cannot spell as one id.
	for _, id := range []string{"pk-scopes", "pk-note", "mn-pairbar-what"} {
		if !strings.Contains(string(page), `id="`+id+`"`) {
			t.Errorf(`index.html has no id="%s" for the Pairing face`, id)
		}
	}
	for _, id := range []string{"pk-scopes"} {
		if !strings.Contains(src, `"#`+id+` input"`) {
			t.Errorf("tabs.js no longer reads the scope boxes through #%s", id)
		}
	}
	if !strings.Contains(string(page), `id="mn-pairbar" hidden`) {
		t.Error("the switch-over bar must ship hidden; only a status read or a refusal shows it")
	}
	if !strings.Contains(string(page), `data-tab="pair"`) {
		t.Error("index.html lost the Pairing tab button or its card")
	}
	// app.js carries the two halves of the switch-over: the status line read
	// into `current.auth`, and the sentence hook on every proxied refusal.
	asrc := string(app)
	for _, want := range []string{
		`current.auth = st.auth === 1;`,
		`pairNoticed(d.error);`,
		`pairAuthSeen(current.auth);`,
	} {
		if !strings.Contains(asrc, want) {
			t.Errorf("app.js lost %q — the switch-over bar stops noticing", want)
		}
	}
	// And the reset dialog's LAN arm is a conversation with the enforcing orb's
	// glass, not a sentence about where a reset cannot happen. The two watch
	// paths ride the proxy, the sub tells the truth about the knob, every §7
	// sentence is the panel's, and the refusal-era prose is gone for good.
	for _, want := range []string{
		"/api/v1/factory/wait",
		"/api/v1/factory/cancel",
		"the orb asks for a press of its knob",
		"Press the knob on the orb to erase it. Turn the knob to cancel.",
		"The orb is erasing itself and restarting as its own setup hotspot.",
		"Cancelled on the orb, or no answer in two minutes. Nothing was erased.",
		"The orb stopped answering. If you pressed its knob, it is erasing itself.",
		"function rtOpenAskFlow",
	} {
		if !strings.Contains(src, want) {
			t.Errorf("tabs.js lost the factory flow's %q", want)
		}
	}
	for _, gone := range []string{
		// The two old refusals, split so this file's own bytes stay clean of
		// the sentences the suite forbids anywhere under tools/orb-manager.
		"not_over" + "_lan",
		"a factory reset is do" + "ne on the orb itself or over the USB cable",
		"can only be done on the orb",
	} {
		if strings.Contains(src, gone) {
			t.Errorf("tabs.js still carries the refusal %q — an enforcing orb is asked, not refused", gone)
		}
	}
}

// TestLanResetDialogPins holds the LAN factory dialog together without a browser:
// the flow code lives in tabs.js behind a named test hook, the dismissals reach it
// from app.js, the confirm word box can no longer be revealed for the ask arm, the
// firmware row carries the old checkbox's duty in the markup, and the choices
// container keeps an id so tabs.js can show the whole card without guessing.
func TestLanResetDialogPins(t *testing.T) {
	js := readTabsJS(t)
	app := readAppJS(t)
	page, err := readPage("web/index.html")
	if err != nil {
		t.Fatalf("index.html: %v", err)
	}
	html := string(page)
	// The dialog's factory flow is tabs.js's own, reachable by name: a test that
	// drives it without a browser calls rtOpenAskFlow, which shares every line of
	// the human's press with the button handler.
	i := strings.Index(js, "function rtOpenAskFlow")
	if i < 0 {
		t.Fatal("tabs.js lost the reset face's LAN factory flow")
	}
	if j := strings.Index(js[i:], "\n}"); j > 0 {
		hook := js[i : i+j]
		for _, want := range []string{"rtAsk", `rtArmMode() !== "ask"`} {
			if !strings.Contains(hook, want) {
				t.Errorf("rtOpenAskFlow lost %q", want)
			}
		}
	}
	// Every dismissal runs the tabs.js stop-and-cancel hook first: a card waiting
	// on its knob must not be left standing by a click that hides the panel. app.js
	// must not have grown a second handler for the press.
	if !strings.Contains(app, "rtDismissed") {
		t.Error("app.js's reset dismissals no longer run the tabs.js stop-and-cancel hook")
	}
	if strings.Count(js, `$("#rt-go").onclick`) != 1 {
		t.Error("the reset press must be bound exactly once, in tabs.js")
	}
	if !strings.Contains(js, `$("#rt-cancel").onclick = () => rtClose();`) {
		t.Error("the reset dialog's Cancel no longer runs rtClose, which stops the poll and cancels a waiting card")
	}
	// The auth branch of the dialog open code must never reveal the typed-word
	// box: the ask arm has nothing to type. Source-text guard — the box is only
	// ever hidden for a LAN card whose mode is the old door's.
	if strings.Contains(js, `$("#rt-wordrow").hidden = false`) {
		t.Error("tabs.js reveals the typed-word box again; the factory flow must leave it put away")
	}
	// app.css gives `.row` and `label` their own display, which outranks the
	// hidden attribute's rule from the user agent sheet — so hiding either
	// styled row must say it in the row's style too, not the attribute alone.
	// A page that only flips `.hidden` shows a K2 board the v1.1.18 word box.
	if !strings.Contains(js, `el.style.display = away ? "none" : "";`) {
		t.Error("tabs.js no longer hides the dialog's styled rows in their own style; app.css shows them on the attribute alone")
	}
	if strings.Count(js, "rtPutAway(") < 4 {
		t.Error("the reset dialog's styled rows (word box, firmware row) must all hide and show through rtPutAway")
	}
	// The markup: the firmware row carries what the checkbox used to, between the
	// choices and the state line, and its label says the whole truth.
	if !strings.Contains(html, `id="rt-firmwarew"`) {
		t.Error(`index.html lost the firmware row (id="rt-firmwarew")`)
	}
	ic := strings.Index(html, `id="rt-choices"`)
	ifw := strings.Index(html, `id="rt-firmwarew"`)
	ist := strings.Index(html, `id="rt-state"`)
	if ic < 0 || ifw < 0 || ist < 0 || !(ic < ifw && ifw < ist) {
		t.Error("the firmware row belongs to the reset card, between its choices and its state line")
	}
	if !strings.Contains(html, "Firmware \u2014 erase the software as well.") {
		t.Error("the firmware row lost its label sentence")
	}
}
