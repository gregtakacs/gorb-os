# v1.9.2 editor — Step 4: the flights editor reads like the clock (depths, start, and the rest)

Design: `docs/specs/v192-ed-design.md` §"The flights editor (FE1, FE2, FE3)".
Depends on: step 1 — the start sheet and the spine it meets are step 1's.

## Goal

Flights is a component-less app: it registers an app object and gets the kit's generic right pane,
which today means **no depths, no start sheet, and a plain list of rows**. Three findings:

- **FE1** — same three depths as the clock, with flights' own level names (**Basic / More / Pilot**,
  in place of the kit's `Look / Fine-tune / Watchmaker`), and a depth table per pane.
- **FE2** — the clock's start screen (the `P1-6` pattern): a recommended base, a preset gallery,
  build your own, open a file.
- **FE3** — the rest of the match: list-driven navigation, versions, your colours, Start over, words.
  FE1 and FE2 are the two named gaps; this step also closes the wiring gaps under FE3's umbrella.

## Files owned (yours only)

`apps/flights/editor/flights-editor.js`, `apps/flights/editor/flights-words.en.js`,
new: `apps/flights/editor/flights-depth.js`, `apps/flights/editor/flights-templates.en.js`,
`apps/flights/editor/editor.json`, `apps/flights/editor/_selftest/headless-arm.test.js`,
`tools/orb-manager/web/runtime/studio@1/studio.js` (only §Do it 2: the titles become arguments),
`tools/orb-manager/web/runtime/host@1/host.js` (only §Do it 5, one line).
If a depth-name override turns out to need new words keys, they go in `studio@1/words.en.js`.

## You have

- The app object is `flights-editor.js:706-751`, registered at `:750` (`OrbHost.register(app)`). It
  already has `steps` (`:719`, six: scope/map/arm/planes/words/frames), `parts` (`:720-726`),
  `templates: B.STARTS.map(...)` with `name` and `note` **built from engine constants** (`:712-717`),
  `blank: { note, make }` (`:711`), `start: 'modern'` (`:717`), `picture`, `fields` (`:727`),
  `layers: true`, `fit` (`:749`).
- `editor.json` is one line: `module` is
  `["flights-words.en.js","flights-art.js","flights-map.js","flights-bake.js","flights-editor.js"]` and
  `runtime` already carries `studio@1`. The clock's manifest lists `clock-depth.js`
  **immediately after** `clock-templates.en.js` — same slot for `flights-depth.js`.
- The host has the whole start sheet already (`host.js:1000-1030`). What it lacks is a reason to
  render it: `h(S.StartFlow, { sheet: recT ? … : null, … })` at `:1004`/`:1027` and `recT` is
  `A.recommend ? tmpl(A, A.recommend) : null` (`:999`), where `A.recommend` must be a key in
  `A.templates` (the clock's comes from `templates:clock@en`'s `recommend` at `clock-host.js:501`).
  A component-less app also gets a plain sentence where the sheet belongs (`:931`).
- The depth plumbing: `S.depthTable(app)` reads `OrbData['depth:' + app]` (`studio.js:1474-1478`) and
  `S.Fields` folds only when it is given `p.depth` (`:1429`, `:1432`); `S.depthGroups` puts every row
  with no key in the Watchmaker drawer, so no row is ever lost (`:1452-1472`). The clock reads the
  table in `depthOf(pane)` (`clock-logic.js:3970-3973`) and passes
  `studioFields: { fields, depth, fold }` (`:4167`).
- The three depth titles are hardcoded `W('studio.depth-fine')` / `W('studio.depth-watchmaker')` in
  the `group()` call at `studio.js:1444`.
- The lint that guards all of this: `_selftest/data-lint.js` — `lintDepth` at `:104-119` (pane ids
  `^[a-z0-9-]+$`, only `look`/`fine`, **max 5 look keys**, no key in two depths) and `lintTemplates`
  at `:122-130` (`recommend` must be a real preset key). The strict one-statement shape for a depth
  file is the file header's own rule (`clock-depth.js:1-5`). It runs from `make check-editor`.
- Flights' words: `words:flights@en` in `flights-words.en.js`, read through `FW/FWh/FWL`
  (`flights-editor.js:244-256`). `flights-editor.js` is **not** in `words-literals.js`'s `FILES` (`:38`),
  which is why its labels are literals today (`:719-726`, `:320-321`).
- `check-editor` runs flights' suite as `cd apps/flights/editor/_selftest && node headless-arm.test.js`
  (`Makefile:145`).

## Do it

1. **`flights-depth.js`** — new, `window.OrbData["depth:flights"]`, one statement, `look` (≤5 keys)
   and `fine` per pane, keys being flights' words keys; everything unlisted falls into Watchmaker by
   the kit's own rule, so no control is lost. Pane ids are the step ids: `scope`, `map`, `arm`,
   `planes`, `words`, `frames`. Write it after reading the rows `fields(step, c)` (`flights-editor.js:403`)
   actually builds for each step — the lint will not check that a key exists, so the suite must (§Do it 8).
   Add it to `editor.json`'s `module` list after `flights-words.en.js`, where `clock-depth.js` sits in
   the clock's list.
2. **Titles become arguments, not constants.** In `S.Fields`, read `p.depthTitles` and use
   `p.depthTitles.fine` / `.wm` / `.fineTip` / `.wmTip` at `studio.js:1444-1445` with today's
   `W('studio.depth-fine')` / `W('studio.depth-watchmaker')` as the fallback, so the clock is byte-for-byte
   unchanged. The kit draws **no** header for the shallowest group (`:1443`), so the clock's `Look` and
   flights' `Basic` are the same thing with no words on screen — the key goes in the words file anyway
   so a later header has something to read. Say this in the PR body.
3. **Flights' names.** `flights.depth.look` = `Basic`, `flights.depth.fine` = `More`,
   `flights.depth.wm` = `Pilot`, plus `.fine-tip` / `.wm-tip` in the same voice as the kit's tips
   (`studio@1/words.en.js:348-352`). Read them through `FW`/`FWL` like every other flights word
   (`flights-editor.js:244-256`).
4. **The app supplies the table**: `depth: function (step) { … }` returning the pane's entry and
   `depthTitles` on the app object, so the host does not need to know flights' words keys.
5. **One host line to let a component-less app have depths.** `host.js:937` renders
   `h(S.Fields, { fields: fields })` — no depth, no fold, no titles. Add
   `depth: S.depthTable(A.slug), depthTitles: A.depthTitles, fold: depthFold` with a host-owned
   `depthFold` state (`depthFoldS = u({})` beside the other `u()` states at `:452-464`, toggled with
   `function (which) { var n = Object.assign({}, depthFoldS[0]); n[which] = !n[which]; depthFoldS[1](n); }`).
   Guard so an app with no table renders exactly as now.
6. **FE2: the start sheet.** Add a templates table `flights-templates.en.js`
   (`OrbData["templates:flights@en"]`, `{ recommend, names: { <key>: { name, note } } }`, the shape
   `lintTemplates` (`data-lint.js:122-130`) accepts), `recommend: "modern"` (today's `start: 'modern'`
   at `:717`), and make the app's `templates` getter read it — names and notes come from the words
   file, falling back to `B.startInfo(k).title` + `B.GROUND_TITLES` for a preset with no entry, exactly
   as the clock's getter does (`clock-host.js:491-499`). Set `A.recommend` from the table. That is the
   whole trigger: `host.js:1000` then builds the prototype sheet, and the gallery comes from
   `galleryOf` (`:134`-`138`, six at a time, shuffled). Do not touch the sheet's copy or layout — the kit
   already has all four asks (recommended card, my designs, gallery, experts/blank).
7. **FE3, list-driven navigation**: set `nav: 'list'` on the app object (`:1082-1085` then swaps the
   step tabs for the `Go to` menu — the clock's own choice, `clock-host.js:506`). Start over, Your
   colours, versions and the fit dot all arrive with it: they are host-level already (`:1088`, `:1114`).
8. **FE3, words**: flights' parts and steps labels are engine literals (`steps` at `:719`, the
   `label:` and `note:` strings at `:720-726`, the Arm depth note at `:320-321`). Move them into
   `flights-words.en.js` and read them through `FWL`/`FW`. Do **not** add `flights-editor.js` to
   `words-literals.js`'s `FILES` in this step — that is a separate audit with a held-list to write;
   say so in the PR body.
9. **Tests**, in `headless-arm.test.js` (the suite `check-editor` already runs for flights):
   - `OrbData['depth:flights']` exists, every pane id is a real step id, every key in it is a key some
     field of that step carries, and no pane lists more than five `look` keys.
   - with the table present, `S.Fields` puts unlisted rows in the third group (the kit's no-row-lost
     rule): build fields for one step, group them, and assert the count adds up.
   - the titles render as `More` and `Pilot` for flights and stay `Fine-tune` / `Watchmaker` when no
     titles are passed (the clock's regression).
   - the app registers `recommend` and the templates table's `recommend` is a real preset key.
   - the app registers `nav: 'list'`.
   - every step's labels come from the words file: `FW('flights.…')` resolves, and no `steps`/`parts`
     label is still a literal in the source.

## Acceptance

- `node tools/orb-manager/web/runtime/_selftest/data-lint.js` — green with the two new data files
  (it lints the whole tree; `make check-editor:164`).
- `cd apps/flights/editor/_selftest && node headless-arm.test.js` — green, new checks included.
- `make check-editor` — green (it re-runs the clock suite, both text snapshots and the words-literals
  gate; the clock must not move).
- `node tools/orb-manager/web/runtime/_selftest/headless-host.test.js` — green: the host change is
  guarded so a component-less app without a depth table renders as before.
- Manual: open flights from the hub — the start sheet shows the recommended scope, a six-tile gallery,
  your designs and "build your own"; the inspector reads Basic / More / Pilot; the bar shows `Go to`.

## Hard rules

- The clock's rendering of the depths must not change: no new markup, only arguments.
- Do not write flights' own depth sheet or its own start screen. The kit has `S.StartFlow`
  (`studio.js`), `S.depthGroups`, `S.depthTable` and the Done panel; the gap is registration.
- Do not add an editor section, part or field that flights does not already have: the depth table
  redistributes existing rows and nothing more.
- If `B.startInfo(k).title` and a table entry disagree, the table wins — names and notes are words.
- If you need a tool the image lacks, stop and ask under QUESTIONS.
