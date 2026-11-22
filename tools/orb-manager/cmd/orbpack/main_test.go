package main

import (
	"archive/zip"
	"bytes"
	"encoding/binary"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/firmware"
)

// The release packer is the last place a version can still be decided, so it is the
// right place to refuse one. An end user flashes the built-in bundle with no choices
// made: shipping an unordered stamp would put the hub back to guessing upgrades from
// build timestamps, which is the defect the version scheme kills.

// orbpackManifest is idf.py's own shape, ../assets/ spelling and all — the form the
// packer must resolve against the build dir.
const orbpackManifest = `{"flash_settings":{"flash_mode":"dio","flash_size":"16MB"},` +
	`"flash_files":{"0x0":"bootloader/bootloader.bin","0x8000":"partition_table/partition-table.bin",` +
	`"0x11000":"ota_data_initial.bin","0x20000":"gorb-os.bin","0x420000":"../assets/clock_assets.bin"}}`

// appImageWithVersion builds an app image whose esp_app_desc_t declares version, so
// the packer sees exactly what a real build would report. The 24-byte header carries
// the ESP32-S3 chip ID at 12-13, because the hub's chip gate reads it and refuses an
// image that leaves it zero.
func appImageWithVersion(t *testing.T, version string) []byte {
	t.Helper()
	head := make([]byte, 24)
	head[0], head[1], head[2], head[3] = 0xE9, 0x01, 0x02, 0x22
	head[12], head[13] = 0x09, 0x00

	desc := make([]byte, 176)
	binary.LittleEndian.PutUint32(desc[0:4], 0xABCD5432)
	copy(desc[16:48], version)
	copy(desc[48:80], "gorb-os")
	copy(desc[80:96], "01:58:41")
	copy(desc[96:112], "Oct 12 2026")
	copy(desc[112:144], "v5.4")

	app := append(append([]byte{}, head...), desc...)
	return append(app, make([]byte, 512)...)
}

// writeBuildDir lays down the five images the manifest names, with the app image
// declaring the version under test.
func writeBuildDir(t *testing.T, version string) string {
	t.Helper()
	root := t.TempDir()
	build := filepath.Join(root, "build")
	table := make([]byte, 64)
	table[0], table[1], table[2], table[3] = 0xAA, 0x50, 0x01, 0x02
	binary.LittleEndian.PutUint32(table[4:], 0x9000)
	binary.LittleEndian.PutUint32(table[8:], 0x8000)
	copy(table[12:28], "nvs")
	boot := make([]byte, 24)
	boot[0], boot[1], boot[2], boot[3] = 0xE9, 0x01, 0x02, 0x22
	boot[12], boot[13] = 0x09, 0x00

	files := map[string][]byte{
		filepath.Join(build, "flasher_args.json"):                      []byte(orbpackManifest),
		filepath.Join(build, "bootloader", "bootloader.bin"):           boot,
		filepath.Join(build, "partition_table", "partition-table.bin"): table,
		filepath.Join(build, "ota_data_initial.bin"):                   bytes8k(),
		filepath.Join(build, "gorb-os.bin"):                            appImageWithVersion(t, version),
		filepath.Join(root, "assets", "clock_assets.bin"):              []byte("art"),
	}
	for p, data := range files {
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, data, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	return build
}

func bytes8k() []byte { return make([]byte, 8192) }

// TestOrbpackRefusesAnUnversionedBundle drives the release step's exit code, which
// is what `make firmware` and the shell both act on.
func TestOrbpackRefusesAnUnversionedBundle(t *testing.T) {
	out := filepath.Join(t.TempDir(), "orb-firmware.zip")

	// A pre-scheme stamp — a bare git describe — is refused outright.
	if rc := pack(writeBuildDir(t, "0fa0ba5-dirty"), out, false, false); rc != 1 {
		t.Errorf("pack of an unversioned build returned %d, want 1", rc)
	}

	// -force is the bench escape hatch, and it must still produce a loadable bundle.
	if rc := pack(writeBuildDir(t, "0fa0ba5-dirty"), out, true, false); rc != 0 {
		t.Errorf("pack of an unversioned build with -force returned %d, want 0", rc)
	}

	// A declared version ships with no flag at all.
	if rc := pack(writeBuildDir(t, "v1.0.0+e1a2b3c"), out, false, false); rc != 0 {
		t.Errorf("pack of a versioned build returned %d, want 0", rc)
	}
}

// TestOrbpackRefusesADirtyBuild: a -dirty stamp is refused before anything is
// written, so the committed bundle survives the refusal; -force still packs it.
func TestOrbpackRefusesADirtyBuild(t *testing.T) {
	out := filepath.Join(t.TempDir(), "orb-firmware.zip")
	if err := os.WriteFile(out, []byte("committed"), 0o644); err != nil {
		t.Fatal(err)
	}
	if rc := pack(writeBuildDir(t, "v1.0.0+e1a2b3c-dirty"), out, false, false); rc != 1 {
		t.Errorf("pack of a dirty build returned %d, want 1", rc)
	}
	if got, _ := os.ReadFile(out); string(got) != "committed" {
		t.Error("a refused pack overwrote the bundle")
	}
	if rc := pack(writeBuildDir(t, "v1.0.0+e1a2b3c-dirty"), out, true, false); rc != 0 {
		t.Errorf("pack of a dirty build with -force returned %d, want 0", rc)
	}
}

// The refusal has to say what to do next, because the person hitting it is mid-
// release and the flag is not the answer they want. Pinned on the source rather than
// a captured pipe, which is how this suite reads a handler's contract elsewhere.
func TestOrbpackRefusalNamesTheFix(t *testing.T) {
	src, err := os.ReadFile("main.go")
	if err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{"refusing to ship", "Write version.txt, reconfigure, rebuild", "Commit, reconfigure, rebuild", "-force overrides this for a bench build"} {
		if !strings.Contains(string(src), want) {
			t.Errorf("the refusal no longer says %q", want)
		}
	}
}

// TestOrbpackWithoutFlashJSONWritesTodayBundle: the switch is a switch. Absent, the
// packer's output is the bundle this step shipped with — every member today's layout
// has, and not one more — so an Orb Manager built before O0 loads the file unchanged.
func TestOrbpackWithoutFlashJSONWritesTodayBundle(t *testing.T) {
	out := filepath.Join(t.TempDir(), "orb-firmware.zip")
	build := writeBuildDir(t, "v1.8.4+e1a2b3c")
	if rc := pack(build, out, false, false); rc != 0 {
		t.Fatalf("pack returned %d, want 0", rc)
	}
	blob, err := os.ReadFile(out)
	if err != nil {
		t.Fatal(err)
	}
	if names := zipNames(t, blob); hasFlashJSON(names) {
		t.Errorf("the bundle carries %s without the flag: members %v", "flash.json", names)
	}
	if b, err := firmware.Load(blob, "orb-firmware.zip"); err != nil {
		t.Errorf("Load: %v", err)
	} else if len(b.Images) != 5 {
		t.Errorf("images = %d, want the five the fixture manifest names", len(b.Images))
	}
}

// TestOrbpackFlashJSONWritesThePlan: present, the packer writes the bundle with the
// member, and the member carries the release's own version — the app image's stamp
// stripped to its declared form, so the file, the panel and the asset name spell the
// release the same way.
func TestOrbpackFlashJSONWritesThePlan(t *testing.T) {
	out := filepath.Join(t.TempDir(), "orb-firmware.zip")
	build := writeBuildDir(t, "v1.8.3+e1a2b3c")
	if rc := pack(build, out, false, true); rc != 0 {
		t.Fatalf("pack with -flashjson returned %d, want 0", rc)
	}
	blob, err := os.ReadFile(out)
	if err != nil {
		t.Fatal(err)
	}
	if names := zipNames(t, blob); !hasFlashJSON(names) {
		t.Errorf("the bundle carries no flash.json with -flashjson: members %v", names)
	} else if names[0] != "flash.json" {
		t.Errorf("members are %v: flash.json goes in first, so a reader that stops early has still been told the plan", names)
	}
	doc := flashJSONMember(t, blob)
	if doc.Format != 1 {
		t.Errorf("format = %v, want 1", doc.Format)
	}
	if doc.Version != "v1.8.3" {
		t.Errorf("version = %q, want the stamp v1.8.3+e1a2b3c declared down to v1.8.3", doc.Version)
	}
	if doc.Chip != "esp32s3" {
		t.Errorf("chip = %q, want esp32s3 — the one target this repo builds", doc.Chip)
	}
	if len(doc.Plans.Full.Images) != 5 {
		t.Errorf("the plan names %d images, want the five the manifest lists", len(doc.Plans.Full.Images))
	}
	for _, img := range doc.Plans.Full.Images {
		if !strings.HasPrefix(img.File, "images/") {
			t.Errorf("the plan names %q, outside images/", img.File)
		}
	}
	if doc.Plans.Full.Erase != "chip" || doc.Plans.Update.Erase != "none" {
		t.Errorf("erases = %q/%q, want chip and none", doc.Plans.Full.Erase, doc.Plans.Update.Erase)
	}
	// The bundle is still the hub's own artifact: the member is validated by the loader a
	// flash goes through, which is what makes -flashjson a promise rather than a file.
	if _, err := firmware.Load(blob, "orb-firmware.zip"); err != nil {
		t.Errorf("Load: %v", err)
	}
}

// A bench build shipped with -force has no declared version to write, and the file says
// what the bundle is rather than inventing one.
func TestOrbpackFlashJSONOnAForcedBenchBuild(t *testing.T) {
	out := filepath.Join(t.TempDir(), "orb-firmware.zip")
	if rc := pack(writeBuildDir(t, "0fa0ba5-dirty"), out, true, true); rc != 0 {
		t.Fatalf("pack with -force -flashjson returned %d, want 0", rc)
	}
	blob, err := os.ReadFile(out)
	if err != nil {
		t.Fatal(err)
	}
	if got := flashJSONMember(t, blob).Version; got != "0fa0ba5-dirty" {
		t.Errorf("version = %q, want the raw stamp: this build declares no release", got)
	}
}

// The refusal still comes first: a dirty build with no -force is refused with -flashjson
// set, and the bundle on disk is the one that was there.
func TestOrbpackFlashJSONRefusesBeforeWriting(t *testing.T) {
	out := filepath.Join(t.TempDir(), "orb-firmware.zip")
	if err := os.WriteFile(out, []byte("committed"), 0o644); err != nil {
		t.Fatal(err)
	}
	if rc := pack(writeBuildDir(t, "v1.8.4+e1a2b3c-dirty"), out, false, true); rc != 1 {
		t.Errorf("pack of a dirty build with -flashjson returned %d, want 1", rc)
	}
	if got, _ := os.ReadFile(out); string(got) != "committed" {
		t.Error("a refused pack overwrote the bundle")
	}
}

func zipNames(t *testing.T, blob []byte) []string {
	t.Helper()
	zr, err := zip.NewReader(bytes.NewReader(blob), int64(len(blob)))
	if err != nil {
		t.Fatalf("the packer wrote something that is not a zip: %v", err)
	}
	var names []string
	for _, f := range zr.File {
		names = append(names, f.Name)
	}
	return names
}

func hasFlashJSON(names []string) bool {
	for _, n := range names {
		if n == "flash.json" {
			return true
		}
	}
	return false
}

type packFlashJSON struct {
	Format  int    `json:"format"`
	Version string `json:"version"`
	Chip    string `json:"chip"`
	Plans   struct {
		Full struct {
			Erase  string `json:"erase"`
			Images []struct {
				File   string `json:"file"`
				Offset string `json:"offset"`
				Size   int    `json:"size"`
				SHA256 string `json:"sha256"`
			} `json:"images"`
		} `json:"full"`
		Update struct {
			Erase  string   `json:"erase"`
			Keep   []string `json:"keep"`
			Images []struct {
				File   string `json:"file"`
				Offset string `json:"offset"`
			} `json:"images"`
		} `json:"update"`
	} `json:"plans"`
}

func flashJSONMember(t *testing.T, blob []byte) packFlashJSON {
	t.Helper()
	zr, err := zip.NewReader(bytes.NewReader(blob), int64(len(blob)))
	if err != nil {
		t.Fatal(err)
	}
	var doc packFlashJSON
	for _, f := range zr.File {
		if f.Name != "flash.json" {
			continue
		}
		rc, err := f.Open()
		if err != nil {
			t.Fatal(err)
		}
		raw, err := io.ReadAll(rc)
		rc.Close()
		if err != nil {
			t.Fatal(err)
		}
		if err := json.Unmarshal(raw, &doc); err != nil {
			t.Fatalf("flash.json does not parse: %v", err)
		}
		return doc
	}
	t.Fatal("no flash.json in the bundle")
	return doc
}

// The release path has to be one command, or the asset and the embedded bundle drift.
// `make -C tools/orb-manager firmware` is that command; the root target delegates to it,
// so the flag lives where the orbpack call does.
func TestMakefileFirmwareTargetPassesFlashJSONAndPrintsTheAssetName(t *testing.T) {
	b, err := os.ReadFile("../../Makefile")
	if err != nil {
		t.Fatal(err)
	}
	fw := makeTargetBody(string(b), "firmware")
	if !strings.Contains(fw, "-flashjson") {
		t.Error("the firmware target never passes -flashjson, so the release asset would " +
			"carry no flash.json and esphome-orb would rebuild the layout on the dev machine")
	}
	if !strings.Contains(fw, "-out $(BUNDLE)") {
		t.Error("the firmware target no longer writes the committed bundle")
	}
	// The asset is the same file, copied and named from the version orbpack reports.
	if !strings.Contains(fw, "cp $(BUNDLE)") || !strings.Contains(fw, "orb-firmware-$$version.zip") {
		t.Error("the firmware target does not copy the bundle to a versioned release asset")
	}
	if !strings.Contains(fw, `echo "orb-firmware-$$version.zip"`) {
		t.Error("the firmware target does not echo the release asset's file name, which is " +
			"what release.yml's `file:` glob reads")
	}
	if !strings.Contains(fw, "firmware/version.txt") {
		t.Error("the firmware target drops no version.txt beside the asset; orbhub.yaml's " +
			"version line reads it inside the zip, the way packaging/orb-web.sh does")
	}
	// The name comes from version.txt verbatim, v kept: the same rule the SDK and web
	// assets follow, so a hub-only rebuild tag does not advertise a new firmware file.
	if !strings.Contains(fw, "cat $(REPO)/version.txt") || !strings.Contains(fw, `orb-firmware-$$version.zip`) {
		t.Error("the release copy is not named from version.txt verbatim: docs/specs/o0-design.md's " +
			"owner question picks the file over git describe, with the v kept")
	}

	// One entry point: the root Makefile's own words point the ship step at this target, and
	// no orbpack call anywhere writes a bundle without the projection.
	root, err := os.ReadFile("../../../../Makefile")
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(root), "make -C tools/orb-manager firmware") {
		t.Error("the root Makefile no longer names `make -C tools/orb-manager firmware` as the " +
			"ship step, so this target is not the only way to refresh the bundle")
	}
	for name, text := range map[string]string{
		"tools/orb-manager/Makefile": string(b),
		"the repo root Makefile":     string(root),
	} {
		for _, line := range strings.Split(text, "\n") {
			if strings.Contains(line, "orbpack") && strings.Contains(line, "-out") &&
				!strings.Contains(line, "-flashjson") {
				t.Errorf("%s: %s packs a bundle without -flashjson", name, strings.TrimSpace(line))
			}
		}
	}
}

// makeTargetBody returns one target's recipe, tabs stripped, from a Makefile's text.
func makeTargetBody(text, target string) string {
	var out []string
	in := false
	for _, l := range strings.Split(text, "\n") {
		if !in {
			in = strings.HasPrefix(l, target+":")
			continue
		}
		if !strings.HasPrefix(l, "\t") {
			break
		}
		out = append(out, strings.TrimPrefix(l, "\t"))
	}
	return strings.Join(out, "\n")
}
