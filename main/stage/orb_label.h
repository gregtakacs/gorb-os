/* orb_label.h — a label's pixels: the app's string in a theme's font over its panel
 * (docs/theme-text-plan.md §2.3).
 *
 * Pure C over byte planes, no LVGL and no theme reader, so tools/host_label_test.py
 * compiles it on a host and checks the pixels. The stage (orb_stage.c) finds the fonts,
 * holds the strings and owns the planes; this file only draws. */
#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "clk_types.h"   /* CLK_FONT_ASCII, CLK_FONT_GLYPHS */

/* One font: glyph cells w x h, consecutive from `glyphs` in the charset's order (a
 * sparse font, OS v1.2.17: the cells it carries, in that order, glyph g the rank[g]th;
 * a glyph it lacks draws as '?' when it carries that, else as a space). A cell
 * is its coverage alone (`bpp` 1, A8), coloured as it draws: `c0` at the cell's top
 * running to `c1` at its foot (equal for a flat colour), both RGB565, from the font row's
 * vmin and vmax. A theme from before OS v1.2.12 carries RGB565A8 cells (`bpp` 3, colour
 * plane then alpha) and draws their own colours. orb_clock3.c proved the catalogue
 * contiguous and every glyph one size, so glyph g is `glyphs + g * w * h * bpp`. */
typedef struct {
    const uint8_t *glyphs;
    uint16_t w, h, n;
    uint8_t  bpp;                    /* 1 (A8, coloured live) or 3 (RGB565A8) */
    uint16_t c0, c1;                 /* bpp 1: the top and foot colours, RGB565 */
    uint8_t  space, track;
    uint8_t  halo;                   /* clock-text: px of glow round every cell; the ink sits inset by it */
    bool     sparse;                 /* rank[] addresses the cells; false: glyph g is cell g */
    uint8_t  rank[CLK_FONT_GLYPHS];  /* sparse: glyph g's cell, ORB_GLYPH_NONE where it has none */
    bool     measured;
    uint8_t  adv[CLK_FONT_GLYPHS];   /* each glyph's advance, after orb_font_measure */
} orb_font_t;

#define ORB_GLYPH_NONE 0xFFu

/** The glyph a font draws for charset index gi: gi itself, '?' when it lacks gi, or -1
 *  when it lacks both (the label then advances a space). */
int orb_font_glyph(const orb_font_t *f, int gi);

/** Each glyph's advance: one past its ink's right edge, plus the tracking; a glyph with
 *  no ink advances the space. */
void orb_font_measure(orb_font_t *f);

/** The next character of a UTF-8 string as an index into the charset (ASCII 0x20..0x7E,
 *  then up, down, right and left arrows and the degree sign). A tab is a space; anything
 *  the font does not carry is '?'. Advances *p past the character. */
int orb_glyph_next(const char **p, uint16_t n);

/** The next letter of a UTF-8 string between r->p and stop (radar-plan §6.22): its glyph in
 *  f (as orb_font_glyph answers: '?', or -1 to advance a space) and its accent mark's glyph,
 *  or -1 for none or a font without it. An accented Latin letter is its base and its mark;
 *  a letter with no mark of these (ß, ø, ł) its nearest plain letters. False at the stop. */
typedef struct { const char *p; uint8_t pend; } orb_glyph_rd_t;
bool orb_glyph_read(orb_glyph_rd_t *r, const char *stop, const orb_font_t *f, int *gi, int *mark);

/** Where a mark glyph sits over base glyph gi: its x from the base's pen. */
int orb_mark_dx(const orb_font_t *f, int gi, int mark);

/** A label row's panel in the theme's bank `blob`: its pixels, or NULL when the bake shipped
 *  none (CLK_FLAG_LABEL_CLEAR: a clear panel travels as an empty frame, and the plane is
 *  cleared instead: the same pixels for none of the bank's bytes). */
const uint8_t *orb_label_panel(const clk_row_t *r, const uint8_t *blob);

/** Draw `text` into `plane` (w x h, RGB565A8): `panel` first (the same shape; NULL for a
 *  clear plane), then the string in `f`, lines split at '\n', each glyph over what is
 *  there in straight alpha, clipped to the box inset by `pad`. `halign` places each line
 *  across (0 start, 1 centre, 2 end), `valign` the block down. Measures `f` if it has not
 *  been. */
void orb_label_compose(uint8_t *plane, uint32_t w, uint32_t h, const uint8_t *panel,
                       orb_font_t *f, const char *text, int pad, int halign, int valign);

/** The line along an arc (docs/specs/clock-text-design.md §5.2): `panel` first, then `text`
 *  (one line) in `f`, centred on angle `zero10` (tenths of a degree, clockwise from 12) of the
 *  circle of radius |r| about (cx, cy) in the plane: clockwise along the top for r > 0,
 *  anticlockwise along the bottom for r < 0 so it reads upright. Each glyph's cell is centred
 *  on its point of the circle (its advance's middle, the cell's middle row), turned to the
 *  tangent and sampled nearest, over what is there in straight alpha, clipped to the plane.
 *  The editor composes the same way (watch-engine.js labelComposeArc). */
void orb_label_compose_arc(uint8_t *plane, uint32_t w, uint32_t h, const uint8_t *panel,
                           orb_font_t *f, const char *text, int cx, int cy, int r, int zero10);
