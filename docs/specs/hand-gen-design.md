# hand-gen — the clock editor's hand generator (owner, 2026-11-21)

greg promised Zion "the hand generator in the theme editor": a drawn hand whose **shape is
the author's numbers**, not one of the 24 fixed silhouettes in `HAND_STYLES`. Orb Studio
themes carried into the clock (the Z1 converter) lose exactly this today: Z1 reports "dropped:
the tail, edge, shadow" and approximates the colour as the nearest named finish. This design
closes that gap in the clock editor (`apps/clock/editor`), drawn by the clock's own engine
(`watch-engine.js`), and baked by the same rows every drawn hand already bakes to. **No OS
change and no new internal RAM**: a generated hand is a hand row (class 8) like any other.

Status: **spec for review.** Step 0 (free colour + outline) is already committed on
`clock-art`; steps 1-4 wait for this to be approved.

## Reference, not source

Orb Studio's `app/src/lib/theme-forge.ts` (`HandStyle`, ~line 114; the bake's `bakeHand`
~6282) was read to learn **which controls its authors have**, so a carried theme loses
nothing. No code, structure or wording is taken from it (its licence is unknown); the geometry
below is written for the clock's engine, in its style (paths drawn about the pivot, `handParts`
answering `{ Pp, cut, span }`), and Z1 maps Studio's fields onto these.

## What a hand can already say (no change)

| Studio control | clock today |
|---|---|
| length, width at the pivot | `length`, `width` (px) |
| mount point | `host` + `angle`/`dist` |
| image hand, pivot, scale | `art`, `pivotX`/`pivotY`, `zoom`, `rot0` |
| free colour | **`color`** (hex; `'none'` = hollow) — step 0, committed |
| outline (edge colour/width) | **`outline: { width, color }`** — step 0, committed (outside ring) |
| shadow (one light for the dial) | theme-wide `cfg.shAngle/shDist/shBlur/shOp` (black only) |

## What is added

### 1. `style: 'gen'` and its shape, `hc.gen`

A new entry in `HAND_STYLES`, **"Generated"**, whose silhouette is built from one object on
the hand comp. Every field is optional; an absent field takes the default in brackets, and a
hand without `style: 'gen'` never reads `gen` (canon deletes it).

```
gen: {
  tipW,        // px across at the point                       [0.4 x width]
  tail,        // px the counterweight runs behind the pivot   [0.16 x length; 0 = none]
  tailW,       // px across at the counterweight's end         [tipW]
  straight,    // true: one straight taper tail-end -> point;   [false: widest at the pivot]
               //   width is then derived and not read
  round,       // 0..1, how round both ends are (0 square, 1 half-circle)  [1]
  weight: {    // a balance weight; absent = none
    shape,     // 'round' | 'square' | 'diamond'               ['round']
    r,         // px, its radius (half-diagonal for diamond)   [1.6 x width]
    at         // px from the pivot, + toward the point, - along the tail  [-tail]
  },
  hollow       // 0..0.9: a copy of the blade narrowed by this fraction is cut out (a
               //   skeleton/frame hand); the weight stays solid    [0]
}
```

Geometry (engine, `handParts('gen', …)`): the blade is a closed path from the tail end
(`+tail`, half-width `tailW/2`) through the pivot (half-width `width/2`, or on the straight
line when `straight`) to the point (`-length`, half-width `tipW/2`), each end closed by an arc
whose bulge is `round x half-width` (0 = flat end). The weight is a second path in `Pp`. The
hollow cut is the same blade path with every half-width scaled by `(1 - hollow)` and the ends
pulled in by the outline of the frame, in `cut`, so lume, the dark edge, the outline and the
bake's silhouette all already handle it (they walk `Pp` and `cut`). `span` (the sprite's
half-width) is the largest of the half-widths and the weight's radius.

Finish, shading (`flat`), lume, colour and outline apply to a generated hand exactly as to
any drawn hand: it is a drawn hand whose parts list came from numbers.

### 2. Edge: centred or outside

Studio strokes its edge **centred** on the silhouette (half in, half out); step 0's outline
rings the hand **outside** it. Both are real looks, so `outline.at: 'mid' | 'out'` (absent =
`'mid'`, ruled 2026-11-21). `'mid'` strokes `Pp` and `cut` at `width`, over the body.

### 3. Glow — not promised

Glow around the hands is not on the Clock Bench list (bigger hand images turned every frame, against the frame rate): not built.

### 4. Shadow colour

The dial's one light already casts every hand's shadow as its own twin row (`handShadow`,
`handRows3`'s `shadows`), in black. `cfg.shColor` (hex, absent = black) colours that twin's
silhouette. Theme-wide, as the light is.

## Drawn identically on screen and in the bake

Nothing above is drawn outside `handSprite` / `handParts`, and the bake takes `h.sp` (the
same canvas the stage composes) for its rows, so the one sprite serves both. `bake-parity.js`
gains a case per feature (a `gen` hand with a tail and a round weight, a straight railway bar
with a disc at 3/4, a hollow frame, a `'mid'` edge, a coloured shadow) and each must
pass the same tolerances as the drawn and picture hands.

## PSRAM: trimmed like a picture hand

A generated hand's row (and any hand with an `outline` or drawn hollow) goes through `trimArt3`: its
plane is cut to the visible texels plus 1 px with the pivot carried in, exactly as a picture
hand. Today's drawn hands (no `gen`, `outline`, hollow colour) are **not** trimmed, so every existing
bake, the shelf's Skeleton included, stays byte-identical (proven by re-baking Skeleton and
comparing geometry and art regions, as step 0 did).

## Schema

`apps/README.md` ("Theme designs, schemas and migrations") says any change to what a design
holds raises the schema; the clock's own ruling (clock-logic.js above `DESIGN_MIGRATE`) lets a
new field whose absence is the old behaviour ride without a step. A **schema-2 editor opening a
generated hand would draw its template silhouette silently** — the plausible-wrong look this
branch exists to end — so the clock goes to **schema 3** with one pure identity step
`DESIGN_MIGRATE[2]` (a schema-2 design is a schema-3 design unchanged), `editor.json`
`schema: 3`, `clock-host.js` `schema: 3` and `migrate: { 1, 2 }`. Older editors then refuse a
schema-3 design in words. The fixtures `schema-1` and `schema-2` already exist; the build
needs no new one until schema 4. Step 0's `color`/`outline` land under schema 3 too (nothing is
released between them).


**Schema 3 stays open until this round is in (greg, 2026-11-22).** Schema 3 is needed for the
new elements, but it is not locked yet: no `schema-3.orbdesign` fixture is saved and
`migrateHandGen` is not frozen, so every addition of this round (the hand generator, the band,
the text work) lands in schema 3 rather than forcing a schema 4 each. Until it is locked, a
schema-3 design written by Z1 or the site may need writing again if a field changes, and
nothing of schema 3 is released.

**Locking schema 3** (when the round's features are in) means:
1. saving the editor's current design as `apps/clock/editor/_fixtures/schema-3.orbdesign`
   (`orbsdk.py check-migrations --save-current`) and committing it;
2. freezing `migrateHandGen` (the 2 -> 3 step), never edited again;
3. from then on, any change to what a design holds raises the schema to 4 with one pure step,
   as `apps/README.md` says;
4. releasing the clock with schema 3, so the site's migration check and Z1 can rely on the
   fields from then on.

## The editor

The hand pane's Look section: Style gains "Generated"; choosing it opens a **Shape** fold
with Tip width, Tail, Tail end width, Straight taper, End round, Weight (shape, size, where),
Hollow; Look keeps Colour (with None) and Outline (width, colour, Centred/Outside). The Light section gains Shadow colour. Every row is a kit row (`Rg`,
`Sl`, `Ch`, `Co`) like the rest of the pane; resetting the hand set clears all of them.

## Steps

0. **Colour + outline** (committed, `clock-art`): `color`, `outline {width,color}`, pane rows,
   canon, engine checks, `styled` and `styled-sub` parity cases. Shelf byte-identical.
1. **Schema 3** and `style: 'gen'` + `gen` (geometry, canon, defaults), engine checks on the
   paths and the sprite span; parity cases for a tailed/weighted, a railway and a hollow hand.
2. **Edge `at`, shadow colour**; parity cases.
3. **Trim** generated/outlined hand rows; parity's trim check widened to them; Skeleton
   re-bake byte-identical (geometry + art regions).
4. **The pane** (Shape fold, Shadow colour), flow-test coverage that every new field is
   reachable, and the README row for the parity cases.

Gates per step: `make check-editor` (with `bake-parity.js`), `make check-apps` (clock repacked;
no further version bump — v1.8.4 is unreleased), and at the end `make check-host`, `check-hub`,
`idf.py build`.

## Owner rulings (greg, 2026-11-21)

1. **Outline position matches Orb Studio:** the default `outline.at` is centred (`'mid'`), the
   edge half inside and half outside the silhouette; `'out'` (step 0's ring) is the option. No
   design was released with step 0's default, so nothing carried changes look.
2. **Glow is not promised** (the Clock Bench list, 2026-11-21): not built at all.
3. **Shadow colour: yes,** dial-wide `cfg.shColor`, recolouring the existing twin shadow rows:
   no row added, no plane resized (parity output confirms the sizes equal black's).

Standing rule for this work: only features that are meaningful, not disruptive to performance
and worth having. Every feature's bake cost (its hand row's plane against today's drawn hand of
the same length) is reported, and anything that grows a plane or adds per-frame work is flagged.
None of these features adds per-frame work on the orb: each is drawn into the hand's own plane
at bake time, and the orb turns that plane exactly as it turns any hand row.

## Bench steps (for a later kit's BENCH.md)

- **Outlined small-dial hand (greg, 2026-11-22):** an outlined small-dial hand grows its row
  (Skeleton's seconds 16x98 = 4,704 B -> 20x102 = 6,120 B with a 2.5 px outline). On the orb,
  measure the dial's frame time (mean, p95, the fps it holds) with Skeleton's small-dial seconds
  outlined against the same design without the outline, seconds sweeping, 60 s after a 10 s
  settle. Acceptable if the fps holds and p95 moves less than 5%.
