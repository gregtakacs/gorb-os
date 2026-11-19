# SA1 step 1: take the orb-studio.net faces out of Orb Manager's page

## Goal

Slice SA1 (orb-os-net design ruling 58): Orb Manager is a standalone product and never talks to
the internet. Its `-site` switch and everything behind it are **removed, not switched off**. This
step removes the human-facing half from the hub's own page (`tools/orb-manager/web/index.html`,
`web/app.js`, `web/tabs.js`, `web/app.css`) and the Go tests that pin those faces. Steps 2 and 3
remove the Go routes and clients behind them; step 4 makes the hub LAN-only; step 5 adds the
manual-import tests.

Everything this step removes is already hidden unless the hub was started with `-site`, so no Go
route changes here and nothing a default hub shows changes except that dead markup and code go.

## Read first

- `tools/orb-manager/web/index.html` lines 40–100 (the Theme library section and the Updates
  section), 455–510 (the Apps card's A1 parts: `#mn-site-withdrawn`, `#mn-site-apps`), 870–925
  (the Upload dialog `#up-mask`).
- `tools/orb-manager/web/app.js`: grep `"/api/site`, `"/api/updates`, `"/api/release`, `site`,
  `Site`, `inbox`, `Inbox`, `upd`, `orbOnly`, `orb-themes`. The site code sits mostly in
  5250–6700, plus callers elsewhere (boot, `loadLibThemes`, library rows' origin chips, badges).
- `tools/orb-manager/web/tabs.js` 1595–1615 and 1830–1990 (A1's store reader on the Apps face:
  `siteStoreOpen`, `siteCatalog`, `siteAppsToOffer`, withdrawn banner) and 166 (`warmBadges`).
- `tools/orb-manager/ui_test.go`, `webui_test.go`, `jscheck_test.go`: the tests that read the page.
  `TestSiteImportDoorInTheLibrary` (ui_test.go:1741) and `TestSiteUISectionIsThereAndShut` (1906)
  are examples of pins of removed behaviour.

## Files owned

- modify: `tools/orb-manager/web/index.html`, `tools/orb-manager/web/app.js`, `tools/orb-manager/web/tabs.js`, `tools/orb-manager/web/app.css`
- modify: `tools/orb-manager/ui_test.go`, `tools/orb-manager/webui_test.go`, `tools/orb-manager/jscheck_test.go`
- modify: `tools/orb-manager/appstore_test.go`, `tools/orb-manager/siteimport_test.go` (only to delete or trim the test functions that read the page's removed faces: TestSiteAppsFaceReaderExists, TestSiteAppsGetAppsSectionIsThereAndShut, TestSiteAppsWithdrawnBannerOnAppsTab, the page lines of TestSiteBundleCarriesItsSchema, the page line of TestSiteDoorShutWithoutTheFlag)

## Contract

Remove from the page, with every JS function, variable, event handler, timer and CSS rule that
exists only for them:

1. **Import from orb-studio.net** (H1): `#mn-site-btn`, `#mn-site-row` and everything inside it
   (`#mn-site-link`, `#mn-site-go`, `#mn-site-state`), the import ticket flow that opens the
   editor with `?import=` (`siteImportPress`, `finishSiteImport`, `siteImportEnded`,
   `siteImportLanded`, `siteImportClosed`, the `wasImport` branch), and the import-by-design-id
   press.
2. **Linking / Connect** (H2): `#mn-site-connect-block`, `#mn-site-connect`, `#mn-site-conn`,
   `#mn-site-designs-block`, `#mn-site-linked`, `#mn-site-disconnect`, `#mn-site-designs`,
   `#mn-lib-reconnect`, `drawSiteLink`, `loadSiteDesigns`, the link-status poll.
3. **Inbox / Send** (H3): every inbox row, tray, button and poll that reads `/api/site/inbox*`.
4. **Upload** (H4): `#mn-lib-upload` and the whole Upload dialog (`#up-mask` … `#up-close`, every
   `up-*` id), its JS and its CSS.
5. **Get apps from orb-studio.net** (A1): `#mn-site-apps` (+ `-state`, `-list`),
   `#mn-site-withdrawn`, `siteApps`, `siteAppAdd`, `siteAppsCache`, `siteAppsDoorShut`,
   `siteStoreOpen`, `siteCatalog`, `siteCatalogEntry`, `siteAppsToOffer`, the amber "site" chips and
   the "from orb-studio.net" origin chips on library/app rows, and any update offer that comes
   from the store.
6. **The Updates list and the release check** (G3): `#mn-updates` (+ `-count`, `-list`, `-state`),
   `#mn-updall*`, `#mn-updatebadge`, `loadUpdates`, `postUpdate`, the skip/keep/apply presses, the
   Orb Manager release row and anything reading `/api/release/latest`.
7. **Themes that live only on an orb** (H3 step 4): anything reading `/api/site/orb-themes*`.
8. The page's reading of `libCache.site` / the library's `site` flag: no code path may branch on it.

After this step `web/index.html`, `web/app.js`, `web/tabs.js` and `web/app.css` contain none of:
`orb-studio`, `/api/site/`, `/api/updates`, `/api/release/`, `mn-site-`, `mn-lib-upload`,
`mn-lib-reconnect`, `mn-updates`, `mn-updall`, `mn-updatebadge`, `id="up-`, `#up-`, `siteApps`,
`siteImport`, `.site ===`, `.site==`.

Keep exactly as they are (these are local, and they stay):

- `#mn-up-btn` "Import a theme" and `#mn-fw-file` on an orb's Themes tab, `uploadTheme`,
  `commitTheme`, `pendingReplace` (the orb-tab .orbtheme import; the `up` in their names is
  *not* the Upload dialog).
- `#mn-lib-list`, `#mn-lib-state`, `#mn-lib-where`, `loadLibThemes` (minus its site branches).
- "Import an app" (`/api/apps/import`) and every Install press.
- The per-tab amber update buttons for firmware (from the built-in bundle) and for apps on the
  shelf: they read local state, not the site.
- Everything under `tools/orb-manager/web/runtime/` (the editors' runtime; the website serves
  the same files, so this slice does not touch them), `web/vendor/`, `web/cities.json`.
- The Maps tool, the home location card and its map (step 4 changes those, not this step).

Copy: the comment above `#mn-libthemes` that calls it "the only door onto orb-studio.net" is
rewritten to describe the shelf only. The hint under the list stays: "The themes Orb Manager
keeps. Open an orb and its Themes tab to put one on it."

## Behaviour and edge cases

- The page still loads with no JS error and with no element id the scripts look up missing
  (`TestPageScriptIdsAllExistInTheMarkup` is the check; it must pass unmodified).
- `jscheck_test.go`'s structural checks (balanced groups, declared names, prose in comments,
  scope checker) must pass on the edited files.
- A test that pins a removed face is **deleted** (whole test function, or the rows of a table
  that name removed ids). A test that pins a face that stays but also mentions a removed one is
  **updated** to drop the removed part only. Never loosen a check on what remains. List every
  deleted and updated test function in the report.
- Add one test, `TestThePageHasNoSiteDoor` in `ui_test.go`, that reads the four files from
  `webFS` (or disk, as the neighbouring tests do) and fails naming the file and the word for any
  of the forbidden words listed in the Contract.

## Acceptance criteria

1. `cd tools/orb-manager && go vet ./... && go test -count=1 -run 'Page|UI|JS|Index|AppJS|Site|Library|Theme|Web' .` → ok
2. `node --check tools/orb-manager/web/app.js && node --check tools/orb-manager/web/tabs.js` → no output, exit 0
3. `! grep -nE 'orb-studio|/api/site/|/api/updates|/api/release/|mn-site-|mn-lib-upload|mn-lib-reconnect|mn-updates|mn-updall|mn-updatebadge|id="up-|#up-|siteApps|siteImport' tools/orb-manager/web/index.html tools/orb-manager/web/app.js tools/orb-manager/web/tabs.js tools/orb-manager/web/app.css` → no match
4. `grep -c 'id="mn-up-btn"' tools/orb-manager/web/index.html` → 1
5. `sh docs/specs/s3-gotest.sh` → `go test: all green` (the full Go suite)

## Out of scope

- Any `.go` file other than the three test files listed (routes stay registered behind `-site`
  until step 3).
- Do not modify: `tools/orb-manager/web/runtime/**`, `tools/orb-manager/web/vendor/**`,
  `docs/specs/**`, `tools/orb-manager/README.md`.
- No new features, no restyling of what remains.

## Notes

- Run the Go tests as a non-root user if you can; two unrelated tests fail as root.
- A function that is shared between a removed face and a kept one stays, with the removed
  callers' branches taken out.
