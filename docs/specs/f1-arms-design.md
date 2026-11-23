# F1 — custom arms for the flights app

Owner, greg 2026-11-23: *"There are arms for the flight app that we need to handle instead of
the radar line that we have today and the pre-drawn arm that we got. We need to handle these
custom arms which is not unlike the hands from clock."*

orb-os-net `docs/design.md` slice **F1**: an image arm (a user picture as the sweep, with its
pivot). Acceptance there: *a 960 × 960 sweep picture turns about its pivot on the bench as in
the editor; an existing design without one bakes byte-identical.* The migration data is bigger
than that row assumed: 992 Orb Studio themes from 640 users carry a sweep picture (988 baked
`radar_sweep.png` files in the 2026-11-23 full run; distinct sizes 21 × 370 to 296 × 277, ink
reach from the pivot ≤ 238 px, 87 with the hub on).

Status: **built on branch `f1-arms`** (from `release/v1.9.0-full` c28fc135). Owner questions at
the end.

## Reference, not source

Orb Studio's `theme-forge.ts` (the radar section of `StudioTheme`, `bakeSweepSprite`), its
`orb-import.ts` and its preview (`RadarPreview`, `SweepImageLayer`, `SweepHub` in
`routes/studio.tsx`) were read to learn **which controls its authors have and how its glass
draws them**, so a carried theme loses nothing. No code, structure or wording is taken from it
(as `hand-gen-design.md`): the arm below is written for the flights bake, in its style.

What Orb Studio's arm is, in short:

| Orb Studio (`radar`) | what it draws |
|---|---|
| `sweepOn` | the arm at all |
| drawn: `sweep` (trail colour), `sweepLeadColor`, `sweepTrailDeg`, `sweepOpacity`, `sweepTrailSteps`, `sweepTrailWidth`, `sweepLeadWidth`, `sweepLength` (px, 0..233) | a fan of `steps` lines over `trailDeg` behind the leading edge, each fading as the square of how far back it sits times `opacity`; a solid leading line of `leadWidth` |
| `sweepSpeed` (deg/s, 5..180) | one turn in `360 / speed` s |
| `sweepImage` + `sweepPivotX/Y` (its own px) + `sweepScale` (0.1..2), `sweepBaselineDeg`, `sweepBlend` (multiply/screen chroma key) | the picture INSTEAD of the drawn fan, longest side fitted to 466 (never enlarged) × scale, its pivot on the dial centre; baseline and key baked into the shipped sprite |
| `sweepHubOn/Color/Size/Glow/GlowColor` | a disc on the pivot over the arm, with a soft halo |
| `layerOrder` (sweep before or after aircraft) | under or over the traffic |

Its bake (`buildThemeFiles`) ships the picture already scaled, trimmed to its ink, keyed and
baseline-turned as `radar_sweep.png`, with the pivot in that file's pixels in
`radar_style.json` (`sweepPivotX/Y`, `sweepCenterX/Y` = 233). The converter uses that file
(§7).

## 1. The arm in the design — schema 3

The flights design is `schema 2` today (`flights-bake.js` `SCHEMA`, `editor.json`). F1 makes it
**schema 3**. Every field lives on `d.arm`; the new ones:

```
arm: {
  kind,          // + 'picture' ("Your picture") beside wedge, line, needle, pointer, drafting, none
  period, length, colour, tailColour, lead, tail, halo, shadow, layer,   // as before
  length,        // now 0.5..1.25 of the outer ring (184 px): 1.25 reaches the glass edge (230 px)
  strength,      // 0.1..1, the tail's strength at the blade   [0.42: today's number]
  width,         // px, the line and wedge blades' leading line, 1..12   [2: today's number]
  picture: {     // read only when kind is 'picture'
    image,       // the picture, a PNG/SVG data URL (at most 1024 px on its longer side), or null
    pivot,       // [x, y] in the picture's own px, the point the orb turns it about; null = auto
    turn,        // degrees clockwise the picture is turned so its tip points to 12 ("Facing")  [0]
    zoom,        // 0.1..3 on top of the fit (below)   [1]
    cut          // 'none' | 'white' | 'black': a plain background keyed out at bake time  ['none']
  },
  hub: {         // a cap on the pivot, over the arm, for every kind but none
    on, colour, size,     // size: radius px 1..40   [off, the arm's colour, 6]
    glow, glowColour      // px of soft halo past the cap, 0..30   [0, the hub's colour]
  }
}
```

- **The fit** is the picture's own size on the glass: its longer side fitted into the 466 px
  glass (never enlarged), times `zoom`. A picture drawn for a dial lands as drawn; a small hand
  picture keeps its pixels. `zoom` then sizes it; the Arm step's **Fit to the outer ring**
  sets `zoom` so the ink's reach from the pivot lands on the outer ring (the clock's
  length-fit, as one press, `handSpriteAsset`'s `fitTo`), and the reading under the slider says
  the reach in px against the ring's 184.
- **The pivot** (`null`) is found the way the clock finds a hand's hub: the alpha-weighted
  centroid of the ink (`watch-engine.js` `inkCentroidOf`) — except a square picture (sides
  within 10 %), which is a dial-sized sweep drawn about its centre, takes the centre. The step
  sets it by click or drag on the picture, or by **Pivot at the centre**, **Pivot at the foot**
  (bottom centre: a hand drawn pointing up) and **Pivot on the ink** (back to auto).
- **The picture replaces the blade**, as in Orb Studio, but keeps what the flights arm already
  bakes around a blade: the tail (a picture can trail a phosphor wedge), the shadow, the depth
  and the hub. The halo is a blade's glow and is not drawn for a picture.
- **No field is required.** `complete()` fills a missing field from the design's preset, as
  every flights field since §12.6; the migration (§2) writes them explicitly.

### Caps (the art limits)

| what | cap | why |
|---|---|---|
| upload | 1024 px on its longer side (`readPicture`, the shelf's art limit, ruling 35) | as the plane and frame pictures |
| shipped sprite | ink within 233 px of the pivot (the glass's radius); so at most 466 × 466 | the pivot is the glass centre: ink further out is never on the glass at any angle, so it is cut, not paid for |
| sprite box | trimmed to the ink (alpha ≥ 8), the pivot carried with the crop | the orb pays for the rotated box of the row, not for the ink in it |
| zoom | 0.1..3 | 3 × a 155 px picture is the glass |

## 2. The migration (schema 2 → 3)

`FlightsBake.upgrade2(x)`, registered as `migrate: { 1: …, 2: function (o) { o.design =
B.upgrade2(o.design); return o; } }` in `flights-editor.js` and run by the host's migration
runner (`_runner/migrate.js`, `orbsdk.py check-migrations` over `editor/_fixtures/`):

- adds `arm.strength = 0.42`, `arm.width = 2`, `arm.picture = {image: null, pivot: null, turn:
  0, zoom: 1, cut: 'none'}` and `arm.hub = {on: false, colour: <arm colour>, size: 6, glow: 0,
  glowColour: <arm colour>}` where absent, and touches nothing else;
- is idempotent (a schema-3 design walks through it unchanged).

**Byte-identical.** Those defaults are today's numbers, and the arm's SVG is written so a design
that leaves them there produces the **same SVG string** as schema 2 did (the tail's
`0.42 × (1 − i/n)²`, the blade's `stroke-width="2"` and its `w: 4` box, the hub absent). So
every schema-2 design, migrated, bakes the same arm pixels, the same rows and the same bytes,
given the same design document: proven by `headless-arm.test.js` (the arm SVG of every start
and every bake-check variant, migrated, against `arm-svg-before.json` captured at c28fc135) and
by a cross-version bake (the base commit's bake and this branch's, same designs, same document,
serial and bake time, same Chrome: identical bytes). The design document a re-save writes is
schema 3, so its serial (FNV of the document) moves once, as every re-save's does.

## 3. The editor — the Arm step

Follows the clock's hand-picture controls (`clock-logic.js` `handFields`, *Artwork*), in the
flights step's own kit rows, and **every string the Arm step draws is in the new words file**
`apps/flights/editor/flights-words.en.js` (`words:flights@en`, linted by `data-lint.js`, looked
up with `OrbStudio.words('flights')`). The other steps keep their inline English (moving them
is its own slice; named, not done here).

- **Radar arm**: Style (+ *Your picture*), One turn, the tip-jump note, Depth, Length (to 125 %),
  Colour / Metal / Blade, Lead line / Tip, **Line width** (line and wedge).
- **Picture** (kind picture): *Picture* (file or library, PNG/SVG/JPEG/WebP, 1024 px); its
  note (name, size, the size it ships at); **Pivot** (the clock's 112 px click-or-drag canvas:
  the picture, a cross on the pivot); chips *Pivot at the centre*, *Pivot at the foot*, *Pivot
  on the ink*; **Facing** (0..359°) with *−15°*, *+15°*, *Facing to 12*; **Size** (zoom) with
  the reach reading and *Fit to the outer ring*; **Cut out** (*Keep the background*, *White*,
  *Black*); *Back to the drawn arm*.
- **Tail and halo**: Tail, Tail colour, **Tail strength**, Halo (not for a picture).
- **Hub**: Hub (*On the pivot* / *None*), Colour, Size, Glow, Glow colour.
- **Shadow**: as before.
- **On the orb** (a reading, every kind): *~N fps, frames ~X ms* from §5's estimate, warned
  when under the arm's 20 fps; its hover names what it priced.

The preview draws the arm from the same canvas the bake ships (`armArt`), turning about the
pivot at the period, so the editor shows exactly the sprite the orb turns.

## 4. The bake

`flights-bake.js`:

- `arm(d)` (sync, SVG) gains the hub (an SVG cap and radial halo at the pivot, drawn after the
  blade, inside the shadow filter), `strength`, `width` and the longer `length`; with the
  defaults its string is unchanged (§2).
- `armArt(d)` (async) answers `{c, pivot, size}`: for a drawn kind, `rast(arm(d).svg)` exactly
  as today; for a picture, a canvas composed of the tail (the same `tailSvg`, rasterised), the
  picture (cut, fitted, zoomed and turned about its pivot with high-quality smoothing), the hub,
  and the shadow under all of it (the same blur and strength numbers), clipped to the 233 px
  disc about the pivot and trimmed to its ink. `bake`, `thumb` and the editor's preview part all
  draw from `armArt`.
- The arm stays **slot 0**, class aux, `src: second`, `cadence: 1`, `cad_arg: SWEEP_FPS`, `vmax:
  period`, `pivot_x/y` the sprite's pivot, `order` 1 or 3 — the row `main.c` already reads.
- A picture arm with no picture is refused at Send with the words *Pick your arm picture on
  the Arm step first* (as a custom plane family with no picture is).
- `bake()` answers `armCost` beside `est` (no bytes change).

## 5. The firmware

**No change.** `main.c` already finds the arm row at slot 0 and turns it every frame about the
row's pivot (`orb_stage_pose(s_arm, angle, 0, 0)`, `angle = (now % period) · 3600 / period`); the
stage rotates any aux row about its `pivot_x/y` and samples a seconds-source row bilinear
(EF_SMOOTH, the stage bake's rule since §49.15). A picture arm is that row with other pixels:
the tail, the hub and the shadow are in its pixels, so they turn with it at no extra draw.

## 6. What it costs: the frame estimate

The arm re-poses every frame, so its cost is the frame's floor. `FlightsBake.armCost(d)` prices
it with the clock's compositor model (estimate4, `GorbBake.EST4`, app-platform-plan §49.15):

    frame_ms = R · restored_kpx + W · walk_kpx + AA · smoothed_kpx + FIXED
             = 0.744 · R + 0.507 · W + 1.277 · W + 7.2   (the arm row is smoothed)

- *restored*: per screen row, the union of the arm's ink span at the old pose and at the new
  one (one span, less the widest inkless gap when it is ≥ `GAP_MIN`); *walk*: the new pose's
  ink spans (the arm walks all of them, it is the turning row). Ink spans are measured per
  row of the sprite's alpha (≥ 8), forward-mapped exactly, at 12 poses round the dial.
- The step between poses is the arm's own: `360 / (period × H)` degrees at grid rate `H` (a
  clock's seconds sweep is `6 / H`: estimate4's case is `period = 60`, and the test holds the two
  together there).
- A rate `H` on the 60 Hz grid (20, 15, 12, 10, 7.5, 6, 5, 4) holds when
  `frame_ms × 1.15 + 20 ≤ floor(60 / H) × 16.94` (estimate4's `need4`); the answer is the
  fastest that holds up to the arm's 20 fps.
- It prices **the arm alone**: the planes re-pose a few pixels a second and add to it, the plate
  and the words do not move. The Render step's host verdict (`OrbTheme.pace`, frames diffed)
  stays as it is: it prices changed pixels without the smoothing term, so it reads a picture
  arm faster than this; the Arm step's reading is the honest one. (Named, not changed: the host
  is shared by every app.)

Numbers (headless Chrome, this branch, `headless-arm` / `arm-cost` page; 8 s turn):

<!-- filled from the measured run in step 4 -->

## 7. The Orb Studio converter (for the importer in orb-os-net)

The importer converts a theme's `radar` section when Orb Studio's `touchedScreens` says it
differs (design §15.6). It runs Orb Studio's own bake (`buildThemeFiles`) for the clock plate
already; the arm takes that bake's `radar_sweep.png` and `radar_style.json`, so the picture is
the one the owner saw on the orb. What it emits on the flights design (schema 3):

| Orb Studio | flights `d.arm` |
|---|---|
| `sweepOn: false` (`sweepEnabled`) | `kind: 'none'` |
| `sweepImage` set (`sweepTypeImage`) | `kind: 'picture'`; `picture.image` = `radar_sweep.png` as a `data:image/png;base64,…` URL; `picture.pivot = [sweepPivotX, sweepPivotY]` from `radar_style.json` (already in that file's px); `picture.zoom = 1`, `picture.turn = 0`, `picture.cut = 'none'` (scale, baseline and key are already in the file: a ≤ 466 px picture fits at 1, so it lands at its own size, its pivot on the centre) |
| drawn, `sweepTrailDeg > 0` | `kind: 'wedge'`, `tail = round(sweepTrailDeg)` (0..90), `tailColour = sweep`, `colour = sweep`, `lead = sweepLeadColor`, `strength = clamp(sweepOpacity × 0.7, 0.1, 1)` (its fan of lines reads lighter than a filled wedge of the same peak), `width = clamp(sweepLeadWidth, 1, 12)`, `halo = 0` |
| drawn, `sweepTrailDeg = 0` | `kind: 'line'`, `colour = lead = sweepLeadColor`, `width = clamp(sweepLeadWidth, 1, 12)`, `tail = 0`, `halo = 0` |
| `sweepLength` (px, drawn only) | `length = clamp(sweepLength / 184, 0.5, 1.25)` |
| `sweepSpeed` (deg/s) | `period = clamp(round(360 / sweepSpeed), 2, 30)` |
| `sweepHubOn/Color/Size/Glow/GlowColor` (`sweepHubRadius` in the style file) | `hub = {on, colour, size: clamp(size, 1, 40), glow: clamp(glow, 0, 30), glowColour}` |
| sweep after aircraft in `layerOrder` (`sweepAbove`) | `layer: 'over'`, else `'under'` |
| `sweepTrailSteps`, `sweepTrailWidth` | dropped, noted: the flights tail is a smooth filled wedge |
| colours as integers in `radar_style.json` | `'#' + hex(6)`, upper case |

Everything else on `d.arm` (`shadow`) takes the preset's value. Until this lands on the site's
flights editor the converter keeps §15.6's fallback (the nearest drawn arm).

## 8. Tests

- `apps/flights/editor/_selftest/headless-arm.test.js` (node, in `make check-editor`): the
  migration (adds, idempotent, schema-1 → 3 through both steps), the arm SVG of every start and
  variant against `arm-svg-before.json`, the hub/strength/width SVG, the fit and pivot
  arithmetic, `armCost`'s span geometry against hand-worked cases and its grid rule.
- `_selftest/bake.html` + `bake_check.py` (Chrome): picture-arm variants (the 960 × 960 sweep,
  a hand with its pivot off-centre, a picture with a tail, hub and shadow, a cut-out JPEG, an
  Orb Studio style import) bake, read back through `orbbundle`/`theme_schema`, project under the
  flights slug, and their arm row's pivot lands the picture's pivot on the glass centre; the
  estimate is printed per theme.
- `_fixtures/schema-3.orbdesign`: a picture arm; the migration runner opens schema 1, 2 and 3.

## 9. Bench (greg, on an orb)

1. Send the *F1 sweep 960* design (a 960 × 960 picture, pivot at its centre): the picture turns
   about the glass centre, no wobble, at the editor's period; the reading's fps against the
   log's `stage %u fps`.
2. Send *F1 gear hand* (an off-centre pivot, Orb Studio's most common arm shape, with hub):
   the gear stays on the centre all the way round.
3. An existing flights theme re-sent after the update: looks as before.

## Owner questions

1. **Fit by the picture's own size, not by length.** The clock fits a hand picture so its tip
   lands on the Length; the flights picture keeps its own size (fitted into the glass) and
   *Fit to the outer ring* does the clock's fit on a press. Recommendation: keep it — it is
   what Orb Studio's 992 arms were drawn for, so they import exactly, and the press gives the
   clock's behaviour when wanted.
2. **Arms longer than the ring.** Length now reaches 125 % (the glass edge), so an Orb Studio
   drawn arm of 210-233 px keeps its length; it crosses the bezel ticks. Recommendation: keep.
3. **A slow arm is said, not refused.** A dial-sized opaque picture prices at about 2-3 fps; the
   bake ships it and the Arm step says so in the warning colour. Recommendation: keep (refusing
   would block imports); revisit if the bench shows the planes stutter under a big arm.
