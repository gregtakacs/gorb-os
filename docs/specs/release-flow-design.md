# Release flow: CI builds, signs and ships; the repo holds no built binaries

**Amendment (owner, 2026-11-29): releases come from `main` only.** Work happens on a branch;
when it is release-worthy it merges into `main`, `main`'s CI goes green, and `main` is tagged.
There are no `release/vX` branches: the `release/v1.9.14` steps in §9 below are history (v1.9.14
was merged into main and tagged there), and the preflight accepts a tag on `origin/main` only.

Status: DESIGN, for the owner's review (2026-11-29). Nothing here is built yet. Every
workflow, script and setting named as "new" or "changed" is a proposal; every name given
as existing was read from the tree at `main` d10e336e (gorb-os), orb-apps `be8a1e3` /
`origin/main` 83bbb24, and orb-os-net `v195-next` c849e50.

Owner goal (greg, 2026-11-29): "I basically want to be out of the business of baking stuff
at home and committing it into the repo. I want the repo to be both the source of truth for
the source as well as for the signed firmware and apps." "Fix it once, fix it right."
"Let's implement this pipeline e2e. I want this working before we release anything." And,
the same day: "I still want the ability to write and sign firmware and apps on my own
docker-boy or my laptop for rapid development work, but those are not committed artifacts."

This design **retires two rulings of 2026-11-24**: "Claude signs releases on DOCKER-BOY" and
"shelf themes bake on DOCKER-BOY's gorb3 image forever". CI builds the one firmware, builds the
in-tree shelf apps, bakes the shelf themes in the pinned baker (`tools/bake`, the image the
`bake-drift` job already proves bakes the committed bytes stamps aside), fetches the vendored
apps by pin, and signs. It realizes K1 decision 9 (`docs/specs/k1-design.md`), which already
called for CI signing on tags but was never able to run: the key secret was never set.

---

## 0. The answer in one page

**On a gorb-os tag `vX.Y.Z` (or `vX.Y.Z-N`):**

```
preflight (seconds, no secrets)  tag == version.txt [-N]; notes exist; ruling 39; pins sane;
   │                              closed-path + no-binaries guards; workflow files pinned
   ├─ firmware  (IDF container by digest, NO secrets)  idf.py build → orb-firmware-<os>.zip (unsigned)
   │            (-N tag: reuses the published base release's signed file instead, §2.3)
   ├─ shelf     (no secrets)  make apps (clang 21) · fetch vendored by pin from the public
   │            mirror, sha256 held · bake clock/flights/news in tools/bake (reuse if unchanged)
   ▼
sign-embeds  [env release-signing: greg approves]  orbsign.py only: sign-bundle, sign-app ×7,
   │          verify both; key decoded to RUNNER_TEMP, trap-deleted on every exit
build        embeds the signed bundle + shelf, Go suite, cross-compiles, SDK, runtimes, orb-shelf zip
windows / macos  [env release: unchanged Azure/Apple signing; greg approves]
draft        uploads every file to a DRAFT release; no sums yet
seal         [env release-signing: greg's approval here IS the publish decision]
   │          re-reads the draft's files, re-verifies every inner signature, writes
   │          sha256sums.txt, sign-sums --tag, verify-sums
go-live      uploads sums + .sig, holds the draft to the signed sums by GitHub's own digests,
   │          publishes, and holds the published release to them again
apps         [env site]  publish_shelf.py posts raised clock/flights/news to vars.ORB_SITE
```

**On an orb-apps tag `radar-v1.9.6`:** build + test + bake (in gorb-os's pinned baker) →
private orb-apps release with `radar.orbapp` (unsigned), `radar-scope.orbtheme`,
`radar-NOTICES.txt` → `orbsdk.py publish` to the site with orb-apps' own `ORB_SITE_TOKEN`
(ruling Q1) and the site's answer attached as `radar-site.txt`. Then, in gorb-os, greg runs
Actions → **vendor** (`radar-v1.9.6`): it reads the private release with a read-only token,
checks it, and mirrors the three files onto gorb-os's public prerelease `vendored-shelf`.
`python3 tools/vendor_app.py --fetch radar-v1.9.6` on a branch writes the pin row; that PR is
the whole gorb-os change. The next gorb-os tag ships it.

**The repo commits no built binary**: no firmware bundle, no shelf `.orbapp`, no baked
`.orbtheme`, no vendored file. It commits sources and **pins** (`vendored.json`,
`themes/vendored.json`). The embed paths become gitignored build outputs, filled by
`make embeds` locally and by the workflow's own jobs in CI. A new guard refuses a built binary
in any tracked path, in `make check-closed`, the pre-push hook and CI.

**Greg sets (himself):** `ORB_RELEASE_SIGNING_KEY` in a new environment `release-signing`;
`ORB_APPS_READ` in a new environment `vendor`; `ORB_SITE_TOKEN` in a new environment `site`
(gorb-os) and in orb-apps' `site` environment; `vars.ORB_SITE` in both repos. Deployment rules:
tags only (`v*`, `test-v*`), required reviewer greg, no admin bypass (§8).

**Local dev (§11):** build and optionally sign on DOCKER-BOY or the laptop into gitignored
`dist/dev/`, then pick the file in a **released** Orb Manager (Library → import `.orbapp`;
Flash firmware → a file from this computer). Recommended dev key: a personal dev keypair
that no production orb trusts, plus bench orbs whose key list carries it. The release key never
lives on a dev machine.

---

## 1. Today, and what is broken that this design depends on

Read for this design; each is fixed by a step in §12.

1. **release.yml has not completed since v1.8.3** (2026-11-17). v1.9.13: the `firmware` job's
   stamp-check step ran `git` in the IDF container before `safe.directory` was set. v1.9.13-2:
   `firmware` → `packaging/orb-firmware.sh` needs Go, which the IDF image does not carry; and the
   `sign` job's "The key is in the environment" step would fail: **no `ORB_RELEASE_SIGNING_KEY`
   exists anywhere**, and no `ORB_SITE_TOKEN` either.
2. **The `firmware` job runs in the `release` environment** with the key in scope, inside a job
   that runs the whole ESP-IDF build (third-party code at scale). The key should never be in a
   job that compiles anything.
3. **Three jobs `pip install cryptography==44.0.3`** (`sign`, `build`, `publish`): a package
   install from PyPI in the jobs that hold the key.
4. **Actions are pinned by tag, not SHA**: `actions/checkout@v7`, `download-artifact@v8`,
   `upload-artifact@v7`, `setup-go@v7`, `setup-node@v7`, `azure/artifact-signing-action@v2`,
   `docker/build-push-action@v6`, `docker/setup-buildx-action@v3`.
5. **notarize.yml rewrites `sha256sums.txt` but never re-signs `sha256sums.txt.sig`** (it
   `gh release upload ... sha256sums.txt --clobber`). A late-notarized release therefore carries
   a signature over the old sums, and the site's pull (which verifies the `.sig` first,
   `src/lib/release-pull.ts` header) would refuse it whole. §2.6 moves sum-signing after all
   files are in, which removes the bug.
6. **`publish_shelf.py` still posts vendored rows** (`shelf_apps()` yields every
   `vendored.json` row), though orb-os-net ruling Q1 (2026-11-22) says it stops and orb-apps
   becomes the one publisher of closed apps.
7. **The `apps` job's token is a repository secret** with no environment (RELEASING.md
   "Publishing the shelf apps to the site" says so on purpose). A developer token for the
   owner's account publishes **without review** (ruling 57), so it is as good as code on orbs.
8. **orb-apps cannot release at all today**: it has **no tags and no releases**; the vendored
   v1.9.5 builds come from branch `fix/v195-blurbs` (`be8a1e3`), which is not on `origin/main`
   (83bbb24, versions v1.9.0); `sdk.txt` at `be8a1e3` says `v1.9.5`, and its Makefile downloads
   `orb-sdk-v1.9.5.tar.gz` from a gorb-os **release** and clones gorb-os at **tag** `v1.9.5` —
   neither exists (the only v1.9 tag on gorb-os's remote is `v1.9.13-2`; the latest release is
   v1.8.3). So `build.yml` fails at "SDK and the pinned gorb-os".
9. **orb-apps bakes shelf defaults with whatever Chrome the runner has** (`make rebake` →
   `tools/rebake_default.py`, "a Chrome or Chromium on PATH, or ORB_CHROME"), not the pinned
   baker. The vendored themes' bytes were made elsewhere (their row source says "re-baked as
   wc-design (8159342)").
10. **release/v1.9.14's `version.txt` still says `v1.9.13`**; it must be bumped before its tag.
11. **Ruling 39's reference tag is v1.8.3**: `check_app_versions.py` counts only reachable
    `vX.Y.Z` tags, and v1.9.0–v1.9.13 were never pushed as such.
12. `release-check.yml` fires on every `release: published`, so it would also fire for the new
    `vendored-shelf` prerelease (§3.4); it must skip prereleases and non-`v*` tags.

---

## 2. The gorb-os release on a tag

### 2.1 Triggers and modes

`release.yml` keeps `on: push: tags: ['v*']` and gains `'test-v*'` (§7). `workflow_dispatch`
stays, building unsigned artifacts onto the run page and nothing else. A `mode` is computed once
in `preflight` and every later job reads it:

| ref | mode | key used | draft | published |
| --- | --- | --- | --- | --- |
| tag `vX.Y.Z`, `vX.Y.Z-N` | `release` | `ORB_RELEASE_SIGNING_KEY` | yes | by `go-live`, after greg approves `seal` |
| tag `test-vX.Y.Z-N` | `test` | `tests/fixtures/keys/private/TEST-ONLY-release-a.pem` (+ a probe of the real key, §7.2) | yes, then deleted | never |
| `workflow_dispatch` | `dry` | none | no | never |

### 2.2 `preflight` — every rule that costs seconds, before any minute is spent

`ubuntu-24.04`, `permissions: contents: read`, no environment, no secrets, `fetch-depth: 0`.
It fails in words (`::error::`) on:

- **Tag vs version**: `release` mode: `$GITHUB_REF_NAME` is `$(cat version.txt)` or
  `$(cat version.txt)-<N>` (the `case` the `build` job's Version step runs today, moved here).
  `test` mode: `test-$(cat version.txt)-<N>`. And `git describe --tags --match 'v[0-9]*'`
  equals the tag in release mode (today's check).
- **Tag is on main**: the tagged commit is reachable from `origin/main` (`git branch -r
  --contains`). A tag on a commit main does not carry is refused (owner, 2026-11-29: releases
  come from main only).
- **Release notes**: `tools/release_notes.sh --check "$GITHUB_REF_NAME"` (moved from `build`).
- **Ruling 39**: `python3 tools/check_app_versions.py`, rewritten for a tree without committed
  bytes (§4.3).
- **Pins**: `python3 tools/vendored_apps.py --check-pins` (new mode): rows well-formed, format 2
  (§3.2), every row's `mirror` asset name is listed on the `vendored-shelf` prerelease
  (`gh release view vendored-shelf --json assets`, read-only, `GH_TOKEN: github.token`).
- **Guards**: `python3 tools/check_closed_paths.py`; the new no-binaries guard (§5).
- **Workflow hygiene**: a new `tools/check_workflows.py` (stdlib) refuses any `uses:` in
  `.github/workflows/*.yml` not pinned to a 40-hex SHA, any job that names
  `ORB_RELEASE_SIGNING_KEY` other than `sign-embeds` and `seal`, any step in those two jobs that
  is not `actions/checkout`, `actions/download-artifact`, `actions/upload-artifact` or a `run:`
  calling only `tools/orbsign.py`, `tools/make_trusted_keys.py`, `tools/release_bundle_check.py`,
  `tools/release_assets_check.py`, `sha256sum`, `openssl pkey -pubout`, `base64`; and any
  `pip`/`apt`/`npm`/`curl`/`wget` in them. It runs in `ci.yml` too, so a PR cannot weaken it
  silently.
- **Keys**: `python3 tools/make_trusted_keys.py --check` and `--release-check` (moved from `sign`).

### 2.3 `firmware` — one build, no secrets

`container: espressif/idf:v5.5.6@sha256:<digest>` (digest read with
`docker buildx imagetools inspect` at implementation; not invented here). **No environment.**

- `git config --global --add safe.directory "$GITHUB_WORKSPACE"` as the **first** step (the
  v1.9.13 failure).
- `idf.py build`, then pack. The v1.9.13-2 failure was `packaging/orb-firmware.sh` needing Go;
  `actions/setup-go` (pinned) is added to this job, exactly as `ci.yml`'s firmware job already
  does for its host suites. The pack is `packaging/orb-firmware.sh "<os>" bin/dist`, unsigned.
- The A21.2 "committed bundle is current with the tag" step is deleted: there is no committed
  bundle.
- Uploads `firmware-unsigned` (the one `orb-firmware-<os>.zip`).

**A `-N` tag reuses the firmware** (ruling 39: one version, one set of bytes). The image stamps
the commit SHA, so rebuilding on a `-N` tag would ship different bytes under the same version.
If a **published** release exists whose tag is `<os>` or `<os>-M`, the job downloads its
`orb-firmware-<os>.zip`, `sha256sums.txt` and `.sig`, runs `orbsign.py verify-sums --keys-dir
keys --tag <that tag>` and `sha256sum -c`, and uploads it as `firmware-signed` (already
release-signed; `sign-embeds` then skips `sign-bundle` and verifies only). With no published base
(v1.9.13-2's case: v1.9.13 never shipped), it builds.

### 2.4 `shelf` — the in-tree apps, the vendored apps, the themes; no secrets

`ubuntu-24.04`, no environment, `contents: read`:

1. clang 21 exactly as `ci.yml`'s `apps` job does, then `python3 tools/make_factory_apps.py`
   (writes `tools/orb-manager/apps/{clock,flights,news}.orbapp`, now gitignored).
2. `python3 tools/vendor_app.py --fetch-pinned` (new): for every row of `vendored.json` and
   `themes/vendored.json`, download the row's `mirror` asset from the public `vendored-shelf`
   prerelease over https, **refuse on sha256 mismatch** (the row's hash is of the unsigned
   build), then run the existing vendored checks (`vendored_apps.py`: parses, header slug and
   stamp equal the row, serial equals the version's, no signature trailer, `os_min` equals the
   region's, slug not an in-tree app) and write the file into the embed path.
3. Themes: build the baker (`make bake-image`, the `bake-drift` job's buildx cache) and
   `make rebake-shelf` (clock, flights, news, `--network none`). **Bake-or-reuse**: if the
   reference release (§4.3) carries `orb-shelf-<ref>.zip` and `tools/bake/bake_drift.py` finds
   the fresh bake equal to that release's theme stamps aside, the release's bytes are used
   instead. Why: `seed.go` replaces a theme the hub placed "whenever its bytes moved", so a
   fresh stamp every release would re-seed every untouched theme for nothing.
4. Gates: `make_factory_apps.py --check`, `make_default_theme.py --check`,
   `rebake_shelf.py --check`, all now run over the built/fetched embed paths (§4).
5. Uploads `shelf-unsigned`: 7 `.orbapp` + 6 `.orbtheme`.

### 2.5 `sign-embeds` — the first of two signing jobs

`needs: [preflight, firmware, shelf]`, `environment: release-signing` (§8: tags only, greg
approves), `runs-on: ubuntu-24.04`, `container: espressif/idf:v5.5.6@sha256:<same digest>`
(its venv carries `cryptography`, which `orbsign.py` needs; the firmware job's comment already
relies on it — so **no package install**), `permissions: contents: read`. Steps, all `run:`
except the three GitHub actions, every action SHA-pinned:

1. `actions/checkout` with `persist-credentials: false` (for `tools/orbsign.py` and `keys/`).
2. `actions/download-artifact` ×2 (`firmware-unsigned` or `firmware-signed`, `shelf-unsigned`).
3. **The key is in the environment** — today's step, kept: `HAVE: ${{
   secrets.ORB_RELEASE_SIGNING_KEY != '' }}`; empty → `::error::ORB_RELEASE_SIGNING_KEY is not
   set in the release-signing environment`. In `test` mode this step uses the TEST-ONLY key and
   runs the probe (§7.2) instead.
4. **Sign** — one `run:` with the secret in that step's `env:` only:
   `set -eu; umask 077; key="$RUNNER_TEMP/release-key.pem"; trap 'rm -f "$key" "$key.pub"' EXIT
   INT TERM`; `printf '%s' "$KEY" | base64 -d > "$key"`; refuse a key whose
   `orbsign.py key-id` is not one of `keys/release/*.pem`'s ids (today's loop, kept verbatim);
   `orbsign.py sign-bundle` on the firmware (unless reused); `orbsign.py sign-app` on each of the
   7 `.orbapp`. The trap runs on success, on `exit 1`, on a failing command under `set -e` and on
   cancel (the runner sends SIGINT then SIGTERM). The container and `RUNNER_TEMP` die with the job
   either way: a hosted runner is single-use.
5. **Verify** with `orbsign.py verify-bundle` / `verify-app --keys-dir keys` (the pinned keys,
   not the key just used), then `release_bundle_check.py --digest-check`.
6. `actions/upload-artifact` `signed-embeds`.

The IDF container's Python is called as `"$IDF_PYTHON_ENV_PATH/bin/python"` directly, not through
`export.sh`, so nothing else of the IDF tool manager runs in this job.

### 2.6 `build`, platforms, `draft`, `seal`, `go-live`

> **Owner amendment, 2026-11-30 (one click, and it means "publish").** The seal no longer waits for
> a reviewer: `release-signing` keeps the key and its tag rules, with no reviewer. `go-live` is
> split in two: `attach` (no environment, no click) uploads the sums and `.sig` and holds the draft
> to them, so the draft is sealed and downloadable; `publish` (environment `publish`, reviewer the
> owner, tags `v*`/`test-v*`) is the one click: it holds the draft to the sums again, flips it,
> re-checks the published release and starts `release-check`. For a `test-v*` tag the click
> deletes the sealed draft instead (so a test build can be downloaded and tried first). `apps`
> needs `publish`. `tools/check_workflows.py` refuses a draft flip in any job outside `publish`.
> Where this section and §2.7/§8 say "approving the seal publishes" or name `go-live`, read this.

- **`build`** (`ubuntu-24.04`, no environment): downloads `signed-embeds` (or, in `dry` mode,
  the unsigned ones with today's `::notice::`) into the embed paths, re-verifies them (with the
  pinned keys, using a venv — this job holds no secret, so a pip install here is acceptable),
  runs `BuiltInBundleIsReleasable` with `ORB_RELEASE_VERSION`, `make test vet crosscheck
  vendor-check`, `make release`, packages Linux, the SDK, the runtimes zip (all as today), and
  **one new asset `orb-shelf-<tag>.zip`**: the 7 signed `.orbapp` + 6 `.orbtheme` + a
  `shelf.json` manifest (slug/file, version, sha256 of the signed file and of the body under the
  trailer). Its purpose: the public, signed record of what shipped, the reference for ruling 39
  and bake-or-reuse (§4.3), and the dev fetch (§11.4). It needs one site change (§4.4 / §5 site).
- **`windows` / `macos`**: unchanged (Azure, Apple, notarization, `environment: release`), SHA
  pinning aside.
- **`draft`** (`contents: write`, no environment): `gh release create "$TAG" dist/* --draft
  --verify-tag` with today's "already published → refuse" logic, **without** `sha256sums.txt`.
  A Mac dmg still pending at Apple goes on later through `notarize.yml` (unchanged except it no
  longer touches sums).
- **`seal`** — the second and last signing job: `environment: release-signing`, same hardening
  and container as `sign-embeds`. It runs when the run's own platform jobs are done; for a late
  Mac, greg runs `release-seal.yml` (new, `workflow_dispatch`, input `tag`, the same two jobs
  called as a reusable workflow) after `notarize.yml`. Greg's approval of `seal` **is the publish
  decision**: he reads the draft, then approves. The job: downloads the draft's files (handed in
  as an artifact by a preceding no-secret `collect` job that ran `gh release download`), runs
  `release_assets_check.py --dist` without `--require-sig`, the three `--require` names, re-verifies
  the firmware zip and every `.orbapp` inside `orb-shelf-*.zip` against `keys/`, writes
  `sha256sums.txt`, `orbsign.py sign-sums --tag "$TAG"`, `verify-sums`; uploads `sums`.
- **`go-live`** (`contents: write`, no secret): uploads `sha256sums.txt` + `.sig`, runs today's
  `release_assets_check.py --release ... --require-sig` against GitHub's own asset digests,
  `gh release edit "$TAG" --draft=false`, then runs the same check **again on the published
  release**; `release-check.yml` runs a third time on the `published` event. A failure after
  publishing turns the release back into a draft (`gh release edit --draft=true`) and fails.

**Pick: approval publishes** (§13 Q2). Rationale: the edit page between "draft" and "Publish"
is where v1.7.0–v1.8.3 lost files; with the sums signed seconds before the flip by the same run,
the window for a changed asset shrinks to the gap between two API calls, both checked.

### 2.7 `apps` — clock, flights, news to the site

`needs: [go-live]`, `environment: site` (§8), `contents: read`. Today's two steps kept
(`HAS_SITE_TOKEN` notice/dry-run, then `publish_shelf.py --site "$ORB_SITE" --tag`), with
`ORB_SITE: ${{ vars.ORB_SITE || 'theorb.studio' }}`. Changes: `publish_shelf.py` stops posting
vendored rows (Q1; it reports them as `orb-apps publishes this`), and reads the container bytes
from the run's `signed-embeds` artifact via a new `--shelf DIR` (no committed file to `git show`).
`test` mode runs `--dry-run` only. Until the production site exists, greg sets `vars.ORB_SITE` =
`test.theorb.studio`.

---

## 3. orb-apps on a tag, and how gorb-os picks a new closed-app version up

### 3.1 orb-apps `build.yml`

Kept: test, build, `gh release create "$tag" ...` with the `<slug>-v<X.Y.Z>` = `version.txt`
check. Changed:

1. **SDK and gorb-os from a tag, not a release** (fixes §1.8): `sdk.txt` names a gorb-os **tag**
   that exists; the Makefile's `$(SDK)/orbsdk.py` rule builds the SDK from the `.gorb/` clone
   (`python3 apps/sdk/orbsdk.py dist` there) instead of `curl`ing a release asset. A published
   release is no longer a precondition for building closed apps.
2. **Bake in gorb-os's baker**: `make rebake` runs `tools/rebake_default.py` inside the
   `tools/bake` image built from `.gorb/` (`make -C .gorb bake-image`), `--network none`, as
   gorb-os's `BAKE_RUN` does. Then vendored themes are as reproducible as gorb-os's own.
3. **Publish** (ruling Q1): a new job `publish`, `needs: build`, tag only,
   `environment: site` (tags `*-v*`, greg approves), runs
   `python3 .sdk/orb-sdk-*/orbsdk.py publish --site "$ORB_SITE" apps/$slug/build/$slug.orbapp`
   with `ORB_SITE_TOKEN` from that environment, and `gh release upload "$tag" $slug-site.txt`
   (the site's answer as `orbsdk.py publish` printed it, token redacted). `published`,
   `duplicate`/`already published` and `queued for review` pass; anything else fails the job.
   The `build` job's `permissions: contents: write` stays only on the release step (split it into
   its own job so the test/bake job runs with `contents: read`).

### 3.2 The pin (gorb-os `tools/orb-manager/apps/vendored.json`, format 2)

```json
{"slug": "radar", "version": "v1.9.6",
 "sha256": "<sha256 of the UNSIGNED radar.orbapp, as today>",
 "release": "radar-v1.9.6", "commit": "<orb-apps commit the tag names>",
 "mirror": "radar-v1.9.6.orbapp",
 "notices": {"mirror": "radar-v1.9.6-NOTICES.txt", "sha256": "<hex>"},
 "editor_modules": ["<module file names the container's editor region carries>"],
 "licence": "proprietary, free to use with gorb-os", "os_min": "v1.9.0"}
```

`source` becomes derived (`gregtakacs/orb-apps <release> (<commit[:7]>)`) for `NOTICE.txt`.
`themes/vendored.json` rows gain `release` and `mirror` the same way. `editor_modules` is new so
`check_closed_paths.py` keeps working with no committed container (§4.2).

### 3.3 The credential to read the private release

`ORB_APPS_READ`: a **fine-grained personal access token**, resource owner `gregtakacs`,
repository access **only `gregtakacs/orb-apps`**, permission **Contents: Read-only** (release
assets of a private repo are read with contents read; Metadata: read is implied). Lives as an
**environment secret in gorb-os's `vendor` environment**, read by exactly one job of exactly one
workflow (`vendor.yml`). It never reaches `release.yml`, `ci.yml` or any PR. Leak impact: read
access to closed source; no write anywhere. Expiry: set one (GitHub requires it for fine-grained
tokens unless the account allows none) and note the date in RELEASING.md. A GitHub App with
contents:read on orb-apps is the no-expiry alternative (§13 Q5).

### 3.4 `vendor.yml` — the mirror (new, gorb-os)

`workflow_dispatch`, input `tag` (e.g. `radar-v1.9.6`, validated against
`^[a-z][a-z0-9_]*-v[0-9]+\.[0-9]+\.[0-9]+$` in an env var, never interpolated into `run:`),
`environment: vendor` (branch `main` only, greg approves). Job 1 (`contents: read`, has
`ORB_APPS_READ`): `gh release download -R gregtakacs/orb-apps "$TAG"`; require
`<slug>-site.txt` to show `published`/`duplicate`/`queued` (so the shelf never carries a version
the site refused — vendor-pipeline §7's "a vendored version should always be on the site first");
run `vendor_app.py` into a scratch `--root` (all of §4 of vendored-shelf: unsigned, parses, slug
and stamp, not an in-tree slug, version higher than the current row when bytes differ); upload
the files as an artifact. Job 2 (`contents: write`, **no** token): attach them to the
**prerelease `vendored-shelf`** as `<slug>-<ver>.orbapp`, `<slug>-<ver>-scope.orbtheme`,
`<slug>-<ver>-NOTICES.txt`; an existing name with different bytes is refused, never clobbered;
print the pin row into the job summary.

Why a public mirror: CI on every PR (forks included), the release run and outside
contributors' `make embeds` all need the vendored bytes, and none of them should hold a token to
a private repo. The bytes are distributed publicly inside every Orb Manager anyway and are on the
site; the licence ("free to use with gorb-os") permits it. Integrity rests on the sha256 in the
reviewed, committed pin, not on who can edit the prerelease. The site's pull skips prereleases
(`pickLatest`: `if (raw.draft === true || raw.prerelease === true) continue`), and one
long-lived prerelease never pushes real releases off the first page of `?per_page=`.

### 3.5 A radar change, start to finish

1. Change radar in orb-apps, bump `apps/radar/version.txt` to v1.9.6, merge to main.
2. `git tag radar-v1.9.6 && git push origin radar-v1.9.6` → build.yml: test, bake, private
   release, greg approves `site` → published to `vars.ORB_SITE`.
3. gorb-os Actions → vendor → `radar-v1.9.6` → greg approves `vendor` → mirrored.
4. gorb-os branch: `python3 tools/vendor_app.py --fetch radar-v1.9.6` (downloads from the public
   mirror, re-checks, writes both pin rows, leaves no file in a tracked path) → PR → CI fetches
   by the new pin, runs every suite → merge.
5. The next gorb-os tag ships radar v1.9.6 inside Orb Manager, release-signed. Site users had it
   since step 2 (they may lag by design, vendor-pipeline §7).

---

## 4. Replacing each committed binary, and what reads it today

### 4.1 What leaves git, and what replaces it

| Path (tracked today) | Size | Replaced by |
| --- | --- | --- |
| `tools/orb-manager/internal/firmware/bundle/orb-firmware.zip` | 1.9 MB | `firmware` job; locally `make -C tools/orb-manager firmware` (after `idf.py build`, exists) or `make embeds` fetching the reference release's file |
| `tools/orb-manager/apps/{clock,flights,news}.orbapp` | | `make apps` (`make_factory_apps.py`, exists), clang 21 |
| `tools/orb-manager/apps/{radar,weather,pomodoro,color_picker}.orbapp` | 2.9 MB (all 7) | pin rows + `vendor_app.py --fetch-pinned` from `vendored-shelf` |
| `tools/orb-manager/themes/{skeleton,flights-scope,news-scope}.orbtheme` | | `make rebake-shelf` (baker image), or bake-or-reuse |
| `tools/orb-manager/themes/{radar,weather,pomodoro}-scope.orbtheme` | 8.0 MB (all 6) | `themes/vendored.json` rows + the mirror |

`vendored.json` and `themes/vendored.json` stay committed. The embed paths keep their names (so
`//go:embed apps/*.orbapp themes/*.orbtheme` in `seed.go` and `//go:embed bundle/orb-firmware.zip`
in `internal/firmware/firmware.go` do not change) and become gitignored. A build with them empty
fails at `go build` with "pattern ... no matching files found"; the `manager`, `test` and
`release` targets get a one-line precheck that says `run make embeds` instead.

History keeps the old blobs; nothing is rewritten.

### 4.2 Tools and tests that read the committed files (from `grep`, not exhaustive per test)

- `make_factory_apps.py --check`: byte-compared the build with the committed file. Now it holds
  the built file to a **second build** in a temp dir (the reproducibility claim the comparison
  existed for) and the vendored files to their rows; still refuses a stray `.orbapp` no source or
  row explains.
- `rebake_shelf.py --check` and `make_default_theme.py --check`: run over the embed paths after
  `make embeds`; `ci.yml`'s `apps` job gets `make embeds` first.
- `check_app_versions.py`: §4.3.
- `check_closed_paths.py`: its fourth rule read editor module names "out of the committed
  containers"; it reads `editor_modules` from the pin rows instead, and `vendor_app.py` holds the
  row to the container's real region whenever it fetches. History mode is unchanged for old
  commits (they still carry containers; the reader falls back to them when a row has no field).
- `publish_shelf.py`: `--shelf DIR` (§2.7), vendored rows skipped.
- `release_bundle_check.py --stamp-check` (A21.2) and `make firmware-check`: retired — there is no
  committed bundle to be stale. `release-check.yml`'s second job becomes: download the published
  firmware zip, `verify-bundle`, and check its stamp commit equals the tag's commit.
- Go: `TestBuiltInBundleIsUsable`/`IsReleasable`, `vendored_test.go`, `extract_test.go`,
  `firmware_sig_test.go`, `seed`/`library` tests read the embeds: unchanged, but they now need
  `make embeds` (locally) or the `embeds` artifact (CI). `IsReleasable`'s version clause already
  only bites with `ORB_RELEASE_VERSION` set, so a dev bundle fetched from an older release passes.
- Python host suites that read the shelf (`host_vendored_shelf_test.py`,
  `host_release_bundle_test.py`, `host_publish_shelf_test.py`, `host_orbelems_test.py`,
  `host_news_wasm_test.py`, `host_code_boot_test.py`), `tools/bake/bake_drift.py`,
  `tools/bench/make_kit.sh`, `docs/specs/k1-5-verify.sh`, `k1-5-workflow-check.py`: each step in
  §12 that touches them names the change; the default is "run after `make embeds`".

### 4.3 Ruling 39 without committed bytes

The rule stays: bytes changed since the last release ⇒ version strictly higher. The **reference
release** is the newest `vX.Y.Z` release tag reachable from HEAD (today's rule). Its bytes come
from, in order: `orb-shelf-<ref>.zip` on that release (verified against its signed sums), else
`git show <ref>:tools/orb-manager/apps/<slug>.orbapp` (every tag before the switch). Bodies under
trailers are compared, as today. The **firmware** reference becomes source-based: if any firmware
source path (the path set `release_bundle_check.py` already uses for its stamp gate) differs
between `<ref>` and HEAD, `version.txt` must be strictly higher; a `-N` tag reuses the firmware
(§2.3), so it never ships new firmware bytes under an old version.

### 4.4 The CI bake-drift job

Its question ("does CI bake what DOCKER-BOY committed?") disappears with the committed themes.
It becomes the `shelf` job of `ci.yml` (the same steps as release's §2.4, the same baker cache),
and its proof becomes: bake twice in the baker and run `bake_drift.py` between the two (stamps
aside), plus, when the reference release carries `orb-shelf-*.zip`, against that. `make
rebake-shelf-check` stays.

---

## 5. Guards: no built binary in a tracked path, ever

- **`.gitignore`** gains the embed paths and `dist/`.
- **New `tools/check_no_binaries.py`** (stdlib), run from `make check-closed`, the pre-push hook
  (`tools/git-hooks/pre-push`, next to `check_closed_paths.py`, with the same `--range` logic) and
  `ci.yml`'s closed-path step: refuses any tracked or about-to-be-added file named `*.orbapp`,
  `*.orbtheme`, `orb-firmware*.zip`, `*.elf`, or any file that parses as an orbapp/orbtheme
  container or an ESP image (magic bytes), outside an allow-list of fixture directories
  (`tests/fixtures/`, `apps/*/editor/_fixtures/`, `tools/orb-manager/testdata/`; the list is in
  the tool, reviewed like code). History mode covers only commits after the cutover commit, which
  it names as a constant: the `.gitignore` rule that commit added (`CUTOVER_MARKER`), not its hash,
  so a rebase or a squash-merge cannot move it. *(Tools slice: `tools/orb-manager/testdata/` holds
  two Go test containers and joined the list; `tools/orb-manager/lonely/lonely.bin`, the hub's
  embedded lonely image built from `lonely/`, is an ESP image the tool lists as a named, reviewed
  exception — it is not one of §4.1's fourteen, and retiring it is its own decision.)*
- **`git add -f` is the only way past `.gitignore`**; the check catches that.
- **`make_trusted_keys.py --check`** (exists) refuses a committed `main/sign/orb_trusted_keys.c`
  that does not match `keys/`, so a bench key list (§11.3) cannot ship; `preflight` and the IDF
  build both run it.
- **The release only ever uses its own build**: no release job reads an embed path from the
  checkout; `preflight` asserts they are absent after checkout (`test ! -e` and `git ls-files`
  empty for them), and `build` overwrites them only from the run's own artifacts, digest-held.

---

## 6. The site side (orb-os-net, read-only in this phase)

- **The pull** (`src/lib/release-pull.ts`, `release-puller.ts`): already pulls daily and on the
  admin button, takes only the newest non-draft non-prerelease release, verifies
  `sha256sums.txt.sig` against `ORB_RELEASE_KEYS_FILE` before anything else, mirrors every file
  or refuses the whole release. The local-folder source (`release-local.ts`,
  `$ORB_RELEASE_LOCAL_DIR/<tag>/`) runs the same checks. Drafts and prereleases are never seen.
- **Needed: one site change.** The pull refuses a name it has no place for (line ~234: "an
  unrecognised file is refused"); `orb-shelf-<tag>.zip` must be accepted as a kind kept and not
  read (as `orb-firmware-*` was first), else **every new release is refused whole**. This must be
  deployed on the beta before the first real release (§9 order).
- **Recommended: a pull-mode setting** (new; proposed name `ORB_RELEASE_PULL=daily|manual`,
  default `daily`). Today the timer runs on every site where `ORB_SWEEP` is not `off`. Once mirrored,
  a release's firmware is "the newest" both the browser installer and `POST /api/me/orbs/work`
  offer. **Ruled (Q4): every site pulls by hand, beta included; the local-folder source stays for prototyping.** (Was: the beta keeps the daily auto-pull (only published, signed, approved releases
  ever reach it, and that is what the beta is for); **production is `manual`** — an admin click.
- **Precondition to confirm** (not readable from here): both sites' `ORB_RELEASE_KEYS_FILE` lists
  `keys/release/release-2026.pem` and `release-2026-next.pem`.

## 6a. Outside developers: unaffected

They build with the SDK, run `orbsdk.py publish` with their own app or developer token from their
own CI (or upload on `/dev`), go through `ingestRelease()`, review, and the site's app-key
signing at go-live (`src/lib/review.ts`). Nothing in this design touches that path, the site's app
key, or `keys/app/`. They benefit from one thing: `make embeds` lets a contributor build Orb
Manager with no private access (§11.4). Phase 2 OIDC trusted publishing (ruling Q3) is later and
also unaffected.

---

## 7. The end-to-end proof, before anything is released

The rule: **no test artifact is ever signed by a key a real orb trusts, and no test release is
ever non-draft.** Real orbs (Bronze among them, on the beta) trust only `keys/release/` and
`keys/app/` ids.

### 7.1 Test tags

`test-<version.txt>-<N>` (e.g. `test-v1.9.14-1`), pushed by greg; covered by the tag ruleset and
by `release-signing`'s deployment rule. The whole workflow runs: preflight, firmware, shelf,
sign-embeds, build, windows, macos (real Azure/Apple signing; harmless and it is the proof those
secrets still work), draft, seal, go-live **up to but not including the flip**, apps `--dry-run`.
Signing uses `TEST-ONLY-release-a.pem` and verifies against `tests/fixtures/keys/trusted`, so
every test firmware and app is `UNSIGNED` to a real orb (docs/signing.md: a record from a key the
orb does not trust counts as unsigned; Wi-Fi firmware updates refuse it — K1 bench step 4). The
draft is named `test-…`, held to its sums by `release_assets_check.py --release`, its files kept
as a run artifact (3 days), and then deleted by the run.

### 7.2 The real key, proven without signing anything shippable

In `test` mode `sign-embeds` also runs the **probe**: decode the real secret, check its id is one
of `keys/release/`'s, `orbsign.py sign-sums --tag "probe-$GITHUB_RUN_ID"` over a one-line file
`probe`, `verify-sums --keys-dir keys`, delete both. A sums signature over the word "probe" bound
to a tag no release has is useless to anyone. This proves the secret exists, decodes, is the right
key, and is deleted — in the hardened job, behind the approval.

### 7.3 What proves what

| Proof | Proves | Where |
| --- | --- | --- |
| hostile-case fixtures (§10) as `tools/host_*_test.py` + `check_workflows.py` | every refusal, in words | `ci.yml`, any PR |
| `workflow_dispatch` (`dry`) | builds, packs, embeds, no secret path | Actions |
| `test-v1.9.14-1` | the whole run, both signing jobs' plumbing, the real key (probe), Azure/Apple, draft/seal/check, apps dry-run, the -N reuse branch (push `test-v1.9.14-2` after) | Actions, draft deleted |
| test artifact → `ORB_RELEASE_LOCAL_DIR` on a **scratch** orb-os-net (local dev instance, its own DB, `ORB_RELEASE_KEYS_FILE` = the TEST-ONLY release public key) | the site accepts the layout, the `.sig`, `orb-shelf-*.zip`, the runtimes zip | DOCKER-BOY, never the beta |
| orb-apps first real tag re-releasing an unchanged version (§9 step 5) | orb-apps CI, the site door with orb-apps' token: the beta answers `duplicate`, nothing changes | beta, harmless |
| bench orb with a bench key list (§11.3) ← test firmware over Wi-Fi | the signed bundle installs and boots | bench only |

**Only the first real release proves:** a real-key signature over real artifacts verified by a
real orb; `go-live`'s flip and the re-check of a published release; the beta's daily pull of it;
gorb-os's `ORB_SITE_TOKEN` against the site (its first raised shelf app). The first real release
is therefore v1.9.14 itself, published by greg's `seal` approval after the test runs are green.

---

## 8. Secrets, environments and settings greg sets (never Claude)

Run from a gorb-os checkout; `gh` reads the value from stdin or a hidden prompt.

```sh
# 1. environments (Settings → Environments → New environment, or):
gh api -X PUT repos/gregtakacs/gorb-os/environments/release-signing \
  -F 'reviewers[][type]=User' -F "reviewers[][id]=$(gh api users/gregtakacs -q .id)" \
  -F prevent_self_review=false -F can_admins_bypass=false -F 'deployment_branch_policy[protected_branches]=false' \
  -F 'deployment_branch_policy[custom_branch_policies]=true'
gh api -X POST repos/gregtakacs/gorb-os/environments/release-signing/deployment-branch-policies -f name='v*' -f type=tag
gh api -X POST repos/gregtakacs/gorb-os/environments/release-signing/deployment-branch-policies -f name='test-v*' -f type=tag
#    the same for `site` (tags v* only) and `vendor` (branch main only: -f name=main -f type=branch)
# 2. secrets
base64 -w0 release.pem | gh secret set --env release-signing ORB_RELEASE_SIGNING_KEY
gh secret set --env vendor ORB_APPS_READ          # paste the fine-grained token
gh secret set --env site ORB_SITE_TOKEN           # the /dev developer token
gh variable set ORB_SITE --body test.theorb.studio
# orb-apps: environment `site`, tag policy '*-v*', reviewer greg, then
gh secret set -R gregtakacs/orb-apps --env site ORB_SITE_TOKEN
gh variable set -R gregtakacs/orb-apps ORB_SITE --body test.theorb.studio
```

UI equivalents: Settings → Environments → `release-signing` → Required reviewers: gregtakacs;
"Allow administrators to bypass configured protection rules": **off**; Deployment branches and
tags: "Selected branches and tags" → Add rule → Tag → `v*`, then `test-v*`. Settings → Rules →
the existing ruleset "Release tags: owner only": add `test-v*` and `vendored-shelf` to its target.
Settings → Actions → General: "Fork pull request workflows from outside collaborators: Require
approval for all outside collaborators"; "Workflow permissions: Read repository contents"
(default `GITHUB_TOKEN` read-only; jobs that write ask for it). The `release` environment keeps
its Apple/Azure secrets, gets the same "no admin bypass" and its rules narrowed to tags `v*` and
`test-v*` (RELEASING.md says it allows `main` too; `main` is no longer needed once
`workflow_dispatch` signs nothing).

After setting: `gh secret list --env release-signing` (names only) and one `test-v*` run (§7).

**After the key is in GitHub**, the copy on greg's laptop (memory: "release key on greg laptop")
moves to offline storage only; DOCKER-BOY holds no release key (§11.2).

---

## 9. Migration, in order

1. **Approve this design.**
2. **orb-os-net**: the `orb-shelf-*` pull change and `ORB_RELEASE_PULL` (§6), deployed on the beta.
3. **orb-apps**: merge `fix/v195-blurbs` (and what it carries) into `main`; `sdk.txt` → the
   gorb-os tag `v1.9.13-2` (exists) with the build-SDK-from-clone change; bake in the baker;
   split jobs; add `publish`. Locally first: `make check-vendored GORB=<gorb-os worktree>` says
   whether the CI build reproduces the v1.9.5 pins byte for byte.
4. **gorb-os, one PR on `main`** (the steps of §12, in order): workflow hygiene, tools, `make
   embeds`, `vendor.yml`, `ci.yml`, `release.yml` + `release-seal.yml`, then the commit that
   `git rm --cached`s the binaries and adds `.gitignore` + the no-binaries guard (last, so nothing
   reads a file that is gone).
5. **orb-apps tags** `radar-v1.9.5`, `weather-v1.9.5`, `pomodoro-v1.9.5`, `color_picker-v1.9.5`
   if step 3 reproduced the pins (the beta answers `duplicate`), else bump to v1.9.6 and tag those.
   Then gorb-os Actions → vendor for each, and a pin PR (format 2 rows).
6. **Greg sets §8.**
7. **E2E** (§7): dispatch run, `test-v1.9.14-1`, `test-v1.9.14-2`, the scratch-site pull, the
   bench Wi-Fi update.
8. **release/v1.9.14**: merge `main` into it, bump `version.txt` to `v1.9.14`, notes in
   `docs/releases/v1.9.14.md`; tag `v1.9.14`; approve; it publishes.

**v1.9.13-2**: leave the tag where it is, unreleased (deleting or moving a pushed tag rewrites
public history; greg's call, §13 Q6). Its commit carries the last committed signed bundle;
nothing builds from it again. **v1.9.13 never ships on its own**: v1.9.14 contains it (release/v1.9.14
merged release/v1.9.13) plus the OTA memory fix and the wake channel. Both v1.9.13 notes files
fold into v1.9.14's via `release_notes.sh` ("tags since the last published release").

---

## 10. Hostile cases (acceptance items; each a test or a run that must fail in words)

| Case | Refused by | Words (shape) |
| --- | --- | --- |
| a pin whose download's sha256 differs | `vendor_app.py --fetch-pinned` (shelf job, CI, `make embeds`) | `radar-v1.9.6.orbapp: sha256 <got> is not the pin's <want>` |
| a tag that does not match `version.txt` | `preflight` | `tag v1.9.15 is not the OS version in version.txt (v1.9.14), nor v1.9.14-N` |
| a vendored file whose header disagrees with its pin | `vendored_apps` checks after fetch | today's stamp-mismatch line (re-vendor) |
| signing attempted outside `release-signing` or on a branch | the environment's tag rule (GitHub never hands the secret); `check_workflows.py` refuses a key reference in any other job; "The key is in the environment" step fails in words if it runs without it | `ORB_RELEASE_SIGNING_KEY is not set in the release-signing environment` |
| a fork PR touching the workflow | GitHub gives fork PRs no secrets and no environment; `pull_request` (not `pull_request_target`) only; outside-collaborator approval; `check_workflows.py` in CI | the PR's checks fail on the policy |
| a key that is not one of `keys/release/`'s ids | the key-id loop in `sign-embeds`/`seal` | `the signing key (<id>) is not one of the ids in keys/release/` |
| a missing secret | same step | as above |
| a release asset changed between sign and publish | `go-live`'s `release_assets_check.py --release` before and after the flip, `release-check.yml` on `published`, the site's pull | `the draft of vX does not match its sha256sums.txt`; post-flip → back to draft |
| a test tag trying to publish | `go-live` never flips in `test` mode; test signatures are TEST-ONLY | — |
| a built binary committed (`git add -f`) | `check_no_binaries.py` in pre-push and CI | `tools/orb-manager/apps/clock.orbapp: a built shelf app in a tracked path` |
| a bench key list committed | `make_trusted_keys.py --check` | today's mismatch line |
| an unpinned action / `pip install` in a signing job | `check_workflows.py` | names file, job, step |
| the mirror asset deleted or replaced | `--check-pins` (preflight) and the sha pin | `vendored-shelf lacks radar-v1.9.6.orbapp` |
| a `-N` tag whose base release's sums `.sig` fails | `firmware` reuse branch | `verify-sums` failure, no rebuild fallback |
| a `vendor.yml` input that is not `<slug>-vX.Y.Z` | the regex, before any download | `not an orb-apps release tag` |

---

## 11. Local development on DOCKER-BOY or the laptop (owner addition, 2026-11-29)

Builds that are never committed and never shipped, for fast iteration. **Built around a released
Orb Manager**, which already takes files from disk: Library → the file door (`#lib-file`,
`accept=".orbapp"`, `web/index.html:363-372`) imports an `.orbapp` into the hub's library and its
row's Install sends it to a board like any shelf app; Flash firmware → "A file from this computer"
(`#ob-fwfile`, `accept=".zip,.bin"`, `web/index.html:179`; `web/app.js` posts it to
`/api/firmware` with `allow_foreign`) flashes a bundle zip or whole-flash `.bin`.

### 11.1 One command

New root target **`make dev`** (wraps existing pieces; outputs only under gitignored `dist/dev/`):

```sh
make dev                                  # idf.py build + pack firmware, build in-tree apps
make dev APP=clock                        # one app only
make dev SIGN_KEY=~/orb-dev/dev-release.pem [APP_KEY=~/orb-dev/dev-app.pem]
```

It runs `idf.py build` (when IDF is exported), `packaging/orb-firmware.sh "$(cat version.txt)"
dist/dev/firmware build`, `python3 tools/make_factory_apps.py` into `dist/dev/apps/` (a new
`--out DIR`; today it writes the embed path), and, with `SIGN_KEY`/`APP_KEY`, `tools/orbsign.py
sign-bundle --key "$SIGN_KEY"` and `sign-app --key "$APP_KEY"` — **orbsign.py stays the one signer**;
the key path is an argument, never a repo path (the target refuses a key path inside the repo).
Closed apps build the same way in orb-apps (`make pack APP=radar`), signed with the same
`orbsign.py` from the gorb-os checkout. Each output's name carries `-dev` and the git describe.

### 11.2 Which key for dev builds — recommendation

| Signature state | Cable flash (Orb Manager, `idf.py flash`, `serflash.sh`) | Wi-Fi firmware update | App install over Wi-Fi |
| --- | --- | --- | --- |
| release key (`release-2026`) | boots | installs (strictly newer; older/same needs the knob) | `SIGNED` (release role is a shelf app's role) |
| next key (`release-2026-next`) | boots | installs — **it is trusted by every orb** | `SIGNED` |
| unsigned | boots (the cable path does not check, K1 decision 1) | **refused** (403, K1 bench step 4) | only in developer mode (`UNSIGNED_DEV`) |
| a key the orb does not trust | boots | **refused**, as unsigned | counts as unsigned → developer mode only |
| a key the orb trusts, but the signature fails | — | refused (`TAMPERED`) | refused, developer mode or not |

**Ruled (Q8, 2026-11-29): dev builds are signed with the release keys** on DOCKER-BOY and the
laptop, so a test build installs on any orb without developer mode. The key file stays outside the
repo (DOCKER-BOY: under `~/docker/secrets/`, mode 600), is passed as `SIGN_KEY=<path>` to `make dev`,
is read only by `tools/orbsign.py` on that host, and is never printed or committed. `make dev`
refuses a key path inside the repository and a key whose id is not one of `keys/release/`'s. No
personal dev key, no bench key list. What keeps a release-signed dev build from going further than
the machine and the orbs it was put on: outputs only under gitignored `dist/dev/`, the no-binaries
guard (§5) in pre-push and CI, and a release that only ever embeds its own CI build (§5). Every
`make dev` output name carries `-dev-<git describe>` so a file on an orb is recognisable as one.

### 11.3 Flashing and installing

- **Firmware by cable**: Orb Manager → Flash firmware → A file from this computer →
  `dist/dev/firmware/orb-firmware-*.zip`; or `idf.py flash`; or `tools/serflash.sh` (app slot only,
  checks `.orb-target`).
- **Firmware over the LAN**: a release-signed `make dev` bundle installs on any orb like a release
  (strictly newer goes without the knob; same or older needs the knob press).
- **Apps**: Orb Manager → Library → import `dist/dev/apps/<slug>.orbapp` → Install. A re-import of
  the same slug replaces the row on the press (library.go). Release-signed apps need no developer
  mode; an unsigned `make dev` (no `SIGN_KEY`) app still needs it.

### 11.4 When a locally built Orb Manager is genuinely needed (testing Orb Manager itself)

`make embeds` (new, root) fills the gitignored embed paths:
- firmware: from `build/` if a current `idf.py build` is there (`make -C tools/orb-manager
  firmware`, exists), else the reference release's `orb-firmware-*.zip`, verified against its
  signed sums;
- in-tree apps: `make apps`; vendored apps and themes: `vendor_app.py --fetch-pinned` from the
  public mirror;
- in-tree themes: `make rebake-shelf` when Docker is there, else from the reference release's
  `orb-shelf-*.zip` (verified), with a printed note that they are the released bakes.
Then `make -C tools/orb-manager manager` (or `run`). `EMBED_FROM=dist/dev` makes it take the
local `make dev` outputs instead. CI's `ci.yml` runs the same `make embeds` (with its own
firmware build as the source), so dev and CI share one path. Nothing in this needs a token.

---

## 12. Steps

Each step: one branch commit (or a small PR), reviewable alone. "full" = `make check` plus
`make -C tools/orb-manager check`.

| # | Repo | What | Files | Acceptance |
| --- | --- | --- | --- | --- |
| S1 | gorb-os | Pin every action by SHA; `check_workflows.py` + its host test; run it in ci.yml | `.github/workflows/*.yml`, `tools/check_workflows.py`, `tools/host_check_workflows_test.py` | the test's fixtures: unpinned `uses`, key in a third job, pip in a signing job → refused; real workflows pass |
| S2 | gorb-os | Pin format 2, `vendored_apps.py --check-pins`, `editor_modules`; `check_closed_paths.py` reads the row | `tools/vendored_apps.py`, `tools/check_closed_paths.py`, both manifests, `host_vendored_shelf_test.py` | rows round-trip; closed-path history mode unchanged on old commits; full |
| S3 | gorb-os | `vendor_app.py --fetch` / `--fetch-pinned`; `make embeds`; `make_factory_apps.py --out` | `tools/vendor_app.py`, `Makefile`, `tools/make_factory_apps.py` | sha-mismatch / header-mismatch fixtures refused; `make embeds` in a fresh clone with no token builds `make -C tools/orb-manager check` green |
| S4 | gorb-os | `vendor.yml` + the `vendored-shelf` prerelease | `.github/workflows/vendor.yml` | bad input refused before download; existing name with other bytes refused (run against a fixture with `--dry-run`) |
| S5 | gorb-os | Ruling 39 rewrite (§4.3); retire A21.2; release-check.yml skips prereleases, new stamp job | `tools/check_app_versions.py`, `tools/release_bundle_check.py`, `release-check.yml`, tests | changed-bytes-same-version fixture refused via orb-shelf and via git-history reference |
| S6 | gorb-os | `make_factory_apps.py --check` / `rebake_shelf.py --check` over embeds; ci.yml `shelf` job replaces `bake-drift`; `hub` and `firmware` jobs take the `embeds` artifact | `Makefile`, `ci.yml`, tools | ci.yml green on a PR from a branch with the binaries still committed, then without |
| S7 | gorb-os | `publish_shelf.py`: skip vendored rows (Q1), `--shelf DIR` | `tools/publish_shelf.py`, `host_publish_shelf_test.py` | vendored rows reported, never posted |
| S8 | gorb-os | release.yml rewrite (§2), `release-seal.yml`, notarize.yml stops touching sums | the three workflows, `RELEASING.md` | `check_workflows.py`; `actionlint` if available (not verified installed); a dispatch run green |
| S9 | gorb-os | `make dev` (§11) and the bench-key restore | `Makefile`, `BUILDING.md` | `make dev SIGN_KEY=tests/fixtures/keys/private/TEST-ONLY-release-a.pem` → `dist/dev/` only, `git status` clean; a key path in the repo refused |
| S10 | gorb-os | `check_no_binaries.py`, pre-push, `.gitignore`, `git rm --cached` of the 14 files, docs (RELEASING, BUILDING, vendored-shelf amendment) | as named | the guard's fixtures; `git ls-files` shows no built binary; full |
| S11 | orb-apps | merge v1.9.5 line; SDK from tag clone; bake in baker; split jobs; `publish` job | `Makefile`, `sdk.txt`, `build.yml`, `tools/rebake_default.py` | `make check check-vendored GORB=...` green; a branch push builds |
| S12 | orb-os-net | `orb-shelf-*` accepted (kept, not read); `ORB_RELEASE_PULL` | `src/lib/release-pull.ts`, `release-puller.ts`, tests | a fixture release with the asset is taken; an unknown name still refused |
| S13 | — | §7 E2E, then §9 step 8 | — | §7.3 table, every row ticked with its run link |

---

## 13. Owner questions (each with my pick; the design proceeds on the pick)

1. **Which environment holds `ORB_RELEASE_SIGNING_KEY`?** You chose a GitHub environment secret
   "in the `release` environment". (a) `release`, as you said; (b) **picked: a dedicated
   `release-signing` environment** with the same protections. Why: `release` is also used by the
   `windows` job, which runs the third-party `azure/artifact-signing-action`, and by `macos`;
   GitHub's hardening guide warns a compromised action can reach the secrets available to its job,
   and environment secrets are available only to jobs that name that environment. With (b) the only
   jobs that can ever see the key are the two that run nothing but `orbsign.py`. Cost: one more
   approval click per release. Everything else about your pick (secret, not Key Vault; tag-only;
   your approval; no installs; SHA pins) is unchanged.
2. **Publish: you press Publish, or your approval publishes?** **Picked: your approval of `seal`
   publishes** (§2.6). The draft stays readable before you approve.
3. **The `orb-shelf-<tag>.zip` asset** (needs the one site change): **picked: yes.** Without it,
   ruling 39 and bake-or-reuse need a rebuild of the previous tag, and contributors need Docker to
   build Orb Manager.
4. **Beta auto-pull**: **picked: beta keeps daily auto-pull of published releases; production
   `manual`** (new `ORB_RELEASE_PULL`).
5. **orb-apps read credential**: (a) **picked: fine-grained PAT, contents:read on orb-apps only**,
   expiry noted; (b) a GitHub App (no expiry, more setup).
6. **v1.9.13-2**: **picked: leave the tag, never release it**; first CI release is v1.9.14.
7. **`ORB_SITE_TOKEN` scope**: ruling 57's one developer token can publish every app you own,
   closed ones included, without review. (a) **picked: keep the developer token, in environment
   `site` with your approval**; (b) three `publish:<slug>` app tokens (clock, flights, news) so a
   leak from the public repo cannot publish a closed app. OIDC (Q3, phase 2) retires both.
8. **Dev key**: **picked: a personal dev keypair + bench key lists; the release and next keys
   never on a dev machine** (§11.2).
9. **The cryptography for signing jobs**: (a) **picked: the IDF image pinned by digest** (already
   trusted to build the firmware, carries `cryptography`); (b) a stdlib-only RSA-PSS signer in
   `orbsign.py` (no dependency at all, but our own crypto code).
10. **`-N` tags reuse the published base firmware** rather than rebuilding: **picked: yes** (ruling
    39); with no published base they build.

## Owner rulings (greg, 2026-11-29)

- §13 picks accepted as written, except:
- **Q4: every site pulls by hand.** No daily auto-pull on the beta either: `ORB_RELEASE_PULL=manual` (or the
  sweep's release pull switched off) on both sites; a release reaches a site only by the admin's "Pull this release".
  **The local-folder source stays** (`ORB_RELEASE_LOCAL_DIR`, the admin page's local release folder): a release built
  on DOCKER-BOY can still be put in that folder and pulled onto a site for quick prototyping, checked exactly as a
  GitHub pull (sums signature, every file's digest). It is a site-side prototyping door, not a release: nothing in it
  is committed or published.
- **Q5: a fine-grained personal access token** (read-only, orb-apps only, contents only) in the `vendor` environment as
  `ORB_APPS_READ`; greg renews it before it expires (at most a year) and the vendor run fails in words when it has.
- **Q8: dev builds are signed with the release keys** on DOCKER-BOY and the laptop, so test builds install on any
  orb without developer mode ("I don't want to swap to dev mode myself for testing"). §11's personal dev key and
  bench key lists are dropped. The release key therefore lives in three places: the `release-signing` environment,
  DOCKER-BOY (`~/docker/secrets/`, mode 600, host-only use by `tools/orbsign.py`, never printed or committed) and
  the laptop. Local outputs still go only to the gitignored `dist/dev/` and are never committed or shipped (the
  no-binaries guard), so a release-signed dev build exists only on the machine and the orbs it was put on.

---

## 14. Implementation contract (the names the slices build to)

Fixed before the build so the tool slice and the workflow slice can be built in parallel. A slice
that finds one of these wrong fixes it here in the same branch and says so.

**Paths.** Gitignored embed paths: `tools/orb-manager/apps/*.orbapp`,
`tools/orb-manager/themes/*.orbtheme`, `tools/orb-manager/internal/firmware/bundle/orb-firmware.zip`;
local outputs `dist/`. Committed pins: `tools/orb-manager/apps/vendored.json`,
`tools/orb-manager/themes/vendored.json` (format 2, §3.2).

**Mirror.** Release tag `vendored-shelf` on `gregtakacs/gorb-os` (a prerelease). Asset names
`<slug>-<ver>.orbapp`, `<slug>-<ver>-scope.orbtheme`, `<slug>-<ver>-NOTICES.txt`. Base URL
`https://github.com/gregtakacs/gorb-os/releases/download/vendored-shelf/`. `ORB_VENDOR_MIRROR`
overrides it with another https base or a local directory (tests, the bootstrap).

**Tools (all `python3`, stdlib unless they already import more).**

| Command | Does | Exit |
| --- | --- | --- |
| `tools/vendor_app.py --fetch <slug>-vX.Y.Z [--commit SHA] [--mirror SRC]` | downloads that app (+ its theme and notices) from the mirror, runs every vendored check, writes/updates its rows in both manifests (format 2) and the files into the gitignored embed paths, writes no other file in a tracked path. `--commit` names the orb-apps commit (the mirror cannot know it; a re-fetch of the release a row already pins keeps its commit) | 0 ok, 1 refused, 2 usage |
| `tools/vendor_app.py PATH.orbapp --commit SHA [--release TAG] [--notices PATH] [--theme PATH ...] [--root DIR]` | pins a local build (vendor.yml's scratch `--root` run): every check, rows written; `--release` must equal `<slug>-<the container's version>` | same |
| `tools/vendor_app.py --fetch-pinned [--mirror SRC] [--dest-root DIR]` | every row of both manifests → its file in the embed paths (or under DIR), sha256 held to the row, all vendored checks | same |
| `tools/vendored_apps.py --check-pins [--assets FILE]` | rows well-formed (format 2); with `--assets` (a `gh release view vendored-shelf --json assets` dump) every row's mirror names are listed | same |
| `tools/make_factory_apps.py [--out DIR]` | builds the in-tree shelf apps (default: the embed path) | same |
| `tools/check_no_binaries.py [--range A..B \| --unpushed B [--remote R]] [--root DIR]` | refuses a built binary in a tracked path (§5); `--unpushed` as `check_closed_paths.py`'s, for the pre-push hook's new refs | 0/1/2 |
| `tools/check_app_versions.py [--shelf-ref DIR]` | ruling 39 (§4.3); DIR = an unpacked `orb-shelf-<ref>.zip` | 0/1 |
| `tools/publish_shelf.py --site H --tag T [--shelf DIR] [--dry-run]` | as today, vendored rows reported not posted, bytes from DIR | as today |
| `tools/orb-manager/packaging/orb-shelf.py <tag> <outdir> <apps dir> <themes dir>` and `--check <zip>` | writes/checks `orb-shelf-<tag>.zip` (files + `shelf.json`: `{format: 1, tag, apps: [{slug, file, version, stamp, sha256, body_sha256, signed}], themes: [{file, sha256}]}`); tags `vX.Y.Z[-N]` and `test-vX.Y.Z-N` | 0/1, 2 usage |
| `tools/make_embeds.py [--from DIR] [--mirror SRC] [--keys-dir DIR]` | what `make embeds` runs (§11.4); a release file is read from `ORB_RELEASE_DOWNLOAD` (https base or local dir of `<tag>/`) or GitHub's release downloads | 0/1/2 |
| `tools/make_dev.py [--app SLUG] [--sign-key PEM] [--keys-dir DIR]` | what `make dev` runs (§11.1) | 0/1/2 |
| `tools/check_workflows.py [--root DIR]` | §2.2's workflow hygiene | 0/1 |

**Make targets.** Root: `make embeds` (§11.4; `EMBED_FROM=DIR` takes local outputs: its
`firmware/orb-firmware*.zip`, `apps/<slug>[-dev-*].orbapp`, `themes/<file>`), `make dev`
(`APP=`, `SIGN_KEY=`, and `KEYS_DIR=` for the key-id check against a fixture set; §11.1),
`make check-closed` also runs `check_no_binaries.py`. `make -C tools/orb-manager firmware-check`
is retired (§4.2).

**Pins, as built.** `notices` is `null` for a release that published no NOTICES file (all four
v1.9.5 rows: orb-apps `be8a1e3` has none); `--fetch` records it when the mirror has
`<slug>-<ver>-NOTICES.txt` and says so when it does not, `--fetch-pinned` holds a pinned one to its
sha256 (it is fetched and checked, not embedded). Theme rows keep a free `source` (a theme's
provenance can say more than its tag: pomodoro's was re-baked) beside `release` and `mirror`.
Readers of an older commit's manifest (`check_closed_paths.py` history, ruling 39, `publish_shelf.py`
at a tag) accept format 1 and 2; the working tree's must be format 2.
`tools/orb-manager`: `manager`/`test`/`release` precheck the embeds and say `run make embeds`.

**Workflows.** `release.yml` jobs `preflight firmware shelf sign-embeds build windows macos draft
collect seal go-live apps`; `release-seal.yml` (`workflow_call` + `workflow_dispatch` input `tag`)
holds `collect seal go-live`; `vendor.yml`; `ci.yml` gains `shelf` (replaces `bake-drift`) and
uploads artifact `embeds` that `hub`/`firmware`/`apps` consume; `release-check.yml` skips
prereleases and non-`v*` tags. Artifact names: `firmware-unsigned`, `firmware-signed`,
`shelf-unsigned`, `signed-embeds`, `draft-assets`, `sums`, plus today's `dist-*`.

**Amendments from the workflow slice (feat/rf-workflows, 2026-11-29).** Built to the above,
with these corrections and the names the text left open:

- `release.yml` jobs are `preflight firmware shelf sign-embeds build windows macos draft seal
  apps apps-dry-run`. `seal` is one job that calls `release-seal.yml` (`uses:`), so `collect`,
  `seal` and `go-live` are defined once and show as `seal / collect` etc.; the environment
  secret reaches the called `seal` job through its own `environment: release-signing` (no
  `secrets:` is passed). The test-mode publish dry-run is its own job `apps-dry-run` with no
  environment, because `site` admits `v*` tags only and would refuse a `test-v*` run.
- Mode is derived from the tag in `release-seal.yml` too (`test-` prefix → test). A by-hand
  `release-seal`/`notarize` run must be started **from the tag** ("Use workflow from: Tags"):
  every environment admits tags only, and `collect` refuses an input that is not the run's own
  tag. A Mac still pending at Apple sets `macos.outputs.pending`, and the in-run `seal` is then
  skipped (it would otherwise seal and publish without the dmg).
- Artifacts, with layouts. `release.yml`: `reference-shelf` (preflight → shelf: the reference
  release's verified, unzipped `orb-shelf-<ref>.zip`), `firmware-base` (preflight → firmware:
  the -N base release's `orb-firmware-<os>.zip`, `sha256sums.txt`, `.sig`), `firmware-unsigned`
  / `firmware-signed` (the zip at the artifact root), `shelf-unsigned` (`apps/*.orbapp`,
  `themes/*.orbtheme`), `signed-embeds` (`apps/`, `themes/`, `internal/firmware/bundle/
  orb-firmware.zip`, i.e. rooted at `tools/orb-manager/`), `dist-firmware` (from sign-embeds:
  the signed release file), `dist-shelf` (from build), `draft-assets`, `sums`. `vendor.yml`:
  `vendor-files`. `ci.yml`: `embeds` (shelf job, `apps/` + `themes/` rooted at
  `tools/orb-manager/`) and `firmware-bundle` (firmware job: `orb-firmware.zip`, downloaded into
  `tools/orb-manager/internal/firmware/bundle/`). CI places the embeds directly (download into
  the embed paths), not through `make embeds EMBED_FROM=`. The ci `firmware` job needs `shelf`
  (its host suites read the shelf) and `hub` needs `shelf` and `firmware`.
- Tool arguments as the workflows call them: `publish_shelf.py --shelf DIR` with DIR the
  directory of the signed `<slug>.orbapp` files (`signed-embeds`' `apps/`);
  `check_app_versions.py --shelf-ref DIR` with DIR the unzipped `orb-shelf-<ref>.zip`, where
  `<ref>` is the newest `vX.Y.Z` tag reachable from HEAD **other than a tag on HEAD itself** (at
  a release tag the tag is HEAD; the tool's own git-history fallback must apply the same
  exclusion); `orb-shelf.py --check` runs on the reference zip (preflight, ci) and on the draft's
  (seal), and seal verifies every `.orbapp` found in the zip at any depth;
  `vendor_app.py --fetch TAG --mirror DIR` with DIR a local directory of mirror-named files (the
  vendor run's fetch job); `vendored_apps.py --check-pins --assets FILE` with the
  `gh release view vendored-shelf --json assets` dump; `check_no_binaries.py` bare and with
  `--range` in ci.yml's guard step.
- §2.2 hygiene as built (`tools/check_workflows.py`): the signing jobs' run text may also use
  shell builtins and plain file tools (`cp mv rm mkdir cat ls basename dirname cut head tail wc
  grep sort tr cmp`), `tools/orb-manager/packaging/orb-shelf.py`, and `python -m zipfile` (seal
  reads the shelf zip); it may not `cd`, set `PATH`-like variables, write `GITHUB_ENV`/
  `GITHUB_PATH`, or hide a command in a trap. It also refuses, in every workflow, `${{ }}` inside
  `run:`, `pull_request_target`/`workflow_run`, `secrets: inherit`, a job with no
  `permissions:`, workflow-level write, and a container not pinned by digest. The key may be
  named only by `release.yml`'s `sign-embeds` and `release-seal.yml`'s `seal`.
- §2.5's trap: `trap 'rm -f …' EXIT INT TERM` would run the handler on SIGINT and then carry on
  with the script; the jobs use `trap 'rm -f …' EXIT; trap 'exit 130' INT; trap 'exit 143' TERM`,
  so a signal exits and the EXIT trap deletes the key.
- The IDF image does not set `IDF_PYTHON_ENV_PATH` (only `export.sh` does, which the signing
  jobs never run); the signing jobs set it at job level to the image's venv,
  `/opt/esp/python_env/idf5.5_py3.12_env` (cryptography 44.0.3), and call
  `"$IDF_PYTHON_ENV_PATH/bin/python"`. Digest pinned: `espressif/idf:v5.5.6@sha256:bf72fe7a15c2
  2849a9a94147301165a545fb8905d97c176cf748e3e4614cac84`.
- The `vendored-shelf` prerelease is created once by the owner (the tag ruleset reserves the
  name, so `vendor.yml`'s create-if-absent can only work where no ruleset does).
- `release-check.yml`'s second job is `firmware` (was `bundle-stamp`). A release published by
  `go-live` with the run's `GITHUB_TOKEN` raises no `published` event that starts a workflow
  (GitHub does not start runs from that token's events, `workflow_dispatch` aside), so
  `go-live` starts `release-check.yml` with `gh workflow run --ref <tag> -f tag=<tag>`
  (`actions: write` on go-live and on release.yml's calling `seal` job).
- `release-seal.yml` also holds an `apps` job that runs only on a by-hand dispatch (a late Mac):
  the release run's own `apps` waits for the in-run seal, which a pending Mac skips, so the
  by-hand seal publishes the raised in-tree apps from the published `orb-shelf-<tag>.zip`
  (environment `site`).
- **Stop 1 answers (greg, 2026-11-29):** the closed apps are released at **v1.9.6** (v1.9.5 is already
  released; orb-apps tags `radar-v1.9.6`, `weather-v1.9.6`, `pomodoro-v1.9.6`, `color_picker-v1.9.6`);
  **`tools/orb-manager/lonely/lonely.bin` stays** (the stand-in firmware that resets an ESP32), allow-listed by
  name in the no-binaries guard; a site answer of **`skipped` fails** orb-apps' publish job (the site's checks
  refused the build, so the release must not look green). orb-apps has no environments (private repo on
  GitHub Free): its `ORB_SITE_TOKEN` is a repository secret and the publish job is tags-only by its own `if:`.
  GitHub creates no events for more than three tags in one push: push orb-apps tags one at a time.
