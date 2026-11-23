# SH1 step 2: every release carries its runtimes, and its files and checksums always agree

## Goal

Slice SH1, gorb-os half, step 2 of 3. Two things in the release workflow:

1. Every release attaches `orb-runtimes-<tag>.zip` (step 1's program), checked on the way out the
   way O0's firmware file is, listed in `sha256sums.txt`.
2. The **orb-web sums bug**. v1.8.3's `sha256sums.txt` lists `orb-web-v1.8.3.tar.gz` but the
   published release has no such file, so the site's pull refuses the release whole (it requires
   every listed name to be served and every served name listed). The same is true of every
   published release since v1.7.0, while the v1.8.3-2 **draft** does carry its orb-web file: the
   workflow uploads it, and nothing ever compares the release that ends up published with the
   checksum file written once, at draft time. And the site's pull refuses any file it has no
   place for, so an attached `orb-web-*.tar.gz` would be refused too (`names no platform the
   download page knows`). The fix (decided by the lead):
   - orb-web is **no longer attached** to the release. It is still built, and kept on the run
     page as the artifact `web-release` (the site's pinned bootstrap builds it with `make web`
     from a commit anyway; the runtimes zip now carries its job to the site).
   - The publish job checks, **before** drafting, that every file in `dist/` is listed in
     `sha256sums.txt` and every listed name is a file there with that digest; and **after**
     drafting, that the draft's own assets as GitHub reports them (names and `digest`) are
     exactly the listed files plus `sha256sums.txt`. Either failing fails the job.
   - A new workflow `release-check.yml` runs the same check on every **published** release (and
     by hand for any tag), so an edit at publish time that drops or adds a file turns red.
   - `notarize.yml`, which re-uploads the dmg and the sums, runs the same check after its upload.

## Read first

- `.github/workflows/release.yml` — the `build` job's web step (around lines 92-103) and the SDK
  step before it; the `firmware` job's "The asset verifies" step (the way-out check to imitate);
  the `publish` job (from about line 360): artifact merge `pattern: dist-*`, "Checksums",
  "The release carries its firmware", "Draft the release".
- `.github/workflows/notarize.yml` — lines 40-75: "Attach to the release".
- `tools/orb-manager/packaging/orb-runtimes.py` — step 1's program (usage in its docstring).
- `tools/release_notes.sh` — lines 80-95: the download table and the per-file sentences.
- `RELEASING.md` — the file table (lines 9-17), "Cutting a release" step 4, and the
  "Not in the box: `orb-web-<tag>.tar.gz`" paragraph (around line 216).
- `BUILDING.md` — lines 72 and 183 (the `make web` line and the sentence about release files).
- `/home/greg/docker/worktrees/orb-os-net-sh1-site-ro` (read-only, a snapshot of the site's `sh1-site` branch):
  `src/lib/release-pull.ts` `parseSha256Sums` (around line 168) and `verifyAssets` (around 239):
  the rules the site applies to a release, which this step's check mirrors.
- `tools/host_publish_test.py` — host-suite style.

## Files owned

- create: `tools/release_assets_check.py` — the check, two modes, Python 3 stdlib only.
- create: `tools/host_release_assets_test.py` — its host suite.
- create: `.github/workflows/release-check.yml`
- modify: `.github/workflows/release.yml`
- modify: `.github/workflows/notarize.yml`
- modify: `tools/release_notes.sh`
- modify: `RELEASING.md`
- modify: `BUILDING.md`

## Contract

### `tools/release_assets_check.py` (executable, `#!/usr/bin/env python3`)

```
release_assets_check.py --dist DIR [--require NAME]...
release_assets_check.py --release ASSETS.json --sums SHA256SUMS [--require NAME]...
```

Parsing `sha256sums.txt` (both modes): UTF-8 text; every non-empty line must match
`^([0-9a-f]{64}) [ *]([^/\\\s][^/\\]*)$` (the GNU `sha256sum` output; text or binary marker);
refused: a line that does not match, a name listed twice, `sha256sums.txt` listing itself, a file
with no lines, a file over 64 KiB.

- `--dist DIR`: `DIR/sha256sums.txt` must exist. Every entry of `DIR` other than
  `sha256sums.txt` must be a regular file (a directory or symlink is refused) and listed; every
  listed name must be a regular file in `DIR` whose sha256 is the listed one.
- `--release ASSETS.json --sums FILE`: `ASSETS.json` is the output of
  `gh release view <tag> --json assets`, i.e. `{"assets": [{"name", "size", "digest", "state", ...}]}`.
  Refused: not that shape; two assets with one name; no `sha256sums.txt` asset; an asset other
  than `sha256sums.txt` that the sums do not list; a listed name with no asset; an asset whose
  `state` is not `uploaded`; an asset whose `digest` is not `sha256:<64 lowercase hex>` (a null
  digest is refused: `GitHub reports no sha256 for <name>, so it cannot be checked`); a digest
  that is not the listed sha256.
- `--require NAME` (repeatable, both modes): `NAME` must be one of the listed names.
- Output: on success one line on stdout, exit 0:
  `release assets: <n> files, each listed in sha256sums.txt with its digest, and every listed file present`.
  On failure: **every** problem found, one per line, each as `::error::<sentence>` on stdout
  (GitHub annotates these), then exit 1. Sentences name the file, e.g.
  `::error::orb-web-v1.8.3.tar.gz is listed in sha256sums.txt but is not attached to the release`,
  `::error::<name> is attached to the release but sha256sums.txt does not list it`,
  `::error::<name> is attached with sha256 <got>, but sha256sums.txt lists <want>`.
  (`--dist` mode says "in dist/" instead of "attached to the release".)
- Usage errors (no mode, both modes, missing argument, unreadable file) → exit 2 with a usage
  line on stderr.

### `release.yml`

- `build` job, after the "Web release file" step:
  - the web artifact is renamed: `name: web-release` (was `dist-web`), with a comment saying why
    it is not a `dist-*` artifact (the site's pull refuses a file it has no place for, and the
    runtimes zip carries the runtime to the site; the pinned bootstrap builds orb-web itself
    with `make web`).
  - new step `Runtimes release file`:
    `run: python3 packaging/orb-runtimes.py '${{ steps.v.outputs.version }}' bin/runtimes bin/release/orb-manager-linux-amd64/orb-manager`
  - new step `The runtimes file verifies`, the firmware job's pattern: exactly one
    `bin/runtimes/orb-runtimes-*.zip` (else `::error::`), unpacked with `python3 -m zipfile -e`
    into a `mktemp -d` (removed by `trap`), a Python heredoc printing `<sha256>  <member>` for
    every runtime/runner/contract entry of its `orb-runtimes.json`, `sha256sum --quiet -c` over
    that from inside the directory (else `::error::<zip> carries a member that does not match its own orb-runtimes.json`),
    then `python3 packaging/orb-runtimes.py --check <zip>`.
  - `actions/upload-artifact@v7` with `name: dist-runtimes`, `path: tools/orb-manager/bin/runtimes/orb-runtimes-*.zip`.
- `publish` job:
  - after "Checksums" (unchanged): new step `Every file is listed, every listed file is here`:
    `os=$(sed 's/-[0-9]*$//' version.txt)` then
    `python3 tools/release_assets_check.py --dist dist --require "orb-firmware-$os.zip" --require "orb-runtimes-$VERSION.zip" --require "orb-sdk-$os.tar.gz"`.
  - keep "The release carries its firmware" as it is.
  - after "Draft the release": new step `The draft carries exactly what sha256sums.txt lists`:
    `gh release view "$VERSION" --json assets > "$RUNNER_TEMP/assets.json"` then
    `python3 tools/release_assets_check.py --release "$RUNNER_TEMP/assets.json" --sums dist/sha256sums.txt`;
    on failure also print `::error::the draft of $VERSION does not match its sha256sums.txt: delete the draft and push the tag again`.
  - the comment above "Checksums" says what the sums cover and that the two checks hold the
    release to them.
- No other job changes. `needs:` lists stay as they are.

### `release-check.yml` (new)

```yaml
name: release-check
on:
  release:
    types: [published]
  workflow_dispatch:
    inputs:
      tag:
        description: The release to check (v1.8.4)
        required: true
permissions:
  contents: read
```

One job `assets` on `ubuntu-latest`: checkout (`persist-credentials: false`), then one step with
`env: GH_TOKEN: ${{ github.token }}` and `TAG: ${{ github.event.release.tag_name || inputs.tag }}`
that downloads `sha256sums.txt` of `$TAG` into `$RUNNER_TEMP/sums/` (`gh release download "$TAG" --pattern sha256sums.txt --dir ...`),
writes `gh release view "$TAG" --json assets` to `$RUNNER_TEMP/assets.json` and runs
`python3 tools/release_assets_check.py --release ... --sums ...`. A missing `sha256sums.txt` is an
`::error::` and exit 1. **Neither `inputs.tag` nor `github.event.release.tag_name` appears inside a
`run:` script** (script injection): only through `env`. No secrets. A header comment explains it
is the check that catches a file removed or added on the edit page at publish time, and that the
site's pull refuses such a release whole.

### `notarize.yml`

After "Attach to the release", a step `The release still matches its sha256sums.txt` (same `if`
as the attach step) doing what release-check does for `$TAG` (env only, as above). Nothing else in
notarize.yml changes.

### `tools/release_notes.sh`

- The firmware row and sentence name the file by OS version, as the release attaches it:
  `orb-firmware-$(cat version.txt).zip` (today they say `$VERSION`, which is wrong for a `-N` tag).
- A row `| orb-runtimes-$VERSION.zip | The editor runtimes, for a site that hosts the editors |`
  after the firmware row.
- The orb-web sentence is replaced by:
  `orb-runtimes-$VERSION.zip is the editor runtimes this Orb Manager serves (theme, studio, baker and the rest), the migration runner and the editor API contract, for a site that hosts the editors; orb-studio.net picks it up from the release by itself.`

### `RELEASING.md` and `BUILDING.md`

- RELEASING.md file table: the `orb-web-<tag>.tar.gz` row goes; rows for
  `orb-firmware-<os version>.zip` (if absent: "flashing a board over USB; the images and their
  flash plan (docs/firmware-release-file.md)") and `orb-runtimes-<tag>.zip` ("a site that hosts
  the editors: every runtime id, the migration runner and the editor API contract, with the
  `orb-runtimes.json` manifest orb-studio.net's release pull reads (SH1)").
- Step 4 ("Read the draft over") gains: "Publish it as it is: do not remove or add files on the
  edit page. `sha256sums.txt` names every file the run attached, the `release-check` workflow
  fails on a published release whose files and checksums disagree, and orb-studio.net's release
  pull refuses such a release whole (v1.7.0 to v1.8.3 were published without the
  `orb-web-<tag>.tar.gz` their checksums list). A file that must change takes a new tag."
- The "Not in the box: `orb-web-<tag>.tar.gz`" paragraph: say it is no longer attached to a
  release; `make web` builds it and the release run keeps it as the `web-release` artifact; a
  site pinned to an orb-web build makes it from the lock's commit. Add one paragraph for
  `orb-runtimes-<tag>.zip`: what it holds, `make runtimes`, reproducible, `--check`.
- BUILDING.md: a `make runtimes` line beside `make web` (line 72), and line 183's sentence says
  the release attaches the runtimes zip, not orb-web.

### `tools/host_release_assets_test.py`

Stdlib only. Builds temp dirs and JSON files; drives the script in a subprocess. Cases:
`--dist` green (3 files + sums written by real `sha256sum -- *` if `sha256sum` exists, else by
hashlib in the same format); a file in dist not listed; a listed file missing (the v1.8.3 shape:
`orb-web-v1.8.3.tar.gz` listed, absent; the sentence names it); a wrong digest; a subdirectory in
dist; a symlink in dist; `--require` of a name not listed; a malformed sums line; a sums line
listing `sha256sums.txt`; a duplicate sums name; a binary-mode `*name` line accepted; `--release`
green; an asset not listed; a listed name not attached; a digest mismatch; a null digest; a
`state` of `starter`; a duplicate asset name; no `sha256sums.txt` asset; two problems at once →
both `::error::` lines printed; usage errors → exit 2. Each case asserts the exit code and the
phrase.

## Acceptance criteria

1. `python3 tools/host_release_assets_test.py` → exit 0.
2. `/opt/esp/tools/python_env/idf5.4_py3.13_env/bin/python3 docs/specs/sh1-2-workflow-check.py` → exit 0
   (the lead's structural check of the three workflows; do not edit it).
3. A local rehearsal: `make -C tools/orb-manager runtimes VERSION=v9.9.9`, copy the zip and two
   other files into a temp `dist/`, `(cd dist && sha256sum -- * > sha256sums.txt)`, the `--dist`
   check passes with `--require orb-runtimes-v9.9.9.zip`; removing one file makes it fail naming it.
4. `bash tools/release_notes.sh "$(cat version.txt)"` contains `orb-runtimes-` and no `orb-web-`.
5. `make check-sandbox` green, `sh docs/specs/s3-gotest.sh` green.

## Out of scope

- Publishing shelf apps (step 3); any secret.
- `orb-web.sh`, `make web`, `make check-web`: unchanged (orb-web is still built).
- The `windows`, `macos` and `firmware` jobs: unchanged.
- Do not modify `docs/specs/sh1-2-workflow-check.py`, `tools/orb-manager/packaging/orb-runtimes.py`.

## Notes

- System `python3` in the image has no PyYAML; the IDF venv python has it. Use the venv python
  only for the workflow check, never `source $IDF_PATH/export.sh` in the gate's shell.
- In a `run:` script, `${{ ... }}` of untrusted values is script injection; pass them in `env`.
- `gh` is not in the worker image; the GitHub-side steps can't run here. The host suite covers
  the script; the workflow check covers the wiring.
