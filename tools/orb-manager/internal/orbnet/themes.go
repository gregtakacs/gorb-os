package orbnet

import (
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"hash/crc32"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"strconv"
	"strings"
)

// ErrTornPreview marks a 200 whose body ran short of the plane it declares. It is a
// sentinel rather than a sentence because the condition is recoverable by asking
// again — the shortfall comes from contention on the device's one-task httpd, not
// from the theme — and because the caller must be able to tell it apart from a
// timeout or an unreachable orb without matching on message text.
var ErrTornPreview = errors.New("torn preview plane")

// The device-side THEME API, in one place: what main/net/orb_net.c registers, and
// nothing invented. FORMAT 2 (docs/history/theme-identity-plan.md) settled what identifies a
// theme, and FORMAT 3 carries those two halves unchanged:
//
//   - the NAME is the theme's one identifier. It lives inside the container's
//     header, the owner set it when they baked the file, and it is what a human
//     reads, labels and searches by.
//   - the ID is theme_id(name): hex(sha256(name))[:12], the stem main/art/orb_theme.c
//     files the card under. It is derived, never typed, and it is the ONLY way a
//     caller may address a card file. orb_theme_resolve_id() finds the file by
//     walking the directory and re-verifying the header name, so a crafted id can
//     select nothing that is not a real, loadable file.
//
// So store and delete carry ?id=, exactly as h_bundle_install and h_theme_del read
// them, and an upload carries no name at all: the bytes carry it and
// orb_theme_upload_end() decides where they land. The only client-controlled upload
// decision is ?overwrite=1, which governs whether a verified file may replace a
// DIFFERENT theme already filed under the same name.
//
// NAMING TRAP, which is why this comment is here: this `id` is a THEME id. The orb's
// own device identity is a different `id` and must arrive as its own parameter. A
// reader who assumes the two are the same will build a client that addresses an orb
// by a theme.

// ThemeEntry is one row of GET /api/v1/sd's "themes" array, as h_sd formats it from
// orb_theme_scan. Name and ID are the same theme seen two ways — the label, and the
// handle every later request must come back with. Why is the reason a row is not
// loadable when OK is false, and since §31 it can be the projection's own refusal
// sentence ("...made for a different panel"): the orb ran this bundle's clock
// against its own panel to answer. The hub's Store button gates on this field —
// validity was always the target orb's answer, never the file's self-report.
// Changed is the card holding bytes newer than the installed slot's, which is the
// one thing the active tag cannot say on its own: an overwrite leaves the name, and
// therefore the id, alone, so a row can read active while the card underneath it has
// moved.
type ThemeEntry struct {
	Name string `json:"name"`
	ID   string `json:"id"`
	// App is the stem's first token — the owning app — even on a row whose header
	// never got read. It is what the hub's card groups by, and what the device's
	// own picker filters on. "" only on a device too old to answer it.
	App    string `json:"app"`
	Why    string `json:"why"`
	Bytes  uint32 `json:"bytes"`
	Serial uint32 `json:"serial"`
	// Baked is when the card file was baked, in Unix seconds, from its header's word 10;
	// 0 for a file whose baker did not stamp it, or from firmware that does not report it.
	Baked   uint32 `json:"baked"`
	OK      bool   `json:"ok"`
	Active  bool   `json:"active"`
	Changed bool   `json:"changed"`
	// Stored is this file's row witness that a copy sits in the single flash slot
	// the dial draws (h_sd's "stored"). Migration 1 retired the A/B pair and with
	// it the second press: one press of store IS the theme change, and this bool is
	// what tells the caller the copy landed — the door acks the queue, not the write.
	Stored bool `json:"stored"`
	// Chosen is this file being its app's choice (theme-cache-plan C6): the theme the app
	// wears whether its copy is in the flash pool (Stored) or, evicted, on the card only —
	// it comes back from the card the next time the app opens. False on older firmware,
	// which kept every app's theme in the pool and said so with Stored alone.
	Chosen bool `json:"chosen"`
	// Design is the app design's size in bytes after the banks (D43 P7): non-zero means
	// the theme can be reopened in its editor; 0 on a design-less theme or an older orb.
	Design uint32 `json:"design"`
}

// ThemeList is the part of h_sd's reply the card needs. Active is the installed
// theme's NAME, not its id, because it is the sentence the operator reads; Source is
// the firmware's own word for what the glass is drawing ("slot" or "none"). TryID and
// StagedID name by id, because they are 12 hex and the row they belong to carries the
// same 12 hex. Themes is an empty list rather than nil: the client takes .length on
// it, and null has none.
type ThemeList struct {
	Mounted   bool   `json:"mounted"`
	Card      string `json:"card"`
	Uploading bool   `json:"uploading"`
	// JobBusy mirrors orb_jobs_busy: a queued or running theme job. The store and
	// flip doors ack the queue, so this is the only witness that separates "the
	// copy is happening" from "the press went nowhere" while a job is in flight.
	JobBusy bool `json:"job_busy"`
	// JobStage names the running store's stage — "checking", "parking", "making room",
	// "storing", "rebooting", or "" — with that stage's byte counts, so the hub can give
	// each its own step row. Older firmware omits all three, and the zero values read as
	// "no stage said".
	JobStage string `json:"job_stage"`
	JobDone  uint32 `json:"job_done"`
	JobTotal uint32 `json:"job_total"`

	TotalMB   uint32 `json:"total_mb"`
	FreeMB    uint32 `json:"free_mb"`
	Source    string `json:"source"`
	Active    string `json:"active"`
	CardCount int    `json:"card_count"`
	// Listed is false when the orb did not read the card for this answer (an upload or a store
	// owned it, or the walk failed; firmware v1.9.10+, with Retry-After): card_count is then 0
	// without the card being empty. nil on older firmware, which always walked. See Unread.
	Listed *bool  `json:"listed,omitempty"`
	TryID  string `json:"try_id"`
	TryWhy string `json:"try_why"`
	// StagedID/StagedWhy are Migration 1's torn-store witness: a store whose pixels
	// reached the slot and whose header never did. Boot draws the base face beside
	// it and one re-store clears it (orb_theme_staged_*). The damage-reporting pair
	// it replaces is retired with the A/B choice: one slot leaves no rotted other
	// half to explain.
	StagedID  string       `json:"staged_id"`
	StagedWhy string       `json:"staged_why"`
	Themes    []ThemeEntry `json:"themes"`
	// Absent names each app whose theme is missing and why (theme-cache-plan, 2026-11-09):
	// no card, its file deleted from the card, a copy back that failed, or a theme stored by
	// older firmware that must be sent again. Empty on older firmware.
	Absent []ThemeAbsent `json:"absent"`
}

// ThemeAbsent is one app's missing theme: Brief is the dial row's few words, Why the
// sentence the Themes page shows.
type ThemeAbsent struct {
	App   string `json:"app"`
	Brief string `json:"brief"`
	Why   string `json:"why"`
}

// ThemeIDHex is ORB_THEME_ID_HEX: the length of the identity tail of a card stem.
const ThemeIDHex = 12

// ThemeStemMax is ORB_THEME_HANDLE_MAX == ORB_SD_NAME_MAX: the length ceiling of a
// whole card stem — slug, token, and the hex tail that carries the identity.
const ThemeStemMax = 55

// slugRe is the one slug rule orb_bundle_slug_rule() applies to a section's owner:
// lowercase a-z 0-9 _, 1..23 bytes. The stem's first token must answer to it.
var slugRe = regexp.MustCompile(`^[a-z0-9_]{1,23}$`)

// hexTailRe is the stem's identity half: exactly 12 lowercase hex.
var hexTailRe = regexp.MustCompile(`^[0-9a-f]{12}$`)

// CheckThemeID reports whether id is a card stem this device could have issued.
// It mirrors orb_theme_id_ok() in main/art/orb_theme.c: the whole stem inside the
// one FATFS name rule (orb_sd_name_ok's charset), a legal slug before the first
// '-', a tail of exactly 12 lowercase hex after the last, and a token between
// them that is non-empty and carries no dot. The token is NOT recomputed from
// any name: per-app theming made it decoration, and a hand rename that keeps the
// slug and the hex keeps the theme addressable — so this checks the SHAPE and
// the device re-checks the HASH against the file's own header. '/' and "../" all
// fail here, before the card is dialled; the device checks it again on resolve.
func CheckThemeID(id string) error {
	if err := checkCardName(id); err == nil && slugRe.MatchString(stemSlug(id)) {
		tok := stemToken(id)
		if tok != "" && !strings.ContainsRune(tok, '.') && hexTailRe.MatchString(stemHex(id)) {
			return nil
		}
	}
	return fmt.Errorf("orbnet: %q is not a theme id: it must be \"<slug>-<token>-<12 hex>\", the compound stem the device issued for a theme it is holding", id)
}

// checkCardName is orb_sd_name_ok: 1..55 bytes of [A-Za-z0-9._-], no leading dot.
func checkCardName(name string) error {
	if name == "" || len(name) > ThemeStemMax || name[0] == '.' {
		return fmt.Errorf("orbnet: %q is not one FATFS name", name)
	}
	for i := 0; i < len(name); i++ {
		c := name[i]
		if !(c >= 'A' && c <= 'Z' || c >= 'a' && c <= 'z' || c >= '0' && c <= '9' ||
			c == '.' || c == '_' || c == '-') {
			return fmt.Errorf("orbnet: %q carries byte %d, outside the card name rule", name, c)
		}
	}
	return nil
}

// StemSlug, StemToken, StemHex split a card stem the way the device does: slug up
// to the first '-', hex after the last, token in between. Empty when the stem has
// no '-'; a stem that must not be empty goes through CheckThemeID first.
func StemParts(stem string) (slug, token, hexTail string) {
	f := strings.IndexByte(stem, '-')
	l := strings.LastIndexByte(stem, '-')
	if f < 0 || l <= f {
		return "", "", ""
	}
	return stem[:f], stem[f+1 : l], stem[l+1:]
}

func stemSlug(stem string) string  { s, _, _ := StemParts(stem); return s }
func stemToken(stem string) string { _, t, _ := StemParts(stem); return t }
func stemHex(stem string) string   { _, _, h := StemParts(stem); return h }

// NameToken is the sanitizer theme_name_token() in main/art/orb_theme.c and
// name_token() in tools/orbtheme.py mirror byte for byte: lowercase ASCII letters
// and digits, every other byte a separator, runs collapsed to one '-', leading and
// trailing separators dropped, cut at 24 so the pair around it always fits the
// 55-byte stem. A name with nothing legible in it yields "theme".
func NameToken(name string) string {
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

// ThemeIDOf is the firmware's theme_stem() and tools/orbtheme.py's card_stem(): the
// compound card stem the device files (slug, name) under — slug, the name sanitized
// into a token, and hex(sha256(slug/name))[:12] over the UTF-8 pair, never over the
// padded NAME_MAX array. Use it to show an operator where a file will land, and to
// check a row's stem against the name beside it — never to build a card path, and
// never to address a theme the device has not listed. An empty slug or name is
// refused for the firmware's own reason: a nameless theme hashes to a constant.
func ThemeIDOf(slug, name string) (string, error) {
	if err := CheckThemeName(name); err != nil {
		return "", err
	}
	if !slugRe.MatchString(slug) {
		return "", fmt.Errorf("orbnet: theme slug %q is not lowercase a-z 0-9 _ of 1..23 chars", slug)
	}
	d := sha256.Sum256([]byte(slug + "/" + name))
	id := hex.EncodeToString(d[:])[:ThemeIDHex]
	return slug + "-" + NameToken(name) + "-" + id, nil
}

// ThemeIDHexOf returns just the identity tail of ThemeIDOf — the 12 hex the device
// hashes from the pair, for callers that need the id without the filename.
func ThemeIDHexOf(slug, name string) (string, error) {
	if err := CheckThemeName(name); err != nil {
		return "", err
	}
	if !slugRe.MatchString(slug) {
		return "", fmt.Errorf("orbnet: theme slug %q is not lowercase a-z 0-9 _ of 1..23 chars", slug)
	}
	d := sha256.Sum256([]byte(slug + "/" + name))
	return hex.EncodeToString(d[:])[:ThemeIDHex], nil
}

// ThemeNameMax is ORB_THEME_NAME_MAX - 1 from main/art/orb_theme.h: the name field is
// 56 bytes and the last is the NUL the C reader stops at, so 55 bytes is the longest
// name that survives the trip. The unit is BYTES, not characters — "Mirage — Gold" is
// 15 characters and 17 bytes, and cutting by characters is the bug that once made the
// printed card id hash a different string than the header stored.
const ThemeNameMax = 55

// CheckThemeName reports whether name is a theme name the device can hold. It mirrors
// the two canonical rules and invents nothing: tools/orbtheme.py's _setword refuses
// over 55 UTF-8 bytes rather than truncate, because the stored name IS the identity
// and half of it would hash to a card its owner never named; the studio's nameOk adds
// the embedded-NUL refusal, because the reader would stop early and the tail of the
// name would silently not be the name. FORMAT 1's ASCII slug charset is gone on
// purpose: a name is now free text, and "Ünit ☃" is a legal name that the old rule
// would have refused.
func CheckThemeName(name string) error {
	if name == "" {
		return fmt.Errorf("orbnet: a theme must be named: the card files a theme by sha256(name)[:12] and refuses a container with no name in it")
	}
	if len(name) > ThemeNameMax {
		return fmt.Errorf("orbnet: theme name %q is %d UTF-8 bytes; the header holds at most %d", name, len(name), ThemeNameMax)
	}
	for i := 0; i < len(name); i++ {
		if name[i] == 0 {
			return fmt.Errorf("orbnet: theme name %q holds a NUL at byte %d; the device would read the name as ending there", name, i)
		}
	}
	return nil
}

// ThemeList fetches GET /api/v1/sd.
func (c *Client) ThemeList(ip string) (*ThemeList, error) {
	raw, err := c.deviceGet(ip, "/api/v1/sd")
	if err != nil {
		return nil, err
	}
	var l ThemeList
	if err := json.Unmarshal(raw, &l); err != nil {
		return nil, fmt.Errorf("orbnet: %s sent a theme list that is not JSON: %w", ip, err)
	}
	if l.Themes == nil {
		l.Themes = []ThemeEntry{}
	}
	return &l, nil
}

// ThemeStore queues POST /api/v1/sd/bundle?id= — Migration 1's one store door
// (orb_theme_post_bundle), the only route to a card theme now the FORMAT 2 install door
// is gone. The id is the one that row came back with: a caller cannot name a card file,
// and h_bundle_install answers 400 before the card is touched if it is not 12 lowercase
// hex. A nil error means the store job was queued. The door acks reboot:none (owner,
// 2026-11-09): the store chooses the theme for its app without a reboot, and the app wears
// it the next time it opens. The row's chosen witness is where the landing shows (stored
// on older firmware, which acked reboot:automatic); the try witness is where a refusal lands.
func (c *Client) ThemeStore(ip, id string) (json.RawMessage, error) {
	if err := CheckThemeID(id); err != nil {
		return nil, err
	}
	return c.devicePost(ip, "/api/v1/sd/bundle?id="+url.QueryEscape(id), nil, "")
}

// ThemeDelete removes a theme from the card by id. It is the only theme call that is
// not a queued job, so its reply is the outcome. Deleting by name is not available:
// the name is free text, and only an id selects one file for certain.
//
// next names the theme the caller proposes to wear in its place (§63): the delete of a
// worn theme otherwise lets the app go bare. An empty next asks for no replacement. An
// invalid one is dropped rather than refused — the caller asked for the delete, and the
// firmware's own door ignores a next it cannot read, so a hub that named a bad one would
// only lose the proposal twice over.
func (c *Client) ThemeDelete(ip, id, next string) (json.RawMessage, error) {
	if err := CheckThemeID(id); err != nil {
		return nil, err
	}
	route := "/api/v1/sd/delete?id=" + url.QueryEscape(id)
	if CheckThemeID(next) == nil {
		route += "&next=" + url.QueryEscape(next)
	}
	return c.devicePost(ip, route, nil, "")
}

// ThemeDesign fetches the app design a card theme carries after its banks (D43 P7):
// GET /api/v1/sd/design?id=<stem>. The device sends the header's size and CRC ahead of
// the chunked bytes (X-Design-Size, X-Design-Crc), so a torn or damaged read is named
// here rather than handed to the editor. A refusal comes back with the device's own
// sentence and its status (404: the theme carries none).
func (c *Client) ThemeDesign(ip, id string) ([]byte, int, error) {
	if err := CheckThemeID(id); err != nil {
		return nil, 0, err
	}
	req, err := http.NewRequest(http.MethodGet, c.url(ip, "/api/v1/sd/design?id="+url.QueryEscape(id)), nil)
	if err != nil {
		return nil, 0, err
	}
	resp, err := c.h.Do(req)
	if err != nil {
		return nil, 0, fmt.Errorf("orbnet: %s unreachable: %w", ip, err)
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, MaxThemeUpload+1))
	if err != nil {
		return nil, resp.StatusCode, fmt.Errorf("orbnet: reading the design from %s: %w", ip, err)
	}
	if resp.StatusCode != http.StatusOK {
		var e struct {
			Error string `json:"error"`
		}
		if json.Unmarshal(body, &e) == nil && e.Error != "" {
			return nil, resp.StatusCode, errors.New(e.Error)
		}
		return nil, resp.StatusCode, fmt.Errorf("orbnet: %s answered %d for the design", ip, resp.StatusCode)
	}
	want, err1 := strconv.ParseUint(resp.Header.Get("X-Design-Size"), 10, 32)
	sum, err2 := strconv.ParseUint(resp.Header.Get("X-Design-Crc"), 16, 32)
	if err1 != nil || err2 != nil {
		return nil, resp.StatusCode, fmt.Errorf("orbnet: %s sent a design without its size and checksum", ip)
	}
	if uint64(len(body)) != want {
		return nil, resp.StatusCode, fmt.Errorf("orbnet: %s sent %d B of a %d B design — the read was cut short, try again", ip, len(body), want)
	}
	if uint64(crc32.ChecksumIEEE(body)) != sum {
		return nil, resp.StatusCode, fmt.Errorf("orbnet: this theme's design is damaged — it cannot be reopened")
	}
	return body, resp.StatusCode, nil
}

// ThemePreview fetches one theme's preview plane from the card. The device answers
// GET /api/v1/sd/preview?id=<stem> with [u16 w LE][u16 h LE][w*h*2 B RGB565 LE] at
// 200, or with a small JSON refusal. The bytes pass through unexamined — the rule of
// this whole module — and the status rides back with them, because an absent preview
// is the design's quiet 404 (docs/history/theme-preview-plan.md §1): not an error to dress
// up, and a caller that draws pictures simply draws nothing. A non-nil error means
// the dial itself failed, which the caller does report.
func (c *Client) ThemePreview(ip, id string) ([]byte, int, error) {
	if err := CheckThemeID(id); err != nil {
		return nil, 0, err
	}
	// §60: enc=z asks for a deflated preview as it lies (~100 KB, not 434 KB); an orb that
	// predates it ignores the word and answers the plain plane, which reads as before.
	req, err := http.NewRequest(http.MethodGet, c.url(ip, "/api/v1/sd/preview?enc=z&id="+url.QueryEscape(id)), nil)
	if err != nil {
		return nil, 0, err
	}
	resp, err := c.h.Do(req)
	if err != nil {
		return nil, 0, fmt.Errorf("orbnet: %s unreachable: %w", ip, err)
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, maxDeviceReply+1))
	if err != nil {
		return nil, resp.StatusCode, fmt.Errorf("orbnet: reading the preview from %s: %w", ip, err)
	}
	if len(body) > maxDeviceReply {
		return nil, resp.StatusCode, fmt.Errorf("orbnet: %s sent a preview over the %d B a device reply may be", ip, maxDeviceReply)
	}
	// A 200 carries its own size promise in the plane's first four bytes, so a
	// short body is checkable here rather than something the page discovers as a
	// half-drawn thumbnail. h_sd_preview breaks its chunk loop when the socket
	// refuses another write (send_wait_timeout, bench 2026-10-25: 24,008 B of the
	// 107,652 a 232x232 plane declares) and cannot retract the status line it
	// already sent, so the relay is the layer that can still call it a failure.
	// Without this the torn bytes cache as a good preview for the whole TTL.
	if resp.StatusCode == http.StatusOK {
		if len(body) < 4 {
			return nil, resp.StatusCode, fmt.Errorf("orbnet: %s sent a %d B preview body, too short to declare a plane", ip, len(body))
		}
		if binary.LittleEndian.Uint16(body[2:4])&0x8000 != 0 {
			plain, zerr := ExpandZPreview(body)
			if zerr != nil {
				return nil, resp.StatusCode, fmt.Errorf("orbnet: %s sent a torn compressed preview: %v (%w)", ip, zerr, ErrTornPreview)
			}
			body = plain
		}
		w := int(binary.LittleEndian.Uint16(body[0:2]))
		h := int(binary.LittleEndian.Uint16(body[2:4]))
		if want := 4 + 2*w*h; len(body) != want {
			return nil, resp.StatusCode, fmt.Errorf("orbnet: %s sent a torn preview: %d B for the %dx%d plane, which is %d B (%w)", ip, len(body), w, h, want, ErrTornPreview)
		}
	}
	return body, resp.StatusCode, nil
}

// ThemeRescan asks the device to re-read the card, which is how a theme that arrived
// by another route shows up in the list without rebooting the orb.
func (c *Client) ThemeRescan(ip string) (json.RawMessage, error) {
	return c.devicePost(ip, "/api/v1/sd/rescan", nil, "")
}

// ThemeUpload pushes .orbtheme bytes to POST /api/v1/sd/theme[?overwrite=1].
//
// There is no name argument, because there is no name to give: h_theme_upload takes
// none, and orb_theme_upload_end() files the bytes under the id their OWN header name
// hashes to. A hub that sent ?name= would be saying something about the theme that the
// device ignores — which is precisely how a name typed into a box could drift from the
// name the card ended up filing. Read the name out of the container instead
// (ContainerName) and show the operator where their file will land.
//
// overwrite is the one client-controlled decision: without it a verified file that
// would replace a DIFFERENT theme under the same name comes back 409 with
// {"overwrite":false}, and the caller asks before re-sending with overwrite=true.
//
// The firmware demands a Content-Length and refuses an over-large one before it writes
// a byte, so the body is measured here rather than streamed and truncated in flight.
func (c *Client) ThemeUpload(ip string, body []byte, overwrite bool) (json.RawMessage, error) {
	return c.ThemeUploadProgress(ip, body, overwrite, nil)
}

// ThemeUploadProgress is ThemeUpload with a byte-progress callback, and it exists
// for one operator-visible reason: a multi-megabyte container crossing WiFi used
// to be a silent stretch of nothing on every screen in the chain — browser, hub,
// and glass — until the device finally answered. progress fires with the running
// total of bytes the transport has written, may be nil, and is called from the
// transfer goroutine only.
func (c *Client) ThemeUploadProgress(ip string, body []byte, overwrite bool, progress func(int64)) (json.RawMessage, error) {
	if len(body) == 0 {
		return nil, fmt.Errorf("orbnet: refusing to upload an empty theme file")
	}
	if len(body) > MaxThemeUpload {
		return nil, fmt.Errorf("orbnet: theme file is %d B, over the device's %d B ceiling", len(body), MaxThemeUpload)
	}
	// The identity gate lives here rather than in the caller, for the reason the whole
	// module states: the hub is where a theme the device cannot file is refused, not
	// somewhere the device has to be trusted to catch it after 2 MB crossed the room.
	if _, err := ContainerName(body); err != nil {
		return nil, err
	}
	route := "/api/v1/sd/theme"
	if overwrite {
		route += "?overwrite=1"
	}
	if err := c.GlassBusyBefore(ip, "/api/v1/sd/theme"); err != nil {
		return nil, err
	}
	return c.devicePostCounted(ip, route, body, "application/octet-stream", progress)
}

// ThemeUpgradeProgress sends a newer bake over a card copy without choosing it
// (?overwrite=1&keep=1, OS v1.6.4): the orb files it, and stores it only when it is the
// theme its app already wears. The answer's state is "filed" or "stored". An older orb
// ignores keep and stores, which chooses: the caller gates on the firmware.
func (c *Client) ThemeUpgradeProgress(ip string, body []byte, progress func(int64)) (json.RawMessage, error) {
	if len(body) == 0 {
		return nil, fmt.Errorf("orbnet: refusing to upload an empty theme file")
	}
	if len(body) > MaxThemeUpload {
		return nil, fmt.Errorf("orbnet: theme file is %d B, over the device's %d B ceiling", len(body), MaxThemeUpload)
	}
	if _, err := ContainerName(body); err != nil {
		return nil, err
	}
	if err := c.GlassBusyBefore(ip, "/api/v1/sd/theme"); err != nil {
		return nil, err
	}
	return c.devicePostCounted(ip, "/api/v1/sd/theme?overwrite=1&keep=1", body, "application/octet-stream", progress)
}

// ThemeCommit spends a duplicate refusal's one-shot token: the same
// /api/v1/sd/theme door with ?commit=<token> and an empty body, which files the
// copy the refusal left staged on the card and queues the store. It exists so a
// confirmed replace costs a query string rather than a second multi-megabyte
// crossing — the double upload the operator watched happen "once before the
// question, once right after" was the old overwrite contract asking for the file
// again. A 410 answer means the staged copy is gone or stale: the caller must
// ThemeUpload for real.
func (c *Client) ThemeCommit(ip, token string) (json.RawMessage, error) {
	if token == "" {
		return nil, fmt.Errorf("orbnet: refusing a theme commit with no token")
	}
	route := "/api/v1/sd/theme?commit=" + url.QueryEscape(token)
	return c.devicePost(ip, route, nil, "")
}

// MaxThemeUpload is ORB_THEME_UPLOAD_MAX from main/art/orb_theme.h, restated so the
// hub refuses the same size the device would, with a sentence an operator can act on
// instead of a 413 from a device two hops away. Migration 1 grew the single slot from
// 4 MB to 8, and the ceiling with it.
const MaxThemeUpload = 0x00800000 + 0x20000

// Unread reports whether this answer's listing says nothing about the card: the orb said
// listed:false because something else held the card when it was asked. Its card_count is then
// not a count, and the caller asks again.
func (l *ThemeList) Unread() bool { return l != nil && l.Listed != nil && !*l.Listed }
