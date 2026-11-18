package firmware

// flash.json is the release's flash plan: a projection of the esprom.FlashPlan that
// PlanFromManifest builds out of the manifest beside it, plus the one fact a manifest
// cannot name (erase the chip first, or keep what is on it) and the digests a fetcher
// needs before it trusts a member. It is written at pack time by the same invocation
// that packs the images, so a release carries one flash description that Orb Manager
// and a browser both read (docs/design.md §14.1 step 2).
//
// It is a projection, never a second source. Every field here is either the plan's, or
// the manifest's own words, or a digest of the bytes as packed; a field that tempts a
// reader with something else does not belong in format 1.

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"path"
	"strconv"
	"strings"

	"github.com/gregtakacs/gorb-os/tools/orb-manager/internal/esprom"
)

// FlashJSONName is the member the release step generates, beside the manifest at the
// top level of the bundle. A bundle without it stays legal — it describes the same
// images the manifest names, and a reader that never looks it up is unaffected by it.
const FlashJSONName = "flash.json"

// flashJSONFormat is the schema version this file writes. A reader refuses a format it
// does not know, naming the number it read; that rule is what leaves room for K1's
// signed format 2 instead of guessing at it (docs/design.md §14.8), which is also why
// format 1 carries no key and no signature field.
const flashJSONFormat = 1

// ReleaseChip is the one chip this repo builds for, and the only chip format 1 may be
// written into: BUILDING.md's target table, the same word idf.py puts in the manifest's
// extra_esptool_args. It is checked against every image header's chip ID by
// esprom.CheckPlanChipIDs on the way in.
const ReleaseChip = "esp32s3"

// updateKeep is the RETENTION INVARIANT from partitions.csv, said out loud: the
// partitions an update plan leaves alone, so a board already running gorb-os keeps its
// Wi-Fi, its settings and its claim. It is an assertion the flasher must honour, not a
// list of writes — the manifest never lists these, and the full plan needs no keep list
// because the whole chip is erased first.
var updateKeep = []string{"nvs", "otadata", "phy_init", "storage", "assets", "apps"}

// The document is built from these structs and nothing else: field order is the
// struct's, so the published bytes never depend on Go sorting map keys. A field that
// quietly changed the published bytes would make a release's sha256 name something
// other than the file.
type flashJSONImage struct {
	File   string `json:"file"`
	Offset string `json:"offset"`
	Size   int    `json:"size"`
	SHA256 string `json:"sha256"`
}

type flashJSONPlan struct {
	Erase  string           `json:"erase"`
	Keep   []string         `json:"keep,omitempty"`
	Images []flashJSONImage `json:"images"`
}

type flashJSONFlash struct {
	Mode string `json:"mode"`
	Size string `json:"size"`
	Freq string `json:"freq"`
}

type flashJSONBody struct {
	Full   flashJSONPlan `json:"full"`
	Update flashJSONPlan `json:"update"`
}

type flashJSONDoc struct {
	Format  int            `json:"format"`
	Version string         `json:"version"`
	Chip    string         `json:"chip"`
	Flash   flashJSONFlash `json:"flash"`
	Plans   flashJSONBody  `json:"plans"`
}

// flashJSONManifest is the slice of idf.py's manifest this projection needs, and it is
// deliberately the only thing read out of it: the three flash_settings words verbatim
// (the plan keeps them as numbers, and the file says what idf.py said), and the path at
// each offset, which is the one fact the FlashPlan does not carry — Image.Name is the
// display basename, and a member path has to name the subdirectory the image came from.
// Offsets, order and the image set itself come from the plan, never from here.
type flashJSONManifest struct {
	FlashSettings struct {
		FlashMode string `json:"flash_mode"`
		FlashSize string `json:"flash_size"`
		FlashFreq string `json:"flash_freq"`
	} `json:"flash_settings"`
	FlashFiles map[string]string `json:"flash_files"`
}

// FlashJSON renders the format-1 release plan for a bundle's images: the plan
// esprom read off the manifest, plus the two erases a manifest cannot name.
//
// files is the bundle's own member map — the manifest under ManifestName and every
// image under the key it was packed at — so size and sha256 describe the bytes as they
// sit in the zip, before pad4 and before the offset-0 flash-parameter rewrite, which
// the flasher applies at write time in that order (esprom.prepareImage). A reader that
// digests a member and gets something else holds a corrupt file.
//
// The plan is the only source of what gets flashed and in what order: an empty plan is
// a bug and is refused the way PlanFromManifest refuses one, naming flasher_args.json.
func FlashJSON(plan esprom.FlashPlan, files map[string][]byte, version, chip string) ([]byte, error) {
	if len(plan.Images) == 0 {
		return nil, fmt.Errorf("%s: no images listed in %s", FlashJSONName, ManifestName)
	}
	if strings.TrimSpace(version) == "" {
		return nil, fmt.Errorf("%s: no version to write: a release file that cannot say which release it is would leave a reader flashing the wrong one", FlashJSONName)
	}
	if strings.TrimSpace(chip) == "" {
		return nil, fmt.Errorf("%s: no chip to write: format 1 names the one chip this bundle may be flashed into", FlashJSONName)
	}
	raw, ok := files[ManifestName]
	if !ok || len(raw) == 0 {
		return nil, fmt.Errorf("%s: %s is not among the bundle's members, so the flash settings have no source", FlashJSONName, ManifestName)
	}
	var fm flashJSONManifest
	if err := json.Unmarshal(raw, &fm); err != nil {
		return nil, fmt.Errorf("%s: parse %s: %w", FlashJSONName, ManifestName, err)
	}
	if len(fm.FlashFiles) == 0 {
		return nil, fmt.Errorf("%s: no images listed in %s", FlashJSONName, ManifestName)
	}
	if fm.FlashSettings.FlashSize == "0MB" || fm.FlashSettings.FlashSize == "0mb" {
		return nil, fmt.Errorf("%s: %s declares a flash size of 0MB, so no write in this plan can be checked against the chip", FlashJSONName, ManifestName)
	}
	relAt, err := pathsByOffset(fm.FlashFiles)
	if err != nil {
		return nil, err
	}

	entries, err := flashJSONEntries(plan, files, relAt)
	if err != nil {
		return nil, err
	}
	if err := checkFlashJSONGeometry(plan, entries, fm.FlashSettings.FlashSize); err != nil {
		return nil, err
	}

	doc := flashJSONDoc{
		Format:  flashJSONFormat,
		Version: version,
		Chip:    chip,
		Flash: flashJSONFlash{
			Mode: fm.FlashSettings.FlashMode,
			Size: fm.FlashSettings.FlashSize,
			Freq: fm.FlashSettings.FlashFreq,
		},
		Plans: flashJSONBody{
			// Two plans, not one plus a flag the caller sets: the browser has already
			// chosen by the time it reads this, and a name is easier to pin in a test
			// than a boolean is to misread. The images are the same array either way —
			// §14.1's promise is that both boards get the same firmware.
			Full:   flashJSONPlan{Erase: "chip", Images: entries},
			Update: flashJSONPlan{Erase: "none", Keep: updateKeep, Images: entries},
		},
	}
	var out bytes.Buffer
	enc := json.NewEncoder(&out)
	enc.SetEscapeHTML(false)
	enc.SetIndent("", "  ")
	if err := enc.Encode(doc); err != nil {
		return nil, fmt.Errorf("%s: %w", FlashJSONName, err)
	}
	return out.Bytes(), nil
}

// flashJSONEntries projects the plan onto member paths, sizes and digests, in the
// plan's own order. Sizes and digests come from files rather than the plan's Data,
// because the manifest may name two paths that bundleKey flattens onto one member: the
// zip holds the one copy that survived, and that copy is what a reader digests.
func flashJSONEntries(plan esprom.FlashPlan, files map[string][]byte, relAt map[uint32]string) ([]flashJSONImage, error) {
	entries := make([]flashJSONImage, 0, len(plan.Images))
	seen := map[uint32]bool{}
	for _, img := range plan.Images {
		if seen[img.Offset] {
			return nil, fmt.Errorf("%s: two writes at %s would overwrite each other", FlashJSONName, offsetText(img.Offset))
		}
		seen[img.Offset] = true
		rel, ok := relAt[img.Offset]
		if !ok {
			return nil, fmt.Errorf("%s: the plan writes at %s, which %s names no image for", FlashJSONName, offsetText(img.Offset), ManifestName)
		}
		key := bundleKey(rel)
		// The same defence the loader runs, stated here so a generated file can never
		// carry a path a reader would have to clean to use: under images/, forward
		// slashes, nothing left to traverse. bundleKey already flattens ../escape.bin
		// and /etc/passwd onto images/escape.bin and images/etc/passwd; what is refused
		// here is a path that would not, because flash.json's reader has no build dir to
		// resolve it against — only the zip beside it.
		if !strings.HasPrefix(key, ImageDir+"/") || strings.HasPrefix(key, "/") || path.Clean(key) != key {
			return nil, fmt.Errorf("%s: %s at %s cannot be named inside %s/ — it flattens to %q", FlashJSONName, rel, offsetText(img.Offset), ImageDir, key)
		}
		if path.Base(key) != img.Name {
			return nil, fmt.Errorf("%s: %s at %s is %s in the plan and %q in %s", FlashJSONName, key, offsetText(img.Offset), img.Name, path.Base(key), ManifestName)
		}
		data, ok := files[key]
		if !ok {
			return nil, fmt.Errorf("%s names %s, which the bundle does not hold", FlashJSONName, key)
		}
		sum := sha256.Sum256(data)
		entries = append(entries, flashJSONImage{
			File:   key,
			Offset: offsetText(img.Offset),
			Size:   len(data),
			SHA256: hex.EncodeToString(sum[:]),
		})
	}
	return entries, nil
}

// checkFlashJSONGeometry is where a plan that cannot be flashed stops being published
// rather than reaching a reader: two writes that overlap once the flasher pads each to
// its 4-byte boundary, and any write that runs off the end of the flash the manifest
// itself declares. The order refusal is not decoration: the overlap check is only sound
// on the plan's own low-to-high order, so a caller that hand-builds a plan cannot skip
// past the two structural refusals by handing it in shuffled.
func checkFlashJSONGeometry(plan esprom.FlashPlan, entries []flashJSONImage, flashSizeWord string) error {
	var prevOffset, prevEnd uint64
	var prevFile string
	for i, img := range plan.Images {
		if i > 0 && uint64(img.Offset) <= prevOffset {
			return fmt.Errorf("%s: %s at %s does not follow %s at %s — a plan is ordered low offset to high",
				FlashJSONName, entries[i].File, entries[i].Offset, prevFile, offsetText(uint32(prevOffset)))
		}
		end := uint64(img.Offset) + uint64(pad4Len(entries[i].Size))
		if i > 0 && uint64(img.Offset) < prevEnd {
			return fmt.Errorf("%s: %s at %s ends at 0x%x once padded to 4 bytes, past the start of %s at %s",
				FlashJSONName, prevFile, offsetText(uint32(prevOffset)), prevEnd, entries[i].File, entries[i].Offset)
		}
		if end > uint64(plan.FlashSize) {
			return fmt.Errorf("%s: %s at %s ends at 0x%x, past the flash this bundle declares (%s, %d MB)",
				FlashJSONName, entries[i].File, entries[i].Offset, end, flashSizeWord, plan.FlashSize>>20)
		}
		prevOffset, prevEnd, prevFile = uint64(img.Offset), end, entries[i].File
	}
	return nil
}

// pathsByOffset reads the manifest's flash_files as offset -> relative path. Parsing
// the keys is unavoidable (JSON hands them over as text) and mirrors esprom.parseOffset;
// nothing here reorders, adds or drops a write, which is the plan's job.
func pathsByOffset(files map[string]string) (map[uint32]string, error) {
	out := make(map[uint32]string, len(files))
	for offStr, rel := range files {
		off, err := parseOffsetText(offStr)
		if err != nil {
			return nil, fmt.Errorf("%s: %w", FlashJSONName, err)
		}
		out[off] = rel
	}
	return out, nil
}

// parseOffsetText accepts what idf.py writes and esptool takes: 0x-prefixed or bare
// hex, 32 bits wide. A key that is not an offset is a corrupt manifest, and naming it
// beats dropping the entry it guards.
func parseOffsetText(s string) (uint32, error) {
	t := strings.ToLower(strings.TrimSpace(s))
	t = strings.TrimPrefix(t, "0x")
	v, err := strconv.ParseUint(t, 16, 32)
	if err != nil {
		return 0, fmt.Errorf("bad image offset %q in %s", s, ManifestName)
	}
	return uint32(v), nil
}

// offsetText is the offset as esptool spells it: lowercase, no leading zeros, and text
// rather than a number — as a number the bootloader's 0x0 is falsy, and a reader that
// tests for it skips the one write a board cannot boot without.
func offsetText(off uint32) string { return "0x" + strconv.FormatUint(uint64(off), 16) }

// pad4Len is how far a write reaches once the flasher pads it to the 4-byte boundary
// esprom.pad4 enforces: the same arithmetic, without the copy.
func pad4Len(n int) int {
	if r := n % 4; r != 0 {
		return n + 4 - r
	}
	return n
}

// checkBundleFlashJSON is the one promise Load gains from this file: a bundle may
// carry no flash.json, and a bundle that carries one may not carry one the hub ignores.
// Absent stays legal — a bundle from before O0, a bare build dir, an operator's own
// pack — because a hub that refuses a file for lacking something the hub never reads is
// a worse hub. Present-and-unreadable is refused here, before a port is opened, so the
// plan the site reads cannot be quietly corrupt in someone's Downloads folder.
//
// The full read-side contract — digests checked against the members, the geometry
// re-derived, every hostile number refused by name — is O0 step 3's; this is the
// honesty floor that keeps a half-written file from looking like a promise.
func checkBundleFlashJSON(files map[string][]byte) error {
	doc, ok := files[FlashJSONName]
	if !ok {
		return nil
	}
	var parsed flashJSONDoc
	if err := json.Unmarshal(doc, &parsed); err != nil {
		return fmt.Errorf("%s is in the bundle but does not parse, so the hub cannot tell what this firmware flashes: %w", FlashJSONName, err)
	}
	if parsed.Format != flashJSONFormat {
		return fmt.Errorf("%s declares format %d, which this hub does not read: it knows format %d, and a plan it cannot read in full is a plan it will not flash",
			FlashJSONName, parsed.Format, flashJSONFormat)
	}
	for _, planName := range []string{"full", "update"} {
		plan := parsed.Plans.Full
		if planName == "update" {
			plan = parsed.Plans.Update
		}
		for _, img := range plan.Images {
			if _, ok := files[img.File]; !ok {
				return fmt.Errorf("%s names %s in its %s plan, which the bundle does not hold", FlashJSONName, img.File, planName)
			}
		}
	}
	return nil
}
