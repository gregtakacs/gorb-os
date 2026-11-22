# clock-text — words on a band, and the date in words (owner, 2026-11-21)

**Status: spec for review. Nothing here is built yet.** Scope is the Clock Bench list's
"Words on a band": a coloured backing with corners and alignment behind the clock's words,
baked into the dial (a little storage). It includes a check of whether Aviator's curved date
banner (Orb Studio's curved date text) can be written with what the clock already has.
"The time as digits" is a later bench prototype ("if a test passes": four digit windows on the
existing glyph work, no new font system) and is not designed here. greg's rule applies: only
meaningful features that do not disrupt performance and are worth having.

## Orb Studio's text, as reference (read only, nothing copied)

Every Studio text control (banner, credit, titles) carries the same fields:

- **What it shows:** a strftime format, so the time, date, weekday, month, year or any custom
  static words. The orb's firmware formats the string and redraws it at runtime.
- **Look:** a typeface converted per theme, weight, size, colour, an optional glow with its own
  colour, ALL CAPS, and alignment (left, centre or right).
- **Backing ("pill"):** a colour, its opacity, and a corner radius in px. It is **straight only**:
  Studio refuses a backing on curved text, because the firmware has no bent rounded rectangle.
- **Curve:** on/off, a radius and an angle (clockwise from 12). The baseline bends round the
  dial's centre.

## What the clock already has (`watch-engine.js` flares)

| Studio | clock today | baked? |
|---|---|---|
| static words, straight | flare `icon: 'text'` (font, weight, spacing, colour, finish) | yes, plate paint |
| static words, curved | flare `icon: 'arctext'` | yes, plate paint |
| date/weekday/month in words | flare `icon: 'datetext'` (`fmt`, e.g. `ddd DD MMM`) | **no: the bake refuses it** ("prints the date, and printing it needs the glyph fields no element row holds", `compPlan3`) |
| date/weekday/month as figures | `window` comps (`shows: date/day/month`) | yes, one plate per value (31/7/12) |
| backing, straight | flare `bg`, `bgShape` (rect, rounded, pill, circle), `bgW/bgH` (x size), `bgX/bgY` | yes (plate paint) |
| backing, curved | none: canon deletes `bg` on `arctext` | — |
| corner radius as a number | none (rounded = 18% of the short side, pill = half) | — |
| alignment | none (centred on its point) | — |

**The answer to the Aviator check: it cannot be expressed today.** Curved date words do not
exist (`datetext` is straight only), and straight date words do not bake at all. The editor
shows them, so a converted theme looks right in the editor and the bake refuses it. That is the
loud refusal working, but the banner is still lost.

## What is proposed

### 1. The band (all words; plate paint, no orb cost)
- **On `text` and `datetext`:** add `bgR` (corner radius in px, 0..40) and `align`
  (`start` / `centre` / `end`, about the flare's point). The existing `bgShape` values stay as
  presets.
- **On `arctext` (and curved date words, below):** an **arc band**, an annulus sector behind
  the line. Its inner and outer radii are the glyph band plus a pad. Its span is the text's arc
  plus a pad. Its ends are rounded by `bgR`, which on an arc means rounded corners on a bent
  band. The clock draws this in the browser into the plate, so the firmware needs no bent shape
  (which is why Studio could not offer one).
- **Cost for static words:** nothing per frame. The band is plate pixels and the plate is
  already stored.

### 2. Date words that bake (needed for Aviator)
The words change once a day, so the band and words become **one window row per value**,
exactly what a date window already is:

- **Rows:** `datetext` with a format whose fields are weekday, date and month is split into one
  value row per field present (weekday 7 plates, date 31, month 12). Each row is a tile of its
  own glyphs at its own place on the line. On an arc, each field's tile is drawn already bent
  along the arc. The band and the static parts of the format are plate paint underneath.
- **Orb cost:** the existing window rows, chosen once a day; no per-frame work and no
  firmware change.
- **PSRAM (estimated from the sizes below, not measured):** one tile per value at 3 bytes a texel. For Aviator's banner at about 14 px type on
  an arc, a weekday tile is about 48x22 and a date tile about 30x22. A month tile is about 40x22.

| Field | Values | Tile | Bytes |
|---|---|---|---|
| weekday | 7 | 48x22 | about 22 KB |
| date | 31 | 30x22 | about 61 KB |
| month | 12 | 40x22 | about 32 KB |

  That is about 115 KB in all if a design uses all three fields. Aviator's banner shows the
  date only: 31 tiles, about 61 KB.
- **Alternative: the orb draws the text at runtime along an arc.** The OS already composes
  straight text labels for apps (`orb_label_compose`, text rows with font slots). Curving them
  would be new firmware:
  - glyph placement per character on the arc and a rotated glyph blit, redrawn once a day;
  - the theme would carry a font: some tens of KB of PSRAM for a subset, against the 61-115 KB
    of tiles;
  - per update it costs some ms of CPU, but only once a day;
  - the per-glyph rotation code and its scratch buffers must not grow internal RAM; scratch in
    PSRAM costs speed only.
- **Recommendation:** rows per value. Zero firmware, zero internal RAM, and the PSRAM is close
  to a font's. Runtime arc text is worth it only if themes need free-form strings
  (custom strftime, years), which the Clock Bench list does not promise.

## The shapes Z1 should write

- **Orb Studio's off-centre seconds hand is a small dial with its own hand** (item A). Its hand
  draws under the centre hands already, which `bake-parity.js` small-dial-seconds proves:
  - `{ id: 'sd1', type: 'subdial', host: 'dial', angle: <deg>, dist: <px>, size: <radius px>, style: 'transparent' }`
  - `{ id: 'sh1', type: 'hand', host: 'sd1', shows: 'second', length: <px>, width: <px>, ... }`
  - `angle` is clockwise from 12 and `dist` is in px from the dial centre on the 466 px dial:
    `dist = hypot(mx-233, my-233)`, `angle = atan2(mx-233, -(my-233))` in degrees, modulo 360.
    The case opening's lens (inset x the opening scale) scales positions about the centre, so a
    theme with a narrowed opening needs Studio's mount point divided by that factor.
  - `size` is the face's radius. `style: 'transparent'` paints no plate (the dial's art shows
    through). The hand's motion is the seconds' (`motion: { cadence: 'step' }` for a ticking
    hand).
- **Aviator's curved date banner:** not expressible until 2 is built. Once it is, the shape is:
  - `{ type: 'flare', host: 'dial', icon: 'datetext', fmt: 'DD', arc: { r: <px>, at: <deg> }, font, color, bg: <hex>, bgR: <px>, align: 'centre' }`
  - Here `arc` makes date words curved, and 2 bakes them as one window row per value.
  - Until then, Z1 should keep reporting it as dropped.

## Owner questions

1. Build 2 (date words as rows per value, curved or straight) now, so Aviator's banner
   survives? Proposed yes, and only with the fields the clock's windows already know (weekday,
   date, month). No years and no free strftime.
2. Runtime arc text in the firmware: not proposed (firmware work for a once-a-day string the
   rows already cover).
3. On straight words, does `align` mean the flare's point is the line's start/centre/end (as
   Studio does), or the band's edge? Proposed: the line's, as Studio does.
