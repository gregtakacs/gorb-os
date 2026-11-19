package orbfake

// K1's version order, tested on the double rather than on the hub: the refusals Orb
// Manager reports are only honest if the orb it dials really answers this way. An
// identical build is refused however much the caller wants it, a push that is not
// provably newer is refused until the knob answers, and a seal the boot rule does not
// allow comes back held — the three states a hub test cannot reach through a double that
// says yes, which is the failure this package's header exists to prevent.
//
// Two facts are fixtures rather than computations, and both for the same reason: a
// stand-in cannot run ECDSA (`RefuseSignature` files the verdict the checker would have
// reached) and cannot hold a hand (`SetKnobAnswer` files the owner's answer to the card).
// Everything else is decided from the bytes the request carried.

import (
	"encoding/json"
	"net/http/httptest"
	"strings"
	"testing"
)

// k1Image is an app image carrying the stamp a running orb reports: the IDF image header,
// then the esp_app_desc_t whose version field names the release. What follows is padding —
// the order gate reads the stamp and nothing else, exactly as the device's does before it
// stages anything.
func k1Image(version string) []byte {
	desc := make([]byte, 300)
	desc[0], desc[1], desc[2], desc[3] = 0x32, 0x54, 0xCD, 0xAB
	copy(desc[16:48], version)
	copy(desc[48:80], "gorb-os")
	head := make([]byte, 24)
	head[0], head[1], head[2], head[3] = 0xE9, 0x01, 0x02, 0x22
	head[12], head[13] = 0x09, 0x00
	return append(append(head, desc...), strings.Repeat("x", 4096)...)
}

// k1App is a container whose version word declares what the card file is, written where
// the manifest header keeps it so the double reads it where h_apps_install does.
func k1App(slug, title, version string) []byte {
	body := BuildAppContainer(slug, title, 0x2, 1000, 20261117)
	const hdrWords = 62 // ORBAPP_HDR_WORDS: the whole header, not the prefix the double walks
	if len(body) < hdrWords*4 {
		body = append(body, make([]byte, hdrWords*4-len(body))...)
	}
	if version != "" {
		copy(body[wVersion*4:], version)
	}
	return body
}

// k1Install files a container on the card, installs the slug, and returns the sentence the
// job left in the ledger — the only way a refusal the door answered 200 for is seen at all.
func k1Install(t *testing.T, srv *httptest.Server, slug, title, version string) string {
	t.Helper()
	if _, body := appDo(t, srv, "POST", "/api/v1/sd/app?overwrite=1", k1App(slug, title, version)); body == "" {
		t.Fatal("the card write answered nothing")
	}
	appDo(t, srv, "POST", "/api/v1/apps/install?id="+slug, nil)
	_, body := appDo(t, srv, "GET", "/api/v1/apps", nil)
	var got struct {
		TryWhy string `json:"try_why"`
	}
	if err := json.Unmarshal([]byte(body), &got); err != nil {
		t.Fatalf("apps body is not JSON: %s", body)
	}
	return got.TryWhy
}

// k1Row is one installed row, or nil when the orb lists no such thing.
func k1Row(t *testing.T, srv *httptest.Server, slug string) map[string]any {
	t.Helper()
	_, body := appDo(t, srv, "GET", "/api/v1/apps", nil)
	var got struct {
		Installed []map[string]any `json:"installed"`
	}
	if err := json.Unmarshal([]byte(body), &got); err != nil {
		t.Fatalf("apps body is not JSON: %s", body)
	}
	for _, r := range got.Installed {
		if r["slug"] == slug {
			return r
		}
	}
	return nil
}

// The firmware door's refusals, in the order the firmware's h_ota_body gives them, and the
// one knob answer that gets a not-newer image through.
func TestK1OrbRefusesFirmwareItCannotOrderAndTakesAPressedDowngrade(t *testing.T) {
	o := New()
	o.SetFirmware("v1.2.38+2222222")
	srv := httptest.NewServer(o)
	defer srv.Close()

	// Bytes with no descriptor: the door says so before it says anything about versions,
	// because a body that is not an image has no stamp to order against.
	code, body := appDo(t, srv, "POST", "/api/v1/ota", []byte(strings.Repeat("junk", 40)))
	if code != 400 || !strings.Contains(body, `"not_an_image"`) {
		t.Errorf("a body that is not an image -> %d %s, want 400 not_an_image", code, body)
	}

	// Identical, and refused the same way however the caller feels about it. There is no
	// door parameter that buys this one: a rebuild of what a board runs is not an update,
	// it is a reboot.
	code, body = appDo(t, srv, "POST", "/api/v1/ota", k1Image("v1.2.38+2222222"))
	if code != 409 || !strings.Contains(body, `"same_version"`) {
		t.Errorf("the identical build -> %d %s, want 409 same_version", code, body)
	}
	if n, _, _ := o.OTAState(); n != 0 {
		t.Error("the identical build staged anyway: the refusal moved a slot")
	}

	// Older: refused while nobody is at the orb, naming both stamps the way the card does.
	code, body = appDo(t, srv, "POST", "/api/v1/ota", k1Image("v1.2.37+1111111"))
	if code != 409 || !strings.Contains(body, `"downgrade_not_confirmed"`) ||
		!strings.Contains(body, "v1.2.37+1111111") || !strings.Contains(body, "v1.2.38+2222222") {
		t.Errorf("an unpressed downgrade -> %d %s, want 409 downgrade_not_confirmed naming both stamps", code, body)
	}
	if len(o.Downlog()) != 0 {
		t.Error("a refused downgrade wrote the ledger")
	}

	// A turn of the knob is the same refusal: the card's default is Cancel, and the
	// confirm is a press and nothing else.
	o.SetKnobAnswer("turn")
	if code, body = appDo(t, srv, "POST", "/api/v1/ota", k1Image("v1.2.37+1111111")); code != 409 {
		t.Errorf("a turned-down downgrade -> %d %s, want the 409 a cancel is", code, body)
	}

	// Pressed, it goes — and the ledger records the act before the flash does, which is
	// the half of ruling 56 the device owns.
	o.SetKnobAnswer("press")
	code, body = appDo(t, srv, "POST", "/api/v1/ota", k1Image("v1.2.37+1111111"))
	if code != 200 || !strings.Contains(body, `"staged"`) {
		t.Fatalf("a pressed downgrade -> %d %s, want 200 staged", code, body)
	}
	dl := o.Downlog()
	if len(dl) != 1 || !strings.Contains(dl[0], "v1.2.38+2222222 -> v1.2.37+1111111") {
		t.Errorf("the downgrade ledger reads %v, want the from -> to it was", dl)
	}
	// The board that reboots into a staged slot reports the stamp read off the image it
	// was given, not one a caller named: this is the fact the hub's fold reads.
	appDo(t, srv, "POST", "/api/v1/reboot", nil)
	if _, _, fw := o.OTAState(); fw != "v1.2.37+1111111" {
		t.Errorf("after the reboot the orb reports %q, want the stamp off the image", fw)
	}
}

// A card already on the glass is its own refusal, because the orb asks one question at a
// time and a second card would answer for an owner who is not looking at it.
func TestK1OrbRefusesASecondConfirmWithConfirmBusy(t *testing.T) {
	o := New()
	o.SetFirmware("v2.0.0+1111111")
	o.SetKnobAnswer("busy")
	srv := httptest.NewServer(o)
	defer srv.Close()
	if code, body := appDo(t, srv, "POST", "/api/v1/ota", k1Image("v1.0.0+2222222")); code != 409 ||
		!strings.Contains(body, `"confirm_busy"`) {
		t.Errorf("a downgrade behind a card already out -> %d %s, want 409 confirm_busy", code, body)
	}
}

// The seal refusal is filed rather than computed, and it comes after the order gate: the
// device spends no signature verdict on a push the owner has not agreed to.
func TestK1OrbRefusesAFirmwareSignatureAfterOrderingIt(t *testing.T) {
	o := New()
	o.SetFirmware("v1.2.37+1111111")
	o.SetRefuseSignature("untrusted")
	srv := httptest.NewServer(o)
	defer srv.Close()

	// Older AND refused on the seal: the order gate is first, so with no knob answer on
	// file the caller hears about the card, not the key.
	if code, body := appDo(t, srv, "POST", "/api/v1/ota", k1Image("v1.2.36+3333333")); code != 409 ||
		!strings.Contains(body, "downgrade_not_confirmed") {
		t.Errorf("an unpressed downgrade behind a bad seal -> %d %s, want the order refusal first", code, body)
	}

	// Newer, so nothing asks, and the seal answers instead. Nothing stages, and the board
	// still runs what it ran.
	code, body := appDo(t, srv, "POST", "/api/v1/ota", k1Image("v1.9.9+4444444"))
	if code != 403 || !strings.Contains(body, `"signature"`) || !strings.Contains(body, "untrusted") {
		t.Errorf("an untrusted image -> %d %s, want 403 signature/untrusted", code, body)
	}
	if n, _, fw := o.OTAState(); n != 0 || fw != "v1.2.37+1111111" {
		t.Errorf("a signature refusal left staged=%d fw=%q", n, fw)
	}
}

// The app door, in the firmware's words. The installed row's stamp, not the card file's,
// is the left side of the order, and the seal is checked before the knob is asked.
func TestK1OrbRefusesAppInstallsTheWayOrbAppInstallDoes(t *testing.T) {
	o := New()
	o.WithCardApps(CardApp{Stem: "hue", Slug: "hue", Title: "Hue", Installed: true,
		Version: "v1.0.0+1111111", InstalledVersion: "v1.0.0+1111111", Sig: "signed"})
	srv := httptest.NewServer(o)
	defer srv.Close()

	// Reinstalling the version the dial runs is refused by title and by stamp, in
	// orb_app_install.c's own sentence and with the row left where it stood.
	if why := k1Install(t, srv, "hue", "Hue", "v1.0.0+1111111"); why != "Hue v1.0.0+1111111 is already installed" {
		t.Errorf("the identical install refused with %q, want the firmware's sentence", why)
	}

	// An older container is refused until the knob answers, in the words the card leaves
	// behind on the device.
	if why := k1Install(t, srv, "hue", "Hue", "v0.9.0+0000000"); why != "the older version was not allowed on the orb" {
		t.Errorf("the unpressed downgrade refused with %q", why)
	}
	o.SetKnobAnswer("busy")
	if why := k1Install(t, srv, "hue", "Hue", "v0.9.0+0000000"); why != "another question is on the orb's glass; try again" {
		t.Errorf("an install behind a card already out refused with %q", why)
	}
	o.SetKnobAnswer("press")
	if why := k1Install(t, srv, "hue", "Hue", "v0.9.0+0000000"); why != "" {
		t.Errorf("a pressed downgrade left %q in the ledger", why)
	}
	if got := k1Row(t, srv, "hue")["version"]; got != "v0.9.0+0000000" {
		t.Errorf("the pressed downgrade left the row at %v", got)
	}
	if dl := o.Downlog(); len(dl) != 1 || !strings.Contains(dl[0], "app hue") {
		t.Errorf("the app ledger reads %v", dl)
	}

	// A strictly-newer container needs no press and writes no ledger line — the pair a
	// caller cannot check by looking for a refusal.
	o.SetKnobAnswer("")
	if why := k1Install(t, srv, "hue", "Hue", "v2.0.0+5555555"); why != "" {
		t.Errorf("an upgrade was refused with %q", why)
	}
	if dl := o.Downlog(); len(dl) != 1 {
		t.Errorf("an upgrade wrote the downgrade ledger: %v", dl)
	}
}

// The seal as h_apps_list reports it and as the boot rule holds it: an unsigned container
// is refused while developer mode is off, taken while it is on, and the row it wrote comes
// back held the first boot that mode is off for.
func TestK1OrbDevsAreRefusedHeldAndSealedAsTheRulesSay(t *testing.T) {
	o := New()
	srv := httptest.NewServer(o)
	defer srv.Close()

	// Unsigned, no dev mode: the firmware's sentence, and no row.
	o.SetRefuseSignature("unsigned")
	if why := k1Install(t, srv, "hue", "Hue", "v1.0.0+1111111"); why != "this app is not signed by a key this orb trusts; "+
		"turn on developer mode in Settings to install it" {
		t.Errorf("an unsigned install refused with %q", why)
	}
	if k1Row(t, srv, "hue") != nil {
		t.Error("the refused unsigned install wrote a row")
	}

	// Developer mode on: the same container is taken, sealed dev, and nothing is held.
	o.SetDevMode(true)
	if why := k1Install(t, srv, "hue", "Hue", "v1.0.0+1111111"); why != "" {
		t.Fatalf("a dev install under developer mode refused with %q", why)
	}
	row := k1Row(t, srv, "hue")
	if row["sig"] != "dev" {
		t.Errorf("the dev install reports sig %v, want dev", row)
	}
	if _, ok := row["held"]; ok {
		t.Errorf("a dev row with developer mode on reports held: %v", row)
	}

	// Developer mode off again: the row is still installed, and the load rule says what it
	// does about it. The row is not deleted — it is held, with the sentence the glass draws
	// beside the slug.
	o.SetDevMode(false)
	row = k1Row(t, srv, "hue")
	if row["sig"] != "held" || row["held"] != "needs developer mode" {
		t.Errorf("a dev row after developer mode went off reports %v / %v, want held and its reason",
			row["sig"], row["held"])
	}

	// The flag is the hub's only read of the knob's DEVELOPER row, and /api/v1/status is
	// where it lives: a fixed false there would let every caller believe every orb is shut.
	o.SetDevMode(true)
	if _, body := appDo(t, srv, "GET", "/api/v1/status", nil); !strings.Contains(body, `"dev_mode":true`) {
		t.Error("the status frame does not report the flag the test set")
	}
}

// An installed row and its card file carry different stamps once a card write replaces the
// file without the dial installing anything — the state K1's order exists to read. A double
// that moved the slot's version on upload could never show it, and an install of the older
// file would look like a reinstall.
func TestK1OrbCardWriteLeavesTheSlotOnItsOwnStamp(t *testing.T) {
	o := New()
	o.WithCardApps(CardApp{Stem: "hue", Slug: "hue", Title: "Hue", Installed: true,
		Version: "v2.0.0+5555555", InstalledVersion: "v2.0.0+5555555", Sig: "signed"})
	srv := httptest.NewServer(o)
	defer srv.Close()

	// An OLDER file lands where the dial runs a newer build.
	if code, body := appDo(t, srv, "POST", "/api/v1/sd/app?overwrite=1", k1App("hue", "Hue", "v1.0.0+1111111")); code != 200 {
		t.Fatalf("card write -> %d %s", code, body)
	}
	var card string
	_, listing := appDo(t, srv, "GET", "/api/v1/apps", nil)
	var got struct {
		Apps []struct {
			Stem    string `json:"stem"`
			Version string `json:"version"`
		} `json:"apps"`
	}
	if err := json.Unmarshal([]byte(listing), &got); err != nil {
		t.Fatalf("apps body is not JSON: %s", listing)
	}
	for _, a := range got.Apps {
		if a.Stem == "hue" {
			card = a.Version
		}
	}
	slot, _ := k1Row(t, srv, "hue")["version"].(string)
	if card != "v1.0.0+1111111" || slot != "v2.0.0+5555555" {
		t.Errorf("card=%q slot=%q: a card write that moves the slot's stamp erases the state K1 orders on", card, slot)
	}
	// And the row keeps the seal it earned: the file changed, the install did not.
	if row := k1Row(t, srv, "hue"); row["sig"] != "signed" {
		t.Errorf("the card write changed the row's seal to %v", row["sig"])
	}
}

// A pre-K1 orb — a row with no seal recorded at all — reports the word the device gives it
// rather than claiming a check that never ran, and the compiled shell is neither sealed nor
// held because there is no container to seal.
func TestK1OrbReportsPreK1RowsAsLegacyAndTheShellAsBuiltin(t *testing.T) {
	o := New()
	o.WithCardApps(CardApp{Stem: "hue", Slug: "hue", Title: "Hue", Installed: true, Version: "v1.0.0+1111111"})
	srv := httptest.NewServer(o)
	defer srv.Close()

	if row := k1Row(t, srv, "hue"); row["sig"] != "legacy" {
		t.Errorf("a row with no recorded seal reports %v, want legacy", row["sig"])
	}
	shell := k1Row(t, srv, "menu")
	if shell["sig"] != "builtin" {
		t.Errorf("the compiled shell reports %v, want builtin", shell["sig"])
	}
	if _, ok := shell["held"]; ok {
		t.Error("a compiled row reports a load rule's sentence it cannot carry")
	}
}
