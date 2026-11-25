# v1.9.2 editor — Step 3: case tiles that show the case, one glass control, hands that magnet to the hour

Design: `docs/specs/v192-ed-design.md` §"CE5", §"CE2", §"CE6".
Depends on: steps 1 and 2 — same files (`clock-host.js`, `clock-logic.js`). Do not re-do their edits;
step 2 owns the refusal sentence, the fit row and the shadow hints, and it will have moved lines around
`clock-logic.js:3250` and the shadow rows near `:4788`.

## Goal

Three findings about choosing and placing parts. None of them changes a baked theme's bytes, and that
is the gate.

- **CE5** — a case tile is a slice of the top arc, so stepped, coin edge, riveted and enamel insert all
  read as a band of metal. Nothing about the picture says which part of the render to look at.
- **CE2** — one decision (what is over the dial) is asked three times across two tabs, and the only
  image control is a file input that renders as **nothing at all** on the web host, with no way back to
  a stock or previously-used picture.
- **CE6** — dragging a hand to an hour lands at 89° or 91°, and the only way to a true hour is to let
  go and type the angle.

## Files owned (yours only)

`apps/clock/editor/clock-host.js`, `apps/clock/editor/clock-logic.js`, `apps/clock/editor/watch-engine.js`,
`apps/clock/editor/clock-words.en.js`, `apps/clock/editor/_selftest/bank3-drive.html` (assert only),
new `apps/clock/editor/_selftest/case_distinguishability.py`, and new tests in
`apps/clock/editor/_selftest/headless-motion.test.js`.

Step 2 owns the shadow rows and the refusal; step 1 owns the bar and the spine row. `drawCaseThumb`'s
final `primeStage()` call and the `caseStyle` state key keep their names.

## You have

- **The option list.** `CASE_STYLES` (`watch-engine.js:3503`) — **nine** entries: `polished`, `stepped`,
  `coin`, `riveted`, `insert`, `mariner`, `scallop`, `tachy`, `none`. `clock-logic.js:5130` builds the
  pick from `Object.entries(E.CASE_STYLES)`, so the count is data, not a constant — count it in the test.
- **The tile painter.** `clock-host.js`'s `tiles()` (`:315`-`320`) → `drawCaseThumb`
  (`clock-logic.js:2062`-`2082`). What it draws: the engine's own case layer at full stage size
  (`out.drawImage(E.caseLayer({… caseStyle: id}), 0, 0)`), then
  `out.drawImage(sc, 168, -2, 130, 130, 0, 0, 112, 112)` (`:2078`) — a **130×130 crop taken at
  x=168, y=-2** of a 466 px stage, i.e. the top arc's right shoulder, scaled into 112 px; the glass tile
  below it is a whole-watch downscale (`:2080`), and it ends with `this.primeStage()` (`:2081`) so the
  engine's global light stays in step with the tiles. A new thumbnail must keep that call.
- **The tile grid, and why it is circular.** `.wc-tile{…border-radius:50%;…}`,
  `.wc-grid{…grid-template-columns:minmax(64px,1fr)…}` (`clock-host.js:43`-`44`), with a narrower grid at
  the two breakpoints the suite already drives (`:34`-`35`, 420 px / 360 px). Labels clip through the
  existing ellipsis shape at `:35`; they are already clickable, so a click target is not part of this
  finding.
- **The three glass surfaces.** (a) the case-metal + case-style + screen-lines block
  (`clock-logic.js:4906`-`4967`, the `Case and glass` section, whose screen-lines row is
  `:4963`-`4967`); (b) the separate **Glare** row with its own toggle and image control
  (`:4921`-`4947`); (c) the case group's own glass pick on the Finish tab, built beside `caseOpts`
  (`:5130`). The finding is not that three controls exist — it is that (b)'s image control is the odd
  one out and that nothing says which of the three is "the glass".
- **The picker that already exists, and the argument the row forgets.** `Fi(label, onv, valText, accept,
  lib)` takes a fifth `lib` argument (`studio.js:1308`); `FieldRow` renders the `<input type=file>` only
  when `hostFlag('files')` and the **Your library…** button only when `lib` was passed *and*
  `hostFlag('library')` (`:1331`-`1333`, `:1384`-`1389`), opening `S.LibraryPicker` (`:560`), which lists
  through `OrbTheme.library.list()` and draws thumbnails. Under `kind: "web"` with `files: false,
  library: true` (`theme@1/send.js:48`-`59`) a row with no `lib` renders an **empty control** — which is
  exactly what CE2 saw. Rows that pass it work: the part's art (`:4308`), the dial photo (`:4561`), the
  hand sprite (`:5112`), all through `pickLibraryArt(pick, slot, apply)` (`clock-logic.js:805`-`815`),
  which lands the pick as an asset id via `E.assetFromUrl`.
- **The drag path.** `onDown` (`clock-logic.js:1894`) picks the target; the component branch starts at
  `:1948` and `onMove` computes the polar pair at `:1963`-`1966`, then, for a hand, writes the drag's
  pending `{ ang, dist }` at `:1966`. The balance-wheel branch deliberately writes angle only, and an
  `index` comp returns without moving — both must keep doing that. The owner's standing rule is at
  `:1926`-`1928` (a hand moves where it is dragged; alt-drag on an image-backed hand moves the arbour
  instead). `FACE_SNAPS` (`watch-engine.js:948`) is the detent table the engine already uses for its own
  snapping; `flushDrag()` (`:1971`-`1975`) is the write-through when the pointer is released.
  `headless-motion.test.js` already drives this class's drag path.

## Do it

1. **CE5 — make the crop configurable, with two presets.** Replace the magic numbers with one constant
   beside `drawCaseThumb`, e.g. `const CASE_THUMB_CROP = { sx: 168, sy: -2, sw: 130, sh: 130 }`, plus the
   close-up candidate `{ sx: 108, sy: -52, sw: 250, sh: 250 }` (the upper rim and its profile at ~2×,
   still one `drawImage`). **The preset in use stays the current one** — the owner has not chosen, and
   candidate B is the placeholder this spec is allowed to name (see §Design's visual-design rule). Do not
   rename `drawCaseThumb`, do not drop `primeStage()`, do not add art.
2. **CE5 — prove the two candidates separate.** New `case_distinguishability.py`, following
   `_selftest/deploy_test_folder.py`'s playwright usage: for each preset, render every `CASE_STYLES`
   entry into its tile, and assert every ordered pair differs by more than a floor you **measure and
   print** (mean absolute channel difference over the tile, at the grid's own 64 px and at 96 px). Print
   the worst pair, its margin and the floor. The current preset is reported, not asserted separate —
   that non-separation *is* the finding, so a green run that reports the current preset as
   indistinguishable is a pass. Drive it from `bank3-drive.html`, which already exercises case tiles.
3. **CE2 — name the three, in the place they already are.** In the `Case and glass` section, add the one
   line that says what the other two surfaces are for — a hint row naming metal, profile and lines, and a
   pointer row that jumps to the Glare group (the jump pattern exists: the panes' scroll-to-control
   helper, and Kind→Style links in `clock-logic.js`). No behaviour moves and no heading is dropped:
   dropping headings is a visual decision the design doc leaves to the owner.
4. **CE2 — the library argument.** Pass the fifth argument to the glare row's `Fi` exactly as the other
   three art rows do: `(pk) => this.pickLibraryArt(pk, 'glare', (id) => …its existing setter…)`. The
   upload input stays wherever `hostFlag('files')` is true; the library button appears wherever the host
   offers a library. No new picker, no `assetList()`, no new copy — the button's label is the kit's
   existing `studio.host.pick_from_library`.
5. **CE6 — a magnet, not a mode.** In `onMove`'s hand branch, snap the angle to the nearest hour detent
   only when it is already within the tolerance: `step = 30`, `near = Math.round(ang / step) * step`, use
   `near` when `Math.abs(ang - near) <= 4` (4° is under a pixel of tip travel on a 466 px dial, so a
   deliberate placement is never pulled). Take the step from the dial's own marker set when it says
   otherwise, and leave `dist`'s existing rounding exactly as it is. `e.altKey` — which already means
   "fine" in this file (`:1930`) — skips the magnet: finer is allowed. Hands only: the balance wheel,
   `index` comps, flares and openings keep their present behaviour line for line.
6. **CE6 — say what it did.** After a magnet-snapped drag the status line names the hour it took
   (`clock-words.en.js`; English-only — that file is the app's sole words file), so an author never
   wonders whether the drag was ignored. Nothing else in the drag's reporting changes.
7. **Tests, in `headless-motion.test.js`.** A drag that lands at 88° and one at 92° on a hand both write
   exactly 90; one at 86° keeps 86; the same drags on a flare and on an opening write the raw angle; an
   alt-drag on a hand writes the raw angle; the balance-wheel branch still writes no `dist`; `dist` is
   unchanged in every case.

## Acceptance

- `make check-editor` — the step gate.
- `python3 tools/bake/bake_drift.py` — **no drift on any shelf theme**: the crop preset in use does not
  change, so the shelf must be byte-identical.
- `python3 apps/clock/editor/_selftest/case_distinguishability.py` — prints the measured floor, the worst
  pair, and the table for both presets.
- `cd apps/clock/editor/_selftest && node headless-motion.test.js` — the magnet vectors above.
- Manual: on `kind:"web"` the glare row offers a library button that opens the kit's picker and lands a
  pick; dragging a minute hand near 3 snaps to 90° and says so.

## Hard rules

- The crop work must not change a stored theme's render. Prove it with the drift command, not by eye.
- No new artwork, no new icons, no new tile geometry, no new section style. The one visual constant you
  may touch is the crop, and only behind the named preset.
- Do not remove the file-upload path or the stock swatches, and do not write a second picker: the kit's
  is the answer the finding was waiting for.
- `CASE_STYLES`, `caseStyle`, `drawCaseThumb` and `flushDrag` keep their names — stored themes, the depth
  table and step 2's tests key on them.
- If you need a tool this image lacks, stop and ask under QUESTIONS.
