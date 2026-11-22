# SA1 step 5: prove that site downloads come in by hand, then the full gate

## Goal

Slice SA1 (orb-os-net design ruling 58) acceptance: "a design downloaded from the site imports
into Orb Manager, and an app downloaded from its page installs through Import". Steps 1–4
removed every online feature and made the hub LAN-only. This step adds end-to-end tests of the
two hand-carried paths that remain, against the real hub handlers and `internal/orbfake`, and
then runs the repo's full gate over the whole slice. No product code changes are expected; if a
test finds a real defect in a kept import path, fix it in the smallest way and report it.

What the site serves (read-only facts, from the orb-os-net site):

- **A design's Download** (`/t/<id>`) is an `.orbtheme` baked in the browser by the app's own
  editor (the same `baker@1` runtime Orb Manager ships), saved as `<name> by @<handle>.orbtheme`,
  with the theme inside named `<name> by @<handle>` and the design document riding after its
  banks (the same layout `/api/theme/design` reads).
- **An app's Download** (`/a/<slug>/<version>/orbapp`) is the developer's signed `.orbapp`,
  byte for byte: the container followed by its K1 signature trailer (`ORBSIG01` footer,
  `tools/orbsign.py sign-app`).

## Read first

- `tools/orb-manager/libentries.go` 280–340 (`handleLibKeep`: the editor's **Import a file**
  posts the `.orbtheme` bytes to `/api/library/keep?app=<slug>`), and
  `web/runtime/theme@1/session.js` 827–860 (what that import sends).
- `tools/orb-manager/theme_test.go` 40–80 (`fakeOrbHub`, `fakeOrbHubWith`) and
  `theme_design_test.go` (how a theme carrying a design is built and read back through
  `/api/theme/design`).
- `tools/orb-manager/theme_send_test.go` 1–60 (the orb tab's **Import a theme**:
  `/api/theme/upload`, `/api/theme/commit`).
- `tools/orb-manager/library.go` 470–530 (`h_appsImport`: **Import an app**, `?ip=&install=1`),
  `installflow.go` 425–450 (`/api/library/install`), `installflow_test.go` 1655–1671
  (`k1AppHub`).
- `tools/orb-manager/internal/orbfake/apps.go` 140–160 (what the double records about an install).
- `tools/orbsign.py` (`sign-app`, `verify-app`), `tests/fixtures/keys/private/TEST-ONLY-app-a.pem`,
  `tests/fixtures/keys/trusted/`.

## Files owned

- create: `tools/orb-manager/sa1_import_test.go`
- create: `tools/orb-manager/testdata/sa1/` — the signed fixture and how it was made
- modify: `tools/orb-manager/libentries.go`, `tools/orb-manager/library.go`, `tools/orb-manager/installflow.go`, `tools/orb-manager/theme.go` (only if a test finds a real defect; otherwise untouched)

## Contract

### The fixture

`tools/orb-manager/testdata/sa1/pomodoro-signed.orbapp`: made once with
`python3 tools/orbsign.py sign-app --key tests/fixtures/keys/private/TEST-ONLY-app-a.pem tools/orb-manager/apps/pomodoro.orbapp tools/orb-manager/testdata/sa1/pomodoro-signed.orbapp`
and checked with `python3 tools/orbsign.py verify-app --keys-dir tests/fixtures/keys/trusted tools/orb-manager/testdata/sa1/pomodoro-signed.orbapp`
(must print an `ok` verdict). `tools/orb-manager/testdata/sa1/README` (plain text, 3–6 lines)
says what the file is, the two commands, and that it is signed with a TEST-ONLY key. If
`sign-app` needs more arguments than shown, use what its `--help` says and record it there.

### `sa1_import_test.go`

1. `TestASiteDesignDownloadImportsIntoTheLibraryWithNoOrb` — build a site-style `.orbtheme` for
   the clock app named `Aurora by @zion` carrying a valid clock design document (use the
   helpers `theme_design_test.go` uses; if none build a design-carrying container, add a small
   helper in this test file). POST its bytes to `/api/library/keep?app=clock` on the control mux
   with the launch token, as the editor's **Import a file** does. Assert: 200 and ok; `GET
   /api/library` lists a clock theme named exactly `Aurora by @zion`; `GET
   /api/theme/design?name=Aurora%20by%20%40zion` (or the shelf form the handler takes) answers
   the same design bytes that were embedded; no orb was dialled (the test's orbfake saw no
   request, or no orb is configured at all).
2. `TestASiteDesignDownloadImportsThroughAnOrbsThemesTab` — the same file through the orb
   tab's **Import a theme** (`/api/theme/upload?ip=<fake>` as `uploadTheme` posts it) against
   `fakeOrbHub`: the orbfake's card lists `Aurora by @zion`, the store verdict is a success, and
   the hub's shelf keeps a copy under that name.
3. `TestASiteDesignDownloadWithANameTooLongIsRefusedWithASentence` — the same with a name over
   the orb's 55-byte ceiling (`Aurora` padded, then ` by @zion`): refused with a JSON error
   sentence, nothing filed on the shelf or the card.
4. `TestASignedAppFromTheSiteInstallsThroughImport` — POST `testdata/sa1/pomodoro-signed.orbapp`
   to `/api/apps/import?ip=<fake>&install=1` (the Apps tab's **Import an app** then Install) on
   a hub wired to an orbfake (`k1AppHub` style, empty temp library). Assert: the shelf holds
   `pomodoro.orbapp` whose sha256 equals the fixture's (the trailer is kept byte for byte); the
   card file the orbfake received has the same sha256; the orbfake's install door was called for
   `pomodoro` and its apps list shows it installed.
5. `TestAnAppImportThatIsNotAnOrbappIsRefused` — an `.orbtheme`'s bytes and 1 KB of zeros posted
   to `/api/apps/import` are each refused with a sentence and nothing reaches the shelf or card.
6. `TestTheManualImportsNeverLeaveTheLAN` — run tests 1, 2 and 4's flows in one hub whose
   `http.DefaultTransport` is replaced for the test's duration (restored in `t.Cleanup`) by a
   `RoundTripper` that fails the test on any call, and whose every dial goes through
   `lanonly`: assert the flows still pass (they only ever dial the loopback orbfake) and the
   failing transport was never called.

Every request carries the launch token the way neighbouring tests do; nothing is skipped.

## Behaviour and edge cases

- If `checkThemeName` or the shelf refuses `Aurora by @zion`, that is a defect in a kept path
  (the site names every download this way): fix it and report it.
- Tests use temp dirs for the library and state; nothing writes the real config dir (the
  host's `XDG_CONFIG_HOME` is not trusted: set `HOME` and `XDG_CONFIG_HOME` to temp dirs if the
  hub reads them).

## Acceptance criteria

1. `python3 tools/orbsign.py verify-app --keys-dir tests/fixtures/keys/trusted tools/orb-manager/testdata/sa1/pomodoro-signed.orbapp` → an `ok` verdict
2. `cd tools/orb-manager && go test -count=1 -run 'TestASiteDesign|TestASignedAppFromTheSite|TestAnAppImportThatIsNot|TestTheManualImportsNeverLeaveTheLAN' -v . 2>&1 | grep -c '^--- PASS'` → 6
3. `bash docs/specs/sa1-gate.sh` → last line `sa1-gate: green`

## Out of scope

- No new routes, buttons or import doors; no change to the web page.
- Do not modify: `tools/orb-manager/web/**`, `tools/orb-manager/internal/**`, `docs/**`,
  `apps/**`, `.github/**`, `main/**`, `tests/fixtures/**`, `tools/orbsign.py`,
  `dependencies.lock` (the gate rewrites it and restores it; never commit it).

## Notes

- Run as a non-root user if you can; two unrelated tests fail as root.
- `docs/specs/sa1-gate.sh` is the lead's full gate (K1 verify scripts, check-sandbox, the Go
  suite, the host signature tests, the firmware build, the app version check). It takes a long
  time; run it once your tests pass, not after every edit. A failure in it outside this slice's
  files is reported, not patched.
