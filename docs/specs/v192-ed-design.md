# v1.9.2 — Editor fixes (ed): design and step map

Slice `ed` of the v1.9.2 bench findings (source: `scratch/…/v192-scope-source.md`). Owner cleared
this scope for the next release on 2026-11-23: *"these are all good, do these, but ask me about the
visual designs before you go ahead, like the case tiles. You can plan them now."*

This is a **design-only** slice: it writes this file, the five step specs `v192-ed-<n>-<slug>.md`
and the machine map `v192-ed-chain.json`. It changes no product code. Each step spec stands alone —
an engineer who reads only it can implement it — so every item carries its cause at the file:line we
verified in this tree, the fix, the files, and how it is verified.

**Area:** `ed`. **Items:** clock editor CE1–CE7, flights editor FE1–FE3, the kit host's back arrow
(ED1), the digital-time gap (Z1-F1), and the bake's font supply.

## Owner rulings that bind these specs (verbatim, 2026-11-23/24)

- **Fonts**: *"I haven't read any of your questions. Just COPY THE FONTS into gorb-os, so they work
  in an offline bake."* The Google Fonts the clock bake draws on are vendored into the repo and the
  bake runs with no network. No question, no waiver.
- **PV-B**: the owner's "missing text" is the **digital time display** (Z1-F1) — there is no second
  copy bug. Once the digital typeface exists, step 4 re-converts and checks for any label that is
  *still* gone (the owner had a skeleton face with no digital font open at the time).
- **CE6**: snap hand drags **at the hour markers (12 positions, finer allowed)**; **hands only**, so
  a non-hand part still lands on the exact pixel; the free angle stays editable in the part's pane.
- **CE4**: keep one shadow style and add a **per-sub-dial distance only**; the Words change that
  explains the shared drop explains the split.
- **CE5**: **case tiles** — the owner picks between the two candidate tile styles (§Owner questions)
  before the step that ships them runs; the step implements the placeholder it is told.
- **FE1**: the flights **kitchen sink is deliberate** — the owner confirms it stays (it is the bench's
  full-fidelity case); `recommend` ships either way so the trimmed page remains possible.

## The two host gaps behind FE1, FE3 and ED1

**The back arrow has one destination because it is given one.** The kit draws the arrow only when a
handler arrives: `p.back ? h('button', { className: 'ui-ghost', onClick: p.back,
title: p.backTip || W('studio.back') }, '←') : null` (`studio@1/studio.js:108`, inside `S.TopBar` at
`:104`). The host supplies that handler once for every app, and it is the same four words wherever the
editor runs — post `theme.close` at the parent (`host@1/host.js:1077`), with
`backTip: W('host.back-to-the-themes-page')` (`:1078`, whose text is "Back to the Themes page",
`studio@1/words.en.js:98`). The hub's bridge answers that message in two places
(`tools/orb-manager/web/app.js:4306`, `:4312`) and both do the same thing: `closeThemeEditor()`
(`:4239`-`4262`) hides the pane, blanks the frame and re-reads the theme list — **no route, no
destination**. So the arrow cannot return anywhere but the board that was standing under the pane, and
that is ED1. The message carries nothing to aim with, the host is never told where it was opened from,
and an app cannot place the arrow itself because the host owns the one `TopBar` call. The hub already
records one half of the answer (`themeEditorFrom`, `app.js:4064` `"orb"`, `:4153` `"page"`, declared at
`:4226`) and never uses it when closing.

**A page with no depth is drawn on purpose, and says nothing.** `S.Fields` splits a pane into the three
depths only when the page hands it a table: `if (!p.depth) return h('div', { className: 'st-fields' },
out.map(draw('')));` (`studio.js:1429`) — the grouped branch below it (`:1430`-`1446`) never runs, so
there is no `st-depth` section, no fold head, no control count (`:1439`). The table is read through
`S.depthTable(app)` (`:1452` is `S.depthGroups`, `:1475` is the reader), which looks for
`OrbData['depth:<app>']` and returns `null` when the app has no file. The clock has one
(`apps/clock/editor/clock-depth.js`) and applies it itself, pane by pane, at `clock-logic.js:4028`
through `depthOf(pane)` (`:3970`). A component-less app never reaches that line: the host builds its
right pane at `host.js:937` as `h(S.Fields, { fields: fields })` — no `depth`, and so no rail, no dot,
no count, and no hint that the list is anything other than the whole app. That is FE1, and it is a
plumbing gap in one line, not a missing control.

## ED1 — the back arrow returns to where the editor was opened from

**Cause.** Nothing in the chain can name a destination, in three places at once. The hub composes the
editor's URL at `app.js:4058`-`4062` (`?orb=&app=&label=&theme=&src=&entry=&rebake=1`) and never says
which face it is standing on; the host reads only `preset`, `step`, `start`, `render` and `view` out of
that URL (`host.js:455`, `:458`, `:460`, `:464`, `:472`, `:516`, through the one-line `q()` helper at
`:116`); and the close posts a bare `{type:'theme.close'}` (`:1077`), which the hub answers by hiding the
pane (`app.js:4306`, `:4312` → `closeThemeEditor()` at `:4239`). The hub is a hash-view app —
`show(view)` and `route()` at `app.js:173` and `:197` — so it does not need a URL to go back to: it needs
a word. Where the editor is opened **not** framed (the selftest, a reviewer's browser, a bookmark) the
`try/catch` at `:1077` swallows and the arrow is a dead button; the hub's own refusal page carries the
same swallow-everything one-liner (`runtime.go:263`, labelled `hub.http.editor-back-to-themes`), so it
dies the same way.

**Fix.** A route *token*, never a URL, threaded along the hops that already exist:
1. `openThemeEditor` appends `&from=<token>` to the URL it builds (`app.js:4058`-`4062`) — from the call
   site that opened it, of which there are five (`:3937` a row with no design, `:4032` a theme, `:4668` a
   rebake, `:4768` and `:4778` the library card's Edit and Rebake);
2. the host reads it once beside the other boot state (`host.js:452`-`464`, where `q()` already reads
   `step` and `start`) and validates it against a closed list of the hub's own destinations: `orb` (a
   board's Themes tab — the value the hub already keeps as `themeEditorFrom = "orb"`, `app.js:4064`),
   `manage` (the home view's Theme library, the element `index.html:31`), and `page` (a hosted app page,
   `themeEditorFrom === "page"` at `:4153`). Those three are the whole set because `show(view)`
   (`app.js:173`) accepts only an element that carries `class="view"`, and there are two
   (`index.html:31`, `:117`); an unrecognised token is dropped with a console note and behaves exactly as
   it does now, so an old editor link cannot be made to point anywhere new. The **site** (orb-os-net)
   uses its own vocabulary — `design`, `app`, `library`, `me` — and interprets the same field itself;
   step 1 says so in the doc it updates;
3. the arrow posts `{type:'theme.close', from: <token>}` (`host.js:1077`) — same type, so both hub
   listeners (`:4306`, `:4312`) keep working unchanged — and `closeThemeEditor` takes one optional
   argument: after hiding the pane it routes with the hub's existing `show()` (`app.js:173`) when the
   token names a hub view. The five call sites say which token they mean; none of them learns to
   navigate for itself;
4. unframed, the arrow stops being drawn: `S.TopBar` already hides it without a handler
   (`studio.js:108`), so the host passes `back: null` when `root.parent === root`. A dead control is the
   finding; a control that is absent when it cannot work is not;
5. `runtime.go`'s refusal page (`:263`) gets the same treatment as the message: it posts the bare
   `theme.close` with no token, which is correct — a refused editor never chose a design — and step 1
   says so in a comment rather than inventing a destination for it;
6. no app-side change, and no site change in this repository. The site (orb-os-net) hosts editors too,
   and its parent page is the one place where a `#route` fragment is the right answer; step 1 names the
   message shape (`{type:'theme.close', from:'design', id:<themeId>}`) in the doc it updates and stops
   there, because that code is not here (§Out of scope).

**Acceptance.** In the kit's own host suite (`tools/orb-manager/web/runtime/_selftest/headless-host.test.js`,
whose fake hub is `fake-hub.js`; the start-sheet group at `:219`-`293` is the precedent for driving a
mount and asserting on its tree): booted `?from=manage`, the arrow posts a `theme.close` carrying
`manage`; booted `?from=orb`, it carries `orb`; booted with no `from`, it posts exactly what it posts
today; booted `?from=https://example.com` or `?from=..%2f..`, it carries nothing at all and says nothing
beyond the console note; and with no parent frame the arrow is not drawn at all. The tooltip still reads
"Back to the Themes page" when no destination was given, and names the destination when one was — one key
per destination in `studio@1/words.en.js`, beside `host.back-to-the-themes-page` (`:98`), which stays as
the fallback.

**Files:** `tools/orb-manager/web/runtime/host@1/host.js`, `tools/orb-manager/web/app.js`,
`tools/orb-manager/web/runtime/studio@1/words.en.js`, `tools/orb-manager/runtime.go` (a comment, and only
if the refusal page's shape needs saying),
`tools/orb-manager/web/runtime/_selftest/headless-host.test.js`, and `docs/theme-editor-kit-plan.md`
(§"What it owns", the `TopBar` row at `:379`-`:380`) for the new boot token — that is the repo's own
contract document for the kit's shell.

## The clock editor (CE1–CE7, Z1-F1)

The clock's editor is a host+pack pair: the pack (`apps/clock/editor/clock-host.js`) builds the
spine and panels from the kit, the app code (`apps/clock/editor/clock-logic.js`) owns the design, the
tabs and the bake, and the engine (`apps/clock/editor/watch-engine.js`) draws. Six of the seven
findings are in `clock-logic.js` or the engine; none of them is in the kit.

### CE1 — no "Start from a template" on the Finished page
**Cause.** The kit already has this page and the clock already uses it: `S.StartFlow`
(`studio.js:386`) renders `S.Templates` (`:405`) and the host mounts it as the sheet when no design
id was supplied (`host.js:1000`-`1025` — `startSheet` says *"New theme, or a template?"* and lists
`tpl()` minus `Blank` and the current design's own family). What is missing is the **way back to it
once you are in the editor**: the clock's Finished/Render panel (`clock-logic.js:3407`-`3458`) offers
Save / Send / Download and nothing that re-opens the sheet, so after a fresh bake the only route to a
template is closing the editor and re-entering it. The same gap is what FE3 lists for flights, which
has no StartFlow at all.

**Fix.** Surface the kit's existing affordance instead of adding a page: the host already builds a
"Start over…" control (`host.js:993`-`996`, `on: openStartOver`, `title: W('host.start-over')`,
`note: W('host.open-the-start-screen-again')`, with the sheet's keep-escape attached at `:995`) and puts
it in the bar's `extra` once a design is chosen (`host.js:1088`) — but an app's own Finished panel
cannot reach it. Step 1 exposes that same object on the pane context (`host.js:677`) and the spine as
`startOver`; step 2 has the clock's Finished panel render it. Calling it must go through `toStep`
(`host.js:891`), which arms the overwrite prompt, so the sheet behaves exactly as on a cold boot. No
new words, no new page, no new picker, no new art.
**Acceptance.** after a bake, the Finished panel shows the item; clicking it shows the same sheet the
editor opens with, listing the same templates; the sheet's `back` label, `Use another design`
(`host.js:1018`-`1022`, unchanged), returns to the design untouched; the item is absent on a fresh
design with nothing chosen, as it is in the bar today.
**Files:** `host@1/host.js` (the exposure), one flow case in
`tools/orb-manager/web/runtime/_selftest/headless-host.test.js`; the clock's panel line is step 2's.

### CE5 — case tiles do not show what each case looks like
**Cause.** The option list is `CASE_STYLES` (`watch-engine.js:3503`: polished, stepped, coin,
riveted, insert, mariner, scallop, tachy, none). The tiles are drawn by the host's own `tiles()`
(`clock-host.js:315`-`320`, used for the Case tab at `:346`-`347`) and the picture is
`drawCaseThumb` (`clock-logic.js:2062`-`2082`): a case tile is a **130×130 crop of the top edge arc** —
`out.drawImage(E.caseLayer({… caseStyle: id}), 0, 0); out.drawImage(sc, 168, -2, 130, 130, 0, 0, 112, 112)`
(`clock-logic.js:2078`) — while the glass tile below it is a whole-watch downscale (`:2080`). A thin
slice of the top arc cannot show a profile: stepped, coin edge, riveted and enamel insert differ in
section and in what sits on the bezel, and in that crop all four read as a band of metal. Two facts
constrain any fix: the tiles are `border-radius: 50%` canvases in a `minmax(64px,1fr)` grid
(`clock-host.js:43`-`44`), so a non-circular presentation needs new CSS; and `drawCaseThumb` ends with
`this.primeStage()` (`:2081`), which re-primes the engine's global light — a new thumbnail must keep
doing that or the stage desyncs from the tiles.

**Fix — two candidates; the owner picks (§Owner questions) before this step's implementation runs.**
Both replace only the crop in `drawCaseThumb`; neither touches the bake or the schema:
- **(A) profile swatch** — draw the case *section* on a transparent ground: a ring at the style's real
  width with its profile (stepped's two ledges, coin's reeding, riveted's studs, insert's enamel ring
  over metal, mariner/tachy graduations at their real spacing), so each style is identified by the
  feature that names it. New helper `caseProfile3(id, sz)` in `watch-engine.js` beside `caseLayer`
  (`:3862`) so the tile and the engine share one definition of what each style is; the tile row calls
  it for cases only, glass keeps the whole-watch shot.
- **(B) whole-watch close-up** — keep the live render and pull the camera back: crop
  (120, −2, 226, 226) → 112, about half the dial, so the style reads in context the way a product
  photo does, with the graduations visible for mariner, tachy and scallop.

Acceptance, either way (step 3's, in step 3's files): a new
`apps/clock/editor/_selftest/case_distinguishability.py` renders every `CASE_STYLES` key into its tile
under both crops and prints the pairwise mean absolute pixel difference at the grid's own 64 px and at
96 px, with the worst pair and the floor beside it; each tile is also checked against a non-flat variance
floor, so a blank or duplicated tile fails loudly rather than quietly tying. Today's crop is reported, not
asserted separate — its non-separation is the finding. The suite that already drives the drag and tile
paths, `_selftest/headless-motion.test.js`, carries the regression that `drawCaseThumb` still ends in
`primeStage()` (`clock-logic.js:2081`), and `headless-pages.test.js` still finds the tiles where they are.
**Files:** `clock-logic.js` (`drawCaseThumb`), `watch-engine.js` (candidate A only), `clock-host.js`
(`tiles()` and its CSS, A only), `clock-words.en.js` (a caption per style, A only), and the new script.

### CE2 — the glass is in the UI three times, and the screen lines belong to it
**Cause.** Three entries lead to glass-ish settings, none of them the same: the Case tab
(`clock-logic.js:61`, `['case', CW('clock.case-glass')]`, whose whole-watch row reads "all the finish,
in the case's own materials" — `:4054`, sublabel `:3944`); the **Layers** panel's `glass` and `outer`
rows (`clock-logic.js:63`-`64`) which scroll to the Case tab's inner "Glass" heading
(`_scrollTo = 'case-glass'` at `:675`-`676`, rendered at `clock-host.js:347`); and the **Light** tab's
"Outer shine · room light on glass & case" (`clock-logic.js:4834`, words `clock-words.en.js:828`),
which restates the same five `outer*` controls (`:4835`-`4839`). The screen lines — a glass effect —
sit with it on the Case tab ("In the glass", `clock-logic.js:4918`-`4936`) while every other effect is
on the Effects tab.

**Fix — two parts, and the layout question is the owner's.** (1) **The plumbing, which this slice owns:**
the glare row's `Fi` (`clock-logic.js:4931`) is called with four arguments where `Fi(label, onv, valText,
accept, lib)` (`studio.js:1308`) takes five, so on `kind: "web"` — where `hostFlag('files')` is false and
`hostFlag('library')` is true (`theme@1/send.js:48`-`59`) — it draws an empty control. Passing
`pickLibraryArt` as the fifth argument, exactly as the part's art (`:4308`), the dial photo (`:4561`) and
the hand sprite (`:5112`) do, gives it the kit's `S.LibraryPicker` (`studio.js:560`), which lists through
`OrbTheme.library.list()` and draws thumbnails, lands the choice as an asset id, and offers the
previously-picked item. That is "the glass should upload **and** pick", and it needs no new control: the
library button was already a `lib` argument away. A Remove affordance is offered wherever a glare image is
set, not only after a fresh load. (2) **The grouping, which is visual design:** three surfaces remain
three surfaces. Step 3 adds one hint row that names which is which and a jump to the glare group; it
drops no heading and moves no block. If the owner wants the screen-line and glare block moved to the
Effects tab, or the duplicated glass-lighting wording on the Light tab retired through `_migrate`, that
is the question in §Owner questions — it changes a stored design's shape and needs a version bump, so it
is not something this slice assumes.
**Acceptance.** Step 3's: the glare row offers the kit's library picker on both hosts and the file input
wherever the host takes files; a picked glare lands as an asset id and re-picking it names that item;
`Remove` is reachable from every state that holds an image; `headless-pages.test.js` asserts the three
surfaces' labels do not claim to be the same decision. No baked byte moves (`bake_drift.py`).
**Files:** `clock-logic.js`, `clock-words.en.js` (the app's only words file — English-only today),
`headless-pages.test.js`, `headless-motion.test.js`.

### CE3 — the mechanical warning switch's label is clipped
**Shipped (step 2, 2026-11-25).** `.wc-switch` carries `min-width:0` and its label span the
`.wc-ititle` ellipsis rule; the label is the noun **"Mechanical check"** and the old sentence is the
row's tooltip verbatim (`clock.mechanical-warn-when-the-stack-could`). headless-flow asserts all of it.
**Cause.** The row is the left pane's footer (`clock-host.js:282`-`285`): a `.wc-switch` button
holding the knob `<i>`, the label text and the `R8` `st-etag`, beside a `.wc-warn` count. `.wc-mech`
is a fixed flex row with `justify-content: space-between` (`clock-host.js:56`) and `.wc-switch` is
`inline-flex` (`:29`) with **no `min-width: 0`, no overflow, no wrap, no ellipsis** — so the long
label ("Warn me about watches that couldn't really be built", `clock-words.en.js:1078`) is squeezed by
the knob, the badge and the count and clips. The repo already has the right pattern two lines up:
`.wc-ititle > span:first-child` sets the ellipsis shape (`clock-host.js:35`).
**Fix.** Both halves, and the shorter label is the load-bearing one because the same string is also
the tooltip's subject (`:1093`):
1. CSS — `.wc-switch { min-width: 0 }`, the label in a `flex: 1` span carrying the `.wc-ititle`
   ellipsis rule, the `st-etag` and `.wc-warn` as `flex: none`; the full sentence stays in `title`,
   where it already is;
2. words — `clock.mechanical` becomes a short noun the row can always show whole ("Mechanical
   check"); the dropped sentence lives in the tooltip; the words
   test keeps a per-string length budget so a re-widening fails the suite.
**Acceptance.** at the 320 px pane width the suite already drives, the label box reports
`scrollWidth <= clientWidth`; the tooltip holds the full sentence; the row's height is unchanged at all
three tested widths; the words-length budget test passes.
**Files:** `clock-host.js` (CSS + the row's markup), `clock-words.en.js` (the app's only words file — English-only today),
`headless-ui.test.js`, `headless-words.test.js`.

### CE4 — the sub-dial's drop has no distance of its own
**Shipped (step 2, 2026-11-25).** Each sub-dial carries `drop` (−1..3, 0.05 steps, default 0 = today's
drawing, exactly as §Owner rulings keep it): the face painter scales its raised halo by `(1 + drop)`
along the shared `SH.dir`, the halo pricing grows the face by the same factor, the two
`cast-shadows-note` entries say what is now true, and no hand twin (`F.handShadow`) reads it.
headless-subdial asserts absence≡0, the scaling and the untouched twins.
**Cause.** One shadow style serves two things. `shadowCfg` (`watch-engine.js:4638`-`4640`) derives
`{ dir, deg, auto, dist, blur, op, rel, mv, kk }` from the shared `shAngle`/`shDist`/`shBlur`/`shOp`/
`shRelief`/`shMove`, stashed as `F.shadow` (`:5444`); the hand twins consume `SH.dist` in `drawHands`
(`:4649`-`4660`) and the sub-dial's drop consumes the **same** `SH.dist` in its `height > 0` branch
(`:3211`-`3217`). Per-sub-dial depth is `height` (`clock-logic.js:4464`, `:4487`) and the only distance
control is the shared slider on the Hands tab (`clock-logic.js:4789`, 0–3×). Pushing a raised sub-dial
out therefore moves every hand's twin with it — and the pace model charges the face for the halo it
just grew (`clock-logic.js:266`-`271`:
`halo = relOn ? 14 * (+c.shDist || 1) + 10 * (+c.shBlur || 1) : 0`), which is how a sub-dial wish
becomes a slow dial.
**Fix (owner ruling: one style, per-sub-dial *distance* only).** A per-part field `drop` on the
sub-dial, beside `height` in the same pane's geometry row, multiplying only the `height > 0` offset:
`dm = SH.dist * (1 + (c.drop || 0))` at `watch-engine.js:3211`, defaulting to `0` so every stored
design draws exactly as it does now. The sub-dial pane's slider writes `drop`; the Hands tab's stays
the shared multiplier; the halo in `clock-logic.js:266`-`271` uses the sub-dial's own effective
distance, so the meter prices what the dial actually pays. The Words change the ruling asks for is the
existing hint (`clock-logic.js:4786`, words `clock-words.en.js:578`-`579`): one sentence saying the
drop is one style — direction, softness and opacity shared with the hands — and that a sub-dial's
*distance* is its own, `0` meaning "the shared distance". `_migrate` takes the new key the way
`height` does; an absent key needs no version bump.
**Acceptance.** a bake with `drop` absent is byte-identical to the same design today
(`tools/bake/bake_drift.py`); `drop: 1` moves the sub-dial's drop and leaves the hand twins
pixel-identical (`_selftest/headless-subdial.test.js`); the pace readout for a high-`drop` sub-dial
differs from the `drop: 0` one (`headless-pace.test.js`).
**Files:** `watch-engine.js`, `clock-logic.js`, `clock-words.en.js` (the app's only words file — English-only today),
`headless-subdial.test.js`, `headless-pace.test.js`.

### CE6 — a dragged hand has no magnet, so it lands off the hour
**Cause.** Dragging a hand moves it like any other part (`clock-logic.js:1926`-`1928` is the owner's
ruling that a hand moves where it is dragged): the pointer path is `onMove` (`:1948`), whose
component branch computes `{ angle: ang, dist }` at `:1963` as
`dist = Math.round(Math.hypot(dx, dy) * 2) / 2` and `ang = Math.round(atan2-ish)` — **whole degrees,
no reference to the dial's 12 positions**. So an author who drags a hand to 3 o'clock lands at
89° or 91°, and the only way back to a true hour is the numeric angle field. Two nearby facts bind
any fix: the balance-wheel branch at `:1966` deliberately writes `{ angle }` alone (an opening whose
wheel reads it must not move), and an `index` comp returns without moving at `:1965`.
**Fix (owner ruling, 2026-11-24: *snap hand drags at the hour markers, 12 positions, finer allowed,
hands only*).** Snap only the `kind === 'comp'` drag whose comp `type === 'hand'`, and only inside a
tolerance: take `step = 30`, `near = Math.round(ang / step) * step`, and use `near` when
`|ang - near| <= 4` (4° is under one pixel of travel at the tip of a 466 px dial, so a deliberate
placement never gets pulled). Keep the raw angle in the status line so the author sees what the magnet
overrode, and let the modifier key that already means "fine" in this file (`e.altKey`, `:1930`) skip
the magnet: finer is allowed, as the ruling says. Nothing else about the drag moves — same `dist`,
same arbour path (`:1959`), same `flushDrag()` write-through (`:1971`-`1975`), no new state.
**Acceptance.** `_selftest/headless-engine.test.js`-style drag vectors in
`apps/clock/editor/_selftest/headless-motion.test.js`: a drag that lands at 88°–92° on a hand writes
`angle: 90`; one at 86° keeps 86; the same drag on a flare or an opening writes the raw angle; an
alt-drag on a hand writes the raw angle; `dist` is unchanged in every case; the balance-wheel branch
still writes no `dist`.
**Files:** `clock-logic.js` (the one branch in `onMove`), `clock-words.en.js` (the status line naming
the raw angle), `headless-motion.test.js`. English-only: `clock-words.en.js` is the app's sole words
file.

### CE7 — the bake says "over" and shows a red dot with no reason, and the reason contains a negative
**Shipped (step 2, 2026-11-25).** Both halves. `splitPolicyCore3` prints its allowance floored at 0
(never a negative byte count) and the carriage refusal names what would free the room — fewer video
seconds, smaller complication tiles; the `for the two a loop needs against the N B the slot leaves
after …` clause survives intact. The refusal sentence also rides to the fit panel: `S.fitReason(txt)`
(studio@1) keeps the app's last refusal and `S.FitButton` draws it as the panel's first row beside the
red dot, fed at the clock's refusal handler and cleared by a bake that went through; the clock's
`app.fit()` returns the same string as `why`. headless-estimate drives the refusals and asserts no
`-` before a digit anywhere in them.
**Cause.** Two halves, one lie of omission each. (a) When the baker's byte policy refuses, the clock
puts the baker's sentence in the **status line** and stops: `pol = G.splitPolicy3(m3p)` then
`if (pol.carrier === 'refuse') { this.setState({ status: CW('clock.not-baked-sentence', …) }); return; }`
(`apps/clock/editor/clock-logic.js:3250`-`3251`; the words key is
`clock.not-baked-sentence` = *"Not baked: {sentence}"*, `clock-words.en.js:800`). The status line is a
**toast**: `S.Glass` renders `p.status` at `studio.js:161`-`164`, and `S.noteKind` (`:234`-`240`)
routes anything starting `Not baked` to `error`, which is the dismissible toast at the foot of the
glass — it is not where the owner is looking, it disappears on a dismiss and on the next status, and it
is nowhere near the **dot** in the top bar that went red at the same moment. The dot itself is the
kit's: `S.FitButton` (`tools/orb-manager/web/runtime/studio@1/studio.js:93`-`101`) draws
`h('span', { className: 'st-dot', style: { background: fit.dot } })` from
`S.fitProps(verdict, W('host.fit-tip', …))` (`:1586`, built at
`tools/orb-manager/web/runtime/host@1/host.js:898`-`902`), and a `fitProps` carries only a colour, two
words and a tooltip. (b) The sentence it would have said reports a **negative**
number: in `splitPolicyCore3` the carriage is the last thing paid for —
`var left = cap - oth - comp - carCost;` (`tools/orb-manager/web/runtime/baker@1/orbtheme-baker.js:5767`)
— and when it goes negative the refusal string interpolates it raw:
`+ ' exceed the ' + left + ' B'` / `' left after the carriage took ' + carCost + ' B'` (`:5783`-`5786`),
which reads *"...exceed the -22698 B left after the carriage took 41510 B"*. Every other subtraction
that reaches a printed number in that file is clamped (`Math.max(0, …)` at `:760`, `:1251`-`1262`);
this sentence is the one that is not.
**Fix.** Say the reason where the dot is, and never a negative:
1. when the verdict does not fit (`verdict.fits === false` is what colours the dot:
   `S.verdictWords` reads `!V.fits` first, `studio.js:1576`-`1585`), the refusal sentence goes beside
   the dot — a line in the fit panel `S.FitButton` already opens (`:99`-`101`, the `st-fit-row` list),
   fed from the same string the toast carried. The Send button stays enabled (an owner who cannot press
   it cannot read why), and its tooltip names the state it is in;
2. `splitPolicyCore3` clamps the reported allowance to `Math.max(0, left)` and branches the wording:
   when the carriage is what does not fit, the sentence names the two things that would free room
   (video seconds, complication tiles) rather than a negative number. The `fits at N KB` clause that
   already appears at `:5786` stays.
**Acceptance.** a drive whose carriage does not fit renders the new sentence and the suite asserts no
`-` before a digit anywhere in it; `node tools/bake/bake-parity.js` byte-identical and
`python3 tools/bake/bake_drift.py` zero drift (a copy change must not move a byte); with the fit over,
the fit panel's first row is the baker's sentence and equals the toast.
**Files:** `orbtheme-baker.js` (the sentence), `studio@1/words.en.js` (the panel's line — the kit's
words file holds the `baker.*` keys too, at `:701` onward; there is no `baker@1/words.en.js`),
`studio@1/studio.js` (one row in `FitButton`'s panel), `clock-logic.js`,
`apps/clock/editor/_selftest/headless-estimate.test.js` (it already drives `splitPolicy3`).
Step 2 owns this.

### Z1-F1 — the digital time has no control (this is PV-B's missing text)
**Cause.** The mechanism already exists and is tested; the **editor never offers it**, so a converted
digital design falls back to hands. A `datetext` flare with `timeDigits: true` bakes `%H`, `%I`, `%M`,
`%S` as fixed sets of digit images — `dtCells(op, strip, cs, timeDigits)` at
`apps/clock/editor/watch-engine.js:2658`-`2666`, reached from `dtPlan`, whose cache key carries `|td`
(`:2694`), and the normalizer keeps the field only for `icon: 'datetext'` with `arc !== true`
(`:6091`). It is engine-tested (`_selftest/headless-engine.test.js:638`-`642` holds the `3,10,6,10`
cell plan), it is spec'd as bench prototype 1 (`docs/specs/clock-bench-prototypes.md` §1) and two bench
designs carry it (`_selftest/bench/proto-digits-images.orbdesign`, `proto-digits-seconds.orbdesign`,
written by `_selftest/make_bench_designs.js`). What is missing is the control: the datetext block
(`apps/clock/editor/clock-logic.js:4277`-`4296`) builds a format field, a case pick, a line pick, the
glow rows and a baked-cell count, and no `timeDigits` row — so the only designs that can carry it are
hand-written JSON. A converted Casio-style design therefore loses the digital readout its template had,
and that lost readout **is** PV-B's "missing text" (owner ruling: PV-B is this gap, not a second bug).
**Fix.** Open the door here; flag what came through the converter there.
1. one control in the datetext block — **Time as digits** / **As words**, writing
   `{ timeDigits: true }` / `{ timeDigits: undefined }` through `setComp` — offered only when the
   format holds a time token (`%H %I %M %S`), the way one case style alone offers the seconds opening;
   the cell count it produces reads in the row that already says how many images the text bakes as
   (`E.dt.plan`, `:4291`). Step 5 owns the copy and the exact placement.
2. it stays a `datetext`-only, non-arc field: the engine's guard at `:6091` says so, and widening it
   is a separate question, not this item.
3. the faces it draws with are the already-vendored pixel/mono group in `FONTS` (`silkscreen`,
   `pressstart`, `vt323`, `majormono`, `spacemono`) — no synthetic segment font, no new binary; the
   offline-fonts item is what guarantees those faces reach a bake with no network.
4. the converter's side (re-convert digital designs once the door exists, and flag a converted design
   that lost a text time display) is **site work** in orb-os-net against `zion-import`. This slice
   names what it looks for — a `datetext` flare whose design has no `timeDigits` while its source
   carried a digital readout — and stops there.
**Acceptance.** Step 5's: `headless-engine.test.js` round-trips `fmt: '%H:%M'` + `timeDigits: true`
through `serialize()` and reports the same `3,10,6,10` plan the engine test already holds; the control
is present for a time format and absent for `DD MMM`; `node tools/bake/bake-parity.js` stays
byte-identical for every existing case; one bench design reaches it and
`make_bench_designs.js --check` covers it. Legibility at the bench floor is
`apps/clock/editor/_selftest/headless-legible.test.js`.
**Files:** `clock-logic.js`, `clock-words.en.js`, `_selftest/headless-engine.test.js`,
`_selftest/make_bench_designs.js` and `_selftest/bench/`, plus `tools/rebake_shelf.py` and `Makefile`
from the fonts item. Words are English-only — `clock-words.en.js` is the only words file either app
has — so no other locale moves.

## The bake's fonts must be in the repo, not on a CDN (owner ruling)

**Cause.** The clock's headless bake driver links ten Google Fonts sheets:
`apps/clock/editor/_selftest/bank3-drive.html:16`-`25`, and the Makefile lets the clock bake reach the
network for it (`Makefile:286`-`291`: `net=none; [ $$app = clock ] && net=bridge`) while flights and
check bake `--network none`. Every other app's bake is offline and therefore reproducible; the clock's
is not, and an orb-studio.net deploy that re-bakes behind a firewall gets fallback metrics and ships a
different dial. `tools/bake/README.md` documents the gap as *expected* behaviour — this item ends that.
**The faces are already in the repo — measured, not assumed.** `vendor/fonts.css` is 107 `@font-face`
rules over 36 families with **0 remote `src:` and 0 `@import`**; 96 `.woff2` are on disk,
`vendor/MANIFEST.json` records 93 (`url`, `local`, `sha256`, `bytes`) with the scripts beside them, and
every family named by the engine's `FONTS` table is present. A hubbed editor already gets them offline
through the alias `runtime.go:60` (`"fonts@1": {dir: "vendor", …, vendor: true}`), which
`runtime_test.go:37-51,73` asserts face by face. So the ruling is about the *bake*, not about copying.
**Coverage of what the bake actually draws** (`docs/specs/v192-ed-font-audit.py --engine`, the
range-aware audit whose numbers step 5 ports to node): of the 35 engine faces, 32 lack a *precise*
entry for at least one of the four combos the editor preloads (`700/normal`, `500/normal`,
`600/normal`, `600/italic` — `clock-logic.js:1253`). That is not a vendor gap: the CDN sheet the drive
loads today asks for `Cormorant Garamond:ital,wght@0,600;0,700;1,600` and nothing at 500, and the
pixel faces (Silkscreen, VT323, Press Start 2P, Monoton, …) are single-weight on Google too. The cuts
the sheet holds are the cuts the CDN is asked for, so the offline fallback chain — which is written
into `FONTS` itself, `"Barlow Condensed", "Arial Narrow", sans-serif` — resolves the same way with and
without the network. Step 5's job is to make that true *by measurement* rather than by this argument,
which is what Do it 1 and Do it 7 are: a coverage test, and a bake that refuses to produce a dial whose
faces did not load.
**Fix.**
1. `tools/check_vendor_fonts.js` (new, node, no browser, in `check-editor`): every family the engine or
   flights can put on a dial has an `@font-face` in the sheet, every `src` is relative under `fonts/`
   and exists on disk, and no page under `apps/clock/editor/_selftest/` mentions
   `fonts.googleapis.com`. A generated sheet with renamed-hash files fails silently today; this fails
   loudly.
2. `deploy_test_folder.py`'s `APP_FILES` (`:30-43`) stages `vendor/fonts.css` and `vendor/fonts/`, so
   the flat bake folder can serve the sheet its page now asks for; the five pages listed in step 5's
   §Do it 3 take the sheet path from `?fonts=` (default: the in-repo relative path) and
   `rebake_shelf.py:93` passes `&fonts=fonts.css`. No HTML rewriting: the drive page already takes
   `?dial=&name=&appv=`, and `bake-parity.js:345` with its `/rt/vendor/fonts.css` route at `:368` is the
   proof a bake page can draw from the repo's own sheet.
3. `Makefile:286`-`292` loses the clock exception (`net=none` for every app) and the comment at
   `:281`-`284` — which today says the clock bakes with a network *on purpose* because the fonts ride
   the CDN — is rewritten. `tools/orbchrome.py:192`'s `--allow-file-access-from-files` **stays**: it is
   what lets a `file://` staged page read its sibling `fonts.css`, not a hazard.
4. the shelf is re-baked (`make rebake-shelf`) and the definition of done is `tools/bake/bake_drift.py`
   reporting **no movement** per theme; if a face does move, the step records the themes and the owner
   decides between a new bake pin and dropping that face — this slice does not decide it.
5. `tools/bake/README.md` stops describing the network bake as expected.
6. the follow-up the owner named (*"the simulator's editor preview opens the said link, too"*) is
   listed in §Out of scope, not folded into this step.
**Acceptance.** `timeout 900 make rebake-shelf` with every app on `--network none`, then
`timeout 900 make rebake-shelf-check` green, then `python3 tools/bake/bake_drift.py` reporting no
movement; `node tools/check_vendor_fonts.js` green; `grep -rn fonts.googleapis
apps/clock/editor/_selftest/` empty; and, as the negative control, a drive page whose sheet URL is
rewritten to a dead one must *refuse* the bake naming the family — a tripwire that never trips is not a
tripwire.

## The flights editor (FE1, FE2, FE3)

`apps/flights/editor/flights-editor.js` rides the same runtime as the clock — its `editor.json` names
`host@1`, `studio@1`, `theme@1`, `baker@1`, `fonts@1` — and its app object (`:706`-`747`, registered at
`:750`) already declares `slug`, `migrate`, `check`, `blank`, `templates`, `start`, `picture`, `steps`,
`parts`, `fields`, `views`, `play`, `layers`, `draw`, `bake` and `fit`. Four things it does not declare
are the source of all three findings: **`depth`, `recommend`, `nav`, and a back destination** — the last
of which is ED1's host work, not a flights change.

### FE1 — no depth table, so flights' right pane is one long flat list
**Cause.** The owner's wording is *the same three-depth treatment as the clock … Basic / More / Pilot
(flights' own names for Look / Fine-tune / Watchmaker), a depth table per pane, so it isn't overwhelming*.
The mechanism is the one described in §The two host gaps: `S.Fields` folds a pane into three depths only
when a table arrives (`studio.js:1429`), the table comes from `S.depthTable(app)` (`:1475`, reading
`OrbData['depth:<app>']`), and the generic right pane the flights editor gets is built at `host.js:937`
without one. The three group titles are kit words, read by key at `studio.js:1444`-`1445`
(`studio.depth-fine`, `studio.depth-watchmaker`, both in `studio@1/words.en.js:348`-`351`), so an app
cannot today name its own — which is the second half of the finding, since the owner named flights' three.
**Fix.**
1. a new `apps/flights/editor/flights-depth.js` registering `depth:flights` in the same one-statement
   data shape `clock-depth.js` uses (its header comment and `data-lint.js`'s `lintDepth` are the
   authority), keyed by the six step ids at `flights-editor.js:719` — `scope`, `map`, `arm`, `planes`,
   `words`, `frames` — with at most five `look` keys each, exactly as the clock's table limits it;
2. one argument at `host.js:937`: `depth: (S.depthTable(A.slug) || {})[step] || null`, applied **only**
   on that generic-pane branch, so an app that owns its right pane (the clock, through
   `PN.right` and its own `depthOf`, `clock-logic.js:3970`, `:4028`) is untouched. `A.slug` is the app's
   own declaration (`flights-editor.js:707`, `clock-host.js:481`);
3. `S.Fields` takes the three depth labels and their tips as arguments, defaulting to the kit's existing
   keys, and flights names its three in `flights-words.en.js` — the kit's words do not move, and the
   clock's rendering does not change;
4. `editor.json`'s `module` list gains the new file, in load order beside `flights-words.en.js`.
**Acceptance.** `make check-editor`; `data-lint.js` green over the new data file;
`node apps/flights/editor/_selftest/headless-arm.test.js` asserts a `depth:flights` table exists, that
every key in it is a key some flights field really declares, that each of the six steps renders the
`st-depth` groups (`studio.js:1436`) with flights' own three titles, and that no field is lost — the
walk is the same claim `headless-words.test.js` makes of the clock's table. `python3
tools/bake/bake_drift.py` — no movement: the depths move no pixels.

### FE2 — the start sheet: flights has no recommended start
**Cause.** The sheet mode is the kit's, and it is switched on by one app key. `host.js:1000` reads
`var recT = A.recommend ? tmpl(A, A.recommend) : null;` and only `recT` makes `sheet:` non-null at
`:1004` — the recommended card at `:1008`-`:1011`, the *From my designs* row at `:1012`, the gallery line
at `:1014`. Flights declares `templates` (`flights-editor.js:712`) and `start: 'modern'` (`:717`) but no
`recommend`, so `recT` is null and it gets `S.StartFlow`'s plain four-way start instead of the sheet the
clock shows. So the finding — *a recommended base option, start from a preset (gallery), build your own,
open a file* — is one declaration, not a new surface.
**Fix.** `recommend` on the app object, read from a flights template table of its own — the clock's pack
is the model (`clock-host.js:491`-`501`: a `templates` getter over `OrbData['templates:clock@en']` plus a
`recommend` getter, with a preset that has no entry falling back to the engine's own name and blurb).
Step 4 adds `apps/flights/editor/flights-templates.en.js` as `OrbData['templates:flights@en']` in the
shape `data-lint.js`'s `lintTemplates` (`:124`) accepts, with `recommend: 'modern'` — the template
`start` already picks (`flights-editor.js:717`), so the recommendation and the default cannot disagree,
and names and notes that fall back to `B.startInfo(k).title` and the ground title for any preset the
file leaves out. The note under the card is the app's own: the kit draws `recT.note` (`host.js:1008`),
which flights already supplies per template at `flights-editor.js:714`.
**Acceptance.** headless, on the flights editor: the start step renders `st-sheet-eyebrow`, the heading
and the recommended card — the assertions at
`tools/orb-manager/web/runtime/_selftest/headless-host.test.js:246`-`250` are the precedent for exactly
those three — and the recommended card is the `modern` preset; a fresh design from it bakes. No depth key
is needed for this, and no bytes move.

### FE3 — the rest of the clock's shape: `nav`, the spine, Versions, colours, Start over
**Owner ruling to seek before step 4 ships** (the design doc's §Owner questions item 3): *the findings
want flights to match the clock's look and feel **throughout**. Do you want the full kit page set, the
trimmed set, or its hand-rolled pane left alone?* Step 4 ships the trimmed set — depths, the sheet, the
navigation, and the arrow — and lists the rest here rather than assuming it.

What the clock uses that flights does not, each with the real surface and what it would take:
- `nav: 'list'` (`clock-host.js:506`) — the host then swaps the step tabs for the **Go to** dropdown
  (`host.js:1083`-`1087`) and puts the render link in the fit row (`:1091`). One key on the app object;
  flights' six-tab step strip (`:719`) becomes the clock's single Go-to control. This is the
  cheapest parity item in the slice and step 4 takes it;
- **Versions** (`host.js:353`-`390`) — the host owns the panel and it appears for any app whose session
  reports `ses.versionsHere()` (`:375`). Nothing app-side beyond the session's own store: flights must
  write through the same `theme.put` path the clock uses, which is a session question, not a panel one;
- **Your colours** — the host reaches the app's palette through `H.colourAt` / `H.setColour`
  (`host.js:181`, `:190`, `:195`), which fall back to `setIn` when the app declares nothing. The clock
  supplies the pair (`clock-host.js:572`); flights' colour fields would need the same two functions to
  share a palette between parts. Deferred — it is a design-shape change, and stored flights themes hold
  their own hex values;
- **the migration runner** (`tools/orb-manager/web/runtime/_runner/migrate.js`) — flights ships
  `schema: B.SCHEMA` (3, `flights-bake.js:68`) with inline `migrate` handlers (`flights-editor.js:709`)
  and `make check-migrations` drives
  the runner; step 4 checks flights' chain runs through it and leaves the handlers where they are;
- **Start over** — already the host's, and already in the bar's overflow
  (`host.js:892`, `:993`-`996`, `:1088`); step 1's **Start again** row on the spine is what makes it
  reachable the way the clock's is, and it applies to flights the moment flights gets the spine (`nav`)
  above. No step-4 work.
**Acceptance.** `make check-sandbox`; the flights editor renders the Go-to dropdown instead of the tab
strip, the fit row carries the render link, and a schema-1 flights fixture migrates to 3 through the
runner with the same bytes the inline handlers make. The shelf re-bakes byte-identically
(`python3 tools/bake/bake_drift.py`) — re-hosting a pane must not move a pixel.

## Step 4's run: what the three items met on the way in

Step 4 (FE1–FE3) is written. Five things the spec could not know turned up, and each is named here
rather than left in a commit message.

- **A changed app is a versioned app.** Once flights' editor bytes move, `tools/check_app_versions.py`
  (ruling 39) refuses the re-hosted `flights.orbapp` under `v1.9.1`, and the bump it demands then
  makes `tools/rebake_shelf.py --check` refuse the shelf theme that carried the old stamp — so the
  step that ships FE1–FE3 also owes `apps/flights/version.txt` → `v1.9.2` and a re-baked
  `flights-scope.orbtheme`, both outside its scope list. Step 1 set the precedent for exactly this
  pair on the clock. The re-bake moves no pixels: the old and new themes are the same length and
  differ in 16 bytes, all of them the header's serial/CRC/time stamps and the design region's one
  `made` byte, and the card stem stays `flights-scope-6a0fc390cd50`. This branch's scope list does
  not carry the pair, and the step refuses to widen its own list or edit its own gate: the pair
  waits on the orchestrator's ruling, and the refusal above is the step's open question.
- **The shallowest depth has no header to name.** The kit draws Look's rows and nothing above them
  (`studio.js`'s `g.look.map(draw('look'))`), so there is no string slot for *Basic*. It ships as a
  key and a words entry the kit does not read, so the owner's three names are all in one file and a
  follow-up that draws the shallow header can name it from there.
- **Rows whose label changes with the design cannot be listed.** `Tint`/`Colours`, `Face` and the
  map's ink and number rows answer to the design they are drawn on, so they have no one key to be
  named by; they stay literal and the kit puts them in the third drawer, which is what the clock's
  own table already does with the arm's picture rows.
- **`editors-smoke.js` cannot walk into an app that recommends.** Its probe presses the plain four
  ways' `New` button, which a sheet no longer draws, so since step 1 it fails for the clock too —
  and the check is not in `check` or `check-sandbox`, which is why it went unseen. The two-line fix
  (press the sheet's recommended card, else its first card) was proved on this step's editor out of
  the tree: 30 checks green for both apps, hub and web. It belongs to the suite's owner.
- **`words-literals.js` still does not read `flights-editor.js`.** The audit was deferred on purpose:
  the file carries the traffic fixture's callsigns, the option lists, the font names, `'Title Case'`
  and `'Aa'`, and a naive pass refuses those as words. The audit that ships is the one the suite can
  enforce — the flights suite fails on a key the words file forgot *and* on an entry the editor never
  asks for. Widening `FILES` is a separate step with a carve-out list in hand.

The sheet's own strings are the host's and unchanged: eyebrow *New flights*, heading *What should we
start from?*, line *Every choice gives you a flights that already works…*, and *Start with an empty
case* for Build your own. Three of those read badly in English and are the owner's to reword in
`tools/orb-manager/web/words.en.js` — `a flights` for want of a plural-safe `{title}`, and the
empty-case row, which for a watch app in a rack means the case and for flights means nothing at all.

## Step map

Five steps. The order is not cosmetic: step 1 is the host work the other steps build on, and step 5
comes last because it flips `make rebake-shelf` to `--network none` for **every** app — a step that
quietly still needed the CDN would only fail there, and it fails loudly.

| # | Spec | Items | Hard |
|---|---|---|---|
| 1 | `v192-ed-1-kit-back-start.md` | ED1, and CE1's way back to the start sheet — both navigation plumbing | yes |
| 2 | `v192-ed-2-finish-copy.md` | CE7 (the dot and the negative), CE3 (the clipped mech label), CE4 (the sub-dial's own drop) | no |
| 3 | `v192-ed-3-case-and-hands.md` | CE5 (case tiles), CE2 (one glass control), CE6 (magnetic hand drags) | no |
| 4 | `v192-ed-4-flights-parity.md` | FE1, FE2, FE3 — depths, the start sheet, the clock's navigation | yes |
| 5 | `v192-ed-5-bake-fonts-offline.md` | the bake's font supply, Z1-F1 (PV-B) | yes |

Ownership does not overlap. Step 1 owns the kit's bar, its spine row, its words and the hub. Step 4
owns every line of the flights pack and takes exactly two shared lines — `S.Fields`' depth titles
become arguments, and one host line so a component-less app can have depths — both written so the clock
renders byte-identically and covered by a regression assertion. Steps 2 and 3 share `clock-logic.js`
and `clock-host.js`, so they run in that order and neither renames the rows the other moves.
`v192-ed-chain.json` carries this map, and each step's `scope` is exactly its spec's *Files owned*.

**Every step's verify runs the step gate `make check-editor`** (`Makefile:137`-`168`): the clock's
headless suites, `bake-parity.js`, the flights arm suite, the runtime's own aggregator, `data-lint.js`
and `words-literals.js`. A `hard` step and the last step additionally run the full gate
`make check-sandbox` (`Makefile:63`, which calls `check-apps` and `check-editor` and every
`tools/host_*_test.py`). CE4's and the fonts work's second proof is `python3 tools/bake/bake_drift.py`:
a UI or copy change that moves a baked byte is wrong.

## Verification

Every step's `verify` is an executable shell command: the gate, the suites that step moves, and a
scope guard that fails the step if it touched a file its spec does not own. Nothing here invents a
harness — each command is one the Makefile already runs or a suite file already in `_selftest/`. For
this design slice itself the verify is the one the task named: `python3 -c
"import json;json.load(open('docs/specs/v192-ed-chain.json'))"`, every `spec` path in it exists, every
verify contains the gate it is bound to, and `git diff --name-only HEAD | grep -v '^docs/specs/'` is
empty.

## Owner questions

These are the decisions the findings say to ask for. Each is raised by
`claude-review-loop.sh --notify` at the boundary of the step named, and the step ships the
placeholder recorded here until the answer lands.

1. **CE5 — case tile style** (before step 3 ships): *Two ways to show a watch case in a 112-pixel
   round tile. (A) draw the case's **section** — the profile that names the style: stepped's ledges,
   coin's reeding, riveted's studs, insert's enamel ring. (B) keep the live render and **crop tighter on
   the rim** so the style reads at about 2x, like a product photo. (A) is unmistakable and is a new
   drawing — which makes it the owner's, not an implementer's; (B) is one rectangle and needs no art.*
   Placeholder shipped by step 3: **(B)**, as one named crop constant beside `drawCaseThumb`
   (`clock-logic.js:2062`-`2082`), with **today's crop still the one in use** — so switching to (A) later
   is additive and the shelf does not move. Step 3's `case_distinguishability.py` prints the pair-by-pair
   margins for both crops, so the choice is made on measured separation.
2. **CE2 — how far to merge the glass** (before step 3 ships): *The plumbing fix (give the glare row its
   missing library argument) needs no decision. The layout does: three surfaces ask something glass-ish —
   the Case tab's glass and screen-line block, the Light tab's `outer*` room light, and the Layers rows
   that scroll to the first. Do you want them left in place with one hint row naming which is which (what
   step 3 ships), the screen-line and glare block moved to the Effects tab, or the duplicated lighting
   wording on the Light tab retired through `_migrate`? The last one changes a stored design's shape and
   needs a design-version bump.*
3. **FE3 — flights kitchen sink** (before step 4 ships): *The findings say the flights editor's own parts
   table and tab strip are a deliberate duplicate of the kit's, kept because it is the bench's
   full-fidelity case. Do you want flights to gain the kit's whole page set — Parts, Render, the start
   sheet, Versions, Your colours, the library picker, the migration runner (each named in §FE3 with the
   real host surface) — the trimmed set, or its hand-rolled pages left alone?*
   `recommend`, the depths and the start sheet ship either way; step 4's placeholder is the trimmed set
   (depths, start, spine, arrow).
4. **ED1 — how much the tooltip should say** (no blocker): step 1 ships the arrow naming its
   destination — one key per destination beside `host.back-to-the-themes-page` (`studio@1/words.en.js:98`),
   which stays as the fallback for a token the kit does not know, and `studio.back` as the last one. If
   you would rather the arrow always said plain "Back" now that it actually moves, that is one line in the
   host's `backTip` (`host.js:1078`) and no words change.
5. **Fonts — only if the audit finds a real gap** (before step 5 ships). Measured now: the vendored sheet
   holds every family the engine names and every weight the bake actually requests, and the faces it does
   not hold (500 of Cormorant Garamond, 600 of Bodoni Moda, the 500/600s of Space Mono, `600italic` of the
   variable faces) are cuts **the CDN sheet does not request either** — so the browser's synthesis is the
   same offline and online. If step 5's ported audit finds that wrong, the choice is: vendor the missing
   cut (more repo bytes, honest bake), drop the face from the catalogue, or re-pin the shelf with the new
   bytes. Default: vendor the missing cut.

## What this slice deliberately does not claim

No CE/FE item is fixed here — only specified. The one place the spec asserts a number it has not
measured is the case-tile distinguishability floor and the CE4 `drop` multiplier's exact curve; both
steps are told to measure first and state the constant they found, and the specs say so where they
say it. Every other line number above was opened in this tree at `21441c7228c5`.

## Out of scope (named, not silently skipped)

- **The owner's follow-up, "the simulator's editor preview opens the said link, too."** Step 5 takes the
  *bake* offline; the simulator's preview is a different consumer of the same sheet, in the simulator's
  own boot path, and it is listed here rather than folded into a step that is already the only one to
  touch a shelf.
- Any new visual design language: icons, layouts, art, the tile styling beyond what CE5's chosen
  candidate needs. This slice specifies plumbing and names the placeholder.
- **The `ux-` findings from the same review round.** They are another slice's, and the `ux-` prefix is
  reserved for it; nothing in these five steps borrows one.
- A flights digital face, and any CE item that would need the schema to change shape.
- **Art**: new case/glass/strap/complication/dial artwork. Step 3 changes the case CROP, which is a
  rendering parameter, not art; any new tile imagery is the owner's, and the spec names the
  placeholder ("use the first stock case, larger") where a step would otherwise need art.
- **Visual design**: icons, colours, spacing, layout. Steps change control *placement* where a
  finding is about position (the sub-dial shadow control), but they propose no palette, no icon and
  no new layout, and each such place says "propose it, do not invent it".
- **A real case-photo render at the new crop.** Step 3 makes the crop configurable and proves the
  configuration is used and byte-stable. A 20-image re-bake needs the owner's choice of close-up
  position and size — see step 3's "Waiting on you" section.
- **A start-screen design for flights.** Step 4 builds the step in and names the placeholder copy.
- **Flights' three depth labels.** FE1 asks for flights' own names for Look / Fine-tune / Watchmaker;
  step 4 ships *Basic / More / Pilot* as literal words in `flights-words.en.js` and flags them, because
  the owner named them and the wording is theirs to keep.
- **`site@1`'s back handling.** That runtime is served by orb-os-net and is not in this repository;
  step 1 names the message shape it should consume and stops there.
- **Per-theme bake-fail triage, and the PV-B storage numbers.** Both are measurement reports the
  review round asked for and no tool in this repo produces; step 5's byte-drift gate is what catches a
  regression here, and a triage script is a slice of its own.
- **`splitPolicy3`'s allocation order** (dial → complications → hands): real, and a design question,
  not a v1.9.2 finding. Named here so the next round can pick it up.

## Risky / load-bearing to get right

1. **Byte stability.** Three of the five steps touch what gets baked. The guard for all of them is
   the same two commands: `node tools/bake/bake-parity.js` (identical bytes across two engines) and
   `python3 tools/bake/bake_drift.py` (identical bytes against the golden shelf). A step that passes
   its own test and moves drift is wrong.
2. **One bar, one spine row, every app.** `S.TopBar` (`studio.js:104`-`108`) and `S.Layers`' head row
   (`:1529`-`1533`) are drawn for all four hub apps, so step 1 adds **optional** controls to both and
   keeps today's fallbacks (`p.backTip || W('studio.back')`). A required prop there breaks flights.
3. **The `from` value must come from the boot params, never from a re-read `location`.** The hub can
   send `?app=flights` while the editor's URL carries the theme it came from; re-parsing `location`
   inside a component is how a back destination ends up pointing at a different theme.
4. **`rebake_shelf.py`'s network mode is the only place the fonts question can hide.** If you change
   it without first changing `bank3-drive.html`, the gate goes red for the wrong reason. Do step 5 in
   the order the spec gives.
5. **The drive page's font list and `watch-engine.js`'s `FONTS` must stay the same length** —
   `bake-parity.js:368-375` asserts it (`watch_engine_fonts: <n> in drive sheet`). Step 5 changes the
   sheet's link, not its contents, for exactly that reason.
6. **The host test suite is load-bearing for step 1 and is already the densest in the repo** (~210
   checks). Add to the kit's `headless-host.test.js` style — one `host.<api>()` call plus a DOM
   assertion — do not restructure it.

## Owner answers (orchestrator, from the owner's standing rulings, 2026-11-24)

- **FE3:** the WHOLE kit page set for Flights (Parts, Render, the start sheet, Versions, Your colours, the library picker, the migration runner): the owner ruled "basically it needs to match clock's look and feel" (FE3). Not the trimmed set.
- **CE2:** merge into ONE place: the owner ruled "case and outer shine, glass, and case&glass are the same thing, we shouldn't need all three" (CE3) and that a glare photo replaces the glass (CE2). Retire the duplicated wording through `_migrate` with the design-version bump; screen lines and glare live with the glass in that one control.
- **CE5:** (B), the tighter crop on the rim, about 2x: the owner asked for "a bigger close-up of the case edge itself probably 2x of what we show today". Make (B) the crop in use, not only a constant.
- **Fonts:** as the audit decides; the owner ruled the fonts are copied into the repo either way.
