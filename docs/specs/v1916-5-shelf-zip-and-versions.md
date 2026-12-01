# The shelf zip carries only the default apps; ruling 39 measures closed apps by their pins

## Goal

Slice v1916-shelf, step 5 of 6. Owner ruling 2026-11-30 (`docs/specs/vendored-shelf-design.md`
§11): `orb-shelf-<tag>.zip` carries only the default apps (clock, news, flights) and their themes,
and no release file and no run artifact made by a packer carries a closed app (the rows of
`tools/orb-manager/apps/vendored.json`, and their themes in `tools/orb-manager/themes/vendored.json`).
Ruling 39 (`tools/check_app_versions.py`) then measures a closed app against its pin at the
reference release (its sha256 and version in that tag's `vendored.json`), never against a public
zip. And v1.9.14 and v1.9.15 will never be published (v1.9.14's GitHub release is deleted, its tag
stays; v1.9.15 is a draft the owner will reject), so the reference must fall back past them to the
newest published release (today v1.8.3, which predates the release flow and is read from git).

## Read first

- `docs/specs/vendored-shelf-design.md` §11.
- `tools/orb-manager/packaging/orb-shelf.py` — whole file (263 lines): `pack`, `build`,
  `check_bytes`.
- `tools/host_orb_shelf_test.py` — its fixtures and style.
- `tools/orb-manager/packaging/orb-web.sh` — the `apps/` copy (lines 38-40).
- `tools/release_assets_check.py` and `tools/host_release_assets_test.py`.
- `tools/check_app_versions.py` — whole file (364 lines), and `tools/host_check_app_versions_test.py`.
- `tools/make_embeds.py` `reference_tag()` (≈63) and where the in-tree themes fall back to the
  reference release's orb-shelf zip (`in_tree_themes`, ≈233-285).
- `tools/vendored_apps.py` `load`, `load_themes`, `MANIFEST_GIT`, `parse_manifest`.

## Files owned

- modify: `tools/orb-manager/packaging/orb-shelf.py`, `tools/host_orb_shelf_test.py` (the worn-first order reads `tools/rebake_shelf.py`, which you do not modify)
- modify: `tools/orb-manager/packaging/orb-web.sh`
- modify: `tools/release_assets_check.py`, `tools/host_release_assets_test.py`
- modify: `tools/check_app_versions.py`, `tools/host_check_app_versions_test.py`
- modify: `tools/make_embeds.py`, `tools/host_make_embeds_test.py`
- modify: `tools/orb-manager/Makefile` — only if `make web`/`check-web` assume closed apps in the
  web tarball.
- modify: `tools/orb-manager/web/runtime/_selftest/editors-smoke.js` — only if it assumes them.

## Contract

1. **orb-shelf.py packs the default apps only.** `pack(tag, apps_dir, themes_dir)` reads the
   closed set from this tree's manifests (`vendored_apps.load(ROOT)` slugs,
   `vendored_apps.load_themes(ROOT)` files) and leaves out every `<closed slug>.orbapp` and every
   closed theme file it finds in the input dirs, printing one line per file left out
   (`left out {file}: a closed app is built into Orb Manager and ships in no file`). What remains
   must be exactly the in-tree shelf apps (`tools/make_factory_apps.app_dirs()` with `shelf`
   true, i.e. clock, news, flights) and the in-tree themes; an in-tree shelf app missing from
   `apps_dir` is a refusal as today.
   `--check` additionally refuses, in words, a zip that carries a closed app (by file name or by
   header slug) or a closed theme file: `{member}: a closed app's file; orb-shelf carries only the
   default apps and their themes`. The docstring's "seven ... and the six" becomes the default
   apps and their themes (the count is not hard-coded).
1b. **The worn theme comes first** (site lead's review, 2026-11-30: the site wears the first
   theme of an app it reads). Today `orb-shelf.py` orders themes by file name, so a new clock
   theme sorting before `skeleton.orbtheme` would become the site's worn clock theme. The ONE
   source of each default app's worn theme is `tools/rebake_shelf.py` `DEFAULTS` (import it; do
   not copy the table): an entry that is a string is the worn theme; an entry that is a list
   (the shape branch v1916-themes lands) has the worn theme FIRST. Order, in both the zip's member
   list and `shelf.json`'s `themes` array: `shelf.json` first, then the apps by name as today,
   then for each default app in slug order its worn theme followed by that app's other themes by
   name, then any remaining theme by name. The pack stays reproducible (same files, same bytes).
   `--check` refuses a zip whose first theme of a default app is not that app's worn theme
   (`{app}'s first theme is {got}; its worn theme {want} must come first`).
   Test: a fixture with `skeleton.orbtheme` and `aaa-clock.orbtheme` (both clock themes) packs
   `skeleton.orbtheme` before `aaa-clock.orbtheme`; the same with `clock-phase.orbtheme`; a
   hand-made zip with `aaa-clock.orbtheme` first is refused by `--check`; DEFAULTS read in both
   the string and the list shape.
1c. **The site's strict reader stays satisfied.** The Orb Studio site reads the zip with
   orb-os-net `src/lib/shelf-zip.ts` (read-only in your sandbox at
   `/home/greg/scratch/claude/v1916/site-ref/shelf-zip.ts`, a copy of orb-os-net main's; read it). Its
   rules, which the zip `orb-shelf.py` writes must keep passing: `shelf.json` is the FIRST member;
   its keys are exactly `format` (= 1), `tag`, `apps`, `themes`; an app entry's keys are exactly
   `slug, file, version, stamp, sha256, body_sha256, signed`; a theme entry's exactly
   `file, sha256`; every member is listed and every listed file is present; member names are
   flat and lowercase, `[a-z0-9][a-z0-9_-]*\.(orbapp|orbtheme)`; a default app ships as
   `<slug>.orbapp`, release-signed, its `version` equal to `stamp` before any `+`; at most 2
   themes per app, taken in zip order. So: add NO key to shelf.json (no `worn` flag: order
   carries it), and make `pack` refuse an app with more than 2 themes
   (`{app} has {n} themes; the shelf carries at most 2 per app (the worn one first)`).
   Add `check_site_rules(blob)` to `--check` (or to the test) and a test class in
   host_orb_shelf_test.py that applies every rule above to the zip `pack` writes from fixtures
   (two themes per app, worn first), and that each rule refuses a hand-broken zip (shelf.json
   not first, an extra key, an uppercase name, an unlisted member, a third theme).
2. **orb-web.sh** copies only the non-closed `.orbapp` files into `apps/` (read the closed slugs
   with one `python3 -c` over `apps/vendored.json`, or a small helper flag of orb-shelf.py; no new
   dependency). Its header comment says `apps/` is the default apps. `make web` still builds and
   `make check-web` still passes (it then smokes only the open editors; say so in a comment there
   if a comment names the set).
3. **release_assets_check.py**, both modes, refuses a release file whose name is a closed app's or
   a closed theme's: `<slug>.orbapp`, `<slug>-<anything>.orbapp`, `<slug>-<anything>.orbtheme`,
   `<slug>-<anything>-NOTICES.txt` for a closed slug, or a `themes/vendored.json` `file`. Words:
   `::error::{name}: a closed app's file is never a release file (vendored-shelf-design §11)`.
   The closed set comes from the checkout's manifests (`--root DIR`, default this checkout).
4. **check_app_versions.py: closed apps by pin.** For a vendored row, the reference's
   `(version, sha256)` is read from the reference tag's own manifest
   (`git show <ref>:tools/orb-manager/apps/vendored.json`): when that manifest is format 2 and
   has the slug, its row's `version` and `sha256` (the unsigned body's hash, which is what HEAD's
   row names too); when the tag has no such manifest or row, or the manifest predates format 2,
   today's `GitRef` reading of the tag's committed `.orbapp` (the apps split: a slug source-built
   at the tag and vendored since). This holds whether the reference's open apps come from
   `ShelfRef` (a published zip) or `GitRef`. A `ShelfRef` is never asked about a closed app.
5. **check_app_versions.py: unpublished releases.** The walk over reachable tags already skips a
   release-flow tag (>= `FLOW_FROM`) whose orb-shelf zip is not published, down to the next one,
   and a pre-flow tag is read from git. Make sure, with tests, that each of these counts as "not
   published" and is skipped with its notice line (`app versions: {tag} was never published
   ({why}); measuring against the release before it`): a tag whose GitHub release does not exist
   (deleted, v1.9.14's case), a tag whose release is a draft (v1.9.15's case: its assets are not
   downloadable without auth), a published release without an orb-shelf zip. `--ref TAG` naming
   an unpublished release-flow tag stays a refusal (release.yml, step 6, will pass only a
   published reference). The success line names the reference the walk settled on, as today.
6. **make_embeds.py's reference** for the in-tree themes fallback uses the same walk (the newest
   reachable release whose orb-shelf zip is published; a pre-flow tag has none, so that fallback
   then says no released bakes are available, in words, as it does for a tag without a zip).
   Reuse check_app_versions' walk; do not write a second one.

## Behaviour and edge cases (tests)

- host_orb_shelf_test: input dirs holding clock, news, flights, radar (closed) and
  radar-scope.orbtheme (closed) → the zip holds the three apps and the open themes only, and two
  "left out" lines; `--check` on a hand-made zip that adds radar.orbapp (or an app whose header
  slug is radar under another name, or radar-scope.orbtheme) → refused with the words.
- host_release_assets_test: a dist dir with `radar.orbapp`, `radar-v1.9.6.orbapp`,
  `radar-v1.9.6-NOTICES.txt` or `radar-scope.orbtheme` listed in the sums → each refused; the
  `--release` JSON mode the same; a clean dist passes as before.
- host_check_app_versions_test (its fake-repo fixtures): a closed app whose pin sha moved since
  the reference tag's pin with the same version → refused; moved with a higher version → passes;
  pin unchanged → passes whatever the shelf zip says; a ShelfRef zip that lacks the closed app
  does not make it "never shipped" (it is still measured by the pin). Unpublished cases of item 5
  each skipped with the notice; `--ref` on an unpublished flow tag refused.
- Live, in this repository (needs network to github.com; if the sandbox has none, say so and
  show the failure): `python3 tools/check_app_versions.py` → the two "never published" notices
  for v1.9.15 and v1.9.14, then passes against v1.8.3 read from git history (or names, in words,
  a real ruling-39 finding; do not "fix" a finding by editing a version.txt: report it).

## Acceptance criteria

1. `python3 tools/host_orb_shelf_test.py && python3 tools/host_release_assets_test.py && python3 tools/host_check_app_versions_test.py && python3 tools/host_make_embeds_test.py` → all pass.
2. `ORB_CLANG=/usr/lib/llvm-21/bin/clang python3 tools/check_app_versions.py` → as above (or the stated network failure).
3. `ORB_VENDOR_MIRROR=/home/greg/scratch/claude/v1916/closed-mirror make check-sandbox 2>&1 | tail -3` → green apart from its named skips.

## Out of scope

- The site path's firmware seed (a separate slice, v1916-seed).

- The workflows (step 6) and RELEASING.md (the lead writes it).
- orb-runtimes.py (it carries no app).
- Changing any app's version.txt.

## Notes

- While you work, run only this step's own tests; run the verify command once at the end of the round, and again only after a fix. The full gate takes about 25 minutes: never poll it with sleeps, and never run it more than the verify needs.
- `FLOW_FROM` stays `(1, 9, 14)`: the release flow did start at v1.9.14's tag even though it was
  never published.
- No em dash in anything you write.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
