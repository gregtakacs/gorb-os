package main

import (
	"encoding/json"
	"errors"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/orbfake"
)

// words-all (B25/B26): the install and theme streams, the theme doors, the read-ahead's note and
// the Wi-Fi update's refusal all say their sentences as words. Each test provokes one and reads
// the three halves together: the code a page draws, the vars it fills, and the English every
// other reader still gets word for word.

// ndjsonLines is a streamed answer's frames, in order.
func ndjsonLines(t *testing.T, body string) []map[string]any {
	t.Helper()
	var out []map[string]any
	for _, l := range strings.Split(strings.TrimSpace(body), "\n") {
		var m map[string]any
		if err := json.Unmarshal([]byte(l), &m); err != nil {
			t.Fatalf("a stream line is not JSON: %v (%q)", err, l)
		}
		out = append(out, m)
	}
	return out
}

// A theme push is a stream whose plan labels and step notes are words, with the theme's name a var.
func TestTheThemePushSaysItsLinesInWords(t *testing.T) {
	s, ip, _, _ := fakeOrbHub(t)
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "zephyr.orbtheme"), orbfake.Container("zephyr"), 0o644); err != nil {
		t.Fatalf("shelf: %v", err)
	}
	s.lib = &Library{ThemesDir: dir}
	rec := postTheme(t, s, "/api/library/push?kind=theme&name=zephyr&ip="+ip, "")
	if rec.Code != http.StatusOK {
		t.Fatalf("push status = %d body %s", rec.Code, rec.Body)
	}
	lines := ndjsonLines(t, rec.Body.String())
	plan, _ := lines[0]["plan"].([]any)
	if len(plan) == 0 {
		t.Fatalf("the push's first line is no plan: %v", lines[0])
	}
	first, _ := plan[0].(map[string]any)
	vars, _ := first["vars"].(map[string]any)
	if first["code"] != "hub.line.install.plan-copying-to-the-sd-card" || vars["what"] != "zephyr" ||
		first["label"] != "Copying zephyr to the orb's SD card" {
		t.Errorf("the plan's first row reads %v", first)
	}
	var storing, done map[string]any
	for _, l := range lines {
		switch l["action"] {
		case "storing":
			storing = l
		case "done":
			done = l
		}
	}
	if storing == nil || storing["code"] != "hub.line.theme.copying-it-to-flash" ||
		storing["note"] != "the orb is copying it from the card to its flash" {
		t.Errorf("the storing line reads %v", storing)
	}
	if done == nil || !strings.HasPrefix(asString(done["code"]), "hub.line.theme.") || asString(done["note"]) == "" ||
		hubSentence(asString(done["code"]), nil) != done["note"] {
		t.Errorf("the done line reads %v", done)
	}
}

// A push refused before its stream begins answers its code, and its English is unchanged.
func TestThePushRefusesAKindInWords(t *testing.T) {
	s, ip, _, _ := fakeOrbHub(t)
	env := decodeEnv(t, postTheme(t, s, "/api/library/push?kind=font&name=x&ip="+ip, ""))
	vars, _ := env["vars"].(map[string]any)
	if env["code"] != "hub.refuse.kind-must-be-app-or-theme" || vars["kind"] != "font" ||
		env["error"] != `kind must be app or theme, not "font"` {
		t.Errorf("the push's kind refusal reads %v", env)
	}
}

// The theme doors' shared gate refuses in words: no address, and an address the hub never learned.
func TestTheThemeGateRefusesInWords(t *testing.T) {
	s, _, _, _ := fakeOrbHub(t)
	env := decodeEnv(t, postTheme(t, s, "/api/theme/list", themeBody("", "")))
	if env["code"] != "hub.refuse.no-orb-address-given" ||
		env["error"] != "no orb address given — enter it on the Manage card first" {
		t.Errorf("the no-address refusal reads %v", env)
	}
	env = decodeEnv(t, postTheme(t, s, "/api/theme/list", themeBody("10.9.8.7", "")))
	vars, _ := env["vars"].(map[string]any)
	if env["code"] != "hub.refuse.the-hub-will-not-dial" || vars["ip"] != "10.9.8.7" ||
		env["error"] != "the hub will not dial 10.9.8.7: it is not an orb address this hub learned over USB or was given. Enter the orb's address on the Manage card first." {
		t.Errorf("the unlearned-address refusal reads %v", env)
	}
}

// A patient wait's beat nests the wait's own sentence in its vars, and a device error the hub words
// rides as a sentence too.
func TestABeatAndADeviceSentenceAreWords(t *testing.T) {
	var got installStep
	beat := beatFor(func(st installStep) { got = st }, "theme", refuse("hub.line.theme.waiting-for-the-store"))
	beat(40*time.Second, 600*time.Second, errors.New("dial tcp: i/o timeout"))
	want := "waiting for the orb to store the theme — still waiting for the orb: 40s of 600s (it does not answer while it works; that is expected)"
	if got.Note != want || got.Code != "hub.line.install.still-waiting-silent" || got.Vars["elapsed"] != 40 {
		t.Errorf("the beat reads %q (%s, %v)", got.Note, got.Code, got.Vars)
	}
	b, _ := json.Marshal(got)
	if !strings.Contains(string(b), `"doing":{"code":"hub.line.theme.waiting-for-the-store","vars":{}}`) {
		t.Errorf("the beat's wait does not ride as words: %s", b)
	}
	err := plainDeviceErr(errors.New("dial tcp 1.2.3.4:80: connect: connection refused"), 0)
	st := installStep{Step: "clock", Action: "refused"}.sayErr(refuse("hub.line.install.writing-to-the-card", "name", "clock", "err", errWords(err)))
	if st.Code != "hub.line.install.writing-to-the-card" ||
		st.Note != "writing clock to the card: the orb refused the connection — it reboots after a card write, so it may be coming back up" {
		t.Errorf("a worded device error reads %q (%s)", st.Note, st.Code)
	}
	if r, ok := st.Vars["err"].(*hubRefusal); !ok || r.Code != "hub.line.device.refused-the-connection" {
		t.Errorf("the device sentence rides as %#v", st.Vars["err"])
	}
	// an error that is not the hub's is its text, as before
	if st := (installStep{}).sayErr(errors.New("the orb's own words")); st.Note != "the orb's own words" || st.Code != "" {
		t.Errorf("an orb's sentence reads %+v", st)
	}
}

// The read-ahead's note is words beside its English; an empty note stays an empty string.
func TestTheWarmNoteIsWords(t *testing.T) {
	s := newHub()
	s.warmPass = map[string]*warmRun{"10.0.0.5": {phase: "failed", note: refuse("hub.line.warm.plane-cut-for-a-page-read", "id", "clock-x")}}
	v := s.warmView("10.0.0.5")
	if v["note"] != "plane clock-x cut for a page read" || v["code"] != "hub.line.warm.plane-cut-for-a-page-read" {
		t.Errorf("the warm view reads %v", v)
	}
	s.warmPass["10.0.0.6"] = &warmRun{phase: "planes"}
	if v := s.warmView("10.0.0.6"); v["note"] != "" || v["code"] != nil {
		t.Errorf("a pass with nothing to say reads %v", v)
	}
}

// The update's refusal carries the orb's reason as a nested sentence, itself nesting the hub's
// fallback word, and reads in English exactly as deviceReason always did.
func TestTheUpdateReasonIsNestedWords(t *testing.T) {
	why := deviceReasonWords(json.RawMessage(`{"error":"same_version"}`))
	r := refuse("hub.refuse.the-orb-refused-the-update", "why", "rejected", "reason", why)
	if r.Error() != "the orb refused the update, and nothing changed on it: rejected — the orb already runs that firmware" {
		t.Errorf("the refusal reads %q", r.Error())
	}
	b, _ := json.Marshal(r)
	if !strings.Contains(string(b), `"reason":{"code":"hub.refuse.update-why-same-version","vars":{"version":{"code":"hub.refuse.update-why-that-firmware","vars":{}}}}`) {
		t.Errorf("the refusal marshals as %s", b)
	}
	if deviceReason(nil) != "" || deviceReasonWords(nil) != "" {
		t.Error("an empty body has a reason")
	}
}
