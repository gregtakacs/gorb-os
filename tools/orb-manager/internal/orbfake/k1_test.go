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
// job left in the ledger. Since F7 a refusal before the copy also comes back in the install's
// own reply (k1Post has both); the ledger is still where the knob's outcome is read.
func k1Install(t *testing.T, srv *httptest.Server, slug, title, version string) string {
	t.Helper()
	return k1Post(t, srv, slug, title, version).tryWhy
}

// k1Answer is one install as a caller sees it: the door's reply, parsed, and the try
// triple the next listing carries.
type k1Answer struct {
	status                   int
	body                     string
	reply                    map[string]any
	tryStem, tryWhy, tryCode string
	listing                  string
}

// k1Post files a container on the card (unless version is "-", which installs whatever is
// there, or nothing), posts the install, and reads the listing after it.
func k1Post(t *testing.T, srv *httptest.Server, slug, title, version string) k1Answer {
	t.Helper()
	if version != "-" {
		if _, body := appDo(t, srv, "POST", "/api/v1/sd/app?overwrite=1", k1App(slug, title, version)); body == "" {
			t.Fatal("the card write answered nothing")
		}
	}
	var a k1Answer
	a.status, a.body = appDo(t, srv, "POST", "/api/v1/apps/install?id="+slug, nil)
	if err := json.Unmarshal([]byte(a.body), &a.reply); err != nil {
		t.Fatalf("the install reply is not JSON: %d %q", a.status, a.body)
	}
	_, a.listing = appDo(t, srv, "GET", "/api/v1/apps", nil)
	var got struct {
		TryStem  string `json:"try_stem"`
		TryWhy   string `json:"try_why"`
		TryError string `json:"try_error"`
	}
	if err := json.Unmarshal([]byte(a.listing), &got); err != nil {
		t.Fatalf("apps body is not JSON: %s", a.listing)
	}
	a.tryStem, a.tryWhy, a.tryCode = got.TryStem, got.TryWhy, got.TryError
	return a
}

// refused checks one refusal answered in the reply: the status, the code, the detail, and
// the same sentence and code on the listing after it.
func (a k1Answer) refused(t *testing.T, what string, status int, code, detail string) {
	t.Helper()
	if a.status != status || a.reply["error"] != code || a.reply["detail"] != detail {
		t.Errorf("%s -> %d %s, want %d %s %q", what, a.status, a.body, status, code, detail)
	}
	if a.tryWhy != detail || a.tryCode != code {
		t.Errorf("%s left try_why %q try_error %q, want the reply's %q / %s", what, a.tryWhy, a.tryCode, detail, code)
	}
	if strings.Contains(a.body, "card job") {
		t.Errorf("%s answered with the words the hub reads as a busy worker: %s", what, a.body)
	}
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

// F7 (i6-1): the install door answers with the job's first decision. A refusal before the
// copy is its own status and code with the ladder's sentence, in orb_app_answer_reply's key
// order; the knob card going up is 200 confirming and its outcome is the ledger's; every
// check passed is 200 installing with "checked":true. Each refusal also leaves the try
// triple, and a post clears it first.
func TestK1OrbAnswersTheInstallWithItsFirstDecision(t *testing.T) {
	const unsigned = "this app is not signed by a key this orb trusts; " +
		"turn on developer mode in Settings to install it"

	t.Run("identical", func(t *testing.T) {
		o := New().WithCardApps(CardApp{Stem: "hue", Slug: "hue", Title: "Hue", Installed: true,
			Version: "v1.0.0+1111111", InstalledVersion: "v1.0.0+1111111", Sig: "signed"})
		o.SetRefuseSignature("unsigned") // never consulted: the order refuses first
		srv := httptest.NewServer(o)
		defer srv.Close()
		a := k1Post(t, srv, "hue", "Hue", "v1.0.0+1111111")
		a.refused(t, "the identical install", 409, "same_version", "Hue v1.0.0+1111111 is already installed")
		if want := `{"error":"same_version","stem":"hue","version":"v1.0.0+1111111",` +
			`"detail":"Hue v1.0.0+1111111 is already installed"}`; a.body != want {
			t.Errorf("same_version body\n got %s\nwant %s", a.body, want)
		}
		if a.tryStem != "hue" {
			t.Errorf("try_stem %q, want hue", a.tryStem)
		}
	})

	t.Run("signature verdicts", func(t *testing.T) {
		for _, c := range []struct {
			file, verdict, detail string
		}{
			{"unsigned", "unsigned", unsigned},
			{"untrusted", "unsigned", unsigned},
			{"expired", "unsigned", unsigned}, // a word the app checker has no verdict for
			{"damaged", "damaged", "the app's signature block is damaged: the trailer's checksum does not match its bytes"},
			{"tampered", "tampered", "the app's signature does not match it: the file changed after it was signed"},
		} {
			o := New()
			o.SetRefuseSignature(c.file)
			srv := httptest.NewServer(o)
			a := k1Post(t, srv, "hue", "Hue", "v1.0.0+1111111")
			srv.Close()
			a.refused(t, c.file, 403, "signature", c.detail)
			if a.reply["verdict"] != c.verdict {
				t.Errorf("%s: verdict %v, want %s", c.file, a.reply["verdict"], c.verdict)
			}
			if c.file == "unsigned" {
				want := `{"error":"signature","stem":"hue","verdict":"unsigned","detail":"` + unsigned + `"}`
				if a.body != want {
					t.Errorf("signature body\n got %s\nwant %s", a.body, want)
				}
			}
			if k1RowIn(t, a.listing, "hue") != nil {
				t.Errorf("%s: a refused install wrote a row", c.file)
			}
		}
	})

	t.Run("unsigned under developer mode is accepted", func(t *testing.T) {
		o := New()
		o.SetRefuseSignature("unsigned")
		o.SetDevMode(true)
		srv := httptest.NewServer(o)
		defer srv.Close()
		a := k1Post(t, srv, "hue", "Hue", "v1.0.0+1111111")
		if a.status != 200 || a.body != `{"state":"installing","stem":"hue","checked":true}` {
			t.Errorf("a dev install -> %d %s, want 200 installing checked", a.status, a.body)
		}
		if a.tryWhy != "" || a.tryCode != "" {
			t.Errorf("an accepted install left try %q / %q", a.tryWhy, a.tryCode)
		}
	})

	t.Run("missing stem", func(t *testing.T) {
		o := New()
		srv := httptest.NewServer(o)
		defer srv.Close()
		a := k1Post(t, srv, "nothere", "", "-")
		a.refused(t, "a stem with no file", 404, "not_found", "no such app on the card")
		if a.tryStem != "nothere" || a.reply["stem"] != "nothere" {
			t.Errorf("the missing stem is named %q / %v, want the one asked for", a.tryStem, a.reply["stem"])
		}
	})

	confirming := `{"state":"confirming","stem":"hue","from":"v1.0.0+1111111","to":"v0.9.0+0000000"}`
	older := func(knob string) (*Orb, k1Answer) {
		o := New().WithCardApps(CardApp{Stem: "hue", Slug: "hue", Title: "Hue", Installed: true,
			Version: "v1.0.0+1111111", InstalledVersion: "v1.0.0+1111111", Sig: "signed"})
		o.SetKnobAnswer(knob)
		srv := httptest.NewServer(o)
		defer srv.Close()
		return o, k1Post(t, srv, "hue", "Hue", "v0.9.0+0000000")
	}

	t.Run("confirming then refused", func(t *testing.T) {
		for _, c := range []struct{ knob, code, why string }{
			{"", "downgrade_not_confirmed", "the older version was not allowed on the orb"},
			{"turn", "downgrade_not_confirmed", "the older version was not allowed on the orb"},
		} {
			o, a := older(c.knob)
			if a.status != 200 || a.body != confirming {
				t.Errorf("knob %q: the downgrade ask -> %d %s, want 200 %s", c.knob, a.status, a.body, confirming)
			}
			if a.tryStem != "hue" || a.tryWhy != c.why || a.tryCode != c.code {
				t.Errorf("knob %q: the card's outcome reads %q %q %q, want hue %q %s",
					c.knob, a.tryStem, a.tryWhy, a.tryCode, c.why, c.code)
			}
			if got := k1RowIn(t, a.listing, "hue")["version"]; got != "v1.0.0+1111111" {
				t.Errorf("knob %q: a refused downgrade moved the row to %v", c.knob, got)
			}
			if len(o.Downlog()) != 0 {
				t.Errorf("knob %q: a refused downgrade wrote the ledger", c.knob)
			}
		}
	})

	// F14: a card already on the glass is the reply, as the OTA door answers it — never a
	// confirming that no card follows — and the ledger reads the same code and sentence.
	t.Run("busy glass refused in the reply", func(t *testing.T) {
		o, a := older("busy")
		const busy = "another question is on the orb's glass; try again"
		a.refused(t, "a downgrade behind another card", 409, "confirm_busy", busy)
		if a.tryStem != "hue" || a.tryWhy != busy || a.tryCode != "confirm_busy" {
			t.Errorf("the busy refusal reads %q %q %q in the ledger", a.tryStem, a.tryWhy, a.tryCode)
		}
		if got := k1RowIn(t, a.listing, "hue")["version"]; got != "v1.0.0+1111111" {
			t.Errorf("a busy refusal moved the row to %v", got)
		}
		if len(o.Downlog()) != 0 {
			t.Errorf("a busy refusal wrote the ledger")
		}
	})

	t.Run("confirming then pressed", func(t *testing.T) {
		o, a := older("press")
		if a.status != 200 || a.body != confirming {
			t.Errorf("the pressed downgrade ask -> %d %s, want 200 %s", a.status, a.body, confirming)
		}
		if a.tryWhy != "" || a.tryCode != "" {
			t.Errorf("a pressed downgrade left try %q / %q", a.tryWhy, a.tryCode)
		}
		if got := k1RowIn(t, a.listing, "hue")["version"]; got != "v0.9.0+0000000" {
			t.Errorf("the pressed downgrade left the row at %v", got)
		}
		if len(o.Downlog()) != 1 {
			t.Errorf("the pressed downgrade's ledger reads %v", o.Downlog())
		}
	})

	t.Run("accepted", func(t *testing.T) {
		o := New().WithCardApps(CardApp{Stem: "hue", Slug: "hue", Title: "Hue", Installed: true,
			Version: "v1.0.0+1111111", InstalledVersion: "v1.0.0+1111111", Sig: "signed"})
		srv := httptest.NewServer(o)
		defer srv.Close()
		a := k1Post(t, srv, "hue", "Hue", "v2.0.0+5555555")
		if a.status != 200 || a.body != `{"state":"installing","stem":"hue","checked":true}` {
			t.Errorf("an upgrade -> %d %s, want 200 installing checked", a.status, a.body)
		}
		if got := k1RowIn(t, a.listing, "hue")["version"]; got != "v2.0.0+5555555" {
			t.Errorf("the upgrade left the row at %v", got)
		}
	})
}

// try_error sits right after try_why in the listing, as h_apps_list writes it, and a post
// clears the triple before it decides: the refusal that follows is this press's, and a
// success leaves it empty.
func TestK1OrbInstallTryErrorFollowsTryWhyAndClearsOnPost(t *testing.T) {
	o := New()
	o.SetRefuseSignature("tampered")
	srv := httptest.NewServer(o)
	defer srv.Close()
	a := k1Post(t, srv, "hue", "Hue", "v1.0.0+1111111")
	want := `"try_stem":"hue","try_why":"the app's signature does not match it: the file changed after it was signed","try_error":"signature"}`
	if !strings.HasSuffix(a.listing, want) {
		t.Errorf("the listing's tail is not try_stem, try_why, try_error:\n%s", a.listing)
	}
	// A busy post still clears: orb_app_install_post clears before orb_jobs_post refuses.
	o.mu.Lock()
	o.Busy = true
	o.mu.Unlock()
	if code, body := appDo(t, srv, "POST", "/api/v1/apps/install?id=hue", nil); code != 409 ||
		body != `{"error":"a card job is already running"}` {
		t.Errorf("a busy install -> %d %s, want the unchanged 409", code, body)
	}
	o.mu.Lock()
	o.Busy = false
	o.mu.Unlock()
	_, listing := appDo(t, srv, "GET", "/api/v1/apps", nil)
	if !strings.Contains(listing, `"try_stem":"","try_why":"","try_error":""`) {
		t.Errorf("a post did not clear the last refusal: %s", listing)
	}
	// Refused again, then accepted: the success leaves nothing behind.
	if a := k1Post(t, srv, "hue", "Hue", "-"); a.tryCode != "signature" {
		t.Errorf("the second refusal left try_error %q", a.tryCode)
	}
	o.SetRefuseSignature("")
	if a := k1Post(t, srv, "hue", "Hue", "-"); a.status != 200 || a.tryStem != "" || a.tryWhy != "" || a.tryCode != "" {
		t.Errorf("an accepted install after a refusal -> %d, try %q %q %q", a.status, a.tryStem, a.tryWhy, a.tryCode)
	}
	// A bad id is refused before the post: it neither queues nor clears. (The row now runs
	// the file's stamp, so the refusal that stands is the identical one.)
	if a := k1Post(t, srv, "hue", "Hue", "-"); a.tryCode != "same_version" {
		t.Fatalf("the reinstall left try_error %q, want same_version", a.tryCode)
	}
	if code, _ := appDo(t, srv, "POST", "/api/v1/apps/install?id=../x", nil); code != 400 {
		t.Errorf("a bad id -> %d, want 400", code)
	}
	if _, listing := appDo(t, srv, "GET", "/api/v1/apps", nil); !strings.Contains(listing, `"try_error":"same_version"`) {
		t.Errorf("a 400 cleared the last refusal: %s", listing)
	}
}

// The kinds the double cannot reach on its own answer in the firmware's shape when a test
// files them: a kind with a status is the reply before the copy, a kind without one (flash)
// is 200 installing and the ledger's; behind a knob card any of them is the ledger's.
func TestK1OrbInstallAnswersFiledRefusalsByTheirKind(t *testing.T) {
	for code, status := range AppInstallCodes {
		if code == "same_version" || code == "signature" {
			continue // the ladder reaches these itself, with the key each carries (above)
		}
		o := New()
		o.SetInstallRefusal(code, "the "+code+" sentence")
		srv := httptest.NewServer(o)
		a := k1Post(t, srv, "hue", "Hue", "v1.0.0+1111111")
		srv.Close()
		if status == 0 {
			if a.status != 200 || a.body != `{"state":"installing","stem":"hue","checked":true}` {
				t.Errorf("%s: a refusal after the copy began -> %d %s, want 200 installing", code, a.status, a.body)
			}
			if a.tryWhy != "the "+code+" sentence" || a.tryCode != code {
				t.Errorf("%s: the ledger reads %q / %q", code, a.tryWhy, a.tryCode)
			}
			if k1RowIn(t, a.listing, "hue") != nil {
				t.Errorf("%s: a failed copy wrote a row", code)
			}
			continue
		}
		a.refused(t, code, status, code, "the "+code+" sentence")
		for _, k := range []string{"version", "verdict"} {
			if _, ok := a.reply[k]; ok {
				t.Errorf("%s: the reply carries %q, which only its own code does: %s", code, k, a.body)
			}
		}
	}

	// Behind the knob: the card went up and was pressed, so the door said confirming, and
	// the full dial that refuses afterwards is the ledger's.
	o := New().WithCardApps(CardApp{Stem: "hue", Slug: "hue", Title: "Hue", Installed: true,
		Version: "v1.0.0+1111111", InstalledVersion: "v1.0.0+1111111", Sig: "signed"})
	o.SetKnobAnswer("press")
	o.SetInstallRefusal("no_room", "the dial is full")
	srv := httptest.NewServer(o)
	defer srv.Close()
	a := k1Post(t, srv, "hue", "Hue", "v0.9.0+0000000")
	if a.status != 200 || a.reply["state"] != "confirming" || a.tryCode != "no_room" || a.tryWhy != "the dial is full" {
		t.Errorf("a refusal behind the knob -> %d %s, try %q %q", a.status, a.body, a.tryWhy, a.tryCode)
	}
	// An unknown code is the firmware's default kind.
	o.SetKnobAnswer("")
	o.SetInstallRefusal("gremlins", "x")
	if a := k1Post(t, srv, "hue", "Hue", "v2.0.0+5555555"); a.status != 500 || a.reply["error"] != "install_failed" {
		t.Errorf("an unknown filed code -> %d %s, want 500 install_failed", a.status, a.body)
	}
}

// Every string in the reply is escaped: a title with a quote and a backslash in it still
// parses, and the same_version detail round-trips it.
func TestK1OrbInstallReplyEscapesTheTitle(t *testing.T) {
	title := `Say "hi" \ bye`
	o := New().WithCardApps(CardApp{Stem: "hue", Slug: "hue", Title: title, Installed: true,
		Version: "v1.0.0+1111111", InstalledVersion: "v1.0.0+1111111", Sig: "signed"})
	srv := httptest.NewServer(o)
	defer srv.Close()
	a := k1Post(t, srv, "hue", "-", "-") // k1Post fails the test if the reply does not parse
	if want := title + " v1.0.0+1111111 is already installed"; a.status != 409 || a.reply["detail"] != want || a.tryWhy != want {
		t.Errorf("an escaped title -> %d %s (try_why %q), want detail %q", a.status, a.body, a.tryWhy, want)
	}
}

// k1RowIn is k1Row over a listing already read.
func k1RowIn(t *testing.T, listing, slug string) map[string]any {
	t.Helper()
	var got struct {
		Installed []map[string]any `json:"installed"`
	}
	if err := json.Unmarshal([]byte(listing), &got); err != nil {
		t.Fatalf("apps body is not JSON: %s", listing)
	}
	for _, r := range got.Installed {
		if r["slug"] == slug {
			return r
		}
	}
	return nil
}
