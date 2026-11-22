# Clock Bench yes items: named versions, glow behind the print, picture adjustments, a preview tuned to the orb, my colours in every picker (2026-11-22)

**Status: spec for review. Nothing here is built yet.** It follows
`clock-bench-phase1-design.md` (greg's order, 2026-11-21/22: import fidelity → bench prototypes
→ Clock Bench phase 1 and the split plumbing → **these**). Each item below carries its orb cost
and the proof that it adds nothing per frame.

## 0. Rulings that bind

- **The items** (the Clock Bench gaps list, marked yes): named versions (19), glow behind the dial
  print — marks, numbers, ring — baked, reusing the glyph glow work (20), picture adjustments:
  darken, blur, colourise, a two-colour gradient, applied before the bake (21), the preview tuned
  to the orb: Zion's vividness, brightness, contrast, highlights and tint on the Panel view (23),
  the theme-kit colours offered in every colour picker (24).
- **Not here:** ticking from a real clock (the slicer) is **shelved**; glow around the hands is
  **not promised** (bigger hand images turned every frame; `hand-gen-design.md` §3).
- **Meaningful, no cost to the glass, worth having.** Anything that adds per-frame work on the orb
  is out. The proof used throughout: the orb's per-frame work is a function of the baked
  container's row table (each row's class, plane size and drive columns) and of the clock's pace
  model; an item that leaves both unchanged adds nothing per frame.
- **Autosave** (owner, 2026-11-22; phase-1 spec §3.6) writes a library entry's working draft and
  never a named version. Item 19 builds on that.
- **Schema 3 stays open until this round is in** (greg, 2026-11-22, `hand-gen-design.md`
  "Schema"): a design field whose absence is the old behaviour lands in schema 3 while it is
  open. Items 20 and 21 add such fields (Owner question 5).
- **Kit or clock:** said per item, with why.

## 1. The proofs every item uses

- **Row-table parity.** `bake-parity.js` (Chromium; `make check-editor`) bakes a case with the item
  and the same case without it and compares the row tables read back from both containers
  (`verifyBundle3`, the reader `theme-check.html` already uses): the same rows, in the same order,
  of the same class, plane width and height and drive columns. Pixels may differ; the table may
  not. This is the check `hand-gen-design.md` used for the shadow colour ("no row added and no
  plane resized").
- **Pace parity.** The clock's fit (`clock-host.js:411-420`: rows, cap, want and `_devPace`'s pace)
  is equal with and without the item.
- **Bake untouched** (for an item that is editor-only): the geometry and art regions byte for
  byte, as the phase-1 spec's `--scramble` comparison does.
- **Storage reported.** Where pixels change, the art bank's size with and without, on Sectional and
  Skeleton, goes in the step's commit message, as the bench prototypes reported theirs
  (`clock-bench-prototypes.md`).

## 2. Item 19: named versions (kit)

**Orb cost: nothing.** Versions live on the hub's disk or the site's store; an orb gets a design
only when it is sent.

**Why the kit.** History of a design is every app's need, and the library is already the kit's
(`theme@1/session.js` K9/K10, `host.js`'s start and Render). The clock adds nothing.

**What it is.** A library entry (K10: one name, one entry) keeps a list of **named versions**:
snapshots of its design the owner chose to keep, each with a label ("before the blue dial"), a
time, and the release that made it. They hang under the entry; they are never entries
themselves, so K10's one-name-one-entry holds and the Themes tab is unchanged.

- **Save this version** (under the stage, the prototype's "Versions · Save this version"): flushes
  a dirty design through autosave first (phase-1 §3.6), then snapshots the entry's draft as a new
  version with the label typed (default: the time).
- **Open** a version: it becomes the working draft, one undo step; the draft it replaces was
  already saved by autosave, so nothing is lost. From then on autosave writes the draft, never the
  version.
- **Rename**, **Delete** (asks twice, like the library's Delete, `studio.js:325`).
- **Save over** a version: replaces its design with the current one, keeping its label (asks).
- **Choose which installs:** "Send this version" opens it as the draft and runs Send (the theme on
  the shelf, and on the orb, is then that version). There is no second "installed" pointer: what
  installs is what was last sent, as today.
- Forgetting the entry (`/api/library/forget?what=all`) deletes its versions too; "Discard
  changes" (`what=draft`) leaves them.

**The hub.** Store: `<library root>/designs/<app>/<stem>.versions/` (beside the entry's draft file,
`designs.go`), one `<n>.orbdesign` per version (art inline, as drafts are, K9) and an
`index.json` of `{n, label, at, appVersion}`. Routes, each registered on the hub's mux and on the
editor origin with the design scope beside `/api/design/save` (`designs.go:120`,
`editororigin.go:595`):

| Route | Does |
|---|---|
| `GET /api/library/versions?app=&name=` | the index, newest first |
| `POST /api/library/version/save?app=&name=&label=` | snapshot the entry's current draft (or its theme's design when it has no draft) as version n+1 |
| `GET /api/library/version/get?app=&name=&n=` | one version's design |
| `POST /api/library/version/label?app=&name=&n=&label=` | rename |
| `POST /api/library/version/put?app=&name=&n=` | save over (body: the design) |
| `POST /api/library/version/delete?app=&name=&n=` | delete |

Numbers are never reused within an entry. A cap of 30 versions per entry: the 31st save is
refused in words ("delete one first") rather than dropping the oldest silently (Owner question 1).

**The site.** The site already keeps every version (pruned to the last 10 plus pins,
`h3-design.md:308`). A named version on the site is a label on one of those versions plus a pin
against the prune. The session calls the same route names under `/studio-api`; answering them is
orb-os-net work (Owner question 2). Until the site answers, the Versions panel on the site says
"Versions are kept on orb-studio.net's design page" and offers nothing.

**The session.** `api.versions(name)`, `api.saveVersion(label)`, `api.openVersion(n)`,
`api.labelVersion(n, label)`, `api.putVersion(n)`, `api.deleteVersion(n)`; every open goes through
the same checks and migrations as any open (`session.js`'s envelope refusals), so a version made
by an older editor opens with the "made with" note and one made by a newer schema is refused.
`fake-hub.js` keeps the routes' rules.

**Hostile and edge cases.** A version saved while the store is down (refused, said; the design
stays on screen); a version of an entry with no draft and no design (refused: nothing to keep); a
label with `/`, control characters or 200 characters (cleaned to the library's `NAME_CHARS` rule,
capped at 60); a version made by a newer schema (listed, refused on open in words); a version
file deleted by hand (`index.json` names it: listed as missing, delete offered); two windows
saving versions at once (numbers allocated under the store's lock, both kept); an autosave
rename-move of an entry that has versions (phase-1 §3.6: the move is not made, the old entry is
left with its versions, the new name is a new entry); forgetting an entry with versions (asks
naming the count).

## 3. Item 20: glow behind the dial print (clock)

**Orb cost: storage only, once.** The glow is pixels of the plate (and of a lifted sub-dial's face
row), planes that exist already at their sizes; the art bank moves only by how those pixels
compress. **Nothing per frame:** row-table parity and pace parity (§1).

**Why the clock.** The print (marks, numbers, rings) is the watch engine's drawing; no other app
has it.

**What it is.** Each hand scale (the print a hand reads: chapters, rings, sub-dial faces,
`watch-engine.js:2147-2200` `drawScales`) gains an optional `glow`, in exactly the shape the words'
glow uses (`wordGlow`, `watch-engine.js:2659`): `{color, blur 0.5–8 px, opacity 0.05–1}`, clamped
the same way. Absent, nothing changes.

**How it is drawn (the glyph work reused).** The word glow is an omnidirectional light-coloured
shadow, zero offset, blurred all round, painted under the ink (clock-text step 4, `17989ad7`). For a
scale: `drawScales` draws that scale's print (`printMain`, `drawPerimeter`, `printSub`, and the
numeral-finish mask `NM` when there is one, `:2161-2175`) onto a layer of its own, then lays the
layer onto the face twice: first with `shadowColor = glow.color`, `shadowBlur = blur`, zero offset,
`globalAlpha = opacity`, then plain. The glow is **clipped to the host's face** (the dial's disc, or
the sub-dial's disc), so no plane grows and a lifted face's row keeps its size. A lume finish keeps
its own fixed glow (`finishMask`, `:2825-2846`, `shadowBlur 5`), and a set glow adds under it.

**The pane.** The hand's Scale section gains Glow (a colour, with None), Softness and Strength,
kit rows (`Co`, `Rg`), in Fine-tune (phase-1 depth table). The hand set's reset and each part's
Reset (phase-1 §3.3) clear it with the rest of the scale.

**Hostile and edge cases.** A glow colour that is not a hex (canon drops the glow, as `wordGlow`
does); blur and opacity outside their ranges (clamped); a glow on a scale whose hand is hidden in
the stage (the print is baked anyway, so is its glow); a mirrored (anticlockwise) print (the glow
follows the mirrored layer); a scale on a transparent sub-dial (drawn on the dial, clipped to the
dial); an opening under the print (the print's own hole-culling runs first, so the glow never
lights a hole); determinism (bake-parity's second, reversed run, `bcdc6d77`).

**Named omission:** a wheel's printed disc (a row of its own) and the words (they have their glow
already). Glow around hands stays out.

## 4. Item 21: picture adjustments (clock)

**Orb cost: nothing extra.** The adjusted picture replaces the picture in the same plate or face
pixels; no row, no plane, no per-frame work (row-table and pace parity, §1). The art bank moves
only by compression.

**Why the clock.** The four art slots are the watch engine's; the kit's picture fitter
(`studio.js:884` `fitPicture`) stays the same for every app. If flights or weather want the same
adjustments later, the pixel functions move to the kit then (Owner question 6).

**The one seam.** Every static art slot draws through `artInDial` (`watch-engine.js:440-469`): the
whole dial (`wd`, `:2963`), the painted surface (`sf`, `:3004`, `:3037`), the markings (`mk`,
`:3007`, `:3040`) and the plate backdrop (`bg`, `:5032`, `:5166`). Each slot gains `<p>Adj`:

```
<p>Adj: { darken: 0..1,                      // multiply toward black
          blur: 0..8,                        // px, colour only: the alpha is kept
          tint: { color, amount: 0..1 },     // colourise: luminance carried in the colour
          grad: { from, to, angle, amount: 0..1 } }   // a two-colour wash over the picture
```

**Order, on the slot's own layer** (`artInDial` already draws on a layer when a see-through key is
set, `:445`; with `Adj` it always does): the picture drawn → the see-through key on the
picture's own colours (so a chosen key colour still matches) → blur (`ctx.filter = blur()` on a
copy, then the keyed alpha restored, so edges do not spread and a keyed hole stays a hole) →
darken → colourise (each texel's luminance mixed toward `tint.color` by `amount`) → the gradient
(a linear `from → to` at `angle` across the slot, laid with `source-atop` at `amount`, so it covers
only the picture) → the layer onto the face → the surface finish over it (`finishOver`, as now).

**Editor cost.** The face is rebuilt only when the design changes (its memo), so the adjustments
run once per edit, never per editor frame either; a 466 px slot is about 217,000 texels.

**The pane.** Each art slot's section gains Darken, Blur, Colourise (a colour with None, and its
strength) and Gradient (two colours, the angle, the strength), in Fine-tune.

**Hostile and edge cases.** Every value out of range (clamped by canon); a colourise or gradient
colour that is not a hex (dropped); a picture that has not decoded (the slot reports the gap as it
does today, `artInDial` returns false); a tainted canvas (as for the key, `:452`: drawn, not
adjusted, said); blur at 8 px on a keyed picture (the alpha is the keyed alpha, checked by a pixel
test); determinism (two bakes, the same bytes); an older editor opening an adjusted design while
schema 3 is open (the round's rule: nothing of schema 3 is released before it locks).

**Named omission:** picture hands (`art` on a hand comp) are rows of their own; adjusting them
would keep their planes (alpha kept) but is not asked for (Owner question 6).

## 5. Item 23: the preview tuned to my orb (kit)

**Orb cost: nothing.** It changes how this browser shows the Panel view, never the design or the
bake (the bake untouched, §1).

**Why the kit.** The Panel view, the glass and the screen panel are the kit's
(`theme@1/preview.js` `OrbTheme.panel`; `studio.js:191-256` `S.viewer`, `ScreenPanel`), shared by
every app, and the monitor beside an orb is the same whatever app is open.

**What it is.** Five settings describing *this monitor against an orb*: vividness (0–2), brightness
(0.5–1.5), contrast (0.5–1.5), highlights (−1…1) and tint (cool −1 … warm 1), neutral by default.
Like the true-size calibration (§0.1 ruling 2, `preview.js:22-60`) they describe the monitor, so
they are **kept per browser** (`orb.screen.tone`, guarded like `screen.load`/`save`), and losing
them costs only the tuning (Owner question 3).

**How it is applied.** `S.Glass` sets `filter: url(#orb-tone)` on the glass's canvas when the view
is Panel (and on the Panel half of Split); the page carries one inline SVG filter built from the
five numbers (`feColorMatrix` for vividness and tint, `feComponentTransfer` for brightness,
contrast and a highlights curve on the upper range). The browser composites it: **no script runs
per frame**, and the canvas's own pixels are untouched (what `getImageData` reads, and what the
bake and the size readout use, are unchanged). The clock draws its own stage (`clock-host.js:264`
`Stage`) and its own render modes (`clock-host.js:287`); the host contract gains an optional
`panelOn()` so the host knows when the clock's view is Panel.

**The panel.** `ScreenPanel` (`studio.js:237`) gains the five sliders (Zion's labels and ranges,
through the words file) and "Back to neutral"; the view's caption shows "Tuned" while any is off
neutral, so nobody mistakes a tuned Panel for the bake's own colours.

**Hostile and edge cases.** Storage that throws (neutral, the panel still works for this page); a
stored value out of range or not a number (clamped, then neutral); tone set in Design view (not
applied: Design view is the author's colours); a page with no Panel view (the sliders say so);
the canvas readback with tone at every extreme equal to neutral (the proof it never reaches the
bake).

## 6. Item 24: my colours in every picker (kit)

**Orb cost: nothing.** A palette is an editor convenience; picking from it writes the same hex any
picker writes (the bake untouched by the palette itself, §1).

**Why the kit.** Every app's colour rows are the kit's `Co` (`studio.js:1095-1112`), and "the
theme's own colours offered everywhere" is the same need in flights and weather.

**What it is.** A design carries up to five named colours, **My colours**. Every colour picker
shows them first, above the Classic/Vivid/Any palettes (`studio.js:545-558`), with "Edit my
colours…". Picking one copies its hex into that field (Owner question 4).

- **Where it lives:** in the design document's envelope, written by the session beside `format,
  schema, app, appVersion, made` (`session.js:757`) as `palette: [{name, hex}]`, read back into
  the host on open and handed to `fieldKit({palette})`. It is not the app's content, so no app's
  schema moves and no bake reads it. The step checks what today's session does with an unknown
  envelope key on open and save (the K9 "extras" rule its suite pins) and keeps that behaviour for
  older editors: an older editor drops the palette, nothing else.
- **Seeded** on first use from the app's suggestion (optional `A.paletteSeed(d)`; the clock's: the
  dial colour, the print colour, the hand colour, the accent `E.overlayOf(D)`, the lume), editable
  from then on.
- Undo covers palette edits (they are part of the design).

**Hostile and edge cases.** A palette of more than five (the first five kept), a non-hex entry
(dropped), a duplicate (kept: names differ), an empty name (shown as its hex), a palette in a
design opened by an app without `paletteSeed` (shown, editable), a field that offers None or Auto
(those stay first, then My colours).

## 7. Steps

Every step's gate includes `make check-editor`, and for a step changing a shipped file
`python3 tools/make_factory_apps.py` then `make check-apps`; steps touching hub Go run
`make check-hub`; steps touching the kit's page run `make check-web`.

**Y1a Versions on the hub.** The store and the six routes, the editor-origin scope, the cap, the
forget cascade. ~700 lines.
- `cd tools/orb-manager && go test -run 'TestVersions' ./...` (new: save, list, get, label, put,
  delete; numbers never reused; the cap refused in words; forget all removes them, Discard changes
  keeps them; a hand-deleted file listed as missing; the editor origin's scope refuses a foreign
  app)
- `make check-hub`, `make check-editor-origin`

**Y1b Versions in the session and the page.** The session API, `fake-hub.js`'s routes, the
Versions panel under the stage, Send this version, autosave's flush before a version. ~900 lines.
- `cd tools/orb-manager/web/runtime/_selftest && node headless-session.test.js` (the API against
  `fake-hub.js`; opening a version is one undo step and never written by autosave afterwards; a
  newer-schema version refused; mutants: autosave onto a version, open without flush)
- `node headless-host.test.js` (the panel's states, the site's "kept on orb-studio.net" note)
- `make check-editor`, `make check-web`

**Y2 Glow behind the print.** Canon, `drawScales`' glow layer, the pane rows, a parity case.
~400 lines.
- `cd apps/clock/editor/_selftest && node headless-test.js engine` (canon clamps and drops; the
  glow lies inside the host face's disc: no texel outside it changes)
- `cd apps/clock/editor/_selftest && PY=python3 node bake-parity.js` with the new `print-glow`
  case (Sectional's chapter and Skeleton's small seconds face, glowing): matches the engine's
  render within the suite's tolerances, the row table equal to the case without glow, pace equal,
  the art bank sizes reported
- `make check-editor`, `make check-apps`

**Y3 Picture adjustments.** Canon, `artInDial`'s ordered pipeline, the pane rows, parity cases.
~500 lines.
- `node headless-test.js engine` (each adjustment's pixel effect on a test picture; the keyed
  alpha kept under blur)
- `node bake-parity.js` with `art-adjust` cases (the whole-dial picture case darkened, blurred,
  colourised and washed; the plate backdrop washed): parity, row table equal, pace equal, two bakes
  identical, sizes reported
- `make check-editor`, `make check-apps`

**Y4 The preview tuned to the orb.** `screen.tone`, the SVG filter, `Glass`, `ScreenPanel`,
`panelOn()`. ~400 lines.
- `cd tools/orb-manager/web/runtime/_selftest && node headless-preview.test.js` (load, save,
  clamp, a throwing storage) and `node headless-studio.test.js` (the filter only in Panel, the
  "Tuned" caption, the sliders)
- in a headless Chromium (`editors-smoke.js` gains the check): the glass canvas's `getImageData`
  equal with tone neutral and at every extreme
- `make check-editor`, `make check-web`

**Y5 My colours.** The envelope's `palette`, `fieldKit({palette})`, `Co`'s first row, the editor,
the clock's seed. ~500 lines.
- `node headless-session.test.js` (the palette round-trips through save and open; an older
  session's handling of the key as pinned), `node headless-studio.test.js` (the first row, None
  and Auto first, the cap of five, non-hex dropped)
- `cd apps/clock/editor/_selftest && node headless-test.js forms` (every clock colour row offers
  My colours; picking writes the hex)
- `node bake-parity.js --scramble` (a design with and without a palette bakes the same geometry
  and art regions), `make check-editor`, `make check-apps`

**Bench (owner, on Gold).** Y2 and Y3 change plate pixels only, so the bench is a look, not a
measurement: Sectional with its chapter glowing and the whole-dial picture adjusted, sent to Gold,
judged on the round glass; the fps reading the editor shows equal to the same design without them.
Y1, Y4 and Y5 never reach the orb.

## 8. Owner questions

1. **How many versions an entry keeps on the hub.** **Recommended:** 30, refusing the 31st in words
   rather than dropping the oldest silently; each carries its art, so the Versions panel shows the
   entry's total size.
2. **Versions on the site.** The site keeps the last 10 versions plus pins. **Recommended:** a named
   version on the site is a label plus a pin on one of those versions, answered under the same
   route names in orb-os-net (one small slice there, with the autosave contract from phase 1).
3. **Where the preview tuning is kept.** **Recommended:** per browser, like the true-size
   calibration: it describes the monitor, not the design, and it never travels with a design or
   reaches the orb.
4. **My colours: copy or link.** **Recommended:** copy the hex. A link (fields that follow a palette
   colour when it changes) would make every colour field of every app resolve references in the
   engine and the bake, which is engine work for a small gain; a later "recolour everything using
   this colour" action can give most of it without changing the format.
5. **Schema for items 20 and 21.** **Recommended:** land both in schema 3 while it is still open
   (greg's 2026-11-22 ruling), before it is locked; if schema 3 is locked first, raise to schema 4
   with one pure identity step, as `apps/README.md` says.
6. **How far picture adjustments reach.** **Recommended:** the four dial and plate slots now; picture
   hands and other apps later, and only if asked, when the pixel functions would move into the kit.
7. **The gradient.** The gaps list says "a two-colour gradient". **Recommended:** a two-colour wash
   laid over the picture at an angle and a strength (as above), not a duotone that maps the
   picture's shades onto the two colours; colourise already gives a one-colour duotone.
