# O0 step 1: `flash.json` — the release's flash plan, generated beside the images

## Goal

Slice O0 of the orb-os-net design (§12's O0 row, `docs/design.md:1487`; §14.1 step 2), gorb-os
half, step 1 of 3. Make the release packer write `flash.json` — a projection of the
`esprom.FlashPlan` that `PlanFromManifest` already builds — into the bundle as a member, so a
release carries one flash description that Orb Manager and the site's `/setup` both read, and add
the two tests that make the two readers disagreeing impossible. No release wiring (step 2), and no
new reader refusals beyond what `Load` needs to stay honest (step 3).

## Read first

- `docs/specs/o0-design.md` — the format 1 schema, the field-by-field rules, and why `full` and
  `update` differ only by the erase. This spec's Contract is that schema; do not invent fields.
- `docs/design.md` §14.1 step 2 — "One flash plan: `flash.json` is generated from Orb Manager's
  flash plan (`internal/esprom/plan.go`), so the two flashers can't drift apart"; the full erase
  for a foreign board, keeping `storage` for a gorb-os one.
- `tools/orb-manager/internal/esprom/plan.go` — `PlanFromManifest` (line 36) is the plan's only
  source: its offset sort (52-66), `flashModeCode` (171), `parseFlashSize` (145), `baseName`. Use
  the `FlashPlan`; never re-parse the manifest.
- `tools/orb-manager/internal/firmware/firmware.go` — `WriteBundle` (646), `bundleKey` (337),
  `ManifestName`/`ImageDir` (41-46), the caps (48-62), `loadBundle` (244) whose
  `path.Clean("/" + f.Name)` (264) is the existing defence this step's tests pin out loud.
- `tools/orb-manager/cmd/orbpack/main.go` — the flag style and `pack(buildDir, outPath string,
  force bool) int`: main's body returns its exit code so a test drives the whole release step
  without a subprocess and without a toolchain. Copy that shape for the new flag.
- `tools/orb-manager/packaging/orb-web.sh` — the reproducibility argument, in the words the repo
  already commits to ("two runs on the same tree give the same bytes, so a sha256 in a release's
  sha256sums.txt names the file and not the minute it was packed").
- `tools/orb-manager/internal/firmware/firmware_test.go` — `testManifest`, `espImage`, `testFiles`,
  `TestBundleRoundTrip` (87), `TestBundleCarriesManifestVerbatim` (229), `TestWriteBundleFromBuildDir`
  (274): the fixtures and helpers to reuse, not reinvent.
- `tools/orb-manager/internal/esprom/flash.go` — `prepareImage` (53): rewrite, then `pad4`. The
  digests here are taken **before** both, and that comment says why.

## Files owned

- create: `tools/orb-manager/internal/firmware/flashjson.go` — the format-1 structs and the
  generator, in `internal/firmware` so the pinning test reaches it (a `main` package cannot).
- modify: `tools/orb-manager/internal/firmware/firmware.go` — `WriteBundleRelease`, the new
  exported entry point that packs manifest plus generated plan.
- create: `tools/orb-manager/internal/firmware/flashjson_test.go` — the generator's cases and
  `TestFlashJSONMatchesBundle`.
- create: `tools/orb-manager/internal/firmware/reproducible_test.go` — byte-for-byte determinism.
- modify: `tools/orb-manager/cmd/orbpack/main.go` — the `-flashjson` flag and the call in `pack`.
- modify: `tools/orb-manager/cmd/orbpack/main_test.go` — the flag's two directions.
- modify: `tools/orb-manager/Makefile` — the `firmware` target passes the flag and writes the
  versioned copy beside the committed one.
- modify: `tools/orb-manager/internal/firmware/bundle/orb-firmware.zip` — repacked through the make
  target so the committed bundle carries the member too; see Notes for when this is legal.

## Contract

**The member.** Name `flash.json`, top level, beside `flasher_args.json`. `FlashJSON` is derived
from the plan and the opened bytes inside `internal/firmware`, so `cmd/orbpack` stays flag
plumbing. `WriteBundleRelease` writes the members in this order — `flash.json`, then
`flasher_args.json`, then the images by sorted name — so a reader that stops early has still been
told the plan, and a reader that does not stop sees today's layout plus one entry at the front:

```go
// FlashJSON renders the format-1 release plan for a bundle's images: the plan
// esprom read off the manifest, plus the two erases a manifest cannot name.
func FlashJSON(plan esprom.FlashPlan, files map[string][]byte, version, chip string) ([]byte, error)

// WriteBundleRelease is WriteBundle plus the generated member, and is what the
// release step (orbpack) calls. The plan is the one PlanFromManifest built from
// these same manifest bytes, so the file and the bundle cannot describe
// different builds.
func WriteBundleRelease(manifest []byte, open esprom.OpenImage, version, chip string) ([]byte, error)
```

`WriteBundle` keeps its current signature and behaviour exactly — the embedded-bundle staleness
guard, `TestWriteBundleFromBuildDir` and `TestBuiltInBundleMatchesBuildDirWhenPresent` all call it.

**The document, format 1** — this shape, this field order, 2-space indent, one trailing newline,
`encoder.SetEscapeHTML(false)`:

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
        { "file": "images/bootloader/bootloader.bin", "offset": "0x0", "size": 22000, "sha256": "<64 lowercase hex>" }
      ]
    },
    "update": {
      "erase": "none",
      "keep": ["nvs", "otadata", "phy_init", "storage", "assets", "apps"],
      "images": [ …same entries, same order… ]
    }
  }
}
```

- Built from a struct with fixed field order. No `map[string]any` anywhere: relying on Go sorting
  map keys is how a later field quietly changes the published bytes.
- `"format"` is the integer `1` and required. No `"sign"`, no key: K1 is format 2, and the field it
  will use is deliberately unnamed here — §14.8 of the site design (`docs/design.md:1819`) says the
  release key signs images and release manifests, which this file now makes one digest chain; the
  envelope is K1's to pick.
- `"version"` is the argument: the OS version as `version.txt` writes it, `v` kept (`v1.8.4`) — the
  same string `Version.Declared()` answers and `/api/build` reports as `declared`, so the file,
  the panel and the asset name all spell the release the same way. `"chip"` is `"esp32s3"`;
  `"flash"` repeats the manifest's `flash_settings` verbatim — same three strings, no normalising.
- `images[].file` is `bundleKey(rel)` for the manifest path at that offset, so the manifest's
  `../assets/clock_assets.bin` would read `images/assets/clock_assets.bin`. Always under `images/`,
  always forward slashes, never absolute, never containing `..`.
- `images[].offset` is `"0x"` plus lowercase hex, no leading zeros: `"0x0"`, `"0x8000"`, `"0x20000"`.
  Text on purpose — as a number the bootloader's offset would be falsy.
- `images[].size` is the uncompressed member length, a JSON number; `sha256` is lowercase hex over
  the member bytes **as packed** — before `pad4` and before `patchBootloaderFlashParams`, which the
  flasher applies at write time in that order.
- Entries ordered by ascending offset, the plan's own order; both plans list the same images in the
  same order. `full` carries `"erase": "chip"` and no `keep`; `update` carries `"erase": "none"`,
  the `keep` list above, nothing else. `"regions"` is reserved for a later format and is never
  emitted here.
- An empty plan is a bug, not a document: `FlashJSON` errors, naming `flasher_args.json`, matching
  `PlanFromManifest`'s "no images listed" refusal (plan.go:82).

**The flag.** `orbpack -flashjson`, a switch: absent, the packer writes today's bundle unchanged;
present, it writes the bundle **with** the member. The version is the fact `pack` already reads for
its two refusals — the app image's own stamp — through the existing
`firmware.ParseVersion(b.Version).Declared()`, so the stamp `v1.8.3+e1a2b3c` answers `"v1.8.3"` —
no stripping, no re-adding, one form of the version anywhere a reader can see it. Nothing new is looked up, and agreeing with `version.txt` is
already guarded by `TestBuiltInBundleIsReleasable` under `ORB_RELEASE_VERSION`
(firmware_test.go:356). `chip` is `esp32s3`, the one target this repo builds (BUILDING.md's table).
`-out` still means "the bundle zip".

**The make rule** (`tools/orb-manager/Makefile`, `firmware` at line 49): pass `-flashjson`, and copy
the result to `bin/firmware/orb-firmware-<version>.zip`, where `<version>` is the repo's
`version.txt` read verbatim — `v1.8.4`, the `v` kept, like `orb-sdk-v1.2.6.tar.gz` before it (the
design's Owner questions say why the `v` stays and why `version.txt` beats the tag). The
committed bundle keeps its name — `//go:embed bundle/orb-firmware.zip`
(firmware.go:702) and every existing test must still compile.

## Behaviour and edge cases

- The packer and the reader agree — for any bundle `WriteBundleRelease` writes, `Load` +
  `Plan()` and the member's `full.images` name the same offsets, files, sizes and digests. One test
  asserts it over the real committed bundle and over the `testManifest` fixture that carries the
  `../assets/` spelling.
- `full` and `update` differ only in `erase` and `keep`; a test compares their `images` arrays
  byte-for-byte and fails if they ever drift, because §14.1's promise is the same images either way.
- Member name `../escape.bin`, `images/../../x`, `/etc/passwd`, `images\a\..\b` — the packer's
  `bundleKey` already flattens them under `images/`; the new test states that in its failure text so
  a future "simplification" that writes the manifest path raw is caught by a name, not by a board.
- The same member twice with different bytes: `WriteBundle`'s `seen` map (firmware.go:667) keeps the
  first; a test proves a duplicate manifest entry cannot smuggle a second copy of an image into the
  zip, and that the digest in `flash.json` is the one that survived.
- Over the caps — a 40-entry zip, a member over `maxExpanded`, a total over `maxBundle`: refused today
  (firmware.go:232-277) and the messages must stay the ones an operator can act on. `flash.json`
  adds no new cap and must not loosen an existing one.
- A member named `images/` only, or a directory entry: skipped as today (`IsDir`, firmware.go:256);
  `flash.json` never names a directory.
- Determinism — packing the same fixture directory twice yields identical bytes, and the zip's
  member dates are the fixed 1980 ones; a test repacking after touching nothing compares sha256s.
- `flash_size` of `keep`/`detect`/empty: `parseFlashSize` answers 16 MB (plan.go:145) and `flash.json`
  must carry the manifest's word, not the resolved number, so the file says what idf.py said. The
  number a reader needs is `"16MB"`, and the doc says how to read it.
- A plan whose app image is absent (a `flash_files` with only a bootloader): `flash.json` still
  renders — O0 does not add the project gate to the packer, which `orbpack` already runs through
  `BuiltIn`'s tests at release time.

## Acceptance criteria

Each command runs from the repo root after `set -o pipefail` and
`export GOFLAGS=-buildvcs=false PATH=/usr/local/go/bin:$PATH`. The image is
`delegate-worker:gorb3` (Go 1.27 + ESP-IDF v5.5.6, per `tools/delegate/worker.Dockerfile` and
BUILDING.md:53).

1. `cd tools/orb-manager && go vet ./... && go test -count=1 -run 'FlashJSON|Reproducible|Bundle' -v ./internal/firmware/` →
   every listed test PASS, no `--- FAIL`; among them `TestFlashJSONMatchesBundle` and
   `TestFirmwareBundleBytesAreReproducible`.
2. `python3 -c "import zipfile,json,sys;d=json.load(zipfile.ZipFile('tools/orb-manager/internal/firmware/bundle/orb-firmware.zip').read('flash.json'));assert d['format']==1;assert [i['offset'] for i in d['plans']['full']['images']]==[i['offset'] for i in d['plans']['update']['images']];assert d['plans']['full']['erase']=='chip' and d['plans']['update']['erase']=='none';print('ok')"` →
   `ok`, i.e. the committed bundle really carries the member the schema allows.
3. `cd tools/orb-manager && go test -count=1 -run 'BuiltInBundle|WriteBundle|LoadRefuses|Bundle' ./internal/firmware/` →
   green: the embedded bundle still loads, still stamps, and the staleness guard still armed against
   `ORB_BUILD_DIR` when a build dir is present.
4. `make check-sandbox` → the repo's sandbox gate passes (BUILDING.md:53): the firmware builds, the
   hub suite runs, everything it cannot do prints SKIP with a reason. No test edited to get there.
5. `sh docs/specs/s3-gotest.sh` → the hub's whole Go suite, vet included, prints `go test: all green`.
6. `git status --porcelain` → every changed or new path is one of this step's Files owned (plus the
   `docs/specs/` plan itself). Nothing else in the tree moved.
7. The pack-side hostile cases, each refused by `orbpack`'s existing round-trip through `Load`
   (main.go:56-64) and each a named test: a manifest member reached through `../escape.bin` lands
   under `images/` and `flash.json` names it there; the same manifest path twice with different bytes
   yields one member and the digest of the one that survived; a bundle over `maxZipEntries` or
   `maxExpanded` still refuses with today's message; `flash.json` naming a file the zip does not hold
   is refused by `Load` before the packer writes anything; and an input that is not a zip at all —
   the case `orbpack`'s round-trip hands back when the packed bytes are wrong — keeps today's dispatch
   message (firmware.go:241, "neither a firmware bundle nor an ESP image") rather than being relabelled
   a `flash.json` complaint. Command:
   `cd tools/orb-manager && go test -count=1 -run 'FlashJSON(RefusesTraversalMember|RefusesDuplicateMember|RefusesMissingMember|RefusesOversizedBundle)' -v ./internal/firmware/` →
   four PASS lines, and nothing written to a board on any of them — the tests never construct a
   device, which is how they prove it.
8. The generator's own refusals, which is where a plan that cannot be flashed stops being published
   rather than reaching a reader: two writes that overlap once `pad4` is counted, and a write that
   ends past the size the manifest declares. Command:
   `cd tools/orb-manager && go test -count=1 -run 'FlashJSON(RefusesOverlappingPlan|RefusesPlanPastFlash)' -v ./internal/firmware/` →
   two PASS lines, each error naming the file and the address. `FlashJSON` takes a typed
   `esprom.FlashPlan`, not text, so a hostile number (`1e400`, `-1`, twenty digits) cannot be
   rendered by it at all — that family belongs to whatever parses the file, which is step 3's
   `TestFlashJSONRead…` set; this step's job is that the two structural refusals above cannot be
   skipped by a caller who hand-builds a plan.

## Out of scope

- Release-workflow wiring, `sha256sums.txt`, release notes: step 2.
- Refusing a bad `flash.json` on the read side, and the site-facing contract page: step 3. `Load`
  grows at most the honesty that it must not ignore a member it can parse, and step 3 owns the tests.
- Signing, keys, `"sign"`, format 2 (K1, ruling 53). Do not add a signature field "for later".
- `/setup`, esptool-js, Wi-Fi, claiming (O2). The site's release pull (R1).
- Erasing a real board, or a board at all: the sandbox has no serial.
- Do not modify: `tools/orb-manager/internal/esprom/plan.go`, `flash.go`, `wipe.go` — the plan is read,
  not changed; `tools/orb-manager/packaging/orb-web.sh`; `.github/workflows/release.yml`;
  `partitions.csv`; anything under `main/`.

## Notes

- **The zip is generated, so committing it is allowed only from a real build.** Criterion 2 needs
  `idf.py build` (the gorb3 image has it: BUILDING.md:53-56, `make firmware` refuses without
  `build/flasher_args.json`). If the build is unavailable, implement the code and its tests, get
  every criterion except 2 green (the zip's own check is the one an unavailable toolchain blocks),
  leave the committed zip untouched, and say so plainly — do not
  hand-write a zip to satisfy a check, which is the exact thing this slice forbids. Step 2's workflow
  step regenerates it anyway.
- `flash.json` is deliberately a *projection*, not a second source: if a field tempts you that
  `esprom.FlashPlan` does not already carry, the design answer is that format 1 does not have it.
- Two plans rather than one plus a caller-set flag: the browser has already chosen by the time it
  reads the file, and a name is easier to pin in a test than a boolean is to misread.
- `pad4` and the header rewrite stay the flasher's job; re-digesting padded bytes is the mistake this
  note exists to prevent.
- **The staleness guard must keep passing.** `TestBuiltInBundleMatchesBuildDirWhenPresent`
  (firmware_test.go:363) repacks with `WriteBundle` and compares the built-in bundle's **images**.
  That is why `WriteBundle`'s signature and byte layout stay as they are and the member arrives
  through `WriteBundleRelease`: a guard that suddenly compared a generated `flash.json` against a
  build dir would fail every slice that touches `main/`, and `make check-sandbox` deliberately runs
  the hub check with `BUILD_DIR=/nonexistent` (root Makefile:57) to keep it off in a worker's tree.
