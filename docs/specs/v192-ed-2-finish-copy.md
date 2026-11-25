# v1.9.2 editor — Step 2: the bake's reason, the clipped label, the sub-dial's own drop

Design: `docs/specs/v192-ed-design.md` §"CE7", §"CE3", §"CE4".
Depends on: step 1 (it re-renders the bar row and the spine you are working beside). Not a code
dependency: nothing here calls step 1's code.

## Goal

Three findings, one shape each. None of them changes a baked theme's bytes, and that is the gate.

- **CE7** — a refused bake explains itself in a toast and not beside the red dot that appeared at the
  same moment, and the sentence it speaks contains a **negative number of bytes**.
- **CE3** — the watch-mechanical row's label is a long sentence in a fixed flex row with no ellipsis,
  so it clips as soon as the pane narrows.
- **CE4** — a raised sub-dial's drop is drawn with the *hands'* shadow distance, so raising a face
  moves every hand's twin and re-prices the whole dial's pace.

## Files owned (yours only)

`tools/orb-manager/web/runtime/baker@1/orbtheme-baker.js`,
`tools/orb-manager/web/runtime/studio@1/studio.js`,
`tools/orb-manager/web/runtime/studio@1/words.en.js` (the kit's words file — it holds the `baker.*`
keys from `:701` and the `host.*`/`studio.*` keys; there is no `baker@1/words.en.js`),
`apps/clock/editor/clock-logic.js`, `apps/clock/editor/clock-host.js`,
`apps/clock/editor/clock-words.en.js`, `apps/clock/editor/watch-engine.js`,
new tests in `apps/clock/editor/_selftest/headless-estimate.test.js`,
`headless-subdial.test.js`, `headless-flow.test.js`, `headless-words.test.js`.

Step 1 owns the `extra` menu and the spine row: do not move either. Step 3 owns the case tiles and the
glass block: do not touch `drawCaseThumb` (`clock-logic.js:2062`) or the glare rows (`:4906`-`4967`).

## You have

- **The refusal, and where it lands.** `const m3p = {…}; let pol = G.splitPolicy3(m3p);`
  (`clock-logic.js:3248`-`3250`), and the very next line is the whole answer today:
  `if (pol.carrier === 'refuse') { this.setState({ status: CW('clock.not-baked-sentence', { sentence: pol.sentence }) }); return; }`
  (`:3251`). `clock.not-baked-sentence` is *"Not baked: {sentence}"* (`clock-words.en.js:800`).
- **Why a toast is not an explanation.** `S.Glass` renders `p.status` at `studio.js:161`-`164`;
  `S.noteKind` (`:234`-`240`) sends anything matching `^Not baked` to `error`, and the error branch is
  a dismissible `st-toast st-err` at the foot of the glass. It is gone on a dismiss, on the next
  status, and on a re-render; the dot is not.
- **The dot.** `FitButton` (`studio.js:93`-`101`) draws
  `h('span', { className: 'st-dot', style: { background: fit.dot } })` and, when pressed, an
  `st-fit-panel` of `st-fit-row` lines built from `fit.rows` (`:99`-`101`). The host feeds it at
  `host.js:898`-`902`: `verdict = T.fit(...)` (`T.fit` is `OrbTheme.fit`, `theme@1/measure.js:117`),
  `fit = S.fitProps(verdict, W('host.fit-tip', { note: vw0.note, size: sz.line }))`, then
  `fit = Object.assign({}, fit, { text: …, panel: [ {label, text}, … ] })` — **the panel already takes
  rows**, which is where the sentence belongs. `S.verdictWords` (`studio.js:1576`-`1585`) reads
  `!V.fits` first, and `S.fitProps` (`:1586`) is `{ dot: V.color, text: …, tip: … }`.
  The clock supplies the numbers through `app.fit()` (`clock-host.js:573`-`580`: rows, cap, want, pace).
- **The negative.** `splitPolicy3` is `orbtheme-baker.js:5712`, its core `splitPolicyCore3` (`:5720`).
  The carriage is paid for last: `var left = cap - oth - comp - carCost;` (`:5767`). When the plate can
  ride neither carrier the sentence is
  `'… ' + B + ' plate keyframes of ' + kf + ' B exceed the ' + left + ' B' + (carCost ? ' left after the
  carriage took ' + carCost + ' B' : ' the slot leaves after …')` (`:5783`-`5786`) — so a negative
  `left` prints as `exceed the -22698 B`. Every other printed subtraction in the file is clamped
  (`Math.max(0, …)` at `:760`, `:1251`-`:1262`); this one is not. `:5786` also carries a
  `… fits at N KB` clause that the owner accepted and that must survive.
- **CE3's row.** `clock-host.js:282`-`285`: `h('div', { className: 'wc-mech' },` a
  `h('button', { className: cx('wc-switch', Rv.mechCls), onClick: Rv.toggleMech, title: CW('clock.mechanical-warn-when-the-stack-could') }, h('i', null), CW('clock.mechanical'), Rv.mechTag ? h('small', { className: 'st-etag' }, Rv.mechTag) : null),`
  and a `h('span', { className: 'wc-warn' }, Rv.warnCount)`. The label is
  `clock.mechanical` = *"Warn me about watches that couldn't really be built"*
  (`clock-words.en.js:1078`; its tip is at `:1093`). The CSS: `.wc-mech{display:flex;align-items:center;justify-content:space-between;padding:8px 12px}`
  (`:56`), `.wc-switch{display:inline-flex;align-items:center;gap:7px;…}` (`:29`) — no `min-width: 0`,
  no overflow, no wrap, so the label squeezes between the knob, the tag and the count. The repo's
  existing ellipsis shape is two lines up:
  `.wc-ititle>span:first-child{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}` (`:35`).
  The panes' CSS is one array (`:27`) injected as `#wc-css` (`:59`), and `headless-flow.test.js`
  already asserts on `clock-host.js` as **text** (`:171`-`172`, `:257`-`258`) — that is how a CSS rule
  gets tested here.
- **CE4's geometry.** One shadow style serves both things: `shadowCfg(o, Lt)`
  (`watch-engine.js:4638`) makes `{ dir, deg, auto, dist, blur, op, rel, mv, kk }` from the shared
  `shAngle`/`shDist`/`shBlur`/`shOp`/`shRelief`/`shMove`, stashed as `F.shadow` (`:5444`) and read as
  `SH` by the hand painter (`:5263` builds it per face; the twin row itself is `F.handShadow` at `:5452`, reading `SH.dir` and `SH.dist`). The sub-dial's drop is the `height > 0` branch of the
  face painter (`:3211`-`:3217`): `const ht = s.height, dir = SH ? SH.dir : away(1), dm = SH ? SH.dist : 1, …`
  then `const d = Math.hypot(ox, oy) * k * ht * dm;` — the hands' multiplier, with nothing of its own.
  Per-sub-dial depth is `height`, ranged at `clock-logic.js:4464` (0.05 over −2…3) and `:4487`
  (−1.5…2). The only distance control is the shared slider on the hands tab
  (`clock-logic.js:4788`: `Rg(CW.label('clock.distance'), +c0.shDist, 0, 3, 0.05, cf('shDist'), …)`),
  and the two hints that must be reworded are `clock.cast-shadows-note` and
  `clock.cast-shadows-note-lifted` (`clock-words.en.js:578`-`579`).
- **And the price of it.** The pace model charges the face for the halo it just grew:
  `const relOn = !(+c.shRelief === 0) && +c.shOp > 0.01, halo = relOn ? 14 * (+c.shDist || 1) + 10 * (+c.shBlur || 1) : 0;`
  (`clock-logic.js:269`), so a sub-dial wish moves the dial's frame estimate.
- **Migration shape.** `height` is already a per-sub-dial field that reaches a bake through the face
  painter, so a new sibling key needs no version bump — `_migrate` is not involved; an absent key means
  today's drawing exactly.

## Do it

1. **CE7, never a negative** — in `splitPolicyCore3`, report `Math.max(0, left)` wherever `left` reaches
   a sentence, and where the carriage is the thing that does not fit, branch the wording to name what
   would free room (video seconds, complication tiles) instead of an arithmetic remainder. Keep the
   `fits at N KB` clause at `:5786` intact: it is the part of the refusal that tells the owner what to do.
2. **CE7, the reason beside the dot** — the host already builds `fit.panel` rows at
   `host.js:898`-`902`; when `verdict.fits === false` add one row whose label is the existing
   `host.fit`-family heading and whose text is the sentence the app last reported. The kit needs no new
   renderer: `FitButton` draws `p.rows` (`studio.js:99`-`101`). So the change is (a) one row in the
   host's `fit` assembly, (b) a setter on the app surface (`app.fit` returning `{…, why}` is enough —
   the clock already returns an object), (c) one key in `studio@1/words.en.js` for the row's label, and
   (d) in `clock-logic.js:3250`-`3251`, keep setting `status` (the toast is still right) **and** store
   `pol.sentence` where `app.fit()` can hand it back. Send stays enabled.
3. **CE3, unclip the row** — `.wc-switch` gains `min-width: 0`, the label span gains the existing
   `.wc-ititle>span:first-child` shape (`white-space: nowrap; overflow: hidden; text-overflow: ellipsis`,
   `clock-host.js:35`), and the row keeps its height at every width. Then shorten
   `clock.mechanical` to a noun the row always shows whole — **"Mechanical check"** — with the current
   sentence moved to the row's `title`, which is already the tip key
   (`clock.mechanical-warn-when-the-stack-could`, `clock-words.en.js:1093`). Do not shrink the font: a
   bench-floor reading is the point of the label.
4. **CE4, the sub-dial's own distance** — one per-sub-dial field, `drop`, defaulting to `1`, applied to
   the face painter's halo offset only: `const dm = SH.dist * (1 + (c.drop || 0));` at
   `watch-engine.js:3211` (so `drop: 0` doubles today's offset and `drop: -0.5` halves it; the sign reads
   as "extra drop", which is what the owner asked for). It is drawn *by* the shared style (direction,
   blur, alpha, relief stay shared) and never reaches the hands — `F.handShadow` (`:5452`) must not read
   it. Range it like its siblings (`Rg`, 0.05 steps, `-1…3`) in the sub-dial block
   (`clock-logic.js:4487`'s neighbours), word it with a label plus a hint that names the shared slider it
   rides on, and re-word `clock.cast-shadows-note` / `-lifted` (`clock-words.en.js:578`-`579`) to say
   what is now true: the direction, strength and blur are the dial's; each raised face may add drop of
   its own.
5. **CE4, price it** — the halo term at `clock-logic.js:269` grows with the distance the face actually
   draws, so multiply it by `(1 + (c.drop || 0))` there too, and the `Watch mechanical` badge's `mechTag`
   must keep counting a face whose drop pushes it past the buildable band. No new status strings: this
   reuses the two rows above.
6. **Tests.** `headless-estimate.test.js`: a drive whose carriage does not fit speaks a sentence with no
   `-` before a digit anywhere in it, and the `fits at N KB` clause survives. `headless-subdial.test.js`:
   `drop` absent renders the same pixels as `drop: 0`, `drop: 1` renders a wider offset along the same
   `SH.dir`, and the hand twin (`F.handShadow`) is unchanged by any `drop` value.
   `headless-flow.test.js` (it already asserts `clock-host.js` as text, `:171`-`172`): `.wc-switch`
   carries `min-width:0`, the label carries the ellipsis rule, and no clock word that a row shows
   exceeds the length budget you set. `headless-words.test.js`: every new key has a `text` and a hint or
   tip, and the depth walk still lands every field in exactly one group.

## Acceptance

- `make check-editor` — the step gate; includes `bake-parity.js --scramble`, `data-lint.js`,
  `words-literals.js` and both text-snapshot checks.
- `python3 tools/bake/bake_drift.py` — **no drift on any shelf theme**. All three fixes are UI and copy;
  a baked byte that moves here means the refusal sentence or the shadow default leaked into the format.
- The four suites you extended, run directly: `cd apps/clock/editor/_selftest && node
  headless-estimate.test.js && node headless-subdial.test.js && node headless-flow.test.js && node
  headless-words.test.js`.
- Manual, at 320 px: the mechanical row's label is truncated with an ellipsis, not chopped; its tooltip
  is the old sentence; a sub-dial's drop slider changes its shadow without moving any hand's.

## Hard rules

- The refusal stays a refusal: no loosening of the byte budget, no truncation of `left` into a lie
  (`0 B` is honest, `-22698 B` is not), and the Send button never disables because of a verdict.
- No shipped theme changes bytes. `drop` absent must mean exactly today's drawing; prove it with the
  drift command, not by eye.
- `clock.mechanical`'s key name stays (the row and the depth table name it); only its `text` shortens
  and the sentence moves to the tip. Words are English-only: `clock-words.en.js` is the app's sole words
  file, and `words-literals.js` will refuse an inline string in `clock-logic.js` — do not add one.
- Do not rename `.wc-mech`, `.wc-switch`, `.wc-ititle`, `st-dot`, `st-fit-row` or `panel` — other
  surfaces and the snapshot fixtures key on them. If you need a hook, add a class.
- Step 3 re-touches `clock-logic.js` right after you: keep your edits in their own rows so its diff
  stays readable. If you need a tool this image lacks, stop and ask under QUESTIONS.
