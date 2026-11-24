/*
 * main/art/orb_elems.h — one app's element table, answered by class and slot.
 *
 * D32 ruled that a theme declares WHICH elements an app displays, where they sit,
 * how deep they stack and how many frames they animate through, and that the app
 * says how to paint them. `orb_bundle.c` already unpacks a row; `orb_clock3.c`
 * already projects a whole table into the clock's one legacy `clk_theme_t`. What
 * neither does is answer the question an app actually asks at draw time:
 *
 *     "give me the pixels for (class, slot), at frame N"
 *
 * That question is the join D32 needs and this file owns it. It is app-neutral on
 * purpose: the clock's slot NAMES live in the clock (and in `theme_schema.CLOCK_SLOTS`,
 * which is the shared authority they copy), and a theme row carries only the
 * (class, slot) pair the row fulfils. So the same calls serve the next app that
 * draws from a theme, which is the whole point of D32's "a different theme
 * re-composes the same app".
 *
 * WHY A FRAME LOOKUP IS A CATALOGUE ROW AND NOT A STRIDE. An element's frames are
 * consecutive rows of the section's sprite catalogue starting at its `frame0`
 * (orb_bundle.h's own reading of the field), and a catalogue row carries its own
 * off/size/w/h. Deriving frame N as `off + N * stride` would assume every plane in
 * a bank costs the same, which the plate's colour-only first row already breaks.
 * The catalogue is the authority on what a plane is, so this file reads it and
 * checks the extent, rather than reproducing an assumption the writer never made.
 *
 * WHAT THIS FILE DOES NOT DO: it does not allocate, map a card, touch NVS, or
 * include LVGL or an ESP header. It reads a parsed section the caller already holds
 * resident, which is what puts it inside `find()`'s contract (orb_assets.h: a
 * source's find runs on the LVGL task and may not touch the card) and what lets
 * `tools/host_orbelems_test.py` drive every branch here against the shipped
 * reader's bytes with no board in the loop.
 *
 * The refusal answers are the point, not the error path. D26's direction is "say
 * cannot-draw-yet, never draw wrong", so an unbound slot, an empty row, a frame past
 * the element's own window and a plane whose size matches neither an opaque nor a
 * masked plate all come back as distinct answers the caller can print, rather than
 * as a zeroed record that paints the wrong thing at the right address.
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "orb_bundle.h"

#ifdef __cplusplus
extern "C" {
#endif

/* The two ids the rules below name, spelled here rather than included. The class
 * column's home is orb_assets.h and the kind's is clk_types.h, and each drags an ESP
 * header with it: a reader that must compile on the host with nothing but
 * orb_bundle.h cannot include either, so it carries the pair the way the .c files
 * beside it do (orb_clock3.c's CLS_AUX, orb_elems.c's CLS_*). The mirrors are pinned
 * where they can fail — host_orbelems_test.py's mirror_checks lifts them against
 * orb_assets.h's enum text, clk_types.h's own #define and theme_schema's vocabulary. */
#define ORB_ELEMS_CLS_AUX   8u   /* orb_assets.h's ORB_ASSET_AUX, D34's append      */
#define ORB_ELEMS_AUX_TEXT  2u   /* clk_types.h's CLK_SHAPE_TEXT, theme_schema's
                                  * SHAPE_TEXT: an AUX row that carries glyphs      */

/** BF11: is this bank frame empty in every one of its columns?
 *
 *  The frame of a label whose panel draws nothing: 0x0 in 0 B, with no delta rect.
 *  Spelled once here because three readers need to agree on it — orb_elems.c's seat()
 *  before its extent check, orb_clock3.c's catalogue walk, and orb_stage.c's pick
 *  loop after a row resolves. */
static inline bool orb_elems_empty_frame(uint32_t size, uint32_t frame_w, uint32_t frame_h,
                                         int16_t diffx, int16_t diffy)
{
    return size == 0u && frame_w == 0u && frame_h == 0u && diffx == 0 && diffy == 0;
}

/** BF11: is this row a label with no panel?
 *
 *  A glyph label whose panel draws nothing ships that empty frame: the baker writes no
 *  pixels because there is nothing to paint behind the text, and the row keeps its own
 *  extent so the caller knows how big a plane to compose. That is a table and a bank
 *  that disagree by design, which every extent check must be told once. orb_clock3.c
 *  learned it in b0abeb4b and orb_elems.c had not, so the four shelf themes drew
 *  without their labels while the clock drew fine (BF11).
 *
 *  The rule is class AUX, kind TEXT, and the bank's frame empty: anything else that
 *  disagrees is torn and says so — an image row at 0x0, a text row at 0x0 that still
 *  claims bytes, a font row at 0x0, a row of any other class at 0x0. Callers that hold
 *  the resolved record (orb_stage.c, which never reads the catalogue's delta columns)
 *  pass 0,0 for the pair: an empty frame names no pixels, so its rect is moot.
 *  theme_schema.check_label_panel is this rule's host mirror, and the shelf battery in
 *  host_orbelems_test.py checks the two against the same shipped rows. */
static inline bool orb_elems_clear_label(uint32_t cls, uint32_t kind, uint32_t size,
                                         uint32_t frame_w, uint32_t frame_h,
                                         int16_t diffx, int16_t diffy)
{
    return cls == ORB_ELEMS_CLS_AUX && kind == ORB_ELEMS_AUX_TEXT
           && orb_elems_empty_frame(size, frame_w, frame_h, diffx, diffy);
}

/** The same rule for a caller holding the catalogue row itself. */
#define ORB_ELEMS_CLEAR_LABEL(cls, kind, sp) \
    orb_elems_clear_label((uint32_t)(cls), (uint32_t)(kind), (sp)->size, (sp)->w, \
                          (sp)->h, (sp)->diffx, (sp)->diffy)

/* The answers, in the order a caller meets them. Two misses stay separate words for
 * orb_assets.h's reason: "nobody filed that slot" is a bake fault and "the theme
 * bound it empty" is a theme author's choice, and only the second is guidance. */
typedef enum {
    ORB_ELEMS_OK = 0,     /* resolved; out is a whole record                     */
    ORB_ELEMS_NO_SLOT,    /* no row of that class carries that slot              */
    ORB_ELEMS_EMPTY,      /* the row is EF_HIDDEN: declared, bound, switched off  */
    ORB_ELEMS_NO_FRAME,   /* the frame asked for is past this element's own window */
    ORB_ELEMS_TORN,       /* table and catalogue disagree about the plane's size   */
    ORB_ELEMS_ARG         /* a NULL in the call: the caller's bug, not the file's  */
} orb_elems_ans_t;

const char *orb_elems_why(orb_elems_ans_t a);   /* never NULL                      */

/* One element, resolved at one frame. The geometry is the THEME's — placement, extent,
 * pivot and depth are what D32 moved out of the app — and `degrees` is the theme's own
 * fixed rotation, which the app adds to whatever the wall clock says. */
typedef struct {
    uint16_t cls, slot;           /* echoed back: the question this answers        */
    uint8_t  order;               /* depth; lower paints first, < ELEM_ORDER_N     */
    uint8_t  flags;               /* the row's EF_* bits, for the caller's blend   */
    uint8_t  alpha;               /* 255 unless EF_ALPHA is set (schema's rule)    */
    bool     os_adv;              /* EF_OS_ADV: the OS owes this row a frame ticker */
    bool     loop;                /* EF_LOOP: wrap. else clamp at the last frame    */
    uint16_t n_frames, frame0;    /* the element's own frame window into the bank   */
    int16_t  x, y;                /* theme-placed top-left, app-local coords        */
    uint16_t w, h;                /* the extent the row claims                      */
    int16_t  pivot_x, pivot_y;    /* rotation origin, relative to (x, y)            */
    uint16_t degrees;             /* fixed-point 100ths, 0..35999                   */
    uint16_t radius, scale16;     /* RING's circle, and the comp maths' scale       */
    uint8_t  kind, src;           /* BANK: CLK_KIND_ / CLK_SRC_.  AUX: CLK_MOTION_ /
                                   * CLK_SRC_.  Zero on every other class.          */
    /* D34's four drive columns, carried so a theme-named pointer reaches a caller
     * through the same resolver that hands it every plane. The units follow `kind`:
     * tenths of a degree on an angle, pixels on one of the two slides. */
    int16_t  span;                /* AUX: travel across the whole domain            */
    int16_t  zero;                /* AUX: where the pointer sits at vmin            */
    uint16_t vmin, vmax;          /* AUX: the domain; vmax 0 is never drawable      */
    uint32_t off, size;           /* THIS frame's plane, inside the section's bank  */
    uint32_t plane_w, plane_h;    /* what the catalogue says the plane is            */
    bool     masked;              /* size == w*h*3: an alpha plane follows the colour */
} orb_elem_t;

/** The plane for (cls, slot) at frame `frame`. Fills `out` on OK and leaves it
 *  untouched on every other answer, for the same reason orb_asset_resolve() gives: a
 *  caller that ignores the return value then draws nothing rather than half a record.
 *  When `why` is non-NULL a refusal writes the sentence naming the class, the slot and
 *  the defect into it, bounded by `cap`; a NULL `why` asks for the answer alone. */
orb_elems_ans_t orb_elems_at(const orb_bundle_sec_t *sec, uint16_t cls, uint16_t slot,
                             uint32_t frame, orb_elem_t *out, char *why, size_t cap);

/** BF11's rule, asked of the answer instead of the catalogue row: is this resolved
 *  row a label whose panel draws nothing?
 *
 *  `orb_elems_at` answers OK for one — the row's own extent, its frame's offset, and a
 *  size and plane extent of none. Every reader that then decides what to DRAW with it
 *  asks this same question, which is why it is written once: the stage's pick loop
 *  (`orb_stage.c`) refuses such a row when its composed plane was never allocated, and
 *  a second spelling of "empty frame" there is how BF11 happened — orb_clock3.c was
 *  taught the exception in b0abeb4b and orb_elems.c was not.
 *
 *  The delta columns are not carried on the answer, and are carried as 0,0 here: an
 *  empty frame names no pixels, so its rect is moot either way. */
static inline bool orb_elems_clear_label_elem(const orb_elem_t *e)
{
    return e != NULL && orb_elems_clear_label(e->cls, e->kind, e->size, e->plane_w,
                                              e->plane_h, 0, 0);
}

/** R6's rule, in one call: the frame after `frame` for this element. One tick
 *  advances one frame; EF_LOOP wraps and a clear flag clamps at the last frame, so an
 *  animation that ends stays ended instead of cycling a carriage backwards. */
uint32_t orb_elems_next(const orb_elem_t *e, uint32_t frame);

/** The highest frame this element can be asked for, inclusive. n_frames - 1. */
uint32_t orb_elems_last_frame(const orb_elem_t *e);

#ifdef __cplusplus
}
#endif
