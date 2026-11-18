package firmware

// The bundle is a release artifact, and a release artifact has a checksum. That only
// means something while the bytes are a function of the inputs: the same manifest, the
// same images, the same plan, twice, give the same file. The sentence this pins is the
// one packaging/orb-web.sh already commits to for the web tarball — two runs on the same
// tree give the same bytes, so a sha256 in a release's sha256sums.txt names the file and
// not the minute it was packed.
//
// Nothing here needs idf.py: the fixture is a build dir this test lays down itself, and
// the release step is WriteBundleRelease over it.

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"os"
	"path/filepath"
	"testing"
)

// writeFixtureBuild lays the manifest and the images it names down as a build dir, with
// the ../assets/ spelling idf.py emits for the clock art. Paths come from a caller so
// the same content can be written twice in two places.
func writeFixtureBuild(t *testing.T, root string) string {
	t.Helper()
	build := filepath.Join(root, "build")
	files := map[string][]byte{
		filepath.Join(build, ManifestName):                             []byte(testManifest),
		filepath.Join(build, "bootloader", "bootloader.bin"):           espImage(nil),
		filepath.Join(build, "partition_table", "partition-table.bin"): bytes.Repeat([]byte{0xAA, 0x50, 0x01, 0x02}, 16),
		filepath.Join(build, "ota_data_initial.bin"):                   bytes.Repeat([]byte{0xAA}, 8192),
		filepath.Join(build, "gorb-os.bin"):                            espImage(bytes.Repeat([]byte{0x01}, 4096)),
		filepath.Join(root, "assets", "clock_assets.bin"):              bytes.Repeat([]byte("art"), 512),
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

// openFromBuild resolves a manifest-relative path off a build dir, the way orbpack does:
// ../assets/ included, which is the one spelling that leaves the directory.
func openFromBuild(build string) func(string) ([]byte, error) {
	return func(rel string) ([]byte, error) {
		return os.ReadFile(filepath.Join(build, rel))
	}
}

// TestFirmwareBundleBytesAreReproducible packs one fixture directory twice, touches
// nothing in between, and requires the same sha256 — and then packs the same content at
// a different path, because a build dir's name is not an input to a release.
func TestFirmwareBundleBytesAreReproducible(t *testing.T) {
	first := writeFixtureBuild(t, filepath.Join(t.TempDir(), "one"))
	second := writeFixtureBuild(t, filepath.Join(t.TempDir(), "two"))
	manifest, err := os.ReadFile(filepath.Join(first, ManifestName))
	if err != nil {
		t.Fatal(err)
	}

	a, err := WriteBundleRelease(manifest, openFromBuild(first), "v1.8.4", ReleaseChip)
	if err != nil {
		t.Fatalf("first pack: %v", err)
	}
	b, err := WriteBundleRelease(manifest, openFromBuild(first), "v1.8.4", ReleaseChip)
	if err != nil {
		t.Fatalf("second pack: %v", err)
	}
	if digestOf(a) != digestOf(b) {
		t.Errorf("packing the same build dir twice gave %s and %s", digestOf(a), digestOf(b))
	}
	c, err := WriteBundleRelease(manifest, openFromBuild(second), "v1.8.4", ReleaseChip)
	if err != nil {
		t.Fatalf("pack at another path: %v", err)
	}
	if digestOf(a) != digestOf(c) {
		t.Errorf("the build dir's path is in the bytes: %s at the first path, %s at the second", digestOf(a), digestOf(c))
	}
	t.Logf("bundle sha256 %s, twice and at two paths", digestOf(a))

	// Every member carries the date zip.Writer stamps rather than a clock, or the digest
	// would move with the time of day the packer ran.
	zr, err := zip.NewReader(bytes.NewReader(a), int64(len(a)))
	if err != nil {
		t.Fatal(err)
	}
	for _, f := range zr.File {
		if f.ModifiedDate != 0 || f.ModifiedTime != 0 {
			t.Errorf("member %s carries dos timestamp %#x/%#x: a release's checksum cannot depend "+
				"on when it was packed", f.Name, f.ModifiedDate, f.ModifiedTime)
		}
	}
	// The order is the packer's, spelled once: plan, manifest, images by sorted name.
	var names []string
	for _, f := range zr.File {
		names = append(names, f.Name)
	}
	want := []string{FlashJSONName, ManifestName,
		"images/assets/clock_assets.bin", "images/bootloader/bootloader.bin",
		"images/gorb-os.bin", "images/ota_data_initial.bin", "images/partition_table/partition-table.bin"}
	if fmt.Sprint(names) != fmt.Sprint(want) {
		t.Errorf("members are %v, want %v", names, want)
	}
}

// TestReleaseBundleMemberDigestsMatchTheZip is the same claim from the other side: the
// file a fetcher pulls out of the archive digests to what flash.json says, with no
// padding and no header rewrite in between. A reader that gets anything else holds a
// corrupt download, and this is the sentence that tells it so.
func TestReleaseBundleMemberDigestsMatchTheZip(t *testing.T) {
	build := writeFixtureBuild(t, filepath.Join(t.TempDir(), "three"))
	manifest, err := os.ReadFile(filepath.Join(build, ManifestName))
	if err != nil {
		t.Fatal(err)
	}
	blob, err := WriteBundleRelease(manifest, openFromBuild(build), "v1.8.4", ReleaseChip)
	if err != nil {
		t.Fatal(err)
	}
	zr, err := zip.NewReader(bytes.NewReader(blob), int64(len(blob)))
	if err != nil {
		t.Fatal(err)
	}
	doc := parseFlashJSON(t, func() []byte {
		raw, err := readZipMember(zr, FlashJSONName)
		if err != nil {
			t.Fatal(err)
		}
		return raw
	}())
	for _, img := range doc.Plans.Full.Images {
		raw, err := readZipMember(zr, img.File)
		if err != nil {
			t.Errorf("%s: %v", img.File, err)
			continue
		}
		sum := sha256.Sum256(raw)
		if got := hex.EncodeToString(sum[:]); got != img.SHA256 {
			t.Errorf("%s digests to %s, flash.json says %s", img.File, got, img.SHA256)
		}
		if len(raw) != img.Size {
			t.Errorf("%s is %d B, flash.json says %d", img.File, len(raw), img.Size)
		}
	}
}

func readZipMember(zr *zip.Reader, name string) ([]byte, error) {
	for _, f := range zr.File {
		if f.Name != name {
			continue
		}
		rc, err := f.Open()
		if err != nil {
			return nil, err
		}
		defer rc.Close()
		var buf bytes.Buffer
		if _, err := buf.ReadFrom(rc); err != nil {
			return nil, err
		}
		return buf.Bytes(), nil
	}
	return nil, fmt.Errorf("no %s in the bundle", name)
}
