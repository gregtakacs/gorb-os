# SA1 step 3: remove import by link, linking, the inbox, Upload, the asset doors and the `-site` switch

## Goal

Slice SA1 (orb-os-net design ruling 58): Orb Manager never talks to the internet, and the `-site`
switch and everything behind it are removed, not switched off. Step 1 removed the page's faces,
step 2 removed Get apps, Updates, the release check and orb-only adoption. This step removes the
rest: **H1** import from a link (`siteimport.go`, the ticket store, `/api/site/{import,bundle,keep}`
on both ports), **H2** linking (`sitelink.go`, the loopback PKCE connect, `site-link.json`,
`/api/site/{connect,link-status,designs,disconnect}`), **H3** the inbox (`siteinbox.go`, its
minute loop, `site-inbox/`, `/api/site/inbox*`), **H4** Upload (`siteupload.go`,
`/api/site/{upload,local-designs}`), **L1** the editor-port asset doors (`siteassets.go`,
`/api/assets`, `/api/asset`, `gorbHostHubScript`), the S3 site bounds (`sitelimits.go`), the
theme provenance sidecars (`ThemeOrigin`), the install id, the `-site` flag, `siteHidden`,
`GORB_SITE`, and the README's account of all of it.

Content still moves by hand: a design downloaded from the site (a `.orbtheme`) goes in through
the orb's Themes tab **Import a theme** or the editor's **Import a file**; a signed `.orbapp`
through **Import an app**. Those local doors stay exactly as they are.

## Read first

- `tools/orb-manager/main.go`: Server fields 140–182 (`siteTickets`, `siteInboxMu`, `siteLinkMu`,
  `siteAttempt`, `siteHidden`, `siteClient`), 340–350 (`installID`), 520–545 (flags, the `-site`
  flag), 760–770 (`s.siteHidden = !site`), 900–910 (inbox loop), 1418–1445 (route block).
- `tools/orb-manager/editororigin.go` 213–240 (`gorbHostHubScript`, `liveSiteLink`), 585–600
  (editor-port site routes), 785–800 (`siteJSONString` use), 885–900 (`editorScopeTicket`).
- `tools/orb-manager/sitelimits.go` 1195–1235: `checkThemeName`, used by `designs.go` and
  `libentries.go` — it stays (moved).
- `tools/orb-manager/libentries.go` 35–45, 120–130, 360–370 and `library.go` 160–170, 220–260,
  375–385, 660–670 (`ThemeOrigin`, `readThemeOrigin`, `removeThemeOrigin`, `themeOriginPath`,
  `Library.Site`).
- `tools/orb-manager/state.go` 70–75, 99–110, 150, 190–200, 300–310 (`InstallID`).
- `tools/orb-manager/editor_gate_test.go` 160–175 and 560–600, `editororigin_test.go` 475–485 and
  545–565: rows that list `/api/site/*` routes.
- `tools/orb-manager/library.go` `removeLegacySidecar` (step 2 added it) — reuse it for themes.
- `tools/orb-manager/README.md` sections "Newer than this hub" (~860), "Import from
  orb-studio.net" (~884), "Updates" (~902), the editor-port list (~144), line ~717, and
  "Endpoints" (~989).
- `tools/orb-manager/web/runtime/_selftest/editor-origin-live.js`: its `import-from-site`
  scenario and `-site` flag (lines ~17–30, 230–255, 560–620, 650–660, 818, 1089–1150).

## Files owned

- delete: `tools/orb-manager/siteimport.go`, `tools/orb-manager/siteimport_test.go`
- delete: `tools/orb-manager/sitelink.go`, `tools/orb-manager/sitelink_test.go`
- delete: `tools/orb-manager/siteinbox.go`, `tools/orb-manager/siteinbox_test.go`
- delete: `tools/orb-manager/siteupload.go`, `tools/orb-manager/siteupload_test.go`
- delete: `tools/orb-manager/siteassets.go`, `tools/orb-manager/siteassets_test.go`
- delete: `tools/orb-manager/sitelimits.go`, `tools/orb-manager/sitelimits_test.go`
- delete: `tools/orb-manager/theme_send_test.go` only if every test in it pins removed code (it is about sends to an orb, so expect to keep it)
- create: `tools/orb-manager/themename.go`, `tools/orb-manager/themename_test.go` — `checkThemeName` and its tests, moved
- modify: `tools/orb-manager/main.go`, `tools/orb-manager/editororigin.go`, `tools/orb-manager/library.go`, `tools/orb-manager/libentries.go`, `tools/orb-manager/state.go`, `tools/orb-manager/designs.go`, `tools/orb-manager/seed.go`
- modify: `tools/orb-manager/*_test.go` (only tests that reference deleted code or pin removed routes)
- modify: `tools/orb-manager/sa1_removed_test.go` — extend step 2's test
- modify: `tools/orb-manager/README.md`
- modify: `tools/orb-manager/web/runtime/_selftest/editor-origin-live.js`

## Contract

1. The six `site*.go` files and their tests are deleted. Nothing in `tools/orb-manager/*.go`
   (tests included) names `siteHidden`, `GORB_SITE`, `siteReleaseBase`, `defaultSiteBase`,
   `siteHTTP`, `siteClient`, `siteTicket`, `tickets()`, `siteInbox`, `siteAttempt`,
   `siteLinkMu`, `liveSiteLink`, `gorbHostHubScript`, `editorScopeTicket`, `ThemeOrigin`,
   `readThemeOrigin`, `removeThemeOrigin`, `themeOriginPath`, `installID`, `InstallID`,
   `mintInstallID`, `orb-studio`, `takacsfamily`, `/api/hub/`, `/api/site/`.
2. **The flag is gone.** `orb-manager -site` is an unknown flag: the binary exits non-zero with
   Go's own `flag provided but not defined: -site` message. Add
   `TestTheSiteFlagIsUnknown` in `sa1_removed_test.go` that builds the flag set the way `main`
   does (factor a `newFlagSet()` or equivalent only if `main.go` has no testable seam; keep the
   change minimal) or runs the built test binary's main through an existing seam the other
   flag tests use (see `quit_test.go` / `boot_test.go` for how flags are tested today).
3. **Routes**: `sa1_removed_test.go`'s table now also covers `/api/site/import`,
   `/api/site/bundle`, `/api/site/keep`, `/api/site/connect`, `/api/site/link-status`,
   `/api/site/designs`, `/api/site/disconnect`, `/api/site/upload`, `/api/site/local-designs`,
   `/api/site/inbox`, `/api/site/inbox/add`, `/api/site/inbox/dismiss` on the **control** port and
   `/api/site/bundle`, `/api/site/keep`, `/api/assets`, `/api/asset` on the **editor** port: each
   answers 404 with a valid token (and a valid editor token for the editor port).
4. **Editor documents**: an editor document is served with the token shim only; no
   `window.GorbHost` script is inserted on any path. The existing editor-origin tests that pin
   the unlinked document keep passing unmodified; tests that pin the linked insertion are
   deleted.
5. **checkThemeName** moves verbatim into `themename.go` together with everything it needs
   (`themeNameOK`, `sharedNameSep`, `themeNameRe`, `handleRe`, `themeNameRefusalChars`, and any
   other constant they use), with the tests that exercised them (from `sitelimits_test.go` and
   elsewhere) in `themename_test.go`. The shared form `<name> by @<handle>` stays a legal theme
   name: it is exactly what a design downloaded from the site is called (step 5 imports one).
   `themename_test.go` must include `Aurora by @zion` accepted, `Aurora by @` and ` by @zion`
   refused. Nothing else from `sitelimits.go` is kept (`checkSharedName` and the bundle, art
   and SVG checks served only the link import).
6. **Theme provenance**: no `.orbtheme.origin.json` is read or written and theme rows carry no
   `origin` field. On replace and delete of a shelf theme, `removeLegacySidecar` removes a
   legacy sidecar (step 2's helper). `GET /api/library` loses its `site` field.
7. **Install id**: `State.InstallID` and `Server.installID` are gone; an old `state.json` that
   carries `"installId"` loads and the next save drops it (extend step 2's
   `TestAnOldStateFileWithUpdateChoicesStillLoads` or add a sibling).
8. **Leftover files from older hubs**: `site-link.json` and `site-inbox/` in the config dir are
   left alone (not read, not deleted, not an error). Say so in the README.
9. **README** (`tools/orb-manager/README.md`): delete the sections "Newer than this hub",
   "Import from orb-studio.net" and "Updates", and every other sentence about the site link,
   the inbox, Upload, Get apps, the release check, `GORB_SITE` or `-site` (including Endpoints
   rows). Add one section `### No internet` under "Run it" with this text (verbatim):

   > Orb Manager talks only to the orbs on your network and to this computer. It has no
   > account, no sign-in and no online features: it never contacts orb-studio.net or any other
   > internet host. Content moves by hand. A design you downloaded from orb-studio.net is an
   > `.orbtheme` file: open an orb, its **Themes** tab, and press **Import a theme**, or use
   > **Import a file** in the app's editor to put it in the Theme library without an orb. An app
   > is its signed `.orbapp` file: press **Import an app** on the Apps tab, then **Install**.
   > The apps that ship with Orb Manager are already on its shelf. An Orb Manager that once
   > linked to the site may still hold `site-link.json` and a `site-inbox` folder in its config
   > directory; nothing reads them now, and you may delete them.

10. **editor-origin-live.js**: drop the `import-from-site` scenario, the stand-in site, the
    `-site` flag in the hub's argv, and the `control:site/import` / `ticket:site-*` probes; the
    other scenarios stay as they are. `node --check` passes. (It needs Chromium and is not part
    of the gate; do not try to run it.)

## Behaviour and edge cases

- Deleted tests: everything in the deleted files. In kept files, a test or table row that pins a
  removed route, field or flag is deleted; one that also pins something that stays is updated to
  drop only the removed part. Report each by name. Never loosen what remains (the editor gate's
  scope checks, the CSP, `requireControl`, the token rules).
- The remaining editor-port routes, their scopes and their CSP are unchanged. `editor_gate_test.go`
  and `editororigin_test.go` still assert every remaining editor route's gate.
- Local import stays: `/api/library/keep` (the editor's **Import a file**), `/api/theme/upload`
  and `/api/theme/commit` (the orb tab's **Import a theme**), `/api/apps/import`,
  `/api/library/install`, `/api/design/save`.

## Acceptance criteria

1. `test ! -e tools/orb-manager/siteimport.go -a ! -e tools/orb-manager/sitelink.go -a ! -e tools/orb-manager/siteinbox.go -a ! -e tools/orb-manager/siteupload.go -a ! -e tools/orb-manager/siteassets.go -a ! -e tools/orb-manager/sitelimits.go` → exit 0
2. `! grep -nE 'siteHidden|GORB_SITE|siteReleaseBase|defaultSiteBase|siteHTTP|siteClient|siteTicket|siteInbox|siteAttempt|siteLinkMu|liveSiteLink|gorbHostHubScript|editorScopeTicket|ThemeOrigin|readThemeOrigin|removeThemeOrigin|themeOriginPath|installID|InstallID|mintInstallID|orb-studio|takacsfamily|/api/hub/|/api/site/' tools/orb-manager/*.go` → no match (except the string literals inside `sa1_removed_test.go`'s route table; exclude that file: `grep -v '^tools/orb-manager/sa1_removed_test.go:'`)
3. `! grep -nE 'GORB_SITE|/api/site|/api/hub|-site\b|takacsfamily' tools/orb-manager/README.md && grep -q '^### No internet' tools/orb-manager/README.md` → exit 0; every remaining `orb-studio` in the README is inside the No internet section
4. `node --check tools/orb-manager/web/runtime/_selftest/editor-origin-live.js` → exit 0
5. `cd tools/orb-manager && go build -o /tmp/sa1-om . && { /tmp/sa1-om -site -no-window 2>&1; true; } | grep -q 'flag provided but not defined: -site'` → exit 0
6. `sh docs/specs/s3-gotest.sh` → `go test: all green`

## Out of scope

- Do not touch `tools/orb-manager/web/` except the one selftest file named above; never
  `web/runtime/{theme@1,studio@1,host@1,support@1,baker@1,ui@1,maps@1}/**` (the site serves the
  same runtime; its `?import=` branch and `library` flag stay as they are).
- Do not touch `tools/orb-manager/internal/**`, `apps/**` (including `apps/sdk/orbsdk.py`'s
  `publish`, a developer tool), `tools/publish_shelf.py`, `.github/**`, `docs/**`.
- Maps, the dialers and LAN rules are step 4's.

## Notes

- Run Go tests as a non-root user if you can; two unrelated tests fail as root.
- When a deleted file held a helper that a kept file also uses (beyond `checkThemeName`), move
  that helper into the kept file that uses it and say so; do not keep a helper nothing uses.
