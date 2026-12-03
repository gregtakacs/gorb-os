package main

import (
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/esprom"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/firmware"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfleet"
)

// adopt.go's two doors, tested against the real double rather than a hand-rolled
// reply: the fake answers /api/v1/status the way orb_net.c does, which is the
// only answer the add dialog is allowed to trust, and it stages /api/v1/ota the
// way the bootloader does, which is the only shape the update handler may drive.

// fakeOrbServer hosts one fake device and points the hub's three dial clients at
// its port. The address every test dials is loopback, which the add dialog does
// not refuse — see adopt.go for why the bench is the exception.
func fakeOrbServer(t *testing.T, s *Server, o *orbfake.Orb) (string, string) {
	t.Helper()
	srv := httptest.NewServer(o)
	t.Cleanup(srv.Close)
	_, port, _ := strings.Cut(strings.TrimPrefix(srv.URL, "http://"), ":")
	s.orb.DevicePort = port
	s.device.DevicePort = port
	s.ota.DevicePort = port
	return "127.0.0.1", port
}

func postJSONHandler(t *testing.T, h http.HandlerFunc, body string) (int, map[string]any) {
	t.Helper()
	req := httptest.NewRequest(http.MethodPost, "/", strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	rec := httptest.NewRecorder()
	h(rec, req)
	var out map[string]any
	_ = json.Unmarshal(rec.Body.Bytes(), &out)
	return rec.Code, out
}

// The dialog's promise in two halves: an orb answering earns a row and a grant,
// and anything else — including a host that answers with something that is not
// an orb — earns a refusal and no change to the hub at all. A typed typo must
// cost the operator one sentence, not a poisoned address book.
func TestAddByIPAdoptsOnlyAnAnsweringOrb(t *testing.T) {
	s := newHub()
	o := orbfake.New()
	o.SetAddress("44bd8d782618", "127.0.0.1")
	o.SetFirmware("v1.0.0+aaaaaaa")
	ip, port := fakeOrbServer(t, s, o)

	code, env := postJSONHandler(t, s.handleOrbAdd, fmt.Sprintf(`{"ip":%q}`, ip))
	if code != http.StatusOK || env["ok"] != true {
		t.Fatalf("add of an answering orb refused: %d %v", code, env["error"])
	}
	if env["data"].(map[string]any)["mac"] != "44bd8d782618" {
		t.Errorf("the row arrived with the wrong mac: %v", env["data"])
	}
	if _, ok := s.fleet.ByMAC("44bd8d782618"); !ok {
		t.Error("the answering orb never became a fleet row")
	}
	if !s.grants.allowed(ip) || s.grants.bound(ip) == "" {
		t.Error("the adopted address was not granted, or was granted unbound")
	}

	// A host that answers with a shape that is not an orb gets refused, and the
	// hub must not have moved: no grant, no row.
	not := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		fmt.Fprint(w, `{"product":"toaster","toast":"done"}`)
	}))
	t.Cleanup(not.Close)
	_, nport, _ := strings.Cut(strings.TrimPrefix(not.URL, "http://"), ":")
	s.device.DevicePort = nport
	code, env = postJSONHandler(t, s.handleOrbAdd, `{"ip":"127.0.0.1"}`)
	if code == http.StatusOK || env["ok"] == true {
		t.Errorf("a toaster was adopted: %d %v", code, env)
	}
	if s.grants.allowed("198.18.0.1") {
		t.Error("a refused add learned an address anyway")
	}
	s.device.DevicePort = port

	for _, bad := range []string{"example.com", "999.1.1.1", "", "10.0.0.0.1"} {
		code, env = postJSONHandler(t, s.handleOrbAdd, fmt.Sprintf(`{"ip":%q}`, bad))
		if code == http.StatusOK && env["ok"] == true {
			t.Errorf("%q was accepted as an address", bad)
		}
	}
}

// The bundle the update tests run on: a real WriteBundle with a stamped app
// descriptor, because the version gate reads the bundle's stamp out of the
// image's own bytes and no shortcut is honest about that.

// The update door's gates, in the order they fire: an address the hub will not
// dial, a stamp that is not an upgrade, and only then the two device requests
// that do the work — stage into the spare slot, reboot into it.
func TestOrbUpdateGatesThenStagesAndReboots(t *testing.T) {
	s := newHub()
	s.adoptFirmware(stampedBundle(t, "v1.0.13+aaaaaaa"))
	o := orbfake.New()
	o.SetAddress("44bd8d782618", "127.0.0.1")
	o.SetFirmware("v1.0.0+aaaaaaa")
	o.SetOTANextFW("v1.0.13+aaaaaaa")
	ip, _ := fakeOrbServer(t, s, o)

	// Ungated: mayDial refuses before any dial at all.
	code, env := postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q}`, ip))
	if env["ok"] == true || !strings.Contains(fmt.Sprint(env["error"]), "will not dial") {
		t.Fatalf("update of an ungranted address: %d %v", code, env["error"])
	}

	// Granted, and the downgrade refusal says what the hub carries against what the
	// orb runs and names the knob, because K1's orb asks before it takes a build
	// that is not provably newer (docs/signing.md §5, ruling 56).
	s.grants.learnAs(ip, "44:bd:8d:78:26:18")
	o.SetFirmware("v9.9.9+bbbbbbb")
	_, env = postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q}`, ip))
	if env["ok"] == true || !strings.Contains(fmt.Sprint(env["error"]), "needs a knob press on the orb") {
		t.Errorf("a downgrade was not refused as one: %v", env["error"])
	}
	// The refusal is also a contract with the page, which must recognise a
	// downgrade without parsing prose and know that a second press exists. The
	// fields are the whole mechanism: read them or do not offer the retry.
	if env["overridable"] != true {
		t.Errorf("a downgrade refusal must carry overridable:true so the modal can offer one confirm: %v", env)
	}
	if env["verdict"] != "downgrade" {
		t.Errorf("a downgrade refusal must carry verdict \"downgrade\", got %v", env["verdict"])
	}
	// Forced, the same downgrade is pushed — with a hand on the orb's knob to
	// answer the card it paints. Rollback is enabled in the bootloader, so the orb
	// reverts an image that never validates and the operator's judgement is a press
	// rather than a refusal; the hub's half of the record is the log line §5 wants.
	o.SetKnobAnswer("press")
	hubLog := strings.Builder{}
	restoreLog := swapLogOutput(&hubLog)
	_, env = postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q,"force":true}`, ip))
	restoreLog()
	if env["ok"] != true {
		t.Errorf("a forced downgrade was not pushed: %v", env["error"])
	}
	if !strings.Contains(hubLog.String(), "downgrade over Wi-Fi") ||
		!strings.Contains(hubLog.String(), "v9.9.9+bbbbbbb -> v1.0.13+aaaaaaa") {
		t.Errorf("the hub logged no downgrade of record: %q", hubLog.String())
	}
	// A no-op gets no retry: forcing it would reboot a board to change nothing, and
	// since K1 the second press does not exist for it at all.
	o.SetFirmware("v1.0.13+aaaaaaa")
	_, env = postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q}`, ip))
	if env["overridable"] == true {
		t.Error("a no-op refusal carries overridable, so the modal would offer a press that changes nothing")
	}
	if env["verdict"] != "identical" {
		t.Errorf("a no-op refusal carries verdict %v, want \"identical\"", env["verdict"])
	}
	if env["ok"] == true || !strings.Contains(fmt.Sprint(env["error"]), "already runs this firmware") {
		t.Errorf("a same-version update was not refused as a no-op: %v", env["error"])
	}
	o.SetFirmware("v1.0.13+ccccccc-dirty")
	_, env = postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q}`, ip))
	if env["ok"] == true || env["overridable"] != true || env["verdict"] != "same-version" {
		t.Errorf("another build of the release was not offered a second press: %v", env)
	}
	o.SetFirmware("v1.0.0+aaaaaaa")
	o.SetOTANextFW("v1.0.13+aaaaaaa")

	// The upgrade path. The device must show the staged slot consumed by exactly
	// the reboot this handler sent, and the reply must carry both stamps: the
	// page renders the line "v1.0.0 → v1.0.13" out of the body, and a hub that
	// reported only one of them could not mean it.
	o.SetFirmware("v1.0.0+aaaaaaa")
	code, env = postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q}`, ip))
	if code != http.StatusOK || env["ok"] != true {
		t.Fatalf("the upgrade was refused: %d %v", code, env["error"])
	}
	data := env["data"].(map[string]any)
	if data["from"] != "v1.0.0+aaaaaaa" || data["to"] != "v1.0.13+aaaaaaa" {
		t.Errorf("the reply does not name both stamps: %v", data)
	}
	staged, booted, fw := o.OTAState()
	if staged != 0 || !booted {
		t.Errorf("the device did not take the two-request shape: staged=%d booted=%v", staged, booted)
	}
	if fw != "v1.0.13+aaaaaaa" {
		t.Errorf("after the reboot the orb reports %q, want the stamped version", fw)
	}

	// And a second request for the same board finds nothing to do: the gate is
	// live state, not a one-time permission.
	_, env = postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q}`, ip))
	if env["ok"] == true {
		t.Error("the update door opened twice for one image")
	}
}

// The New Orb gate reads one fact off the port list — the vendor is Espressif —
// and one absence: no orb has ever answered as that MAC. The unit half of that
// is theVID test below; the product id must not enter the decision, because the
// board in download mode and the board mid-boot-loop enumerate differently and
// the door must find both.
func TestEspressifGateIgnoresProductID(t *testing.T) {
	yes := esprom.USBClass{Known: true, Vendor: 0x303A, Product: 0x1001}
	dl := esprom.USBClass{Known: true, Vendor: 0x303A, Product: 0x0002}
	ard := esprom.USBClass{Known: true, Vendor: 0x2341, Product: 0x0043}
	unk := esprom.USBClass{Known: false}
	for _, tc := range []struct {
		u    esprom.USBClass
		want bool
	}{{yes, true}, {dl, true}, {ard, false}, {unk, false}} {
		if got := tc.u.IsEspressif(); got != tc.want {
			t.Errorf("IsEspressif(%#04x:%#04x known=%v) = %v, want %v",
				tc.u.Vendor, tc.u.Product, tc.u.Known, got, tc.want)
		}
	}
	if dl.IsOrbDevice() {
		t.Error("download mode must not read as a flashed orb")
	}
}
func stampedBundle(t *testing.T, version string) *firmware.Bundle {
	t.Helper()
	return stampedBundleSized(t, version, 4096)
}

// stampedBundleSized is stampedBundle with an app image padded by pad bytes.
func stampedBundleSized(t *testing.T, version string, pad int) *firmware.Bundle {
	t.Helper()
	desc := make([]byte, 300)
	desc[0], desc[1], desc[2], desc[3] = 0x32, 0x54, 0xCD, 0xAB
	copy(desc[16:48], version)
	copy(desc[48:80], "gorb-os")
	copy(desc[80:96], "01:58:41")
	copy(desc[96:112], "Oct 14 2026")
	copy(desc[112:144], "v5.5")
	head := make([]byte, 24)
	head[0], head[1], head[2], head[3] = 0xE9, 0x01, 0x02, 0x22
	head[12], head[13] = 0x09, 0x00
	app := append(append(head, desc...), strings.Repeat("x", pad)...)
	table := make([]byte, 64)
	table[0], table[1], table[2], table[3] = 0xAA, 0x50, 0x01, 0x02
	manifest := []byte(`{"flash_settings":{"flash_mode":"dio","flash_size":"16MB"},` +
		`"flash_files":{"0x0":"bootloader.bin","0x8000":"partition-table.bin",` +
		`"0x20000":"gorb-os.bin"}}`)
	files := map[string][]byte{
		"bootloader.bin":      head,
		"partition-table.bin": table,
		"gorb-os.bin":         app,
	}
	blob, err := firmware.WriteBundle(manifest, func(rel string) ([]byte, error) {
		data, ok := files[rel]
		if !ok {
			return nil, fmt.Errorf("no such image %q", rel)
		}
		return data, nil
	})
	if err != nil {
		t.Fatalf("WriteBundle: %v", err)
	}
	b, err := firmware.Load(blob, "stamped.zip")
	if err != nil {
		t.Fatalf("Load: %v", err)
	}
	return b
}

// The update's two promises past the flash itself: the row learns the new stamp
// the moment the push commits — the amber badge is a comparison of the cached
// stamp, so a card that still promises the update it just took is a card that
// lies while the board reboots — and the progress route reports how far a push
// got, because the orb answers no HTTP at all mid-upload (h_ota holds the one
// httpd task), which leaves the hub as the only witness with a number.
func TestOrbUpdateFoldsRowAndTracksProgress(t *testing.T) {
	s := newHub()
	s.adoptFirmware(stampedBundle(t, "v1.0.13+aaaaaaa"))
	o := orbfake.New()
	o.SetAddress("44bd8d782618", "127.0.0.1")
	o.SetFirmware("v1.0.0+aaaaaaa")
	o.SetOTANextFW("v1.0.13+aaaaaaa")
	ip, _ := fakeOrbServer(t, s, o)
	s.grants.learnAs(ip, "44:bd:8d:78:26:18")
	if _, err := s.fleet.Observe(orbfleet.Observation{
		MAC: "44bd8d782618", Instance: "orb-782618", IP: ip, FW: "v1.0.0+aaaaaaa",
		State: "normal", At: time.Now(),
	}); err != nil {
		t.Fatalf("seeding the row: %v", err)
	}

	// Before any push the tracker is idle and the row reads as an upgrade.
	_, env := getJSONHandler(t, s.handleOrbUpdateProgress, ip)
	if d := env["data"].(map[string]any); d["phase"] != "idle" {
		t.Errorf("progress before any push: %v, want idle", d["phase"])
	}
	rows := []orbRow{{FW: "v1.0.0+aaaaaaa"}}
	s.annotateUpdate(rows)
	if !rows[0].Update {
		t.Fatal("the seeded row did not read as an upgrade before the push")
	}

	code, env := postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q}`, ip))
	if code != http.StatusOK || env["ok"] != true {
		t.Fatalf("the upgrade was refused: %d %v", code, env["error"])
	}

	// The fold: the row wears the pushed stamp without waiting for a
	// re-announce, and the amber verdict computed from it is no longer upgrade.
	row, ok := s.fleet.Look("44bd8d782618")
	if !ok || row.FW != "v1.0.13+aaaaaaa" {
		t.Fatalf("the row did not fold the pushed stamp: %+v", row)
	}
	rows = []orbRow{{FW: row.FW}}
	s.annotateUpdate(rows)
	if rows[0].Update {
		t.Error("the amber badge still reads upgrade after the push it just took")
	}

	// The tracker: a committed push stands reported as rebooting, whole.
	_, env = getJSONHandler(t, s.handleOrbUpdateProgress, ip)
	d := env["data"].(map[string]any)
	if d["phase"] != "rebooting" || d["pct"].(float64) != 100 || d["to"] != "v1.0.13+aaaaaaa" {
		t.Errorf("progress after the push: %v", d)
	}

	// A malformed address is refused, and a well-formed address with no push
	// history answers idle rather than 404.
	if code, env := getJSONHandlerRaw(t, s.handleOrbUpdateProgress, "?ip=example.com"); code == http.StatusOK && env["ok"] == true {
		t.Error("a non-IPv4 progress query was accepted")
	}
	_, env = getJSONHandler(t, s.handleOrbUpdateProgress, "198.18.0.7")
	if d := env["data"].(map[string]any); d["phase"] != "idle" {
		t.Errorf("unknown address progress: %v, want idle", d["phase"])
	}
}

// The race the hub lost once on real hardware: the board takes the staged slot,
// falls into the boot, and the reboot POST dies mid-flight — a dial timeout on
// a radio that is already restarting. The POST's silence proves nothing about
// the boot; the hub now reads the board's stamp back and calls the update what
// it was. Without that read, a push that landed is reported as the failure it
// was not, and the modal sits open over an orb that already wears the new face.
func TestALostRebootAckIsConfirmedByTheBoardItself(t *testing.T) {
	oldEvery, oldBudget := rebootConfirmEvery, rebootConfirmBudget
	rebootConfirmEvery, rebootConfirmBudget = 20*time.Millisecond, 5*time.Second
	defer func() { rebootConfirmEvery, rebootConfirmBudget = oldEvery, oldBudget }()

	s := newHub()
	s.adoptFirmware(stampedBundle(t, "v1.0.13+aaaaaaa"))
	o := orbfake.New()
	o.SetAddress("44bd8d782618", "127.0.0.1")
	o.SetFirmware("v1.0.0+aaaaaaa")
	o.SetOTANextFW("v1.0.13+aaaaaaa")
	o.SetRebootDies(1)
	ip, _ := fakeOrbServer(t, s, o)
	s.grants.learnAs(ip, "44:bd:8d:78:26:18")

	code, env := postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q}`, ip))
	if code != http.StatusOK || env["ok"] != true {
		t.Fatalf("a push the board booted was reported as a failure: %d %v", code, env["error"])
	}
	data := env["data"].(map[string]any)
	if data["rebooting"] != true || data["to"] != "v1.0.13+aaaaaaa" {
		t.Errorf("the lost-ack success does not read as a committed push: %v", data)
	}
	if staged, booted, fw := o.OTAState(); staged != 0 || !booted || fw != "v1.0.13+aaaaaaa" {
		t.Errorf("the board did not boot the slot: %+v", env["data"])
	}
	// The row folded the pushed stamp through the same path the acked push
	// uses, so the amber badge retires on the lost ack too.
	row, ok := s.fleet.Look("44bd8d782618")
	if ok && row.FW != "v1.0.13+aaaaaaa" {
		t.Errorf("the lost-ack fold left the row on %q", row.FW)
	}
}

// The same lost ack, and the board answers later still wearing the old stamp:
// that combination is the real refusal, and it must still end in the failure
// sentence — an update reported honest is an update the operator can retry.
func TestABoardAnsweringOldAfterALostRebootAckFailsHonestly(t *testing.T) {
	oldEvery, oldBudget := rebootConfirmEvery, rebootConfirmBudget
	rebootConfirmEvery, rebootConfirmBudget = 20*time.Millisecond, 200*time.Millisecond
	defer func() { rebootConfirmEvery, rebootConfirmBudget = oldEvery, oldBudget }()

	s := newHub()
	s.adoptFirmware(stampedBundle(t, "v1.0.13+aaaaaaa"))
	o := orbfake.New()
	o.SetAddress("44bd8d782618", "127.0.0.1")
	o.SetFirmware("v1.0.0+aaaaaaa")
	ip, _ := fakeOrbServer(t, s, o)
	s.grants.learnAs(ip, "44:bd:8d:78:26:18")

	// The reboot POST reaches nothing at all (no slot staged, nothing booted):
	// drop the connection every time it is asked, and leave the fake on its
	// old stamp answering status. The override says so here rather than the
	// bytes, because this is the board the bootloader rolled back: it took the
	// commit, the new image never validated, and it woke wearing the stamp it
	// came in with.
	o.SetOTANextFW("v1.0.0+aaaaaaa")
	o.SetRebootDies(99)
	code, env := postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q}`, ip))
	if env["ok"] == true {
		t.Fatal("a board that stayed old after the lost ack was reported as updated")
	}
	if !strings.Contains(fmt.Sprint(env["error"]), "did not acknowledge") {
		t.Errorf("the refusal does not name the lost ack: %v", env["error"])
	}
	if code == http.StatusOK {
		t.Error("a confirmed no-boot answered as a success")
	}
}

func getJSONHandler(t *testing.T, h http.HandlerFunc, ip string) (int, map[string]any) {
	t.Helper()
	return getJSONHandlerRaw(t, h, "?ip="+ip)
}

func getJSONHandlerRaw(t *testing.T, h http.HandlerFunc, query string) (int, map[string]any) {
	t.Helper()
	req := httptest.NewRequest(http.MethodGet, "/"+query, nil)
	rec := httptest.NewRecorder()
	h(rec, req)
	var out map[string]any
	_ = json.Unmarshal(rec.Body.Bytes(), &out)
	return rec.Code, out
}

// The K1 order's edges at the update door, one hub and one fake standing through them
// all: what force buys, what it does not, and which refusal sentence belongs to which
// device answer. Together these pin the half of docs/signing.md §5 the hub owns — the
// door refuses on the orb's rule, and the orb's own refusals reach the operator in the
// hub's words rather than as a status code.
func TestK1FirmwareOrderEdgesOnTheUpdateDoor(t *testing.T) {
	s := newHub()
	s.adoptFirmware(stampedBundle(t, "v1.0.13+aaaaaaa"))
	o := orbfake.New()
	o.SetAddress("44bd8d782618", "127.0.0.1")
	ip, _ := fakeOrbServer(t, s, o)
	s.grants.learnAs(ip, "44:bd:8d:78:26:18")

	// Identical, and forced: the one refusal force does not reach. The fake answers
	// status and nothing else — no OTA door was dialed, so no byte crossed and no slot
	// moved, which is the whole claim of the refusal.
	o.SetFirmware("v1.0.13+aaaaaaa")
	_, env := postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q,"force":true}`, ip))
	if env["ok"] == true || env["verdict"] != "identical" || env["overridable"] != false {
		t.Errorf("identical + force -> %v, want a verdict=identical overridable=false refusal", env)
	}
	for _, c := range o.Calls() {
		if strings.Contains(c, "/api/v1/ota") {
			t.Fatalf("the identical refusal still posted the image (%s)", c)
		}
	}

	// Older, forced, and the knob is turned down: the hub pushed as far as force can
	// push — the card went up and the owner declined it — and the hub's sentence says
	// nobody pressed and nothing changed, which is also what the fake's state says.
	o.SetFirmware("v9.9.9+bbbbbbb")
	o.SetKnobAnswer("turn")
	_, env = postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q,"force":true}`, ip))
	if env["ok"] == true || !strings.Contains(fmt.Sprint(env["error"]),
		"nobody pressed the knob on the orb within a minute; nothing changed") {
		t.Errorf("a turned-down forced push -> %v, want the knob refusal in the hub's words", env["error"])
	}
	if staged, _, fw := o.OTAState(); staged != 0 || fw != "v9.9.9+bbbbbbb" {
		t.Errorf("the turned-down push moved the board: staged=%d fw=%q", staged, fw)
	}

	// Newer, so the order gate is silent, and the seal answers instead: k1-2's sentence
	// names the verdict, and the hub adds the one fact the operator can act on — the
	// cable is the door that ignores keys.
	o.SetFirmware("v1.0.0+aaaaaaa")
	o.SetRefuseSignature("untrusted")
	_, env = postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q}`, ip))
	if env["ok"] == true || !strings.Contains(fmt.Sprint(env["error"]),
		"the orb refused the firmware's signature (untrusted)") ||
		!strings.Contains(fmt.Sprint(env["error"]), "the USB cable can flash anything") {
		t.Errorf("a seal refusal -> %v, want the signature sentence with the cable's exception", env["error"])
	}
	o.SetRefuseSignature("")

	// Another build of the same release, forced and pressed: the order says ask, the
	// press says yes, and the bytes differ, so it goes — same-version is overridable,
	// not identical, and the hub is not the one holding the key.
	o.SetFirmware("v1.0.13+ccccccc-dirty")
	o.SetKnobAnswer("press")
	hubLog := strings.Builder{}
	restoreLog := swapLogOutput(&hubLog)
	_, env = postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q,"force":true}`, ip))
	restoreLog()
	if env["ok"] != true {
		t.Errorf("a forced, pressed same-release rebuild was not pushed: %v", env["error"])
	}
	if !strings.Contains(hubLog.String(), "v1.0.13+ccccccc-dirty -> v1.0.13+aaaaaaa") {
		t.Errorf("the hub did not log the downgrade it forced: %q", hubLog.String())
	}

	// An orb reporting a stamp no parser reads is an `ask`, not a pass and not a
	// refusal: force plus the owner's press takes it, because the one fact the hub
	// cannot have — which way this push goes — is exactly the one the knob settles.
	o.SetFirmware("today's build, probably")
	_, env = postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q,"force":true}`, ip))
	if env["ok"] != true {
		t.Errorf("an unparseable orb stamp + force was not pushed: %v", env["error"])
	}
}

// Layout E (docs/specs/layout-e-design.md §4b): an image bigger than the orb's spare slot is
// refused by the orb before a byte is staged, and the operator reads why and what to do — a
// cable install once — rather than a status code. The fake answers this firmware's 413; an
// older orb's bare {"error":"too large","max":N} gets the hub's own sentence with the size.
func TestLayoutEUpdateTooLargeForTheSlot(t *testing.T) {
	s := newHub()
	s.adoptFirmware(stampedBundle(t, "v1.0.13+aaaaaaa"))
	app := s.firmwareBundle().AppImage()
	if len(app) == 0 {
		t.Fatal("the stamped bundle carries no app image")
	}
	o := orbfake.New()
	o.SetAddress("44bd8d782618", "127.0.0.1")
	ip, _ := fakeOrbServer(t, s, o)
	s.grants.learnAs(ip, "44:bd:8d:78:26:18")
	o.SetFirmware("v1.0.0+aaaaaaa")

	o.SetSlotBytes(int64(len(app)) - 1)
	_, env := postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q}`, ip))
	msg := fmt.Sprint(env["error"])
	if env["ok"] == true || !strings.Contains(msg, "nothing changed on it") ||
		!strings.Contains(msg, fmt.Sprintf("this firmware is %d bytes and this orb's update slot holds %d", len(app), len(app)-1)) ||
		!strings.Contains(msg, "over the USB cable") {
		t.Errorf("an image one byte over the slot -> %v, want the orb's cable sentence", env)
	}
	if staged, _, fw := o.OTAState(); staged != 0 || fw != "v1.0.0+aaaaaaa" {
		t.Errorf("the refused push moved the board: staged=%d fw=%q", staged, fw)
	}

	o.SetSlotBytes(int64(len(app)))
	if _, env = postJSONHandler(t, s.handleOrbUpdate, fmt.Sprintf(`{"ip":%q}`, ip)); env["ok"] != true {
		t.Errorf("an image exactly the slot's size was refused: %v", env["error"])
	}

	old := deviceReason(json.RawMessage(`{"error":"too large","max":2883584}`))
	if !strings.Contains(old, "update slot (2883584 bytes)") || !strings.Contains(old, "Orb Manager's cable install") ||
		!strings.Contains(old, "pairings, apps and themes stay") {
		t.Errorf("an older orb's bare 413 reads %q", old)
	}
	if bare := deviceReason(json.RawMessage(`{"error":"too large"}`)); !strings.Contains(bare, "smaller than this firmware") {
		t.Errorf("a 413 with no max reads %q", bare)
	}
}
