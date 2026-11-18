# O0 — The firmware as its own release file

Design only. This file says **what** each step builds and **why the slice is cut here**; the
step specs under `docs/specs/o0-*.md` are the contract an implementer works from, and
`docs/specs/o0-chain.json` is the plan. No product code in this slice.

## The ruling, in one paragraph

`docs/design.md` §12's O0 row (line 1487): gorb-os ships "the firmware as its own release file
(`orb-firmware-<v>.zip` holding the images and a `flash.json` generated from Orb Manager's flash
plan, listed in `sha256sums.txt`)", and its gate is "a release carries the zip; its checksum
verifies; Orb Manager's flash plan and `flash.json` name the same offsets and files". §14.1
step 2 is the consumer: `/setup` flashes "the newest live gorb-os release's
`orb-firmware-<v>.zip` (O0), its checksum checked against the release's `sha256sums.txt`. They
are never from anywhere else", gives a board running Zion's firmware a **full erase and flash**
"because its partition table differs from ours", gives a running gorb-os "the same images Orb
Manager writes" while it **keeps the `storage` partition (Wi-Fi, settings, the claim)**, and
gives the reason in one line: "**One flash plan:** `flash.json` is generated from Orb Manager's
flash plan (`internal/esprom/plan.go`), so the two flashers can't drift apart." Ruling 53 keeps
the hardware the owner's — no secure boot, no eFuse, and signatures decide only what an orb
accepts over the air — so this file carries **no key** in O0: K1 signs it. Ruling 46 keeps Orb
Manager the offline path, which "loses nothing", so O0 **adds** an artifact and removes none.
R1's pull (rulings 45 and 48) and `/setup` itself are O0's site half and O2, not this slice.

## What exists today, file by file

- **The packer.** `firmware.WriteBundle` (`internal/firmware/firmware.go:646`) turns
  `flasher_args.json` plus the images it names into the bundle: sorted names, the manifest at
  the top level (`ManifestName`, firmware.go:41), every image under `images/` (`ImageDir`,
  firmware.go:46; `bundleKey`, firmware.go:337 keeps the manifest's subdirectory, so
  `bootloader/bootloader.bin` lands as `images/bootloader/bootloader.bin`). `zip.Writer.Create`
  stamps every member with Go's fixed 1980 time — the committed zip really carries
  `(1980,0,0 00:00:00)` — so the bytes are already a function of the inputs, which is the
  property `packaging/orb-web.sh` claims for the tar.gz ("two runs on the same tree give the
  same bytes, so a sha256 in a release's sha256sums.txt names the file and not the minute it was
  packed").
- **The command.** `cmd/orbpack` runs the packer over an ESP-IDF build dir and refuses an
  unstamped build without `-force`. `make -C tools/orb-manager firmware` (that Makefile's line
  49) calls it into `internal/firmware/bundle/orb-firmware.zip`.
- **The only home it has.** That path is `//go:embed`ed (firmware.go:702) and read by
  `BuiltIn()` (firmware.go:859). It is **committed and never published**: §1 of the design lists
  today's release assets (the hub's three, `orb-sdk-<os>.tar.gz`, `orb-web-<v>.tar.gz`) and says
  of the firmware "not among them".
- **The publishing job.** `.github/workflows/release.yml`: the `build` job stamps the bundle
  (line 65, `ORB_RELEASE_VERSION=… go test -run 'BuiltInBundleIsReleasable$'`), and builds and
  uploads each asset as its own `dist-*` artifact (lines 76-103); `publish` (from line 271; the
  merge, the checksums and the draft at 288-316)
  merges `pattern: dist-*` into `dist/`, runs `cd dist && sha256sum -- * > sha256sums.txt`, and
  `gh release create "$VERSION" dist/*`. Anything that lands in `bin/dist` inside a `dist-*`
  artifact therefore rides into the release **and** into the checksums with no other edit —
  which is what makes this cheap. The download table in `tools/release_notes.sh:83-92` is
  hand-written prose and does need a row.
- **The reader, and its defences.** `LoadWithOptions` (firmware.go:228) is one function that a
  browser upload, the built-in bytes and an adopted file all pass through: the `PK\003\004`
  dispatch (firmware.go:235), `maxBundle` 32 MB, then `loadBundle` (firmware.go:244) with
  `maxZipEntries` 32 and `maxExpanded` 48 MB counted *while reading*, and
  `path.Clean("/" + f.Name)` (firmware.go:265) so a member named `../../x` collapses to `x`
  inside the bundle instead of escaping it. `esprom.PlanFromManifest` (plan.go:36) then builds
  the plan from the manifest bytes alone, offsets sorted low to high, which is why "a plan cannot
  mix one build's offsets with another build's bytes". At write time come `CheckPlanChipIDs`
  (flash.go:124), `patchBootloaderFlashParams` (flash.go:165) and `pad4` (flash.go:150).
- **Erase is already a separate act.** The manifest never lists `nvs`, `storage` or `assets` —
  that is partitions.csv's RETENTION INVARIANT comment — so a reflash keeps Wi-Fi, settings and
  the claim by construction. `Options.Wipe` (flash.go:234) is the deliberate opposite: an erase
  the operator asked for, aimed at regions read out of the partition table being flashed
  (`NvsRegions`, plan.go:181; `ThemePoolRegions`, plan.go:215), never at constants. O0 reuses
  that split instead of inventing a third idea: what separates the two plans is whether the chip
  is erased first.

## The shape: one artifact, two plans

**`orb-firmware-<v>.zip`** is the bundle format plus one member. Same reader, same caps, same
member paths: an Orb Manager built before this slice loads the new file unchanged, because a
reader that never looks up `flash.json` is unaffected by its existing, and the new member is
validated by the same function a flash goes through. `<v>` is the OS version exactly as
`version.txt` writes it, `v` and all: the tag `v1.8.4` publishes `orb-firmware-v1.8.4.zip`, the
same shape as `orb-sdk-v1.2.6.tar.gz` (apps/README.md:140) and `orb-web-$ver.tar.gz`
(orb-web.sh:29), so the site's one asset-pattern rule covers all three. A hub-only rebuild tag
(`v1.8.4-2`) keeps the same firmware asset name, because its firmware bytes did not change.
Members, in the packer's sorted order:

| member | written at |
|---|---|
| `flash.json` | — (the plan, generated; see below) |
| `flasher_args.json` | — (idf.py's manifest, verbatim, as today) |
| `images/bootloader/bootloader.bin` | `0x0` |
| `images/partition_table/partition-table.bin` | `0x8000` |
| `images/ota_data_initial.bin` | `0x11000` |
| `images/gorb-os.bin` | `0x20000` |

## flash.json, format 1

The bundle already *is* the flash description. `flash.json` is a projection of the plan
`PlanFromManifest` builds out of it, plus the one fact a manifest cannot say (erase, or don't)
and the digests a fetcher needs before it trusts a member. It is a superset of what the bundle
says, never a parallel format, and every field is checkable against the bundle beside it:

```json
{
  "format": 1,
  "version": "v1.8.4",
  "chip": "esp32s3",
  "flash": { "mode": "dio", "size": "16MB", "freq": "80m" },
  "plans": {
    "full": {
      "erase": "chip",
      "images": [
        { "file": "images/bootloader/bootloader.bin",           "offset": "0x0",     "size": 22000,   "sha256": "<64 hex>" },
        { "file": "images/partition_table/partition-table.bin", "offset": "0x8000",  "size": 3072,    "sha256": "<64 hex>" },
        { "file": "images/ota_data_initial.bin",                "offset": "0x11000", "size": 8192,    "sha256": "<64 hex>" },
        { "file": "images/gorb-os.bin",                         "offset": "0x20000", "size": 2512224, "sha256": "<64 hex>" }
      ]
    },
    "update": {
      "erase": "none",
      "keep": ["nvs", "otadata", "phy_init", "storage", "assets", "apps"],
      "images": [ …the same four entries, same order… ]
    }
  }
}
```

- `"format"` is an integer, `1` in O0. A reader refuses a format it does not know, naming the
  number it read. That rule is what leaves room for K1 instead of guessing at it: the site's
  signing table (`docs/design.md:1819`, §14.8) has the release key sign firmware images and
  release manifests, and once every image's digest lives inside `flash.json`, signing that file
  signs the chain — so K1 signs these canonical bytes and the number becomes 2, and a reader that
  knows only 1 refuses a signed file rather than flashing it unsigned. Whether the signature is a
  member or a sibling, raw or a wrapper, stays K1's choice, which is why the reserved field has no
  name. No key and no signature field exist in format 1.
- `"version"` is the OS version the zip is named after, so a reader that unpacked the wrong file
  says so in its own words. `"chip"` is the only chip this file may be written into: checked
  against the ROM's `flash_id`, and in Orb Manager against each image header's chip ID
  (`CheckPlanChipIDs`, flash.go:124, chip ID 9). `"flash"` is `flash_settings` verbatim; `esprom`
  knows the four modes (`flashModeCode`, plan.go:132) and `NNMB` sizes (`parseFlashSize`,
  plan.go:145), and a reader that wants numbers turns `"16MB"` into 16777216.
- `images[].file` is a **zip member path**: forward slashes, relative, always under `images/`.
  Never a URL and never a filesystem path — a fetcher pulls the zip and takes the member out of
  it, so there is no second place an image could come from. It equals `bundleKey(rel)` for the
  manifest path at that offset, which is exactly what the pinning test asserts.
- `images[].offset` is hex text in the form `esptool write_flash` takes (`"0x0"`, not `0`), so a
  JSON parser cannot quietly turn the bootloader's offset into a falsy number. `size` is the
  member's uncompressed length. `sha256` is lowercase hex over the bytes **as they sit in the
  zip**, before `pad4` and before the offset-0 header rewrite: those two belong to the flasher, at
  flash time, in the order Orb Manager already applies them (`prepareImage`, flash.go:41 —
  rewrite, then pad). A reader that digests a member and gets a different value holds a corrupt
  file, full stop.
- Two plans, because §14.1 has to choose between two boards. **`full`** is a board that may hold
  a different partition table — blank, or Zion's: `"erase": "chip"` first, then all four writes.
  **`update`** is a board already running gorb-os: `"erase": "none"`, the same four writes, and
  `"keep"` naming the partitions that must still hold their contents afterwards — the RETENTION
  INVARIANT said out loud, and the promise the site's flasher must not break. `keep` is an
  assertion to verify, not a list of writes. Both plans list the same images in the same order;
  the difference is the erase, which is the whole design of this file.
- `"erase"` in format 1 is `"chip"` or `"none"`. `"regions"` is reserved for a later format that
  erases named regions (`EraseTarget` already carries that shape); a format-1 reader that meets it
  must refuse rather than flash without the erase it was promised.

## Generated, from one plan, in one place

`orbpack` gains a `-flashjson` switch, and
`make -C tools/orb-manager firmware` passes it, so the file that describes a build is written by
the same invocation that packs it. The generator lives in `internal/firmware` — not in the `main`
package, or the pinning test could not reach it — as
`FlashJSON(plan esprom.FlashPlan, files map[string][]byte, version, chip string) ([]byte, error)`,
and its only input is the `esprom.FlashPlan` the packer already built through
`esprom.PlanFromManifest` — the very function `Load` reaches for (firmware.go:293). It adds no
facts, so it cannot disagree: same parse, same ascending-offset sort (plan.go:52-66), same
`baseName` names, same flash settings. The `update` plan is that same plan with `erase: "none"`
and the `keep` list, because §14.1 asks for "the same images Orb Manager writes".

Three things make "never hand-written" more than a comment:

1. **The pinning test**, `TestFlashJSONMatchesBundle` in `internal/firmware`: unpack a bundle,
   rebuild the plan from its manifest with `PlanFromManifest`, and require `flash.json` to name
   the same offsets, the same member paths, the same sizes and the same digests — and refuse when
   a doctored copy moves one offset, changes one digest or renames one file. That is O0's third
   gate clause as a test.
2. **`Load` refuses a bad one.** A bundle that carries `flash.json` must carry a *valid* one:
   `format` known, offsets that parse and lie inside the declared flash size, images that do not
   overlap (each write plus `pad4` reaching no further than the next offset), every named member
   present with a matching digest, paths still under `images/`. Absent stays legal — a bundle from
   before O0, or a bare build dir, still loads, because a hub that refuses an operator's own file
   for lacking something the hub never reads is a worse hub. Present-and-wrong is refused, so the
   file the site reads cannot be quietly corrupt in someone's Downloads folder.
3. **The bytes are reproducible.** `flash.json` is marshalled from a struct with a fixed field
   order (never a `map[string]any`), `SetEscapeHTML(false)`, one trailing newline; the packer keeps
   its sorted member list, `zip.Writer.Create`'s fixed 1980 date and one compression choice.
   `TestFirmwareBundleBytesAreReproducible` packs one fixture directory twice and requires the same
   sha256 — no `idf.py` needed, so CI runs it like every other hub test. The generator reads only
   the manifest and the images: no clock, no build path, no Go map iteration order. That is the
   same list of prohibitions `packaging/orb-web.sh` writes down for the tar.gz.

## Make + release.yml wiring

- `tools/orb-manager/Makefile`'s `firmware` target (line 49) packs both names in one pass, so the
  published file and the embedded file are the same bytes: `internal/firmware/bundle/orb-firmware.zip`
  (name unchanged, so `//go:embed` and every existing test still compiles) and
  `bin/firmware/orb-firmware-<version>.zip`, where `<version>` is `version.txt` verbatim — `v1.8.4`,
  the `v` kept, as in the SDK and web files. The
  variable `BUILD_DIR ?= $(REPO)/build` (Makefile:23) is how a scratch build dir is already aimed at
  the packer, so nothing new is needed to point at one. A sibling `firmware-release` target runs the
  new `packaging/orb-firmware.sh`, which is what the workflow calls: a release asset a person cannot
  rebuild with one command on a laptop is not a release asset (BUILDING.md's and
  `docs/releases/README.md`'s standing assumption), and the script is the only sane home for a
  double-pack determinism check.
- `.github/workflows/release.yml` gains a `firmware` job — not a step inside `build`, because the
  firmware needs ESP-IDF and `ubuntu-latest` does not carry it; the job runs
  `container: espressif/idf:v5.5.6`, the shape `.github/workflows/ci.yml:77-90` already uses for the
  same build. It sources `$IDF_PATH/export.sh`, runs `idf.py build`, calls
  `packaging/orb-firmware.sh <version> bin/dist`, and uploads `dist-firmware` — which is all that
  publishing takes, because `publish` already merges `pattern: dist-*` and its
  `cd dist && sha256sum -- *` line (release.yml:295) already covers whatever lands in `dist`. So the
  checksum is not computed twice, and the only new logic is an assertion.
- `publish` gains `needs: [build, firmware, windows, macos]` and one step before the draft: fail
  unless `dist/orb-firmware-<version>.zip` exists **and** `sha256sum -c sha256sums.txt` reports it
  `OK`. Both halves of the gate's first clause, and machine-checkable: grepping the name out of the
  checksums file would only prove someone typed it.
- `tools/release_notes.sh` gains a download-table row and one sentence, in the voice the `orb-sdk`
  and `orb-web` rows already use (lines 89-92): what the file is, and that its checksum is the one
  in the release's `sha256sums.txt`.

## What the readers do with it

Orb Manager's behaviour does not change: `planFor` still returns the full manifest
(flash.go:359-371, "the hub always writes the full manifest"), `BuiltIn()` still reads the
embedded bundle, and `/api/firmware` with `probe=1` still answers before it adopts
(firmware.go:128-137, the probe check at 181). What O0 adds is that the embedded bundle is no longer the firmware's only
published form. The site's O0 half needs exactly three facts, which is why they are the three the
format pins down — the asset name pattern, where its checksum lives, and this schema. They go in
one page, `docs/firmware-release-file.md`, written for whoever implements that half;
`docs/firmware-versioning.md` and `BUILDING.md` gain the cross-reference.

## The gate, run per step

Every step's verify sets `set -o pipefail`, exports the toolchain the way `docs/specs/s3-gotest.sh`
does (`GOFLAGS=-buildvcs=false PATH=/usr/local/go/bin:$PATH`), runs **the full gate** —
`make check-sandbox` (BUILDING.md:53) and `sh docs/specs/s3-gotest.sh`, the hub's whole suite with
vet, not only the step's own files — and then its own tests by name, so a passing verify is proof
nothing else broke. Steps 1, 2 and 3 each parse a zip or `flash.json`, so each runs `"hard": true`
(SKILL.md's Phase-2 rule: boundary-guarding steps, not merely hard ones). All three run in the
gorb worker image — Go 1.27, ESP-IDF v5.5.6, clang 21, per `tools/delegate/worker.Dockerfile` and
BUILDING.md:53-56. The chain format carries no per-step image key (no `docs/specs/*-chain.json`
uses one; SKILL.md:137 exports it for the run), so launch the chain as
`DELEGATE_IMAGE=delegate-worker:gorb3 delegate chain docs/specs/o0-chain.json`. Step 2 is the only
one that needs the ESP-IDF half of that image, because it is the only one that builds.

## Hostile cases, in every step that parses one of these

Required as acceptance items wherever a step reads a zip or `flash.json`. Each is refused with a
message naming what was wrong, and **nothing is ever written to a board**: every refusal happens
before a port is opened, which the tests show by never constructing a device at all.

- a member named `../escape.bin`, `images/../../x`, `/etc/passwd`, or `images\a\..\b` — today's
  `path.Clean` (firmware.go:265) collapses it inside the bundle; the test says so out loud rather
  than trusting it;
- the same member twice, once with different bytes — a duplicate that could lose an image;
- a member over the caps, a count over `maxZipEntries`, an expansion over `maxExpanded`
  (firmware.go:48-62) — refused as today, with today's messages;
- `flash.json` naming a file that is not in the zip;
- `flash.json` with two writes that overlap, or one that ends past the flash size the file itself
  declares (the app at `0xFF0000` in a 16 MB part);
- `flash.json` carrying a non-finite or huge number (`1e400`, `-1`, a 20-digit offset) — refused by
  the parse, before any allocation, and never clamped;
- `flash.json` whose digest does not match the member beside it;
- `flash.json` with `"format": 2`, or with `format` absent, or with it a string;
- a file that is not a zip at all (0xE9 first, random bytes, empty) — where today's dispatch
  messages (firmware.go:241) and the new ones must not start a fight over it.

## What O0 does not do

Signing, keys and any timestamp authority (K1, ruling 53). The site's release pull and its page
(O0's site half, ruling 48). `/setup` itself: esptool-js, Wi-Fi, claiming (O2). Flashing a real
board — the sandbox has no serial and no device. A new firmware build: O0 moves where a build's
bytes get published and changes no C. Renaming the embedded bundle. Touching `orb-web.sh`,
`orbsdk.py dist` or the hub's archives.

## Steps, and why the cut falls here

1. **`o0-1-flash-json`** — the format, the generator, `WriteBundleRelease`'s extra member, and the
   two tests that make disagreement impossible (`TestFlashJSONMatchesBundle`, reproducibility). The
   artifact does not exist until this lands, so everything else hangs off it.
2. **`o0-2-release-file`** — the packaging script, the make rule, the workflow job and the
   publish-side assertion: a release carries the zip and its checksum verifies. The gate's first two
   clauses, and the only step that needs ESP-IDF.
3. **`o0-3-reader-contract`** — the refusal tests for every hostile case above, the hub loading a
   release file and reporting the same plan the file says, and the one page the site half reads.
   Cut last and apart because it is the step an outside reader depends on and nobody depends on
   being first.

## Owner questions

- **Does `full`'s `erase: "chip"` need a caller in gorb-os now?** *Picked: no.* The hub's own
  forget path already erases through `EraseFlash`/`EraseFlashVerified` (wipe.go), and §14.1 wants
  the erase on the site's door, so O0 describes it and O2 uses it. `orbflash -mode full` keeps its
  present meaning; giving it an erase would change a bench tool nobody asked to change. If the
  owner would rather the hub honour `full` too, that is one flag in step 3, not a format change.
- **Is the asset named after the tag or after `version.txt`, and with or without the `v`?** *Picked:
  `version.txt`, `v` kept — `orb-firmware-v1.8.4.zip`.* Two facts decide it. A hub-only rebuild tag
  (`v1.8.4-2`) ships identical firmware, so a name read from `git describe` would advertise a
  firmware that is not new; and this repo's other asset names already carry the letter —
  `orb-sdk-v1.2.6.tar.gz` (apps/README.md:140) and `orb-web-$ver.tar.gz` from the tag
  (orb-web.sh:29) — and §14.1 writes the design's own placeholder as `orb-firmware-<v>.zip` where
  `<v>` is the tag. Stripping the `v` would be a third shape to teach the site's asset pattern for no
  gain, since the version is read from `version.txt` either way. `ReleaseName` accepts both spellings
  and always emits the `v` form, so a caller cannot get it wrong twice.
- **Attach `flash.json` loose to the release as well?** *Picked: no — the zip and one
  `sha256sums.txt` line.* One checksummed artifact rather than two that can be fetched in the wrong
  combination; a reader that wants the plan has the zip.
- **Two named plans, or one plan plus an `erase` flag the caller sets?** *Picked: two plans.* A
  browser gets a name for the choice it already made from what it found on the cable, and the pair
  is one file to pin rather than a field whose meaning changes with who reads it.
