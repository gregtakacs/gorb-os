# clock-text: words on a band, the date in words, and any date format (owner, 2026-11-21/22)

**Status: spec for review, revised on greg's ruling of 2026-11-22. Nothing here is built yet.**

The clock's words have two paths, chosen per text by what it shows:

- **Fixed sets** (Aviator's date banner, a weekday, a month) use **per-value images**, baked
  once, decomposed into digits where that shrinks them.
- **Arbitrary date formats** (Orb Studio's strftime-style formatter, any string a theme
  builds) use **glyphs**: the bake ships a glyph set and the orb composes the string when its
  value changes, straight or along an arc.

Both sit on **a band**: a coloured backing with corners and alignment (the Clock Bench list's
"Words on a band"). Neither path does work per frame on the orb. greg's rule holds: only
meaningful features, not disruptive to performance, worth having.

## 1. Orb Studio's text, as reference (read only, nothing copied)

Every Studio text control (banner, credit, titles) carries the same fields:

- **What it shows:** a strftime format, so the time, date, weekday, month, year, AM/PM or any
  static words. Studio's firmware formats the string and draws it at runtime.
- **Look:** a converted typeface, weight, size, colour, an optional glow, ALL CAPS, and
  alignment (left, centre or right).
- **Backing:** a colour, its opacity and a corner radius. It is straight only.
- **Curve:** a radius and an angle clockwise from 12.

## 2. What gorb-os already has

- **Clock editor flares** (`watch-engine.js`):
  - `text` and `arctext` (static words, baked into the plate).
  - `datetext` (date words with a format, e.g. `ddd DD MMM`): drawn on screen, but **the bake
    refuses it** (`compPlan3`: "printing it needs the glyph fields no element row holds").
  - A straight backing (`bg`, `bgShape` rect/rounded/pill/circle, `bgW/bgH`, `bgX/bgY`), with
    no free corner radius and no alignment; none on `arctext`.
- **Value rows:** a `window` comp shows the date (31 plates), weekday (7) or month (12), one
  image per value, chosen by the orb when the value changes.
  - Rows already read a **digit** of a value (`digit` column: units, tens, hundreds; the clock
    app's `digit_of`), as wheels do.
- **Theme text** (`docs/theme-text-plan.md`, OS since 2026-11-04):
  - A **font** is a TEXT row whose frames are its glyph cells (A8, coloured live, sparse
    sets allowed).
  - A **label** is an AUX row of shape and source `text`, with its own panel (fill, border,
    corner), padding and alignment.
  - The stage composes a label into a row-owned **PSRAM** plane only when its string or tone
    changes (`orb_stage_text` from the app; `orb_label_compose`, host-tested by
    `host_label_test.py`).
  - Labels are **straight**, and the app supplies the string. The E4 "string table" (a
    format the app reads from the theme) was planned and not built.

**Aviator check:** its curved date banner cannot be expressed today. There are no curved date
words, and straight date words do not bake.

## 3. The band (every text; plate paint, no orb cost)

- **Straight words** (`text`, `datetext`, and a label's panel): add `bgR` (corner radius,
  0..40 px) and `align` (start, centre, end about the flare's point).
- **Curved words:** an **arc band**, an annulus sector behind the line. Its radii are the glyph
  band plus a pad, its span is the line's arc plus a pad, and `bgR` rounds its ends.
  - The editor draws it into the plate for static words, per-value tiles and glyph labels
    alike.
  - A glyph label's own panel is therefore clear, and a clear panel ships as **no panel**: an
    empty frame (0x0, 0 B) in the label row's place (greg, 2026-11-22: pure PSRAM saved). The
    reader flags the row (`CLK_FLAG_LABEL_CLEAR`) and the stage composes the line onto a
    cleared plane, the same pixels a clear panel gave. A theme whose label carries a panel
    (another app's, or a clock theme baked before) still ships and draws it.
- **Orb cost:** none per frame. The band is pixels of a plane that already exists (the plate).

## 4. Fixed sets: per-value images, digits where they shrink

A text whose every token comes from a small fixed domain bakes as value rows, one tile per
value, posed by the orb when the value changes.

- **Digit decomposition:** a numeric token whose places change separately bakes per digit:
  - the date: tens 0-3 (4 tiles) plus units 0-9 (10 tiles) = 14, not 31;
  - the minute: tens 0-5 plus units 0-9 = 16, not 60;
  - the hour: 2 + 10 = 12, the same as a whole value (either way).
- **Word tokens** stay whole: weekday 7 tiles, month 12, AM/PM 2.
- **On an arc**, each tile is drawn already bent along the arc at its own place, and the band
  is plate paint under them.
- **Round the dial, names take the glyph path:** a weekday or month name bent along an arc is
  boxed whole per value (measured: '%A %-d %B' round the bottom baked 7 weekday images of 102x60
  and 12 month images of 95x56, 334 KB), far more than the glyphs that write it, so a curved line
  with a name is a glyph label; a curved line of numbers alone (Aviator's day) stays images.
- **When this path applies:** only when the line's layout cannot shift. Either every variable
  token has a fixed advance (digits in a tabular/monospaced setting, or a word drawn in a
  fixed-width cell), or the variable token is the line's last in a start-aligned line. A
  proportional weekday in the middle of a centred line moves everything after it, so it takes
  the glyph path.
- **Cost (PSRAM, estimated, not measured):** at 14 px type on Aviator's arc, a digit tile is
  about 14x22 = ~0.9 KB.
  - Aviator's date by digits: 14 tiles, about 13 KB (against about 61 KB for 31 whole dates).
  - Weekday whole: 7 tiles at about 48x22, about 22 KB.
  - No firmware change (window rows and digit columns exist); the orb poses a tile only when
    its value changes.

## 5. Any format: glyphs, composed when the value changes

A text whose format is arbitrary (Studio's strftime-style formatter) ships **glyphs**: the
theme's font (only the glyphs the format can produce) and a **label row** whose string the
clock app builds from the format whenever the value changes.

### 5.1 Format tokens

| token | shows | domain | changes |
|---|---|---|---|
| `%a` / `%A` | weekday short / full | 7 | daily |
| `%b` / `%B` | month short / full | 12 | monthly |
| `%d` / `%e` | day of month, zero-padded / not | 1-31 | daily |
| `%m` | month number | 1-12 | monthly |
| `%y` / `%Y` | year, 2 / 4 digits | open | yearly |
| `%j` | day of the year | 1-366 | daily |
| `%H` / `%I` | hour 24 / 12 | 24 / 12 | hourly |
| `%M` | minute | 60 | each minute |
| `%p` | AM / PM | 2 | twice a day |
| `%%`, literals | as written | fixed | never |
| `%S` | second | 60 | **each second (see Q4)** |

- **Which path a format takes:** a format of only fixed-domain tokens, with a layout that
  cannot shift (§4), takes the **per-value path**. Anything else (`%Y`, a proportional
  weekday mid-line, mixed tokens) takes the **glyph path**.
- **The glyph set:** the bake renders only the glyphs the format's tokens and literals can
  produce. The weekday and month names come from the design's language (English unless
  otherwise set); digits are 0-9 plus the literals.
  - A typical date-and-weekday set is about 30 glyphs. At 14x22 A8 that is about 9 KB
    (estimated).
  - It reuses theme-text's sparse fonts and the baker's existing font bake
    (`glyphText`, `FONT_MORE`).

### 5.2 Orb-side work and cost

- **When it runs:** only when the formatted string changes. That is once a day for dates,
  once a minute at most for times (once a second only if Q4 allows `%S`), and **never per
  frame**.
  - The stage's label compose already recomposes only on a changed string, and the composed
  plane is a PSRAM row the frame compositor blits like any other.
- **PSRAM:** a label costs its runtime plane (w x h x 3, the box of its widest line) and, since
  a clear panel ships as an empty frame (§3), nothing in the art bank. The plane is already
  the text's own box (the widest string's reach, or round an arc the bounding box of the
  annulus sector it sweeps), so it cannot shrink without a non-rectangular plane, and it
  cannot be composed into the plate: the plate is not rewritten at runtime, and restoring the
  texels under a changed string would need a copy of the same size.
- **Internal RAM:** no growth. Planes and the string table live in PSRAM. Composing on the
  stage task needs no new static buffers. The per-glyph rotation for an arc works in the
  label's own plane, with at most one glyph cell of scratch, allocated in PSRAM.
- **Firmware work needed:**
  1. **The string table (E4's plan, built):** each glyph label carries its format string in
     the clock section, through the clock section's values row (CLASS_VALUES, already read
     by `orb_clock3.c` into `out_values_*`) or a small string row. The reader gains
     `theme_schema` parity and its refusals (unknown token, over-long format).
  2. **The clock app** (`apps/clock/main.c`, wasm): formats each label's string with the
     shipped tokens only (no libc `strftime`, a small token formatter of its own), and calls
     `orb_stage_text(row, str, len, tone)` when the string changes.
  3. **Arc labels:** `orb_label_compose` gains an arc mode. Each glyph is placed by its
     advance along a circle of the row's radius from its start angle, turned by its
     tangent's angle, and blitted nearest into the label plane.
     - The row's `span` and `zero` columns, refused on a text row today, carry the radius
       and the start angle.
     - Direction: clockwise along the top, or anticlockwise along the bottom so the text
       reads upright.
     - `host_label_test.py` pins its pixels.
  4. **Reader and baker parity** for the new columns (`orb_clock3.c`, `theme_schema.py`,
     `orbtheme-baker.js`), each with refusal vectors.
- **CPU per update (estimated):** a 20-glyph arc line is under 20 x (14x22) rotated texel
  reads, well under a millisecond on the S3, once per change. A straight label is the
  existing path.

## 6. Shapes for Z1

- **Orb Studio's off-centre seconds hand:** a small dial with its own hand (item A; its hand
  already draws under the centre hands, proved by `bake-parity.js` small-dial-seconds).
  - The dial: `{ id, type: 'subdial', host: 'dial', angle, dist, size: <radius px>, style: 'transparent' }`
  - Its hand: `{ type: 'hand', host: <that id>, shows: 'second', length, width, motion: { cadence: 'step' } }`
  - `angle = atan2(mx-233, -(my-233))` in degrees modulo 360; `dist = hypot(mx-233, my-233)`.
    Divide by the case opening's inset if the opening is narrowed.
- **Aviator's curved date banner (after §3-§4 are built):**
  `{ type: 'flare', icon: 'datetext', fmt: 'DD', arc: { r, at }, font, color, bg, bgR, align }`,
  baked by the per-value path as tens plus units.
  - A Studio banner whose format is anything else becomes a glyph label (§5) with its format
    as Studio wrote it.
  - Until then Z1 keeps reporting it as dropped.

## 7. Owner rulings (greg, 2026-11-22)

1. **Build order:** the band and fixed sets first, **and the glyph path too** ("build the
   glyphs too, we can use them later").
2. **Tokens:** limited to §5.1's table; English names unless the design names a language.
3. **Arc direction:** clockwise along the top, anticlockwise along the bottom (both upright).
4. **Seconds are allowed:** a label may update once a second ("we need to be able to display a
   digital clock with seconds"). `%S` and a digital clock with seconds (`%H:%M:%S`) must work,
   recomposed at 1 Hz, never per frame.
5. **Glow on text is baked into the images:** glow is an omnidirectional light-coloured shadow
   (the shadow machinery with zero offset, blurred all round) rendered into each glyph's cell,
   and into each fixed-set tile, so the orb does no glow work at runtime. Its size growth per
   glyph and per label is reported.

### Bench steps (greg wants these on the orb before anything is called reasonable)

For each case, the dial on the glass for 60 s after a 10 s settle; measure the dial's frame
time (mean, p95) and the fps it holds. Pass: the fps holds and p95 moves less than 5% against
the same design without the case.

- (a) a digital time label updating every second (`%H:%M:%S`) against no label;
- (b) the same label with glow baked into its glyphs;
- (c) an arc date label updating once a day (sanity).

The bench designs that carry each case are in `apps/clock/editor/_selftest/bench/` (written by
`make_bench_designs.js`): `text-0-plain` (the reference), `text-a-seconds`, `text-b-glow`,
`text-c-arcdate`.

## 8. Owner questions (answered in §7)

1. **Order:** build §3 (band) and §4 (fixed sets, digits) first, since they need no firmware
   and carry Aviator's banner. Then §5 (glyph path, firmware). Agreed?
2. **Glyph-path tokens:** limit them to §5.1's table (no locale-dependent `%c`/`%x`, no time
   zones), with weekday and month names in English unless the design names a language?
3. **Arc text direction:** offer clockwise-on-top and anticlockwise-on-bottom only (both read
   upright)?
4. **Seconds in a glyph label (`%S`):** refuse (the seconds hand and the digit windows cover
   it), or allow at 1 Hz (one small recompose a second, not per frame)? Proposed: refuse.
5. **Glow behind words:** the Clock Bench list's "glow behind the print (baked)" is static. On
   a glyph label it would be baked into the glyph cells (bigger cells), so it is proposed for
   plate and per-value text only.
