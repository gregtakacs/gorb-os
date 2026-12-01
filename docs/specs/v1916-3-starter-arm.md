# The automatic arm sends Clock, News and Flights, two themes each

## Goal

Slice v1916-shelf, step 3 of 6. `docs/app-platform-plan.md` §72 (owner 2026-11-30): Orb Manager's
automatic install on a fresh orb sends Clock, News and Flights, each with two themes; each app
wears the first of its pair and the second waits on the card. Today the arm sends only the clock
(D36). The second theme of each app is art that does not exist yet: build the plumbing so a
second theme per app is picked up from the shipped stock when present, and prove it with fixture
themes. The arm still runs only on a fresh slate, so it never refills an orb its owner emptied.

## Read first

- `docs/app-platform-plan.md` §72 (line ≈8751).
- `tools/orb-manager/installflow.go`: the header comment (lines 20-41), `h_libraryInstall`
  (≈530-705), `installRun` (≈738-1060, the slug loop and the theme steps), `cardHoldsSeed`,
  `keepsOwners`, `seedSlug` (≈393-440), `installTheme` (≈1686-1800).
- `tools/orb-manager/library.go` `appTheme`, `appThemeID`, `hasAppTheme` (≈885-930) and
  `libentries.go` `shelfThemes`.
- `tools/orb-manager/seedverify.go` — `verifySeed`, `verifySeedRun`, `verifySeededGlass`.
- `tools/orb-manager/internal/orbnet/themes.go` `ThemeUploadProgress` / `ThemeUpgradeProgress`
  (≈486-530): the second files a theme on the card WITHOUT choosing it (needs firmware
  `removeNoRebootFW`, theme.go:1193).
- `tools/rebake_shelf.py` `DEFAULTS` (line ≈49): each app's shipped default theme file.
- `tools/orb-manager/web/app.js` `autoInstall` (≈2093-2200) and `streamInstall` (≈2272).
- `tools/orb-manager/installflow_test.go`, `seedverify_test.go`, `library_test.go` ≈440-470 —
  the fake device and how the automatic arm is tested today.

## Files owned

- modify: `tools/orb-manager/installflow.go`, `tools/orb-manager/library.go`,
  `tools/orb-manager/seedverify.go`, `tools/orb-manager/seed.go`
- modify: `tools/orb-manager/web/app.js`, `tools/orb-manager/web/words.en.js`
- modify: `tools/orb-manager/installflow_test.go`, `tools/orb-manager/seedverify_test.go`,
  `tools/orb-manager/library_test.go`, `tools/orb-manager/seed_test.go`,
  `tools/orb-manager/ui_test.go`
- create: `tools/orb-manager/starter_test.go`

## Contract

1. **The starter set**, one table in `seed.go` (Go, the hub's single source):
   ```go
   // starterApps is what a fresh orb gets from the automatic arm (app-platform-plan §72): each
   // app with the shelf default it wears (tools/rebake_shelf.py DEFAULTS) ...
   var starterApps = []starterApp{
       {Slug: "clock", Wears: "skeleton.orbtheme"},
       {Slug: "news", Wears: "news-scope.orbtheme"},
       {Slug: "flights", Wears: "flights-scope.orbtheme"},
   }
   ```
   A test reads `tools/rebake_shelf.py` and holds every `Wears` to its `DEFAULTS` entry (regex on
   the `DEFAULTS = {...}` line), so the two cannot drift. The test must accept BOTH shapes of
   that line: today's `{"clock": "skeleton.orbtheme", ...}` and the shape a coming branch
   (v1916-themes) lands, a list per app with the worn theme FIRST:
   `{"clock": ["skeleton.orbtheme", "clock-phase.orbtheme"], "flights": ["flights-scope.orbtheme",
   "flights-paper.orbtheme"], "news": ["news-scope.orbtheme", "news-paper.orbtheme"]}`. For a
   list, `Wears` must equal its first entry, and every later entry must be what `secondTheme`
   would pick when those files are in the stock (test both shapes on literal strings as well as
   on the real file). Note `clock-phase.orbtheme` sorts before `skeleton.orbtheme`: item 2 is what
   keeps a new orb wearing Skeleton; use these exact names in the fixture-theme tests.
2. **The worn theme is the designated default.** `appTheme(slug)` picks, for a starter app, the
   library file named `Wears` when it is present, readable, not stale and themes that app;
   otherwise it falls back to today's rule (the first matching shelf theme by file name). For
   every other app, today's rule. (Without this a second clock theme sorting before
   `skeleton.orbtheme` would become the worn one.)
3. **The second theme** of a starter app: `func secondTheme(stock fs.FS, slug, wears string) string`
   answers the file name of the first `.orbtheme` in `stock`'s `themes/` (sorted by name) whose
   container's app section is `slug` and whose name is not `wears`; "" when there is none. The
   stock is the shipped stock (`shippedLib`, injectable in tests: the `Server` or `Library`
   carries it; use the `Library.Builtin` field step 2 added, falling back to `shippedLib`). A
   third theme of the app in the stock is ignored (log line once). The bytes sent are the
   resolved library's file of that name (the seeded copy); a library without it skips the second
   theme with a step line (word below), it is never an error.
4. **The automatic arm** (`auto=1`): the hub ignores any `only` the page sent and runs the starter
   slugs the library can install (a starter app the library lacks is skipped with a step line
   naming it; if the library holds none of them, the run refuses as `no-loadable-app` does
   today). Every `automatic && only == "clock"` condition becomes `automatic`. Order: clock,
   news, flights, in one run (the existing comma-list path of `installRun`).
   After each starter app's worn theme step succeeded (or was skipped because the card already
   carries that app's themes), and only on the automatic arm, file its second theme:
   - none in the stock → nothing, no line;
   - firmware before `removeNoRebootFW` → skip, line `hub.line.theme.second-theme-needs-newer-firmware`;
   - the card already lists a theme with that container ID → skip silently;
   - else upload with `ThemeUpgradeProgress` (files, never worn), progress lines as
     `installTheme` sends them, then the line `hub.line.theme.second-theme-waits-on-the-card`.
     A refusal of the second theme is a `theme`/`refused` step line and does NOT fail the run
     (the worn face is what the verify gates on).
   The automatic arm's context timeout becomes 25 minutes (three apps and six themes); a
   per-row press keeps 12.
5. **Verify.** `verifySeed` keeps checking the clock exactly as today, and additionally: every
   starter app this run installed has a ledger row that is not `Failed` (new refusal words
   `hub.line.seed.no-row-for` with `{slug}`, `hub.line.seed.dial-refused` with `{slug}`). The
   glass is parked on the clock as today.
6. **The page.** `autoInstall` calls `streamInstall(ip, "", true, ...)` (no `only`). Its watch
   line and failure fallback words change from the clock to the starter set: new keys (remove the
   old ones if nothing else uses them; `words_test.go` decides) with texts
   `installing Clock, News and Flights from the hub library…` and
   `the starter apps did not install on join`. Read-back line: `reading back the apps, their
   faces and the glass`.
7. **Words** (all in `web/words.en.js`, no em dash):
   - `hub.line.theme.second-theme-needs-newer-firmware`: `{slug}'s second theme stays off the card: this orb's firmware cannot file a theme without wearing it`
   - `hub.line.theme.second-theme-waits-on-the-card`: `{slug}'s second theme is on the card, ready to wear`
   - `hub.line.theme.second-theme-not-in-the-library`: `{slug}'s second theme {name} is not in the hub library; skipped`
   - `hub.line.install.starter-app-not-in-the-library`: `{slug} is not in the hub library; skipped`
   - the seed refusals in item 5: `{slug} has no row on the orb after the install` and `the orb refused {slug}`.
8. **The comment.** Rewrite the header comment's "narrowing" paragraph (installflow.go ≈36-41)
   and the `installRun` comment's D36 sentence: the arm now carries the starter set of §72;
   keep the reason the arm was narrowed (a library is a directory an operator fills; a join
   that refilled a board its owner emptied would overrule the owner), and say why it still
   holds: the arm runs only on a fresh slate (the adoption mark), and a standing shelf that
   verifies is left alone.

## Behaviour and edge cases (each one a test, with the existing fake device)

- **Fresh orb**: slate pending, empty card, library with the three apps, their worn themes and a
  fixture second theme for each (fixture `.orbtheme` files built the way existing tests build
  theme fixtures, put in a test `Builtin`/stock MapFS AND the library dir): the run installs
  clock, news, flights; uploads 3 worn themes with the choosing door and 3 second themes with the
  filing door; the clock's glass is parked; verify passes; the slate mark is cleared.
- **Idempotent re-press**: the same auto run again on the now-seeded orb (slate cleared, shelf
  verifies) → `the-owner-s-shelf-stands` skip, no upload of any app or theme.
- **Owner emptied the orb**: slate NOT pending, the owner removed every app (ledger empty, card
  empty of apps) → today's rule decides; assert no app is uploaded where today's clock-only arm
  uploaded none (write the test against today's behaviour first, then keep it green).
- **Missing second theme**: stock has no second theme for news → news gets only its worn theme,
  no line about a second, run done.
- **Second theme not in the library** (stock has it, library dir lacks it) → the skip line.
- **Old firmware** (between `installMinFW` and `removeNoRebootFW`) → the firmware skip line for
  each app, run done.
- **Second theme already on the card** (by ID) → no upload.
- **A starter app missing from the library** (no flights.orbapp) → its skip line, the other two
  install, verify checks only the installed ones.
- **The worn theme is the designated one**: a library with `aaa-clock.orbtheme` (a clock theme
  sorting first) and `skeleton.orbtheme` → the clock wears `skeleton.orbtheme`.
- `TestStarterWearsMatchRebakeDefaults` (item 1).

## Acceptance criteria

1. `cd tools/orb-manager && GOFLAGS=-buildvcs=false go test ./... 2>&1 | tail -5` → all `ok`
   (the known flaky test rule as in step 2).
2. `cd tools/orb-manager && go test -run 'Starter|Seed|AutoInstall|Automatic|SecondTheme' -v . 2>&1 | grep -E '^(--- FAIL|--- PASS)' | sort | uniq -c | head -40`
   → the new tests PASS, none FAIL.
3. `make check-sandbox 2>&1 | tail -3` → green apart from its named skips.

## Out of scope

- New theme art (the orchestrator designs and bakes the second themes later), the site's seed,
  `rebake_shelf.py` itself, the shelf zip.
- Per-row Install/Update presses: unchanged (no second theme on a press).

## Notes

- While you work, run only this step's own tests; run the verify command once at the end of the round, and again only after a fix. The full gate takes about 25 minutes: never poll it with sleeps, and never run it more than the verify needs.
- Do not weaken any existing installflow test; tests that pinned "only the clock" on the
  automatic arm are updated to the starter set, with the reason in the test's comment.
- No em dash anywhere you write.
- If you need a tool or library the image lacks, stop and ask under QUESTIONS; never vendor or
  download it at runtime as a workaround.
