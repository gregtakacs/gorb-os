# Apps split: clock and flights stay open, the rest move to orb-apps (design)

Status: written 2026-11-22 on `apps-split-spec` at `release/v1.9.0` (b6d7f36a); built on
`release/v1.9.0-split` (G1 to G7), before the v1.9.0 tag. The owner's later rulings at the end
overrule it where they differ (versions, licence and history of the moved apps, Q4, Q6).

## 0. Rulings this builds on (owner, 2026-11-22, binding)

- **Stay in gorb-os, public, MIT, as shelf apps: `clock` and `flights`** ("that is all orb-os ever
  delivered"). The SDK (`apps/sdk`) and the shared editor kit (`tools/orb-manager/web/runtime/*`)
  stay too, MIT.
- **Move to the private `gregtakacs/orb-apps`, closed source: `radar`, `weather`, `pomodoro`,
  `color_picker`** (the `gallery` is there already). They keep shipping on Orb Manager's shelf as
  vendored built apps, like any other vendor's app, "for now".
- Everything released up to and including v1.9.0 stays MIT; only later versions are closed.
- gorb-os is public: no source of a closed app enters any commit that will be pushed. Built
  `.orbapp` / `.orbtheme` bytes are fine.
- Orb Manager never talks to orb-studio.net for apps; a closed app reaches it only by being
  vendored into gorb-os.

## 1. What exists today

- The vendored-shelf mechanism (`docs/specs/vendored-shelf-design.md`): the manifest
  `tools/orb-manager/apps/vendored.json` (one row: gallery v1.0.0), its one reader/checker
  `tools/vendored_apps.py` (`parse_manifest` :76-114, `inspect` :176-212, `check_row` :215-232,
  `verify` :245-280, `notice` :285-296), the writer `tools/vendor_app.py` (args :99-105),
  `make_factory_apps.py --check` calling `vendored_apps.verify` (:148-154), ruling 39 reading a
  vendored version from the row (`check_app_versions.py:78-118`), the Go side
  (`tools/orb-manager/vendored_test.go:35-54` reads the manifest and insists on `format` 1;
  `:89-142` holds the embedded shelf to it), and `NOTICE`.
- Four shelf apps that are about to move are built from `apps/<slug>/` today. Their shelf
  containers, as of b6d7f36a:

  | slug | version | os_min (region stamp) | editor | sha256 of the shelf file |
  | --- | --- | --- | --- | --- |
  | radar | v1.8.3 | v1.6.1 | yes, no design schema | `678e5cd0…61e8d97d` |
  | weather | v1.8.3 | v1.2.38 | yes, schema 1 | `4798245d…74ec3c51` |
  | pomodoro | v1.8.4 | v1.8.0 | yes, schema 2 | `c07585c2…0be4d01c` |
  | color_picker | v1.8.1 | none | no region | `9ab02ba5…a59168d8` |

  Their default themes `radar-scope`, `weather-scope`, `pomodoro-scope.orbtheme` sit in
  `tools/orb-manager/themes/` and carry design `appVersion` v1.8.3 / v1.8.3 / v1.8.4.

- **Measured: the public SDK tarball rebuilds the four byte for byte outside the tree.** I ran
  `python3 apps/sdk/orbsdk.py dist`, unpacked `orb-sdk-v1.9.0.tar.gz` in a scratch directory,
  copied each `apps/<slug>/` there with `git archive`, and ran `orbsdk.py pack <slug>` with
  clang 21.1.8. All four came out **identical** to `tools/orb-manager/apps/<slug>.orbapp`
  (`cmp`). So the move needs no rebuild and no version bump: the vendored files are the bytes
  that are already committed. Only `vendored.json` changes.
- All four shelf files and all three themes **changed since v1.8.3**, the newest release tag
  (`git diff --quiet v1.8.3 HEAD` fails for each; for example radar v1.8.2 → v1.8.3). That matters
  for ruling 39 (§5.3).

## 2. What moves and what stays

### 2.1 Per app

Everything under `apps/<slug>/` moves, verbatim, to `orb-apps/apps/<slug>/`:

| app | code | editor (`editor/`) | editor self-tests | art / tools | fixtures |
| --- | --- | --- | --- | --- | --- |
| radar | `main.c radar.c radar.h app.json icon.png version.txt` | `radar-bake.js radar-editor.js editor.json` | `_selftest/bake.html bake_check.py` | none | none |
| weather | `main.c wx.c wx.h fx.c fx.h app.json icon.png version.txt` | `weather-bake.js weather-editor.js fx.js ground.js wx-map.js editor.json` | `_selftest/bake.html bake_check.py` | none | `_fixtures/schema-1.orbdesign` |
| pomodoro | `main.c pomodoro.c pomodoro.h app.json icon.png version.txt` | `pomodoro-bake.js pomodoro-editor.js editor.json` | `_selftest/bake.html bake_check.py` | none | `_fixtures/schema-{1,2}.orbdesign` |
| color_picker | `main.c app.json icon.png version.txt` | none | none | none | none |

Their tests, which live outside `apps/` today, move with them (into `orb-apps/apps/<slug>/tests/`):

| test in gorb-os | what it reads of the app | goes to |
| --- | --- | --- |
| `tools/host_radar_test.py` | `apps/radar/radar.c` (:29), `editor/radar-bake.js` (:33) | radar |
| `tools/host_weather_test.py` | `apps/weather/wx.c` (:24) | weather |
| `tools/host_weather_fx_test.py` | `apps/weather/fx.c` (:28), `editor/fx.js` (:30); run by `Makefile:99-100` | weather |
| `tools/host_pomodoro_test.py` | `apps/pomodoro/{pomodoro.c,pomodoro.h,main.c}` (:30, :841-844) | pomodoro |
| `tools/orb-manager/web/runtime/_selftest/headless-pomodoro-sound.test.js` | the pomodoro editor (:49-52) | pomodoro |
| the weather case of `headless-l1-pickers.test.js` (:147-163) | weather editor modules (:149-150) | weather |
| the pomodoro case of `headless-l1-pickers.test.js` (:165-211) | pomodoro editor (:167-169) | pomodoro |
| the pomodoro fixture case of `headless-wav.test.js` (:418-428) | `apps/pomodoro/editor/_fixtures/schema-1.orbdesign` | pomodoro |
| the picker check of `host_menu_test.py` (:2809-2810) | `apps/color_picker/main.c` (the `s_armed` gate) | color_picker |

Bakers: each app's default-theme baker is its own `editor/_selftest/bake_check.py`, driven by
`tools/rebake_shelf.py` (`bake_weather` :128-142, `bake_radar` :145-159, `bake_pomodoro`
:162-176). The three functions move to orb-apps (§6, O5). `rebake_shelf.py` keeps `bake_clock` and
`bake_flights`.

Docs: see §7.3. They stay in gorb-os as history.

### 2.2 What stays in gorb-os

- `apps/clock`, `apps/flights`, `apps/sdk` (the SDK's sample app is `apps/sdk/template`, which
  `orbsdk.py new` copies (`orbsdk.py:945`) and CI smoke-builds (`ci.yml:36-43`), so it is not
  `color_picker`; see Q3).
- The kit: `tools/orb-manager/web/runtime/*` (baker@1, maps@1, studio@1, theme@1, ui@1, fonts@1,
  host@1), the OS (`main/`), the host tools the bakers import (`tools/orbbundle.py`,
  `theme_schema.py`, `orbchrome.py`, `host_clock3_test.py`, `orbmap.py`), and every OS-side
  feature the moved apps use (`orb_wake`, `orb_press`, the ring, map credit, `orb_dial.h`). These
  are OS code and stay MIT.
- The shelf files themselves: `tools/orb-manager/apps/{radar,weather,pomodoro,color_picker}.orbapp`
  and the three Scope themes stay, as vendored files (§3, §4).
- Tests that use the moved apps' **slugs** as plain names (`host_pool_test.py` "weather"/"radar",
  `headless-stage.test.js`'s made-up radar, `host_sdk_editor_test.py`'s "radar" stamps,
  `make_bundle_fixture.py`'s weather section, `host_app_registry_test.py`, the firmware's own
  slug checks such as `main/net/orb_net.c:5126`): unchanged. A slug is not source.

### 2.3 Shared between a staying and a moving app, and how each is resolved

I grepped every tracked file outside the four moving directories for their paths and file names,
and every moving file for references to flights and clock. There is **no build-time or link-time
sharing**: no `#include` crosses apps (each app includes only its own headers and the SDK's), and
each editor's `editor.json` names only its own modules plus kit runtime ids. What is shared is
copied by value, or is the MIT kit:

| shared thing | where | resolution |
| --- | --- | --- |
| radar's scale rule copied into flights (`fl_scale`, "radar's rule (apps/radar/radar.c rd_scale) copied and not linked") | `apps/flights/main.c:87-91`, drawing "mirrors the radar's (apps/radar/main.c draw_scale)" `:1067`, and a dozen "as radar's zoom" comments | Flights owns its copy (it is already a copy). The comments that point at `apps/radar/...` paths are reworded to say what the rule is without a path that no longer exists (G3). |
| the radar zoom ladder in the hub UI | `tools/orb-manager/web/tabs.js:792` (cites `apps/radar/radar.c rd_radius_m, rd_scale`) | Hub code, MIT, keeps its copy; comment reworded (G3). |
| the colour picker's knob speed model in the OS | `main/menu/knob_edit.h:11` (cites `apps/color_picker/main.c`) | OS code, keeps its copy; comment reworded (G3). |
| weather's map module derived from flights' | `apps/weather/editor/wx-map.js:1,44` ("flights-map-plan §5", "the same looks as the matching flights families") vs `apps/flights/editor/flights-map.js` | The copy goes with weather. Both are Greg's own code (every commit under the four directories is authored by Greg Takacs), so a closed copy of MIT code he wrote needs no third-party notice; orb-apps' `check_licenses.py` is not asked to list it. |
| "look parity": one name and palette per look in every app (owner 2026-11-08, `flights-bake.js:159`, `:278`; `radar-bake.js:116,163,180`; `pomodoro-bake.js:62`) | tables copied by value into each bake | Stays by value. No cross-repo gate (Q7). |
| the icon drawer | `tools/ui_icons/draw.py:159-282` draws `hsb`, `weather`, `radar`, `pomodoro` icons next to clock and flights; `make.py:26-29` writes `apps/<slug>/icon.png` for all six | `draw.py` stays MIT (it is OS card art too). `make.py`'s `APP_ICONS` shrinks to clock and flights (G3); the moved apps keep their committed `icon.png` as an asset in orb-apps. Nothing in `make check` runs `make.py --check` today (grep: no caller), so no gate changes. |
| the SDK README's worked examples | `apps/README.md:4` ("the clock, the HSB editor and the flight tracker in this directory"), `:362` and `:443-444` ("`apps/radar/main.c` … is the model", "`net_step(s_visible)` is the model") | Pointed at flights, which has the same press-and-turn and visibility pattern (`apps/flights/main.c:116,127,286-291,548`); G3. The README ships in the SDK tarball (`orbsdk.py:1174-1176`), so it must not name paths that are gone. |
| the bakers' imports | every `bake_check.py` imports `tools/orbbundle.py`, `theme_schema.py`, `host_clock3_test.py`, `orbchrome.py` (radar :24-29, weather :24-31) and reads `tools/orb-manager/web/runtime`; pomodoro's reads `main/stage/orb_stage.c` (:26, :119) | These are gorb-os MIT files, not in the SDK tarball (`orbsdk.py:1154-1187` ships `orbsdk.py`, headers, libc, template, `orbapp.py`, README, LICENSE and `runtime/` without `_selftest`). orb-apps reads them from a **pinned public gorb-os checkout** (§6, O1), never copies them. |
| the host tests' OS imports | `host_radar_test.py:31-32`, `host_weather_test.py:26-27` compile `main/app/orb_json.c` beside the app's model | Same: from the pinned gorb-os checkout. |

The one asymmetry worth naming: flights *stays* and its art (`apps/flights/art/`, 64 plane SVGs,
arms, backgrounds, `bake_theme.py`, `make_art.py`) is used by no moving app (grep for
`flights` in the four directories finds comments only, and `radar-bake.js:301` draws its own
`plane()`). Nothing in flights has to move or be duplicated.

## 3. Vendored default themes

Today a vendored app cannot have a shelf default (`vendored-shelf-design.md` §4: "a vendored
app that wants a shelf default theme ships it as a built `.orbtheme` the same way (not part of
this change)"). Three of the four moving apps have one, so this is now part of the change.

### 3.1 The manifest: a sibling, `tools/orb-manager/themes/vendored.json`

```json
{
  "format": 1,
  "themes": [
    {"file": "weather-scope.orbtheme", "app": "weather", "app_version": "v1.8.3",
     "sha256": "<hex of the committed file>",
     "source": "gregtakacs/orb-apps weather-v1.8.3 (<sha>); MIT source in gorb-os <P>",
     "licence": "MIT"}
  ]
}
```

A sibling, not a format-2 `apps/vendored.json`: `parse_manifest` insists on exactly
`{"format", "apps"}` and format 1 (`vendored_apps.py:83-86`) and so does the Go reader
(`vendored_test.go:50-52`), so a sibling leaves every gallery check untouched. It is not an
`.orbtheme`, so `//go:embed apps/*.orbapp themes/*.orbtheme` (`seed.go:43`) never embeds it.
`vendored_apps.py` stays the one reader: `THEMES_REL`, `parse_themes`, `load_themes`,
`render_themes`, `check_theme_row`, `verify_themes`.

Row rules (malformed ⇒ refused): exactly the keys `file app app_version sha256 source licence`;
`file` matches `^[a-z0-9][a-z0-9_-]*\.orbtheme$` (no path); `app` passes `orbapp.check_slug`;
`app_version` is `vX.Y.Z`; sha256 is 64 lower-case hex; source and licence non-empty; no file
twice; at most one row per app (the shelf has one default per app, as `rebake_shelf.DEFAULTS`
:40-41 does).

### 3.2 The checks (`verify_themes(root)`, run by `rebake_shelf.py --check`, so by `make check-apps` at `Makefile:79`)

| case | refusal |
| --- | --- |
| row's file missing from `tools/orb-manager/themes/` | row without its file |
| sha256 of the file ≠ the row's | sha mismatch: re-vendor |
| `orbbundle.read_bundle(path, theme=True)` raises (every header, region, blob and bank CRC; exactly one section, `orbbundle.py:554-646`) | unreadable |
| the one section's slug ≠ the row's `app` | wrong app |
| `orbbundle.read_design` gives no design, or the design's `app` ≠ row `app` | no design / wrong app |
| the design's `appVersion` with the `+hash` dropped (the rule of `rebake_shelf.made_with` :48-57) ≠ the row's `app_version` | stamp mismatch |
| the row's `app` has no row in `apps/vendored.json` | a vendored theme for an app that is not vendored |
| the row's `app_version` ≠ that app row's `version` | **made with another editor**: the shelf never offers a theme made with an older editor than the app it themes (owner 2026-11-05, `rebake_shelf.py:4-8`) |
| the row's `app` is an in-tree app (`apps/<app>/app.json`) or a key of `rebake_shelf.DEFAULTS` | one slug, one home |
| a `*.orbtheme` in `themes/` that is neither a `DEFAULTS` value nor a vendored row | orphan theme (nothing checks this today: `--check` only walks `DEFAULTS`, :185-191) |

The editor that makes a closed app's default is the editor inside that app's own container, so
"made with the shelf app's editor" is exactly `design.appVersion == app row version`. That is the
same equality `rebake_shelf.stale()` (:60-68) applies to a source app's `version.txt`, moved onto
the row. A re-vendored app whose theme row still names the old version fails `check-apps`, so an
app release and its re-baked default land in one commit, as they do for source apps today.

### 3.3 Tools

- `rebake_shelf.py`: `DEFAULTS` and `BAKE` become clock and flights only. `--check` also prints
  the `verify_themes` verdicts (`refused: …`). `rebake_shelf.py weather` (a vendored app) answers
  `weather's default is vendored: re-bake it in gregtakacs/orb-apps (make rebake APP=weather) and
  re-vendor it with tools/vendor_app.py --theme`, exit 2. That keeps the usage line at :192-195
  honest.
- `vendor_app.py`: `--theme PATH` (repeatable) vendors a built `.orbtheme` with the app in the same
  run. The file name is kept, the row is written (`app_version` read out of the design, sha
  computed), and `verify` and `verify_themes` both run before exit 0. Without an app path,
  `vendor_app.py --theme PATH --source S` re-vendors a theme alone, and only when its design names
  the app row's current version. A theme for a non-vendored app is refused. It never commits.
- `vendored_apps.notice()` (:285-296) also lists vendored themes, so `NOTICE.txt` in every hub
  package names them.
- Go: `vendored_test.go` gains `TestShippedThemesAreBakedHereOrVendored`. Every embedded
  `themes/*.orbtheme` either has a row in `themes/vendored.json` (sha256 equal, design app/version
  equal to the row's) or its design names an app that has `apps/<app>/app.json` in the tree. Every
  row's file is embedded.
- Themes are not signed on this line (nothing on v1.9.0 signs, `5fcebdf6`), so no trailer rule.
  The line that carries K1 signing gets the same "the tree holds the unsigned build" rule if it
  ever signs themes.

## 4. The gates after the split

### 4.1 What each check does for a source app vs a vendored app

| check | source app (clock, flights) | vendored app (gallery, radar, weather, pomodoro, color_picker) |
| --- | --- | --- |
| `make_factory_apps.py --check` (`check-apps`) | rebuilds from `apps/<slug>/` and byte-compares (:142-147) | `vendored_apps.verify`: row, sha256, header slug/stamp/serial, region readable by the SDK's rules, region stamp names the slug/version, os_min, no trailer, no in-tree collision (:245-280) |
| `rebake_shelf.py --check` | design `appVersion` = `apps/<slug>/version.txt` | `verify_themes` (§3.2) |
| `check_app_versions.py` (ruling 39) | bytes changed since the tag ⇒ `version.txt` rose | the same, the version read from the row, **with the transition fix of §5.3** |
| `check-migrations` (`Makefile:171-172`, `apps/*/app.json`) | each schema fixture opened in its packed editor | not run here (no `apps/<slug>/`). orb-apps runs it (`orb-apps/Makefile` `check-migrations`) |
| `check-editor` (`Makefile:87-106`) | clock suite, kit suites | none. `host_weather_fx_test.py` (:99-100) leaves with weather |
| `check-host` (`tools/host_*_test.py`) | app model suites (`host_flights_model_test.py`, `host_clock3_test.py` …) | none here. Their suites leave with them (§2.1) |
| Go suite (`check-hub`) | `extract_test.go` pins clock and flights rows by name | rows derived from `vendored.json` (already: `extract_test.go:96-104`), `vendored_test.go`, theme test (§3.3) |
| `check-web` (`Makefile:139-148`), not part of `check` | extracts every shelf editor from the web tarball, smoke and library-live | the same: the vendored containers' editors are extracted and smoked like any other (§4.3) |
| closed-path guard (new, §4.4) | n/a | no source path of any vendored slug in any commit |

### 4.2 Public suites that use a moved app's *built* bytes

Leave them working, but where a hub test uses a moved app only as "some real shelf app", point it
at a source-built one. Then a re-vendor in orb-apps cannot break a gorb-os hub test about
something else:

- `editor_hub_test.go:40-42,134-138,276,295` and `editor_test.go:397`: the weather container as the
  hub's served editor ⇒ flights (`flights-editor.js`). Same assertions.
- `internal/orbfake/editor_upload_test.go:19-21` (weather) ⇒ flights.
- `seed_test.go:18-24` ("clock's and the picker's stamps, ordered by the stamps themselves") ⇒ clock
  and flights. `library_test.go:503` reads clock and color_picker as "what every shipped artifact
  actually is" ⇒ clock and flights.
- `extract_test.go:93-95`: the pinned list becomes `clock.orbapp:ok, flights.orbapp:ok`. The
  vendored loop at :96-101 adds the other five (color_picker's "no-editor" comes from
  `vendoredStatus`). `:134`'s pinned stdout line `no-editor  color_picker.orbapp: this app ships no
  editor` is derived from the vendored no-editor row the same way. `:731` (radar as the
  single-file input) ⇒ flights.
- `installflow_test.go:682,854` name `radar.orbapp` / `weather-scope.orbtheme` as library file
  names in fixtures it builds itself: unchanged.

### 4.3 The live editor gates

`editors-smoke.js` and `library-live.js` (check-web) drive the editors the site serves, which
after the split still include the vendored ones (§8). They stay. They test the kit and site
contract against whatever ships. `editors-smoke.js:292`'s `row.slug !== 'flights' && row.slug !==
'weather'` and `library-live.js:449-450`'s weather/pomodoro rows are the contract's own cases
("Send to orb" on the hub, a library pick on a picture row and a sound row). They are allowed to
name vendored slugs. A re-vendor that changes them is fixed in the same gorb-os re-vendor commit.
The app-behaviour suites (§2.1) move.

### 4.4 The closed-path guard

`tools/check_closed_paths.py`, run by `make check-closed` (added to `check-apps`, so to `check`
and CI's apps job, `ci.yml:34`):

- **Forbidden set**: `apps/<slug>/**` for every slug in `apps/vendored.json` (gallery, radar,
  weather, pomodoro, color_picker), plus the exact paths in `tools/closed_paths.txt`, one per line,
  committed: the moved tests (`tools/host_radar_test.py`, `tools/host_weather_test.py`,
  `tools/host_weather_fx_test.py`, `tools/host_pomodoro_test.py`,
  `tools/orb-manager/web/runtime/_selftest/headless-pomodoro-sound.test.js`).
- **Slug rule**: any tracked `app.json`, anywhere, whose `slug` is a vendored slug (this catches a
  copy under a new directory name). The same goes for any tracked `editor.json` whose `module`
  list names a module file that a vendored container's region carries (for example
  `weather-bake.js`), read from the committed containers with `vendored_apps.inspect`.
- **Range mode**: `check_closed_paths.py --range A..B` checks **every commit's tree** in the range
  (`git rev-list A..B`, `git ls-tree -r --name-only`), not only the tip. A commit that adds and
  then deletes a closed file still publishes it when pushed. CI runs the range on `pull_request`
  (base..head) and on `push` (`github.event.before..github.sha`).
- **Before the push, not after**: CI on a public repo runs after the bytes are public. So the
  guard also ships as `tools/git-hooks/pre-push` (runs `--range` over what is being pushed),
  enabled per clone with `make hooks` (`git config core.hooksPath tools/git-hooks`; no hooks
  exist in the repo today). `.gitignore` gains `apps/radar/ apps/weather/ apps/pomodoro/
  apps/color_picker/ apps/gallery/`, so a stray copy never shows up in `git add .`.
- The gallery-specific in-tree refusal already in `vendored_apps.verify` (`:266-269`, "a
  source-built app is never vendored") is the special case of the slug rule and stays.
- `host_vendored_shelf_test.py` gains the guard's cases and mutants: a file under
  `apps/weather/`, an `app.json` with slug `radar` under `apps/rdr/`, a listed test path, and a
  range whose middle commit adds and its last commit removes `apps/pomodoro/main.c`.

### 4.5 The bench kit

`tools/bench/make_kit.sh` is not on the v1.9.0 line; it is on the integration line
(`integration-9b`). There it packs only the clock from source (`:211-234`) and signs **every**
`tools/orb-manager/apps/*.orbapp` of its clone with the test key (`:274-277`). Vendored files are
tracked, so they are in the clone and reach the kit unchanged. No kit change is needed. A bench of
an *unreleased* closed-app build uses `orb-apps`' `make install APP=<slug> ORB=<ip>` (orb-apps
Makefile `install`), not the kit. When the integration line next merges the v1.9.0 line, it takes
the same per-app moves. `publish_shelf.py` (integration-9b only; :78-99 reads
`apps/<slug>/version.txt` at the tag, :136 at the previous release) needs the vendored rows and the
§5.3 fallback there; it is not on this line.

## 5. History, licence, release notes

### 5.1 Nothing is rewritten

The moved apps' source stays in gorb-os history, MIT, up to `<P>`, the parent of the first move
commit, which is on the v1.9.0 line and is pushed with it. The move commits **delete**. No
history rewrite, no filter-repo. Anyone can recover the MIT source of every version that ever
shipped from gorb-os (v1.9.0 included) with `git show <P>:apps/weather/…`. Q4 proposes a tag on
`<P>`.

### 5.2 What the v1.9.0 notes, NOTICE and README say

- **The vendored rows for the four moved apps say `"licence": "MIT"`**, and their `source` names
  both places: `"gregtakacs/orb-apps weather-v1.8.3 (<sha>); MIT source in gorb-os <P>"`. That is
  the ruling: the versions in v1.9.0 are MIT. The same applies to the three Scope theme rows. Only
  a later version gets `"proprietary, free to use with gorb-os"` (the `LICENCE_DEFAULT`,
  `vendored_apps.py:35`).
- `NOTICE` today says every listed file "is not covered by the MIT License" and calls each one
  "a built app package (.orbapp)". Reworded: the files listed in `tools/orb-manager/apps/vendored.json`
  and `tools/orb-manager/themes/vendored.json` are built elsewhere, and each carries the licence its
  row names. A row naming MIT is MIT, with its source in this repository's history at the commit
  the row names. Any other row is not covered by the MIT License. The Orb Manager paragraph stays.
- `README.md` § Licence (:115-120): clock and flights, the OS, the SDK and Orb Manager are MIT. The
  radar, weather, pomodoro and colour-picker (HSB) apps are MIT up to the versions in v1.9.0
  (radar v1.8.3, weather v1.8.3, pomodoro v1.8.4, HSB v1.8.1) and proprietary, free to use with
  gorb-os, from their next release on. The gallery is proprietary from v1.0.0. It points at NOTICE.
  `CONTRIBUTING.md:96-97` gets the same pointer.
- `docs/releases/v1.9.0.md` (next to the gallery paragraph, :20-22) adds an **Apps** paragraph in
  the same plain register. Clock and Flights stay open source in gorb-os. Radar, Weather, Pomodoro
  and HSB move to a separate, closed repository. They are still on Orb Manager's shelf and still
  free to use with gorb-os. The versions in this release and every earlier one remain MIT, and
  their source is in this repository's history. Later versions are not open source. Nothing
  changes on an orb.
- `apps/README.md` § Vendored shelf apps (:243-258): "the gallery" becomes "the apps built in
  orb-apps (gallery, radar, weather, pomodoro, HSB)", plus a line on `--theme`.

### 5.3 Ruling 39 across the move (a real fix, not optional)

`check_app_versions.versions()` reads a vendored app's version at the tag from the **tag's**
`vendored.json` (:110-115). At v1.8.3 there is none, so the version at the tag is absent. The
shelf file **did** change since v1.8.3 (§1), so `main()` (:140-146) refuses ("changed since v1.8.3
but its version is v1.8.3, the same as or lower than absent"), and no version can satisfy it. The
fix: when the tag's manifest has no row for the slug, read `apps/<slug>/version.txt` at the tag
(the app was source-built there). Radar then compares v1.8.3 with v1.8.2 and passes. The same
fallback goes into `publish_shelf.judge` on the line that has it (§4.5).
`host_vendored_shelf_test.py` gets the case: a root tagged with `apps/x/` source-built, then
`apps/x/` deleted and `x` vendored with changed bytes. It passes with a raised version and is
refused at the same version.

## 6. Steps

Order: the orb-apps side first (O1–O4), so every suite that leaves gorb-os is already running in
orb-apps when it leaves. Then G1–G3 (infrastructure, nothing moves), G4–G6 (one app per commit),
then G7. Each step is under ~1500 *authored* lines. The move steps also delete 3–7k lines of
moved files; those deletions are reviewed with `git diff --stat` and the guard, not line by line.
Every gorb-os step runs `make check` at the end (the full gate); G7 adds `make check-web
check-migrations`.

### orb-apps (Greg's private repo; not this agent's to touch)

**O1 — the kit pin and a real CI.** (~350 lines)
- `Makefile`: `GORB ?= .gorb/gorb-os-$(SDK_VERSION)`, a target that
  `git clone --depth 1 --branch $(SDK_VERSION) https://github.com/gregtakacs/gorb-os` into it
  (public, no credentials; `GORB=/path` overrides, as `SDK=` does today). `make check` =
  `check-licenses check-migrations check-host check-editor check-vendored`. `check-host` runs
  `apps/*/tests/host_*_test.py` with `GORB` and `SDK` in the environment; `check-editor` runs
  `apps/*/tests/*.test.js` under node with `RUNTIME=$(GORB)/tools/orb-manager/web/runtime`.
- `check-vendored`: for each app, the sha256 of `make pack`'s output equals the row for the same
  version in `$(GORB)/tools/orb-manager/apps/vendored.json`, when there is one. orb-apps then
  proves it reproduces what gorb-os ships.
- CI (`build.yml:18` installs ubuntu-24.04's `clang lld`, which is clang 18): install clang 21
  from apt.llvm.org and set `ORB_CLANG` exactly as `gorb-os/.github/workflows/ci.yml:27-33`
  does, since the bytes depend on it. Add node 20, Chromium, `python3-pil python3-numpy`. Run
  `make check` before `make pack`.
- Fix the gallery's host test, which resolves gorb-os paths and does not run in orb-apps today
  (`apps/gallery/tests/host_gallery_test.py:33-38`: `ROOT` is `apps/gallery`, so it opens
  `apps/gallery/apps/gallery/gallery.c` and dies with FileNotFoundError, checked). Use
  `APP=<its dir>` and `ORB_H=$SDK/orb.h`.
- Accept: `make check GORB=<gorb-os v1.9.0-line checkout> SDK=<its make sdk tarball, unpacked>`
  is green with the gallery alone; `make check-vendored` matches gallery v1.0.0's row.

**O2 — import radar and color_picker.** (~250 authored lines plus the copied tree)
- `git -C <gorb-os> archive <P> apps/radar apps/color_picker | tar -x`, verbatim. The commit says
  "imported from gorb-os <P> (MIT); versions up to v1.8.3 / v1.8.1 remain MIT there".
- `apps/radar/tests/host_radar_test.py` from `tools/host_radar_test.py`, with `ROOT`-relative OS
  paths (`main/app/orb_json.c`) on `$GORB` and app paths on its own directory.
  `editor/_selftest/bake_check.py`'s `ROOT` (:23-25) becomes `$GORB` for `tools/` and the runtime.
- `apps/color_picker/tests/host_color_picker_test.py`: the `s_armed` gate check from
  `host_menu_test.py:2809-2810`.
- `licenses/`: none needed (no third-party component; fonts come from the kit at run time).
  `make check-licenses` says so.
- Accept: `make pack APP=radar && make pack APP=color_picker`; `make check-vendored`; each `cmp`
  equals gorb-os's shelf file; `make check-host APP=radar`; `python3
  apps/radar/editor/_selftest/bake_check.py` passes and keeps `scope.orbtheme`.

**O3 — import weather.** (~300) The same, with `host_weather_test.py`,
`host_weather_fx_test.py` (the fx.c ↔ fx.js bit check) and the weather case of
`headless-l1-pickers.test.js` as `apps/weather/tests/l1-pickers.test.js` (requires the kit from
`$RUNTIME`). Accept: pack is byte-identical; `make check APP=weather`; `make check-migrations
APP=weather` opens `schema-1.orbdesign`.

**O4 — import pomodoro.** (~450) The same, with `host_pomodoro_test.py`,
`headless-pomodoro-sound.test.js`, the pomodoro case of `headless-l1-pickers.test.js`, and the
fixture case of `headless-wav.test.js:418-428`. `bake_check.py`'s `main/stage/orb_stage.c` reads
come from `$GORB`. Accept: as O3, both fixtures.

**O5 — the default-theme rebake.** (~200) `tools/rebake_default.py <slug>`: the three
`bake_<slug>` bodies from `rebake_shelf.py:128-176` and `made_with` (:48-57), writing
`apps/<slug>/build/<slug>-scope.orbtheme` and refusing a bake whose design does not name
`version.txt`. `make rebake APP=<slug>`. `.gitignore` adds `*.orbtheme`. Accept: for each of the
three, `sha256sum` of the rebake equals gorb-os's committed theme, **or**, if the bake is not
byte-deterministic, `made_with` equals the version and the gorb-os `vendor_app.py --theme` check
accepts it. Which one holds is to be measured in O5; nothing in the tree says.

**O6 — releases.** (~60) A `<slug>-vX.Y.Z` tag release attaches `<slug>.orbapp`,
`<slug>-scope.orbtheme` (when the app has a default) and `<slug>-NOTICES.txt`. Tag the four
imported versions (`radar-v1.8.3`, `weather-v1.8.3`, `pomodoro-v1.8.4`, `color_picker-v1.8.1`)
once O2–O4 are green. Those tags are Greg's call.

Before gorb-os v1.9.0 is pushed, the SDK URL in `orb-apps/Makefile:12` has nothing to fetch.
Until then O1–O5 run with `SDK=`/`GORB=` pointing at a local v1.9.0-line checkout and its
`make sdk` tarball, which builds the same bytes (§1). CI goes green once v1.9.0 and its
`orb-sdk-v1.9.0.tar.gz` are published.

### gorb-os, on a branch off `release/v1.9.0`

**G1 — vendored default themes.** (~700) Everything in §3: `vendored_apps.py` theme functions,
`themes/vendored.json` (empty `themes` list), `rebake_shelf.py --check` wiring and the
vendored-app message, `vendor_app.py --theme`, `notice()` lines, the Go theme test, and
`host_vendored_shelf_test.py` cases plus mutants for every row of the §3.2 table. Also §3/§4 of
`vendored-shelf-design.md`, so it no longer says "not part of this change".
Accept: `python3 tools/host_vendored_shelf_test.py` and `--mutations` (every mutant caught);
`make check-apps check-hub`.

**G2 — ruling 39 across the move, and the guard.** (~600) The §5.3 fallback in
`check_app_versions.py` and its case. `tools/check_closed_paths.py`, `tools/closed_paths.txt`
(gallery only for now), `make check-closed` in `check-apps`, the CI range step in `ci.yml`,
`tools/git-hooks/pre-push`, `make hooks`, and the guard's host cases (§4.4). Accept: `python3
tools/check_closed_paths.py --range v1.8.3..HEAD` is green; each guard mutant in
`host_vendored_shelf_test.py` is refused; `make check`.

**G3 — loosen the public suites from the moving apps.** (~400) The §4.2 fixture swaps, the
`extract_test.go` pinned list, `ui_icons/make.py`
`APP_ICONS`, `apps/README.md` model pointers (:4, :362, :443-444), the comment rewording of §2.3
(`apps/flights/main.c`, `tabs.js:792`, `knob_edit.h:11`, `orbtheme-baker.js:2489`). Behaviour is
unchanged. Accept: `make check` with no moved directory touched; `git grep -nE
'apps/(radar|weather|pomodoro|color_picker)' -- ':!apps/radar' ':!apps/weather'
':!apps/pomodoro' ':!apps/color_picker' ':!docs' ':!tools/host_radar_test.py'
':!tools/host_weather_test.py' ':!tools/host_weather_fx_test.py' ':!tools/host_pomodoro_test.py'
':!tools/rebake_shelf.py' ':!*_selftest/headless-l1-pickers.test.js'
':!*_selftest/headless-pomodoro-sound.test.js' ':!*_selftest/headless-wav.test.js'
':!tools/host_menu_test.py'` prints nothing. The excluded files are the ones G4–G6 change.

`<P>` is G3's commit.

**G4 — move radar and color_picker.** (~150 authored; deletes ~3.8k) `git rm -r apps/radar
apps/color_picker tools/host_radar_test.py`; drop the picker check at `host_menu_test.py:2809-2810`;
`rebake_shelf.py` drops radar; `python3 tools/vendor_app.py <orb-apps build>/radar.orbapp --source
"gregtakacs/orb-apps radar-v1.8.3 (<sha>); MIT source in gorb-os <P>" --licence MIT --theme
<orb-apps build>/radar-scope.orbtheme`, and the same for color_picker (no theme); add the test
path to `closed_paths.txt`. Accept: `git diff --stat` shows **no** change to `radar.orbapp`,
`color_picker.orbapp` or `radar-scope.orbtheme` (vendored bytes = committed bytes); `make check`
(check-apps reports "vendored 3: color_picker v1.8.1, gallery v1.0.0, radar v1.8.3"; ruling 39 green
via the §5.3 fallback); `check_closed_paths.py --range <P>..HEAD`.

**G5 — move weather.** (~120; deletes ~4.4k) The same, plus `tools/host_weather_test.py`,
`tools/host_weather_fx_test.py`, `Makefile:99-100`, and the weather case of
`headless-l1-pickers.test.js` (:147-163). Accept: as G4, plus `make check-editor`.

**G6 — move pomodoro.** (~150; deletes ~7.1k) The same, plus `tools/host_pomodoro_test.py`,
`headless-pomodoro-sound.test.js`, the pomodoro cases of `headless-l1-pickers.test.js` (:165-211)
and `headless-wav.test.js` (:418-428). Accept: as G5; `rebake_shelf.py --check` lists clock and
flights as source defaults and three vendored themes.

**G7 — words and the full gate.** (~200) NOTICE, README, CONTRIBUTING, `apps/README.md` §
Vendored, `docs/releases/v1.9.0.md` (§5.2), and the one-line banners on the moved apps' docs
(§7.3). Accept: `make check`, `make check-web` (every vendored editor extracted and smoked from
the web tarball), `make check-migrations` (clock and flights only), `python3
tools/vendored_apps.py --notice` lists five apps and three themes, and `check_closed_paths.py
--range v1.8.3..HEAD`. Then v1.9.0 is ready to tag (Greg's call).

## 7. Loose ends, decided here

### 7.1 Versions

The moved apps keep their versions (Q1), so no stamp moves at the split. That is possible because
the bytes are identical (§1).

### 7.2 Future releases of a closed app

orb-apps tags `<slug>-vX.Y.Z` → `make pack` / `make rebake` → in gorb-os, on a branch:
`vendor_app.py <slug>.orbapp --source "gregtakacs/orb-apps <slug>-vX.Y.Z (<sha>)" --theme
<slug>-scope.orbtheme` → `make check` → commit both files and both rows together. The licence
defaults to proprietary. `vendor_app.py` refuses a same-version re-vendor with different bytes
(`vendored-shelf-design.md` §6), and so does ruling 39.

### 7.3 Docs

`docs/radar-plan.md`, `docs/weather-plan.md`, `docs/specs/pomodoro-*.md`, `looks-1-weather-packs.md`
and the other specs that mention the moved apps stay where they are. They are MIT history, they
describe the shipped MIT versions, and most of them also specify OS seams that stay (`radar-plan`
names `main/` 19 times; `pomodoro-0-wake.md` is `orb_wake`, which is OS). Each app-only plan gets a
one-line banner in G7: "This app moved to the closed orb-apps repository after v1.9.0; this plan
describes it up to <version>." New app designs are written in orb-apps (as the gallery's are,
`orb-apps/apps/gallery/docs/`).

## 8. The site's editors: what this split needs from the vendor pipeline

Today `tools/orb-manager/packaging/orb-web.sh:36-40` copies every `tools/orb-manager/apps/*.orbapp` into the web
tarball, and the site runs `orb-manager extract-editors` over it. Vendored files are in that glob
(the gallery already rides it). **So at v1.9.0 the site keeps getting every closed app's editor
from gorb-os's web tarball, with no change on either side.** The split breaks nothing on the site.

What the split needs from the vendor-pipeline design (orb-os-net, written separately) is the
case where a closed app releases **between** OS releases:

1. **Unit and identity.** The pipeline carries the same built, unsigned `.orbapp` that gorb-os
   vendors (and its `<slug>-NOTICES.txt`), identified by (slug, version, sha256 of the unsigned
   body). That is the identity `vendored.json` uses.
2. **Same extraction.** Editors come out of it with the same `orb-manager extract-editors` (the
   same region rules, `vendored_apps._region` ≡ `extract.go`). There is no second extractor.
3. **Runtime compatibility.** An editor's `editor.json` `runtime` ids must be ids the site's
   current runtime carries (that runtime comes from gorb-os's web tarball). The pipeline refuses
   an editor that names a runtime id the site does not serve.
4. **One version, one set of bytes.** If the web tarball and the pipeline both offer
   (slug, version), the sha256 must agree, or the site refuses both and says so. That is ruling
   39 across the two sources.
5. **The shelf is the floor.** The site may serve a closed editor newer than the one in the latest
   OS web tarball, but never an older one for an app whose newer version is on that shelf.
6. **Licence travels.** The site serves readable editor JS (§Q5), so the pipeline carries each
   release's NOTICES and its licence string (MIT for the v1.9.0 versions, proprietary later).
7. **Nothing reaches Orb Manager.** The pipeline feeds the site only. Orb Manager still gets a
   closed app only through a vendored gorb-os commit (ruling).

## Owner questions

**Q1. Versions of the moved apps: keep v1.8.x, or restart at v1.0.0 like the gallery?**
Recommendation: **keep them** (radar v1.8.3, weather v1.8.3, pomodoro v1.8.4, color_picker
v1.8.1). The gallery could start at v1.0.0 because it was new. These are installed on orbs and
in users' libraries. The hub replaces a library copy only with a *newer* stamp
(`seed.go:262-276`, `appIsNewer`), and the serial is `MAJOR*10000+MINOR*100+PATCH`
(`orbapp.serial_of_version`), so a v1.0.0 would never supersede the v1.8.x people have, and ruling
39 would refuse a changed file whose version fell. Keeping them also keeps the bytes identical,
so the split moves no stamp. For the first closed release of each, I recommend the next **minor**
(v1.9.0) rather than a patch, so "≤ v1.8.x is MIT, ≥ v1.9.0 is proprietary" can be read off the
number.

**Q2. Licence of the four rows (and three themes) that ship in v1.9.0: MIT?**
Recommendation: **yes, MIT**, as the ruling says ("everything released up to and including v1.9.0
stays MIT"). The row's source names gorb-os `<P>`, where the exact source is public. NOTICE is
reworded so a row can be MIT (§5.2). The proprietary default applies from each app's next version.

**Q3. color_picker as the SDK's sample app: does the SDK need a different open sample?**
Recommendation: **no new sample.** The SDK's sample is already `apps/sdk/template` (copied by
`orbsdk.py new`, `orbsdk.py:945`; built in CI, `ci.yml:36-43`). color_picker is not in the SDK
tarball (`orbsdk.py:1154-1187`). The only places that present HSB or radar as an example are
`apps/README.md:4`, `:362` and `:443-444`, and they are repointed at flights (G3). Clock and
flights remain the full open examples, one with a theme editor and sound, one with net, location,
maps, press-and-turn and a theme editor.

**Q4. Tag the last commit that carries the MIT sources?**
Recommendation: **yes**, a lightweight tag on `<P>` (for example `apps-mit-v1.9.0`), pushed with
v1.9.0, so "the MIT source of radar v1.8.3" is one link and not a commit hash in a row. Tagging is
yours; this spec does not do it.

**Q5. The editors inside the vendored containers are readable JavaScript. Accept, or minify in
orb-apps?**
The editor region is a zip of the editor's own files as written. For example, the committed
`weather.orbapp` carries `weather-bake.js` (75 KB), `weather-editor.js`, `fx.js`, `ground.js` and
`wx-map.js` verbatim, plus its `_fixtures` designs. So every future closed editor's source is
readable in public gorb-os commits, in the web tarball and in every browser that opens it.
Recommendation: **accept it.** An editor the hub and the site serve to a browser is never secret.
"Closed" is a licence, not secrecy, and the wasm app code is compiled anyway. Minifying would add
a build step to orb-apps and make the byte-reproducibility proof (§1, `check-vendored`) depend on
a minifier's version, for little gain. If you want it anyway, it belongs in orb-apps' pack step,
and nothing in gorb-os changes.

**Q6. The moved apps' design docs: move them to orb-apps, or leave them?**
Recommendation: **leave them**, frozen with a one-line banner (§7.3). They are public MIT history
already (moving them hides nothing). Most of them also specify OS seams that stay, and links to
them from OS docs keep working. New app-only designs go in orb-apps.

**Q7. Look parity between flights (open) and the closed apps: gate it across repos?**
Recommendation: **no gate.** The parity tables are copied by value today (§2.3). orb-apps can read
flights' tables from its pinned `$GORB` checkout if you ever want a check there, but a gorb-os gate
on closed apps' looks would make public CI depend on private code.

**Q8. Keep shipping the vendored `.orbapp`s in the orb-web tarball?**
Recommendation: **yes, unchanged** (`orb-web.sh:36-40`). It is what the release's shelf is, it
keeps the site working with no change at v1.9.0, and the vendor pipeline only has to add
between-release versions under the §8 rules.

**Q9. The live editor gates (`editors-smoke.js`, `library-live.js`) naming vendored slugs:
acceptable?**
Recommendation: **yes** (§4.3). They test the kit and site contract against the editors that
actually ship. If a re-vendor breaks one, that is real information, fixed in the same re-vendor
commit. App-behaviour suites live in orb-apps.

## Owner rulings (greg, 2026-11-22, later)

These came after the questions above and overrule the spec where they differ.

- **Versions and licence of the moved apps (overrules §5.2, §7.1, Q1 and Q2).** Radar, weather,
  pomodoro and color_picker ship in v1.9.0 as **v1.9.0, proprietary ("free to use with
  gorb-os")**, not as their v1.8.x builds under MIT. Their vendored rows and their three Scope
  theme rows say `"licence": "proprietary, free to use with gorb-os"` and name the orb-apps
  build (`gregtakacs/orb-apps <slug>-v1.9.0 (<sha>)`). Every version released before v1.9.0
  stays MIT, and its source is in this repository's history.
- **History (overrules §5.1): option (b), kept clean by a rewrite.** The unpushed range of the
  v1.9.0 line was rewritten so the four apps' changes after GitHub main never appear in it: on
  the split branch their source, their exclusive tests and their shelf containers and Scope
  themes were exactly GitHub main's until the move commits deleted them. Neither their newer
  source nor any built copy of their unreleased v1.8.x is ever re-added. The closed-path
  guard's history mode (§4.4) therefore passes a file whose path and bytes are already in the
  base's tree (already public) and refuses any other content under a closed path, so
  `check_closed_paths.py --range origin/main..HEAD` holds the whole rewritten range.
- **Clock and flights also go to v1.9.0**: every app ships as v1.9.0 in this release. Their
  version.txt, shelf containers and default themes (skeleton, flights-scope) move together in
  one commit, the themes re-baked by rebake_shelf.py with the v1.9.0 editors. This release's
  shelf themes (clock's and flights' here, and the three Scope themes in orb-apps) were baked
  on DOCKER-BOY, with the owner's OK, rather than on the laptop that usually bakes them.
- **The open questions.** Q3 (no new SDK sample), Q5 (readable editors), Q7 (no look-parity
  gate), Q8 (the orb-web tarball keeps shipping the vendored apps) and Q9 (the live gates may
  name vendored apps): as recommended. **Q4: no tag** on the last commit that carries the MIT
  sources; it is left in history without a pointer. **Q6 changed: the moved apps' design docs
  move to the private orb-apps repository** and are deleted here in G7, with no banners (§7.3
  is overruled). Docs that specify an OS, hub or kit seam stay in gorb-os unchanged; each
  borderline doc was decided by reading it (the G7 commit lists them), and links from the docs
  that stay name "orb-apps (private)" in words.
- **Every other recommendation of this spec is taken.**
