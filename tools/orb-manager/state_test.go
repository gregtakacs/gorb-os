package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// Remembered orb addresses. The proxy will not dial an address the hub has not
// learned, so a hub that forgets on restart makes the operator retype an address they
// already proved works. What is persisted is an address and nothing else.

func TestRememberedAddressesSurviveARestart(t *testing.T) {
	path := filepath.Join(t.TempDir(), "state.json")

	first := newHub()
	first.statePath = path
	first.grants.learn("192.168.2.31")
	first.setOrbIP("192.168.2.31")
	first.saveState()
	if _, err := os.Stat(path); err != nil {
		t.Fatalf("saveState wrote nothing: %v", err)
	}

	// A hub that has never seen this orb must refuse it first, or the comparison
	// below proves nothing.
	cold := newHub()
	if cold.grants.allowed("192.168.2.31") {
		t.Fatal("a fresh hub could already dial the address; the test is vacuous")
	}
	cold.statePath = path
	if n := cold.loadState(); n != 1 {
		t.Fatalf("loadState restored %d addresses, want 1", n)
	}
	if !cold.grants.allowed("192.168.2.31") {
		t.Error("the learned address did not come back")
	}
	if cold.currentOrbIP() != "192.168.2.31" {
		t.Errorf("the pre-fill address did not come back: %q", cold.currentOrbIP())
	}
}

// The file holds addresses only. A token, a passphrase, or firmware bytes in it would
// be a leak into the config dir, so the shapes that could cause one are pinned out.
func TestStateFileHoldsNoSecrets(t *testing.T) {
	path := filepath.Join(t.TempDir(), "state.json")
	s := newHub()
	s.statePath = path
	s.grants.learn("10.1.2.3")
	s.saveState()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	text := string(b)
	for _, leak := range []string{s.token, "passphrase", "ssid", "firmware"} {
		if leak != "" && strings.Contains(strings.ToLower(text), strings.ToLower(leak)) {
			t.Errorf("the state file mentions %q; only addresses belong there:\n%s", leak, text)
		}
	}
	var st hubState
	if err := json.Unmarshal(b, &st); err != nil {
		t.Fatalf("state file is not the documented shape: %v", err)
	}
	if st.Version != stateVersion {
		t.Errorf("version = %d, want %d", st.Version, stateVersion)
	}
	// SA1 step 3: the install id used to be the one thing in this file that was not an
	// address — an id, not a credential, that named this installation to a site the hub no
	// longer reaches. There is no field to leak now, and this asserts the file holds none:
	// the key appearing again would mean a per-installation identifier is being written to
	// disk for a hub that has nothing to send it to.
	if b2, err := os.ReadFile(path); err == nil {
		var keys map[string]json.RawMessage
		if err := json.Unmarshal(b2, &keys); err != nil {
			t.Fatal(err)
		}
		for _, banned := range []string{"install" + "Id", "token", "secret", "site"} {
			if _, bad := keys[banned]; bad {
				t.Errorf("the state file carries a %q key:\n%s", banned, b2)
			}
		}
	}
}

// A corrupt or hand-edited file must not become a dial list. The safe reading of
// damaged bytes is "nothing remembered", never "whatever the bytes said", because
// every entry in this set is an address the hub is willing to reach out to.
func TestStateRefusesJunkAndHostnames(t *testing.T) {
	cases := map[string]string{
		"truncated":       `{"version":1,"grants":{"10.0.0.1":`,
		"not json":        "orb=192.168.1.1",
		"hostnames":       `{"version":1,"grants":{"evil.example.com":1,"metadata":1}}`,
		"wrong port form": `{"version":1,"grants":{"10.0.0.1:80":1}}`,
		"ipv6":            `{"version":1,"grants":{"::1":1}}`,
	}
	for name, body := range cases {
		path := filepath.Join(t.TempDir(), "state.json")
		if err := os.WriteFile(path, []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
		s := newHub()
		s.statePath = path
		s.loadState()
		for _, ip := range []string{"evil.example.com", "metadata", "10.0.0.1:80", "10.0.0.1", "::1"} {
			if s.grants.allowed(ip) {
				t.Errorf("%s: %q entered the dialable set", name, ip)
			}
		}
	}
}

// A save that cannot write must leave the previous file intact rather than truncate
// it: the failure mode it protects against is a hub that loses the operator's whole
// list because one write went wrong.
func TestStateSaveFailureKeepsTheOldFile(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "state.json")
	s := newHub()
	s.statePath = path
	s.grants.learn("10.9.9.9")
	s.saveState()
	before, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(dir, 0o500); err != nil {
		t.Skipf("cannot make the directory read-only on this platform: %v", err)
	}
	defer os.Chmod(dir, 0o700)
	// Chmod returning nil does not mean the directory rejects writes. Windows
	// accepts the call and enforces nothing, so the save below would succeed and
	// this test would report a broken save path that is only unreachable. Probe
	// for the denial instead of trusting the call, and skip where it cannot be had.
	probe := filepath.Join(dir, "write-probe")
	err = os.WriteFile(probe, []byte("x"), 0o600)
	os.Remove(probe)
	if err == nil {
		t.Skip("this platform's file modes do not deny writes to the directory: a save cannot be made to fail here")
	}

	s.grants.learn("10.8.8.8")
	s.saveState()
	after, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("the state file vanished when a save failed: %v", err)
	}
	if string(after) != string(before) {
		t.Errorf("a failed save changed the file:\n%s\nwant\n%s", after, before)
	}
	if s.stateErr == nil {
		t.Error("a save that could not write reported no error")
	}
}

// A missing state file is a normal first run, not a fault to report.
func TestMissingStateFileIsQuiet(t *testing.T) {
	s := newHub()
	s.statePath = filepath.Join(t.TempDir(), "nope", "state.json")
	if n := s.loadState(); n != 0 {
		t.Errorf("loadState restored %d addresses from a file that does not exist", n)
	}
	if s.stateErr != nil {
		t.Errorf("a first run reported a state error: %v", s.stateErr)
	}
}

// The install id (§7.2, ruling 25): one per installation, minted once, read back ever
// after, and sent nowhere. The behaviour that matters is the one a hub cannot repair
// later — an id that changed between launches would be a different Orb Manager on the
// site's Connected list every morning, so the file, not the memory, is the authority.

// readHubState is the file as the next launch will see it.
func readHubState(t *testing.T, path string) hubState {
	t.Helper()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var st hubState
	if err := json.Unmarshal(b, &st); err != nil {
		t.Fatalf("state file is not the documented shape: %v\n%s", err, b)
	}
	return st
}

// This state test proves an upgrade-over-data path: a hubState written before step 2 may still
// carry the Updates list's stored refusals under a JSON key. The
// struct no longer has a field for it, so the loader must ignore that key and read everything
// else, and the next saveState must write no such key — the field disappears quietly rather than
// the load erroring or the key being rewritten forever.
func TestAnOldStateFileWithUpdateChoicesStillLoads(t *testing.T) {
	path := filepath.Join(t.TempDir(), "state.json")
	// A version-3 file as the previous step would have written it, plus the refusals key this
	// step stopped reading. The grant and the pre-fill address are the two things that must
	// still come back, which is why they are seeded here rather than a synthetic count alone.
	const old = `{"version":3,"lastIp":"192.168.2.31","grants":{"192.168.2.31":1700000000},` +
		`"updateChoices":{"clock@192.168.2.31":{"kind":"skip","at":1700000000}}}`
	if err := os.WriteFile(path, []byte(old), 0o600); err != nil {
		t.Fatal(err)
	}

	loaded := newHub()
	loaded.statePath = path
	if n := loaded.loadState(); n != 1 {
		t.Fatalf("loadState restored %d addresses from a file that carried the extra key, want 1", n)
	}
	if loaded.stateErr != nil {
		t.Fatalf("an unknown refusals key must not make the load fail: %v", loaded.stateErr)
	}
	if !loaded.grants.allowed("192.168.2.31") {
		t.Error("the grant did not come back just because the file had an unknown key")
	}
	if loaded.currentOrbIP() != "192.168.2.31" {
		t.Errorf("the pre-fill address did not come back: %q", loaded.currentOrbIP())
	}

	// The next save, driven by the hub's own state, must drop the key the loader ignored.
	loaded.saveState()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if len(b) == 0 {
		t.Fatal("saveState wrote nothing")
	}
	// saveState encodes with json.Marshal, which writes a key as `"name":` with no spaces, so
	// that exact lowercase run is the honest test for the field being re-emitted. (The key is
	// spelled lowercase on the wire; the removal is about the Go field, not this identifier.)
	if key := `"updateChoices":`; strings.Contains(string(b), key) {
		t.Errorf("saveState re-emitted the removed refusals key; the next hub must not carry it:\n%s", b)
	}
	// And the file must still be a valid state file of the current shape.
	if st := readHubState(t, path); st.Version != stateVersion {
		t.Errorf("after the round-trip the file is version %d, want %d", st.Version, stateVersion)
	}
}

// SA1 step 3 removed the State struct's install-id field along with the site it identified, and
// removal does not rewrite anyone's config dir. So a file written by an older hub may still carry
// that key: the loader must read everything it still understands, the load must not fail over a
// key with no field, and the next save the hub drives must drop the key for good rather than
// re-emit it. The same upgrade-over-data contract TestAnOldStateFileWithUpdateChoicesStillLoads
// pins for the refusals key step 2 removed, on a key step 3 removed.
func TestAnOldStateFileWithAStaleInstallIdKeyStillLoadsAndTheKeyGoes(t *testing.T) {
	// The config dir is a temp one, so the launch path this test drives resolves the file it
	// seeds and nothing the machine already has.
	cfg := t.TempDir()
	t.Setenv("XDG_CONFIG_HOME", cfg)
	t.Setenv("HOME", cfg)
	if err := os.MkdirAll(filepath.Join(cfg, "orb-manager"), 0o700); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(cfg, "orb-manager", "state.json")
	// A file as the previous release wrote it: the same version number, the grant and the
	// pre-fill address that must come back, and the per-installation id this release stopped
	// keeping. Spelled in two pieces because a whole identifier written out here would read as
	// a field this package still has.
	const old = `{"version":3,"lastIp":"192.168.2.31","grants":{"192.168.2.31":1700000000},` +
		`"install` + `Id":"0123456789abcdef0123456789abcdef"}`
	if err := os.WriteFile(path, []byte(old), 0o600); err != nil {
		t.Fatal(err)
	}

	// armState is what a launch runs, and it resolves the file itself: the point of driving
	// this through armState rather than loadState is that the release's own first move over an
	// older file must neither fail nor rewrite it.
	loaded := newHub()
	loaded.armState()
	if n := loaded.loadState(); n != 1 {
		t.Fatalf("loadState restored %d addresses from a file that carried the extra key, want 1", n)
	}
	if loaded.statePath != path {
		t.Fatalf("armState resolved %q, want the file this test seeded", loaded.statePath)
	}
	if loaded.stateErr != nil {
		t.Fatalf("an unknown id key must not make the load fail: %v", loaded.stateErr)
	}
	if !loaded.grants.allowed("192.168.2.31") {
		t.Error("the grant did not come back just because the file had an unknown key")
	}
	if loaded.currentOrbIP() != "192.168.2.31" {
		t.Errorf("the pre-fill address did not come back: %q", loaded.currentOrbIP())
	}

	// The next save, driven by the hub's own state, drops the key the loader ignored.
	loaded.saveState()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if len(b) == 0 {
		t.Fatal("saveState wrote nothing")
	}
	if key := `"install` + `Id":`; strings.Contains(string(b), key) {
		t.Errorf("saveState re-emitted the removed id key; the next hub must not carry it:\n%s", b)
	}
	if st := readHubState(t, path); st.Version != stateVersion {
		t.Errorf("after the round-trip the file is version %d, want %d", st.Version, stateVersion)
	}
	if readHubState(t, path).Grants["192.168.2.31"] == 0 {
		t.Error("dropping the removed key took the remembered grant with it")
	}
}

// The other half of the same removal: a hub with no state file at all must come up clean without
// minting anything, because there is no longer an identifier to mint on a first run. armState is
// forbidden from writing in that case, which is what keeps a read-only or unwritable config dir
// from becoming a startup failure now that nothing needs to be persisted at first launch.
func TestAFreshHubMintsNothingAndWritesNoStateFile(t *testing.T) {
	cfg := t.TempDir()
	t.Setenv("XDG_CONFIG_HOME", cfg)
	t.Setenv("HOME", cfg)
	path := filepath.Join(cfg, "orb-manager", "state.json")
	s := newHub()
	s.armState()
	if s.stateErr != nil {
		t.Errorf("a first run reported a state error: %v", s.stateErr)
	}
	if _, err := os.Stat(path); !os.IsNotExist(err) {
		t.Errorf("armState wrote a state file at %s on a clean first run: %v", path, err)
	}
}

// SA1b (ruling 58, as the owner clarified it): the map tool has its internet default back,
// so this upgrade path goes the other way from the way SA1 step 4 wrote it. A v1.x hub
// answered GET /api/maps/source with OpenFreeMap's planet, and an owner who never touched the
// row has that string in their state file by now; the hub they upgrade to must go on fetching
// the maps that owner had. The load runs the value through mapsURL, which accepts it, and the
// only thing it still refuses is a URL the tool could not use whatever its host.
func TestAnInternetMapSourceFromAnOlderHubIsKept(t *testing.T) {
	cfg := t.TempDir()
	t.Setenv("XDG_CONFIG_HOME", cfg)
	t.Setenv("HOME", cfg)
	if err := os.MkdirAll(filepath.Join(cfg, "orb-manager"), 0o700); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(cfg, "orb-manager", "state.json")
	// A file as the previous release wrote it: a remembered orb, the pre-fill address,
	// and the map source that release considered the default.
	const old = `{"version":3,"lastIp":"192.168.2.31","grants":{"192.168.2.31":1700000000},` +
		`"mapTiles":"https://tiles.openfreemap.org/planet"}`
	if err := os.WriteFile(path, []byte(old), 0o600); err != nil {
		t.Fatal(err)
	}

	s := newHub()
	s.armState()
	if s.stateErr != nil {
		t.Fatalf("an internet map source must not make the load fail: %v", s.stateErr)
	}
	if n := s.loadState(); n != 1 {
		t.Fatalf("loadState restored %d addresses, want 1: the map field is the map's own", n)
	}
	if got := s.maps.source(); got != "https://tiles.openfreemap.org/planet" {
		t.Errorf("the hub came up fetching %q, want the source the file names", got)
	}
	if !s.grants.allowed("192.168.2.31") {
		t.Error("the map source took the remembered orb with it")
	}
	if s.currentOrbIP() != "192.168.2.31" {
		t.Errorf("the pre-fill address did not come back: %q", s.currentOrbIP())
	}

	// The next save keeps the behaviour rather than the string: that URL IS the default,
	// and the default is what this file leaves unstored, so an older hub's file converges
	// on a fresh hub's without the owner's maps changing at all.
	s.saveState()
	if got := readHubState(t, path).MapTiles; got != "" {
		t.Errorf("saveState wrote %q for the default source, want the field absent", got)
	}
	if got := s.maps.source(); got != defaultMapTiles {
		t.Errorf("after the save the tool fetches %q, want %q", got, defaultMapTiles)
	}
	if readHubState(t, path).Grants["192.168.2.31"] == 0 {
		t.Error("the round trip lost the remembered grant")
	}

	// A source that is not the default, on the owner's own network, is kept whole on the
	// same terms: the rule is the URL's shape, not where its host is.
	if err := os.WriteFile(path, []byte(`{"version":3,"grants":{},"mapTiles":`+
		`"http://192.168.1.20:8080/planet"}`), 0o600); err != nil {
		t.Fatal(err)
	}
	keep := newHub()
	keep.armState()
	keep.loadState()
	if got := keep.maps.source(); got != "http://192.168.1.20:8080/planet" {
		t.Errorf("a source on the owner's network: %q", got)
	}
	keep.saveState()
	if readHubState(t, path).MapTiles != "http://192.168.1.20:8080/planet" {
		t.Error("the kept source did not survive the save")
	}

	// What the load has always refused, and still does: a URL the tool cannot use at all
	// loads as no source, so the row falls back to the default rather than to a broken
	// promise the fetch would fail.
	if err := os.WriteFile(path, []byte(`{"version":3,"grants":{},"mapTiles":`+
		`"ftp://tiles.example.org/planet"}`), 0o600); err != nil {
		t.Fatal(err)
	}
	junk := newHub()
	junk.armState()
	junk.loadState()
	if got := junk.maps.stored(); got != "" {
		t.Errorf("a scheme the tool does not speak loaded as %q, want nothing stored", got)
	}
}
