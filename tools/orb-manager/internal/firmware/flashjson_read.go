// The reader's half of the release file (docs/firmware-release-file.md): everything a
// hostile flash.json can claim, refused before any port opens.
//
// A reader may hold this file from a CDN and nothing else — no repo, no git, no CI — so
// the hub's own read is the contract's proving ground: what Load refuses, the site can
// assume a browser refuses too, and what Load accepts is safe to hand an erase command.
// Absent stays legal (a bundle from before O0, a bare build dir, an operator's own pack);
// present-and-wrong is refused, and every refusal names the file's own value: the format
// number read, the member looked for, the offset and the declared size around an image
// that would run off the end. A bundle that fails never reaches a dial tone: this file
// neither opens ports nor constructs devices, and the tests say so by never building one.
//
// Numbers are read as the text the file carries, never through a coercion that could
// clamp them: a size written as 1e400 and a 20-digit offset are refused by the parse,
// with that text in the message, before anything is allocated from them. Unknown fields
// are tolerated; an unknown format number is not, which is what leaves room for the
// signed format 2 (K1) without a reader ever guessing at it.
//
// The zip's own caps — maxBundle, maxZipEntries, maxExpanded in firmware.go — keep their
// present meaning and messages and are enforced while reading: this file validates what
// is resident, so a header lying about its expanded size is refused by the reader that
// reads it (loadBundle), not here.

package firmware

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"path"
	"sort"
	"strconv"
	"strings"
)

// ReleaseFile is the release plan as the file states it, decoded and checked: what
// Bundle.ReleasePlan returns when the bundle carries a flash.json, and the shape the
// hub's reader hands a caller that wants to say what a release would do without
// flashing it. Version and Chip are the file's own words; Full and Update are the two
// plans, always both present in a file that parses (the update's keep promise rides on
// it); Erase is the full plan's erase word, which format 1 allows to say only "chip";
// and Regions stays nil in a file a format-1 reader may accept — a file carrying the
// reserved regions erase is refused, nil, with the message saying why.
type ReleaseFile struct {
	Format  int              `json:"format"`
	Version string           `json:"version"`
	Chip    string           `json:"chip"`
	Flash   FlashSettings    `json:"flash"`
	Full    FlashPlanJSON    `json:"full"`
	Update  *FlashPlanJSON   `json:"update,omitempty"`
	Erase   string           `json:"erase"`
	Regions map[string]int64 `json:"regions,omitempty"`
}

// FlashSettings is the manifest's flash_settings, as the file repeats it: the three
// words esptool takes verbatim. A reader that wants bytes turns Size "16MB" into 16777216.
type FlashSettings struct {
	Mode string `json:"mode"`
	Size string `json:"size"`
	Freq string `json:"freq"`
}

// FlashPlanJSON is one plan of the file: the erase word, the keep promise (only the
// update plan carries it), the lowest offset the plan writes at, and the image entries
// exactly as the file lists them, in order. Offset and Size are bytes; SHA256 is
// lowercase hex over the member as it sits in the zip, before pad4 and before the
// offset-0 rewrite, which belong to the flasher at flash time.
type FlashPlanJSON struct {
	Erase  string     `json:"erase"`
	Keep   []string   `json:"keep,omitempty"`
	Offset int64      `json:"offset"`
	Images []PartJSON `json:"images"`
}

// PartJSON is one image entry: the member path, the offset to write it at, its declared
// size in bytes, and the lowercase-hex sha256 of the member as packed.
type PartJSON struct {
	File   string `json:"file"`
	Offset int64  `json:"offset"`
	Size   int64  `json:"size"`
	SHA256 string `json:"sha256"`
}

// readReleasePlan returns the typed plan of a bundle's flash.json, or nil when the
// bundle carries no member at all — which stays legal. Every error it returns reads,
// once loadBundle wraps it, as "firmware bundle <source>: flash.json <what>", naming the
// fact it refused on. It validates only against the resident member table: nothing here
// allocates from a declared size or trusts a header.
func readReleasePlan(files map[string][]byte) (*ReleaseFile, error) {
	raw, ok := files[FlashJSONName]
	if !ok {
		return nil, nil
	}
	return parseReleasePlan(raw, files)
}

// ParseFlashJSON is the exported entry point of the reader contract: hand it the bytes
// of a flash.json member and the member table of the bundle beside it (readBundleFiles,
// or any equivalent that maps plain member names to bytes) and it answers with the
// typed plan or an error naming what the file got wrong. It never allocates from a
// declared size, never opens a port, and never trusts one. A caller outside this
// package is the site's own reader of the same file; the rules here are the rules the
// hub enforces before it would ever touch a board, so the site can treat them as the
// contract it tests against.
func ParseFlashJSON(raw []byte, files map[string][]byte) (*ReleaseFile, error) {
	return parseReleasePlan(raw, files)
}

// parseReleasePlan is the whole rule set. The document is decoded through RawMessage
// throughout: every number is re-read from the text the file carries, so a hostile value
// is refused as the text it is and never coerced into a range that would pass.
func parseReleasePlan(raw []byte, files map[string][]byte) (*ReleaseFile, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	var top map[string]json.RawMessage
	if err := dec.Decode(&top); err != nil {
		return nil, fmt.Errorf("%s does not parse: %v", FlashJSONName, err)
	}
	if err := checkSingleDocument(dec); err != nil {
		return nil, err
	}
	if key := duplicateFieldName(raw); key != "" {
		return nil, fmt.Errorf("%s carries the key %q twice; the file must mean one thing by each field", FlashJSONName, key)
	}

	plan := &ReleaseFile{Regions: nil}
	formatRaw, ok := top["format"]
	if !ok {
		return nil, fmt.Errorf("%s declares no format, so this hub cannot say which contract it is reading", FlashJSONName)
	}
	if len(formatRaw) > 0 && formatRaw[0] == '"' {
		return nil, fmt.Errorf("%s does not parse: format is a string, and format 1 carries a number", FlashJSONName)
	}
	fv, err := json.Number(string(formatRaw)).Int64()
	if err != nil {
		return nil, fmt.Errorf("%s format %s is not an integer", FlashJSONName, string(formatRaw))
	}
	if int(fv) != flashJSONFormat {
		return nil, fmt.Errorf("%s declares format %d, which this hub does not read: it knows format %d, and a plan it cannot read in full is a plan it will not flash", FlashJSONName, fv, flashJSONFormat)
	}
	plan.Format = flashJSONFormat

	if err := json.Unmarshal(top["version"], &plan.Version); err != nil {
		return nil, fmt.Errorf("%s does not parse: version is not a string, so a reader that unpacked the wrong file cannot say so", FlashJSONName)
	}
	if strings.TrimSpace(plan.Version) == "" {
		return nil, fmt.Errorf("%s names no version: the file that cannot say which release it is would leave a reader flashing the wrong one", FlashJSONName)
	}
	if err := json.Unmarshal(top["chip"], &plan.Chip); err != nil {
		return nil, fmt.Errorf("%s does not parse: chip is not a string", FlashJSONName)
	}
	if plan.Chip != ReleaseChip {
		return nil, fmt.Errorf("%s targets chip %q; this build writes %s boards", FlashJSONName, plan.Chip, ReleaseChip)
	}
	if _, ok := top["regions"]; ok {
		return nil, fmt.Errorf("%s carries the reserved regions field; format 1 refuses it rather than flash without the erase it promises", FlashJSONName)
	}

	var flash map[string]json.RawMessage
	if err := json.Unmarshal(top["flash"], &flash); err != nil {
		return nil, fmt.Errorf("%s does not parse: flash is not the object of mode, size and freq this format carries", FlashJSONName)
	}
	if err := json.Unmarshal(flash["mode"], &plan.Flash.Mode); err != nil {
		return nil, fmt.Errorf("%s flash mode is not a string", FlashJSONName)
	}
	if !knownFlashMode(plan.Flash.Mode) {
		return nil, fmt.Errorf("%s flash.mode %q is not one of qout, dio, dout, qio", FlashJSONName, plan.Flash.Mode)
	}
	if err := json.Unmarshal(flash["size"], &plan.Flash.Size); err != nil {
		return nil, fmt.Errorf("%s flash size is not a string", FlashJSONName)
	}
	declared, ok := declaredFlashBytes(plan.Flash.Size)
	if !ok {
		return nil, fmt.Errorf("%s flashSize %q is not a flash size", FlashJSONName, plan.Flash.Size)
	}
	if err := json.Unmarshal(flash["freq"], &plan.Flash.Freq); err != nil {
		return nil, fmt.Errorf("%s flash freq is not a string", FlashJSONName)
	}

	var plans map[string]json.RawMessage
	if err := json.Unmarshal(top["plans"], &plans); err != nil {
		return nil, fmt.Errorf("%s does not parse: plans is not an object of a full and an update plan", FlashJSONName)
	}
	fullRaw, ok := plans["full"]
	if !ok {
		return nil, fmt.Errorf("%s declares no full plan, and a reader automating both actions cannot guess at the erase", FlashJSONName)
	}
	updateRaw, ok := plans["update"]
	if !ok {
		return nil, fmt.Errorf("%s declares no update plan, and a reader automating both actions cannot guess at the keep", FlashJSONName)
	}
	full, err := readPlanJSON(fullRaw, "full", files, declared, plan.Flash.Size)
	if err != nil {
		return nil, err
	}
	update, err := readPlanJSON(updateRaw, "update", files, declared, plan.Flash.Size)
	if err != nil {
		return nil, err
	}
	if err := checkPlansAgree(full, update); err != nil {
		return nil, err
	}
	if err := checkKeepPromise(update); err != nil {
		return nil, err
	}
	plan.Full = full
	plan.Update = &update
	plan.Erase = full.Erase
	return plan, nil
}

// checkSingleDocument refuses a file that is two documents: encoding/json happily hands
// the first to a struct, and a plan read off half a file is a plan someone edited.
func checkSingleDocument(dec *json.Decoder) error {
	tok, err := dec.Token()
	switch {
	case err == io.EOF:
		return nil
	case err != nil:
		return fmt.Errorf("%s does not parse: %v", FlashJSONName, err)
	default:
		_ = tok
		return fmt.Errorf("%s holds a second JSON document after the first, and a reader cannot tell which half was meant", FlashJSONName)
	}
}

// readPlanJSON checks one plan. which is "full" or "update"; every message says which,
// and an image that would run off the end is refused with the offset in decimal, the
// end in decimal and the declared size in the same words the file declares it.
func readPlanJSON(raw json.RawMessage, which string, files map[string][]byte, declared int64, sizeWord string) (FlashPlanJSON, error) {
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(raw, &fields); err != nil {
		return FlashPlanJSON{}, fmt.Errorf("%s plans.%s is not an object", FlashJSONName, which)
	}
	plan := FlashPlanJSON{}

	var erase string
	if er, ok := fields["erase"]; !ok {
		return FlashPlanJSON{}, fmt.Errorf("%s %s plan declares no erase, and the erase is the whole difference between the two plans", FlashJSONName, which)
	} else if err := json.Unmarshal(er, &erase); err != nil {
		return FlashPlanJSON{}, fmt.Errorf("%s %s erase is not a string: format 1 spells it chip or none", FlashJSONName, which)
	}
	switch {
	case erase == "regions":
		return FlashPlanJSON{}, fmt.Errorf("%s %s erase %q is reserved for a later format; a reader that met it refuses rather than flash without the erase it was promised", FlashJSONName, which, erase)
	case which == "full" && erase != "chip":
		return FlashPlanJSON{}, fmt.Errorf("%s full plan erases %q; a full write is the board that may hold a different partition table, so the file must promise erase chip", FlashJSONName, erase)
	case which == "update" && erase != "none":
		return FlashPlanJSON{}, fmt.Errorf("%s update plan erases %q; an update is the board already running gorb-os, and its promise is that storage survives unread", FlashJSONName, erase)
	}
	plan.Erase = erase

	var images []json.RawMessage
	if err := json.Unmarshal(fields["images"], &images); err != nil {
		return FlashPlanJSON{}, fmt.Errorf("%s %s images is not an array of image entries", FlashJSONName, which)
	}
	if len(images) == 0 {
		return FlashPlanJSON{}, fmt.Errorf("%s %s plan lists no images to write", FlashJSONName, which)
	}
	for i, iraw := range images {
		part, err := readImageJSON(iraw, which, i, files)
		if err != nil {
			return FlashPlanJSON{}, err
		}
		for _, seen := range plan.Images {
			if seen.Offset == part.Offset {
				return FlashPlanJSON{}, fmt.Errorf("%s %s plan writes twice at %d: two writes at one offset overwrite each other", FlashJSONName, which, part.Offset)
			}
		}
		plan.Images = append(plan.Images, *part)
	}
	if keep, ok := fields["keep"]; ok {
		var ks []string
		if err := json.Unmarshal(keep, &ks); err != nil {
			return FlashPlanJSON{}, fmt.Errorf("%s %s keep is not a list of partition names", FlashJSONName, which)
		}
		plan.Keep = ks
	}
	if which == "full" && len(plan.Keep) > 0 {
		return FlashPlanJSON{}, fmt.Errorf("%s full plan carries a keep list; a full write erases the chip, and a file that promises both means neither", FlashJSONName)
	}
	if err := checkPlanGeometry(plan, which, declared, sizeWord); err != nil {
		return FlashPlanJSON{}, err
	}
	low := int64(-1)
	for _, p := range plan.Images {
		if low < 0 || p.Offset < low {
			low = p.Offset
		}
	}
	plan.Offset = low
	return plan, nil
}

// readImageJSON checks one entry of a plan's images list: the member it names must be a
// plain path under images/ and present in the resident table, its digest must match the
// bytes that sit there, and its declared size must match their length.
func readImageJSON(raw json.RawMessage, which string, i int, files map[string][]byte) (*PartJSON, error) {
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(raw, &fields); err != nil {
		return nil, fmt.Errorf("%s %s image %d is not an object", FlashJSONName, which, i)
	}
	var file string
	if err := json.Unmarshal(fields["file"], &file); err != nil {
		return nil, fmt.Errorf("%s %s image %d has no file name", FlashJSONName, which, i)
	}
	plain := strings.ReplaceAll(file, "\\", "/")
	if file == "" || strings.HasPrefix(file, "/") || plain != file || !strings.HasPrefix(file, ImageDir+"/") || path.Clean(file) != file {
		return nil, fmt.Errorf("%s names %q, which the bundle does not hold: a member path in this file is always a plain relative path under %s/", FlashJSONName, file, ImageDir)
	}
	data, ok := files[file]
	if !ok {
		return nil, fmt.Errorf("%s names %s in its %s plan, which the bundle does not hold", FlashJSONName, file, which)
	}

	var offText string
	if err := json.Unmarshal(fields["offset"], &offText); err != nil {
		return nil, fmt.Errorf("%s %s offset is not the hex text esptool takes", FlashJSONName, file)
	}
	off, err := parseOffsetText(offText)
	if err != nil {
		return nil, fmt.Errorf("%s %s offset %q is not a byte offset", FlashJSONName, file, offText)
	}

	sizeText, ok := fields["size"]
	if !ok {
		return nil, fmt.Errorf("%s %s declares no size", FlashJSONName, file)
	}
	size, err := json.Number(string(sizeText)).Int64()
	if err != nil {
		return nil, fmt.Errorf("%s %s size %s is not a byte count", FlashJSONName, file, string(sizeText))
	}
	if size < 0 {
		return nil, fmt.Errorf("%s %s size %d is below zero", FlashJSONName, file, size)
	}

	var sha string
	if err := json.Unmarshal(fields["sha256"], &sha); err != nil {
		return nil, fmt.Errorf("%s %s declares no sha256", FlashJSONName, file)
	}
	want, err := hex.DecodeString(sha)
	if err != nil || len(want) != 32 || strings.ToLower(sha) != sha {
		return nil, fmt.Errorf("%s %s sha256 %q is not 64 lowercase hex characters", FlashJSONName, file, sha)
	}
	if sha != digestOf(data) {
		return nil, fmt.Errorf("%s %s digest does not match %s in this bundle: a reader that digests a member and gets something else holds a corrupt file", FlashJSONName, file, file)
	}
	if size != int64(len(data)) {
		return nil, fmt.Errorf("%s %s declares %d bytes; %s in this bundle is %d", FlashJSONName, file, size, file, len(data))
	}
	return &PartJSON{File: file, Offset: int64(off), Size: size, SHA256: sha}, nil
}

// checkPlansAgree enforces the format's central design: the two plans differ in the
// erase and the keep list, and in nothing else. A file whose update writes different
// bytes than its full would make the site's two boards different firmwares wearing one
// version number, which is the disagreement O0 exists to make impossible. The order is
// part of the claim: the design says the same images in the same order, and a reader
// that compared sets would bless a reordered plan whose writes interleave differently.
func checkPlansAgree(full, update FlashPlanJSON) error {
	if len(full.Images) != len(update.Images) {
		return fmt.Errorf("%s plans list different image counts: a full and an update that write different byte counts are not the same firmware with a different erase", FlashJSONName)
	}
	for i, fp := range full.Images {
		up := update.Images[i]
		if fp != up {
			return fmt.Errorf("%s plans disagree on %s: the same firmware is two different write lists here", FlashJSONName, fp.File)
		}
	}
	return nil
}

// checkKeepPromise reads the retention invariant out loud: an update plan must name the
// partition the version bump guarantees unread, and the words around it do not matter if
// storage is not among them. It is an assertion the flasher must honour, and a reader
// that cannot verify it must not call the file an update.
func checkKeepPromise(update FlashPlanJSON) error {
	for _, k := range update.Keep {
		if k == "storage" {
			return nil
		}
	}
	return fmt.Errorf("%s update plan keeps %v: the storage partition is the promise an update exists to keep, and a file that cannot name it is not one a reader may flash", FlashJSONName, update.Keep)
}

// checkPlanGeometry re-derives the two facts the generator asserts: no two writes reach
// over each other once each is padded to the 4-byte boundary the flasher enforces, and
// none runs past the flash the file itself declares. The declared size is a constraint
// on every offset precisely so an impossible plan is a refusal that quotes both numbers
// instead of a silent clamp.
func checkPlanGeometry(plan FlashPlanJSON, which string, declared int64, sizeWord string) error {
	parts := make([]PartJSON, len(plan.Images))
	copy(parts, plan.Images)
	sort.Slice(parts, func(i, j int) bool { return parts[i].Offset < parts[j].Offset })
	for i, p := range parts {
		if end := p.Offset + int64(pad4Len(int(p.Size))); end > declared {
			return fmt.Errorf("%s %s %s at offset %d ends at %d once padded to 4 bytes, past the flash the file declares (%s = %d bytes)",
				FlashJSONName, which, p.File, p.Offset, end, sizeWord, declared)
		}
		if i+1 < len(parts) {
			next := parts[i+1]
			if end := p.Offset + int64(pad4Len(int(p.Size))); end > next.Offset {
				return fmt.Errorf("%s %s plans overlap: %s at %d ends at %d once padded to 4 bytes, past the start of %s at %d",
					FlashJSONName, which, p.File, p.Offset, end, next.File, next.Offset)
			}
		}
	}
	return nil
}

// duplicateFieldName walks the raw text and reports the first field name a single JSON
// object carries twice, or "". Go's decoder lets the last duplicate win, which is a
// silent edit of a promise: a file that says format twice says something, and the only
// honest reader response is to name the key.
func duplicateFieldName(raw []byte) string {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	type frame struct {
		isArray bool
		seen    map[string]bool
		wantKey bool
	}
	var stack []*frame
	key := func(f *frame, name string) string {
		if f.seen[name] {
			return name
		}
		f.seen[name] = true
		return ""
	}
	for {
		tok, err := dec.Token()
		if err == io.EOF {
			return ""
		}
		if err != nil {
			return "" // the parse refusal already happened upstream and says more
		}
		switch v := tok.(type) {
		case json.Delim:
			switch v {
			case '{':
				stack = append(stack, &frame{seen: map[string]bool{}, wantKey: true})
			case '[':
				stack = append(stack, &frame{isArray: true})
			case '}', ']':
				stack = stack[:len(stack)-1]
				if len(stack) > 0 && !stack[len(stack)-1].isArray {
					stack[len(stack)-1].wantKey = false // a closed object was a complete value
				}
			}
		case string:
			if len(stack) == 0 {
				continue
			}
			f := stack[len(stack)-1]
			if f.isArray {
				continue // array element, not a key
			}
			if f.wantKey {
				if d := key(f, v); d != "" {
					return d
				}
				f.wantKey = false
			} else {
				f.wantKey = true // a string value completes its field
			}
		default: // numbers, bools, null: a complete value in an object means a key is next
			if len(stack) > 0 && !stack[len(stack)-1].isArray {
				stack[len(stack)-1].wantKey = true
			}
		}
	}
}

// knownFlashMode is the vocabulary esptool and esprom.flashModeCode share, restated here
// rather than reached into the other package: the reader must refuse a mode it cannot
// turn into a code word the same way the flasher would, and the list belongs to this
// format as written down, not to a Go map another file may later reorder.
func knownFlashMode(m string) bool {
	switch m {
	case "qout", "dio", "dout", "qio":
		return true
	}
	return false
}

// declaredFlashBytes turns the file's own size word into the bound every offset is
// checked against, mirroring esprom.parseFlashSize: keep and detect mean the 16 MB a
// gorb-os board carries, and anything that is not a whole number of megabytes is not a
// size a plan can be checked against at all.
func declaredFlashBytes(s string) (int64, bool) {
	t := strings.ToUpper(strings.TrimSpace(s))
	if t == "" || t == "KEEP" || t == "DETECT" {
		return 16 << 20, true
	}
	if !strings.HasSuffix(t, "MB") {
		return 0, false
	}
	mb, err := strconv.Atoi(strings.TrimSuffix(t, "MB"))
	if err != nil || mb <= 0 {
		return 0, false
	}
	return int64(mb) << 20, true
}
