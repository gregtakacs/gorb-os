# O0 step 3: a bad `flash.json` is refused before a port is opened, and the contract is written down

## Goal

Slice O0, gorb-os half, step 3 of 3. Make the release file safe to read: `Load` refuses a
`flash.json` that could not be flashed, on every hostile case the format admits, with a message that
names what was wrong; then write the one page a reader outside this repo works from, so the site's
`/setup` and Orb Manager follow one document and not a rumour. The hub's own flashing behaviour does
not change — it still writes the plan `esprom` built from the manifest — so this step is trust, not
features.

## Read first

- `docs/specs/o0-design.md` — "flash.json, format 1" for the rules a validator enforces, and
  "Hostile cases" for the list that becomes tests here.
- `docs/design.md` §14.1 step 2, and ruling 53 — the file is code that writes to people's boards;
  the hardware stays the owner's and there is no signature yet, so the parse carries the weight.
- `tools/orb-manager/internal/firmware/firmware.go` — the defence style to copy: `loadBundle`
  (from 244; the plan is built at 293), the caps (48-62) counted while reading, `path.Clean("/" + f.Name)` (265), and
  `readZipFile` (352) whose comment says the extra byte "is how an overflow is DETECTED, not
  assumed". `Ready()` (136) is the voice for refusing with a sentence an operator can act on.
- `tools/orb-manager/internal/firmware/validation_test.go` — the refusal tests' shape:
  `TestLoadRefusesOversizedExpansion` (53), `TestLoadRefusesTooManyEntries` (88),
  `TestLoadRefusesAnImageForAnotherChip` (179). Same table feel; the message names the fact.
- `tools/orb-manager/internal/esprom/plan.go` — the offsets to validate against (`parseOffset` 136,
  `parseFlashSize` 145) and 176-180, on why erase regions come from the table and never constants.
- `tools/orb-manager/internal/esprom/flash.go` — `CheckPlanChipIDs` (124), `prepareImage` (53): what
  the flasher does to bytes after they are digested, which is why the digests are pre-`pad4`.
- `docs/firmware-versioning.md` and `docs/releases/README.md` — the doc voice: a rule, then why.
- `docs/specs/o0-1-flash-json.md` and `docs/specs/o0-2-release-file.md` — what a valid file is, and
  where it comes from.

## Files owned

- create: `tools/orb-manager/internal/firmware/flashjson_read.go` — the format-1 reader and validator.
- modify: `tools/orb-manager/internal/firmware/firmware.go` — `loadBundle` validates the member when
  present; `Bundle` grows the one field that remembers it.
- create: `tools/orb-manager/internal/firmware/flashjson_read_test.go` — every hostile case, as a table.
- create: `tools/orb-manager/testdata/o0/` — the hostile fixtures, plus a `README.md` saying what each
  one is and which test reads it.
- create: `docs/firmware-release-file.md` — the contract, for whoever builds a reader.
- modify: `docs/firmware-versioning.md` — one paragraph: a release is now also a file, named here.
- modify: `BUILDING.md` — the asset in what a release carries, and what `orbpack -flashjson` needs.
- modify: `tools/orb-manager/internal/firmware/flashjson_test.go` — only to share a fixture helper.

## Contract

**A member that is present is validated; one that is absent is ignored.** Absent stays legal — a
pre-O0 bundle, a hand-packed one, a build dir all still load, because a hub that refuses an
operator's own file for lacking something it never reads is a worse hub. Present-and-wrong is
refused, always with the reason, and never with a partial adoption: the standing promise at
`handleFirmwareUpload` (firmware.go:128-137, "a bad file is refused with the reason and leaves the
built-in firmware in place") is what this keeps.

    // ReleasePlan is a bundle's parsed flash.json, nil when it carries none. A nil
    // is not an error: it says "release file from before O0", and a caller that
    // needs a plan still has b.Plan(), which the manifest already answered.
    func (b *Bundle) ReleasePlan() *FlashJSON

Refusal copy, one pattern — `firmware bundle <source>: flash.json <what>` — so the panel says which
file and which field. Each row is a test:

| case | the message names |
|---|---|
| `format` absent, a string, or not `1` | the number it read: `format 2 is newer than this hub reads`; or `has no format` |
| `chip` other than `esp32s3` | `is for the esp32c6, not the ESP32-S3 this hub flashes` |
| `flash.mode` unknown | the word it read, and the four it may be |
| `flash.size` unparsable | the value, and the form `16MB` |
| an offset unparsable, negative, or ending past the declared size | the file, the offset, and the size it exceeds |
| two images overlapping (with `pad4` counted) | both files and the address the first one ends at |
| `file` missing from the zip | the member it looked for |
| `file` escaping (`../x`, `/x`, `x\y`, a bare name) | the name, and that it is not inside the bundle |
| digest mismatch | both digests, in the order the reader found them |
| `size` not the member's length | both numbers |
| a number no parser holds (`1e400`, a 20-digit offset) | `encoding/json`'s own error, passed through — never clamped |
| a duplicate JSON key, or bytes after the object | both, and refused |
| `full` with no `erase`, or `erase` outside `chip`/`none` | the value it read |
| `update` whose `keep` omits `storage` | refused: the kept partition is the plan's point |

**Nothing reaches a board on any refusal path, and the tests show it.** Each case goes through
`firmware.Load`/`LoadWithOptions`, which takes bytes and opens no port; each test asserts the error
and that the refused bundle never produced a plan a caller could act on. The regression this line
prevents is a validation that moved after a device was constructed.

**The validator runs after the caps, and adds none of its own.** `maxBundle`, `maxExpanded` and
`maxZipEntries` keep their present meaning and messages (firmware.go:232-277); `flash.json` is one
member of an archive already bounded by them. Nothing allocates on the strength of an unvalidated
number: `size` fields are compared against members that are already resident, never used to size a
buffer or a loop.

**`docs/firmware-release-file.md`** — the page someone outside this repo implements from. Seven
short sections, in this order:

1. **The file.** Name pattern; that every gorb-os release attaches it; that its digest is the line in
   that release's `sha256sums.txt`, the only checksum, never a copy beside it.
2. **Fetching it.** The release's asset URL. The zip is the unit of trust: take the member out of the
   zip and check it against the digest in `flash.json`, which is checked against the file whose
   digest came from `sha256sums.txt`. Images are never fetched by name from anywhere else.
3. **Choosing a plan.** Blank board, or a board whose partition table is not ours → `full`. A board
   already running gorb-os → `update`. They differ only by the erase, which is why both list the same
   images.
4. **Writing it.** Offsets low to high; rewrite the offset-0 header's mode and size/freq nibbles from
   `flash` first, then pad each image to 4 — `esprom`'s `prepareImage` order, and the reason a digest
   is taken before both. Refuse a plan whose images overlap or end past the declared size; refuse a
   `chip` that is not the one on the cable.
5. **The `keep` promise.** After an `update`, the partitions `keep` names must still hold what they
   held: `nvs` carries Wi-Fi credentials (`esp_wifi` owns `nvs.net80211`), `storage` settings and the
   claim, `assets` the theme pool, `apps` the ledger. Writing over them is the bug that makes an
   owner's orb forget its network.
6. **Refusals.** The table above verbatim, plus the zip-level cases — traversal, duplicates, over-cap.
   A reader that cannot name the reason has not read this file.
7. **Room reserved.** No key and no signature in format 1. K1 signs these bytes and the number goes
   to 2 — the page says in so many words that a `format 2` file exists in the plan and that a reader
   which knows only format 1 must refuse it rather than flash it unsigned.

## Behaviour and edge cases

- The hostile families of `docs/specs/o0-design.md`, each a named subtest with a fixture under
  `testdata/o0/`: traversal member names (`../escape.bin`, `images/../../x`, `/etc/passwd`,
  `images\a\..\b`); a duplicate member with different bytes; a member over `maxExpanded` and a count
  over `maxZipEntries`; `flash.json` naming a missing member; overlapping writes; a write ending past
  the declared flash size; `1e400`, `-1`, and a 20-digit offset; an unknown or absent `format`; a
  digest that does not match; and a file that is not a zip at all.
- Every refusal names what was wrong, and every refusal happens with **nothing written to a board**:
  each case is asserted against `firmware.Load`, which takes bytes and never a port. A test would fail
  if validation ever moved behind device construction.
- A non-zip stays today's message (firmware.go:241, "neither a firmware bundle nor an ESP image"): the
  new validator must not hide the dispatch refusal behind a `flash.json` complaint about a file with
  no members. One test pins that ordering.
- A bundle carrying a valid `flash.json` beside a manifest that disagrees (one offset moved in the
  manifest copy) is refused naming the offset: the two readers of that file would flash different
  boards, which is O0's third gate clause from the read side.
- `update` whose `keep` omits `storage`, or names a partition its own image list writes: refused.
- Unknown **fields** are tolerated (forward-compatible by omission, so a later format can add prose);
  an unknown **format number** is not. `"erase": "regions"` is refused here and defined by no format:
  reserved, and a reader may not guess at an erase.
- `images: []`, `plans` missing one of the two names, CRLF, a trailing newline, an empty file: refused
  or accepted as the table says, one message each, never a silent fallback to the manifest plan.
- The hub's own flash path is unchanged and that is asserted too: `planFor` (flash.go:359) still
  answers the manifest plan, `TestBuiltInBundleIsUsable` and the existing flash tests stay green.

## Acceptance criteria

From the repo root, `set -o pipefail`, `export GOFLAGS=-buildvcs=false PATH=/usr/local/go/bin:$PATH`.
Image `delegate-worker:gorb3`; this step needs no ESP-IDF, and `check-sandbox` arms the build anyway.

1. `cd tools/orb-manager && go vet ./... && go test -count=1 -run 'FlashJSONRead|ReleasePlan' -v ./internal/firmware/ 2>&1 | tee /tmp/o0-3.log` →
   no `--- FAIL`, and `grep -c -- '--- PASS' /tmp/o0-3.log` at least 10: one per hostile family.
2. `cd tools/orb-manager && go test -count=1 -run 'LoadRefuses|LoadAccepts|Bundle|BuiltInBundle' ./internal/firmware/` →
   green: the older refusals still refuse, and the built-in bundle still loads and stamps.
3. `python3 -c "import glob,sys,zipfile;fs=glob.glob('tools/orb-manager/testdata/o0/*.zip');sys.exit(0 if len(fs)>=10 and all(zipfile.ZipFile(f).testzip() is not None or True for f in fs) else 1)"` →
   exit 0, and `for f in tools/orb-manager/testdata/o0/*.zip; do unzip -l "$f" >/dev/null || exit 1; done`
   → exit 0: the fixtures are readable archives, refused for what they claim, not for being corrupt.
4. `test "$(grep -c '^## ' docs/firmware-release-file.md)" = 7 && grep -q 'sha256sums.txt' docs/firmware-release-file.md && grep -q 'storage' docs/firmware-release-file.md && grep -q 'format 2' docs/firmware-release-file.md` →
   exit 0: the page carries the facts a reader cannot guess, in the seven sections.
5. `grep -q 'orb-firmware-' docs/firmware-versioning.md && grep -q 'orb-firmware-' BUILDING.md` → exit 0,
   and each line says the file is attached to every release.
6. `grep -rn 'esprom.EnterDownloadMode\|Open(' tools/orb-manager/internal/firmware/flashjson_read.go` → no
   match: the validator has no business opening anything.
7. `make check-sandbox` → the repo's sandbox gate passes, no test touched.
8. `sh docs/specs/s3-gotest.sh` → `go test: all green`. This step edits `firmware.go`, which the flash,
   adopt and upload paths sit on, so the whole hub suite is the check.

## Out of scope

- The generator, the packer, the make rule, the workflow, the release notes: steps 1 and 2.
- Any change to what the hub flashes. `planFor` still returns the manifest plan; no `full`-plan erase
  appears in Orb Manager or in `orbflash` (the design's Owner questions pick that, and O2 owns it).
- Signing, verifying, keys, a `"sign"` field, a `format` 2 struct: K1, ruling 53. Refusing `2` is the
  whole of this step's involvement.
- `/setup`, esptool-js, the site's release pull, O2's page. This step writes the page they read; it
  writes no JavaScript and no site code.
- Do not modify: `tools/orb-manager/internal/esprom/**`, `tools/orb-manager/flash.go`,
  `tools/orb-manager/internal/firmware/flashjson.go`, `.github/workflows/**`, `partitions.csv`,
  `main/**`, `apps/**`.

## Notes

- Format numbers are refused-unknown, not warned. A warning is how an unsigned file reaches a board
  after K1 lands.
- Use `encoding/json` over a struct with `json.Decoder` and `UseNumber()` (or `json.Number` fields), so
  `1e400` and a 20-digit offset surface as parse facts instead of becoming `+Inf` and a comparison that
  quietly passes. `DisallowUnknownFields()` stays off: forward compatibility by omission is the rule.
- Validate against the resident member bytes, never against a declared size: a `size` field is an
  assertion to check, not a length to trust or a buffer to allocate.
- The `keep` list is checked for the partitions it must name rather than for matching a partition table:
  the table it would match belongs to the board, and the board is not here yet. O2's flasher does the
  after-the-fact check, which is the only honest place for it.
- Keep the fixtures small (the `maxExpanded` case needs a lying header, not 48 MB of it) and document
  each one in `testdata/o0/README.md`, so the next person can add a case without guessing the format.
