# O0 step 2: a release carries `orb-firmware-<version>.zip`, and the checksums cover it

## Goal

Slice O0, gorb-os half, step 2 of 3. Publish what step 1 makes: every gorb-os release attaches
`orb-firmware-<version>.zip` and names it in its own `sha256sums.txt`, and the workflow **fails**
rather than drafting a release that silently lacks it. This is the O0 gate's first two clauses
(`docs/design.md:1487`: "a release carries the zip; its checksum verifies"), and the slice's only
step that needs ESP-IDF, because the zip is built from an `idf.py build`.

## Read first

- `docs/specs/o0-design.md` — "Make + release.yml wiring": one more `dist-*` artifact is all it
  takes, because `publish` already merges `pattern: dist-*` and `sha256sum -- *` already covers
  whatever lands in `dist/`.
- `.github/workflows/release.yml` — the `build` job's SDK step (87-94) and web step (95-103): the two
  existing assets that are not the hub binary, and the comment-plus-step shape to copy. The
  `publish` job (271-316): the artifact merge, the checksum line (295), the notes, the draft.
- .github/workflows/ci.yml` — 77-90: the firmware job's shape (`container: espressif/idf:v5.5.6`,
  `fetch-depth: 0`, `git config --global --add safe.directory`, `. "$IDF_PATH/export.sh"`,
  `idf.py build`). The release must build the firmware the same way — same runner, same container —
  and not on the `ubuntu-latest` the `build` job uses, which has no ESP-IDF on it.
- `tools/orb-manager/Makefile` — `firmware` (49-53), `BUILD_DIR ?= $(REPO)/build` (23),
  `VERSION ?= $(shell git describe …)` (29): the variables to reuse, and line 50's existing guard
  that refuses to pack without a build dir.
- `tools/orb-manager/packaging/orb-web.sh` — what a script that produces one release asset looks
  like: `set -eu`, a `die()` that names the script, usage in the header, the reproducibility
  argument stated in the comment.
- `tools/release_notes.sh` — 83-92: the download table and the two `orb-sdk`/`orb-web` sentences,
  which fix the voice and the position of the new row.
- `docs/releases/README.md` — notes are hand-written per tag and the script adds the template below
  them, so the new row belongs in the template, not in a tag's file.
- `docs/specs/o0-1-flash-json.md` — the flag and the target this step calls. Step 1 must have landed.

## Files owned

- create: `tools/orb-manager/packaging/orb-firmware.sh` — build, pack, name, verify: the one script
  the workflow calls, so a laptop reproduces the asset with the same command.
- modify: `tools/orb-manager/Makefile` — a `firmware-release` target, and `firmware` also writing
  the versioned copy.
- modify: `.github/workflows/release.yml` — the `firmware` job, its `dist-firmware` artifact,
  `publish`'s assertion and its `needs`.
- modify: `tools/release_notes.sh` — the download-table row and the sentence.
- modify: `tools/orb-manager/internal/firmware/firmware.go` — the exported `ReleaseName` helper only.
- create: `tools/orb-manager/internal/firmware/releasename_test.go` — the name's shape, and that a
  rebuild tag keeps it.
- modify: `docs/releases/README.md` — one line saying the firmware file is in every release.

## Contract

**The asset is `orb-firmware-<v>.zip`**, `<v>` the OS version as the repo's `version.txt` writes it,
`v` kept: tag `v1.8.4` → `orb-firmware-v1.8.4.zip`. That is the shape this repo's other two asset
files already have — `orb-sdk-v1.2.6.tar.gz` (apps/README.md:140) and `orb-web-$ver.tar.gz` from the
tag (orb-web.sh:29,49-51) — and `docs/design.md`'s O0 row writes the placeholder the same way, so one
asset-name pattern on the site covers all three. The version comes from `version.txt`, **not** from
`git describe`: a hub-only rebuild tag (`v1.8.4-2`) ships these same firmware bytes and must keep
one asset name. As in `packaging/orb-web.sh`, the script's version argument wins.

    packaging/orb-firmware.sh <os-version> <out dir> [<build dir>]

- `<os-version>` is an OS version in either spelling — `v1.8.4` or `1.8.4` — and the script emits
  the `v` form. Anything else dies with `orb-firmware.sh: version "<x>" is not an OS version` and
  exit 1: empty, a bare word, a triple missing its patch (`1.8`), a path (`../x`, `a/b`), or a
  rebuild suffix (`v1.8.4-2`, which belongs to the hub's tag and not to the asset's name). The
  argument lands in a filename, so it is validated against a grammar and not sanitised.
- `<out dir>` receives exactly one file, `orb-firmware-<v>.zip`; the directory is created.
- `<build dir>` defaults to the repo's `build`. It must hold `flasher_args.json`; without it the
  script dies naming the directory and saying to run `idf.py build` (the Makefile's own guard,
  line 50, in the same spirit). The script never runs `idf.py` itself: sourcing `export.sh` from a
  script is how a build half-happens, and the make target says what to source.
- Order of work: `go run ./cmd/orbpack -build <build dir> -out <tmp bundle> -flashjson`;
  move the bundle to the out path; then **re-read it** — list the members, recompute each
  `flash.json` digest against the member beside it, die on a mismatch. A packer that does not verify
  its own output is how a corrupt asset reaches a user.
- Built-in reproducibility check: pack twice to two temporary paths and die with
  `orb-firmware.sh: the same build packed twice gave different sha25s` if they differ. One extra
  pack is a cheap place for a stray timestamp to surface.
- Two modes beyond the pack: `--check <zip>` re-reads an already-built asset and refuses it for a
  digest that does not match its member, a member named in the plan that the zip does not hold, an
  unknown or absent `"format"`, images that overlap or end past the declared size, an `"offset"` that
  is not hex text (`1e400`, `-1`, twenty digits), a member path that leaves `images/`, and a file
  that is not a zip at all; `--self-test` builds one good asset's worth of
  fixtures in a temporary directory, runs `--check` against each of those refusals plus a truncated
  `PK\003\004` and a text file, prints `orb-firmware.sh: self-test ok` and exits 0 only when every
  one of them was refused. So a hostile case that stops being refused fails the build, not a review.
- Last line of output: `orb-firmware.sh: wrote <path> (sha256 <hex>)`, so a workflow log and a human
  read the same fact. `set -eu`, `die()` naming the script, header comment naming the consumer
  (`/setup`, `docs/design.md` §14.1).

**Make**: `make -C tools/orb-manager firmware-release` runs the script into `bin/firmware`, passing
it `version.txt` with any `-N` rebuild suffix removed (not `$(VERSION)`, which is a
`git describe` and carries both the tag's `v` and the suffix); added to `.PHONY`, with a `##` doc line in the file's existing style. The plain
`firmware` target keeps writing the committed bundle and also writes the versioned copy, so one
command refreshes both.

**Go**, one exported helper so the name exists in one language:

    // ReleaseName is the asset a gorb-os release attaches for OS version v: the
    // version as version.txt writes it, v kept, so the tag v1.8.4 and its rebuild
    // v1.8.4-2 both name orb-firmware-v1.8.4.zip — the firmware bytes are the same,
    // and a name that changed would say they were not.
    func ReleaseName(v string) (string, error)

It accepts `v1.8.4`, `1.8.4`, `v1.8.4-2` and errors on an empty or malformed version rather than
producing `orb-firmware-.zip`. `DefaultName` (the embedded `orb-firmware.zip`) does not move.

**Workflow** (`.github/workflows/release.yml`):

- A `firmware` job: `needs: build`, `runs-on: ubuntu-24.04`,
  `container: espressif/idf:v5.5.6` (the `ci.yml:77-90` pattern, and the container is what puts IDF on
  the PATH), `fetch-depth: 0`, and a Build step in `ci.yml`'s exact shape —
  `shell: bash`, `git config --global --add safe.directory "$GITHUB_WORKSPACE"`,
  `. "$IDF_PATH/export.sh"`, `idf.py build` — run **from the repo root**, where the project lives;
  a job-wide `working-directory: tools/orb-manager` would point `idf.py` at a directory with no
  `CMakeLists.txt` in it. Then two steps with `working-directory: tools/orb-manager`:
  `os=$(cat ../../version.txt)` put in `$GITHUB_OUTPUT` — verbatim, `v` and all;
  `packaging/orb-firmware.sh "$os" bin/dist`. Then `actions/upload-artifact` with
  `name: dist-firmware` and `path: tools/orb-manager/bin/dist/orb-firmware-*.zip`. The `dist-*`
  name is the whole mechanism: `publish`'s existing `pattern: dist-*` merge picks it up and the
  existing `sha256sum -- *` line covers it, so no checksum logic is written twice.
- A step in that job that unpacks what it just wrote and re-checks it with the same comparison the
  script runs, so the artifact is verified on the way out and not only on the way in.
- `publish`: `needs: [build, firmware, windows, macos]`, and one step before *Draft the release* that
  fails the release when the asset is missing or does not verify. It takes the OS version from the
  same `version.txt` the build did — the publish job's `working-directory` is the repo root and
  `git describe`'s `-N` suffix is not part of the asset name:

      - name: The release carries its firmware
        run: |
          set -o pipefail
          os=$(sed 's/-[0-9]*$//' version.txt)   # the tag's rebuild suffix, never the v
          test -f "dist/orb-firmware-$os.zip" || { echo "::error::no orb-firmware-$os.zip in this release"; exit 1; }
          (cd dist && sha256sum -c sha256sums.txt --ignore-missing) | grep -q "^orb-firmware-$os.zip: OK$" \
            || { echo "::error::sha256sums.txt does not verify orb-firmware-$os.zip"; exit 1; }

  Both halves of the gate's first clause, each with its own message: the file exists, and its
  checksum verifies. A step that only greps `sha256sums.txt` for the name proves the name was written
  down, which is not the claim. `sha256sums.txt` lists bare names, so `-c` runs from inside `dist`.
- The existing `Firmware stamp` step (61-65) stays put and unchanged: it guards the **embedded**
  bundle's stamp, this job guards the **published** file. Neither replaces the other.

**`tools/release_notes.sh`**: one table row after the three hub downloads —
`| orb-firmware-$VERSION.zip | The firmware itself, for flashing over USB |` — and one sentence after
the `orb-web` one, same shape: `orb-firmware-<version>.zip is this release's firmware as one file:
the images and the flash plan generated from them, for flashing a board over USB. Its checksum is
the one in this release's sha256sums.txt.` It goes in the template the script prints, not in a tag's
hand-written notes.

## Behaviour and edge cases

- A build dir that is absent, or present without `flasher_args.json` → the script exits 1 naming the
  directory and the missing file. Never a half-written asset, and never a silently skipped step.
- A version argument that is empty, malformed (`1.8`, `latest`, `v1.8.4-2`) or path-shaped (`../x`,
  `a/b`) → exit 1 with the grammar message above, and nothing written into `<out dir>` by any of
  them. `v1.8.4` and `1.8.4` are the same release and both name `orb-firmware-v1.8.4.zip`.
- The out directory already holds an `orb-firmware-<v>.zip` from an earlier run → overwritten, and
  the reproducibility check runs against the fresh pack, not the old file.
- Two packs of one build differ (a stray timestamp) → the script fails rather than shipping an asset
  whose sha256 changes on every CI run. That is the failure the check exists to catch.
- `publish` with the artifact missing (the job skipped, or its glob matching nothing) → the new step
  fails the draft and the `::error::` names the file. Not publishing is the correct outcome.
- A rebuild tag (`v1.8.4-2`): the asset is still `orb-firmware-v1.8.4.zip`, `sha256sums.txt` names
  that, and `ReleaseName("v1.8.4-2")` returns it.
- The edited workflow must still be valid YAML; the repo's gate has no yamllint, so the acceptance
  command parses it with Python instead.
- `sha256sums.txt` names every asset in the release, so the new file rides in through the existing
  `cd dist && sha256sum -- *` line (release.yml:295) with no change to it; the new step only reads
  the result. Do not rewrite that line to sort or filter the list — a checksums file that omits an
  asset is the bug the O0 gate is about.
- Nothing in the hub changes: it keeps flashing the embedded bundle. The release file is for readers
  outside the binary, which is why this step touches no Go beyond the one name helper.

## Acceptance criteria

From the repo root, `set -o pipefail`,
`export GOFLAGS=-buildvcs=false PATH=/usr/local/go/bin:$PATH`. Image `delegate-worker:gorb3`, and
this is the step that needs its ESP-IDF half.

1. `bash -n tools/orb-manager/packaging/orb-firmware.sh && test -x tools/orb-manager/packaging/orb-firmware.sh` →
   exit 0: it parses and is executable, like `packaging/orb-web.sh`.
2. `cd tools/orb-manager && for v in '' 1.8 latest v1.8.4-2 ../x a/b; do packaging/orb-firmware.sh "$v" /tmp/o0x 2>&1 | grep -q 'not an OS version' || exit 1; done; test ! -e /tmp/o0x` →
   exit 0: every bad version is refused by name, and no refusal creates a file or a directory.
3. `. "$IDF_PATH/export.sh" && idf.py build && cd tools/orb-manager && packaging/orb-firmware.sh "$(cat ../../version.txt)" /tmp/o0f` →
   exit 0, its last line `orb-firmware.sh: wrote /tmp/o0f/orb-firmware-v<version>.zip (sha256 <64 hex>)`.
   If ESP-IDF genuinely cannot run here, report the error under NOT VERIFIED rather than fake the file.
4. `python3 -c "import json,glob,zipfile;d=json.loads(zipfile.ZipFile(glob.glob('/tmp/o0f/orb-firmware-*.zip')[0]).read('flash.json'));print(d['format'],d['version'],len(d['plans']['full']['images']))"` →
   `1 <version> 4`: the published file carries the member step 1 generates.
5. `cd tools/orb-manager && packaging/orb-firmware.sh --check /tmp/o0f/orb-firmware-*.zip` → exit 0:
   every digest in `flash.json` matches the member beside it in the shipped zip, and the two plans
   name the same images. The gate's second clause, checked from outside the Go suite.
6. `cd tools/orb-manager && packaging/orb-firmware.sh --self-test` → exit 0, and the run names each
   refusal it provoked. The mode builds its own fixtures, one per family: a doctored digest; a member
   the plan names and the zip does not hold; `"format": 2`; a `"format"` that is absent or a string;
   overlapping writes; a write ending past the declared size; an `"offset"` that is not hex text
   (`1e400`, `-1`, a twenty-digit number); a member path that leaves `images/`; a duplicate member;
   an entry count over the cap; an expansion over the cap; a truncated `PK\003\004`; and a text file.
   Each must be refused, with the reason in the message, and the mode prints
   `orb-firmware.sh: self-test ok` only when all of them were. So a refusal that stops working fails
   the release build, not a review. Nothing reaches a board on any of these paths and nothing is left
   in `<out dir>`: `--self-test` works only in its temporary directory and opens no port — the script
   has no serial code in it at all, which is the structural form of the promise.
7. `cd tools/orb-manager && go test -count=1 -run 'ReleaseName' -v ./internal/firmware/` → PASS, with
   `orb-firmware-v1.8.4.zip` returned for `v1.8.4`, `1.8.4` and `v1.8.4-2`, and an error for `""`,
   `1.8` and `../x`.
8. `python3 -c "import yaml,sys;yaml.safe_load(open('.github/workflows/release.yml'))"` → parses; and
   `grep -c 'dist-firmware' .github/workflows/release.yml` → at least 2; and
   `grep -q 'needs: \[build, firmware, windows, macos\]' .github/workflows/release.yml` → exit 0.
9. `bash tools/release_notes.sh "$(cat version.txt)" | grep -c 'orb-firmware-'` → at least 2, and the
   same output still contains `orb-manager-` three times.
10. `make check-sandbox` → the repo's sandbox gate (BUILDING.md:53), nothing weakened to reach it.
11. `sh docs/specs/s3-gotest.sh` → `go test: all green`.
## Out of scope

- The read-side refusals and the site-facing page: step 3.
- Signing, a signature step, any secret: K1, ruling 53. Do not add one to the job "while you are in there".
- Publishing anything, editing a live release, or running `gh release` by hand: the workflow's
  `publish` job is the only thing that talks to GitHub and it changes only in `needs` plus the one
  assertion step.
- `packaging/orb-web.sh`, `packaging/dist.sh`, `apps/sdk/orbsdk.py dist`, the hub archives, the
  notarization jobs: leave alone.
- Do not modify: `.github/workflows/ci.yml`, `tools/orb-manager/internal/esprom/**`, `main/**`,
  `apps/**`, `partitions.csv`, `tools/orb-manager/cmd/orbpack/main.go` (step 1 owns the flag).

## Notes

- **A script, not YAML.** `BUILDING.md` and `docs/releases/README.md` both treat a release asset as
  something a person can rebuild on a laptop; five inline steps inside a `container:` block is not
  that, and one script is also the only place a reproducibility check can live.
- **Verify inside the build job as well as in `publish`.** A bad asset should fail its own job, on its
  own logs, not arrive at `publish` and cost the whole run.
- **`version.txt`, not the tag** (`docs/specs/o0-design.md`, Owner questions): `-N` rebuild tags exist
  for "same firmware, new hub", and a new asset name would advertise a firmware that is not new.
- The `firmware` job's IDF build is the slowest minute of the release and it duplicates nothing: CI
  (.github/workflows/ci.yml:77-90`) already builds on every PR, and this job builds on a tag, which is
  the only moment the bytes are published.
