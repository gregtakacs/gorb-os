# SA1 step 2: remove Get apps, the Updates list, the release check and orb-only adoption from the hub

## Goal

Slice SA1 (orb-os-net design ruling 58): Orb Manager never talks to the internet; the `-site`
switch and everything behind it are removed, not switched off. Step 1 removed the page's faces.
This step removes the Go side of four of the site features: **A1** (Get apps from orb-studio.net
and the `.orbapp.origin.json` provenance), **G3** (the Updates list `/api/updates*` and its stored
refusals), the **release check** (`release.go`, `/api/release/latest`, the daily loop), and **H3
step 4** (`orbonly.go`, `/api/site/orb-themes*`). Step 3 removes the rest (import by link,
linking, inbox, upload, assets, the `-site` flag itself).

## Read first

- `tools/orb-manager/main.go` 140–180 (Server fields), 340–360 (`rel`), 800–830 (the release
  loop start), 1418–1445 (`if !s.siteHidden { … }` route block).
- `tools/orb-manager/appstore.go`, `updates.go`, `release.go`, `orbonly.go` — the four files this
  step deletes; read their headers to know what goes.
- `tools/orb-manager/library.go` 150–170, 220–260, 320–340, 515–530, 665–680 (`AppOrigin` on app
  rows, `readAppOrigin`, `removeAppOrigin`, `appOriginPath`), `seed.go` 120–130 and 240–250,
  `libentries.go` and `library.go` callers of `orbOnlyForget` / `orbOnlyThemeFacts`.
- `tools/orb-manager/state.go` 56–95, 140–200 (`UpdateChoices`, `UpdateChoice`).
- `tools/orb-manager/siteimport.go`: `updates.go` and `orbonly.go` call into it (resolve,
  bake). Those callers go; `siteimport.go` itself stays until step 3 and must still compile.

## Files owned

- delete: `tools/orb-manager/appstore.go`, `tools/orb-manager/appstore_test.go`, `tools/orb-manager/appstore_add_test.go`
- delete: `tools/orb-manager/updates.go`, `tools/orb-manager/updates_test.go`, `tools/orb-manager/updates_rename_test.go`
- delete: `tools/orb-manager/release.go`, `tools/orb-manager/release_test.go`
- delete: `tools/orb-manager/orbonly.go`, `tools/orb-manager/orbonly_test.go`, `tools/orb-manager/sitename_test.go`
- modify: `tools/orb-manager/main.go`, `tools/orb-manager/library.go`, `tools/orb-manager/libentries.go`, `tools/orb-manager/seed.go`, `tools/orb-manager/state.go`
- modify: `tools/orb-manager/siteimport.go`, `tools/orb-manager/sitelink.go`, `tools/orb-manager/siteinbox.go` (only to drop calls into deleted code)
- modify: `tools/orb-manager/*_test.go` (only tests that reference deleted code or pin removed routes)

## Contract

1. The four files above and their tests are deleted. `sitename_test.go` goes with them (it pins
   the Updates list's by-name rename, an H3/G3 feature).
2. `main.go`: no `releaseCheckLoop` goroutine, no `rel releaseInfo` field, no
   `siteCatalogue`, no `themeBake` field, no `routesAppStore` / `routesUpdates` / `routesOrbOnly`
   / `/api/release/latest` registration. The rest of the `!s.siteHidden` block stays for step 3.
3. `GORB_SITE` / `siteReleaseBase()` / `defaultSiteBase` lived in `release.go`; the code that
   still needs them in step 2 (siteimport, sitelink, siteinbox, siteupload, siteassets,
   sitelimits) gets them from a minimal copy moved into `sitelink.go`, which step 3 deletes.
   Do not keep any other release-check code.
4. **App provenance** (A1 §7.3): `AppOrigin`, `readAppOrigin`, `appOriginPath`, the `origin`
   field on app rows of `GET /api/library`, and every write of a `.orbapp.origin.json` are gone.
   Where the code removed a stale sidecar on replace or delete (library.go ~525 and ~673,
   seed.go ~127 and ~244), replace that with one helper
   `removeLegacySidecar(path string) error` in `library.go` that deletes `path + ".origin.json"`
   and treats "not exist" as success, so a library from an older version leaves no orphan files.
   Theme sidecars (`ThemeOrigin`, `.orbtheme.origin.json`) are step 3's; leave them.
5. **Updates state**: `State.UpdateChoices`, `UpdateChoice` and everything reading them are gone.
   A `state.json` written by an older hub that still carries `"updateChoices"` (and every other
   field) loads without error, and the next save drops `updateChoices`.
   Add `TestAnOldStateFileWithUpdateChoicesStillLoads` in `state_test.go`.
6. **Orb-only adoption** (`orbOnlyForget`, `orbOnlyThemeFacts`): callers in `library.go` and
   `libentries.go` drop the calls; nothing else changes in those handlers' answers.
7. The routes `/api/site/apps`, `/api/site/apps/add`, `/api/updates`, `/api/updates/skip`,
   `/api/updates/keep`, `/api/updates/apply`, `/api/release/latest`, `/api/site/orb-themes`,
   `/api/site/orb-themes/adopt` answer **404** on the control port for a hub built with the
   `-site` field on (`s.siteHidden = false`) and with it off. Add
   `TestStoreAndUpdatesDoorsAreGone` (new file `sa1_removed_test.go`) driving the real mux
   (`newHub()` plus the route registration main uses) with a valid launch token, asserting 404
   for each route and both methods it used to take.

## Behaviour and edge cases

- Tests that exist only for deleted code are deleted. A test in a file this step keeps that
  pins a removed route or field is deleted if that is all it pins, or updated to drop that part
  only. Report each deleted and updated test by name.
- Nothing about local import (`/api/apps/import`), install, the shelf listing of apps and
  themes, the built-in shelf apps (`seed.go`), the firmware bundle and K1 version order changes.
  `seed_test.go`, `library_test.go`, `installflow_test.go`, `shelfkeep` behaviour stay green
  without loosening.
- A shelf directory holding a legacy `clock.orbapp.origin.json` beside `clock.orbapp` lists one
  app row (not two, and no error), and deleting that app removes both files. Add
  `TestALegacyAppSidecarIsNoRowAndGoesWithItsApp` in `library_test.go`.

## Acceptance criteria

1. `test ! -e tools/orb-manager/appstore.go && test ! -e tools/orb-manager/updates.go && test ! -e tools/orb-manager/release.go && test ! -e tools/orb-manager/orbonly.go` → exit 0
2. `! grep -nE 'AppOrigin|readAppOrigin|appOriginPath|UpdateChoice|releaseCheckLoop|releaseInfo|routesAppStore|routesUpdates|routesOrbOnly|orbOnlyForget|orbOnlyThemeFacts|siteCatalogue|themeBake|siteBakeFn' tools/orb-manager/*.go` → no match
3. `cd tools/orb-manager && go test -count=1 -run 'TestStoreAndUpdatesDoorsAreGone|TestAnOldStateFileWithUpdateChoicesStillLoads|TestALegacyAppSidecarIsNoRowAndGoesWithItsApp' -v . 2>&1 | grep -c '^--- PASS'` → 3
4. `sh docs/specs/s3-gotest.sh` → `go test: all green`

## Out of scope

- Do not touch `tools/orb-manager/web/**` (step 1 finished it), `tools/orb-manager/internal/**`,
  `docs/**`, `tools/orb-manager/README.md`, `apps/**`, `.github/**`.
- Do not delete `siteimport.go`, `sitelink.go`, `siteinbox.go`, `siteupload.go`,
  `siteassets.go`, `sitelimits.go` or the `-site` flag: step 3 does that.

## Notes

- Run Go tests as a non-root user if you can; two unrelated tests fail as root.
- `TestThePassParksForADemandAndResumesItsOwnQueue` is a known flaky test; s3-gotest.sh re-runs it.
