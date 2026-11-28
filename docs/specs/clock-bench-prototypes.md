# Clock bench prototypes: the time as digits, CRT lines, photo glare (2026-11-22)

The Clock Bench page's "if a test passes" list: three prototypes, each built so a bench design
can carry it, each with its bench steps. Nothing here is called reasonable until the orb's
numbers are in. **Pass, for every step: the fps holds and p95 frame time moves less than 5%
against the step's reference design.** Measure each design for 60 s on the glass after a 10 s
settle: frame time (mean, p95), the fps it holds, and free PSRAM with the theme's art arena.
Also judge its look on the round glass.

The bench designs are in `apps/clock/editor/_selftest/bench/`, written by
`make_bench_designs.js` (checked current). Bake each one like any design: the hub's Rebake, or
`node bake-parity.js --design bench/<name>.orbdesign --out <dir>`. Every one bakes, matches the
editor's own picture through `bake-parity.js`, and is accepted by the shipped reader
(`orb_clock3.c`).

## 1. The time as digits

**Vehicle: four digit images (timeDigits), with the glyph label as the comparison.** A
date-words flare with `timeDigits: true` bakes `%H`, `%I`, `%M` and `%S` as fixed sets of digit
images, just like a date's digits. The clock app already picks a cell's frame when its value
changes (`clk_text.h` picks; `comp_value` and `digit_of` read hours, minutes and seconds). So
`%H:%M` is four cells of 3 + 10 + 6 + 10 images.

Why images rather than the glyph label:
- The images carry the dial's own print: its finish (applied, engraved, raised), its band and a
  glow.
- Their layout cannot shift: each digit has its own cell, as on a wheel.
- A glyph label is coverage in one colour.

The cost is a little more storage. Neither path adds per-frame work: a picked frame changes once
a minute (a units cell) and a label recomposes once a minute.

The floor: the flag has been writable only in design JSON. As of v1.9.2-ED the panel offers the
door — a date-words line whose format names a time gets one row, **Time as digits** /
**As words**, that writes the same `timeDigits` field `make_bench_designs.js` has been writing by
hand, and the row that counts a baked line's images counts the time's cells with it.
`proto-digits-control` is `proto-digits-images` made through that row, for the bench to hold the
two paths to the same bytes.

| design | rows | art bank | delta vs text-0-plain (1,153,522 B) |
|---|---|---|---|
| proto-digits-images (`%H:%M`, size 16, on a band) | 4 cells: 3x18x23, 10x19x23, 6x19x23, 10x19x23 = 37,812 B | 1,191,682 B | +38,160 B |
| proto-digits-label (the same as a glyph label) | font 23x43, 10,879 B + label 94x45, no panel (an empty frame; a 12,690 B PSRAM plane at runtime) | 1,164,226 B | +10,704 B |

Bench steps:
- **(1a)** `proto-digits-images` against `text-0-plain`, then `proto-digits-label` against
  `text-0-plain`.
- **(1b)** Seconds: `proto-digits-seconds` (`%H:%M:%S` with timeDigits: 6 cells; the units cell
  flips every second) against `text-a-seconds` (the glyph label written every second). This shows
  which vehicle a seconds display should use.

## 2. CRT screen lines

`design.crt { strength 0-1, spacing 2-8 px, weight 0.5-3 px }` draws dark lines across the dial
into the **glass layer**, the plane the orb already draws over everything each frame. It adds no
row and no per-frame work: the glass row's plane is the same 466 px masked disc (515,604 B) with
or without the lines.

| design | glass row | art bank | theme file |
|---|---|---|---|
| proto-0-glass (Sectional, domed glass) | 515,604 B | 1,160,501 B | 1,166,774 B |
| proto-crt (+ lines: 0.35, 3 px, 1 px) | 515,604 B | 1,165,307 B (+4,806: the preview row compresses differently) | 1,171,631 B |

A dial with neither glass nor case could gain a glass row it did not have; the pane says so. In
practice the clock bakes a glass row whenever the case or the opening ring draws anything
(Sectional, glass 'none', has one).

Bench step **(2)**: `proto-crt` against `proto-0-glass`. Also judge the lines' look on the round
glass (beat against the panel's own rows, moiré near the rim).

## 3. Glare from a photo

> **v1.9.5 (owner, 2026-11-27): built.** The prototype is the clock's **Glass overlay** (Layers ->
> Glass: None, the stock overlays, your own picture; its numbers in Fine-tune), design schema 5:
> `design.glare { art, mode light | asis, opacity, scale, rotate, x, y }` draws Orb Studio's own
> overlay (theme-forge.ts drawOverlay): cover-fitted to the 466 px screen times `scale`, turned and
> moved, `light` being Orb Studio's Light only. The CRT lines run from the top of the screen to its
> edge, under the overlay. The 4 -> 5 step keeps a schema-4 design's pixels (white light as `luma`,
> the 442 px cover, the 221 px edge, the lines' phase). The stock overlays (Orb Studio's glare and
> two cracked-glass photos) shipped as the runtime `stock@1` until schema 6, which replaced them with
> looks drawn in code (`design.glare.gen` room, cracked, cracked-top with a `seed`; watch-engine.js
> GLASS_GEN) and turns a design wearing a photo into its look (clock-logic.js migrateGlassDrawn; the
> site's half is docs/specs/glass-drawn-site.md). What follows is the prototype as the v1.9.2 bench
> measured it.

`design.glare { art, mode light | asis, opacity }` cover-fits a photo to the dial in the
**glass layer**:
- 'light' uses only the photo's brightness, as white light (alpha from its luminance);
- 'asis' uses the photo itself at the given opacity.

As with CRT lines, the glass row is the same plane, so there is no new row and no per-frame
work. **Storage:** PSRAM is unchanged (the glass plane is the same size). The photo travels in
the theme's design (the design blob in the .orbtheme, not its art region), so the theme file
grows by the photo's own bytes: the bench's synthetic 233 px window-light picture adds about
3 KB, a real photo adds its JPEG or PNG size.

| design | glass row | art bank | theme file |
|---|---|---|---|
| proto-0-glass | 515,604 B | 1,160,501 B | 1,166,774 B |
| proto-glare-light (0.45) | 515,604 B | 1,162,109 B | 1,177,570 B |
| proto-glare-asis (0.35) | 515,604 B | 1,159,022 B | 1,174,482 B |

Bench step **(3)**: `proto-glare-light` and `proto-glare-asis` against `proto-0-glass`. Also judge
the look: glare lies over the hands too, as glass does.
