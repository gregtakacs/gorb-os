# Vendored shelf apps — design

Status: built on branch `vendored-shelf` (2026-11-22), not released.

**Amended by the release flow (2026-11-29, [release-flow-design.md](release-flow-design.md)
§3.2, §4, §5): no vendored file is committed any more.** What this design calls "the committed
file" is now a gitignored embed path, filled by `tools/vendor_app.py --fetch-pinned` (in `make
embeds` and the release's `shelf` job) from the public `vendored-shelf` prerelease and held to
its row's sha256. The rows are pins, `vendored.json` format 2: `release`, `commit`, `mirror`,
`notices` and `editor_modules` per app row (`source` is derived from release and commit), and
`release` and `mirror` per theme row (§3 below describes format 1). `vendor_app.py --fetch
<slug>-vX.Y.Z` pins a mirrored release, and its PATH form takes `--commit` (and `--release`,
`--notices`) in place of `--source` (§6). Every check of §4 still runs, over the embed path or
the download. `check_closed_paths.py` reads the editor module names from the rows'
`editor_modules`, falling back to the container an older commit still carried. §7's publishing
changed too: `publish_shelf.py` never posts a vendored row (orb-os-net ruling Q1); orb-apps
publishes its own releases. And `tools/check_no_binaries.py` refuses a built file in a tracked
path, so a vendored file can no longer be committed by hand.

## 1. Why

Orb Manager's shelf ships every first-party app as a built `.orbapp` under
`tools/orb-manager/apps/`, and until now every one of them was built from source in
`apps/<slug>/`. The gallery is first-party but proprietary: its source lives in the private
repo `gregtakacs/orb-apps` (all rights reserved), and gorb-os is public and MIT. A *vendored*
shelf app is one whose BUILT container is committed here while its source never is. It ships,
signs, publishes and installs exactly like the others; only the rebuild-from-source check
cannot apply to it, so it is held to a manifest row instead.

## 2. How the shelf works today (before this change; lines at integration-9b 4b670ad0)

- `tools/make_factory_apps.py:70-82` — every `apps/<slug>/app.json` is an app;
  `containers()` (`:101-105`) builds each through `apps/sdk/orbsdk.py container`, and
  `--check` (`:123-138`) byte-compares each `"shelf": true` app's build with the committed
  `tools/orb-manager/apps/<slug>.orbapp` (this is the byte-for-byte rebuild with the pinned
  clang), and refuses an unreleased (`"shelf": false`) app found on the shelf. A file in the
  shelf folder that no source builds was not looked at.
- `tools/rebake_shelf.py:40-41,183-191` — re-bakes the shelf's default *themes*
  (`tools/orb-manager/themes/`) for the apps named in `DEFAULTS`; `--check` confirms each
  default names its app's `version.txt`. It never reads an `.orbapp`.
- `tools/check_app_versions.py:77-87,90-119` — ruling 39: each shelf app (from
  `make_factory_apps.app_dirs()`) and the firmware bundle; bytes changed since the newest
  `vX.Y.Z` tag ⇒ `apps/<slug>/version.txt` must be strictly higher than at the tag.
- `.github/workflows/release.yml:91-102` (sign job) — `for app in tools/orb-manager/apps/*.orbapp`
  signs and verifies every file in the folder; `:108` uploads that glob; `:158-160` verifies
  it again in the build job. `tools/publish_shelf.py:78-99` — the `apps` job publishes each
  `"shelf": true` app found under the tag's `apps/`, reading `apps/<slug>/version.txt` at the
  tag and at the previous release (`:129-155`).
- `tools/bench/make_kit.sh:274-277` signs every `tools/orb-manager/apps/*.orbapp` of its clone
  with the TEST app key before `make release`.
- Orb Manager: `tools/orb-manager/seed.go:43` embeds `apps/*.orbapp`; the library
  (`library.go:292-322`) lists each file from its own header (`HasThemes`, `HasEditor`,
  `appOSMin`); `extract.go:284-291` answers "this app ships a page, not an editor" for a
  region that holds a page. All of it reads the container, never `apps/<slug>/`, so a vendored
  file is already a first-class shelf app there. The one place that pinned the folder's
  contents by name is `extract_test.go`'s `TestExtractEditorsMatchesWhatTheHubServes`.

## 3. The manifest

`tools/orb-manager/apps/vendored.json`, committed, one row per vendored app:

```json
{
  "format": 1,
  "apps": [
    {"slug": "gallery", "version": "v1.0.0",
     "sha256": "<hex of the committed gallery.orbapp>",
     "source": "gregtakacs/orb-apps gallery-v1.0.0",
     "licence": "proprietary, free to use with gorb-os",
     "os_min": "v1.9.0"}
  ]
}
```

- `version` is the release, `vX.Y.Z`; the container's header stamp must be that release or
  that release plus the SDK's `+<hash>` build tail (the rule `publish_shelf.stamped` already
  applies), and its serial must be `orbapp.serial_of_version(version)`.
- `os_min` is the `os_min` the container's region stamp (`orb-app.js`) carries, or `null`
  when it carries none. It is recorded so a reviewer of the manifest diff sees the floor.
- `licence` defaults to `proprietary, free to use with gorb-os`.
- The file is not an `.orbapp`, so `//go:embed apps/*.orbapp`, the release's sign glob and
  `orb-web.sh` never pick it up.

`tools/vendored_apps.py` is the one reader and checker of it; every tool below imports it.

## 4. The checks (`make check-apps`)

`make_factory_apps.py --check` adds the vendored verdict to its own. For every row and every
file it refuses:

| Case | Refusal |
| --- | --- |
| a `*.orbapp` in the shelf folder no source builds and no row names | vendored file without a manifest row |
| a row whose `<slug>.orbapp` is missing | row without its file |
| sha256 of the file ≠ the row's | sha mismatch (re-vendor) |
| header slug or stamp ≠ the row's slug/version, or the serial ≠ the version's | stamp mismatch |
| the file does not parse with `orbapp.read_container` (all CRCs), or its region is not a zip the SDK's own rules accept (stored stamp, no comment, readable members, page members deflated under `orbsdk.page_path_ok`), or the region's `orb-app.js` names another slug/version | unreadable |
| the file ends in a signature trailer (`ORBSIG01`) | signed input (see §5) |
| the row's slug is an in-tree app (`apps/<slug>/app.json`, shelf or not) | slug collision |
| a malformed row: bad slug, version not `vX.Y.Z`, sha not 64 hex, empty source/licence, unknown keys, duplicate slug | malformed manifest |
| `os_min` ≠ the region stamp's | os_min mismatch |

`make_factory_apps.py` without `--check` never writes or deletes a vendored file.
`rebake_shelf.py` re-bakes default themes for `DEFAULTS` only: a vendored app has no source
to bake a theme with. A vendored app that wants a shelf default ships it as a built `.orbtheme`
the same way, held to its row in the sibling manifest `tools/orb-manager/themes/vendored.json`
(`vendor_app.py --theme`, checked by `rebake_shelf.py --check`); that came later, with the apps
split (`docs/specs/apps-split-design.md` §3).

`check_app_versions.py` adds one reference per row, with the version read from the manifest
in the working tree and from `git show <tag>:tools/orb-manager/apps/vendored.json` at the
tag: the same "bytes changed ⇒ version must rise" rule against the newest release tag. An
app absent at the tag (no bytes, no row) is new and passes, as a new source-built app does.

## 5. Signed inputs — decided: the tree holds the UNSIGNED build

The release's sign job signs every shelf file once, with the release key, and a by-hand run
ships the committed files unsigned; source-built shelf files are always committed unsigned.
A vendored file is held to the same rule, so the committed bytes, their sha256 and ruling
39's comparison all describe the one thing that is signed at release:

- `tools/vendor_app.py` refuses an input that ends in a signature trailer and says so; with
  `--strip-signature` it drops a well-formed trailer (orbsign's own `parse_app_trailer`) and
  vendors the body, and it refuses a damaged trailer either way.
- the check refuses a committed vendored file that ends in a trailer.

(`orbsign.py sign-app` would strip and replace a trailer anyway, so a signed input would still
ship correctly signed; refusing it keeps "the bytes in the tree are the bytes the release
signs" true without an exception.)

**Amended for v1.9.1: the release commit carries the signed bytes.** The v1.9.0 release
committed the sign job's output (every shelf `.orbapp` with the release key's trailer), and the
checks that held the tree to "unsigned" went red on the release itself (`make check-apps`,
`host_orbapp_install_test`). The rule is now: a committed shelf file is the unsigned build, or
that build as the release signed it. `vendored_apps.release_body()` is the one judge of a
trailer: it must verify (orbsign's `app_check`) with a **release**-role key pinned in
`keys/release/` — damaged, tampered, untrusted, or another role's key (app, fleet) is refused —
and then everything is held against the body under it: `make_factory_apps.py --check`
byte-compares that body with the source build, a vendored row's `sha256` stays the unsigned
build's (as `vendored_test.go` already hashed it), the header's content stamp is recomputed
over the body (`host_orbapp_install_test.py`), and ruling 39 (`check_app_versions.py`) compares
bodies, so a signature added or dropped is not a new build. `vendor_app.py`'s input rule is
unchanged: it vendors the unsigned build (`--strip-signature` for a signed input).

## 6. `tools/vendor_app.py`

    python3 tools/vendor_app.py path/to/gallery.orbapp --source "gregtakacs/orb-apps gallery-v1.0.0" \
        [--licence TEXT] [--strip-signature] [--root DIR]

Reads the slug, stamp and region stamp out of the container with the same checker as §4,
refuses a slug that is an in-tree app, a signed input (unless `--strip-signature`), a file
that does not parse, and a version that is not higher than the row it replaces when the bytes
differ (same bytes re-vendored with a new source line is allowed). It copies the bytes to
`tools/orb-manager/apps/<slug>.orbapp`, writes the row (sha256 computed, `os_min` read from the
region), keeps the rows sorted by slug, and re-runs the full vendored check before it exits 0.
It never commits.

## 7. Signing, publishing, the kit and the hub

- release.yml: unchanged. The sign loop, the upload glob and the build job's verify iterate
  the folder, so a vendored file is signed and verified with the others.
- `publish_shelf.py`: `shelf_apps()` also reads the tag's `vendored.json` and yields each row
  with its file's bytes; `judge()` reads the previous release's version of a vendored app from
  the previous tag's manifest (or `apps/<slug>/version.txt` for a source-built one). A
  vendored app whose header disagrees with its row is told to re-vendor, not to `make apps`.
- `make_kit.sh`: unchanged; it signs every file in its clone's shelf folder with the test key.
- Orb Manager: no code change. `extract_test.go` now derives the expected rows for vendored
  files from `vendored.json` (a page app's row is `no-editor`, "ships a page, not an editor"),
  and `vendored_test.go` holds the embedded shelf to the manifest: every embedded file is built
  from `apps/<slug>/` or has a row, every row's file is embedded with the row's sha256 (over the
  body under any signature trailer, because the release's build job runs the Go suite over the
  embeds its sign job just signed), version and os_min, and the library lists it with no
  refusal.

## 8. Licence

`NOTICE` at the root says files listed in `tools/orb-manager/apps/vendored.json` are not
covered by the MIT `LICENSE` and carry the licence named in their row. README § Licence and
CONTRIBUTING § Licence point at it. Every hub binary embeds the vendored files and a package
carries no `vendored.json`, so `dist.sh` writes `NOTICE.txt` beside `LICENSE.txt` on every
platform from `python3 tools/vendored_apps.py --notice`: NOTICE plus one line per embedded
vendored app (slug, version, source, licence). The packages' README.txt name it. There is no
separate licence-check tool in the tree; `host_vendored_shelf_test.py` asserts these pointers.

## 9. Vendoring gallery-v1.0.0 (the steps)

1. In `gregtakacs/orb-apps`, build the gallery against SDK v1.9.0 (`orbsdk.py pack gallery`);
   keep the UNSIGNED `gallery.orbapp` (or pass `--strip-signature` below).
2. In a gorb-os checkout on a branch: `python3 tools/vendor_app.py /path/gallery.orbapp
   --source "gregtakacs/orb-apps gallery-v1.0.0"`.
3. `make check-apps check-hub`; commit `tools/orb-manager/apps/gallery.orbapp` and
   `vendored.json` together.
4. A later gallery release repeats 1–3 with a raised version; the same version with
   different bytes is refused by `vendor_app.py` and by ruling 39.

## 10. Owner rulings (greg, 2026-11-22)

- **One publisher: the gorb-os release job** (§7 as built). It signs and publishes every shelf
  app, the vendored ones included. orb-apps' CI builds and attaches the unsigned `.orbapp` (and
  its NOTICES file) to its own tag, and never publishes to the site or signs with the release key.
- **A vendored app has no shelf default theme** until one actually needs it (it would need a
  vendored `.orbtheme` too). *Superseded the same day by the apps split: radar, weather and
  pomodoro needed theirs, so vendored default themes were built (apps-split-design §3, G1).*
- The NOTICE wording ("proprietary, free to use with gorb-os") stands for now (owner, 2026-11-22).

## 11. Owner rulings (greg, 2026-11-30), outstanding, target v1.9.16

- **Two kinds of first-party app.** The *default apps* (Clock, News, Flights) are open source and
  stay in gorb-os `apps/`. The *closed apps* (Radar, Weather, Pomodoro, HSB; Gallery excluded)
  stay in orb-apps.
- **Closed apps are built into Orb Manager and never handed out as files.** Orb Manager installs
  them onto an orb's SD card and the orb from the copy compiled into the program, and offers no way
  to save one to a file. They are not copied into the user's library folder
  (`<user config>/orb-manager/apps`, `seed.go`'s `seedUserLibrary`), which today they are. A copy
  exists only on an orb, and taking it off the card is the only way to get one.
- **No public copy of a closed app anywhere** (option (a)):
  - `orb-shelf-<tag>.zip` carries only the default apps and their themes.
  - The release run reads the closed builds straight from the private orb-apps release with a
    read-only token, held by one job, as `vendor.yml`'s `fetch` does today. The public
    `vendored-shelf` prerelease is retired and deleted.
- **Closed apps reach the site like any developer's** (no shortcut): owned by greg's account,
  uploaded through the developer pages, reviewed, signed by the site. The ownerless shelf rows on
  the site move to greg's account (`scripts/adopt-shelf.ts`). orb-os-net money design D16 is
  amended to match.
- **Default apps travel with the firmware**: the site takes Clock, News and Flights from the
  verified release pull (`orb-shelf-<tag>.zip`, signed into the release's sums), as it takes the
  firmware, and offers them as the seed of a new orb (app-platform-plan §72). The release run's
  `apps` job, which posts them into app review, is retired.
- **Shipped apps cannot be removed from Orb Manager's library** (owner 2026-11-30): the default
  apps and the built-in closed apps live in the program; there is no "Remove from hub library" for
  them, and the hub refuses it. Apps an operator added keep their Remove. Uninstalling an app from
  an orb is unchanged.
- **Local testing** of closed apps stays with greg: dev mode, Orb Manager, or a signed `.orbapp`
  copied onto the card by hand. Nothing to build.
- v1.9.14 and v1.9.15 are not published (greg is withdrawing v1.9.14 and will reject v1.9.15
  after testing its draft), so v1.9.16 is the first release under these rulings.
  `check_app_versions.py`'s reference (`FLOW_FROM`, the published v1.9.14 shelf) moves with it.
