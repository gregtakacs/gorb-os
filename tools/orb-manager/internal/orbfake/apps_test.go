package orbfake

import (
	"crypto/sha256"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// These rows pin the double against the firmware's published shapes rather than against
// anything in the hub's client: a route the hub may dial must answer the way orb_net.c
// answers, refusals included. Each expectation quotes the handler named in apps.go.

func appDo(t *testing.T, srv *httptest.Server, method, path string, body []byte) (int, string) {
	t.Helper()
	var rd io.Reader
	if body != nil {
		rd = strings.NewReader(string(body))
	}
	req, err := http.NewRequest(method, srv.URL+path, rd)
	if err != nil {
		t.Fatal(err)
	}
	if body != nil {
		req.ContentLength = int64(len(body))
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	b, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	return resp.StatusCode, string(b)
}

func TestAppsListingTiersAndCount(t *testing.T) {
	o := New().WithCardApps(
		CardApp{Stem: "hue", Slug: "hue", Title: "Hue", Caps: 0x2},
		CardApp{Stem: "broken", Slug: "broken", Title: "Broken", Why: "geom crc mismatch"},
	)
	srv := httptest.NewServer(o)
	defer srv.Close()

	code, body := appDo(t, srv, http.MethodGet, "/api/v1/apps", nil)
	if code != 200 {
		t.Fatalf("GET apps -> %d %s", code, body)
	}
	var got struct {
		Mounted   bool             `json:"mounted"`
		Count     int              `json:"count"`
		Apps      []map[string]any `json:"apps"`
		Installed []map[string]any `json:"installed"`
	}
	if err := json.Unmarshal([]byte(body), &got); err != nil {
		t.Fatalf("apps body is not JSON: %s", body)
	}
	if !got.Mounted || got.Count != 2 {
		t.Errorf("mounted=%v count=%d, want true/2 for two staged containers", got.Mounted, got.Count)
	}
	// The intent here stands and it is the reason the built-in row is now emitted rather
	// than hidden: no CARD row may appear installed before a POST. The shell does appear,
	// flagged, because the firmware emits it — so the assertion filters compiled rows out
	// instead of demanding an empty array, which is what it always meant to check.
	var staged []string
	for _, a := range got.Installed {
		if c, _ := a["compiled"].(bool); c {
			continue
		}
		staged = append(staged, a["slug"].(string))
	}
	if len(staged) != 0 {
		t.Errorf("a staged app must not appear installed before a POST: %v", staged)
	}
	for _, a := range got.Apps {
		if a["stem"] == "broken" && a["ok"] == true {
			t.Error("a row with a why must report ok:false")
		}
	}

	// h_apps's unmounted answer is count -1, not count 0: an absent card and an empty
	// apps directory are different problems for whoever is reading this.
	o.Mounted = false
	_, body = appDo(t, srv, http.MethodGet, "/api/v1/apps", nil)
	if !strings.Contains(body, `"mounted":false,"count":-1`) {
		t.Errorf("unmounted listing = %s, want count -1", body)
	}
}

// id25 is one character past the handler's 24-byte id buffer (ORB_APP_SLUG_MAX + 1).
const id25 = "aaaaaaaaaaaaaaaaaaaaaaaaa"

func TestAppVerbRefusals(t *testing.T) {
	o := New().WithCardApps(

		CardApp{Stem: "hue", Slug: "hue", Installed: true},
		CardApp{Stem: "glass", Slug: "glass", Installed: true, OnGlass: true},
		CardApp{Stem: "bad", Slug: "bad", Installed: true, Failed: true},
	)
	srv := httptest.NewServer(o)
	defer srv.Close()

	// Every row pins status AND body wording, because checking only the status is what let
	// this file pass while the device said something else. Each measured body comes off
	// orb-B (fw 9442432); the firmware's own page at orb_net.c:4477 shows r.d.error straight
	// to the operator, so the wording is user-visible and drift is a UI bug, not a cosmetic one.
	cases := []struct {
		path, wantBody string
		want           int
	}{
		{"/api/v1/apps/install", noStemBody, 400},
		{"/api/v1/apps/install?id=..%2Fevil", noStemBody, 400},
		{"/api/v1/apps/install?name=hue", noStemBody, 400},
		// q_param drops a decoded separator before the door ever sees a name.
		{"/api/v1/apps/uninstall?id=..%2Fevil", missingIDBody, 400},
		// A leading dot passes q_param and is caught by orb_sd_name_ok inside door_open.
		// Two different 400s from two layers, and the device really distinguishes them.
		{"/api/v1/apps/uninstall?id=..foo", notUsableNameBody, 400},
		// The glass door's own refusals, in its gate order: id, lookup, fault.
		{"/api/v1/apps/face", missingIDBody, 400},
		{"/api/v1/apps/face?id=nope", notFoundBody, 404},
		// `bad` is installed and failed: a faulted row is no destination.
		{"/api/v1/apps/face?id=bad", failedFaceBody, 409},
		{"/api/v1/apps/uninstall?id=nope", notFoundBody, 404},
		// A 25-character id overflows the handler's 24-byte buffer and is truncated rather
		// than refused, so it lands on the lookup and misses.
		{"/api/v1/apps/uninstall?id=" + id25, notFoundBody, 404},
		// The inside-the-firmware row is refused at 400 because NOT_SUPPORTED maps there.
		{"/api/v1/apps/uninstall?id=menu", builtinBody, 400},
	}
	for _, c := range cases {
		code, body := appDo(t, srv, http.MethodPost, c.path, []byte("{}"))
		if code != c.want || !strings.Contains(body, c.wantBody) {
			t.Errorf("POST %s -> %d %s, want %d containing %s", c.path, code, body, c.want, c.wantBody)
		}
	}
	// The refusal body carries no caller text. Uninstalling a name that does not exist
	// returns the firmware's own sentence, not the name the caller supplied.
	_, body := appDo(t, srv, http.MethodPost, "/api/v1/apps/uninstall?id=zzz", []byte("{}"))
	if strings.Contains(body, "zzz") {
		t.Errorf("refusal body echoed caller input: %s", body)
	}
	// A card job in flight outranks the lookup: door_open checks busy before it searches,
	// so an unknown id on a busy orb reports the job. Reordering this in the double would
	// show an operator a reason the orb never had.
	o.JobBusy = true
	if code, body := appDo(t, srv, http.MethodPost, "/api/v1/apps/uninstall?id=nope", []byte("{}")); code != 409 ||
		!strings.Contains(body, doorBusyBody) {
		t.Errorf("busy orb, unknown id -> %d %s, want 409 job-busy", code, body)
	}
	o.JobBusy = false
	// A well-formed stem naming nothing: since F7 (i6-1) h_apps_install waits for the job's
	// first decision, and open_verified_stem's walk is it — 404 not_found with the
	// ladder's sentence, and the same pair (with its code) on the next listing. Before F7
	// this was a 200 installing and the listing was the only place the refusal showed.
	code, body := appDo(t, srv, http.MethodPost, "/api/v1/apps/install?id=notthere", []byte("{}"))
	if code != 404 || body != `{"error":"not_found","stem":"notthere","detail":"no such app on the card"}` {
		t.Errorf("install of an unknown but valid stem -> %d %s, want 404 not_found", code, body)
	}
	_, body = appDo(t, srv, http.MethodGet, "/api/v1/apps", nil)
	if !strings.Contains(body, `"try_stem":"notthere","try_why":"no such app on the card","try_error":"not_found"`) {
		t.Errorf("the listing after a missing stem does not name it with its code: %s", body)
	}
	// And a real install flips the tiers.
	if code, body = appDo(t, srv, http.MethodPost, "/api/v1/apps/install?id=hue", []byte("{}")); code != 200 ||
		body != `{"state":"installing","stem":"hue","checked":true}` {
		t.Fatalf("install hue -> %d %s, want 200 installing checked", code, body)
	}
	_, body = appDo(t, srv, http.MethodGet, "/api/v1/apps", nil)
	if !strings.Contains(body, `"installed":[{`) {
		t.Errorf("installed tier stayed empty after a real install: %s", body)
	}
	// The post cleared the missing stem's refusal, and a success writes nothing there.
	if !strings.Contains(body, `"try_stem":"","try_why":"","try_error":""`) {
		t.Errorf("an accepted install left the last refusal in the listing: %s", body)
	}
	if o.apps["hue"].Installed != true {
		t.Error("the row did not flip installed")
	}
}

func TestAppUploadTakesItsNameFromTheHeader(t *testing.T) {
	o := New()
	srv := httptest.NewServer(o)
	defer srv.Close()

	req, _ := http.NewRequest(http.MethodPost, srv.URL+"/api/v1/sd/app", strings.NewReader("x"))
	req.ContentLength = -1 // unknown length: the transport sends it chunked
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if resp.StatusCode != 411 {
		t.Errorf("upload with no length -> %s, want 411 like h_app_upload", resp.Status)
	}

	// A theme container is named rather than miscalled; the two magics differ on purpose.
	theme := make([]byte, appHdrWords*4)
	copy(theme, []byte{0x54, 0x52, 0x4F, 0x47}) // little-endian GORT
	if code, body := appDo(t, srv, http.MethodPost, "/api/v1/sd/app", theme); code != 422 ||
		!strings.Contains(body, "theme container") {
		t.Errorf("theme container -> %d %s, want 422 naming it", code, body)
	}

	// The destination is the header's slug. The query string says something else entirely
	// and must be ignored — that property is what makes the route safe to expose at all.
	cont := BuildAppContainer("dialtest", "Dial Test", 0x1, 60000, 7)
	if code, body := appDo(t, srv, http.MethodPost, "/api/v1/sd/app?id=../../etc", cont); code != 200 ||
		!strings.Contains(body, `"stored"`) {
		t.Fatalf("valid upload -> %d %s", code, body)
	}
	if o.apps["dialtest"] == nil {
		t.Fatal("container did not land under its own header slug")
	}
	if o.apps["../../etc"] != nil {
		t.Error("a caller-controlled query string influenced the destination")
	}
	// Uploading over an inside-the-firmware name is refused, not silently accepted: the
	// overwrite gate keys on the registry, and the D36 ledger already carries menu.
	// Only the status is pinned here — the exact wording for a built-in collision has not
	// been measured on hardware, and this file does not invent device strings again.
	if code, body := appDo(t, srv, http.MethodPost, "/api/v1/sd/app",
		BuildAppContainer("menu", "The Menu", 0x1, 60000, 7)); code == 200 {
		t.Errorf("upload over a built-in slug -> %d %s, want a refusal", code, body)
	}
	// h_status's apps array is the broker ledger and lists only what is registered in
	// flash, so an upload alone must leave it at the built-ins: the row is staged on the
	// card, not installed. The ledger row for it appears after the install that follows.
	_, sb := appDo(t, srv, http.MethodGet, "/api/v1/status?full=1", nil)
	if strings.Contains(sb, `"slug":"dialtest"`) {
		t.Errorf("a staged-only app appeared in the ledger: %s", sb)
	}
	if !strings.Contains(sb, `"apps":[{"slug":"menu"`) {
		t.Errorf("ledger lost the built-in rows a real orb always reports: %s", sb)
	}
	if code, body := appDo(t, srv, http.MethodPost, "/api/v1/apps/install?id=dialtest", []byte("{}")); code != 200 {
		t.Fatalf("install dialtest -> %d %s", code, body)
	}
	_, sb = appDo(t, srv, http.MethodGet, "/api/v1/status?full=1", nil)
	if !strings.Contains(sb, `"slug":"dialtest"`) {
		t.Errorf("status ledger omitted the installed app: %s", sb)
	}
}

func TestReprovRefusesBeforeArming(t *testing.T) {
	o := New()
	srv := httptest.NewServer(o)
	defer srv.Close()

	if code, body := appDo(t, srv, http.MethodPost, "/api/v1/reprov", []byte("{}")); code != 200 ||
		!strings.Contains(body, `"into":"provisioning"`) {
		t.Fatalf("first reprov -> %d %s", code, body)
	}
	if got := o.Reprovisioned(); got != 1 {
		t.Errorf("Reprovisioned() = %d, want 1", got)
	}
	st, _, _, _, _, staUp, ap, _, rebooted, _ := o.Device()
	if st != "provisioning" || !ap || staUp {
		t.Errorf("after reprov: state=%s ap=%v sta=%v, want provisioning/true/false", st, ap, staUp)
	}
	if rebooted != 0 {
		t.Errorf("reprov must not count as a plain reboot: Rebooted=%d", rebooted)
	}
	// Already there: a second request re-arms nothing, and re-arming would reset D4's
	// clock and drop the page the operator is standing on.
	if code, _ := appDo(t, srv, http.MethodPost, "/api/v1/reprov", []byte("{}")); code != 409 {
		t.Errorf("second reprov -> %d, want 409", code)
	}
	if got := o.Reprovisioned(); got != 1 {
		t.Errorf("a refused reprov still counted: %d", got)
	}

	// The AP-fallback=n build refuses rather than arming a state with no way in or out.
	off := New()
	off.NoAPFallback = true
	srv2 := httptest.NewServer(off)
	defer srv2.Close()
	if code, body := appDo(t, srv2, http.MethodPost, "/api/v1/reprov", []byte("{}")); code != 409 ||
		!strings.Contains(body, "no AP fallback") {
		t.Errorf("reprov on an AP-fallback=n build -> %d %s, want 409 naming the reason", code, body)
	}
	if off.Reprovisioned() != 0 {
		t.Error("refused reprov must not count")
	}
}

// TestFaceDoorParksTheGlass pins the two answers h_app_face's twin gives and the state
// each leaves behind. An off-glass row takes the glass and the answer says `rebooting`,
// because on a real dial the park is a resume record plus a boot; the row the dial was
// already showing answers `parked` and nothing moves, which is what keeps a seed that
// landed on its own face from arming a reboot nobody asked for. The glass is exclusive:
// parking one row takes it off every other.
func TestFaceDoorParksTheGlass(t *testing.T) {
	o := New().WithCardApps(
		CardApp{Stem: "hue", Slug: "hue", Installed: true},
		CardApp{Stem: "glass", Slug: "glass", Installed: true, OnGlass: true},
		CardApp{Stem: "brkn", Slug: "brkn", Installed: true, Failed: true},
	)
	srv := httptest.NewServer(o)
	defer srv.Close()

	// The enabled-and-failed row is the one the enabled gate alone would wave through,
	// and it is the row a boot's resume refuses: the door says so at the gate instead
	// of spending a reboot to arrive back on the menu.
	code, body := appDo(t, srv, http.MethodPost, "/api/v1/apps/face?id=brkn", nil)
	if code != 409 || body != failedFaceBody {
		t.Errorf("parking a faulted row = %d %s, want 409 %s", code, body, failedFaceBody)
	}

	code, body = appDo(t, srv, http.MethodPost, "/api/v1/apps/face?id=hue", nil)
	if code != 200 || !strings.Contains(body, `"state":"rebooting"`) {
		t.Fatalf("parking an off-glass row = %d %s, want 200 rebooting", code, body)
	}
	hue, _ := o.apps["hue"]
	gl, _ := o.apps["glass"]
	if !hue.OnGlass || gl.OnGlass {
		t.Errorf("the park left the glass on hue=%v glass=%v; exactly one row may wear it",
			hue.OnGlass, gl.OnGlass)
	}

	code, body = appDo(t, srv, http.MethodPost, "/api/v1/apps/face?id=hue", nil)
	if code != 200 || !strings.Contains(body, `"state":"parked"`) {
		t.Errorf("parking the row already on the glass = %d %s, want 200 parked", code, body)
	}

	// The shell is a face like any other: h_app_face has no built-in gate, because the
	// dial homing on the menu is the state an owner most often wants back. A double
	// that answered the uninstall door's builtinBody here would hide a request the real orb
	// takes.
	code, body = appDo(t, srv, http.MethodPost, "/api/v1/apps/face?id=menu", nil)
	if code != 200 || !strings.Contains(body, `"state":"rebooting"`) {
		t.Errorf("parking the shell = %d %s, want 200 rebooting, not enable's builtin refusal", code, body)
	}
	menu, _ := o.apps["menu"]
	hue, _ = o.apps["hue"]
	if !menu.OnGlass || hue.OnGlass {
		t.Errorf("the shell park left the glass on menu=%v hue=%v", menu.OnGlass, hue.OnGlass)
	}
}

// A secret setting (§43) goes in through the cfg door's JSON body and never comes back
// out: the read answers set, the header, the host and the last four characters, the
// installed row names its id so the hub can draw a field, and uninstall forgets it.
func TestAppSecretRoundTrip(t *testing.T) {
	o := New().WithCardApps(CardApp{Stem: "flights", Slug: "flights", Installed: true,
		Secrets: map[string]string{"key": "api.adsb.lol"}})
	srv := httptest.NewServer(o)
	defer srv.Close()

	if _, body := appDo(t, srv, http.MethodGet, "/api/v1/apps", nil); !strings.Contains(body, `"secrets":["key"]`) {
		t.Errorf("the installed row does not name its secret: %s", body)
	}
	const cfg = "/api/v1/apps/cfg?id=flights&key=key"
	if code, body := appDo(t, srv, http.MethodGet, cfg, nil); code != 200 ||
		!strings.Contains(body, `"set":false`) || !strings.Contains(body, `"host":"api.adsb.lol"`) {
		t.Errorf("unset secret read -> %d %s", code, body)
	}
	if code, body := appDo(t, srv, http.MethodPost, cfg,
		[]byte(`{"value":"sekrit-value-fvKA","header":"api-auth"}`)); code != 200 {
		t.Fatalf("secret write -> %d %s", code, body)
	}
	code, body := appDo(t, srv, http.MethodGet, cfg, nil)
	if code != 200 || !strings.Contains(body, `"set":true`) || !strings.Contains(body, `"tail":"fvKA"`) ||
		!strings.Contains(body, `"header":"api-auth"`) {
		t.Errorf("set secret read -> %d %s", code, body)
	}
	if strings.Contains(body, "sekrit") {
		t.Errorf("the read answered the value itself: %s", body)
	}
	appDo(t, srv, http.MethodPost, "/api/v1/apps/uninstall?id=flights", []byte("{}"))
	appDo(t, srv, http.MethodPost, "/api/v1/apps/install?id=flights", []byte("{}"))
	if _, body := appDo(t, srv, http.MethodGet, cfg, nil); !strings.Contains(body, `"set":false`) {
		t.Errorf("a reinstall kept the uninstalled app's secret: %s", body)
	}
}

// sdAppSize reads /api/v1/sd/ls?path=apps and returns the size the double reports for
// apps/<name>.orbapp, or ok=false when no such file is listed.
func sdAppSize(t *testing.T, srv *httptest.Server, name string) (int64, bool) {
	t.Helper()
	_, body := appDo(t, srv, http.MethodGet, "/api/v1/sd/ls?path=apps", nil)
	var got struct {
		Entries []struct {
			Name string `json:"name"`
			Size int64  `json:"size"`
		} `json:"entries"`
	}
	if err := json.Unmarshal([]byte(body), &got); err != nil {
		t.Fatalf("sd/ls body is not JSON: %s", body)
	}
	for _, e := range got.Entries {
		if e.Name == name+".orbapp" {
			return e.Size, true
		}
	}
	return 0, false
}

// TestAppUploadKeptWhenByteIdentical pins the double's follow of the firmware's byte-
// identical rule (bench F3): re-sending the exact bytes already on the card answers 200
// with "unchanged":true and writes nothing — and, unlike the old double, needs no
// ?overwrite=1 to be accepted.
func TestAppUploadKeptWhenByteIdentical(t *testing.T) {
	o := New()
	srv := httptest.NewServer(o)
	defer srv.Close()

	base := BuildAppContainer("dup", "Dup", 0x2, 1000, 42)
	if code, body := appDo(t, srv, http.MethodPost, "/api/v1/sd/app", base); code != 200 ||
		strings.Contains(body, "unchanged") {
		t.Fatalf("first upload -> %d %s, want plain stored", code, body)
	}
	want, _ := sdAppSize(t, srv, "dup")

	// The same bytes again: kept, nothing written, no overwrite required.
	if code, body := appDo(t, srv, http.MethodPost, "/api/v1/sd/app", base); code != 200 ||
		!strings.Contains(body, `"unchanged":true`) {
		t.Errorf("identical re-send -> %d %s, want 200 unchanged:true", code, body)
	}
	if o.apps["dup"].sha != sha256.Sum256(base) {
		t.Error("row lost the hash of the bytes it holds")
	}
	if got, ok := sdAppSize(t, srv, "dup"); !ok || got != want {
		t.Errorf("an unchanged re-send altered the card file: %d %v want %d", got, ok, want)
	}
}

// TestAppUploadDuplicateNeedsOverwrite is the bench case at the double: the same slug at
// the same version but DIFFERENT bytes (a longer container, like unsigned vs signed) is
// refused without overwrite and replaced with it, and sd/ls then reports the new size.
func TestAppUploadDuplicateNeedsOverwrite(t *testing.T) {
	o := New()
	srv := httptest.NewServer(o)
	defer srv.Close()

	base := BuildAppContainer("dup", "Dup", 0x2, 1000, 42)
	diff := append(append([]byte{}, base...), make([]byte, 300)...) // same header, more bytes
	if code, body := appDo(t, srv, http.MethodPost, "/api/v1/sd/app", base); code != 200 {
		t.Fatalf("first upload -> %d %s", code, body)
	}
	old, _ := sdAppSize(t, srv, "dup")

	// Different bytes, no overwrite: refused, and the card file is untouched.
	if code, body := appDo(t, srv, http.MethodPost, "/api/v1/sd/app", diff); code != 409 ||
		!strings.Contains(body, "already on the card") {
		t.Errorf("differing same-slug upload -> %d %s, want 409", code, body)
	}
	if got, _ := sdAppSize(t, srv, "dup"); got != old {
		t.Errorf("a refused duplicate changed the card file: %d, want %d", got, old)
	}

	// Different bytes, overwrite=1: replaced, and sd/ls shows the new size.
	if code, body := appDo(t, srv, http.MethodPost, "/api/v1/sd/app?overwrite=1", diff); code != 200 ||
		strings.Contains(body, "unchanged") {
		t.Errorf("overwrite upload -> %d %s, want 200 stored", code, body)
	}
	if got, ok := sdAppSize(t, srv, "dup"); !ok || got != int64(len(diff)) {
		t.Errorf("after an overwrite sd/ls shows %d %v, want %d", got, ok, len(diff))
	}
	if o.apps["dup"].sha != sha256.Sum256(diff) {
		t.Error("the replaced row does not hold the hash of the new bytes")
	}
}
