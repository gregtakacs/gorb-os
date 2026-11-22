# Clock Bench phase 1 and 2: a clock that tells the time, one reset per part, work that survives a refresh, owner words, the look through tokens, three depths, and the files Zion owns (2026-11-22)

**Status: spec for review. Nothing here is built yet.** No engine change, no design-schema
change, no firmware change: every step is editor-side or hub-side, and the theme bytes a design
bakes do not move (§8 proves it).

The Clock Bench page (greg for Zion, 2026-11-21) agreed a plan in its "changes" view. This spec
turns its Phase 1 (changes 1 to 5), its Phase 2 (changes 6, 7) and "How I'd like us to split
it" into steps grounded in the code at `integration-10` @ `8ce86ca9`. Change 3 ("Never lose
work") was on hold under K9 and is now ruled (greg, 2026-11-22): **autosave as a draft entry in
the library, on the hub's disk or the site's design store, never browser storage; a reload
reopens that draft; in the shared kit** (§3.6).

## 0. Rulings that bind

- **Order (greg, 2026-11-21/22):** import fidelity (done) → bench prototypes (on hardware now) →
  **this spec** → the remaining yes items (`clock-yes-items-design.md`).
- **K9** (`docs/theme-editor-kit-plan.md` §K9, 2026-11-04): "browser storage is not something an
  editor should depend on … Autosave is gone." Amended by the owner, 2026-11-22: **autosave
  returns as a library draft** (the hub's disk, or the site's design store), so K9's principle
  holds and only its "autosave is gone" line changes (the kit plan carries the dated note).
  Nothing here keeps work in the browser. The only per-browser values added are viewer
  conveniences of the kind already there (the palette tab, `studio.js:556-558`; the calibration,
  §0.1 ruling 2): the dark-mode choice.
- **K10**: one library entry per name. Nothing here adds an entry kind: the autosaved draft *is*
  K10's draft.
- **§8.1** (2026-11-08): Orb Manager owns the editor page; an app cannot replace the start step,
  the Render step, the stage or the readouts. Ruling 4 fixes the start's order (fresh, template,
  library, import); amended by the owner on 2026-11-22 for an app that opts in, the clock first (§3.2).
- **The runtime is versioned per id** (kit plan §0.1): files may be added to `studio@1`, nothing
  an existing editor reads changes meaning.
- **Features must be meaningful, cost the glass nothing, and be worth having.** Nothing here
  reaches the orb at all.
- **The split** (Clock Bench, "How I'd like us to split it"): Zion owns the kit's tokens, the
  label table, the depth table and the template list; greg owns the engine, the design format,
  baking and the Orb's limits. "None of these files can break a bake." The test suites are the
  gate for both, and **greg approves every change to the repository, Zion's files included**
  (owner, 2026-11-22, Q9).
- **The owner's answers of 2026-11-22** to this spec's first questions are in §10; three remain
  open (§11).

## 1. What is true today (cited)

**The start.** The host draws the start (`host@1/host.js:601-627`, `studio@1/studio.js:265-306`
`StartFlow`): four choices in ruling 4's order. "New" builds `A.blank` and its note reads
`A.blank.note + ': a blank design, every part present'` (`host.js:615`); the clock's blank note is
`'Nothing yet: no dial, hands, case or glass'` (`clock-host.js:338`), so the tile reads "Nothing
yet: no dial, hands, case or glass: a blank design, every part present" — the contradiction the
Bench page names. The editor opens on `start: 'skeleton'` (`clock-host.js:345`). The templates
are every `WatchEngine.PRESETS` entry in key order (`clock-host.js:339-344`,
`watch-engine.js:988`); there is no plain clock among them. A template tile press replaces the
design and calls `ses.restart()` (`host.js:610`), which empties undo and redo
(`theme@1/session.js:366`).

**Reset.** Two resets exist. The host's title bar has "Reset to <base>" (`host.js:661`), armed by
a second press within 4 s, putting the whole design back to its start with the name kept
(`host.js:533-540`). The clock's inspector has "Reset" for the current tab (`clock-host.js:306`,
`clock-logic.js:746-760` `resetTab`), which resets a whole category (every part on the Parts tab,
the whole dial), plus a hand-set "Reset" (`clock-host.js:322`). The clock class still carries its
own pre-host `resetDesign` (`clock-logic.js:4776-4781`), unused hosted.

**Words.** Every label, hint and status line is an English literal in code: about 325 field
builder calls in `clock-logic.js` (`Rg` 78, `Ch` 42, `H` 42, `Nt` 63, `Sl` 36, `Co` 25, …), about
50 status lines, the catalogue's blurbs (`clock-logic.js:3840-3846`), the layer labels in
`stack.js` (`:46-58`, `:111-112`, `:168`, `:186-188`), the engine's name tables
(`watch-engine.js:156` `CADENCES`, `:198` `COMP_TYPES`), and the kit's own sentences in
`host.js`, `studio.js` and `theme@1/measure.js:127` (the fit's `short`, "Fits · 6 fps", to which
`host.js:547-548` appends the size). Two pieces of logic **read label text**: the fields'
inherit links (`studio.js:1036`, `:1046-1049` match `inherit[i].re` against an option's label;
the clock passes `/^(Same as dial|Match dial)/` and `/^Default\b/`, `clock-logic.js:3990-3991`)
and the clock's swatch mapper (`/Match dial/.test(o.label)`, `clock-logic.js:3998`). The clock's
suites find fields by label text (`label === '…'`: `headless-ui` 29 sites, `headless-flow` 21,
`headless-wheels` 16, `headless-stack-ui` 5, two more).

**Look.** `ui@1/ui.css:5-7` holds 16 tokens, which `runtime_test.go:314` holds equal to the hub
page's `web/app.css`. `studio.css` reads 112 `var(--…)` and still has 22 literal colours;
`studio.js` 16 hex literals (`on()` at `:1037`, the swatch borders in `Co` at `:1095-1112`,
`layerRows` at `:1255-1263`); `clock-logic.js` 31 (`on()` at `:3970`, `stepOpts` at `:3817`);
`clock-host.js:24-45` its own CSS on the tokens plus `#2b3540` and `#fff`. Radii are literals
(`ui.css`: 5, 6, 7, 12 px). The UI face is `system-ui`; Inter is not vendored
(`runtime/vendor/fonts.css`, 107 faces, none Inter). The engine never reads CSS: no
`getComputedStyle` or `var(--` in `watch-engine.js`, `dial-renderer.js`, `stack.js` or
`baker@1/orbtheme-baker.js` (grep, this session).

**Loading.** The hosted page (`host@1/page.html`) loads the runtime, then each `module` file
`editor.json` lists. `editor.go:744-745` refuses a module that is not a plain `.js` file of the
editor; the region packs every top-level file of the editor directory (`apps/sdk/orbsdk.py:430-442`).
So a new data file in `apps/clock/editor/` ships in the `.orbapp` and loads if `editor.json` lists
it.

## 2. Kit or clock: where each change lives

The rule: what every app's editor would want lives in the kit (`tools/orb-manager/web/runtime/`),
so flights, weather, radar and pomodoro get it when each gets the same pass; what only knows the
watch lives in `apps/clock/editor/`.

| Change | Kit (`studio@1`, `host@1`, `theme@1`) | Clock (`apps/clock/editor/`) |
|---|---|---|
| Words plumbing (§4.1, §4.2) | the lookup `OrbStudio.words` with locales (English the default), the data-file convention, the lint, label objects in `fieldKit`, the grey engine tag in `FieldRow` and `layerRows`, refusals as codes (`baker@1`, `theme@1`) | `clock-words.en.js` and its families; the engine's refusals as codes |
| 1 Start with a clock that tells the time | `recommend` in the host contract and the prototype's start sheet (§3.2), opted into by the clock first | the `plain` template, `clock-templates.en.js` (names and notes), `start: 'plain'` |
| 2 One reset per part, Start over… | "Start over…" in the top bar, "Keep what I have", a template picked from it is one undo step, the unsaved-changes question | `resetPart` and the inspector's Reset |
| 3 Work survives a refresh | the autosave in `theme@1/session.js`, "Saved just now" in the top bar, the address naming the entry; the hub's `rev` check on a draft save (`tools/orb-manager`) | nothing: the clock's document is already `toDoc` (`clock-host.js:350-354`) |
| 4 Owner words | the kit's own words (`studio@1/words.en.js`), the fit as "✓ Fits on your Orb" with its numbers on a click | the clock's words, its R6/R8 sentences, the engine names as tags |
| 5 The look through tokens | `ui@1/tokens.css`, one token set for the editors **and Orb Manager's own pages**, light and dark; the literal colours moved to tokens, the radius tokens, the dark-mode switch; Inter and Geist Mono as shared `fonts@1` assets | the clock's own literals (`on()`, `stepOpts`, `clock-host.js` CSS) moved to tokens |
| 6 Three depths | the depth grouping in `Fields`, the data convention, the lint | `clock-depth.js` |
| 7 The list navigates | `nav: 'list'` in the host contract (steps become shortcuts) | the "For the whole watch" section under Layers, the selection driving the inspector |

Why the start, reset, depth and words machinery is the kit's: the Bench page's "Every app speaks
the same language" names exactly these patterns, and §8.1 ruling 1 already puts the start and
the top bar in the host. Why the templates, the depth table's content and the per-part reset are
the clock's: they are about watch parts, which the kit knows nothing of (kit plan §0.1, "apps are
atomic").

## 3. Phase 1

### 3.1 Change 1: start with a clock that tells the time

- **The plain clock** is a new engine preset, `PRESETS.plain` (`watch-engine.js:988`): a dial in
  the default enamel colour, the twelve hours in arabic numerals printed by the hour hand's scale,
  baton hour and minute hands and a sweeping seconds hand, the polished case and domed glass,
  no complications. It is greg's (a design is engine data); its name and note are Zion's
  (`clock-templates.en.js`, §4.4). `sound-engine.js:746` `PRESETS` gains `plain` (a mantel tick,
  no chime), and `headless-sound.test.js:121-122` (which counts seventeen) follows.
- **The clock opens on it:** `clock-host.js:345` `start: 'plain'`.
- **The start screen** (kit, §3.2) is the Clock Bench prototype's start sheet.
- **The blank's note** stops contradicting itself: `host.js:615` drops the appended "a blank
  design, every part present"; the note is the app's word for its blank (the clock's: "no dial and
  no hands, just the movement. You add every part yourself."). Every app's blank gets the same
  fix: flights', weather's and radar's notes read as a whole sentence on their own.

### 3.2 The start, laid out (kit): the prototype's start sheet

Owner ruling (2026-11-22, Q2): the clock first, the other apps later; the start must follow the
Clock Bench prototype's sheet. That sheet (the page's `.sheet` / `.starts` / `.tpls` / `.expert`
markup and its `openSheet`) reads, top to bottom:

- an eyebrow "New clock", the heading "What should we start from?", and the line "Every choice
  gives you a clock that already tells the time. Change anything afterwards.";
- **`.starts`, three cards in a row** (`1.25fr 1fr 1fr`): **Recommended · A plain clock** (its
  thumbnail, "A dial, the twelve hours and three hands. The quickest way to a clock that's
  yours."), **From my designs** ("Open a clock you saved on orb-studio.net, or one already on your
  Orb."; on the hub, the hub's library), **Open a file** ("A theme or design file someone gave
  you. It's added to your designs too.");
- **"Or start from a finished watch"**, then **`.tpls`**: a grid of template tiles (thumbnail,
  name, note), one press starts from that template;
- **`.expert`**: "For experts: **Start with an empty case** no dial and no hands, just the
  movement. You add every part yourself." and, at the right, **Keep what I have**.

`OrbHost.register` gains an optional `recommend` (a template key). With it, `StartFlow` draws that
sheet in place of today's four choices:

1. The recommended card is the `recommend` template; one press starts from it and goes straight
   to editing (as "New" does today, `host.js:616`). The prototype names a design started from the
   plain clock "Untitled clock", not the template's name; the words file carries that default
   name.
2. From my designs opens the library list (today's `pick === 'library'` panel, `studio.js:278-292`),
   worded through `hostText` (`studio.js:34`).
3. Open a file is today's import (§8.1 ruling 5: it lands in the library first).
4. **The gallery shows the app's templates other than the recommended one, in a random order**,
   shuffled each time the sheet opens: every current preset (about 18 for the clock, however many
   there are). My reading of "picked at random from the current presets" is "all of them, shuffled";
   if greg meant a random handful, it is one number in the host (`gallery: n`).
5. The empty case is a quiet button in the experts line; Keep what I have closes the sheet (§3.3;
   on the very first start, before any design was chosen, it is not drawn).

The shuffle is the host's (`Math.random`, not stored); a suite seeds it. Without `recommend` the
start is today's (ruling 4's order), so flights, weather, radar and pomodoro do not change until
each gets its pass. Ruling 8.1.4 is amended for an app that opts in (owner, 2026-11-22).

### 3.3 Change 2: one reset per part, and Start over…

**The title bar** loses "Reset to <base>" (`host.js:661`) and gains **"Start over…"**, which opens
the start screen over the current design and changes nothing until a choice is made:

- The host keeps the design it had (`before`) and the start screen gains **"Keep what I have"**,
  which closes it and puts `before` back with no history step.
- Picking the recommended template or a gallery tile from Start over… is **one undo step** (the
  prototype says "Started from <template>. Undo brings back what you had."). Whether the theme's
  name is kept is **open** (Owner question Q10). It does not call `ses.restart()`: Undo brings the
  previous design back. (A tile press on the first start, before any design was chosen, keeps
  today's behaviour.)
- Opening a library entry or importing a file switches documents, as today. A dirty design is
  autosaved first (§3.6) and the switch waits for that write. Only when it cannot be written (the
  store unreachable, a refused name, a 409) does the host ask: "Your changes to “Sectional” are
  not saved. Try again / Open without saving / Cancel". The host knows what is saved: it keeps the
  key (`keyOf`, as `clock-host.js:107-110` does for the clock) of the design at its last successful
  write, open or send, and compares.

**Each part's Reset** (clock) puts back that part alone, the way the design's template had it:

- **A part the template has** (same `id` and same `type` in `E.template(base).design.comps`):
  the template's copy, its place, look and what it shows.
- **A part the template does not have** (added by the author, or the template is the empty
  case): the defaults it was added with, keeping its `id`, `host`, `angle`, `dist`, `name` and
  what it shows. `addComp`'s inline defaults (`clock-logic.js:461-…`) are factored into a pure
  `compDefault(type, host, design)` that both call.
- **The dial:** the template's dial fields, keeping `comps` and `order` (today's
  `resetTab('dial')`, `clock-logic.js:748`).
- **The movement, the case and glass, and each whole-watch setting** (hand set, timing, light,
  sound): today's `resetTab` for that category (`:752-759`). The hand set's reset no longer
  resets the hands' depth (`order`): that is not "just that part" (today `:751` restores it).
- A sub-dial's Reset resets its face only; its hands and windows are parts of their own.
- One press, one undo step, no arming (a part reset is small and undoable). The button's tip:
  "Put this <part> back the way <template> had it" (words, §4).
- The inspector's tab-wide "Reset" (`clock-host.js:306`) becomes this per-selection Reset; with
  nothing selected there is no Reset (the list is the way to a part).
- The clock's unused pre-host `resetDesign` and its labels (`clock-logic.js:4776-4781`) are
  deleted.

### 3.4 Change 4: say it the way an owner would

The Bench page's table is the first content of the words files (§4), applied as a words-only
commit (step P1-5) so it demonstrates the split:

| Today (where) | Owner words | Grey tag |
|---|---|---|
| `Fits · 6 fps · 3,413 KB` (`measure.js:127`, `host.js:547-548`) | ✓ Fits on your Orb; a click shows the moving layers, the smoothness and the size | — |
| `R6: one more live row would pass the dial's 24` (`clock-logic.js:3844`) | Your Orb can animate {cap} moving layers. This would make {next}. | R6 |
| `Mechanical` … `(R8)` (`clock-host.js:260`) | Warn me about watches that couldn't really be built | R8 |
| `Flare · Opening · Subdial` (`watch-engine.js:198`, `stack.js:46-58`) | Logo or words · Window to the movement · Small dial | Flare · Opening · Subdial |
| `Wheel · Cutout · Index` | Turning wheel · Window onto a wheel · Reading line | Wheel · Cutout · Index |
| `Rendered display · text / moon` | Date window / Moon | Rendered display |
| `Cadence: Stop-to-go` (`watch-engine.js:156`) | How it moves: Railway stop at 12 | Stop-to-go |
| `The OS's overlay` (`clock-logic.js:4457`) | Colour of the Orb's own menus on this clock | — |
| `Clear within / Solid beyond / Key tolerance` (`:4389`, `:4415`) | Make this colour see-through · How close a match | Clear within · Solid beyond · Key tolerance |

**The fit, on a click (kit).** `TopBar`'s `fit` (`studio.js:83`) becomes a button; pressing it
opens a small panel with three readings: moving layers `rows of cap`, smoothness "about {pace}
frames a second", size (`sizeWords`, `studio.js:354`). The verdict words are the kit's: "✓ Fits on
your Orb", "Too many moving layers", "Too big for your Orb", "Fits, but slower". `measure.js`
keeps its English `short` for any caller that is not the host; the host builds the owner words
from the verdict's numbers.

**Counting truthfully.** The cap counts live rows, and a hand that casts a shadow is two (its twin,
`stack.js:434`). "24 moving parts" would be wrong for any watch with shadows (three shadowed hands
read 6 of 24), so the words say **moving layers** and the counter's tip says a shadow is a layer
of its own (owner ruling, 2026-11-22: "moving layers").

**Engine names as grey tags.** A field or a layer row whose plain name differs from the engine's
shows the engine's name beside it in grey (`ui-mut`, smaller). The tag never comes from Zion's
file: it comes from the engine's own tables (`COMP_TYPES`, `CADENCES`, `MOTION_PATHS`, the
R-rule ids) or from the code's own call (`tag: 'Clear within'`), so a words edit can reword the
plain name but cannot remove or rename the tag. A tag equal to the plain name (case-insensitive)
is not drawn.

### 3.5 Change 5: the look through tokens

- **One token set for the editors and Orb Manager** (owner ruling, 2026-11-22, Q4): Zion's tokens
  restyle the hub's own pages too, light and dark, with the same look and feel as the editor.
  **`ui@1/tokens.css`** (Zion's) is the one file that defines them. The editor page
  (`host@1/page.html`) and the hub's page (`web/index.html:7`, before `app.css`) both link
  `/runtime/ui@1/tokens.css`; the `:root` token blocks in `ui@1/ui.css:5-7` and `web/app.css:1`
  are removed, so there is one definition and nothing to drift.
- **The test that holds them equal stays, in a stronger form.** `runtime_test.go:298-322` (`TestUISheetTokensAreTheHubsOwn`) today holds
  `app.css`'s nine tokens equal to `ui.css`'s. It becomes: both pages link `tokens.css`; no other
  sheet of either page (`app.css`, `ui.css`, `studio.css`, `page.html`'s inline style) defines a
  kit token in a `:root` block; and every `var(--x)` either page reads is defined in `tokens.css`
  for both themes.
- **First values: the prototype's.** Light: paper `#f5f5f4`, paper-2 `#ebebea`, card `#ffffff`,
  ink `#2a2622`, ink-2 `#5c5a57`, ink-3 `#8a8885`, line `#e0e0df`, line-2 `#cfcfce`, accent
  (terracotta) `#a65e3f`, accent-ink `#9a330a`, good `#3d7a4f`, warn `#a8741a`, bad `#a3392a`,
  stage `#e9e8e6`, radius 3 px, Inter. Dark: paper `#141210`, paper-2 `#1a1714`, card `#1e1a15`,
  ink `#f2ede3`, ink-2 `#c4baa8`, ink-3 `#a39683`, line `#332c22`, line-2 `#453c2f`, accent
  `#cba36a`, accent-ink `#d9b47c`, good `#8cc29a`, warn `#e0b25c`, bad `#e58a78`, stage `#100e0c`.
- **The kit's token names stay** (`--bg --fg --mut --dim --card --line --well --raise --hover
  --sel --acc --warn --danger --focus --prim --sans --mono`), because `clock-host.js`, the other
  apps' modules and `studio.css` read them. `tokens.css` maps Zion's palette onto them (bg←paper,
  well←paper-2, card/raise←card, fg←ink, mut←ink-2, dim←ink-3, line←line, hover/sel←hi,
  prim←ink (the prototype's primary button is ink on paper), focus←accent, acc←good,
  warn←warn, danger←bad) and adds what the kit lacks: `--line-2 --accent --accent-ink --stage
  --good-bg --warn-bg --bad-bg --r --r-pill --shadow --display`.
- **The literals go** (greg's code, Zion's values): `studio.css`'s 22 literal colours, `studio.js`'s
  16, `host.js`'s one, `clock-host.js`'s CSS literals, `clock-logic.js`'s `on()` and `stepOpts`
  colours become tokens or classes (`.on` rather than `bg:'#1f3a5f'`); on the hub's pages,
  `web/app.css`'s 68 literal colours, and any inline colour in `app.js`/`tabs.js` and
  `index.html`, the same way (the hub's pages have been dark only; they gain the light theme). Exceptions, kept literal and
  listed in the lint's allowlist: design colours (the palettes `S.INKS`/`S.PALETTES`,
  `studio.js:545-555`; dial swatches), and the glass's black (the orb is black whatever the page).
- **Radii** become `var(--r)` (and `--r-pill` for chips and the switch), so "square corners" is
  one value.
- **The faces are shared kit assets** (owner ruling, 2026-11-22, Q6): Inter and Geist Mono (OFL
  1.1) are vendored into `fonts@1` (`runtime/vendor/fonts/`, `fonts.css`, `MANIFEST.json`) as the
  UI faces every theme editor and Orb Manager's pages can rely on, named by the tokens (`--sans`,
  `--display` = Inter, `--mono` = Geist Mono). They are the kit's, not the clock's; the hub carries
  them, the orb never does. The design typefaces (`fonts.css`'s 107 faces) are unchanged.
- **Dark mode.** The prototype is light unless you choose dark (its `setTheme`); the kit does the
  same. The switch ("Dark mode" / "Light mode") sets `data-theme` on the page root and is
  remembered per browser (`orb.ui.theme`), guarded like the palette key (`studio.js:556-558`), so
  a browser without storage shows light. The hub and its editors live on different origins (the
  editor's own origin, `editororigin.go`), so one origin's storage does not reach the other: the
  hub passes its choice to the editor it opens (`?ui=dark` in the editor's address, and a
  `theme.ui` message to an editor already framed), and the editor's switch tells the hub back the
  same way, so it is one switch.

### 3.6 Change 3: work survives a refresh (autosave as a library draft, kit)

Owner ruling, 2026-11-22: autosave as a draft entry in the library, on the hub's disk (K9/K10)
or the site's design store, never browser storage; a reload reopens that draft; it lives in
`theme@1/session.js`, so every app's editor gets it. What follows is that ruling made exact.

**What it writes.** Exactly what "Save to library" writes today: `ses.saveDraft({name, doc,
thumb})` (`host.js:517`, `session.js:399-411`, `:596`) through `POST /api/design/save`
(`designs.go:120`, `:166-168`; on the site the same route under `/studio-api`,
`session.js:65-78`), quiet (no status sentence, no rename sheet). The autosaved design is
**K10's draft**, not a new kind of entry: on a name with no theme it is the entry ("draft"); on a
theme's name it is that theme's unsent changes ("theme · unsent changes"); Send folds it into the
theme as today (`/api/library/keep`). The library, the Themes tab and Rebake all need no change
to read it.

**Which entry it writes to: only the one this window is editing.** The session gains
`api.entry` (a name, or null), set by: opening an entry (`openEntry`, `session.js:629-640`), a
Save or Save As (the name saved), an import (it lands in the library, §8.1 ruling 5), a Send (the
theme's name), and the Edit door (`?theme=`, the card theme's name). It is never set by a
template or the blank. So autosave never writes onto an entry this window did not open or make:

- **A fresh start** (template, recommended, blank) writes nothing until its first change (the
  design's key differs from the key it started with). **What it writes then is OPEN** (Owner
  question Q1b). The constraint is ruled: **autosave never accumulates entries** (greg: "absolutely
  not … Save the last state only and maybe the undo side cart. We want the actions to be saved
  not the state that can be replayed."). The free-name draft this spec first proposed (a new
  "<name> 2" entry per fresh start) is withdrawn. Whatever answers Q1b must keep, at most, the last
  state per window's work, perhaps with its undo history ("the actions"), and must never overwrite
  an entry this window did not open (a theme named "A plain clock" from last month is never
  overwritten by a new plain clock). Until Q1b rules, a fresh start's work is autosaved only once
  the owner gives it a library entry (Save to library, or Send), and the indicator reads "Not saved
  yet — Save to library to keep it".
- **A rename in the title bar** while `api.entry` is set: after the name pauses, the draft is
  saved under the new name. If the old entry was a pure draft that this window's autosave
  created, it is forgotten (`/api/library/forget?what=draft`): a rename of my own new draft is a
  move (pending Q1b: a move must not leave a second entry behind). If the old entry was a theme, or a draft that existed before this window opened it, it is
  left as it was, and the new name is a new entry (a Save As, as `saveEntry`'s rename path does
  today, `session.js:584-591`). A new name that is already another entry is not written: the
  status says so and autosave waits for a free name.
- A name the library refuses (`NAME_CHARS`, `session.js:580`) is not written; the indicator
  reads "Not saved: <the reason>", and an explicit Save opens the rename sheet as today.

**When it writes.** On the host's design (`d`) changing, by its key (`keyOf`):

- **Debounced:** 2 s after the last change. A slider drag or typing is one burst (the session's
  600 ms burst, `session.js:188`, already merges it into one undo step) and one write.
- **Bounded:** at most 15 s from the first unsaved change, even while edits continue, so a long
  drag session never sits unsaved for minutes.
- **One write in flight.** A change during a write marks the design dirty again; the next write
  starts when the current one ends. Writes are never queued in parallel and never reordered.
- **Skipped when nothing changed** since the last successful write (same key), so an open or an
  undo back to the saved state writes nothing.
- **On leaving:** `pagehide`/`visibilitychange` (hidden) starts a write at once when the design is
  dirty. A closing page may not finish it, so while the design is dirty or a write is failing the
  page asks the browser's own "Leave this page?" (`beforeunload`); with everything saved it does
  not.
- **Never** during Rebake all (`?rebake=1`), a shared link's bake-and-download
  (`?shared=…&download=1`, which saves nothing by design, `session.js:22-23`), the migration
  runner, or a page with no library (`api.hubOrb()` false, `session.js:393`; off the hub it says
  the library needs the hub, as today).
- **Art.** The draft carries its art as "Save to library" does: inline on the hub (a disk has no
  quota, K9), by hash on the site (`assets`, `session.js:401-403`), so a picture uploads to the
  site once, not every 2 s. On the hub an art-heavy design is rewritten whole on every save; the
  step measures it (the shelf's Brass and Steam, a whole-dial picture) and reports the time a
  write takes, and the debounce grows to 5 s for a document over 2 MB.

**What the owner sees.** The top bar (`TopBar`, `studio.js:70-85`) gains a `saved` slot beside the
name: "Saving…", "Saved just now" (then "Saved 2 min ago"), "Not saved yet" (a fresh start before
its first change), and in the warning colour "Not saved: the hub can't be reached — keep this page
open" or "Not saved: <reason>". Pressing it on a failure retries at once.

**What a reload opens.** Once `api.entry` is set, the host writes it into the address with
`history.replaceState` (`?entry=<name>`, the K10 boot door, `session.js:214`; on the site with
`designIds`, the entry's id as it already opens a design). A reload then boots straight into that
entry, and K10 opens an entry at its newest state, the draft. The address is not storage: it is
the page saying which library entry it shows, and it survives a reload because the browser keeps
the URL. Undo history does not survive a reload (it never did); the status says "Reopened
“Sectional” as you left it". Without an entry in the address (a closed tab, a new window) the
start screen's library lists the most recently autosaved entry first, with "Carry on".

**The store unreachable.** A failed write (network, hub restarting, site 5xx) keeps the design in
the page, shows the failure in the indicator, and retries after 5 s, 15 s, then every 60 s, and on
every further change; the first success says "Saved again". Nothing is written to the browser as
a fallback (K9). A refusal that will not change on retry (403 scope, 413 too large, a refused
name) stops retrying and says why.

**Two windows on one entry.** Today the last writer wins silently. The hub's `/api/design/save`
gains an optional `rev` (the draft's `at`, which `/api/library/entries` already answers in each
entry's `draft`, `designs.go:93-100`, `libentries.go:46-51`; a save answers its new `at`): a save whose `rev` is older than the draft on disk is refused 409. Autosave
sends the `rev` it last read or wrote; on a 409 it stops and asks: "“Sectional” was changed in
another window. Open that version / Keep mine as a copy (“Sectional 2”)". An explicit Save keeps
today's overwrite. The site needs the same check (owner ruling Q1a: asked of orb-os-net now).

**The site.** The site keeps every version of a design (pruned to the last 10 plus pins,
`docs/specs/h3-design.md:308`). An autosave every few seconds as a version would flush named and
older versions out of that window in a minute of editing, so on the site autosave writes the
design's **working draft in place**: the session passes `&autosave=1` and the site updates the
current version rather than adding one; an explicit Save, a Send and a named version (item 19)
add versions as today. That is orb-os-net work, outside this repository: this spec fixes the
contract, and until the site answers `autosave=1` the session autosaves only on the hub (`kind
hub`) and the site shows "Save to keep your work" (owner ruling Q1a: both asked of orb-os-net now, one small slice, so the site gets autosave in the same release as the hub).

**Named versions (item 19, `clock-yes-items-design.md`).** Autosave writes only the working
draft; it never writes, renames or deletes a named version, and a named version is never a
target of autosave. "Save this version" snapshots the draft as it stands (autosave first flushes
a dirty design so the version is what is on screen). Opening a named version makes it the working
draft (one undo step; the draft it replaces is autosaved first as it was, so nothing is lost);
from then on autosave writes the draft, never the version.

**Hub and site, side by side.**

| | Hub (`kind hub`) | Site (`kind web`) |
|---|---|---|
| store | `<library root>/designs/<app>/` (K9), one file per name | the site's design store |
| route | `POST /api/design/save?app=&name=&rev=&autosave=1` (the flag tells an autosave from an explicit Save, which makes a version once item 19 lands; until then the hub ignores it) | `POST /studio-api/design/save?…&id=&autosave=1` |
| art | inline | by hash, uploaded once |
| reload | `?entry=<name>` | the design's id |
| conflict | `rev` refused 409 (this spec) | the site's own check (asked of orb-os-net, Q1a) |
| versions | none today; with item 19, 10 per entry in total, pins included, made by explicit saves and sends, never by autosave | autosave updates the current version in place |

## 4. The files Zion owns, and the plumbing

### 4.1 Data files: their form is OPEN (Owner question Q5)

greg wants to understand the data files before ruling their form. What is fixed whatever the form:
each of Zion's files holds data only (no code), one file per kind, app and locale; the hub, the site
and the migration runner must load it before the editor's first draw; the lint (§4.5) refuses
anything that is not that data; and the steps below are written so only P1-1's loader depends on
the form. The two forms, side by side:

| | (a) a strict `.js` data file | (b) a `.json` file |
|---|---|---|
| what it looks like | `(window.OrbData = window.OrbData \|\| {})["words:clock@en"] = { …JSON… };` and nothing else but `//` comment lines | the JSON object alone |
| how it loads | listed in `editor.json`'s `module` before `clock-logic.js`; `editor.go:744` already loads a plain `.js` module, so the hub, the site and the runner need no change | the host fetches it before mounting (async boot); `editor.go:744-748` would need to accept a data member, and the site's and the runner's serving of a non-module member is not verified from this repository |
| can it run code? | a browser would run it, so the lint refusing any other shape (the part between `= ` and the final `;` must be one `JSON.parse`-able object) is what makes it data, and the lint gates every release | no: a fetch never runs it |
| editing it | JSON inside one fixed line of wrapper | plain JSON |

The kit's own files are fixed `<script>` (a) or fetched (b) from `page.html`, and
`runtime_test.go:33`'s file list gains them and `ui@1/tokens.css`. Below, file names are written
as `.js` for (a); under (b) each is the same name with `.json`.

### 4.2 The words files: keys now, one file per language, English the default

Owner ruling (2026-11-22, Q7): **every user-facing string** of the editors moves into the words
files now, including the engine's and the baker's refusals and `theme@1/session.js`'s messages,
structured for internationalisation: keys, one locale file per language, English the default, no
translation now.

- **Files:** `apps/clock/editor/clock-words.en.js` (`words:clock@en`) and
  `tools/orb-manager/web/runtime/studio@1/words.en.js` (`words:kit@en`, the kit's own: `host@1`,
  `studio@1`, `theme@1`, `baker@1`'s refusals). A later `clock-words.de.js` is a translation: the
  lookup takes a locale (`OrbStudio.words(app, locale)`, default `en`) and falls back key by key to
  `en`, counting each fallback so a translation's gaps are visible. Which locale a page uses (the
  browser's, a setting) is not decided now: every page is `en`.
- **Entries:**

```
{ "comp.flare":   { "text": "Logo or words", "hint": "Printed or applied text, a logo or a mark" },
  "fit.r6":       { "text": "Your Orb can animate {cap} moving layers. This would make {next}." },
  "lib.saved":    { "text": { "one": "{n} saved design", "other": "{n} saved designs" } },
  "lib.empty":    { "text": "Nothing saved yet. …", "web": "Nothing saved yet. …" },
  "bake.art-lost":{ "text": "The picture “{name}” has not loaded, so this design cannot be baked yet." } }
```

- **Keys** are `[a-z0-9]+(\.[a-z0-9-]+)+`, greg's (code names them); **values** are Zion's.
  `hint` becomes the tooltip; `web` is the site's variant (`hostText`, `studio.js:34`).
- **Whole sentences, never fragments.** A sentence assembled in code (`'Reset ' + name`,
  `'Press Reset again to put “' + d.name + '” back to ' + baseName`, `host.js:536`) becomes one
  entry with placeholders, because word order differs between languages. Plurals are entries
  with `one`/`other` (and whatever forms a language needs), chosen with `Intl.PluralRules` for the
  locale; numbers, sizes and times are formatted with `Intl` for the locale (`sizeWords` today
  writes `toLocaleString('en-US')`, `studio.js:355`).
- **Placeholders** `{name}` are filled from the call's values; a placeholder the call did not
  pass is a failure in the walk (§4.5) and renders as nothing at runtime, never as `{name}`.
- **Families:** a key built from an engine table (`comp.<type>` for each `COMP_TYPES` key,
  `cadence.<k>` for `CADENCES`, `path.<k>` for `MOTION_PATHS`, `layer.<kind>` for `stack.js`'s
  kinds, `style.<k>` for `HAND_STYLES`) is declared by the code with the table it walks
  (`W.family('comp', E.COMP_TYPES)`), so the suite knows every member it must find, and a new
  engine type with no words fails the suite.
- **Refusals become codes.** Today the baker refuses with English in `throw new Error(…)` (300
  sites in `baker@1/orbtheme-baker.js`), the session with English in `say(…)` and `Error`s (73
  `say(` calls and 9 throws in `theme@1/session.js`), and the clock with English status lines.
  Each refusal becomes `{code, vars}` (an `Error` whose `code` is a words key and `vars` its
  values; its `message` stays the English text, so a caller that only prints `message` still
  reads), and the page renders it through the words. The suites match **codes**, not text, so a
  rewording or a translation never breaks a suite. The Python mirrors (`theme_schema.py`) keep
  their own messages: they are not user-facing in an editor.
- **Design content stays out:** a template's own design (its flare texts, the `LUNA` on a dial), a
  new flare's default words, and anything else the bake prints are the design's, not the UI's.
  Template names and notes are Zion's and live in the template table (§4.4).

**The lookup (kit, `studio.js`).** `OrbStudio.words(app)` returns `W`:

- `W(key, vars)` → the text; `W.hint(key)`; `W.label(key, {tag})` → a label object
  `{key, text, hint, tag}`;
- a **missing key** answers the key in angle quotes (`‹comp.flare›`), never throws and never
  falls back to a hidden English copy, and is counted (`W.missing()`), so the walk fails on it;
- the kit's own sentences look up `words:kit@<locale>`; an app's `words:<slug>@<locale>` may
  override a kit key for that app (the clock's start-screen wording), and nothing else;
- `W.error(e)` renders a refusal `{code, vars}` (§4.2), and an error without a code (a browser's
  own, a network failure) as its message inside the kit's "Something went wrong: {why}".

**fieldKit takes label objects.** Every builder (`Rg`, `Sl`, `Co`, …; `studio.js:1039-1140`)
accepts a string (today's apps, unchanged) or a label object; `mk` then sets `field.key`,
`field.label = text`, `field.tip = hint` and `field.tag`. `FieldRow` (`:1144`) draws the tag;
`layerRows` (`:1238`) gains `etag` beside its `tag` (which stays "above the hands").

**Logic stops reading words.** The inherit rules match an option's value (`v`) or key, never its
label: `fieldKit({inherit: [{v: ['same', 'match'], src: …}]})`, with the label regex kept only for
a caller that passes no `v` (flights and weather today). The clock's swatch mapper (`:3998`)
reads the option's `k`. A suite rewords every option to nonsense and checks the links and
swatches still behave.

### 4.3 The depth table

`apps/clock/editor/clock-depth.js` (`depth:clock`; not per locale):

```
{ "hand":    { "look": ["hand.style", "hand.colour", "hand.length"],
               "fine": ["hand.width", "hand.lume", "hand.shadow", "hand.place"] },
  "subdial": { "look": ["subdial.shows", "subdial.colour", "subdial.size"], "fine": ["…"] } }
```

- Keyed by the inspector's pane (`hand`, `subdial`, `flare`, `wheel`, `dial`, `movement`,
  `case`, `light`, `sound`, `handset`, …: the panes the clock already builds), each listing field
  keys for `look` and `fine`. **Everything not listed is Watchmaker**, so no field is ever lost:
  Watchmaker is "everything else, unchanged".
- The kit's `Fields` (`studio.js:1208`), given `depth` (the pane's entry) and the fold state,
  draws **Look** open, **Fine-tune** folded (closed until opened), **Watchmaker** as a closed
  drawer. A field's place among the rows is the code's order within its depth.
- The fold state is the editor's view state (outside history, not stored), the same as `more`
  is today (`clock-logic.js:3807-3809`).
- An app that passes no `depth` draws as today.

### 4.4 The template table

`apps/clock/editor/clock-templates.en.js` (`templates:clock@en`; names and notes are words, so
they are per locale):

```
{ "recommend": "plain",
  "names": { "plain":   { "name": "A plain clock", "note": "A dial, the twelve hours and three hands. The quickest way to a clock that's yours.", "untitled": "Untitled clock" },
             "station": { "name": "Station",       "note": "Railway clock · stops at 12" } } }
```

- It names the recommended template and gives every template its name and note. **The gallery's
  order is random** (owner, 2026-11-22, §3.2), so the table orders nothing, and it hides nothing:
  the gallery shows every current preset but the recommended one. It cannot add a design (a key
  must be a `PRESETS` key).
- A preset with no entry shows the engine's own `name` and `blurb` (`watch-engine.js:988-…`) and
  the walk fails, so a new preset gets its words in the same change.
- A design's base is read through `E.template`, never the table: `check` (`clock-host.js:337`)
  and `baseOf` (`host.js:120`).
- `clock-host.js`'s `templates` getter (`:339-344`) takes names and notes from the table;
  `recommend` feeds the host's `recommend` (§3.2).
- A template's name is also the default theme name of a design started from it (`host.js:114-117`
  builds `d.name` from the template), except where the entry gives an `untitled` name (the plain
  clock's "Untitled clock", as the prototype names it). A renamed template names new designs
  differently; the same design still bakes the same bytes (§8).

### 4.5 The proofs: a words, depth, token or template edit cannot break a bake

Three layers, each a command in `make check-editor`:

1. **The lint** (`tools/orb-manager/web/runtime/_selftest/data-lint.js`, node, run on every
   data file in the tree): the strict shape (§4.1); valid JSON; key syntax; every value a
   non-empty string under its limit (a label 48 characters, a hint 400, a sentence 300);
   placeholders `{[a-z]+}` only; no `<`, `>` or `&` entity in any value (words are drawn as React
   text, `studio.js` has no `dangerouslySetInnerHTML`, and the suite also renders a hostile
   `<img onerror>` string and finds it as text); depth tags only `look`/`fine`; no key in two
   depths; a `look` of at most 5; template keys that exist in `PRESETS`, no duplicates, a
   `recommend` that is a `PRESETS` key; a locale file for every kind that has words (`en` at least),
   no key in a translation that `en` lacks; for `ui@1/tokens.css`: only a `:root` and a `:root[data-theme=dark]` block (the
   theme is the switch's, light by default), only custom properties, every kit token present in
   both themes, every colour token parsing as a colour, no `url(`, `@import` or `expression`,
   and text against background contrast at least 4.5:1 (fg/bg, mut/bg, fg/card, the primary
   button's text on `--prim`).
2. **The walk** (`apps/clock/editor/_selftest/headless-words.test.js`, node): drives the clock
   through every step, tab, part kind, selection and fold (the walker `headless-flow` already
   has) and checks: no `‹missing›` key drawn, no `{placeholder}` left, every family member
   found, every depth-table key is a field that exists in its pane, every field has a key (owner
   ruling Q8, needed for translation), every refusal the walk provokes carries a code, and every engine-named entity shows its engine tag. It then **rewords
   everything** (every value replaced by a different lint-valid string) and checks the same walk
   still passes and every inherit link and swatch still behaves.
3. **The bake** (`bake-parity.js --scramble`, Chromium): packs the editor as today
   (`bake-parity.js:235-238`), bakes every case, then replaces the region's words, depth,
   template and token files with hostile but lint-valid ones (every string a long right-to-left
   and emoji mix, a second locale file with every key, every field in Look, then every field in
   Watchmaker, another recommended template, the dark tokens in the light block), bakes every case again, and asserts **the
   geometry and art regions byte for byte** (the comparison `bake-parity.js` already makes between
   its two runs, commit `bcdc6d77`) and the design region's JSON equal once its `made` timestamp
   (`session.js:757`) is removed.

The road to the orb stays one: a data file that fails the lint fails `make check-editor`, and
orb-studio.net loads editors only from gorb-os releases (Bench page, "One road to the Orb").

## 5. Phase 2

### 5.1 Change 6: three depths for every part

- **Look** holds three to five controls per pane, shown as pictures where the control has
  options with pictures: a select whose options carry a `draw` (a thumbnail canvas) draws as
  tiles, as the hand styles, cases and glasses already do (`clock-host.js:292-297` `tiles`,
  `:320-323`). The kit gains that presentation in `FieldRow` (`isSelect` with `pics`).
- **Fine-tune** stays closed until opened; **Watchmaker** holds everything else, unchanged.
- **Nothing is deleted**: the walk (§4.5) proves every field the clock drew before Phase 2 is
  reachable after it, by key, with one more press at most (the drawer).
- The first table is Zion's to fill; the spec's starting point is the prototype's grouping (hand:
  style, colour, length in Look; width, lume, shadow, place in Fine-tune; the scale's look in
  its own Look row; dial: colour, surface, the hour print; flare: words, typeface, colour; light:
  the mood; sound: tick and chime).

### 5.2 Change 7: the list does the navigating

- **The layer list and Add a part reach everything.** Selecting a row opens that part's pane;
  the step tabs and the sub-tabs (`clock-logic.js:3759-3768` `STEPS`, `SUBLABEL`) become optional
  shortcuts.
- **Host contract (kit):** `nav: 'list'` makes the top bar's steps (`host.js:658`) a compact
  "Go to" menu beside Start over…, keeps Render reachable from the fit panel and the primary
  Send, and stops the step from deciding the right pane (the app's selection does). Without
  `nav`, today's step tabs.
- **For the whole watch (clock):** under the layer list, in `Layers`' footer slot
  (`studio.js:1297`, the children; today the Mechanical switch), a short section with Hand set,
  Timing, Light & shadows, Case & glass and Sound. Each opens its tab's pane (`resetTab`'s
  categories). The list then shows only things on the dial (it already does: `stack.js` builds no
  row for the hand set or the light, `:103-191`).
- **Add a part** keeps the catalogue (`clock-logic.js:3843`) and gains the Watchmaker group (the
  parts the prototype tucks away: turning wheels, cut-outs, reading lines, openings), listed
  after the everyday ones, nothing removed.
- **Moving parts counter** at the top of the list reads "{rows} of {cap} moving" (words) with the
  shadow note in its tip.

## 6. Hostile and edge cases (each has a check in the step that builds it)

| Case | Runtime | Suite |
|---|---|---|
| A **missing string key** (code asks `comp.flare`, file lacks it) | draws `‹comp.flare›`, never throws, counted | the walk fails naming the key |
| A key in the file **no code uses** | ignored | the walk lists it (warning, not failure: Zion may write ahead) |
| A **placeholder** the call does not fill, or a typo `{cpa}` | the placeholder renders as nothing | the walk fails |
| A value with **HTML** (`<b>`, `&amp;`, `<img onerror>`) | drawn as text | the lint refuses it; the render test finds it as text |
| An **empty or very long** value | drawn | the lint refuses empty and over-limit |
| A words file that is **not data** (a function call, a second statement) | the browser would run it | the lint refuses it; `make check-editor` fails |
| Two words files claiming the **same app** | the later one wins | the lint fails (one file per `kind:app`) |
| An **unknown depth tag** (`"advanced"`) | its keys draw in Watchmaker | the lint fails |
| A depth key that **names no field**, or one key in two depths | ignored / the shallower wins | the walk fails / the lint fails |
| A **Look of six** | drawn | the lint fails (at most 5) |
| A **field with no key** (a new engine field with a plain string label) | drawn in Watchmaker | the walk fails (owner ruling Q8) |
| A **token with an invalid colour** (`--accent: #12345z`) | the browser drops the declaration; the kit token from `ui@1` shows | the lint fails naming the token |
| A **missing token** in the dark block | the light value shows in dark | the lint fails |
| A token pair **below 4.5:1** contrast | drawn | the lint fails naming the pair |
| A tokens file with a **selector** (`.st-lr{display:none}`) or `url(` | could hide a control / fetch | the lint fails |
| A **template table naming a missing template** (in `names` or as `recommend`) | the entry is ignored; a missing `recommend` falls back to today's four choices | the lint fails naming the key |
| A **preset with no entry** in the table | the engine's own name and blurb | the walk fails naming the preset |
| The gallery's **shuffle** | every preset but the recommended once, in a new order each open | `headless-host` with a seeded random: all present, none twice, order changes |
| A **translation** missing keys, or with a key `en` lacks | the `en` text per missing key, counted / ignored | the lint lists the gaps / fails |
| A **sentence built from fragments** in code | reads wrong in another language | review; the walk's reword pass shows a fragment as two separate words entries |
| A **refusal without a code** | its English message inside "Something went wrong: …" | the walk fails naming the refusal |
| **Reset** of a part whose id the template uses for **another type** | the type's defaults | `headless-reset` case |
| **Reset** after starting from the **empty case** | the defaults the part was added with | `headless-reset` case |
| **Start over… then Keep what I have** after previewing tiles | the design as it was, no history step | `headless-host` case |
| **Start over… then a library entry** with unsaved changes | asks first | `headless-host` case |
| Rewording **"Same as dial"** | the link still follows the dial | the walk's reword pass |
| **Dark mode** with no browser storage | light, the default; the hub's choice still reaches the editor by its address | `headless-studio` case with a throwing `localStorage` |
| Autosave: a **fresh template start, never edited** | nothing written | `headless-session` case |
| Autosave: a **fresh start** with changes and no library entry | nothing written until it has an entry (Q1b open); never a new entry of autosave's own; a theme of the same name untouched | `headless-session` case against `fake-hub.js` counts entries before and after |
| Autosave: **rename** of a draft this window made / of a theme | a move / a new entry, the theme left | `headless-session` cases |
| Autosave: **rename onto another entry's name** | not written, said | `headless-session` case |
| Autosave: a **refused name** (`NAME_CHARS`) | not written, "Not saved: …", no sheet | `headless-session` case |
| Autosave: **hub down** mid-edit, then back | retries 5 s / 15 s / 60 s, "Saved again", nothing in `localStorage` or `sessionStorage` | `headless-session` with a failing then healthy fake hub, storage spies asserting no write |
| Autosave: a **413 / 403** refusal | stops retrying, says why | `headless-session` case |
| Autosave: **two windows** on one entry | the second writer is refused 409 and asked | Go `TestDesignSaveRefusesAnOlderRev`; `headless-session` case |
| Autosave: **typing a name, slider drags** | one write per pause, at most one per 15 s | `headless-session` with a fake clock counts writes |
| Autosave during **Rebake all**, a **shared link**, the **runner**, **off the hub** | nothing written | `headless-session` cases; `make check-runner` |
| A **reload** after an autosave | the draft reopens, at its newest state | `headless-session` boot with `?entry=`; `rename-live.js`-style live check |
| **Undo to the saved state** | no write | `headless-session` case |
| Site **stale-editor refusal** (`updated`) during an autosave | autosave stops; no reload behind the owner's back; an explicit Save does the hand-off as today (`session.js:597-603`) | `headless-session` case |
| A **named version opened** while the draft is dirty | the draft is written first, then the version becomes the draft | `clock-yes-items-design.md` Y2 suite |

## 7. Steps

Each step is under ~1,500 changed lines and lands green on its own. Every step's gate includes
`make check-editor` (the clock's node suites twice, `bake-parity.js`, the runtime suites,
`headless-studio`), and, where the step changes a shipped file, `python3
tools/make_factory_apps.py` (the shelf repack) then `make check-apps` (with
`tools/check_app_versions.py`'s rule: a changed `.orbapp` moves its `apps/<slug>/version.txt`
above the last release tag). Steps touching `page.html`, `runtime_test.go`'s list or the vendored
fonts also run `make check-hub` and `make check-web` (the site's smoke over the release's
editors).

**What waits on an open question.** P1-1's loader waits on Q5 (the data files' form); every
later step reads words through the lookup and does not care. P1-8b's fresh-start rule waits on
Q1b; the rest of P1-8b does not. Q10 (the name on Start over…) is one line of P1-7.

**P1-1 Words plumbing (kit).** `OrbStudio.words(app, locale)` with the `en` fallback and plural
forms, the data form Q5 rules, label objects in `fieldKit`, the grey tag in `FieldRow` and
`layerRows`, inherit by value, `W.error` for coded refusals, `data-lint.js`, an empty
`studio@1/words.en.js` loaded by `page.html`, `runtime_test.go`'s list.
- `cd tools/orb-manager/web/runtime/_selftest && node headless-words.test.js` (new: lookup,
  missing key, placeholders, plurals for `en` and for a test locale with three forms, the
  key-by-key fallback and its count, kit/app override, label objects, tags drawn and not drawn,
  inherit by value with reworded labels, a coded refusal rendered, a hostile string drawn as text)
- `node tools/orb-manager/web/runtime/_selftest/data-lint.js` (passes on the tree; and on each
  hostile fixture in `_selftest/data-lint-fixtures/` it fails with the named reason)
- `cd tools/orb-manager/web/runtime/_selftest && node headless-studio.test.js` (unchanged
  checks green: string labels still work)
- `make check-hub`, `make check-editor`

**P1-2 The kit's own words.** Every sentence of `host.js`, `studio.js` (`StartFlow`,
`libraryRows`, modals, `RenderPanel`, the pickers' messages) and `theme@1/session.js` (its 73
`say` lines and 9 throws, as codes) moved into `words:kit@en` **unchanged** (English as it is),
fragments joined into whole sentences; the fit becomes the click-through panel (code), still in
today's words.
- `node headless-words.test.js` gains a snapshot: every text the kit drew before the step (a
  list captured from `8ce86ca9` and committed as `_selftest/kit-text-before.json`) is drawn
  identically after it
- `cd tools/orb-manager/web/runtime/_selftest && node headless-host.test.js`,
  `node headless-session.test.js` (its message checks now by code), `node headless-studio.test.js`,
  `make check-editor`, `make check-web`

**P1-2b The baker's refusals as codes.** `baker@1/orbtheme-baker.js`'s 300 `throw new Error(…)`
become coded refusals (`code`, `vars`, the English `message` kept) with their entries in
`words:kit@en`; the runtime and clock suites that match a refusal's text match its code.
- `cd tools/orb-manager/web/runtime/_selftest && node headless-test.js` (all runtime suites,
  refusals by code; a check that every `throw` in the baker carries a code that `words:kit@en`
  has)
- `python3 tools/verify_js_bake.py --rows` (the baker's rows unchanged against the shipped reader)
- `cd apps/clock/editor/_selftest && PY=python3 node bake-parity.js` (the refusal case, "a design
  whose dial picture cannot decode", refuses by code), `make check-editor`, `make check-web`

**P1-3 The clock's words, part 1, and the suites by key.** `clock-words.en.js` for the Dial, Parts
and hand panes, the catalogue, `stack.js`'s labels and the families (`comp`, `cadence`, `path`,
`layer`); the suites' `label === '…'` lookups become key lookups; `bake-parity.js --scramble`.
Text unchanged (snapshot as P1-2).
- `cd apps/clock/editor/_selftest && node headless-test.js` (all suites, now by key)
- `cd apps/clock/editor/_selftest && node headless-words.test.js` (the walk, the reword pass)
- `cd apps/clock/editor/_selftest && PY=python3 node bake-parity.js --scramble` (every case's
  geometry and art regions byte-identical, design JSON equal without `made`)
- `make check-editor`, `make_factory_apps.py`, `make check-apps`

**P1-4 The clock's words, part 2.** Movement, Finish (light, case, sound), Render, the Mechanical
switch, the R-messages, the clock's status lines and the clock engine's own user-facing sentences
(`watch-engine.js`, `stack.js`'s move refusals R1–R7, `sound-engine.js`), as codes where they are
refusals; the walk's "every field has a key" and "every refusal has a code" turn on.
- `node headless-test.js`, `node headless-words.test.js`, `node bake-parity.js --scramble`,
  `make check-editor`, `make check-apps`

**P1-5 Owner words (Zion's first change: data only).** §3.4's table applied to
`clock-words.en.js` and `studio@1/words.en.js`.
- `git diff --stat 8ce86ca9.. -- . ':!apps/clock/editor/clock-words.en.js' ':!tools/orb-manager/web/runtime/studio@1/words.en.js' ':!apps/clock/clock.orbapp' ':!apps/clock/version.txt' ':!tools/orb-manager/apps'`
  over this step's own commit range is empty (the step changes only words and the repack)
- `node headless-words.test.js` (the R6 sentence draws "{cap} … {next}" filled; the engine
  tags R6, R8, Flare, Opening, Subdial, Wheel, Cutout, Index, Rendered display, Stop-to-go,
  Clear within, Solid beyond, Key tolerance each drawn)
- `node bake-parity.js --scramble`, `make check-editor`, `make check-apps`

**P1-6 Start with a clock that tells the time.** `PRESETS.plain` and its sound mapping,
`clock-templates.en.js`, the templates getter, `start: 'plain'`, the host's `recommend` and the
prototype's start sheet (§3.2: the three cards, the shuffled gallery of every other preset, the
experts line with Keep what I have), the blank note fixed in every app.
- `cd apps/clock/editor/_selftest && node headless-test.js host` (the sheet's order and words as
  the prototype's; a press on A plain clock starts editing "Untitled clock" with three hands, the
  hour print and a fit verdict; the gallery holds every preset but plain once each, shuffled by a
  seeded random; the empty case in the experts line)
- `node headless-test.js sound` (eighteen presets mapped)
- `cd tools/orb-manager/web/runtime/_selftest && node headless-host.test.js` (an app with no
  `recommend` draws today's four choices in ruling 4's order)
- `node bake-parity.js --design <plain>` passes its parity tolerances; `make check-editor`,
  `make check-apps`, `make check-web`

**P1-7 Start over… and one reset per part.** The top bar, `before` and Keep what I have, a
template from Start over as one undo step, the unsaved-changes question, `compDefault`,
`resetPart`, the inspector's Reset, the dead `resetDesign` deleted.
- `cd apps/clock/editor/_selftest && node headless-reset.test.js` (new: every part kind reset
  from Skeleton, Station and the empty case; a reused id of another type; a sub-dial resets its
  face only; the hand set leaves `order`; one undo step each)
- `cd tools/orb-manager/web/runtime/_selftest && node headless-host.test.js` (Start over, Keep
  what I have, Undo after a template, the question before a library open with unsaved changes,
  none without)
- `make check-editor`, `make check-apps`

**P1-8a The hub's `rev` on a draft save.** `handleDesignSave` (`designs.go:166`) takes an
optional `rev` and refuses an older one 409 with the newer `at`; the answer carries the saved
`at`; `fake-hub.js` keeps the same rule; the kit plan's K9 note (already amended by this spec's
commit) is the reference.
- `cd tools/orb-manager && go test -run 'TestDesignSave|TestDraftsAreFilesOnTheHubOnePerName|TestLibraryIsOneEntryPerName' ./...`
  (new `TestDesignSaveRefusesAnOlderRev`: no `rev` overwrites as today; an equal `rev` saves; an
  older one is refused and the file is untouched)
- `make check-hub`

**P1-8b Autosave as a library draft (kit).** `api.entry`, the debounce (2 s) and bound (15 s;
5 s for a document over 2 MB, measured on the hub first: owner ruling Q1c), the fresh-start rule
as Q1b rules it (never an entry of autosave's own), one write in flight, the leave flush and the leave question, the retry ladder, the 409
question, the `saved` slot in `TopBar`, the address naming the entry, the start screen's "Carry
on", every never-case; the site path behind its `autosave=1` contract (off until the site
answers it).
- `cd tools/orb-manager/web/runtime/_selftest && node headless-session.test.js` (every autosave
  row of §6 against `fake-hub.js` with a fake clock; storage spies prove no `localStorage` or
  `sessionStorage` write in any of them; the library's entry count never grows from autosave alone;
  mutants: no debounce, no bound, a write onto a theme on a fresh start, a new entry made by
  autosave, a retry that writes to storage, autosave during Rebake all — each caught)
- `cd tools/orb-manager/web/runtime/_selftest && node headless-host.test.js` (the indicator's
  states; the address carries `?entry=` after the first write; a reload with it reopens the draft)
- `cd apps/clock/editor/_selftest && node headless-test.js` (the clock's suites unchanged: the
  clock's document is the same `toDoc`)
- `make check-editor`, `make check-runner` (the runner never autosaves), `make check-web`, and the
  live gate `make check-rename-live` extended with: edit a seeded design, wait, reload, find the
  edit (a real hub, a real Chromium)

**P1-9 The look through tokens: the editors.** `ui@1/tokens.css` with the prototype's values
(light and dark), `ui.css`'s `:root` block gone, the editor-side literals moved, radius tokens,
Inter and Geist Mono vendored into `fonts@1` as shared assets, the dark-mode switch (light by
default), the token lint.
- `node data-lint.js` (tokens: both themes complete, colours parse, contrast ≥ 4.5:1)
- a literal-colour lint in `headless-studio.test.js`: no hex or `rgb(` in `studio.css`,
  `studio.js`, `host.js`, `clock-host.js` or `clock-logic.js` outside the allowlist
- `make check-hub` (the vendored-runtime manifest; `runtime_test.go`'s token test in its new
  form, §3.5, holding the hub page still on its own copy until P1-10)
- `node bake-parity.js --scramble` (tokens swapped), `make check-editor`, `make check-web`
- a headless screenshot of the editor at 1280×720 in light and in dark from `editors-smoke.js`
  (the step adds the two shots to its output) for the owner to look at

**P1-10 Orb Manager wears the same tokens.** `web/index.html` links `ui@1/tokens.css`,
`web/app.css`'s `:root` block goes and its 68 literal colours (and any inline colour in `app.js`,
`tabs.js` and `index.html`) become tokens, the hub's pages gain the light theme and the same
switch, the choice handed to and from the editors (`?ui=`, `theme.ui`), and `runtime_test.go`'s
token test in its final form: one definition, both pages linking it.
- `cd tools/orb-manager && go test ./...` (all of it; in particular `runtime_test.go`'s `TestUISheetTokensAreTheHubsOwn` in its new form,
  `ui_test.go`, `jscheck_test.go`: the token test, the classes every dialog uses still matched,
  `app.css` with no literal colour outside the allowlist)
- `make check-hub`, `make check-web`, `make check-editor-origin` (the editor opened from the hub
  in dark shows dark, and its switch turns the hub light)
- headless screenshots of the Orbs, Themes and Apps tabs in light and dark for the owner to look at

**P2-1 Depth plumbing.** `Fields` with Look, Fine-tune and Watchmaker; `clock-depth.js` with
every field in Watchmaker except the prototype's Look per pane; the depth lint and the walk's
depth checks.
- `cd apps/clock/editor/_selftest && node headless-words.test.js` (every field reachable; the
  key set before and after equal per pane)
- `cd tools/orb-manager/web/runtime/_selftest && node headless-studio.test.js` (an app with no
  depth draws as before; a table puts rows in their groups; the drawer's fold)
- `node bake-parity.js --scramble` (all Look, then all Watchmaker), `make check-editor`,
  `make check-apps`

**P2-2 Look as pictures.** The tile presentation for selects with pictures; the clock's options
with thumbnails for the Look controls that have them; Zion's first fill of the table.
- `node headless-test.js ui` and `node headless-words.test.js`, `make check-editor`, `make check-apps`

**P2-3 The list navigates.** `nav: 'list'`, the Go to menu, For the whole watch, the selection
driving the right pane, the Watchmaker group in Add a part, the moving counter.
- `cd apps/clock/editor/_selftest && node headless-test.js stack-ui` and `flow` (every pane
  reachable from the list or For the whole watch alone, no step tab pressed)
- `cd tools/orb-manager/web/runtime/_selftest && node headless-host.test.js` (an app without
  `nav` keeps its tabs)
- `make check-editor`, `make check-apps`, `make check-web`

**Bench (owner, on Gold, no orb measurement needed: nothing reaches the orb).** Open the clock
editor from the Themes tab: the start offers A plain clock first; one press gives a clock telling
the time; Start over… then Keep what I have leaves it as it was; Reset on the minute hand of
Skeleton puts back Skeleton's minute hand only; the fit reads "✓ Fits on your Orb" and its panel
shows three readings; open a library design, change its dial colour, see "Saved just now", reload
the window and find the colour still changed, with no new entry in the library; switch Dark mode
in the hub and find the editor dark too; a Send of the plain clock reaches the orb and shows the
time.

## 8. What this spec costs the orb

Nothing. No engine drawing, no design field, no row, no plane, no firmware. The autosaved
draft lives on the hub's disk or the site's store, never on an orb; it reaches an orb only when
the owner sends it, as today. The only engine
change is the `plain` preset, which is a design like the other 23. `editor.json` keeps `schema:
3`, `make check-migrations` is unaffected, and §4.5's bake comparison holds every existing case's
geometry and art bytes fixed through every step.

## 9. Named omissions

- **The site's half of autosave** (`autosave=1` in place, its conflict check): orb-os-net work,
  contract only here (owner ruling Q1a: asked of orb-os-net now).
- **Undo history across a reload:** not kept today; whether autosave keeps "the actions" (the
  undo side cart) is part of open Q1b.
- **Named versions** and the rest of the yes items: `clock-yes-items-design.md`.
- **Other apps' words, depth and recommend:** the kit carries them; flights, weather, radar and
  pomodoro get their passes later, one app at a time.
- **Translations:** the words files are structured for them (keys, one file per locale, `en` the
  default) but none is made, and no page picks a locale other than `en` yet.
- **Orb Manager's own pages' words** (`web/app.js`, `tabs.js`, `index.html`): restyled by P1-10,
  but their strings are not moved into words files by this spec (Owner question Q11).

## 10. Owner rulings (greg, 2026-11-22)

- **Change 3, autosave:** autosave as a draft entry in the library, on the hub's disk (K9/K10) or
  the site's design store, never browser storage; a reload reopens that draft; in the shared kit
  (`theme@1/session.js`) so every app's editor gets it (§3.6; the kit plan's K9 carries the dated
  note).
- **Q1a, the site's half:** as recommended: ask orb-os-net now for `autosave=1` (the working
  version updated in place) and a conflict check like the hub's `rev`, as one small slice, so the
  site gets autosave in the same release as the hub.
- **Q1c, the debounce:** as recommended: 2 s after the last change, at most 15 s while editing,
  5 s for a document over 2 MB, measured on the hub in P1-8b before it is fixed.
- **Q2, the start:** the clock first, the other apps later; the start follows the Clock Bench
  prototype's start sheet (§3.2), with the gallery drawn at random from the current presets.
- **Q3:** "moving layers", counting what the Orb counts.
- **Q4, the tokens (changed):** Zion's tokens restyle Orb Manager's own pages too, light and dark,
  the same look as the editor; one token set (`ui@1/tokens.css`) shared by the hub and the editors,
  with a test holding them equal (§3.5, P1-10).
- **Q6:** Inter and Geist Mono, vendored as shared `fonts@1` assets every theme editor can rely on
  (kit level, not the clock's).
- **Q7, the words (changed):** every user-facing string moves into the words files now, the
  engine's and the baker's refusals and `theme@1/session.js`'s messages included, structured for
  internationalisation: keys, one locale file per language, English the default, no translation
  now (§4.2, P1-2, P1-2b, P1-4).
- **Q8:** a field with no key fails the suite (needed for translation).
- **Q9, review (changed):** greg approves every change to the repository, Zion's files included.
  There is no Zion-only merge path. A CI check listing which changed paths are Zion's files may
  stay as information, never as an approval rule. To be revisited later.

## 11. Owner questions (open)

- **Q1b. What autosave writes before the owner has given the work a library entry. OPEN.** greg:
  "absolutely not [keeping a pile of autosaved drafts]. Save the last state only and maybe the
  undo side cart. We want the actions to be saved not the state that can be replayed." Being
  confirmed with him. Ruled so far: no accumulating autosaved entries. §3.6 withdraws the
  free-name draft and, until this rules, autosaves only work that already has an entry.
- **Q5. The data files' form. OPEN.** greg wants to understand the data files first. §4.1 sets
  the two forms side by side; only P1-1's loader depends on the answer.
- **Q10. Start over… into a template: is the theme's name kept? OPEN.** greg wants more context.
  The context: today's "Reset to <base>" keeps the name (`host.js:537-538`), so the reworked
  design stays the same library entry, and with autosave it keeps writing that entry's draft. A
  new name (the template's, or "Untitled clock") would make Start over… begin a different piece of
  work, which, once it has an entry, is a new library entry beside the old one. My recommendation
  stands: keep the name; a new name is one edit in the title bar.
- **Q11. Orb Manager's own pages' words.** Q7 rules every user-facing string of the editors. The
  hub's pages (`app.js`, `tabs.js`, `index.html`) are restyled by Q4 but are not editors.
  **Recommended:** move them into a `words:hub@en` file in their own later slice, with the same
  lookup and lint, so the whole product can be translated; not in this spec's steps.
