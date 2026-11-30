# Orb Manager: closed apps are built in, never written to disk

## Goal

Slice v1916-shelf, step 2 of 6. Owner ruling 2026-11-30 (`docs/specs/vendored-shelf-design.md`
§11): the closed apps (the rows of `tools/orb-manager/apps/vendored.json`: radar, weather,
pomodoro, color_picker) are built into Orb Manager and never handed out as files. Today
`seed.go`'s `seedUserLibrary` copies every shipped `.orbapp`, closed ones included, into
`<user config>/orb-manager/apps`. After this step a closed app is never written into the user
library; it is listed, installed onto an orb (SD card + install) and opened in its editor straight
from the copy compiled into the binary. Copies an earlier version seeded and nobody touched are
removed at launch. Open apps (clock, news, flights) keep today's behaviour exactly.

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
   Absent everywhere: `(nil, false, nil)`. An open slug never comes from the built-in layer.
5. **Listing.** `func (l *Library) listApps(out *LibraryPayload)` = `listAppLibrary(l.AppsDir,
   out)` when `AppsDir != ""`, then for each closed slug with a built-in copy: if the directory
   row exists and `appBytes` picks the directory copy, keep it; if `appBytes` picks the built-in
   copy, replace or add the row built from the built-in bytes (same fields as a directory row,
   `File: "<slug>.orbapp"`) with the new field `Builtin bool \`json:"builtin,omitempty"\`` true.
   Rows stay sorted by slug. Every former `listAppLibrary(lib.AppsDir, p)` caller (h_library,
   installflow.go's four, seed.go's `restoreShippedApps`) calls `lib.listApps(p)` instead, and a
   guard `if lib.AppsDir == ""` in front of one of these, or in front of a `Container` call in
   installflow.go/editor.go/runtime.go, must not hide a built-in app (call through; `Container`
   answers nil for an open slug when there is no directory).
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
8. **Removing and restoring.** `Drop("app", slug)` for a slug with no directory file but a
   built-in copy refuses with the new word key `hub.refuse.drop-built-in-app`, text:
   `{name} is built into Orb Manager, so there is no file to delete` (a directory copy of a closed
   slug can still be deleted, after which the built-in row shows). `restorableApps` and
   `restoreShippedApps` skip closed slugs entirely.
9. **The page.** In `tabs.js`, an Apps row whose library entry has `builtin: true` gets no
   "Remove from hub library" button; its slot shows a muted label with the new word
   `hub.apps.built-into-orb-manager`, text `built into Orb Manager`. Nothing in the page offers
   to save, download or export an app file (confirm by grep; there is none today).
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
  file touched. `POST /api/library/restore` never writes a closed slug.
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

- Ledger semantics are the seed's own: an empty hash means "the owner's"; never delete a file
  whose bytes are not the bytes the hub wrote.
- Words: every user-facing string in `web/words.en.js`; no em dash in any string or comment you
  add.
- The local embeds: `make embeds` with `ORB_VENDOR_MIRROR` set (the verify sets it) fills
  `tools/orb-manager/apps/` with the closed builds; your tests must not depend on them except the
  existing vendored tests.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
