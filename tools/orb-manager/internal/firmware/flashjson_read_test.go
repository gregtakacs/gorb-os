package firmware

// The reader contract under attack: every hostile case docs/specs/o0-design.md lists,
// run through the same Load a hub uses, plus the fixtures beside these tests. Each
// refusal must name what it refused, and none of this may involve a device: the point
// is that a bad file never reaches a port, so no test here constructs or dials one.

import (
	"archive/zip"
	"bytes"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// hostileFixture reads one of the committed fixtures: readable zip, refused content.
// The fixtures live at the tool's testdata, not the package's, so a reader of the diff
// finds them beside the generator that rebuilds them.
func hostileFixture(t *testing.T, name string) []byte {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join("..", "..", "testdata", "o0", name))
	if err != nil {
		t.Fatalf("read fixture: %v", err)
	}
	return raw
}

// wantLoadRefusal loads a fixture and requires the refusal to name the given facts,
// which is the contract: an error that says only "invalid" cannot be acted on.
func wantLoadRefusal(t *testing.T, raw []byte, name string, wants ...string) error {
	t.Helper()
	_, err := Load(raw, name)
	if err == nil {
		t.Fatalf("%s: Load accepted it, so a board could have met this file", name)
	}
	for _, w := range wants {
		if !strings.Contains(err.Error(), w) {
			t.Errorf("%s: error = %v, want it to name %q", name, err, w)
		}
	}
	return err
}

// TestFlashJSONReadZipSlip: member names that escape the bundle directory. The loader
// folds them inside (the tests say so out loud rather than trusting it), and the file
// that names one is refused for it — the claim, not the archive.
func TestFlashJSONReadZipSlip(t *testing.T) {
	raw := hostileFixture(t, "zip-slip-dotdot.zip")
	members := bundleOf(t, raw)
	for _, want := range []string{"escape.bin", "etc/passwd", `images\a\..\b`} {
		if _, ok := members[want]; !ok {
			t.Errorf("the traversal %q is still standing outside the bundle", want)
		}
	}
	for name := range members {
		if strings.HasPrefix(name, "..") || strings.HasPrefix(name, "/") {
			t.Errorf("member %q escaped the bundle directory", name)
		}
	}
	for _, sub := range []struct{ what, claim string }{
		{"dotdot", `"file": "../escape.bin"`},
		{"absolute", `"file": "/etc/passwd"`},
		{"backslash", `"file": "images\\a\\..\\b"`},
	} {
		blob := patchMember(t, raw, FlashJSONName, func(in []byte) []byte {
			return bytes.Replace(in, []byte(`"file": "../escape.bin"`), []byte(sub.claim), 1)
		})
		t.Run(sub.what, func(t *testing.T) {
			wantLoadRefusal(t, blob, "zip-slip-"+sub.what+".zip", "does not hold")
		})
	}
}

// TestFlashJSONReadDuplicateMemberName: the same member twice, once with different
// bytes. The map the loader builds would lose one image with no trace, so the zip is
// refused by name before anything reads it.
func TestFlashJSONReadDuplicateMemberName(t *testing.T) {
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	for i, body := range []string{`{"flash_settings":{}}`, `{"flash_settings":{"flash_mode":"qio"}}`} {
		w, err := zw.Create(ManifestName)
		if err != nil {
			t.Fatal(err)
		}
		fmt.Fprintf(w, "%s", body)
		_ = i
	}
	if err := zw.Close(); err != nil {
		t.Fatal(err)
	}
	wantLoadRefusal(t, buf.Bytes(), "dupes.zip", "two members named", ManifestName)
}

// TestFlashJSONReadZipBomb: five members that really do expand to 12 MB each. The
// entry count and headers are honest; the aggregate is what the reader caps, and the
// refusal fires before the expansion is resident.
func TestFlashJSONReadZipBomb(t *testing.T) {
	wantLoadRefusal(t, hostileFixture(t, "zip-bomb.zip"), "zip-bomb.zip", "expands beyond")
}

// TestFlashJSONReadEntryCap: an archive whose bulk is a fan-out, refused by the count
// ceiling with today's message, naming the count the file crossed.
func TestFlashJSONReadEntryCap(t *testing.T) {
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	w, _ := zw.Create(ManifestName)
	w.Write([]byte(`{"flash_settings":{}}`))
	for i := 0; i < maxZipEntries; i++ {
		w, _ := zw.Create(fmt.Sprintf("f%02d.bin", i))
		w.Write([]byte("x"))
	}
	if err := zw.Close(); err != nil {
		t.Fatal(err)
	}
	wantLoadRefusal(t, buf.Bytes(), "fanout.zip", fmt.Sprintf("has %d files", maxZipEntries+1))
}

// TestFlashJSONReadRefusesMissingMember: the plan names a member the zip does not
// hold. The refusal says which plan made the claim.
func TestFlashJSONReadRefusesMissingMember(t *testing.T) {
	blob := patchMember(t, hostileFixture(t, "valid-release.zip"), FlashJSONName, func(in []byte) []byte {
		return bytes.Replace(in, []byte(`"file": "images/gorb-os.bin"`), []byte(`"file": "images/gone.bin"`), 1)
	})
	wantLoadRefusal(t, blob, "missing-member.zip", "does not hold", "images/gone.bin")
}

// TestFlashJSONReadRefusesOverlappingImages: two writes that reach over each other
// once the flasher pads each to its 4-byte boundary. Both numbers and both names.
func TestFlashJSONReadRefusesOverlappingImages(t *testing.T) {
	blob := patchMember(t, hostileFixture(t, "valid-release.zip"), FlashJSONName, func(in []byte) []byte {
		return bytes.ReplaceAll(in, []byte(`"offset": "0x8000"`), []byte(`"offset": "0x10"`))
	})
	wantLoadRefusal(t, blob, "overlap.zip", "overlap", "partition-table.bin", "bootloader.bin")
}

// TestFlashJSONReadRefusesPastDeclaredSize: the app at 0xFF0000 in a 16 MB part. The
// refusal quotes the offset in decimal and the size in the file's own words — never a
// clamp, because a clamped plan is the hostile plan flashed anyway.
func TestFlashJSONReadRefusesPastDeclaredSize(t *testing.T) {
	wantLoadRefusal(t, hostileFixture(t, "test-flash-past-size.zip"), "past-size.zip",
		"flash.json", "16777216", "16MB")
}

// TestFlashJSONReadRefusesDigestMismatch: a sha256 one hex character off from the
// member beside it. A reader that digests a member and gets the file's value holds a
// corrupt file, and the hub says so rather than flashing half a release.
func TestFlashJSONReadRefusesDigestMismatch(t *testing.T) {
	wantLoadRefusal(t, hostileFixture(t, "test-digest-mismatch.zip"), "digest.zip",
		"flash.json", "does not match", "images/")
}

// TestFlashJSONReadRefusesSizeMismatch: a declared size that is not the member's
// length. Both numbers go in the message; the reader cannot check either one after.
func TestFlashJSONReadRefusesSizeMismatch(t *testing.T) {
	blob := patchMember(t, hostileFixture(t, "valid-release.zip"), FlashJSONName, func(in []byte) []byte {
		return bytes.ReplaceAll(in, []byte(`"size": 8192`), []byte(`"size": 8191`))
	})
	wantLoadRefusal(t, blob, "size.zip", "declares 8191", "is 8192")
}

// TestFlashJSONReadRefusesPlansDisagreeing: two plans that would write different
// bytes are not the same firmware with a different erase. One image is cut from the
// update plan's list only: the file's own words, doctored the way a CDN's cache is.
func TestFlashJSONReadRefusesPlansDisagreeing(t *testing.T) {
	blob := patchMember(t, hostileFixture(t, "valid-release.zip"), FlashJSONName, func(in []byte) []byte {
		i := bytes.Index(in, []byte(`"erase": "none"`))
		j := bytes.Index(in[i:], []byte(`"images": [`))
		k := bytes.Index(in[i+j:], []byte("},\n"))
		return append(append([]byte{}, in[:i+j+len(`"images": [`)]...), in[i+j+k+3:]...)
	})
	wantLoadRefusal(t, blob, "disagree.zip", "flash.json", "different image counts")
}

// TestFlashJSONReadRefusesHugeNumbers: a size written as 1e400 and an offset twenty
// digits wide. The parse surfaces them as the text they are, before any allocation;
// neither is clamped into a range that would pass.
func TestFlashJSONReadRefusesHugeNumbers(t *testing.T) {
	raw := hostileFixture(t, "test-huge-numbers.zip")
	t.Run("offset", func(t *testing.T) {
		wantLoadRefusal(t, raw, "huge-numbers.zip", "9999999999999999999", "not a byte offset")
	})
	t.Run("size", func(t *testing.T) {
		blob := patchMember(t, raw, FlashJSONName, func(in []byte) []byte {
			return bytes.ReplaceAll(in, []byte(`"offset": "9999999999999999999"`), []byte(`"offset": "0x11000"`))
		})
		wantLoadRefusal(t, blob, "huge-size.zip", "1e400", "not a byte count")
	})
}

// TestFlashJSONReadRefusesFormatBump: the format number the reader does not know,
// named as read. This is the one refusal K1 depends on.
func TestFlashJSONReadRefusesFormatBump(t *testing.T) {
	wantLoadRefusal(t, hostileFixture(t, "test-format-unknown.zip"), "format-bump.zip", "format 2")
}

// TestFlashJSONReadRefusesMissingFormat: a file that cannot say which format it is,
// which is how a half-written download arrives.
func TestFlashJSONReadRefusesMissingFormat(t *testing.T) {
	wantLoadRefusal(t, hostileFixture(t, "test-format-absent.zip"), "no-format.zip", "no format")
}

// TestFlashJSONReadRefusesFormatNotNumber: "1" in quotes is not 1 unquoted, and a
// reader that mixed them up would bless every other field of a lying file.
func TestFlashJSONReadRefusesFormatNotNumber(t *testing.T) {
	wantLoadRefusal(t, hostileFixture(t, "test-format-string.zip"), "format-string.zip", "does not parse")
}

// TestFlashJSONReadRefusesDuplicateFields: the same key twice in one object. Go's
// decoder would let the last one win, which is an edit of a promise; and two documents
// in one file is not one document with a note.
func TestFlashJSONReadRefusesDuplicateFields(t *testing.T) {
	t.Run("twice", func(t *testing.T) {
		wantLoadRefusal(t, hostileFixture(t, "test-dup-keys.zip"), "dup-keys.zip", "format", "twice")
	})
	t.Run("trailing", func(t *testing.T) {
		blob := patchMember(t, hostileFixture(t, "valid-release.zip"), FlashJSONName, func(in []byte) []byte {
			return append(append([]byte{}, in...), []byte("\n{}")...)
		})
		wantLoadRefusal(t, blob, "two-docs.zip", "second JSON document")
	})
}

// TestFlashJSONReadRefusesNonZip: the file that is not a zip at all is the dispatch's,
// not this reader's, and the three shapes must not start a fight over it.
func TestFlashJSONReadRefusesNonZip(t *testing.T) {
	t.Run("random", func(t *testing.T) {
		raw := bytes.Repeat([]byte("not firmware at all, just prose"), 8)
		raw[0] = 0x2C // a first byte that is neither PK nor 0xE9
		wantLoadRefusal(t, raw, "orb-firmware-v9.9.9.zip", "neither a firmware bundle nor an ESP image")
	})
	t.Run("empty", func(t *testing.T) {
		wantLoadRefusal(t, nil, "empty.zip", "empty")
	})
	t.Run("e9_is_the_merged_loaders", func(t *testing.T) {
		// The refusal may be the merged loader's — it must not be this reader's,
		// and it must not claim the file is nothing at all when it is an image.
		_, err := Load(espImage(nil), "orb-firmware-v9.9.9.zip")
		if err == nil || strings.Contains(err.Error(), "flash.json") || strings.Contains(err.Error(), "neither a firmware bundle") {
			t.Fatalf("0xE9 dispatches to the merged loader, which says what is short about it: %v", err)
		}
		if !strings.Contains(err.Error(), "too small") {
			t.Errorf("error = %v, want the merged loader's own refusal", err)
		}
	})
}

// TestFlashJSONReadRefusesEraseClaims: the erase is the difference between the two
// plans, and every wrong claim about it — including the reserved word — is refused
// before the hub could ever flash without it.
func TestFlashJSONReadRefusesEraseClaims(t *testing.T) {
	t.Run("full erases nothing", func(t *testing.T) {
		wantLoadRefusal(t, hostileFixture(t, "test-full-no-erase.zip"), "no-erase.zip", "erase")
	})
	t.Run("update erases the chip", func(t *testing.T) {
		wantLoadRefusal(t, hostileFixture(t, "test-erase-wrong.zip"), "erase-wrong.zip", "erase", "update")
	})
	t.Run("regions is reserved", func(t *testing.T) {
		blob := patchMember(t, hostileFixture(t, "test-erase-wrong.zip"), FlashJSONName, func(in []byte) []byte {
			return bytes.Replace(in, []byte(`"erase": "chip"`), []byte(`"erase": "regions"`), 1)
		})
		wantLoadRefusal(t, blob, "regions.zip", "reserved")
	})
}

// TestFlashJSONReadRefusesKeepPromises: an update that cannot name the partition the
// version bump guarantees unread is not an update.
func TestFlashJSONReadRefusesKeepPromises(t *testing.T) {
	for _, sub := range []struct{ what, replaceWith string }{
		{"no keep field", ``},
		{"keep without storage", `"keep": ["nvs", "otadata"]`},
	} {
		s := sub
		blob := patchMember(t, hostileFixture(t, "valid-release.zip"), FlashJSONName, func(in []byte) []byte {
			i := bytes.Index(in, []byte(`"keep"`))
			j := bytes.Index(in[i:], []byte("]"))
			out := append([]byte{}, in[:i]...)
			out = append(out, []byte(s.replaceWith)...)
			if s.replaceWith != "" {
				out = append(out, ',')
			}
			out = append(out, in[i+j+2:]...) // the original array, comma and all, is gone
			return out
		})
		t.Run(s.what, func(t *testing.T) {
			wantLoadRefusal(t, blob, "keep.zip", "storage")
		})
	}
}

// TestFlashJSONReadRefusesEmptyPlans: a plan that writes nothing is a bug wearing a
// release number, and it is refused as its plan.
func TestFlashJSONReadRefusesEmptyPlans(t *testing.T) {
	wantLoadRefusal(t, hostileFixture(t, "test-plan-images-empty.zip"), "empty-plans.zip", "no images")
}

// TestFlashJSONReadAcceptsUnknownFields: forward compatibility is the format's only
// growth story, so unknown fields are carried, not argued with. The file loads, the
// plan projects, and the member's bytes come back untouched.
func TestFlashJSONReadAcceptsUnknownFields(t *testing.T) {
	raw := hostileFixture(t, "test-unknown-fields-ok.zip")
	b, err := Load(raw, "unknown-fields.zip")
	if err != nil {
		t.Fatalf("unknown fields are tolerated by contract: %v", err)
	}
	if p := b.ReleasePlan(); p == nil || p.Format != 1 {
		t.Fatalf("ReleasePlan after a load that should have projected: %+v", p)
	}
	if got := string(bundleOf(t, raw)[FlashJSONName]); !strings.Contains(got, `"note": "keep me"`) {
		t.Errorf("the member's unknown field did not round-trip: %s", got)
	}
}

// TestReleasePlanProjectsFixtureBundle: a real release file, projected. The plan the
// hub hands a caller is the file's own claims: the full erase, the lowest offset, the
// same images in the same order, and the keep list naming storage.
func TestReleasePlanProjectsFixtureBundle(t *testing.T) {
	raw := hostileFixture(t, "valid-release.zip")
	b, err := Load(raw, "orb-firmware-v1.8.3.zip")
	if err != nil {
		t.Fatalf("the control fixture must load: %v", err)
	}
	p := b.ReleasePlan()
	if p == nil {
		t.Fatal("ReleasePlan on a bundle that carries a flash.json: got nil")
	}
	if p.Format != 1 || p.Chip != ReleaseChip || p.Erase != "chip" {
		t.Errorf("projection = format %d chip %q erase %q", p.Format, p.Chip, p.Erase)
	}
	if p.Full.Offset != 0 || len(p.Full.Images) != 5 {
		t.Errorf("full plan: lowest offset %d, %d images", p.Full.Offset, len(p.Full.Images))
	}
	if p.Update == nil || p.Update.Erase != "none" {
		t.Fatalf("update plan missing or erasing: %+v", p.Update)
	}
	sawStorage := false
	for _, k := range p.Update.Keep {
		sawStorage = sawStorage || k == "storage"
	}
	if !sawStorage {
		t.Errorf("keep promise missing: %v", p.Update.Keep)
	}
}

// TestReleasePlanBuiltInBundleHasNoFile: a bundle that carries no flash.json member stays
// legal — and ReleasePlan says so with nil, not with a refusal. The built-in bundle is the
// release's own firmware file since the release flow (spec 21's one build, release-flow-design
// §2), which does carry flash.json, so the planless case is the built-in bundle with that one
// member taken out.
func TestReleasePlanBuiltInBundleHasNoFile(t *testing.T) {
	if len(embedded) == 0 {
		t.Fatal("no firmware is compiled into this build of the hub")
	}
	zr, err := zip.NewReader(bytes.NewReader(embedded), int64(len(embedded)))
	if err != nil {
		t.Fatalf("read the built-in bundle: %v", err)
	}
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	for _, f := range zr.File {
		if f.Name == FlashJSONName {
			continue
		}
		rc, err := f.Open()
		if err != nil {
			t.Fatalf("open %s: %v", f.Name, err)
		}
		w, err := zw.CreateHeader(&zip.FileHeader{Name: f.Name, Method: f.Method, Modified: f.Modified})
		if err != nil {
			t.Fatalf("write %s: %v", f.Name, err)
		}
		if _, err := io.Copy(w, rc); err != nil {
			t.Fatalf("copy %s: %v", f.Name, err)
		}
		rc.Close()
	}
	if err := zw.Close(); err != nil {
		t.Fatalf("close: %v", err)
	}
	b, err := Load(buf.Bytes(), "built-in without flash.json")
	if err != nil {
		t.Fatalf("Load: %v", err)
	}
	if p := b.ReleasePlan(); p != nil {
		t.Errorf("a bundle with no flash.json member reported a plan: %+v", p)
	}
}
