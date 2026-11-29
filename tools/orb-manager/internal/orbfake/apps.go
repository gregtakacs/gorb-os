// This file is the P4 card-app surface of the double, written from main/net/orb_net.c's
// h_apps / h_apps_install / h_app_uninstall / h_app_upload and from the
// container header in main/app/orb_app_manifest.h — not from themes.go and not from any
// hub client. That distinction is this package's whole reason to exist (orbfake.go's
// header comment): a double built from the caller's side agrees with the caller about the
// wrong thing, which is exactly how the ?name= bug survived. Every status code and body
// shape below is quoted from the firmware rather than invented.

package orbfake

import (
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"hash/crc32"
	"net/http"
	"slices"
	"strconv"
	"strings"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/firmware"
)

// Header words the double reads, mirrored from orb_app_manifest.h's enum and spelled once
// here for the same reason the firmware spells them once there: a width change must move
// both sides together or the sentinel lint goes red.
const (
	appMagic    = 0x00415247 // 'G','R','A' — deliberately unlike the theme magic
	appThemeMgc = 0x474F5254 // "GORT": a theme handed here gets named, not miscalled
	wSerial     = 4
	wAppID      = 9
	wSlug       = 10 // 6 words = 24 B
	wTitle      = 16 // 8 words = 32 B
	wPeriodMs   = 30
	wCaps       = 31
	wNSettings  = 32
	wArtSize    = 38 // W_SET_OFF 33, GEOM_OFF 34, GEOM_SIZE 35, GEOM_CRC 36, ART_OFF 37
	slugBytes   = 24
	titleBytes  = 32
	appNameMax  = 55 // ORB_SD_NAME_MAX
	appHdrWords = 39 // through W_ART_SIZE, the last word the double reads
	// ORB_APP_UPLOAD_MAX, recomputed by D37: the installed bill (a slot's geometry
	// budget plus the header block and its alignment gap) PLUS one editor region at
	// ORBAPP_EDITOR_MAX plus the one sector of padding that can sit in front of it.
	// The region never installs, so it adds to the largest FILE and not to the
	// largest slot — the distinction §4.2 is built on.
	appUploadMa = 0x40000 + 0x20000 + 0x200000 + 0x1000
	// D37's editor triple: W_EDITOR_OFF/SIZE/CRC, the three words after W_WASM_MEM
	// (orb_app_manifest.h; orbnet's appWEditOff). The double reads them to keep an
	// uploaded container's region and serve it as the device does. They read 47..49
	// until 2026-11-08, when nothing used them; a real container put them here.
	wEditorOff = 44
	wEditorSz  = 45
	wEditorCrc = 46
	// S6's version field: eight words after the editor triple, a NUL-padded release stamp
	wVersion     = 47
	versionBytes = 32
	appAbi       = 3 // ORBAPP_GEOM_ABI / orbapp.GEOM_ABI
)

// capNames is orbapp_caps_names's table (orb_app_manifest.c:400) in bit order. The double
// keeps its own copy for the same reason it keeps its own idOK: sharing the hub's copy
// would make the two agree by construction instead of by agreement.
var capNames = [9]string{"power", "net", "sd_read", "themes", "sound", "location", "ring", "press", "photos"}

// CardApp is one app the double knows about: the container staged on the card and the
// flash row it becomes once installed. One struct for both because the firmware walks one
// registry and reports two views of it.
type CardApp struct {
	Stem   string // the card file's stem — the only handle install accepts
	Slug   string // the header's own slug, which is what uninstall keys on
	Title  string
	AppID  uint32
	Caps   uint32
	Serial uint32
	Period uint32
	NSet   uint32
	ArtSz  uint32
	Bytes  uint32
	Why    string // disclosure line; empty when the row is clean

	// Cfg holds what POST /api/v1/apps/cfg wrote, by setting id. The device checks
	// the id against the manifest's declared settings; a fixture that declares
	// some (CfgKeys non-nil) gets the same 404 for anything else.
	Cfg     map[string]string
	CfgKeys []string
	// Secrets maps each secret setting's id to the one host the manifest declared for
	// it (§43). The installed row names the ids; GET /api/v1/apps/cfg answers set, the
	// header, the host and the last four characters, and never the value.
	Secrets map[string]string
	// Schema is the §57 settings schema the container carried, verbatim JSON: what GET
	// /api/v1/apps/settings answers beside the values. Empty answers "[]".
	Schema string

	Installed bool
	// Built is the row's load state, §63's `init_done`: the word step C's ledger sends for
	// every installed row, and the one a live landing turns from false to true. Set it on a
	// seeded row to model an app already running this boot; leave it false on one the test
	// expects an install to bring up. Only a LiveInstall double reports it.
	Built   bool
	Failed  bool
	OnGlass bool
	// Status is the app's own runtime line as h_status reports it. The device sends "" for
	// a built-in that never reported one, so the double sends "" and a caller sets it
	// deliberately rather than the formatter inventing a word.
	Status string
	// NoIface marks a card whose behaviour no firmware module implements: the dial can
	// list it and never show it.
	NoIface bool
	// Editor holds the D37 editor region's bytes. GET /api/v1/apps/editor streams
	// exactly these, and the double stores bytes rather than a placement: the device
	// derives editor_off from the regions ahead of it, so a fixture that set only an
	// offset would model a container no writer can emit.
	Editor []byte
	// GeomCRC, CodeCRC and CodeSize are three of the six words the firmware compares
	// uploads on, carried per row so h_apps's installed tier can report the tuple a real
	// dial reports. EditorCRC is not a stored field: it is the checksum of the Editor
	// bytes above, which is how the device derives it, and a double that let a fixture set
	// it by hand could be made to claim an editor it does not hold.
	GeomCRC  uint32
	CodeCRC  uint32
	CodeSize uint32
	// Builtin marks a row that ships inside the firmware. door_open refuses to
	// uninstall those with NOT_SUPPORTED, and they sit below
	// ORB_APP_BASE.
	//
	// The comment this field used to carry said such rows appear in h_status's ledger but
	// NOT in /api/v1/apps's installed tier, citing orb-B on fw 9442432. That was true of
	// the firmware then and is false of the firmware now: apps_send_installed (orb_app_net.c
	// :776) walks the WHOLE ledger including ORB_APP_MENU, emits the built-in FIRST, and
	// stamps it with "compiled":true. A double that dropped the row outright modelled a
	// device no current build is, and it made every hub test written against it blind to
	// the one state the Apps face must never list — the shell counted as the owner's
	// inventory. Built-ins are emitted with the flag, which is the fact the face filters on.
	Builtin bool
	// Version is the release stamp the container's header carries, reported by the device
	// for card rows and omitted for a built-in, which was never a container. It is what
	// lets the hub answer "is the copy on this dial the copy on my shelf" without shipping
	// either file anywhere, and the whole of the Apps face's update wording.
	Version string
	// InstalledVersion is the stamp the SLOT carries — what the installed row reports
	// as its `version`, and the left side of K1's order. A card row's Version is the
	// container on the card, which an upload may replace at any moment without the
	// dial installing a thing; the two only coincide the instant an install lands. An
	// install records them together, and a fixture that seeds an installed row by hand
	// leaves this empty to mean "the row's stamp is the file's stamp", which is what
	// every pre-K1 fixture believed.
	InstalledVersion string
	// Sig, SigRole and Held are the slot's seal as K1-3 records it: the check's word
	// at install time ("signed", "dev", "legacy", "held"), the verifying key's role for
	// a signed row ("release" or "app"), and the load rule's sentence for a row it
	// would not start. The double cannot run the checker, so it holds what the install
	// earned and what a fixture files, and derives the one word the boot rule owns: a
	// dev-sealed row on a boot with developer mode off reads `held`, because that is
	// what the boot rule does to it. Empty Sig on a card row means a container this orb
	// sealed before K1, which is `legacy`.
	Sig     string
	SigRole string
	Held    string
	// Paid is M1f's OSEAL2 seal: a paid app, whose row carries "paid":true
	// (m1f-licence-design.md §2.7). The double runs no licence check; a test that wants a
	// licence hold files it as Sig "held" with the licence sentence in Held.
	Paid bool

	// sha is the SHA-256 of the exact container bytes last stored for this row — the
	// double's stand-in for the firmware's byte comparison (orb_app_install.c's
	// app_upload_bytes_identical). Unexported on purpose: it is not part of any JSON
	// the double serves, only the rule the upload door decides on. A row this field is
	// zero on (a hand-seeded fixture, or anything before an upload) reads as "different"
	// from any real container, so a first upload over it still needs overwrite.
	sha [sha256.Size]byte
}

// slotVersion is the installed row's declared stamp: what the slot was built from, not
// what the card currently holds. See InstalledVersion.
func (a *CardApp) slotVersion() string {
	if a.InstalledVersion != "" {
		return a.InstalledVersion
	}
	return a.Version
}

// builtInSlugs is the device's own inside-the-firmware set. Since D36 (v1.1.20)
// that is the shell menu alone: the clock and the color picker are hub-seeded card
// rows now, and a fresh dial's ledger carries one built-in row. Read off the
// v1.1.20 /api/v1/status ledger, not the hub's knownApps list.
var builtInSlugs = []string{"menu"}

// sdNameOK is orb_sd_name_ok (orb_sd.c): 1..55 bytes of [A-Za-z0-9._-], no leading '.'.
// Duplicated on purpose. The card stem is the one app identifier a caller controls, and a
// double that accepts what the device refuses is how a traversal hole stays invisible
// until it is on a device in someone's house.
func sdNameOK(s string) bool {
	if s == "" || len(s) > appNameMax || strings.HasPrefix(s, ".") {
		return false
	}
	for i := 0; i < len(s); i++ {
		c := s[i]
		ok := c >= 'A' && c <= 'Z' || c >= 'a' && c <= 'z' || c >= '0' && c <= '9' ||
			c == '.' || c == '_' || c == '-'
		if !ok {
			return false
		}
	}
	return true
}

// capsNames formats a bitset as orbapp_caps_names does: comma-space joined in bit order,
// and the empty string rather than a truncated list.
//
// The four owner caps sit at bits 4..7, NOT 0..3 (orb_cap_t: CAP_POWER = 4 ..
// CAP_THEMES = 7; orb_app_manifest.c indexes `1u << (CAP_POWER + i)`). Bits 0..3 are the
// free caps — time, config, ui, art — which §4.2 grants unconditionally, so the firmware
// never prints them. This loop iterated 0..3 against the owner names while still being
// documented as the manifest's twin: a test that set caps 0x1 read back "power" here and
// "time" on a board, and 0x8 — CAP_ART, free and unprintable — read back "themes". D37's
// enumeration keys off that exact word, so the double is corrected to the device instead
// of the hub learning a second, wrong, table from a passing suite.
func capsNames(caps uint32) string {
	var parts []string
	for i := range capNames {
		if caps&(1<<uint(4+i)) != 0 {
			parts = append(parts, capNames[i])
		}
	}
	return strings.Join(parts, ", ")
}

// WithCardApps seeds the app store, then returns the orb so a test can chain it off New.
// Rows keep the order given, so the flash tier's slot field means the same positional
// thing it does on a device (h_apps's installed tier walks the registry, it does not sort).
func (o *Orb) WithCardApps(rows ...CardApp) *Orb {
	o.mu.Lock()
	defer o.mu.Unlock()
	if o.apps == nil {
		o.apps = map[string]*CardApp{}
	}
	for i := range rows {
		a := rows[i]
		if a.Slug == "" {
			a.Slug = a.Stem
		}
		if a.Builtin {
			// A caller cannot seed over an inside-the-firmware row: the device keeps those
			// below ORB_APP_BASE and refuses every door verb on them, so a double that let a
			// test re-register "clock" as a card would model an orb that does not exist.
			continue
		}
		if _, had := o.apps[a.Slug]; !had {
			o.appsOrder = append(o.appsOrder, a.Slug)
		}
		o.apps[a.Slug] = &a
	}
	return o
}

// cardRowsLocked is the card tier: every staged container, in registration order. Built-ins
// are excluded because h_apps_list walks from ORB_APP_BASE, and because count is the number
// of .orbapp FILES on the card — a device with three built-ins and an empty apps directory
// reports count 0, which is exactly what orb-B reports.
func (o *Orb) cardRowsLocked() []*CardApp {
	var out []*CardApp
	for _, slug := range o.appsOrder {
		if a := o.apps[slug]; a != nil && a.Stem != "" && !a.Builtin {
			out = append(out, a)
		}
	}
	return out
}

// dropCardRowForFileLocked is the volume's effect on the app listing: h_apps_list answers
// by walking /sd/apps, so a filemanager delete of a container removes the row it produced.
// Only an apps/*.orbapp path does anything — every other file on the card (photos, logs, a
// theme) has no row to lose, and the staged rows WithCardApps planted without a file are
// left alone, because a test set those up deliberately and nothing about this delete
// touched them.
func (o *Orb) dropCardRowForFileLocked(rel string) {
	if !strings.HasPrefix(rel, "apps/") || !strings.HasSuffix(rel, ".orbapp") {
		return
	}
	stem := strings.TrimSuffix(strings.TrimPrefix(rel, "apps/"), ".orbapp")
	if stem == "" || strings.Contains(stem, "/") || o.apps == nil {
		return
	}
	a, ok := o.apps[stem]
	if !ok || a.Stem == "" || a.Builtin {
		return
	}
	delete(o.apps, stem)
	for i, s := range o.appsOrder {
		if s == stem {
			o.appsOrder = append(o.appsOrder[:i], o.appsOrder[i+1:]...)
			break
		}
	}
}

// cardInstalledLocked is h_apps's installed tier. It is NOT the same set as the ledger:
// h_apps_list walks from ORB_APP_BASE, so the inside-the-firmware rows never appear, while
// h_status walks from zero and always names them. Measured on orb-B: "installed":[] with a
// three-row ledger. A double that uses one walker for both tells the hub UI it has no apps
// on a device that has three, and a Manage card built on that shows nothing to manage.
func (o *Orb) cardInstalledLocked() []*CardApp {
	var out []*CardApp
	for _, a := range o.cardRowsLocked() {
		if a.Installed && !a.Builtin {
			out = append(out, a)
		}
	}
	return out
}

// allRowsLocked is the ledger's walk: every row REGISTERED IN FLASH, built-ins first. A
// container merely staged on the card is not in the registry yet, so it must not appear —
// h_status answers "what can this orb do", and a file sitting on a card does nothing.
func (o *Orb) allRowsLocked() []*CardApp {
	var out []*CardApp
	for _, slug := range o.appsOrder {
		if a := o.apps[slug]; a != nil && a.Installed {
			out = append(out, a)
		}
	}
	return out
}

// doorAppLocked returns the row a card verb operates on, or the refusal it must send, in
// door_open's exact order (orb_app_install.c:833): name rule, then busy, then lookup, then
// the built-in check. The order carries weight twice over. A card job in flight answers 409
// about the job even when the id names nothing, so a double that checked the lookup first
// would show the hub a reason the orb never had. And the name rule runs before the busy
// check, which is why uninstall?id=..foo on a busy orb reports the name, not the job.
func (o *Orb) doorAppLocked(slug string) (*CardApp, int, string) {
	if !sdNameOK(slug) {
		return nil, 400, notUsableNameBody
	}
	if o.JobBusy {
		return nil, 409, doorBusyBody
	}
	row := o.apps[slug]
	if row == nil || !row.Installed {
		return nil, 404, notFoundBody
	}
	if row.Builtin {
		return nil, 400, builtinBody
	}
	return row, 0, ""
}

// The refusal bodies door_open and the two doors emit, with the status each maps to under
// door_http_status (orb_net.c): NOT_FOUND 404, INVALID_ARG 400, NOT_SUPPORTED 400,
// INVALID_STATE 409, anything else 500. Literals live here because a double cannot parse C
// at runtime; device_contract_test.go scrapes each one out of the firmware and fails when
// the two drift, which is the only way a hand-copied string stays honest.
//
// Note what the device never does: put caller-controlled text in a REFUSAL body. Every
// string below is the firmware's own sentence. The success bodies do echo the slug, because
// the door formats it after the work succeeded — that difference is deliberate, and a
// double that echoes on refusal would teach the hub to render a string it cannot trust.
const (
	doorBusyBody      = `{"error":"a card job is running — try again when it finishes"}`
	notFoundBody      = `{"error":"no app by that name is installed on this dial"}`
	builtinBody       = `{"error":"the shell menu is part of the dial — it cannot be uninstalled"}`
	noIfaceBody       = `{"error":"no firmware module implements this app's behaviour — it cannot be shown"}`
	notUsableNameBody = `{"error":"not a usable app name"}`
	missingIDBody     = `{"error":"id is missing"}`
	noStemBody        = `{"error":"id is missing or not a usable app name"}`
	uninstallHoldBody = `{"error":"it came off the flash but the registry still holds it"}`
	// h_app_face's refusal: a faulted row cannot wear the glass. Word-for-word the
	// firmware's sentence, pinned by door_bodies_test.go against orb_net.c.
	failedFaceBody = `{"error":"the row carries a fault — clear it before parking the glass on it"}`
)

// appID reads the id query parameter the way q_param resolves it, which is NOT the way the
// name rule works. q_param rejects only an empty value and a decoded separator, so
// uninstall?id=..%2Fevil answers "id is missing"; a leading dot or a space survives q_param and
// is caught by orb_sd_name_ok inside door_open, so uninstall?id=..foo answers "not a usable app
// name" instead. The two 400s are different layers, and measuring the difference is the only
// reason this function does not just call sdNameOK. A value longer than the handler's 24-byte
// buffer is truncated rather than refused, so a 25-character id is accepted and matches
// nothing (both measured on orb-B, fw 9442432).
func appID(r *http.Request) string {
	id := r.URL.Query().Get("id")
	if id == "" || strings.ContainsRune(id, '/') || strings.ContainsRune(id, '\\') {
		return ""
	}
	if len(id) > appSlugMax {
		id = id[:appSlugMax]
	}
	return id
}

const appSlugMax = 24 // ORB_APP_SLUG_MAX, orb_app_manifest.h

// serveApps answers GET /api/v1/apps in h_apps's shape: card tier, then the installed
// array opened inline. A device with no card reports count -1 rather than count 0, and a
// card whose apps directory is missing reports mounted true with count -1: the firmware
// draws that line because it is the whole difference, to whoever is reading it, between
// "the folder is misnamed" and "the files are there but every one was refused".
func (o *Orb) serveApps(w http.ResponseWriter) {
	o.mu.Lock()
	defer o.mu.Unlock()
	o.settleLoadsLocked()
	installed := o.installedJSONLocked()
	if !o.Mounted {
		writeJSON(w, 200, `{"mounted":false,"count":-1,"apps":[],"installed":[`+
			installed+`]`+o.liveWord()+`}`)
		return
	}
	var rows []string
	for _, a := range o.cardRowsLocked() {
		rows = append(rows, fmt.Sprintf(
			`{"stem":%q,"slug":%q,"title":%q,"app_id":"0x%08x","caps":%q,`+
				`"period_ms":%d,"serial":%d,"n_settings":%d,"art_size":%d,"file_size":%d,`+
				`"version":%q,"ok":%s,"why":%q}`,
			jsonSafe(a.Stem), jsonSafe(a.Slug), jsonSafe(a.Title), a.AppID,
			jsonSafe(capsNames(a.Caps)), a.Period, a.Serial, a.NSet, a.ArtSz, a.Bytes,
			jsonSafe(a.Version),
			map[bool]string{true: "true", false: "false"}[a.Why == ""], jsonSafe(a.Why)))
	}
	owed := ""
	if !o.NoDefer {
		q := make([]string, 0, len(o.Owed))
		for _, s := range o.Owed {
			q = append(q, strconv.Quote(s))
		}
		// The install witness, not the theme one: h_apps_list names the slug, the
		// sentence and (i6-1) the refusal's code right after it, and GET /api/v1/sd keeps
		// its own pair untouched by this.
		owed = `,"restart_owed":[` + strings.Join(q, ",") + `],"try_stem":` +
			strconv.Quote(o.tryStem) + `,"try_why":` + strconv.Quote(o.tryStemWhy) +
			`,"try_error":` + strconv.Quote(o.tryStemCode)
	}
	writeJSON(w, 200, fmt.Sprintf(
		`{"mounted":true,"card":%q,"count":%d,"apps":[%s],"installed":[%s]%s%s}`,
		jsonSafe(o.Card), len(rows), strings.Join(rows, ","), installed, o.liveWord(), owed))
}

// liveWord is step C's top-level fact, spelled where the device spells it: after the
// installed array and before the owed pair, which is h_apps_list's word for a firmware that
// lands a new app with no restart. Every release before it — and every double with the knob
// down — sends nothing here, which is the reading the hub is asked to fall back to.
func (o *Orb) liveWord() string {
	if !o.LiveInstall {
		return ""
	}
	return `,"live_install":true`
}

// settleLoadsLocked runs the scripted live load's clock: a new app under BuiltPolls stands
// unbuilt for the next N ledger reads and is built after them, which is the only way a hub
// test ever meets a landing in flight. BuiltForever never settles it, because a load that
// died mid-flight is a state no amount of polling ends and the hub's refusal has words for.
func (o *Orb) settleLoadsLocked() {
	if !o.LiveInstall || o.BuiltForever || o.BuiltPolls <= 0 {
		return
	}
	o.BuiltPolls--
	if o.BuiltPolls > 0 {
		return
	}
	for slug := range o.loading {
		if a := o.apps[slug]; a != nil && a.Installed {
			a.Built = true
		}
		delete(o.loading, slug)
	}
}

// installedJSONLocked formats the flash tier as h_apps's installed rows do. walkable is
// the iface bit — whether the carousel can land on it at all — and on_glass marks the row
// the panel is showing, which is the one uninstall refuses.
//
// Built-ins ARE emitted, first, carrying "compiled":true. That mirrors apps_send_installed
// in orb_app_net.c:776, which walks the whole ledger from ORB_APP_MENU rather than from
// ORB_APP_BASE and stamps each built-in row. The identity tuple and the version are sent
// only for the card rows: a built-in was never a container and the firmware omits those
// keys, so a double that invented zeros here would let a hub test call the shell stale.
func (o *Orb) installedJSONLocked() string {
	var rows []string
	slot := 0
	for _, a := range o.allRowsLocked() {
		if !a.Builtin && (!a.Installed || a.Slug == "") {
			continue
		}
		// Mirrors apps_send_installed: the built-in row carries "compiled":true and a
		// "reason", and NO identity tuple or version, because a compiled row was never a
		// container and printing a zero version claims an answer about no file.
		//
		// Step C adds "built" to both arms where the double is that firmware, and the device
		// puts it after on_glass and before whatever the row carries next, which is what
		// splicing the head of each arm's tail buys: the identity tuple keeps its order. A
		// compiled row was built at boot, so it reports true and the knob cannot say otherwise.
		built := ""
		if o.LiveInstall {
			if a.Builtin { // a compiled row was built at boot, whatever a fixture says
				built = `,"built":true`
			} else {
				built = `,"built":` + tf(a.Built)
			}
		}
		ids := make([]string, 0, len(a.Secrets))
		for id := range a.Secrets {
			ids = append(ids, strconv.Quote(id))
		}
		slices.Sort(ids)
		sig, sigRole, held := o.sealWordsLocked(a)
		tail := built + sig + sigRole + held + "}"
		if a.Builtin {
			tail = built + fmt.Sprintf(`,"compiled":true,"reason":"%s"%s}`, jsonSafe(a.Why), sig)
		} else {
			tail = built + fmt.Sprintf(`,"geom_crc":%d,"code_crc":%d,"code_size":%d,"serial":%d,`+
				`"editor_crc":%d,"version":"%s","secrets":[%s]%s%s%s%s}`,
				a.GeomCRC, a.CodeCRC, a.CodeSize, a.Serial, editorCRC(a.Editor),
				jsonSafe(a.slotVersion()),
				strings.Join(ids, ","), sig, sigRole, held, paidWord(a.Paid))
		}
		rows = append(rows, fmt.Sprintf(
			`{"slug":%q,"title":%q,"slot":%d,"caps":%q,"period_ms":%d,"n_settings":%d,`+
				`"failed":%s,"walkable":%s,"on_glass":%s`,
			jsonSafe(a.Slug), jsonSafe(a.Title), slot, jsonSafe(capsNames(a.Caps)),
			a.Period, a.NSet, tf(a.Failed), tf(!a.Failed), tf(a.OnGlass))+tail)
		slot++
	}
	return strings.Join(rows, ",")
}

// editorCRC is the region's own checksum, computed the way the writer computes it: the
// CRC32 of the region bytes and nothing else. An app that ships no editor reports 0, which
// is the same answer the container gives and the one the hub's reader expects to see, since
// D37 says three zeros means "ships nothing" rather than "refuse".
func editorCRC(b []byte) uint32 {
	if len(b) == 0 {
		return 0
	}
	return crc32.ChecksumIEEE(b)
}

// ledgerJSONLocked formats h_status's "apps" array. It is the broker's pass line, so it
// lists every registered row INCLUDING the built-ins, which is why it walks allRowsLocked
// rather than the card tier. Grants come from the container's declaration, except on a
// failed row, where the broker revoked them at boot and the honest answer is empty.
//
// status is the app's own runtime line, not a state field: orb-B reports "" for all three
// built-ins, so the double reports "" unless a caller sets Status deliberately. A double
// that invented "ready" would teach a hub UI to render a word no device ever sends.
func (o *Orb) ledgerJSONLocked() string {
	var rows []string
	for _, a := range o.allRowsLocked() {
		grants := capsNames(a.Caps)
		faults := 0
		if a.Failed {
			grants, faults = "", 1
		}
		rows = append(rows, fmt.Sprintf(
			`{"slug":%q,"grants":[%s],"declared":[%s],"calls":0,"denials":0,`+
				`"denied_mask":0,"beat_ms":%d,"cfg_used":0,"faults":%d,"failed":%s,`+
				`"status":%q}`,
			jsonSafe(a.Slug), quotedList(grants), quotedList(capsNames(a.Caps)),
			a.Period, faults, tf(a.Failed), jsonSafe(a.Status)))
	}
	return "[" + strings.Join(rows, ",") + "]"
}

// tf spells a bool the way C's ternaries in the firmware's format strings do. %t would
// work here and is the wrong kind of clever two files from a parser that only ever sees
// true/false, so the spelling stays visible.
func tf(b bool) string {
	if b {
		return "true"
	}
	return "false"
}

func quotedList(csv string) string {
	if csv == "" {
		return ""
	}
	var out []string
	for _, p := range strings.Split(csv, ", ") {
		out = append(out, fmt.Sprintf("%q", p))
	}
	return strings.Join(out, ",")
}

// sealWordsLocked formats K1-3's three seal cells for one row exactly as
// apps_send_installed does: `sig` always, `sig_role` for a signed row alone, and `held`
// only for a row the load rule would not start. A built-in was never a container, so its
// word is the fixed "builtin" and it can be neither signed nor held.
//
// Two derivations are the device's own rather than a fixture's, and both are the point of
// carrying the words at all: a sealed row whose seal the boot rule does not allow to run
// reports `held` with that rule's sentence, and a card row with no recorded seal reports
// `legacy` — the state every orb this double stood in for before K1 was actually in.
// paidWord is the firmware's "paid" cell, present on a paid row alone.
func paidWord(paid bool) string {
	if paid {
		return `,"paid":true`
	}
	return ""
}

func (o *Orb) sealWordsLocked(a *CardApp) (sig, role, held string) {
	word, why := a.Sig, a.Held
	if a.Builtin {
		return `,"sig":"builtin"`, "", ""
	}
	if word == "" {
		word = "legacy"
	}
	if word == "dev" && !o.deviceLocked().DevMode {
		// orb_app_install_resolve_boot's ORB_LOAD_HELD_DEV: the row registers, the
		// module never starts, and the reason is the sentence below.
		word, why = "held", "needs developer mode"
	}
	if word == "signed" {
		r := a.SigRole
		if r != "release" {
			r = "app"
		}
		role = `,"sig_role":"` + r + `"`
	}
	if word == "held" {
		if why == "" {
			why = "no recorded signature check"
		}
		held = `,"held":"` + jsonSafe(why) + `"`
	}
	return `,"sig":"` + word + `"`, role, held
}

// AppInstallCodes is every code word orb_app_install.c records for a refused install
// (i6-1 §2), with the status h_apps_install answers when the refusal is decided before the
// copy. A 0 marks a kind decided only after the door has answered — the knob's outcome, a
// flash failure — which reaches a caller in the apps list's try_error and never in a reply.
// no_room is both: install_decide refuses before the copy (507), a full registry after it.
// confirm_busy is both too (F14): another card on the glass is refused before the knob card is
// promised (409, the OTA door's word); a card that beats the ask by a moment reaches try_error.
//
// The double answers every refusal through this table (installRefusalLocked), so the set
// here is the set it can answer; firmware_contract_test.go holds it equal to the C source.
// The double has no partition, no allocator and no flash, so it never reaches the
// no_app_storage, no_memory, bad_file, install_failed and flash arms by itself: they are
// listed because a test may file one with SetInstallRefusal and the reply must then be the
// firmware's shape.
var AppInstallCodes = map[string]int{
	"no_app_storage":          503,
	"not_found":               404,
	"bad_file":                422,
	"no_memory":               503,
	"same_version":            409,
	"signature":               403,
	"licence":                 403, // M1f: a paid app with no licence good for this orb
	"no_room":                 507,
	"install_failed":          500,
	"confirm_busy":            409,
	"downgrade_not_confirmed": 0,
	"changed_while_asking":    0, // F13: the file or the row moved while the knob was asked
	"flash":                   0,
}

// installRefusal is a refusal a test filed with SetInstallRefusal: the code word and the
// ladder's sentence. The zero value files nothing.
type installRefusal struct {
	code, why string
}

// installVerdict is one run of the K1 ladder over a card row: the refusal it reached
// before the copy (code and sentence, plus the verdict or the incoming stamp the reply
// carries beside them), or the knob card it raised and that card's outcome, or the seal an
// accepted install earns.
type installVerdict struct {
	code, why string // a refusal before the copy; "" when none
	verdict   string // code "signature": unsigned | damaged | tampered
	version   string // code "same_version": the incoming stamp

	ask      bool   // the knob card went up: the door answers confirming
	from, to string // the installed stamp and the incoming one, when ask
	// lateCode and lateWhy are a refusal reached after the door's decision: the knob card's
	// outcome (cancelled, timed out), or a filed refusal behind the card or behind the
	// copy. They reach the caller only through try_*: the door has already answered.
	lateCode, lateWhy string

	seal string // the seal an accepted install records
}

// jsonStr is one JSON string literal, escaped the way the firmware's json_put escapes its
// values (quote, backslash, control characters) and nothing more: a title with an accent
// travels as itself.
func jsonStr(s string) string {
	var b strings.Builder
	enc := json.NewEncoder(&b)
	enc.SetEscapeHTML(false)
	_ = enc.Encode(s)
	return strings.TrimSuffix(b.String(), "\n")
}

// installRefusalLocked files a refusal where the firmware files it — try_stem, try_why and
// try_error, the pair the hub reads off the next listing and the code beside it — and
// returns the reply h_apps_install sends for it, or status 0 for a kind only try_error
// carries. The body is orb_app_answer_reply's: error, stem, the one extra key the code
// carries (version for same_version, verdict for signature), then detail.
func (o *Orb) installRefusalLocked(stem, slug, code, why, extraKey, extraVal string) (int, string) {
	o.tryStem, o.tryStemWhy = slug, why
	o.tryStemCode = code
	status := AppInstallCodes[code]
	if status == 0 {
		return 0, ""
	}
	extra := ""
	if extraKey != "" {
		extra = `,"` + extraKey + `":` + jsonStr(extraVal)
	}
	return status, `{"error":` + jsonStr(code) + `,"stem":` + jsonStr(stem) + extra +
		`,"detail":` + jsonStr(why) + `}`
}

// SetInstallRefusal files a refusal every install reaches once the version order, the
// seal and the knob have passed, for the kinds the double cannot reach by itself (a
// settings table that would not unpack, a full dial, a flash write that failed): code is
// one of AppInstallCodes, why the ladder's sentence, and "" clears it. Where it lands is
// where the firmware's checks after the seal land: with no knob card it is the door's
// answer when its kind has a status (507 no_room, 422 bad_file, …); behind a knob card,
// or for a kind with no status (flash), the door has already answered and the refusal is
// in try_* only. An unknown code files install_failed, the firmware's default kind.
// same_version and signature are not filed here: the double reaches them from the row's
// stamps and from SetRefuseSignature, with the version or verdict each reply carries.
func (o *Orb) SetInstallRefusal(code, why string) {
	o.mu.Lock()
	defer o.mu.Unlock()
	if _, ok := AppInstallCodes[code]; code != "" && !ok {
		code = "install_failed"
	}
	o.installRefuse = installRefusal{code: code, why: why}
}

// serveAppInstall mirrors h_apps_install after F7 (i6-1): the door posts the job and
// answers with the job's first decision. A bad or missing id is a 400 and a running card
// job is a 409 rather than a 422 — the app may be perfectly installable and the answer is
// to wait for the first copy and reload. A refusal decided before the copy is the
// refusal's own status and code with the ladder's sentence (§4 of the i6-1 spec); the
// knob card going up is 200 confirming, and its outcome lands in try_* only, because the
// door has already answered; every check passed is 200 installing with "checked":true.
// The double decides at once, so it never answers the firmware's "checked":false (a job
// slower than the door's 3 s wait).
//
// Every post clears the last outcome first, as orb_app_install_post does before it queues
// — the busy answer included, since the firmware clears before orb_jobs_post refuses.
func (o *Orb) serveAppInstall(w http.ResponseWriter, r *http.Request) {
	stem := r.URL.Query().Get("id")
	if !sdNameOK(stem) {
		writeJSON(w, 400, noStemBody)
		return
	}
	o.mu.Lock()
	defer o.mu.Unlock()
	o.tryStem, o.tryStemWhy = "", ""
	o.tryStemCode = ""
	if o.Busy {
		writeJSON(w, 409, `{"error":"a card job is already running"}`)
		return
	}
	var row *CardApp
	for _, a := range o.apps {
		if a.Stem == stem {
			row = a
			break
		}
	}
	if row == nil {
		// open_verified_stem's walk found nothing by that name: nothing erased, and the
		// try pair names the stem the caller asked for, because there is no row to name.
		code, body := o.installRefusalLocked(stem, stem, "not_found", "no such app on the card", "", "")
		writeJSON(w, code, body)
		return
	}
	// K1-3's ladder, in the firmware's order: an identical version is refused BEFORE any
	// signature work (a reinstall of what the dial runs earns no check), the check comes
	// next, and the knob last — the owner decides with the seal known, and a refusal
	// costs no erase.
	v := o.installGateLocked(row)
	if v.code != "" {
		key, val := "", ""
		switch v.code {
		case "same_version":
			key, val = "version", v.version
		case "signature":
			key, val = "verdict", v.verdict
		}
		code, body := o.installRefusalLocked(stem, row.Slug, v.code, v.why, key, val)
		writeJSON(w, code, body)
		return
	}
	if v.ask {
		// The decision the door answers with is the card going up; what the hand did with
		// it is the job's to record. The double's hand answered inside the gate, so the
		// outcome is filed before the reply is written, which is the order a caller that
		// polls after the reply sees on the device too.
		reply := `{"state":"confirming","stem":` + jsonStr(stem) + `,"from":` + jsonStr(v.from) +
			`,"to":` + jsonStr(v.to) + `}`
		if v.lateCode != "" {
			o.installRefusalLocked(stem, row.Slug, v.lateCode, v.lateWhy, "", "")
		} else {
			o.landInstallLocked(row, stem, v.seal, r.URL.Query().Get("defer") == "1")
		}
		writeJSON(w, 200, reply)
		return
	}
	if v.lateCode != "" {
		// Every check passed and the copy began, so the door said installing; what failed
		// after that is the ledger's to say.
		o.installRefusalLocked(stem, row.Slug, v.lateCode, v.lateWhy, "", "")
	} else {
		o.landInstallLocked(row, stem, v.seal, r.URL.Query().Get("defer") == "1")
	}
	writeJSON(w, 200, `{"state":"installing","stem":`+jsonStr(stem)+`,"checked":true}`)
}

// landInstallLocked is the copy an accepted install makes: the seal and the slot's stamp,
// and the row's place in the live-landing and deferred-restart rules. The try pair stays
// empty — the post cleared it, and a success writes nothing there.
func (o *Orb) landInstallLocked(row *CardApp, stem, seal string, deferred bool) {
	if seal != "" {
		// The seal this install earned, and the slot's stamp, which moves with the copy
		// that went into it. Without the second half an installed row and the file on
		// the card could never disagree, which is the one state K1's order needs to see.
		row.Sig, row.SigRole = seal, "app"
		row.InstalledVersion = row.Version
	}
	// §63 on a step C double: the row this call replaces decides the whole answer. No row, or
	// a row that was not built, is a NEW app — it lands live, owes nothing even under
	// ?defer=1, and its load is what BuiltPolls keeps in flight. A row already built is an
	// update, whose card cannot be refilled under a live page: owed with defer, rebooted
	// without, exactly as the release before step C did.
	fresh := o.LiveInstall && (!row.Installed || !row.Built)
	row.Installed, row.Failed = true, row.Why != ""
	if fresh && !row.Failed {
		row.Built = o.BuiltPolls <= 0 && !o.BuiltForever
		if !row.Built {
			if o.loading == nil {
				o.loading = map[string]bool{}
			}
			o.loading[row.Slug] = true
		}
		return
	}
	if deferred && !o.NoDefer && !row.Failed && !slices.Contains(o.Owed, stem) {
		o.Owed = append(o.Owed, stem)
	}
}

// installGateLocked is orb_app_install's K1 ladder for one card row, in the firmware's
// order and in its words: the version order first (an identical reinstall costs no
// check), the seal check next, the knob next, so the owner answers the downgrade knowing the signature, and the
// checks a test filed with SetInstallRefusal last. The sentences are orb_app_install.c's verbatim — a hub test that reads one out of a reply
// or the ledger is testing the device's copywriting, and it breaks when this file invents
// its own.
//
// The double cannot run k1-1's checker, so the seal it records for an accepted install
// is the word the checker would have written for the fixture in front of it, and
// `RefuseSignature` is the verdict a test files for the one it wants refused. The app
// checker has three refusing verdicts (ORB_SIG_UNSIGNED, _DAMAGED, _TAMPERED): a key the
// orb does not trust is ORB_SIG_UNSIGNED to it, so "untrusted" and any word the double does
// not know read as unsigned. An unsigned trailer under developer mode is the interesting
// pair: the install is allowed and the row comes back `dev`, which is the seal the next
// boot holds when the mode is off again.
func (o *Orb) installGateLocked(a *CardApp) installVerdict {
	d := o.deviceLocked()
	var v installVerdict
	if a.Installed {
		// The left side is the SEAL's stamp: a K1 install records InstalledVersion when it
		// writes the seal, and a row without one is a pre-K1 install — a device that never
		// ran this gate is modelled by skipping it, not by comparing the row against the
		// file the same press just uploaded, which would refuse every pre-K1 reinstall as
		// identical to bytes it did not order.
		if installed, incoming := a.InstalledVersion, a.Version; installed != "" && incoming != "" {
			switch firmware.Order(installed, incoming) {
			case firmware.OrderIdentical:
				title := a.Title
				if title == "" {
					title = a.Slug
				}
				return installVerdict{code: "same_version", version: incoming,
					why: title + " " + incoming + " is already installed"}
			case firmware.OrderAsk:
				v.ask, v.from, v.to = true, installed, incoming // the knob answers below, after the check
			}
		}
	}
	switch d.RefuseSignature {
	case "":
		v.seal = "signed"
	case "damaged":
		return installVerdict{code: "signature", verdict: "damaged",
			why: "the app's signature block is damaged: the trailer's checksum does not match its bytes"}
	case "tampered":
		return installVerdict{code: "signature", verdict: "tampered",
			why: "the app's signature does not match it: the file changed after it was signed"}
	default: // "unsigned", "untrusted", and any other word: ORB_SIG_UNSIGNED
		if !d.DevMode {
			return installVerdict{code: "signature", verdict: "unsigned",
				why: "this app is not signed by a key this orb trusts; " +
					"turn on developer mode in Settings to install it"}
		}
		v.seal = "dev"
	}
	// The downgrade, if the order asked for one. A press allows it and logs it before
	// the act; a turn, a long press, and nobody at the glass all refuse.
	if v.ask {
		// The install ask is the same card K1's OTA route raises, and the slot says whether it can
		// go up at all: any card already on the glass — a held OTA, a pairing, a reset, or this
		// fixture filing "busy" — is refused BEFORE the door promises a card (F14), 409
		// confirm_busy with the firmware's sentence, as orb_confirm_would_busy refuses it there.
		// The firmware's narrow race (a card arriving between that probe and the ask: 200
		// confirming, then try_error confirm_busy) is not modelled: this gate holds o.mu
		// throughout, so no card can arrive in between. "hold" is the OTA route's own answer,
		// and this gate cannot wait for a knob it would wait under o.mu: the card is up for the
		// length of this call, and the answer is the one an orb with nobody standing at it
		// gives. ki-2 names this the omission.
		busy := installVerdict{code: "confirm_busy", why: "another question is on the orb's glass; try again"}
		if d.KnobAnswer == "busy" {
			return busy
		}
		title, body := appConfirmWords(a.InstalledVersion, a.Version,
			confirmKind(a.InstalledVersion, a.Version))
		if !o.confirmBeginLocked(title, body) {
			return busy
		}
		o.confirmEndLocked()
		switch d.KnobAnswer {
		case "press":
			d.Downlog = append(d.Downlog,
				"app "+a.Slug+" "+a.slotVersion()+" -> "+a.Version)
		default:
			v.lateCode, v.lateWhy = "downgrade_not_confirmed", "the older version was not allowed on the orb"
			return v
		}
	}
	if f := o.installRefuse; f.code != "" {
		if v.ask || AppInstallCodes[f.code] == 0 {
			v.lateCode, v.lateWhy = f.code, f.why
			return v
		}
		return installVerdict{code: f.code, why: f.why}
	}
	return v
}

// serveAppFace mirrors h_app_face, the glass door. The gates run in the firmware's
// order: id, then the name/busy/installed lookup, then fault, then walkable. The lookup is doorAppLocked's own first three arms and NOT its built-in
// refusal: h_app_face has no such gate, because the shell is a face like any other and
// parking on it is a legal thing to ask a dial. A double that refused it there would
// hide a state the real orb accepts, which is the drift this file's header is about.
// The double cannot boot, so the park is applied in place — the named row takes the
// glass and every other row loses it, which is exactly the ledger state a rebooted dial
// reports. A row already on the glass answers `parked` and changes nothing, the same
// no-reboot answer the firmware gives.
func (o *Orb) serveAppFace(w http.ResponseWriter, r *http.Request) {
	slug := appID(r)
	if slug == "" {
		writeJSON(w, 400, missingIDBody)
		return
	}
	o.mu.Lock()
	defer o.mu.Unlock()
	if !sdNameOK(slug) {
		writeJSON(w, 400, notUsableNameBody)
		return
	}
	if o.JobBusy {
		writeJSON(w, 409, doorBusyBody)
		return
	}
	a := o.apps[slug]
	if a == nil || !a.Installed {
		writeJSON(w, 404, notFoundBody)
		return
	}
	if a.Failed {
		writeJSON(w, 409, failedFaceBody)
		return
	}
	if a.NoIface {
		writeJSON(w, 409, noIfaceBody)
		return
	}
	if a.OnGlass {
		writeJSON(w, 200, fmt.Sprintf(`{"state":"parked","slug":%q}`, jsonSafe(slug)))
		return
	}
	for _, other := range o.apps {
		other.OnGlass = false
	}
	a.OnGlass = true
	writeJSON(w, 200, fmt.Sprintf(`{"state":"rebooting","slug":%q}`, jsonSafe(slug)))
}

// serveAppClear mirrors h_app_clear (7c9ff63), the third owner door. It skips
// door_open's gates on purpose: the row a caller needs here is a QUARANTINED built-in,
// which reads installed false after its two strikes, so door_open's NOT_FOUND and
// NOT_SUPPORTED arms would both refuse the one revival that does not wipe the owner's
// WiFi. The firmware reads one argument, answers its own sentences, and names the
// reboot in the success body rather than claiming it happened.
func (o *Orb) serveAppClear(w http.ResponseWriter, r *http.Request) {
	slug := appID(r)
	if slug == "" {
		writeJSON(w, 400, missingIDBody)
		return
	}
	o.mu.Lock()
	defer o.mu.Unlock()
	a := o.apps[slug]
	if a == nil {
		writeJSON(w, 404, notFoundBody)
		return
	}
	a.Failed = false
	a.Installed = true
	writeJSON(w, 200, fmt.Sprintf(`{"state":"cleared","slug":%q,"reboot":true}`, jsonSafe(slug)))
}

// serveAppCfg mirrors h_app_cfg: one declared setting written by id. The device
// also applies the manifest's type and range; the double keeps the value as text. A
// secret (§43) takes a JSON body {"value","header"}, and an empty value clears it.
func (o *Orb) serveAppCfg(w http.ResponseWriter, r *http.Request) {
	slug, key := appID(r), r.URL.Query().Get("key")
	if slug == "" || key == "" {
		writeJSON(w, 400, `{"error":"id and key are required"}`)
		return
	}
	var sec struct{ Value, Header string }
	_, isSecret := o.secretHost(slug, key)
	if isSecret && r.ContentLength > 0 {
		body, ok := readBoundedBody(w, r, cfgBodyMax)
		if !ok {
			return
		}
		if json.Unmarshal(body, &sec) != nil {
			writeJSON(w, 400, `{"error":"no escapes"}`)
			return
		}
	} else {
		sec.Value, sec.Header = r.URL.Query().Get("value"), r.URL.Query().Get("header")
	}
	o.mu.Lock()
	defer o.mu.Unlock()
	a := o.apps[slug]
	if a == nil {
		writeJSON(w, 404, `{"error":"no such app"}`)
		return
	}
	if _, ok := a.Secrets[key]; !ok && a.CfgKeys != nil && !slices.Contains(a.CfgKeys, key) {
		writeJSON(w, 404, `{"error":"the app declares no such setting"}`)
		return
	}
	if a.Cfg == nil {
		a.Cfg = map[string]string{}
	}
	if isSecret {
		if sec.Value == "" {
			delete(a.Cfg, key)
			delete(a.Cfg, key+"\x00hdr")
		} else {
			a.Cfg[key], a.Cfg[key+"\x00hdr"] = sec.Value, sec.Header
		}
	} else {
		a.Cfg[key] = sec.Value
	}
	writeJSON(w, 200, fmt.Sprintf(`{"state":"set","slug":%q,"key":%q}`, jsonSafe(slug), jsonSafe(key)))
}

// cfgBodyMax bounds a secret's JSON body, as h_app_cfg does.
const cfgBodyMax = 256

func (o *Orb) secretHost(slug, key string) (string, bool) {
	o.mu.Lock()
	defer o.mu.Unlock()
	a := o.apps[slug]
	if a == nil {
		return "", false
	}
	h, ok := a.Secrets[key]
	return h, ok
}

// serveAppCfgGet mirrors h_app_cfg_get. A secret answers its host, whether it is set,
// its header and its last four characters, and never its value.
func (o *Orb) serveAppCfgGet(w http.ResponseWriter, r *http.Request) {
	slug, key := appID(r), r.URL.Query().Get("key")
	if slug == "" || key == "" {
		writeJSON(w, 400, `{"error":"id and key are required"}`)
		return
	}
	o.mu.Lock()
	defer o.mu.Unlock()
	a := o.apps[slug]
	host, secret := "", false
	if a != nil {
		host, secret = a.Secrets[key]
	}
	switch {
	case a == nil || (!secret && a.CfgKeys != nil && !slices.Contains(a.CfgKeys, key)):
		writeJSON(w, 404, `{"error":"no such app or setting"}`)
	case secret:
		v, hdr := a.Cfg[key], a.Cfg[key+"\x00hdr"]
		if hdr == "" {
			hdr = "x-api-key"
		}
		tail := ""
		if len(v) >= 4 {
			tail = v[len(v)-4:]
		}
		if v == "" {
			hdr = ""
		}
		writeJSON(w, 200, fmt.Sprintf(`{"slug":%q,"key":%q,"type":"secret","host":%q,"set":%t,"header":%q,"tail":%q}`,
			jsonSafe(slug), jsonSafe(key), host, v != "", hdr, tail))
	default:
		writeJSON(w, 200, fmt.Sprintf(`{"slug":%q,"key":%q,"value":%q}`, jsonSafe(slug), jsonSafe(key), a.Cfg[key]))
	}
}

// serveAppSettings mirrors h_app_settings (app-platform-plan §57): the app's schema as
// its container carried it, and every value now. A secret answers whether it is set and
// its last four characters, never itself; a value nobody wrote answers its default.
func (o *Orb) serveAppSettings(w http.ResponseWriter, r *http.Request) {
	slug := appID(r)
	if slug == "" {
		writeJSON(w, 400, `{"error":"id is required"}`)
		return
	}
	o.mu.Lock()
	defer o.mu.Unlock()
	a := o.apps[slug]
	if a == nil || !a.Installed {
		writeJSON(w, 404, `{"error":"no such app"}`)
		return
	}
	schema := a.Schema
	if schema == "" {
		schema = "[]"
	}
	var entries []map[string]any
	_ = json.Unmarshal([]byte(schema), &entries)
	values := map[string]any{}
	for _, e := range entries {
		id, _ := e["id"].(string)
		switch e["type"] {
		case "secret":
			v, hdr := a.Cfg[id], a.Cfg[id+"\x00hdr"]
			tail := ""
			if len(v) >= 4 {
				tail = v[len(v)-4:]
			}
			if v == "" {
				hdr = ""
			} else if hdr == "" {
				hdr = "x-api-key"
			}
			values[id] = map[string]any{"set": v != "", "tail": tail, "host": a.Secrets[id], "header": hdr}
		case "text", "place":
			if v, ok := a.Cfg[id]; ok {
				values[id] = v
			} else {
				values[id], _ = e["default"].(string)
			}
		default:
			if v, ok := a.Cfg[id]; ok {
				n, _ := strconv.Atoi(v)
				values[id] = n
			} else {
				values[id] = e["default"]
			}
		}
	}
	vb, _ := json.Marshal(values)
	writeJSON(w, 200, fmt.Sprintf(`{"slug":%q,"title":%q,"dist":"km","settings":%s,"values":%s}`,
		jsonSafe(slug), jsonSafe(a.Title), schema, vb))
}

// serveAppUninstall mirrors h_app_uninstall. Uninstalling the row on the glass is the
// INVALID_STATE the firmware refuses: the carousel cannot walk out of an app it is showing,
// so the caller has to leave it first. The double clears the install rather than the card
// row, matching the device — the staged container stays where it is and can go back in.
func (o *Orb) serveAppUninstall(w http.ResponseWriter, r *http.Request) {
	slug := appID(r)
	if slug == "" {
		writeJSON(w, 400, missingIDBody)
		return
	}
	o.mu.Lock()
	defer o.mu.Unlock()
	a, code, body := o.doorAppLocked(slug)
	if a == nil {
		writeJSON(w, code, body)
		return
	}
	// D38: an app on the glass is uninstallable — the device homes the dial first and
	// carries on once the switch lands. The double has no poll to wait on, so it homes
	// in place.
	a.OnGlass = false
	if o.UninstallSticks {
		writeJSON(w, 409, uninstallHoldBody)
		return
	}
	a.Installed = false
	// Uninstall is a full forget (D52): settings and secrets go with the row.
	a.Cfg = nil
	writeJSON(w, 200, fmt.Sprintf(`{"state":"uninstalled","slug":%q}`, jsonSafe(slug)))
}

// serveAppUpload mirrors h_app_upload: 411 with no declared length, 413 refused on the
// declared length before a byte is read, 409 against a concurrent upload, and the
// destination taken from the container's own header rather than any caller-supplied name.
// A duplicate on the same slug follows the firmware's byte-identical rule (bench F3): an
// identical re-send answers 200 unchanged with nothing written, a differing file is refused
// 409 without ?overwrite=1 and replaces with it. A theme container is named rather than
// miscalled — the two magics differ on purpose. The double reads the header words it needs
// and stops there: it does not check the geometry CRC, so a test that needs a CRC refusal
// needs a real orb.
func (o *Orb) serveAppUpload(w http.ResponseWriter, r *http.Request) {
	if r.ContentLength < 0 {
		writeJSON(w, 411, `{"error":"Content-Length required"}`)
		return
	}
	if r.ContentLength > appUploadMa {
		writeJSON(w, 413, fmt.Sprintf(`{"error":"too large","max":%d}`, appUploadMa))
		return
	}
	body, ok := readBoundedBody(w, r, appUploadMa)
	if !ok {
		return
	}
	o.mu.Lock()
	defer o.mu.Unlock()
	if o.Busy {
		writeJSON(w, 409, `{"error":"an upload is already in progress"}`)
		return
	}
	if len(body) < appHdrWords*4 {
		writeJSON(w, 422, `{"error":"rejected","detail":"shorter than the header"}`)
		return
	}
	hdr := make([]uint32, appHdrWords)
	for i := range hdr {
		hdr[i] = binary.LittleEndian.Uint32(body[i*4:])
	}
	switch hdr[0] {
	case appThemeMgc:
		writeJSON(w, 422, `{"error":"rejected","detail":"that is a theme container"}`)
		return
	case appMagic:
	default:
		writeJSON(w, 422, `{"error":"rejected","detail":"not a valid app file"}`)
		return
	}
	slug := headerField(body, wSlug, slugBytes)
	if !sdNameOK(slug) {
		writeJSON(w, 422, `{"error":"rejected","detail":"the header names no usable app"}`)
		return
	}
	prev := o.apps[slug]
	// The upload door's byte-identical rule, following the firmware (bench F3): a
	// container already on the card is "unchanged" only when its bytes match to the
	// bit, not when its header merely shares a stamp. The double cannot read the card,
	// so it keeps the SHA-256 of the bytes last stored under this slug and compares
	// that. An identical re-send is accepted with no overwrite — exactly the firmware's
	// ORB_APP_UPLOAD_KEPT — while a differing same-slug file is refused without
	// overwrite and replaces with it. (Today's firmware never refused an identical
	// re-send; this double used to, so this also closes that divergence.)
	sum := sha256.Sum256(body)
	if prev != nil && prev.Stem != "" {
		if prev.sha == sum {
			writeJSON(w, 200, fmt.Sprintf(`{"state":"stored","bytes":%d,"unchanged":true}`, len(body)))
			return
		}
		if r.URL.Query().Get("overwrite") != "1" {
			writeJSON(w, 409, `{"error":"a different app with that name is already on the card",`+
				`"overwrite":false}`)
			return
		}
	}
	up := CardApp{Stem: slug, Slug: slug, Title: headerField(body, wTitle, titleBytes),
		AppID: hdr[wAppID], Caps: hdr[wCaps], Serial: hdr[wSerial], Period: hdr[wPeriodMs],
		NSet: hdr[wNSettings], ArtSz: hdr[wArtSize], Bytes: uint32(len(body)),
		Version: headerField(body, wVersion, versionBytes), Editor: uploadedEditor(body),
		sha: sum}
	if prev != nil {
		// A card write replaces the FILE and leaves the slot alone: the dial keeps
		// running what it installed, which is the whole reason K1's order has two sides
		// to read. An upload that silently uninstalled its own app would make the
		// identical version unrefusable through the door that installs it.
		up.Installed, up.InstalledVersion, up.Built = prev.Installed, prev.InstalledVersion, prev.Built
		up.Failed, up.OnGlass = prev.Failed, prev.OnGlass
		up.Sig, up.SigRole, up.Held = prev.Sig, prev.SigRole, prev.Held
		*prev = up
	} else {
		o.apps[slug] = &up
		o.appsOrder = append(o.appsOrder, slug)
	}
	// h_app_upload writes the container INTO the volume — /sd/apps/<slug>.orbapp, the
	// ("orb","apps") source's own directory — so a device that took an upload answers
	// /api/v1/sd/ls with the file and /api/v1/sd/rm can erase it. A double that kept the
	// row only in its app map made the file manager's view of a hub-pushed app a lie, and
	// the Apps face's Remove-from-card door untestable.
	o.fm.ensureStoreDirs()
	o.fm.files["apps/"+slug+".orbapp"] = int64(len(body))
	writeJSON(w, 200, fmt.Sprintf(`{"state":"stored","bytes":%d}`, len(body)))
}

// uploadedEditor is the editor region an uploaded container carries, by its own header's
// offset, size and checksum, as the device streams it from the card; nil for none, or for a
// triple that does not land on bytes matching its checksum.
func uploadedEditor(body []byte) []byte {
	if len(body) < (wEditorCrc+1)*4 {
		return nil
	}
	off := binary.LittleEndian.Uint32(body[wEditorOff*4:])
	n := binary.LittleEndian.Uint32(body[wEditorSz*4:])
	sum := binary.LittleEndian.Uint32(body[wEditorCrc*4:])
	if n == 0 || uint64(off)+uint64(n) > uint64(len(body)) {
		return nil
	}
	region := body[off : off+n]
	if crc32.ChecksumIEEE(region) != sum {
		return nil
	}
	return append([]byte(nil), region...)
}

// headerField lifts a fixed-width NUL-padded header string out of a raw container body.
func headerField(body []byte, word, width int) string {
	start := word * 4
	if start+width > len(body) {
		return ""
	}
	return strings.TrimRight(string(body[start:start+width]), "\x00")
}

// BuildAppContainer writes a minimal container the double will accept, so a hub test can
// exercise the upload path without a fixture binary checked into the repo. It is the
// writer's mirror in the same sense the header words are: the field positions come from the
// same enum, and only the fields the double reads are filled in.
func BuildAppContainer(slug, title string, caps, periodMs, serial uint32) []byte {
	body := make([]byte, appHdrWords*4+32)
	binary.LittleEndian.PutUint32(body[0:], appMagic)
	binary.LittleEndian.PutUint32(body[4:], 1) // ORBAPP_FORMAT
	binary.LittleEndian.PutUint32(body[8:], 1) // ORBAPP_GEOM_ABI
	binary.LittleEndian.PutUint32(body[wSerial*4:], serial)
	binary.LittleEndian.PutUint32(body[wAppID*4:], 0x5A000001)
	binary.LittleEndian.PutUint32(body[wPeriodMs*4:], periodMs)
	binary.LittleEndian.PutUint32(body[wCaps*4:], caps)
	copy(body[wSlug*4:], slug)
	copy(body[wTitle*4:], title)
	return body
}

// serveAppEditor answers GET /api/v1/apps/editor?id=<stem> the way h_app_editor
// does (orb_net.c): the raw region as application/octet-stream, no JSON envelope,
// and the device's own sentence as the 404 body when a row ships no editor. The
// double checks no CRC — the hub verifies the archive once it lands, and the
// device's checksum test is host_orbapp's, over the writer's own bytes.
func (o *Orb) serveAppEditor(w http.ResponseWriter, r *http.Request) {
	stem := strings.TrimSpace(r.URL.Query().Get("id"))
	o.mu.Lock()
	defer o.mu.Unlock()
	o.calls = append(o.calls, "GET /api/v1/apps/editor?id="+stem)
	if stem == "" {
		writeJSON(w, 400, `{"error":"id is missing"}`)
		return
	}
	if !o.Mounted {
		writeJSON(w, 404, `{"error":"no card in the socket"}`)
		return
	}
	row := o.apps[stem]
	// The card tier and the flash row are the same registry here, as they are on a
	// device: the region lives in the card file, so a row with no Editor answers
	// the way a board would for an app that ships none.
	if row == nil || row.Stem == "" {
		writeJSON(w, 404, `{"error":"no such app on the card"}`)
		return
	}
	if len(row.Editor) == 0 {
		writeJSON(w, 404, `{"error":"this app ships no editor"}`)
		return
	}
	w.Header().Set("Content-Type", "application/octet-stream")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Content-Length", fmt.Sprintf("%d", len(row.Editor)))
	w.WriteHeader(200)
	_, _ = w.Write(row.Editor)
}
