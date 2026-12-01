# v1.9.16 editors: Flights and News work like the Clock's

`docs/app-platform-plan.md` §73 (owner, 2026-11-30) and its addition the same day (multiple pages).
Branch `v1916-editors`, cut from `v1916-header` (the wrapping top bar in studio@1). This file is the
design; the build is in the same branch.

## 0. The ruling

> "rework flight and news theme editors so they give up the top bar and reduce to the left and
> right with 3 levels of complexity (maybe 2 if 3 is too deep) and also have the same preview
> capability that clock has with the playback and the dial vivid preview. I thought those were also
> part of the library and not app specific."

> "The net new addition compared to clock with some of these is the capability to have multiple
> pages/views. Clock has one. These can have multiples. So that should be generalized and the apps
> with multi-view should ride that. That way the motion preview renderer can do them the same way."

## 1. What was there (studied before the build)

| | Clock | Flights | News |
|---|---|---|---|
| Host | host@1 with its own panes (`panes.left/right/stage/tool/overlay`, clock-host.js) | host@1, kit panes | host@1, kit panes |
| Top bar | name, chip, acts; no step tabs (`nav: 'list'`) | same, `nav: 'list'` | same, `nav: 'list'` |
| Left | the stack (layers, bands, Add a part, Render row, For the whole watch) | the kit's parts list (`S.Layers`) and the Render row | same |
| Right | an inspector head (kind, part name, Reset, ×), then `S.Fields` in three depths | `S.Fields` in three depths, no head | same, no head |
| Levels | `depth:clock`: Look (at most five), Fine-tune, Watchmaker | `depth:flights`: Basic, More, Pilot | `depth:news`: Look, Fine-tune, Typesetter |
| Playback | its own play button in its own tool row | the host's play button, on a row of its own | none: nothing on a news theme moves |
| The vivid view | Render: Design / Panel / Split (Panel is RGB565, the orb's own colours) | Design / Panel / Split (`layers: true`) | none: the host offered Panel only to a layered app |
| Pages | one (the dial) | Shows: Roam / Info / Alert, a generic view control | Shows: List / Card / Message, a generic view control |

So the parts list and the step-less bar were already shared (studio@1 `S.Layers`, host@1's
`nav: 'list'`), and so were the three depths (studio@1 `S.Fields` with `depth`). Three things were
not, and they are what the owner saw:

1. **Flights' first level was not a first level.** `S.depthGroups` places a row by its words key;
   a row with no key stands with the keyed row before it. Most of flights' rows were labelled with
   English literals (no key), so they all followed the five keyed ones into Basic: the Scope pane
   opened on some thirty controls. The Clock opens on at most five.
2. **The preview controls were the Clock's own.** The Clock drew play, its time, Render and the
   split's wipe in clock-host.js; the host drew a different arrangement (play and the app's views
   on one row; view, zoom, Render on another) and only for a layered app.
3. **Pages were not a concept.** Each app's "which screen" was one more generic view control, so
   nothing (a switcher, a recorder) could know that a view is a page.

## 2. What moves into the kit

### K1. The preview controls (studio@1 `S.PreviewControls`)

One component draws the preview's own controls, in the Clock's order:
**play** (round button) · **page** (segmented, only with two pages or more) · **time** (the Clock's
Live / 10:09 / Dates, an app's own segment) · **Render** caption + Design / Panel / Split · the
split's **wipe**. The Clock's `Tool` pane now draws its play, time, Render and wipe through it (the
same elements, classes and words keys: no visible change, pinned by its self-tests and the bake
parity); host@1 draws it for every kit-paned app in the lower toolbar, after View and zoom and before
the ⚙, which is where the Clock's sit. The app's remaining view controls (Flights' Range, News' On
the glass, Story, Footer) keep the upper row, the scenario the preview is set up for.

### K2. The vivid view for every app (host@1)

Render (Design / Panel / Split) is offered to every host app with a canvas, not only a layered one.
A layered app is blended as before (its still layers as the plate, the moving ones over them); an
app without layers is shown as the orb shows a still: the whole frame through the panel path
(`OrbTheme.panel` with the frame as `under` and nothing live). News gets Panel and Split this way.

### K3. Pages (host@1 `pages`, the owner's addition)

An app names the view that is its page:

    OrbHost.register({ …, views: [{ key: 'shows', … }], pages: { key: 'shows', hold: 3000 } })

- `key`: one of the app's `views`; its options are the pages, its labels their names.
- `hold`: how long the slide show (below) holds each page, in ms, a number or `{page: ms}`;
  3000 when left out.

The kit draws that view as the **Page** switcher inside the preview controls (K1), beside play and
Render, and leaves it out of the upper row. An app with no `pages`, or with one, shows no switcher:
**the Clock is an app with one page**. With two pages or more the switcher ends with **In turn**:
while it is chosen and the preview plays, the preview shows each page for its hold, in order, with
the frame clock running, which is the slide show a recorder would record. Pausing holds the page on
the glass. A page the app does not move on (`play.on(view)` false) still counts its hold.

Flights: `pages: {key: 'mode'}` (Roam: the map; Info: a flight's card; Alert: the emergency).
News: `pages: {key: 'shows'}` (List; Card: one opened story; Message). Weather, later:
`pages: {key: 'show'}` (Now, Places, Hourly, 5 days), with no other change: its `play.on` already
says only Now moves, and its `weather`/`place` views stay scenario controls.

### K4. The scene: one renderer for every page (host@1 `OrbHost.scene`)

    H.sceneOf(A, d)            -> [{page, t, hold}]   the In turn steps: every page, from t = 0
    OrbHost.scene(steps, o)    -> Promise<[{page, t, hold, px}]>   (the mounted editor)

`scene` draws each step with the app's own `draw` at that page and that time (the view is the
editor's own with the page's key set to `page`; `t` in ms is the frame clock), through the same
Panel path the preview uses (`o.render`: `'panel'` by default, or `'design'`), waits for the parts
the app draws asynchronously, and hands back each frame's RGBA (466 × 466). No app code is involved
beyond its `draw`, so every app with pages records the same way, and the Clock (one page) is the
degenerate scene of one step.

**The recorder hook (built on `v1916-scenes`, 2026-12-01).** An app scripts the motion its designs
record with `scene(d)`: steps `[{page, t, hold, view}]`, where `view` is the scene's own view keys
over the views' first options (a made-up story set, a cursor, a time) and `t` defaults to the holds
before it. `H.sceneFor(A, d)` makes the steps safe (2 to 48, each hold 40 to 5000 ms, or no scene),
and the editor's motion (`host.motion`, the one a save and the rebake runner call) records it:
`OrbHost.scene(steps, {render: 'layers', record: true})` draws every frame through the app's own
`draw`, and theme@1's `stripRecorder` blends each frame's layers through Panel and keeps the strip
with `holds`. A recorded frame never wears the author's own view, hidden parts, step pick or the
orb's places (a strip is public), keeps its own memo, and gets `dt` as the time since the frame
before. An app with its own recorder (`A.motion`, the Clock) keeps it. In turn stays `H.sceneOf`.

### K5. The right pane's head (studio@1 `S.PaneHead`)

The kit draws a head over a kit-paned app's settings like the Clock's inspector head: a small
caption (Part) and the part's name, so the right pane says what it is editing. Unlike the Clock's
head it wraps instead of cutting a long name (owner rule: nothing cut). The Clock keeps its own head
(its Reset and ×, and its self-test pins its shape); it can move onto `S.PaneHead` once that head
takes actions.

### K6. A parts list that wraps (studio@1 `S.Layers` `wrap`)

host@1's parts list wraps a long name, and the head row's Start over, instead of cutting them with
an ellipsis (at 800 to 1024 px News' Background was cut). A row that cannot move gives its arrows'
room back to its name. The Clock's list wraps too (owner rule: nothing cut at any width from
800 px): before this branch it cut Start over, Timing's note and Mechanical check at 1024 px and
under. Its For the whole watch notes wrap, and the Mechanical check row keeps its label whole with
its note under it. topbar-fit.js now holds every editor's side panes and preview rows to the same
rule as its bar: no word cut by a clipping ancestor, none outside the window, no sideways scroll.

## 3. Layout contract (left, right, nothing in the bar)

- The top bar carries the name, the save chip and the acts; **no part tabs**: an app with a parts
  list declares `nav: 'list'` and the list reaches every pane (Flights and News already did; the
  test now holds them to it).
- **Left:** the parts, bottom to top, each with its note and eye; the Render row last.
- **Right:** the head (K5), then the settings in three levels (§4).
- **Stage:** the glass, then the scenario row (the app's other views), then the preview row
  (K1: View, zoom, play, Page, Render, wipe, ⚙). Both rows wrap; nothing is hidden or scrolls
  sideways from 800 px up.

## 4. Levels: three

The Clock's three, by the same kit (`S.Fields` with the app's `depth:<app>` table): the first level
open with at most five controls, the second folded, the third a closed drawer with everything else
(no control is ever lost). Three, not two: Flights' panes are long (the Map pane has about forty
controls), and two levels would either put twenty in the second or hide the fine ones with the
expert ones. News' panes are short, so its third level is usually empty and not drawn: the kit draws
a level only when it holds a row. The names stay the apps' own (Flights: Basic, More, Pilot; News:
Look, Fine-tune, Typesetter).

The contract the kit now tests for every app with a depth table: **every labelled control carries a
words key** (else the table cannot place it), and **the first level holds at most five labelled
controls**. Flights' rows were given words keys (flights-words.en.js), which is what makes its
first level five.

## 5. Closed editors (Weather, Radar, Pomodoro; orb-apps, not changed here)

Each adopts by declaration, no code of the kit's to copy:
- `nav: 'list'` (they have `parts`, and today keep their step tabs in the bar);
- Weather `pages: {key: 'show'}`; Pomodoro `pages` on its screen view if it has more than one;
  Radar has one page (no `pages`);
- a `depth(step)` table and words keys on its rows for the three levels;
- K1 and K2 they get for free from the runtime: the preview row and Panel for a non-layered app.

## 6. Versions

The editor rides in its app's container, so the changed editors change three apps' bytes: Clock
(its tool row now draws through `S.PreviewControls`), Flights and News go to v1.9.16, once.

## 7. Verification

- `runtime/_selftest/headless-editors.test.js` (new): Flights and News declare pages that name a
  view, keep no step tabs, key every labelled control and open each pane on at most five; the host's
  preview plan (`H.previewOf`) offers play, Page and Render for both. It fails on the editors before
  this branch.
- `headless-studio.test.js`: `S.PreviewControls` and `S.PaneHead`.
- `headless-host.test.js`: pages (switcher, In turn, the view row without it), Panel for an app
  without layers, `OrbHost.scene`.
- The Clock: its self-tests, bake parity and text snapshots unchanged.
- Old designs: Flights' and News' `bake_check.py` with their fixtures bake to the same bytes.
- topbar-fit.js: the bar, the panes and the preview rows of every editor at the four widths.
- Screenshots: Flights and News at 1650, 1366, 1024 and 800 px, light and dark, each level, and the
  Clock, before and after (`/home/greg/scratch/claude/v1916-editors-shots/`).
