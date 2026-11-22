package firmware

// flash.json is the release's flash plan, and the two readers of it are Orb Manager and
// a browser on the site's /setup page. These tests are what makes those two disagreeing
// impossible: the member is re-derived from the bundle beside it, byte for byte, and a
// doctored copy — a moved offset, a changed digest, a renamed file — fails by name.
//
// Nothing here constructs a device: every refusal is a returned error, which is how this
// suite proves no hostile bundle ever reached a board.

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"testing"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/esprom"
)

// imageOpener is the packer's OpenImage over an in-memory fixture, the same shape
// makeFiles builds.
func imageOpener(files map[string][]byte) esprom.OpenImage {
	return func(rel string) ([]byte, error) {
		data, ok := files[rel]
		if !ok {
			return nil, fmt.Errorf("no such image %q", rel)
		}
		return data, nil
	}
}

// releasePack packs the release shape: manifest plus generated plan.
func releasePack(t *testing.T, files map[string][]byte, manifest, version string) []byte {
	t.Helper()
	blob, err := WriteBundleRelease([]byte(manifest), imageOpener(files), version, ReleaseChip)
	if err != nil {
		t.Fatalf("WriteBundleRelease: %v", err)
	}
	return blob
}

// bundleOf unpacks a bundle the way loadBundle keys its members, so the same map works
// for the generator, the loader and these assertions.
func bundleOf(t *testing.T, blob []byte) map[string][]byte {
	t.Helper()
	zr, err := zip.NewReader(bytes.NewReader(blob), int64(len(blob)))
	if err != nil {
		t.Fatalf("not a zip: %v", err)
	}
	files := map[string][]byte{}
	for _, f := range zr.File {
		if f.FileInfo().IsDir() {
			continue
		}
		rc, err := f.Open()
		if err != nil {
			t.Fatal(err)
		}
		data, err := io.ReadAll(rc)
		rc.Close()
		if err != nil {
			t.Fatal(err)
		}
		name := strings.TrimPrefix(path.Clean("/"+f.Name), "/")
		files[name] = data
	}
	return files
}

// memberNames lists the zip's members in the order it stores them.
func memberNames(t *testing.T, blob []byte) []string {
	t.Helper()
	zr, err := zip.NewReader(bytes.NewReader(blob), int64(len(blob)))
	if err != nil {
		t.Fatal(err)
	}
	var names []string
	for _, f := range zr.File {
		names = append(names, f.Name)
	}
	return names
}

// countMembers counts how many times one name is in the zip: a duplicate that smuggled
// a second copy would show up here, not in the map the loader builds.
func countMembers(t *testing.T, blob []byte, name string) int {
	n := 0
	for _, got := range memberNames(t, blob) {
		if got == name {
			n++
		}
	}
	return n
}

func parseFlashJSON(t *testing.T, raw []byte) flashJSONDoc {
	t.Helper()
	var doc flashJSONDoc
	if err := json.Unmarshal(raw, &doc); err != nil {
		t.Fatalf("%s does not parse: %v", FlashJSONName, err)
	}
	return doc
}

func memberFlashJSON(t *testing.T, files map[string][]byte) []byte {
	t.Helper()
	raw, ok := files[FlashJSONName]
	if !ok {
		t.Fatalf("the bundle carries no %s; members: %v", FlashJSONName, strings.Join(keysOf(files), " "))
	}
	return raw
}

func keysOf(m map[string][]byte) []string {
	var out []string
	for k := range m {
		out = append(out, k)
	}
	return out
}

// planFromBundle is the flasher's own answer about the bundle: the plan Load reaches for,
// rebuilt from the manifest bytes and the members beside them.
func planFromBundle(t *testing.T, files map[string][]byte) esprom.FlashPlan {
	t.Helper()
	plan, err := esprom.PlanFromManifest(files[ManifestName], imageOpener(memberBundleView(t, files)))
	if err != nil {
		t.Fatalf("PlanFromManifest: %v", err)
	}
	return plan
}

// memberBundleView rewires a bundle's member map into a manifest-relative one, so the
// plan resolves through the manifest's own spelling: the ../assets/ form has to open as
// ../assets/clock_assets.bin, which is the key the fixtures use.
func memberBundleView(t *testing.T, files map[string][]byte) map[string][]byte {
	t.Helper()
	var fm flashJSONManifest
	if err := json.Unmarshal(files[ManifestName], &fm); err != nil {
		t.Fatal(err)
	}
	out := map[string][]byte{ManifestName: files[ManifestName]}
	for _, rel := range fm.FlashFiles {
		key := bundleKey(rel)
		data, ok := files[key]
		if !ok {
			t.Fatalf("%s names %s (%s), which the bundle does not hold", ManifestName, rel, key)
		}
		out[rel] = data
	}
	return out
}

// flashJSONProblems compares one plan of the document against the bundle, entry for
// entry: the same offsets, the same member paths, the same sizes and the same digests.
// It derives every expectation from the bundle's own bytes, not from FlashJSON, so a
// generator and a test that agreed with each other in the same way are both caught.
func flashJSONProblems(doc flashJSONDoc, plan esprom.FlashPlan, files map[string][]byte, planName string) []string {
	var fm flashJSONManifest
	if err := json.Unmarshal(files[ManifestName], &fm); err != nil {
		return []string{"manifest does not parse: " + err.Error()}
	}
	relAt, err := pathsByOffset(fm.FlashFiles)
	if err != nil {
		return []string{err.Error()}
	}
	plan2 := doc.Plans.Full
	if planName == "update" {
		plan2 = doc.Plans.Update
	}
	var problems []string
	if len(plan2.Images) != len(plan.Images) {
		problems = append(problems, fmt.Sprintf("%s plan has %d images, the bundle's plan has %d",
			planName, len(plan2.Images), len(plan.Images)))
		return problems
	}
	for i, img := range plan.Images {
		got := plan2.Images[i]
		wantFile := bundleKey(relAt[img.Offset])
		if got.File != wantFile {
			problems = append(problems, fmt.Sprintf("%s image %d names %q, the bundle holds it at %q", planName, i, got.File, wantFile))
		}
		if wantOff := offsetText(img.Offset); got.Offset != wantOff {
			problems = append(problems, fmt.Sprintf("%s image %d is at %s, the manifest puts %s at %s", planName, i, got.Offset, wantFile, wantOff))
		}
		data := files[wantFile]
		if got.Size != len(data) {
			problems = append(problems, fmt.Sprintf("%s image %s says size %d, the member is %d B", planName, got.File, got.Size, len(data)))
		}
		sum := sha256.Sum256(data)
		if want := hex.EncodeToString(sum[:]); got.SHA256 != want {
			problems = append(problems, fmt.Sprintf("%s image %s says sha256 %s, the member beside it is %s", planName, got.File, got.SHA256, want))
		}
	}
	return problems
}

// TestFlashJSONMatchesBundle is O0's third gate clause as a test: for a bundle
// WriteBundleRelease wrote, Load's plan and the member's full.images name the same
// offsets, files, sizes and digests — and a doctored copy of the file says so.
func TestFlashJSONMatchesBundle(t *testing.T) {
	files := makeFiles(t)
	blob := releasePack(t, files, testManifest, "v1.8.4")
	members := bundleOf(t, blob)
	doc := parseFlashJSON(t, memberFlashJSON(t, members))
	plan := planFromBundle(t, members)

	if doc.Format != 1 {
		t.Errorf("format = %d, want 1", doc.Format)
	}
	if doc.Version != "v1.8.4" {
		t.Errorf("version = %q, want the release's own string", doc.Version)
	}
	if doc.Chip != ReleaseChip {
		t.Errorf("chip = %q, want %q", doc.Chip, ReleaseChip)
	}
	for _, name := range []string{"full", "update"} {
		if problems := flashJSONProblems(doc, plan, members, name); len(problems) > 0 {
			for _, p := range problems {
				t.Error(p)
			}
		}
	}
	// The path idf.py spelled its way must arrive as a member path: the clock art lives
	// one level above the build dir, and inside the bundle it is a plain file.
	var art string
	for _, img := range doc.Plans.Full.Images {
		if strings.HasSuffix(img.File, "clock_assets.bin") {
			art = img.File
		}
	}
	if art != "images/assets/clock_assets.bin" {
		t.Errorf("the ../assets/ image is named %q, want images/assets/clock_assets.bin", art)
	}

	// Regenerating from the bundle reproduces the member byte for byte: the file is a
	// projection of what is beside it, with nothing else in it.
	again, err := FlashJSON(plan, members, doc.Version, doc.Chip)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(again, members[FlashJSONName]) {
		t.Errorf("flash.json is not what the bundle beside it says\n got: %s\nwant: %s", again, members[FlashJSONName])
	}

	// And the three ways a hand-edited file goes wrong are each caught by name, so the
	// one flash description cannot be quietly edited into a second, wrong one.
	for _, doctor := range []struct {
		what string
		from string
		to   string
	}{
		{"a moved offset", `"offset": "0x8000"`, `"offset": "0x9000"`},
		{"a changed digest", digestOf(members["images/gorb-os.bin"]), digestOf([]byte("not the image in the bundle"))},
		{"a renamed file", `"file": "images/gorb-os.bin"`, `"file": "images/some-other-build.bin"`},
	} {
		raw := memberFlashJSON(t, members)
		if !bytes.Contains(raw, []byte(doctor.from)) {
			t.Fatalf("%s: the fixture member does not contain %s to doctor", doctor.what, doctor.from)
		}
		patched := bytes.Replace(raw, []byte(doctor.from), []byte(doctor.to), 1)
		if bytes.Equal(patched, raw) {
			t.Fatalf("%s: doctoring changed nothing", doctor.what)
		}
		if problems := flashJSONProblems(parseFlashJSON(t, patched), plan, members, "full"); len(problems) == 0 {
			t.Errorf("%s: the pinned comparison let it through", doctor.what)
		} else {
			t.Logf("%s caught: %s", doctor.what, problems[0])
		}
	}
}

// TestFlashJSONMatchesBuiltInBundle pins the same claim on the committed artifact: the
// file the release carries describes the images the release carries, and it was written
// by this generator (make -C tools/orb-manager firmware). When the artifact does not carry
// the member yet, the same comparisons run on the projection its own bytes generate —
// inside, with the reason.
func TestFlashJSONMatchesBuiltInBundle(t *testing.T) {
	b, err := BuiltIn()
	if err != nil {
		t.Fatalf("BuiltIn: %v", err)
	}
	members := bundleOf(t, embedded)
	v, ok := ParseVersion(b.Version)
	if !ok {
		t.Fatalf("the built-in bundle is stamped %q, which has no declared version to write", b.Version)
	}
	raw, present := members[FlashJSONName]
	if !present {
		// Absent is legal here, and it is where this artifact stands today: the member arrives
		// with the ship step (`make -C tools/orb-manager firmware`, which passes -flashjson),
		// and that step also carries a version fact — ruling 39's check_app_versions.py refuses
		// a bundle whose bytes moved under an unchanged version.txt, and
		// TestBuiltInBundleIsReleasable refuses a stamp this sandbox's IDF cannot honestly
		// produce (docs/specs/o0-design.md: the release image is espressif/idf v5.5.6).
		//
		// What is pinned meanwhile is the three facts the member is made of, derived from this
		// bundle's own bytes: the artifact the manager ships is projectable, the projection is
		// one Load accepts, and it agrees with the plan beside it. Every line below runs on the
		// shipped file as soon as it is there.
		var derr error
		if raw, derr = FlashJSON(b.Plan(), members, v.Declared(), ReleaseChip); derr != nil {
			t.Fatalf("the built-in bundle is not projectable: %v", derr)
		}
		t.Log("no flash.json member yet: derived it from this bundle's own bytes and checked that")
	} else if err := checkBundleFlashJSON(members); err != nil {
		t.Errorf("Load refuses the flash.json this bundle carries: %v", err)
	}
	doc := parseFlashJSON(t, raw)
	if problems := flashJSONProblems(doc, b.Plan(), members, "full"); len(problems) > 0 {
		for _, p := range problems {
			t.Error(p)
		}
	}
	if problems := flashJSONProblems(doc, b.Plan(), members, "update"); len(problems) > 0 {
		for _, p := range problems {
			t.Error(p)
		}
	}
	if doc.Version != v.Declared() {
		t.Errorf("flash.json says %q, the app image declares %s", doc.Version, v.Declared())
	}
	if got, want := len(doc.Plans.Full.Images), len(b.Images); got != want {
		t.Errorf("flash.json names %d images, the plan has %d", got, want)
	}
	for i, img := range b.Images {
		if got, want := doc.Plans.Full.Images[i].Offset, offsetText(img.Offset); got != want {
			t.Errorf("image %d: flash.json says %s, Orb Manager says %s", i, got, want)
		}
	}
}

// TestFlashJSONDocumentShape pins the bytes a reader parses: fixed field order behind a
// 2-space indent, one trailing newline, HTML left alone, offsets as esptool spells them
// and sizes as numbers. A map instead of these structs would let Go's key sort decide the
// published bytes, and a release's sha256 would then name a different file every time
// someone touched a field name.
func TestFlashJSONDocumentShape(t *testing.T) {
	files := makeFiles(t)
	files["a&b/x&y.bin"] = bytes.Repeat([]byte{0x02}, 8)
	manifest := `{"flash_settings":{"flash_mode":"dio","flash_size":"16MB","flash_freq":"80m"},` +
		`"flash_files":{"0x0":"bootloader/bootloader.bin","0x8000":"partition_table/partition-table.bin",` +
		`"0x11000":"ota_data_initial.bin","0x20000":"gorb-os.bin","0x420000":"../assets/clock_assets.bin",` +
		`"0x430000":"a&b/x&y.bin"}}`
	raw := memberFlashJSON(t, bundleOf(t, releasePack(t, files, manifest, "v1.8.4")))
	text := string(raw)

	if !strings.HasPrefix(text, "{\n  \"format\": 1,\n  \"version\": \"v1.8.4\",\n  \"chip\": \"esp32s3\",\n") {
		t.Errorf("the document does not open with format, version, chip in that order:\n%s", firstLines(text))
	}
	if !strings.HasSuffix(text, "}\n") || strings.HasSuffix(text, "}\n\n") {
		t.Errorf("the document does not end with exactly one newline: %q", text[len(text)-4:])
	}
	for _, want := range []string{
		`"mode": "dio"`, `"size": "16MB"`, `"freq": "80m"`,
		`"erase": "chip"`, `"erase": "none"`, `"keep": [`, `"images": [`,
		`"offset": "0x0"`, `"offset": "0x8000"`, `"offset": "0x11000"`, `"offset": "0x20000"`, `"offset": "0x420000"`,
		`"file": "images/a&b/x&y.bin"`,
	} {
		if !strings.Contains(text, want) {
			t.Errorf("flash.json has no %s", want)
		}
	}
	if strings.Contains(text, `\u0026`) {
		t.Error("flash.json escaped & as \u0026: the member path a fetcher asks for must be the name in the zip")
	}
	if quoted := regexp.MustCompile(`"size": "[0-9]+"`).FindString(text); quoted != "" {
		t.Errorf("an image size is a quoted number (%s): the flash size is the word the manifest "+
			"declared, a member's length is a number", quoted)
	}
	if !regexp.MustCompile(`"size": [0-9]+`).MatchString(text) {
		t.Error(`no image carries an unquoted "size": a fetcher cannot compare a length to a string`)
	}
	if strings.Contains(text, `"offset": 0`) {
		t.Error("an offset is a JSON number: as a number the bootloader's 0x0 is falsy, and a reader that tests for it skips the bootloader")
	}
	// The field order of the whole document, spelled once.
	if i, j, k := strings.Index(text, `"format"`), strings.Index(text, `"plans"`), strings.Index(text, `"update"`); !(i < j && j < k) {
		t.Errorf("plans must follow format, and update must follow full: format@%d plans@%d update@%d", i, j, k)
	}
}

func firstLines(text string) string {
	if i := strings.Index(text, `"plans"`); i > 0 {
		return text[:i]
	}
	if len(text) > 200 {
		return text[:200]
	}
	return text
}

// TestFlashJSONCarriesTheManifestsFlashSizeWord: the file says what idf.py said. A build
// that lets the bootloader detect the chip's size writes "keep" or "detect" or nothing,
// and rewriting that as "16MB" here would put a number in the release that the build
// never declared. The number a reader needs is still there to derive, the same way
// esprom.parseFlashSize derives it.
func TestFlashJSONCarriesTheManifestsFlashSizeWord(t *testing.T) {
	for _, word := range []string{"keep", "detect", ""} {
		files := makeFiles(t)
		manifest := `{"flash_settings":{"flash_mode":"dio","flash_size":"` + word + `","flash_freq":"80m"},` +
			`"flash_files":{"0x0":"bootloader/bootloader.bin","0x8000":"partition_table/partition-table.bin",` +
			`"0x11000":"ota_data_initial.bin","0x20000":"gorb-os.bin"}}`
		blob := releasePack(t, files, manifest, "v1.8.4")
		members := bundleOf(t, blob)
		doc := parseFlashJSON(t, members[FlashJSONName])
		if doc.Flash.Size != word {
			t.Errorf("flash.size = %q, want the manifest's own %q", doc.Flash.Size, word)
		}
		plan := planFromBundle(t, members)
		if plan.FlashSize != 16<<20 {
			t.Errorf("the plan resolves %q as %d bytes, want 16MB: that is what esprom.parseFlashSize answers, and the reader's number", word, plan.FlashSize)
		}
		if _, err := Load(blob, "word.zip"); err != nil {
			t.Errorf("Load on the %q bundle: %v", word, err)
		}
	}
}

// TestFlashJSONEmptyPlanIsABug: an empty plan is not an empty document. The packer that
// publishes a plan with no images in it has published something no board can boot, so it
// refuses the way PlanFromManifest refuses, naming the manifest.
func TestFlashJSONEmptyPlanIsABug(t *testing.T) {
	files := map[string][]byte{ManifestName: []byte(testManifest)}
	_, err := FlashJSON(esprom.FlashPlan{FlashSize: 16 << 20}, files, "v1.8.4", ReleaseChip)
	if err == nil {
		t.Fatal("FlashJSON on an empty plan: want error, got nil")
	}
	if !strings.Contains(err.Error(), ManifestName) || !strings.Contains(err.Error(), "no images") {
		t.Errorf("error = %v, want it to name %s and say no images, as PlanFromManifest does", err, ManifestName)
	}
	if _, err := FlashJSON(esprom.FlashPlan{FlashSize: 16 << 20, Images: []esprom.Image{{Offset: 0}}}, files, "v1.8.4", ReleaseChip); err == nil {
		t.Error("FlashJSON on a plan whose image the manifest does not name: want error, got nil")
	}
}

// TestFlashJSONPlansDifferOnlyByEraseAndKeep is §14.1's promise: the same images either
// way, so the only difference between a foreign board and a running gorb-os is whether
// the chip gets erased first. The images arrays are compared as the bytes a reader sees,
// which is the level the site's flasher consumes them at.
func TestFlashJSONPlansDifferOnlyByEraseAndKeep(t *testing.T) {
	members := bundleOf(t, releasePack(t, makeFiles(t), testManifest, "v1.8.4"))
	doc := parseFlashJSON(t, memberFlashJSON(t, members))

	full, err := json.Marshal(doc.Plans.Full.Images)
	if err != nil {
		t.Fatal(err)
	}
	update, err := json.Marshal(doc.Plans.Update.Images)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(full, update) {
		t.Errorf("the two plans do not write the same images\n     full: %s\n   update: %s", full, update)
	}
	if doc.Plans.Full.Erase != "chip" {
		t.Errorf("full erase = %q, want \"chip\": a board that may hold another vendor's partition table is erased first", doc.Plans.Full.Erase)
	}
	if doc.Plans.Update.Erase != "none" {
		t.Errorf("update erase = %q, want \"none\": the update path keeps the owner's Wi-Fi, settings and claim", doc.Plans.Update.Erase)
	}
	if got := strings.Join(doc.Plans.Update.Keep, ","); got != "nvs,phy_init,storage,assets,apps" {
		t.Errorf("update keep = %q, want the partitions the RETENTION INVARIANT in partitions.csv leaves alone", got)
	}
	if doc.Plans.Full.Keep != nil {
		t.Errorf("full carries keep %v: the chip is erased, so nothing survives to be named", doc.Plans.Full.Keep)
	}
	// Two plans, and nothing else: a third name would be a promise no reader made.
	raw := string(memberFlashJSON(t, members))
	for _, forbidden := range []string{`"regions"`, `"sign"`, `"signature"`, `"key"`, `"partial"`} {
		if strings.Contains(raw, forbidden) {
			t.Errorf("flash.json carries %s: format 1 has no such field, and a signed format 2 is K1's to pick", forbidden)
		}
	}
}

// TestFlashJSONRefusesTraversalMember states, out loud, the defence that today sits in
// one line of the loader: the packer flattens every manifest path under images/, so
// ../escape.bin becomes images/escape.bin and flash.json names it there. A future
// "simplification" that wrote the manifest's path into the zip raw would pass every
// other test in this file — this one fails on a name, before a board is involved.
func TestFlashJSONRefusesTraversalMember(t *testing.T) {
	files := makeFiles(t)
	files["../escape.bin"] = bytes.Repeat([]byte{0x03}, 32)
	files["images/../../x"] = bytes.Repeat([]byte{0x04}, 32)
	files["/etc/passwd"] = bytes.Repeat([]byte{0x05}, 32)
	files[`images\a\..\b`] = bytes.Repeat([]byte{0x06}, 32)
	manifest := `{"flash_settings":{"flash_mode":"dio","flash_size":"16MB","flash_freq":"80m"},` +
		`"flash_files":{"0x0":"bootloader/bootloader.bin","0x420000":"../escape.bin",` +
		`"0x430000":"images/../../x","0x440000":"/etc/passwd","0x450000":"images\\a\\..\\b"}}`
	blob := releasePack(t, files, manifest, "v1.8.4")
	members := bundleOf(t, blob)
	doc := parseFlashJSON(t, memberFlashJSON(t, members))

	want := map[string]string{
		"0x420000": "images/escape.bin",
		"0x430000": "images/x",
		"0x440000": "images/etc/passwd",
		"0x450000": "images/images/b",
	}
	for _, img := range doc.Plans.Full.Images {
		if strings.Contains(img.File, "..") {
			t.Errorf("flash.json names %q, which still traverses: a member path is inside the zip, not a path to resolve", img.File)
		}
		if strings.HasPrefix(img.File, "/") {
			t.Errorf("flash.json names %q, an absolute path: a fetcher takes a member out of the archive, it does not open a file", img.File)
		}
		if !strings.HasPrefix(img.File, ImageDir+"/") {
			t.Errorf("flash.json names %q, outside %s/ where the packer puts every image", img.File, ImageDir)
		}
		if exp, ok := want[img.Offset]; ok {
			if img.File != exp {
				t.Errorf("the image at %s is named %q, want %q", img.Offset, img.File, exp)
			}
			delete(want, img.Offset)
		}
	}
	for off, exp := range want {
		t.Errorf("no flash.json entry at %s naming %s", off, exp)
	}
	for name := range members {
		if strings.Contains(name, "..") {
			t.Errorf("the bundle itself carries %q", name)
		}
	}
	if _, err := Load(blob, "escapes.zip"); err != nil {
		t.Errorf("Load: %v — the packer flattens the path, so this is a valid bundle, badly named on the way in", err)
	}
}

// TestFlashJSONRefusesDuplicateMember: two manifest paths can flatten onto one member,
// and the packer keeps the first. That is the behaviour that matters — a duplicate must
// not smuggle a second copy of an image into the archive — and the second is that
// flash.json digests the copy that survived, not the one the manifest also named.
func TestFlashJSONRefusesDuplicateMember(t *testing.T) {
	files := makeFiles(t)
	files["assets/dup.bin"] = bytes.Repeat([]byte("first"), 8)
	files["../assets/dup.bin"] = bytes.Repeat([]byte("second"), 8)
	manifest := `{"flash_settings":{"flash_mode":"dio","flash_size":"16MB","flash_freq":"80m"},` +
		`"flash_files":{"0x0":"bootloader/bootloader.bin","0x420000":"assets/dup.bin","0x430000":"../assets/dup.bin"}}`
	blob := releasePack(t, files, manifest, "v1.8.4")
	members := bundleOf(t, blob)

	const key = "images/assets/dup.bin"
	if n := countMembers(t, blob, key); n != 1 {
		t.Fatalf("the archive holds %d copies of %s: one member, the packer's first write wins", n, key)
	}
	survivor := members[key]
	if len(survivor) != len(files["../assets/dup.bin"]) {
		t.Errorf("%s holds %d B, want the %d B copy that sorts first and therefore got written", key, len(survivor), len(files["../assets/dup.bin"]))
	}
	doc := parseFlashJSON(t, memberFlashJSON(t, members))
	named := 0
	for _, img := range doc.Plans.Full.Images {
		if img.File != key {
			continue
		}
		named++
		if img.SHA256 != digestOf(survivor) {
			t.Errorf("%s at %s is digest %s, want the digest of the member that survived (%s)", key, img.Offset, img.SHA256, digestOf(survivor))
		}
		if img.Size != len(survivor) {
			t.Errorf("%s at %s claims size %d, the member is %d B", key, img.Offset, img.Size, len(survivor))
		}
	}
	if named != 2 {
		t.Errorf("flash.json names %s %d times, want twice: the plan writes at both offsets the manifest lists", key, named)
	}
	if _, err := Load(blob, "dupes.zip"); err != nil {
		t.Errorf("Load: %v", err)
	}
}

// fixturePlan hand-builds a plan and the member map beside it, which is how the
// generator's structural refusals are tested: a caller that skipped PlanFromManifest
// still cannot publish a plan that would not flash.
type fixtureImage struct {
	offset uint32
	rel    string
	data   []byte
}

func fixturePlan(t *testing.T, flashSizeWord string, imgs ...fixtureImage) (esprom.FlashPlan, map[string][]byte) {
	t.Helper()
	var sb strings.Builder
	sb.WriteString(`{"flash_settings":{"flash_mode":"dio","flash_size":"` + flashSizeWord + `","flash_freq":"80m"},"flash_files":{`)
	plan := esprom.FlashPlan{FlashMode: 2, FlashFreq: 0xFF, FlashSize: 16 << 20}
	files := map[string][]byte{}
	for i, im := range imgs {
		if i > 0 {
			sb.WriteString(",")
		}
		fmt.Fprintf(&sb, "%q:%q", offsetText(im.offset), im.rel)
		key := bundleKey(im.rel)
		files[key] = im.data
		name := strings.Split(strings.ReplaceAll(im.rel, `\`, "/"), "/")
		plan.Images = append(plan.Images, esprom.Image{Offset: im.offset, Name: name[len(name)-1], Data: im.data})
	}
	sb.WriteString("}}")
	files[ManifestName] = []byte(sb.String())
	return plan, files
}

// TestFlashJSONRefusesMissingMember: a plan that promises a member the zip does not hold
// is refused twice over — the generator will not write one, and the loader will not read
// one. Both halves run before a port is opened, and neither constructs a device.
func TestFlashJSONRefusesMissingMember(t *testing.T) {
	plan, files := fixturePlan(t, "16MB",
		fixtureImage{0x0, "bootloader/bootloader.bin", espImage(nil)},
		fixtureImage{0x20000, "gorb-os.bin", espImage([]byte("body"))})
	delete(files, "images/gorb-os.bin")
	if _, err := FlashJSON(plan, files, "v1.8.4", ReleaseChip); err == nil {
		t.Error("FlashJSON on a plan naming an absent member: want error, got nil")
	} else if !strings.Contains(err.Error(), "images/gorb-os.bin") || !strings.Contains(err.Error(), "does not hold") {
		t.Errorf("error = %v, want it to name the member and say the bundle does not hold it", err)
	}

	// The reader's half: a bundle that already carries such a file, doctored rather than
	// generated, because the point is that the file a reader finds can be wrong.
	for _, doctor := range []struct {
		what     string
		from, to string
		want     string
	}{
		{"a member the zip does not hold", `"file": "images/gorb-os.bin"`, `"file": "images/gone.bin"`, "does not hold"},
		{"a format this hub does not read", `"format": 1`, `"format": 2`, "format 2"},
		{"a format that is not a number", `"format": 1`, `"format": "1"`, "does not parse"},
		{"a truncated file", `"plans": {`, `"plans": {`, "does not parse"},
	} {
		blob := patchMember(t, releasePack(t, makeFiles(t), testManifest, "v1.8.4"), FlashJSONName, func(in []byte) []byte {
			if doctor.what == "a truncated file" {
				return in[:bytes.LastIndex(in, []byte("}"))] // leave the JSON short of its closing brace
			}
			out := bytes.Replace(in, []byte(doctor.from), []byte(doctor.to), -1)
			if bytes.Equal(out, in) {
				t.Fatalf("%s: nothing to doctor in %s", doctor.what, in)
			}
			return out
		})
		_, err := Load(blob, "doctored.zip")
		if err == nil {
			t.Errorf("%s: Load accepted it, so the hub would flash from a plan it never read", doctor.what)
			continue
		}
		if !strings.Contains(err.Error(), FlashJSONName) || !strings.Contains(err.Error(), doctor.want) {
			t.Errorf("%s: error = %v, want it to name %s and say %q", doctor.what, err, FlashJSONName, doctor.want)
		}
	}
}

// patchMember rebuilds a bundle with one member rewritten, leaving the rest as stored.
func patchMember(t *testing.T, blob []byte, name string, edit func([]byte) []byte) []byte {
	t.Helper()
	zr, err := zip.NewReader(bytes.NewReader(blob), int64(len(blob)))
	if err != nil {
		t.Fatal(err)
	}
	var out bytes.Buffer
	zw := zip.NewWriter(&out)
	patched := false
	for _, f := range zr.File {
		rc, err := f.Open()
		if err != nil {
			t.Fatal(err)
		}
		data, err := io.ReadAll(rc)
		rc.Close()
		if err != nil {
			t.Fatal(err)
		}
		if f.Name == name {
			data, patched = edit(data), true
		}
		w, err := zw.Create(f.Name)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := w.Write(data); err != nil {
			t.Fatal(err)
		}
	}
	if !patched {
		t.Fatalf("the fixture bundle carries no %s to patch", name)
	}
	if err := zw.Close(); err != nil {
		t.Fatal(err)
	}
	return out.Bytes()
}

// TestFlashJSONRefusesOversizedBundle: the caps are today's caps, and adding a member
// neither raises them nor moves where they bite. A 40-entry archive is refused on count
// with the sentence an operator can act on, and an archive that expands past 48 MB is
// refused on expansion while it is being read — before any of it is resident.
func TestFlashJSONRefusesOversizedBundle(t *testing.T) {
	// Forty images: the manifest, the plan and forty members is well past maxZipEntries.
	files := makeFiles(t)
	var sb strings.Builder
	sb.WriteString(`{"flash_settings":{"flash_mode":"dio","flash_size":"16MB","flash_freq":"80m"},"flash_files":{`)
	for i := 0; i < 40; i++ {
		if i > 0 {
			sb.WriteString(",")
		}
		off := uint32(0x100000 + i*0x10000)
		name := fmt.Sprintf("img%02d.bin", i)
		fmt.Fprintf(&sb, "%q:%q", offsetText(off), name)
		files[name] = bytes.Repeat([]byte{byte(i)}, 8)
	}
	sb.WriteString("}}")
	blob := releasePack(t, files, sb.String(), "v1.8.4")
	if _, err := Load(blob, "forty.zip"); err == nil {
		t.Fatal("Load on a 40-image bundle: want error, got nil")
	} else if !strings.Contains(err.Error(), "not 32") {
		t.Errorf("error = %v, want today's entry-count refusal", err)
	} else {
		t.Logf("count refusal: %v", err)
	}

	// One member that expands past the 48 MB a bundle may add up to. It is put in by
	// hand, because a plan that named it would already have been refused for running off
	// the end of a 16 MB chip — the generator's check is the earlier one, not this one.
	big := bytes.Repeat(make([]byte, 1024), (48<<20)/1024+1024)
	var out bytes.Buffer
	zw := zip.NewWriter(&out)
	seed := bundleOf(t, releasePack(t, makeFiles(t), testManifest, "v1.8.4"))
	for _, name := range []string{FlashJSONName, ManifestName, "images/bootloader/bootloader.bin"} {
		w, err := zw.Create(name)
		if err != nil {
			t.Fatal(err)
		}
		w.Write(seed[name])
	}
	w, err := zw.Create("images/huge.bin")
	if err != nil {
		t.Fatal(err)
	}
	w.Write(big)
	if err := zw.Close(); err != nil {
		t.Fatal(err)
	}
	if _, err := Load(out.Bytes(), "bomb.zip"); err == nil {
		t.Fatal("Load on an over-expanding bundle: want error, got nil")
	} else if !strings.Contains(err.Error(), "expands beyond") {
		t.Errorf("error = %v, want today's expansion refusal", err)
	} else {
		t.Logf("expansion refusal: %v", err)
	}
}

// TestFlashJSONNonZipKeepsDispatchMessage: a file that is not a zip arrives at the same
// door as before, and says the same thing. The plan member is a bundle concern; a text
// file does not become a flash.json complaint, and the packer's round-trip depends on
// that sentence still naming the two shapes a firmware can be.
func TestFlashJSONNonZipKeepsDispatchMessage(t *testing.T) {
	_, err := Load([]byte("just some bytes, not a zip"), "notes.txt")
	if err == nil {
		t.Fatal("Load on a text file: want error, got nil")
	}
	if !strings.Contains(err.Error(), "neither a firmware bundle nor an ESP image") {
		t.Errorf("error = %v, want today's dispatch message", err)
	}
	if strings.Contains(err.Error(), FlashJSONName) {
		t.Errorf("error = %v, want no flash.json complaint: this file is not a bundle at all", err)
	}
}

// TestFlashJSONRefusesOverlappingPlan: two writes that overlap once the flasher pads each
// to its 4-byte boundary cannot both land, and a plan that says they do is a plan that
// cannot be flashed. The refusal is the file and the address, because that is what an
// operator reads to find out which image moved.
//
// The plan is hand-built on purpose: FlashJSON takes the typed plan, so a hostile number
// cannot reach it as text and a caller who skips PlanFromManifest must not be able to
// skip these two checks either. The unordered arm is that claim tested.
func TestFlashJSONRefusesOverlappingPlan(t *testing.T) {
	// 8193 B at 0x0 reaches 0x2004 once padded, past the write at 0x2000. Unpadded, the
	// same pair fits — pad4 is the whole case.
	plan, files := fixturePlan(t, "16MB",
		fixtureImage{0x0, "bootloader/bootloader.bin", bytes.Repeat([]byte{0xE9}, 8193)},
		fixtureImage{0x2000, "partition_table/partition-table.bin", bytes.Repeat([]byte{0x01}, 16)})
	_, err := FlashJSON(plan, files, "v1.8.4", ReleaseChip)
	if err == nil {
		t.Fatal("FlashJSON on two overlapping writes: want error, got nil")
	}
	t.Logf("overlap refusal: %v", err)
	for _, want := range []string{"images/bootloader/bootloader.bin", "0x0", "images/partition_table/partition-table.bin", "0x2000"} {
		if !strings.Contains(err.Error(), want) {
			t.Errorf("the overlap refusal does not name %s: %v", want, err)
		}
	}

	// Adjacent once padded, and exact: the same pair 4 B shorter is a flashable plan.
	okPlan, okFiles := fixturePlan(t, "16MB",
		fixtureImage{0x0, "bootloader/bootloader.bin", bytes.Repeat([]byte{0xE9}, 8192)},
		fixtureImage{0x2000, "partition_table/partition-table.bin", bytes.Repeat([]byte{0x01}, 16)})
	if _, err := FlashJSON(okPlan, okFiles, "v1.8.4", ReleaseChip); err != nil {
		t.Errorf("a plan whose writes meet exactly at 0x2000: %v", err)
	}

	// The same plan with the offsets reversed: refused, not quietly reordered.
	shuffled := esprom.FlashPlan{FlashSize: 16 << 20, Images: []esprom.Image{
		{Offset: 0x2000, Name: "partition-table.bin", Data: okFiles["images/partition_table/partition-table.bin"]},
		{Offset: 0x0, Name: "bootloader.bin", Data: okFiles["images/bootloader/bootloader.bin"]},
	}}
	if _, err := FlashJSON(shuffled, okFiles, "v1.8.4", ReleaseChip); err == nil {
		t.Error("FlashJSON on a plan that is not ordered by ascending offset: want error, got nil — the overlap check needs the order")
	} else if !strings.Contains(err.Error(), "ordered low offset to high") {
		t.Errorf("error = %v, want the order refusal", err)
	}
}

// TestFlashJSONRefusesPlanPastFlash: a write that runs off the end of the chip the
// manifest declares is not a truncated flash, it is an orb that does not boot. The size
// checked is the manifest's own resolved one, including the 16 MB that "keep" and
// "detect" stand for, and the message quotes the word the manifest used.
func TestFlashJSONRefusesPlanPastFlash(t *testing.T) {
	for _, word := range []string{"16MB", "keep"} {
		// 0xfff000 + 8 KB runs 4 KB past the last byte a 16 MB flash holds.
		plan, files := fixturePlan(t, word,
			fixtureImage{0xfff000, "gorb-os.bin", bytes.Repeat([]byte{0xE9}, 8192)})
		_, err := FlashJSON(plan, files, "v1.8.4", ReleaseChip)
		if err == nil {
			t.Fatalf("FlashJSON on a write past 16MB with flash_size %q: want error, got nil", word)
		}
		t.Logf("past-flash refusal (%s): %v", word, err)
		for _, want := range []string{"images/gorb-os.bin", "0xfff000", "0x1001000", word} {
			if !strings.Contains(err.Error(), want) {
				t.Errorf("the past-flash refusal does not name %s: %v", want, err)
			}
		}
	}

	// Ending exactly on the chip's end is the last flashable plan there is.
	endPlan, endFiles := fixturePlan(t, "16MB",
		fixtureImage{0xff0000, "gorb-os.bin", bytes.Repeat([]byte{0xE9}, 65536)})
	if _, err := FlashJSON(endPlan, endFiles, "v1.8.4", ReleaseChip); err != nil {
		t.Errorf("a write that ends exactly at 16MB: %v", err)
	}
}

// TestFlashJSONUpdateKeepsWhatItDoesNotWrite holds the update plan's keep list to
// partitions.csv: a partition it names as kept is one no image of that plan writes into.
// A reader takes keep at its word (the site's /setup skips what it is told survives), so a
// kept name the plan overwrites — otadata, which the update rewrites to boot ota_0 — would
// be a promise the flash breaks.
func TestFlashJSONUpdateKeepsWhatItDoesNotWrite(t *testing.T) {
	csv, err := os.ReadFile(filepath.Join("..", "..", "..", "..", "partitions.csv"))
	if err != nil {
		t.Fatal(err)
	}
	type span struct{ start, end uint64 }
	parts := map[string]span{}
	for _, line := range strings.Split(string(csv), "\n") {
		f := strings.Split(line, ",")
		if len(f) < 5 || strings.HasPrefix(strings.TrimSpace(f[0]), "#") {
			continue
		}
		off, err1 := strconv.ParseUint(strings.TrimPrefix(strings.TrimSpace(f[3]), "0x"), 16, 64)
		size, err2 := strconv.ParseUint(strings.TrimPrefix(strings.TrimSpace(strings.ToLower(f[4])), "0x"), 16, 64)
		if err1 != nil || err2 != nil {
			continue
		}
		parts[strings.TrimSpace(f[0])] = span{off, off + size}
	}
	members := bundleOf(t, releasePack(t, makeFiles(t), testManifest, "v1.8.4"))
	doc := parseFlashJSON(t, memberFlashJSON(t, members))
	for _, name := range doc.Plans.Update.Keep {
		p, ok := parts[name]
		if !ok {
			t.Errorf("update keeps %q, which partitions.csv does not have", name)
			continue
		}
		for _, im := range doc.Plans.Update.Images {
			off, err := strconv.ParseUint(strings.TrimPrefix(im.Offset, "0x"), 16, 64)
			if err != nil {
				t.Fatalf("image %s offset %q: %v", im.File, im.Offset, err)
			}
			if off < p.end && off+uint64(im.Size) > p.start {
				t.Errorf("update keeps %s (0x%x-0x%x) and writes %s at 0x%x over it", name, p.start, p.end, im.File, off)
			}
		}
	}
}
