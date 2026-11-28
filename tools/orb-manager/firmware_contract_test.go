package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"testing"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbnet"
)

// The hub's theme surface, pinned to the firmware source rather than to anybody's
// reading of it.
//
// This file exists because of how the last break survived. The client, its unit test and
// the device double each recorded what the theme API looked like, all three were written
// from the same mistaken idea, and the suite stayed green while every real orb 400-ed an
// install. Three copies of one assumption agree with each other and disagree with the
// device. Reading the assertions out of main/net/orb_net.c is the only arrangement where
// the firmware gets a vote.
//
// It skips when the firmware source is not reachable, which is the shipped-app case: a
// user's machine has the hub, not the tree.

func firmwareFile(t *testing.T, rel string) string {
	t.Helper()
	p := filepath.Join("..", "..", rel)
	b, err := os.ReadFile(p)
	if err != nil {
		t.Skipf("no firmware source at %s: %v", p, err)
	}
	return string(b)
}

// cFunction lifts one C function's text by name, brace-matched, so a claim about a
// handler is checked against that handler and not against a comment describing it.
func cFunction(t *testing.T, src, name string) string {
	t.Helper()
	mark := "static esp_err_t " + name + "("
	i := strings.Index(src, mark)
	if i < 0 {
		t.Fatalf("main/net/orb_net.c has no %s — the handler was renamed and this pin is now meaningless", name)
	}
	open := strings.Index(src[i:], "{")
	if open < 0 {
		t.Fatalf("%s has no body", name)
	}
	depth, j := 0, i+open
	for ; j < len(src); j++ {
		switch src[j] {
		case '{':
			depth++
		case '}':
			depth--
			if depth == 0 {
				return src[i : j+1]
			}
		}
	}
	t.Fatalf("unbalanced braces in %s", name)
	return ""
}

// The device route allowlist must be the firmware's uri table for the theme surface:
// an entry the orb does not register is a route the hub will dial into a 404, and one
// the orb registers but the hub omits is a button that cannot reach the device.
func TestDeviceRouteAllowlistMatchesTheFirmwaresUriTable(t *testing.T) {
	src := firmwareFile(t, filepath.Join("main", "net", "orb_net.c"))
	rows := regexp.MustCompile(`\{\s*\.uri\s*=\s*"([^"]+)",\s*\.method\s*=\s*HTTP_(GET|POST),\s*\.handler\s*=\s*(\w+)\s*\}`)
	found := rows.FindAllStringSubmatch(src, -1)
	if len(found) == 0 {
		t.Fatal("no uri table parsed out of orb_net.c — the table's spelling changed and this test is blind")
	}
	seen := 0
	for _, m := range found {
		uri, method := m[1], strings.ToUpper(m[2])
		if !strings.HasPrefix(uri, "/api/v1/sd") {
			continue
		}
		seen++
		methods, ok := deviceRoutes[uri]
		if !ok {
			t.Errorf("the orb registers %s %s but the hub's allowlist omits it, so the Manage card cannot reach it", method, uri)
			continue
		}
		if !contains(methods, method) {
			t.Errorf("the orb registers %s %s but the hub allows %v", method, uri, methods)
		}
	}
	if seen == 0 {
		t.Fatal("no /api/v1/sd routes found in the firmware's uri table")
	}
	// The other direction: an allowlisted theme route the firmware no longer registers
	// would let a browser page dial a route that answers 404, or one that was deleted.
	for uri := range deviceRoutes {
		if !strings.HasPrefix(uri, "/api/v1/sd") {
			continue
		}
		hit := false
		for _, m := range found {
			if m[1] == uri {
				hit = true
			}
		}
		if !hit {
			t.Errorf("the hub allows %s, which the firmware does not register", uri)
		}
	}
}

// store and delete are addressed by id, in the firmware's own words, and the client
// must match that rather than the description of it in a plan. P6 removed the FORMAT 2
// install door, so the store door h_bundle_install is now the id-addressed write verb.
func TestFirmwareAddressesThemeVerbsByID(t *testing.T) {
	src := firmwareFile(t, filepath.Join("main", "net", "orb_net.c"))
	for _, h := range []string{"h_bundle_install", "h_theme_del"} {
		body := cFunction(t, src, h)
		if !strings.Contains(body, `q_param(req, "id"`) {
			t.Errorf("%s does not read ?id=; check what the client is expected to send", h)
		}
		if !strings.Contains(body, "orb_theme_id_ok") {
			t.Errorf("%s does not gate on orb_theme_id_ok, so the client's own 12-hex check has no counterpart", h)
		}
		if strings.Contains(body, `q_param(req, "name"`) {
			t.Errorf("%s reads ?name=; FORMAT 2 addresses a card file by id only", h)
		}
	}
}

// h_theme_upload reads exactly one argument. Anything else the hub sends is decoration
// the device ignores — the condition that let a typed-in theme name look meaningful.
func TestFirmwareUploadTakesNoName(t *testing.T) {
	src := firmwareFile(t, filepath.Join("main", "net", "orb_net.c"))
	body := cFunction(t, src, "h_theme_upload")
	if strings.Contains(body, `q_param(req, "name"`) {
		t.Error("h_theme_upload reads ?name=; the theme's name comes from inside the container")
	}
	for _, want := range []string{`q_param(req, "overwrite"`, "Content-Length required"} {
		if !strings.Contains(body, want) {
			t.Errorf("h_theme_upload no longer mentions %q, and the hub relies on it", want)
		}
	}
}

// The row the card renders is the row h_sd formats. Field names are checked against the
// firmware's own snprintf, so a rename on either side is a failing test here rather than
// a blank column on the page.
func TestThemeRowFieldsMatchHsd(t *testing.T) {
	src := firmwareFile(t, filepath.Join("main", "net", "orb_net.c"))
	body := cFunction(t, src, "h_sd")

	// The rows, and the card state beside them: both structs decode out of this one
	// handler, so both are pinned here. Checking only ThemeEntry once let a revert of
	// try_id to try_slug through unnoticed, because the field lives on ThemeList.
	tags := themeRowJSONTags(t)
	tags = append(tags, themeListJSONTags(t)...)
	for _, tag := range tags {
		if !strings.Contains(body, "\\\""+tag+"\\\"") {
			t.Errorf("h_sd never emits %q, but the hub decodes a field by that name", tag)
		}
	}
	// FORMAT 1's separate display title, and the slug-keyed failure strings, must stay
	// gone in both directions: the client must not decode them, and the firmware must not
	// start emitting them again.
	for _, gone := range []string{"title", "try_slug", "damage_slug", "slug",
		// Migration 1 retires the A/B words in both directions: the firmware
		// must not start emitting them again, and the hub must not decode them.
		"slot", "live", "damage_id", "damage_why"} {
		if strings.Contains(body, "\\\""+gone+"\\\"") {
			t.Errorf("h_sd emits %q, which FORMAT 2 retired; the hub no longer decodes it", gone)
		}
		for _, tag := range tags {
			if tag == gone {
				t.Errorf("the hub still decodes %q, a field FORMAT 2 removed from the device", gone)
			}
		}
	}
	for _, want := range []string{"try_id", "staged_id", "source", "active", "changed"} {
		if !strings.Contains(body, "\\\""+want+"\\\"") {
			t.Errorf("h_sd stopped reporting %q; the card keys its failure notes and its torn-store warning on it", want)
		}
	}
}

// The id rule lives in three languages. This checks the Go copy against the C one on
// values the firmware itself would issue, which is the pair a theme install depends on.
func TestThemeIdRuleMatchesTheFirmware(t *testing.T) {
	src := firmwareFile(t, filepath.Join("main", "art", "orb_theme.c"))
	if !strings.Contains(src, "mbedtls_sha256") || !strings.Contains(src, "THEME_ID_HEX") {
		t.Fatal("theme_id() is no longer recognisable in orb_theme.c; update the Go mirror in internal/orbnet")
	}
	for _, tc := range []struct{ name, id string }{
		{"aurora", "clock-aurora-958c30f62484"},
		{"Aurora", "clock-aurora-fede927ce7de"},
		{"skeleton", "clock-skeleton-e517bb95e243"},
	} {
		got, err := orbnet.ThemeIDOf("clock", tc.name)
		if err != nil {
			t.Fatalf("ThemeIDOf(\"clock\", %q): %v", tc.name, err)
		}
		if got != tc.id {
			t.Errorf("ThemeIDOf(\"clock\", %q) = %s, want %s", tc.name, got, tc.id)
		}
	}
	// The 12-hex gate, spelled the firmware's way and the client's way.
	h := firmwareFile(t, filepath.Join("main", "net", "orb_net.c"))
	if !strings.Contains(h, "ORB_THEME_HANDLE_MAX + 1") {
		t.Error("h_bundle_install no longer sizes an id buffer from ORB_THEME_ID_HEX; re-check CheckThemeID")
	}
	for _, bad := range []string{"", "A", "9B89025CE7A6", "9b89025ce7a", "9b89025ce7a6f"} {
		if err := orbnet.CheckThemeID(bad); err == nil {
			t.Errorf("CheckThemeID(%q) accepted a handle orb_theme_id_ok refuses", bad)
		}
	}
}

// The upload ceiling is a device constant, restated in two hub-side places. Read it from
// the header rather than trusting either copy.
func TestUploadCeilingMatchesTheHeader(t *testing.T) {
	h := firmwareFile(t, filepath.Join("main", "art", "orb_theme.h"))
	m := regexp.MustCompile(`#define\s+ORB_THEME_UPLOAD_MAX\s+\(?\s*(0x[0-9A-Fa-f]+)[uUlL]*\s*\+\s*(0x[0-9A-Fa-f]+)[uUlL]*`).FindStringSubmatch(h)
	if m == nil {
		t.Fatal("ORB_THEME_UPLOAD_MAX is not in a form this test can parse; do not let this check go quiet — read the value off main/art/orb_theme.h and compare it to orbnet.MaxThemeUpload by hand")
	}
	var a, b uint64
	// Strip the 0x and parse by base: fmt's %x verb does NOT accept a base prefix, so
	// Sscanf("%x") on "0x00400000" matches nothing and leaves the operand at zero — a
	// guard that reads zero, compares it against zero, and calls the constant verified.
	var perr, perr2 error
	if a, perr = strconv.ParseUint(strings.TrimPrefix(m[1], "0x"), 16, 64); perr != nil {
		t.Fatalf("parsing %q: %v", m[1], perr)
	}
	if b, perr2 = strconv.ParseUint(strings.TrimPrefix(m[2], "0x"), 16, 64); perr2 != nil {
		t.Fatalf("parsing %q: %v", m[2], perr2)
	}
	if a+b == 0 {
		t.Fatal("the header's upload ceiling parsed to zero; this check is not measuring anything")
	}
	if uint64(orbnet.MaxThemeUpload) != a+b {
		t.Errorf("orbnet.MaxThemeUpload = %d, header says %d", orbnet.MaxThemeUpload, a+b)
	}
}

func themeRowJSONTags(t *testing.T) []string {
	t.Helper()
	tags := jsonTagsOf(t, orbnet.ThemeEntry{})
	// Ten: Migration 1's stored witness, and the app tag per-app theming added —
	// the owning app of every row, which the hub groups and dials by. The firmware
	// row also carries fmt and sects, which the card does not decode and this test
	// therefore does not check.
	if len(tags) != 13 {
		t.Fatalf("ThemeEntry has %d JSON fields (%v); h_sd's decoded row is thirteen (D43 P7 added design, baked the bake time, and theme-cache-plan C6 chosen), and this test only checks the ones the struct declares", len(tags), tags)
	}
	return tags
}

// themeListJSONTags reads the card-state struct the same way. The failure strings the
// card points at a row live here, not on the row, so a rename is invisible to a test
// that looks only at ThemeEntry.
func themeListJSONTags(t *testing.T) []string {
	t.Helper()
	tags := jsonTagsOf(t, orbnet.ThemeList{})
	for _, want := range []string{"try_id", "try_why", "staged_id", "staged_why", "source", "active", "mounted", "card", "themes"} {
		if !contains(tags, want) {
			t.Errorf("ThemeList does not decode %q, so the card loses that part of h_sd's reply", want)
		}
	}
	return tags
}

func jsonTagsOf(t *testing.T, v any) []string {
	t.Helper()
	b, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	var m map[string]any
	if err := json.Unmarshal(b, &m); err != nil {
		t.Fatal(err)
	}
	tags := make([]string, 0, len(m))
	for k := range m {
		tags = append(tags, k)
	}
	return tags
}

func contains(xs []string, want string) bool {
	for _, x := range xs {
		if x == want {
			return true
		}
	}
	return false
}

// The hub folds a cable board's firmware from the PING answer, and the fold dies
// silently the day the firmware drops the token. The pin reads the dispatch line
// out of orb_net.c and refuses the drift here rather than leaving it as a blank
// fw column for a hub that still believes the ack says more than state.
func TestFirmwarePingAnswerCarriesTheStampTheHubParses(t *testing.T) {
	src := firmwareFile(t, filepath.Join("main", "net", "orb_net.c"))
	if !strings.Contains(src, "\"ORB-PING %s fw=%s\"") {
		t.Error("orb_net.c no longer prints ORB-PING <state> fw=<version>: " +
			"esprom.ParsePingFW reads the second token and cableproof.go folds it onto the row")
	}
	if !strings.Contains(src, "esp_app_get_description()->version") {
		t.Error("the PING stamp no longer comes from the app descriptor, the same read /api/v1/status answers from")
	}
}

// BF §4 (A4.3): /setup reads ORB-INFO to offer keep or wipe before it writes anything. The
// line's key order is the contract (readers skip unknown keys but rely on the fixed order of
// the known ones), so the formatter's printf is pinned here as PING's is, and the verb must
// answer from the formatter, not from a hand-rolled line.
func TestFirmwareInfoAnswerKeepsItsKeyOrder(t *testing.T) {
	src := firmwareFile(t, filepath.Join("main", "net", "orb_info_core.c"))
	if !strings.Contains(src, "\"ORB-INFO v=1 wifi=%d link=%d themes=%lu apps=%lu sd=%d \"\n"+
		"                           \"hw=%02x:%02x:%02x:%02x:%02x:%02x loc=1\"") {
		t.Error("orb_info_core.c no longer prints ORB-INFO v=1 wifi= link= themes= apps= sd= hw=<mac> loc=1 in that order")
	}
	net := firmwareFile(t, filepath.Join("main", "net", "orb_net.c"))
	if !strings.Contains(net, "vlen == 4 && !memcmp(line, \"INFO\", 4)") || !strings.Contains(net, "orb_info_line(info, sizeof info,") {
		t.Error("orb_net.c no longer answers the INFO verb through orb_info_line")
	}
}

// TestThemeDoorsAnswerWithoutTheClocksBoot is the firmware-side pin for the join-time
// theme death (bench, Bronze, 2026-10-29; docs/history/bugfix-batch-2026-10-29.md #19). The hub
// installs and enables the clock over the wire on a board that booted without one, then
// pushes the theme seconds later. The upload door used to resolve its directory through
// the table clock_view_init fills — NULL on that boot — and answered the whole situation
// with "no card in the socket" over a mounted card, costing the run a full reboot and a
// second 3.7 MB upload. The doors now carry their own declaration and register it on the
// theme boot rung. If this test goes red, the debt is back: the hub mitigated it with a
// reboot-retry until the owner retired that too, so a fresh join dies at the door with no
// safety net anywhere.
func TestThemeDoorsAnswerWithoutTheClocksBoot(t *testing.T) {
	src := firmwareFile(t, filepath.Join("main", "art", "orb_theme.c"))

	// The declaration, in this file, with the values the walk needs.
	decl := cUntil(t, src, "s_clock_themes_src = {", "\n};")
	for _, want := range []string{
		`.id          = "themes"`,
		".dir         = ORB_SD_THEME_DIR",
		".ext         = ORB_THEME_EXT",
		`.name_prefix = "clock-"`,
	} {
		if !strings.Contains(decl, want) {
			t.Errorf("the themes declaration lost %q: the theme door is back to asking an app that never booted where its themes live", want)
		}
	}

	// Every door reads through the fallback helper, not the raw table.
	for _, fn := range []string{"esp_err_t orb_theme_upload_begin(orb_theme_up_t **out)",
		"esp_err_t orb_theme_upload_recommit(const char *token,"} {
		body := cBodyAt(t, src, fn)
		if !strings.Contains(body, "theme_src()") {
			t.Errorf("%s resolves its source without theme_src(): the join-time 503 is back", fn)
		}
	}

	// theme-pool-plan P5: the listing walks every app's themes through the OS's own
	// shared declaration — a static const, never registered, so it answers on a boot
	// whose clock never built exactly as the fallback does — with no prefix.
	anyDecl := cUntil(t, src, "s_any_themes_src = {", "\n};")
	for _, want := range []string{`.id          = "themes"`, ".dir         = ORB_SD_THEME_DIR",
		".ext         = ORB_THEME_EXT", `.name_prefix = ""`} {
		if !strings.Contains(anyDecl, want) {
			t.Errorf("the shared themes declaration lost %q: the listing would miss an app's themes", want)
		}
	}
	scan := cBodyAt(t, src, "int orb_theme_scan_app(const char *app, orb_theme_entry_t *out, int cap)")
	if !strings.Contains(scan, "&s_any_themes_src") {
		t.Error("orb_theme_scan_app resolves its source some other way: the join-time 503 can come back")
	}

	// Boot registers it, so the ordinary path is the table and not the fallback.
	boot := cBodyAt(t, src, "esp_err_t orb_theme_boot(void)")
	if !strings.Contains(boot, "orb_theme_src_register()") {
		t.Error("orb_theme_boot no longer registers the themes source: every door leans on the fallback log line")
	}

	// "no card in the socket" belongs to the mount and only to the mount. The
	// conflation IS the bug; a re-added second source of it re-arms the hub's reboot.
	if n := strings.Count(src, "no card in the socket"); n < 1 {
		t.Error("orb_theme.c has stopped naming the mount failure at all — the door's refusals went mute")
	}
	// The mount branch keeps its sentence — that one is true. The source branch
	// must name the source: re-deploying the socket phrase there is the exact lie
	// that made a registry miss look like hardware, and reboot the run to chase it.
	recommit := cBodyAt(t, src, "esp_err_t orb_theme_upload_recommit(const char *token,")
	srcBranch := cUntil(t, recommit, "if (!src) {", "}")
	if strings.Contains(srcBranch, "no card in the socket") {
		t.Error("recommit's missing-source branch blames the socket: an unregistered source is not a missing card")
	}

	// And the stage's init re-declares through the same call, so the values exist in
	// one place in the tree. (D50 moved main/clock/clock_view.c to main/stage/orb_stage.c;
	// the old path skipped this half of the test from then until theme-pool P5.)
	cv := firmwareFile(t, filepath.Join("main", "stage", "orb_stage.c"))
	if !strings.Contains(cv, "orb_theme_src_register()") {
		t.Error("stage_init no longer registers through orb_theme_src_register: the declaration has a second copy again")
	}
	if strings.Contains(cv, `.name_prefix = "clock-"`) {
		t.Error("orb_stage.c restates the themes declaration: two copies of one rule drift")
	}
}

// cBodyAt lifts one C definition's text given the exact spelling of its signature
// line, brace-matched to the closing line. The plain cBody finds the first mention
// of a name, which in a file this documented is usually a sentence about it.
func cBodyAt(t *testing.T, src, signature string) string {
	t.Helper()
	i := strings.Index(src, signature)
	if i < 0 {
		t.Fatalf("%s is gone: this pin guards a live rule, not a spelling", signature)
	}
	open := strings.Index(src[i:], "{")
	if open < 0 {
		t.Fatalf("%s has no body", signature)
	}
	depth, j := 0, i+open
	for ; j < len(src); j++ {
		switch src[j] {
		case '{':
			depth++
		case '}':
			depth--
			if depth == 0 {
				return src[i : j+1]
			}
		}
	}
	t.Fatalf("unbalanced braces in %s", signature)
	return ""
}

// cUntil slices from a marker to the next occurrence of an end marker — the shape
// of a brace-initialised static const, which cBody's function assumption cannot lift.
func cUntil(t *testing.T, src, marker, end string) string {
	t.Helper()
	i := strings.Index(src, marker)
	if i < 0 {
		t.Fatalf("%s is gone: this pin guards a live rule, not a spelling", marker)
	}
	j := strings.Index(src[i:], end)
	if j < 0 {
		t.Fatalf("%s never closes", marker)
	}
	return src[i : i+j+len(end)]
}

// F7 (i6-1, i6-2): the install door's refusal codes are three copies — the firmware's
// ladder, the double that answers for it, and the client that reads them — so all three
// are read here and held equal, with the firmware's as the one that counts.
//
// The firmware records a refusal's kind with a one-line call beside the ladder's existing
// refusal (`ans_refuse("bad_file", 422);`, `ans_kind("flash");` …), and an unrecorded one
// is "install_failed". Every code word passed first to an ans_* call is read out of
// orb_app_install.c; every code the double or the client knows must appear there as a
// literal (which is how the default kind is found, whatever function returns it); and the
// two sets must be the same. The status each ans_refuse names must be the double's.
func TestInstallRefusalCodesMatchTheFirmwaresLadder(t *testing.T) {
	src := firmwareFile(t, filepath.Join("main", "app", "orb_app_install.c"))
	calls := regexp.MustCompile(`\bans_\w*\(\s*"([a-z][a-z_]*)"`).FindAllStringSubmatch(src, -1)
	if len(calls) == 0 {
		t.Fatal("orb_app_install.c records no install refusal kind (no ans_*(\"code\", …) call): " +
			"the F7 answer (i6-1) is not in this tree, or its spelling changed and this pin is blind")
	}
	fromC := map[string]bool{}
	for _, m := range calls {
		fromC[m[1]] = true
	}
	fake := map[string]bool{}
	for c := range orbfake.AppInstallCodes {
		fake[c] = true
	}
	client := map[string]bool{}
	for _, c := range orbnet.AppRefusalCodes() {
		client[c] = true
	}
	for c := range fromC {
		if !fake[c] {
			t.Errorf("the firmware records %q and orbfake.AppInstallCodes does not answer it", c)
		}
		if !client[c] {
			t.Errorf("the firmware records %q and orbnet's AppRefusal does not accept it", c)
		}
	}
	for c := range fake {
		if !strings.Contains(src, `"`+c+`"`) {
			t.Errorf("orbfake answers %q, which orb_app_install.c never spells", c)
		}
		if !client[c] {
			t.Errorf("orbfake answers %q and orbnet's AppRefusal does not accept it", c)
		}
	}
	for c := range client {
		if !fake[c] {
			t.Errorf("orbnet's AppRefusal accepts %q and orbfake does not answer it", c)
		}
	}
	// Each status the ladder names is the one the double answers with.
	for _, m := range regexp.MustCompile(`\bans_refuse\w*\(\s*"([a-z_]+)"\s*,\s*(\d+)`).FindAllStringSubmatch(src, -1) {
		if want, _ := strconv.Atoi(m[2]); orbfake.AppInstallCodes[m[1]] != want {
			t.Errorf("the firmware refuses %s with %d, orbfake with %d", m[1], want, orbfake.AppInstallCodes[m[1]])
		}
	}
}

// The reply's key names, as orb_app_answer_reply renders them, and try_error after
// try_why in h_apps_list: a key the hub parses that the C never writes would read as empty
// on every real orb, which is the break this file exists to catch.
func TestInstallAnswerKeysMatchTheFirmware(t *testing.T) {
	src := firmwareFile(t, filepath.Join("main", "app", "orb_app_install.c"))
	if !strings.Contains(src, "int orb_app_answer_reply(") {
		t.Fatal("orb_app_install.c has no orb_app_answer_reply: the F7 answer (i6-1) is not in this tree")
	}
	// To the function's closing line, not brace-matched: its bodies end in "}" strings.
	reply := cUntil(t, src, "int orb_app_answer_reply(", "\n}\n")
	for _, k := range []string{"state", "stem", "checked", "from", "to", "error", "detail", "version", "verdict"} {
		if !strings.Contains(reply, `\"`+k+`\"`) {
			t.Errorf("orb_app_answer_reply never writes the key %q the hub reads", k)
		}
	}
	for _, w := range []string{"installing", "confirming"} {
		if !strings.Contains(reply, w) {
			t.Errorf("orb_app_answer_reply never writes the state %q", w)
		}
	}
	net := firmwareFile(t, filepath.Join("main", "net", "orb_net.c"))
	// Sliced to the next handler, not brace-matched: the list's closer is the string "\"}",
	// which a brace counter reads as the function's end.
	list := cUntil(t, net, "static esp_err_t h_apps_list(", "static esp_err_t h_apps_install(")
	why, tryErr := strings.Index(list, `\"try_why\"`), strings.Index(list, `\"try_error\"`)
	if why < 0 || tryErr < 0 || tryErr < why {
		t.Errorf("h_apps_list does not write \"try_error\" after \"try_why\" (try_why at %d, try_error at %d)", why, tryErr)
	}
}
