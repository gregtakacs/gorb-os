# Orb Manager: closed apps are built in, never written to disk

## Goal

Slice v1916-shelf, step 2 of 6. Owner ruling 2026-11-30 (`docs/specs/vendored-shelf-design.md`
§11): the closed apps (the rows of `tools/orb-manager/apps/vendored.json`: radar, weather,
pomodoro, color_picker) are built into Orb Manager and never handed out as files. Today
`seed.go`'s `seedUserLibrary` copies every shipped `.orbapp`, closed ones included, into
`<user config>/orb-manager/apps`. After this step a closed app is never written into the user
library; it is listed, installed onto an orb (SD card + install) and opened in its editor straight
from the copy compiled into the binary. Copies an earlier version seeded and nobody touched are
removed at launch.

Added by the owner the same day (§11 on main: "Shipped apps cannot be removed from Orb Manager's
library"): EVERY app Orb Manager ships, the default apps clock, news and flights as well as the
closed ones, lives in the program and is always listed; the hub offers no "Remove from hub
library" for any of them and refuses one at the route. Apps an operator added keep their Remove.
Uninstalling an app from an orb is unchanged. The default apps are still seeded as files into
the user library as today (the closed ones never are).

## Read first

- `docs/specs/vendored-shelf-design.md` §11 — the ruling.
- `tools/orb-manager/seed.go` — whole file: `shippedLib`, the ledger, `seedUserLibrary`,
  `restorableApps`, `restoreShippedApps`.
- `tools/orb-manager/library.go` lines 40-64 (`Library`), 141-167 (`LibraryFile`), 336-560
  (`h_library`, `h_libraryRestore`, `listAppLibrary`, `Container`, `ContainerStamp`), 740-800
  (`Drop`).
- Every caller of `listAppLibrary` and `Container` (grep): `installflow.go` (≈295, 764, 942,
  1078-1090, 1896, 1990-2000), `editor.go` (≈316, 380, 494), `runtime.go` (≈189), `main.go` 674
  and 750-765 (`resolve` and the seed call), `seed.go` 216.
- `tools/orb-manager/web/tabs.js` lines 640-700 (the Apps row's buttons) and 858-893
  (`removeFromLibraryButton`), 1060-1090 (Restore bundled apps).
- `tools/orb-manager/web/words.en.js` — every user-facing string lives here (keys are derived
  from the English text, see neighbours); `words_test.go` pins the rules.
- `tools/orb-manager/seed_test.go`, `library_test.go`, `vendored_test.go` — test style and the
  `fstest.MapFS` fixtures.

## Files owned

- modify: `tools/orb-manager/seed.go`
- modify: `tools/orb-manager/library.go`
- modify: `tools/orb-manager/installflow.go` — only the `listAppLibrary` call sites and the
  `AppsDir == ""` guards that would hide built-in apps.
- modify: `tools/orb-manager/editor.go`, `tools/orb-manager/runtime.go` — only the
  `AppsDir == ""` guards in front of `Container` calls.
- modify: `tools/orb-manager/main.go` — set the built-in source on the resolved library.
- modify: `tools/orb-manager/web/tabs.js`, `tools/orb-manager/web/words.en.js`
- modify: `tools/orb-manager/seed_test.go`, `tools/orb-manager/library_test.go`,
  `tools/orb-manager/vendored_test.go`, `tools/orb-manager/ui_test.go`
- create: `tools/orb-manager/builtin_test.go` — the new tests (or put them in seed_test.go).

## Contract

1. **The closed set is read from the binary.** Widen the embed to
   `//go:embed apps/*.orbapp apps/vendored.json themes/*.orbtheme` (vendored.json is a tracked
   file, always present). A function `closedSlugs(src fs.FS) map[string]bool` parses
   `apps/vendored.json` in `src` (format 2, `apps[].slug`); a missing or unreadable manifest is an
   empty set (and a log line once at startup from main.go, not a panic).
2. **Seeding writes no closed app and no non-container file.** `seedUserLibrary` copies only
   names ending `.orbapp` under `apps/` and `.orbtheme` under `themes/` (vendored.json is never
   copied), and skips every `apps/<slug>.orbapp` whose slug is closed. Themes are seeded as today,
   closed apps' themes included (they are CC0 designs, not the closed code; owner question in
   the lead's report).
3. **Cleanup of earlier copies.** In the same `seedUserLibrary` call (when `apps` is among the
   kinds), for each closed slug whose ledger key `apps/<slug>.orbapp` holds a non-empty hash:
   if the file exists and its sha256 equals the ledger's, delete the file (and a legacy
   `.origin.json` beside it via `removeLegacySidecar`) and delete the ledger key; append the did
   line `removed apps/<slug>.orbapp: Orb Manager carries it built in`. A file whose hash differs
   (the owner changed it), a key with the empty hash (the owner had it first), a file the ledger
   never recorded: untouched, no line. A missing file with a ledger key: delete the key only.
   A delete that fails is a did line `kept apps/<slug>.orbapp: <err>` and the key stays.
4. **The built-in layer.** `Library` gains `Builtin fs.FS` (nil = no built-in layer; the tests
   that build `&Library{...}` by hand keep today's results). `main.go` sets
   `Builtin = shippedLib` on every library it resolves (both `resolve()` results). One method
   decides where a slug's bytes come from:
   `func (l *Library) appBytes(slug string) (body []byte, builtin bool, err error)`:
   the directory copy `AppsDir/<slug>.orbapp` when present; for a closed slug with a built-in
   copy, the built-in copy when there is no directory copy, or when both parse and the built-in
   version is strictly higher (`orbnet.AppVersionCompare`); otherwise the directory copy.
   Absent everywhere: `(nil, false, nil)`. The same rule holds for an OPEN shipped slug (one
   whose `apps/<slug>.orbapp` is in the built-in layer): the directory copy unless it is missing
   or the built-in version is strictly higher. A slug the built-in layer does not carry (an
   operator's app) only ever comes from the directory.
5. **Listing.** `func (l *Library) listApps(out *LibraryPayload)` = `listAppLibrary(l.AppsDir,
   out)` when `AppsDir != ""`, then for each shipped slug (every `apps/*.orbapp` in the built-in layer, open or closed): if the directory
   row exists and `appBytes` picks the directory copy, keep it; if `appBytes` picks the built-in
   copy, replace or add the row built from the built-in bytes (same fields as a directory row,
   `File: "<slug>.orbapp"`) with the new field `Builtin bool \`json:"builtin,omitempty"\`` true.
   Every row of a shipped slug (built-in or directory) also carries
   `Shipped bool \`json:"shipped,omitempty"\`` true; an operator's app does not.
   Rows stay sorted by slug. Every former `listAppLibrary(lib.AppsDir, p)` caller (h_library,
   installflow.go's four) calls `lib.listApps(p)` instead, and a
   guard `if lib.AppsDir == ""` in front of one of these, or in front of a `Container` call in
   installflow.go/editor.go/runtime.go, must not hide a built-in app (call through; `Container`
   answers nil for a slug no layer carries).
6. **Bytes.** `Container(slug)` returns `appBytes`'s body. `ContainerStamp(slug)` for a built-in
   answer is `"builtin@" + first 12 hex of its sha256` (stable for the process).
7. **No route hands out a closed container.** Audit every route in `main.go`'s mux that can
   return library bytes (`/api/library*`, `/api/apps/import`, `/api/library/push`,
   `/api/library/install`, the `/api/theme/*` routes, the editor and runtime routes in editor.go
   and runtime.go): none may write the raw `.orbapp` of any app to an HTTP response; the editor
   routes may keep serving individual editor-region files (JS/CSS/HTML the editor runs), which is
   how a closed app's editor works today. Add `TestNoRouteServesAClosedContainer`: a server whose
   library has a built-in closed fixture app with a unique marker byte string in its code region;
   request every GET route registered in the mux with plausible query strings (`slug=`/`app=`/
   `name=` set to the fixture slug) and assert no response body contains the marker. Record the
   audit result (route list) as a comment above the test.
8. **No removing a shipped app; Restore retires.** `Drop("app", slug)` for ANY shipped slug
   (in the built-in layer, open or closed, whether or not a directory file exists) refuses with
   the new word key `hub.refuse.drop-shipped-app`, text:
   `{name} ships with Orb Manager and stays in its library; uninstall it from an orb instead`,
   and touches no file. An operator's app (not shipped) deletes exactly as today.
   Since every shipped app is now always listed at the newest of its two copies, "Restore bundled
   apps" can never offer anything: remove `POST /api/library/restore` (route, handler),
   `restorableApps`, `restoreShippedApps`, the payload's `Restorable` field, the page's Restore
   button and its words, and their tests. Seeding: drop the ledger's "deleted, never put back"
   case for OPEN shipped apps only (a missing seeded default-app file is written again at
   launch); themes keep the rule; closed apps are never written.
9. **The page.** In `tabs.js`, an Apps row whose library entry has `shipped: true` gets no
   "Remove from hub library" button (`removeFromLibraryButton` is never built for it); its slot
   shows a muted label with the new word `hub.apps.ships-with-orb-manager`, text
   `ships with Orb Manager`. Operator-added rows keep the button. Nothing in the page offers to
   save, download or export an app file (confirm by grep; there is none today).
10. **Install.** An install (per-row press, Update everything, the automatic arm, the SD card
    path) of a closed app sends the built-in bytes exactly as it sends a directory file today.

## Behaviour and edge cases (each one a test)

- Fresh user library + a src MapFS with `apps/clock.orbapp`, `apps/radar.orbapp`,
  `apps/vendored.json` (radar closed), `themes/radar-scope.orbtheme`: after seeding,
  `apps/clock.orbapp` and `themes/radar-scope.orbtheme` exist, `apps/radar.orbapp` and
  `apps/vendored.json` do not; the ledger has no `apps/radar.orbapp` key.
- Upgrade from an older hub: library holds `apps/radar.orbapp` with the ledger hash of its bytes →
  removed, ledger key gone, did line present. Same but the owner edited it (hash differs) → kept.
  Ledger hash `""` (owner's) → kept. No ledger key → kept.
- A second launch after cleanup: no file written, no line, ledger unchanged (idempotent).
- `/api/library` with a `Builtin` MapFS: radar listed with `builtin: true`, version from the
  built-in bytes; with an older directory copy of radar → the built-in row wins; with a newer
  directory copy → the directory row (no `builtin`).
- `Container("radar")` with no directory copy → the built-in bytes; `Container("clock")` with
  clock only in the built-in layer → nil (open apps never come from it).
- `POST /api/library/rm?kind=app&name=radar` with only a built-in copy → the refusal above, no
  file touched; the same for `name=clock` with a seeded `clock.orbapp` in the directory (the file
  stays). `POST /api/library/rm?kind=app&name=myapp` for an operator's `myapp.orbapp` → deleted,
  as today. `POST /api/library/restore` → 404 (gone).
- The owner deleted the seeded `clock.orbapp` by hand: `/api/library` still lists clock
  (`builtin: true`, `shipped: true`), and the next launch's seed writes the file again.
- UI (`ui_test.go`, the way it tests other rows): a shipped row renders no Remove from hub
  library button and shows the `ships with Orb Manager` label; an operator row renders the
  button.
- A library with `AppsDir == ""` and a `Builtin` layer still lists and installs the closed apps.
- The vendored tests in `vendored_test.go` that check "the library lists it like any other app"
  now use the built-in layer; they must still pass with the real embed (`make embeds` filled).

## Acceptance criteria

1. `cd tools/orb-manager && GOFLAGS=-buildvcs=false go test ./... 2>&1 | tail -5` → `ok` for every
   package (known flaky: `TestThePassParksForADemandAndResumesItsOwnQueue`; re-run it alone if it
   is the only failure).
2. `cd tools/orb-manager && go vet ./...` → clean.
3. `cd tools/orb-manager && go test -run 'Seed|Restor|Builtin|Closed|Library|Vendored|NoRoute' -v . 2>&1 | grep -c '^--- PASS'`
   → the new tests are among them, none FAIL.
4. `make check-sandbox 2>&1 | tail -3` → green apart from its named skips.

## Out of scope

- The automatic arm (step 3), the shelf zip, workflows, fetch tooling (later steps).
- Any change to how open apps or themes are seeded, listed or installed.
- `h_appsImport` with keep=1 of a closed app file the owner holds: unchanged (it is their file).

## Notes

- While you work, run only this step's own tests; run the verify command once at the end of the round, and again only after a fix. The full gate takes about 25 minutes: never poll it with sleeps, and never run it more than the verify needs.
- Ledger semantics are the seed's own: an empty hash means "the owner's"; never delete a file
  whose bytes are not the bytes the hub wrote.
- Words: every user-facing string in `web/words.en.js`; no em dash in any string or comment you
  add.
- The local embeds: `make embeds` with `ORB_VENDOR_MIRROR` set (the verify sets it) fills
  `tools/orb-manager/apps/` with the closed builds; your tests must not depend on them except the
  existing vendored tests.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
