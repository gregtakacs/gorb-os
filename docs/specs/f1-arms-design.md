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
the end. Where this section differs from the first draft (commit 896602aa) the build taught it:
the pivot finder, the smoothing of a picture arm (§5), the estimate on estimate4's own geometry
(§6), and the converter's inputs (§7).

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
- **The pivot** (`null`) is found: a square picture (sides within 10 %) is a dial-sized sweep
  drawn about its centre, and takes the centre; any other is a hand, and a hand turns on its
  boss, the widest part across it — along the picture's long side each line's ink (alpha ≥ 40) is
  measured across, the run of lines within a tenth of the widest about the widest is the boss,
  and its middle is the pivot. (The clock's rule, the ink's centroid, was tried first: on a hand
  with a long blade it lands mid-blade, and the hand wobbles.) The step sets it by click or drag
  on the picture, or by **Pivot at the centre**, **Pivot at the foot** (bottom centre: a hand
  drawn pointing up) and **Find the pivot** (back to found). The pivot is in the picture's own
  px whatever size the picture is drawn at.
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
  note (its size, the size it is on the glass, its reach against the ring's 184); **Pivot** (the
  clock's 112 px click-or-drag canvas: the picture on a checker, a cross on the pivot) and its
  numbers (*found* when found); chips *Pivot at the centre*, *Pivot at the foot*, *Find the
  pivot*; **Facing** (0..359°) with *−15°*, *+15°*, *Facing to 12*; **Size** (zoom, 0.1..3) with
  *Fit to the outer ring* and *Back to the drawn arm*; **Cut out** (*Keep the background*, *A
  white background*, *A black background*). Row hints ride the labels as tips (`W.label`).
- **Tail and halo** (a picture: **Tail**): Tail, Tail colour, **Tail strength**, Halo (not for a
  picture).
- **Hub**: Hub (*On the pivot* / *None*), Colour, Size, Glow, Glow colour.
- **Shadow**: as before.
- **On the orb** (a reading, every kind): *about N fps* from §6's estimate, *about N fps, under
  the arm's 20* when it cannot hold the arm's rate; its hover says the restored and walked kpx,
  the frame's ms and what it priced. Worked out a quarter second after the arm last changed.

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
  period`, `pivot_x/y` the sprite's pivot, `order` 1 or 3 — the row `main.c` already reads. A
  picture arm's row also carries **EF_SMOOTH** (bilinear): a picture's detail shimmers when it is
  turned nearest. A drawn arm's row carries nothing new (its bytes are schema 2's).
- A picture arm with no picture is refused at Send with the words *Pick your arm picture on
  the Arm step first* (as a custom plane family with no picture is).
- `bake()` answers `armCost` beside `est` (no bytes change).

## 5. The firmware

**No change.** `main.c` already finds the arm row at slot 0 and turns it every frame about the
row's pivot (`orb_stage_pose(s_arm, angle, 0, 0)`, `angle = (now % period) · 3600 / period`); the
stage rotates any aux row about its `pivot_x/y`, and samples it bilinear when the row carries
EF_SMOOTH (`orb_stage.c` clk_row_desc: `d->smooth` for an aux row with the bit; `orb_gfx.c`'s 2×2
path). The stage bake itself sets no EF_SMOOTH (only `bakeClock3` does), so a drawn flights arm
is turned nearest, as it always was, and a picture arm asks for the filter on its own row (§4).
A picture arm is that row with other pixels: the tail, the hub and the shadow are in its pixels,
so they turn with it at no extra draw.

## 6. What it costs: the frame estimate

The arm re-poses every frame, so its cost is the frame's floor. `FlightsBake.armCost(d)` prices
the very sprite the bake ships with the clock's estimator (estimate4, app-platform-plan §49.15),
on **estimate4's own row geometry**, which the baker now hands out as `GorbBake.geom4`
(`inkStrips4`, `spans4`, `segNew4`, `segAdd4`, `segPieces4`; exported, not changed):

    frame_ms = R · restored_kpx + W · walk_kpx + AA · walk_kpx (smoothed rows only) + FIXED
             = 0.744 · restored + 0.507 · walk (+ 1.277 · walk for a picture arm) + 7.2

- *restored*: per screen row, the set (one span less its widest gap ≥ `GAP_MIN`) of the arm's
  spans at the old pose and the new one, each span the padded quad of an 8-row ink strip as
  `orb_gfx.c` marks it; *walk*: the new pose's spans inside it. Averaged over 12 poses round the
  dial, as estimate4 does.
- The step between poses is the arm's own: `360 / (period × H)` degrees at grid rate `H`. A
  clock's seconds sweep is the case `period = 60` (`6 / H`), and there the two agree: on every
  bake of `bake_check.py` the arm's price at a 60 s turn is estimate4's on the same bytes to
  within 3 % (the arm is priced off the canvas, estimate4 off the stored alpha).
- A rate `H` on the 60 Hz grid (20, 15, 12, 10, 7.5, 6, 5, 4) holds when
  `frame_ms × 1.15 + 20 ≤ floor(60 / H) × 16.94` (estimate4's `need4`); the answer is the
  fastest that holds up to the arm's 20 fps.
- It prices **the arm alone**: the planes re-pose a few pixels a second and add to it; the plate
  and the words do not move. The Render step's verdict (`OrbTheme.pace`, frames diffed in the
  host) is the host's and stays as it is: it prices changed pixels without the bilinear term,
  so it reads a picture arm faster than this (the gear hand: 15 there, 12 here); the Arm step's
  reading is the honest one. (Named, not changed: the host is every app's; see §6.1.)

**The cap** is the glass: a picture's ink further than 233 px from its pivot is cut (it never
shows), so a sprite is at most 466 × 466 plus its shadow; nothing refuses a slow arm (owner
question 3).

Numbers (headless Chrome, `bake_check.py` on this branch; an 8 s turn unless named):

| arm | sprite (px) | frame | holds |
|---|---|---|---|
| Modern start (wedge, 30° tail, halo 3) | 114 × 199 | 22.7 ms | 20 fps |
| Paper start (needle) / Brass start (pointer) / Blank (line) | 36 × 230 / 36 × 228 / 16 × 196 | 13.1 / 14.0 / 10.6 ms | 20 fps |
| wedge, 40° tail, hub with glow, width 5, length 120 % | 167 × 243 | 36.3 ms | 15 fps |
| **picture: the 960 × 960 sweep** (a 48° fan to 440 px, pivot at its centre; reach 213 px on the glass) | 162 × 224 | 70.3 ms | 10 fps |
| the same sweep drawn at 2000 × 2000 | 163 × 225 | 70.4 ms | 10 fps |
| picture: gear hand 100 × 300, hub, shadow | 74 × 294 | 42.3 ms | 12 fps |
| picture: hand on white JPEG, cut, 30° tail | 118 × 249 | 57.3 ms | 10 fps |
| picture: gear hand turned 90°, size 0.6, 4 s turn | 174 × 40 | 20.0 ms | 20 fps |
| Orb Studio's own, baked (local renders): the brass gear hand 86 × 272 (652 themes) | — | 39.3 ms | 15 fps |
| … the blue gear hand 84 × 278 / the hubbed line 105 × 119 | — | 37.9 / 18.4 ms | 15 / 20 fps |
| … the textured cone 296 × 277 (72 themes) | — | 156.2 ms | 5 fps |
| a dial-sized opaque picture (466 × 466, smoothed) | 466 × 466 | > 250 ms | ≤ 4 fps |

The 960 × 960 picture in the design's acceptance is fitted to 466 (0.485), trimmed to its ink and
turned at about 10 fps; a turn of 8 s at 10 fps steps 4.5° a frame (17 px at its tip). Orb
Studio's own note on the same kind of art measured 240-458 ms frames before it trimmed: a
trimmed sprite is the whole of what can be done without changing the compositor.

### 6.1 Known limitation: the header and the Arm step can give two rates

The owner ruled (B23, 2026-11-23): leave it for later and document it. This is tracked as
[B4 in the bug ledger](../bugs.md#b4-the-editors-header-fps-can-disagree-with-the-flights-arm-step).

- **What the owner sees.** For the picture gear hand (100 × 300, hub, shadow, 8 s turn), the
  editor's header reads *Fits · 15 fps* and the Arm step's *On the orb* row reads *about 12 fps*.
  The Arm step's number is the one to trust: it prices the sprite the bake ships, with the
  smoothing cost included.
- **Why they differ.** Each uses a different model:
  - The header (`OrbTheme.fit`, with its rate from `OrbTheme.pace` in
    `theme@1/measure.js`) diffs preview frames in the host. It prices restored and walked kpx
    with estimate4's fit, `0.744 · restored + 0.507 · walk + 7.2`, and has no smoothing term.
  - `FlightsBake.armCost` adds `1.277 · walk` for each smoothed (bilinear) row. That puts the
    gear hand at 42.3 ms a frame, which holds 12 fps and not 15.
  - So the header reads a smoothed picture arm as faster than it is, and the gap grows with
    the walked kpx: the bigger the picture, the bigger the gap.
  - Drawn arms (wedge, line, needle) are not smoothed, so the term the header leaves out is
    zero for them.
- **What the bake does.** Nothing changes. Neither number gates or refuses the bake (owner
  question 3), so the only cost is a header that promises more than the orb gives.
- **The follow-up.** Let an app's own model stand in for the sampled pace in the host. Today the
  host's sampled rate replaces any `pace` the app's `fit(d, view)` returns (`host@1/host.js`,
  where the verdict is asked). It could keep the app's model instead (for flights, `armCost`'s
  rate when it is the slower one). The header
  would then say what the Arm step says. This is a host change, and the host serves every app,
  so it needs its own slice with its own tests: the measure and host suites, plus a check that
  the gear hand reads 12 in both places. It is not part of F1 or v1.9.0.

## 7. The Orb Studio converter (for the importer in orb-os-net)

`orb-os-net src/lib/orb-studio-flights.ts` converts a theme's `radar` section (its own fields,
`StudioTheme.radar`, and the pictures the run spilled) when Orb Studio's `touchedScreens` says it
differs (design §15.6). Today it drops the sweep picture (`dropped: the sweep picture (the image
arm is slice F1)`). With F1 it emits, on the schema-3 flights design (`doc.schema = 3`):

| Orb Studio `radar` | flights `d.arm` |
|---|---|
| `sweepOn === false` | `kind: 'none'` (as today) |
| `sweepImage` a picture the run decoded | `kind: 'picture'`, and the rows below; `tail: 0`, `halo: 0` (Orb Studio draws no fan with a picture) |
| … the picture (W × H) | `picture.image`: its PNG as a `data:image/png;base64,…` URL. Larger than 1024 px: drawn down to 1024 on its longer side first, and the pivot below scaled with it (the editor's own upload does the same; past 466 the fit makes the rest moot) |
| … `sweepPivotX`, `sweepPivotY` | `picture.pivot = [x, y]` in the PNG's px: `x = sweepPivotX ≥ 0 ? sweepPivotX : W / 2`, `y = sweepPivotY ≥ 0 ? sweepPivotY : H` (Orb Studio's bottom-centre default), each times `W / sweepImageW` (`H / sweepImageH`) when the recorded size differs from the PNG's. When `sweepImageW` is 0 (a theme from before Orb Studio measured, whose pivot it discards and re-guesses itself): `pivot: null`, the editor finds it |
| … `sweepScale` | `picture.zoom = clamp(sweepScale, 0.1, 3)`: both fit the longer side into 466 without enlarging, then multiply, so the size is the same (0.05..0.1 is lifted to 0.1, noted) |
| … `sweepBaselineDeg` | `picture.turn = (360 − round(sweepBaselineDeg)) mod 360` (Orb Studio turns the picture back by its baseline; `turn` is clockwise) |
| … `sweepBlend` | `picture.cut`: `'multiply'` → `'white'`, `'screen'` → `'black'`, `'normal'` → `'none'`; a key other than none is noted as approximated (the two keys' thresholds differ) |
| drawn, `sweepTrailDeg > 0` | `kind: 'wedge'`, `tail = round(sweepTrailDeg)` (0..90), `colour = tailColour = sweep`, `lead = sweepLeadColor` (the trail is Orb Studio's `sweep` colour; today's converter paints the tail in the lead's colour when the lead is changed, which F1's mapping corrects) |
| drawn, `sweepTrailDeg = 0` | `kind: 'line'`, `colour = lead = sweepLeadColor`, `tail = 0` |
| … `sweepOpacity` (0..1) | `strength = clamp(round(sweepOpacity × 0.7, 2), 0.1, 1)`: Orb Studio's default 0.6 is the flights default 0.42 |
| … `sweepLeadWidth` (px) | `width = clamp(sweepLeadWidth, 1, 12)` |
| … `sweepLength` (px, 0..233) | `length = clamp(sweepLength / 184, 0.5, 1.25)` (184: the flights outer ring; was clamped to 1 before F1) |
| drawn, `halo` | `0` |
| `sweepSpeed` (deg/s) | `period = clamp(round(360 / sweepSpeed), 2, 30)` (as today) |
| `sweepHubOn`, `sweepHubColor`, `sweepHubSize`, `sweepHubGlow`, `sweepHubGlowColor` | `hub = { on: sweepHubOn === true, colour: sweepHubColor, size: clamp(sweepHubSize, 1, 40), glow: clamp(sweepHubGlow, 0, 30), glowColour: sweepHubGlowColor }`, colours `'#RRGGBB'` upper case; the hub is drawn on a picture arm too, as in Orb Studio |
| `layerOrder`: 0 (sweep) after 1 (aircraft) | `layer: 'over'`, else `'under'` |
| `sweepTrailSteps`, `sweepTrailWidth` | dropped, noted: the flights tail is a smooth filled wedge |

`shadow` takes the preset's value (off). The emitted design passes the editor's `checkDesign`
(a picture must be a `data:image/` URL, a pivot two numbers) and bakes through the editor (§15's
"through the real editors"). A theme whose arm then prices under 10 fps (the cone family) is
worth a line in the report: *the arm turns at about N fps on the orb* (`FlightsBake.armCost`).

## 8. Tests

- `apps/flights/editor/_selftest/headless-arm.test.js` (node, in `make check-editor`, 63
  checks): the migration (adds, idempotent, schema-1 → 3 through both steps, the editor's
  steps), the arm SVG of 32 starts and variants against `arm-svg-before.json` (captured at
  c28fc135) as built and as saved at schema 2 and migrated, the hub/strength/width/length SVG,
  the fit, the pivot finder and the cut, the cost model (fixed frame, AA term, step, grid rule,
  a ring's gap), and the Arm step drawn through the real field kit: every label, note and choice
  a flights words entry, no key missing, no entry unused; and, drawn through `S.Fields`, no glyph
  standing alone outside the hover marker and no marker on a row without a label. The marker
  itself (`studio@1/studio.css` `.st-tip`) is now drawn, an i in a ring, with its ⓘ set at size
  0: a page whose fonts carry no U+24D8 (the gate image's Chromium) drew it as a box, and
  `.st-row>label>span` put it on a line of its own. Kit-wide, pre-existing on c28fc135.
- `_selftest/bake.html` + `bake_check.py` (Chrome): picture-arm variants (the 960 × 960 sweep,
  a hand with its pivot off-centre, a picture with a tail, hub and shadow, a cut-out JPEG, an
  Orb Studio style import) bake, read back through `orbbundle`/`theme_schema`, project under the
  flights slug, their arm row is the measured sprite with its pivot on the glass centre and the
  picture's pivot texel ink (the sweep's light hub dot, at 960 and at 2000 px), a picture arm
  row smoothed and a drawn one not; the price is printed per theme and held to estimate4's at a
  60 s turn; a picture arm with no picture is refused. 46 themes.
- The cross-version bake: the 38 designs of c28fc135's `bake.html`, baked by that commit and by
  this branch (each saved as schema 2 and migrated), with one design document, serial and bake
  time, in one Chrome: all 38 bundles byte-identical.
- `_fixtures/schema-3.orbdesign`: a picture arm (a gear hand, hub on); `_runner/migrate.js
  --bake` opens schema 1, 2 and 3 to 3, stable, and bakes all three.

## 9. Bench (greg, on an orb)

1. Send the *F1 sweep 960* design (a 960 × 960 picture, pivot at its centre): the picture turns
   about the glass centre, no wobble, at the editor's period; the Arm step's *about 10 fps*
   against what the glass holds (the log's per-second frame line).
2. Send *F1 gear hand* (the `schema-3` fixture: an off-centre pivot, hub on): the gear stays on
   the centre all the way round; the edges look smooth (bilinear) while it turns.
3. An imported cone sweep (the 296 × 277 Orb Studio arm, ~5 fps estimated): is it acceptable on
   the glass, and do the planes still move evenly under it? (owner questions 3 and 4)
4. An existing flights theme re-sent after the update: looks and runs as before.

## Owner questions

1. **Fit by the picture's own size, not by length.** The clock fits a hand picture so its tip
   lands on the Length; the flights picture keeps its own size (fitted into the glass) and
   *Fit to the outer ring* does the clock's fit on a press. Recommendation: keep it — it is
   what Orb Studio's 992 arms were drawn for, so they import at exactly the size their owners
   saw, and the press gives the clock's behaviour when wanted.
2. **Arms longer than the ring.** Length now reaches 125 % (the glass edge), so an Orb Studio
   drawn arm of 210-233 px keeps its length; it crosses the bezel ticks. Orb Studio's picture arms
   reach 229 px too. Recommendation: keep.
3. **A slow arm is said, not refused.** The 72 cone-sweep themes price at about 5 fps, a
   dial-sized opaque picture at 2-4. The bake ships it and the Arm step says so. Recommendation:
   keep (refusing would block imports); bench the cone (§9) and decide from the glass.
4. **Smoothing a picture arm.** Bilinear costs 1.277 ms per walked kpx: the cone would price
   about 100 ms nearest against 156 smoothed. Recommendation: smoothed (a turned photograph
   shimmers nearest); if the cone's bench is too slow, offer nearest as a choice rather than
   change the default.
5. **Two rates on screen.** The header's verdict (the host's frame-diff pace) says 15 fps for
   the gear hand where the Arm step's estimate says 12. Recommendation: a follow-up that lets an
   app's own model stand in for the sampled pace in the host (`fit().pace` is overwritten today),
   for every app; not in this slice. **Ruled (B23, 2026-11-23):** later; documented as a known
   limitation (§6.1) and tracked as bug-ledger B4.
