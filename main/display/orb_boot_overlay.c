/**
 * Boot / install overlay implementation — §6.2 of the theme-delta plan.
 *
 * Frame layout (diameter 466, center 233):
 *   - stage line, scale-3 (15x21 px glyphs), centered at y=184;
 *   - with total > 0: a `NN% ddd/dddKB` line and a progress bar stacked
 *     contiguously under the stage line (y=208, y=232) — one opaque card, no
 *     transparent gaps for a retained frame to show through (§32.7);
 *   - a 4 s-old frame appends `NNs` to the stage line (§6.4).
 *
 * One band buffer of 466x12 RGB565 (11,184 B) in internal DMA RAM is taken on
 * first use, released when the dial takes the glass, and taken back by a store:
 * §6.2's cost ceiling is "one small buffer, no PSRAM, nothing on the paint path",
 * and a 24-row band paints as two pieces through it. Because it is ONE reused buffer and the
 * QSPI io submits asynchronously, every band goes through display_band_commit,
 * which returns only after that band's DMA retired — §32.5. The 2026-10-23
 * store watched the three lines of a progress frame arrive on each other's
 * rows: the stamps for band N+1 were landing on band N's in-flight wire bytes.
 * Bands are drawn top line first, so a torn mid-draw is at worst half a text
 * row on a screen that is about to change.
 */
#include <stdio.h>
#include <string.h>

#include "esp_err.h"
#include "esp_timer.h"
#include "esp_log.h"
#include "esp_heap_caps.h"

#include "orb_boot_overlay.h"
#include "esp_lcd_panel_ops.h"
#include "display.h"          /* display_get_panel() */
#include "board_config.h"     /* SCREEN_WIDTH / SCREEN_HEIGHT */

static const char *TAG = "overlay";

/* ---- the compiled-in 5x7 ASCII font (0x20..0x7E), column-major: 5 bytes per
 * glyph, bit0 = top row. Public-domain table from the HD44780 character ROM
 * family; §6.2's constraint is "no theme font", so this one ships in .rodata
 * (~475 B) and nothing at runtime can fail to load it. ---- */
static const uint8_t FONT5x7[95][5] = {
    {0x00,0x00,0x00,0x00,0x00}, //   
    {0x00,0x00,0x5F,0x00,0x00}, // !
    {0x00,0x07,0x00,0x07,0x00}, // "
    {0x14,0x7F,0x14,0x7F,0x14}, // #
    {0x24,0x2A,0x7E,0x2A,0x12}, // $
    {0x23,0x13,0x08,0x64,0x62}, // %
    {0x23,0x55,0x49,0x55,0x22}, // &
    {0x00,0x05,0x03,0x00,0x00}, // '
    {0x00,0x1C,0x22,0x41,0x00}, // (
    {0x00,0x41,0x22,0x1C,0x00}, // )
    {0x14,0x08,0x3E,0x08,0x14}, // *
    {0x08,0x08,0x3E,0x08,0x08}, // +
    {0x00,0x50,0x30,0x00,0x00}, // ,
    {0x08,0x08,0x08,0x08,0x08}, // -
    {0x00,0x60,0x60,0x00,0x00}, // .
    {0x20,0x10,0x08,0x04,0x02}, // /
    {0x3E,0x51,0x49,0x45,0x3E}, // 0
    {0x00,0x42,0x7F,0x40,0x00}, // 1
    {0x42,0x61,0x51,0x49,0x46}, // 2
    {0x21,0x41,0x45,0x4B,0x31}, // 3
    {0x18,0x14,0x12,0x7F,0x10}, // 4
    {0x27,0x45,0x45,0x45,0x39}, // 5
    {0x3C,0x4A,0x49,0x49,0x30}, // 6
    {0x01,0x71,0x09,0x05,0x03}, // 7
    {0x36,0x49,0x49,0x49,0x36}, // 8
    {0x06,0x49,0x49,0x29,0x1E}, // 9
    {0x00,0x36,0x36,0x00,0x00}, // :
    {0x00,0x56,0x36,0x00,0x00}, // ;
    {0x08,0x14,0x22,0x41,0x00}, // <
    {0x14,0x14,0x14,0x14,0x14}, // =
    {0x00,0x41,0x22,0x14,0x08}, // >
    {0x02,0x01,0x51,0x09,0x06}, // ?
    {0x32,0x49,0x79,0x41,0x3E}, // @
    {0x7E,0x11,0x11,0x11,0x7E}, // A
    {0x7F,0x49,0x49,0x49,0x36}, // B
    {0x3E,0x41,0x41,0x41,0x22}, // C
    {0x7F,0x41,0x41,0x22,0x1C}, // D
    {0x7F,0x49,0x49,0x49,0x41}, // E
    {0x7F,0x09,0x09,0x19,0x01}, // F
    {0x3E,0x41,0x49,0x49,0x7A}, // G
    {0x7F,0x08,0x08,0x08,0x7F}, // H
    {0x00,0x41,0x7F,0x41,0x00}, // I
    {0x20,0x40,0x41,0x3F,0x01}, // J
    {0x7F,0x08,0x14,0x22,0x41}, // K
    {0x7F,0x40,0x40,0x40,0x40}, // L
    {0x7F,0x02,0x04,0x02,0x7F}, // M
    {0x7F,0x04,0x08,0x10,0x7F}, // N
    {0x3E,0x41,0x41,0x41,0x3E}, // O
    {0x7F,0x09,0x09,0x09,0x06}, // P
    {0x3E,0x41,0x41,0x51,0x72}, // Q
    {0x7F,0x09,0x19,0x29,0x46}, // R
    {0x46,0x49,0x49,0x49,0x31}, // S
    {0x01,0x01,0x7F,0x01,0x01}, // T
    {0x3F,0x40,0x40,0x40,0x3F}, // U
    {0x1F,0x20,0x40,0x20,0x1F}, // V
    {0x7F,0x20,0x18,0x20,0x7F}, // W
    {0x63,0x14,0x08,0x14,0x63}, // X
    {0x07,0x08,0x70,0x08,0x07}, // Y
    {0x61,0x51,0x49,0x45,0x43}, // Z
    {0x00,0x7F,0x41,0x41,0x00}, // [
    {0x02,0x04,0x08,0x10,0x20}, // (backslash)
    {0x00,0x41,0x41,0x7F,0x00}, // ]
    {0x04,0x02,0x01,0x02,0x04}, // ^
    {0x40,0x40,0x40,0x40,0x40}, // _
    {0x00,0x01,0x02,0x04,0x00}, // `
    {0x20,0x54,0x54,0x54,0x78}, // a
    {0x7F,0x48,0x44,0x44,0x38}, // b
    {0x38,0x44,0x44,0x44,0x20}, // c
    {0x38,0x44,0x44,0x48,0x7F}, // d
    {0x38,0x54,0x54,0x54,0x18}, // e
    {0x08,0x7E,0x09,0x01,0x02}, // f
    {0x0C,0x52,0x52,0x52,0x3E}, // g
    {0x7F,0x08,0x04,0x04,0x78}, // h
    {0x00,0x44,0x7D,0x40,0x00}, // i
    {0x20,0x40,0x44,0x3D,0x00}, // j
    {0x00,0x7F,0x10,0x28,0x44}, // k
    {0x00,0x41,0x7F,0x40,0x00}, // l
    {0x7C,0x04,0x18,0x04,0x78}, // m
    {0x7C,0x08,0x04,0x04,0x78}, // n
    {0x38,0x44,0x44,0x44,0x38}, // o
    {0x7C,0x14,0x14,0x14,0x08}, // p
    {0x08,0x14,0x14,0x18,0x7C}, // q
    {0x7C,0x08,0x04,0x04,0x08}, // r
    {0x48,0x54,0x54,0x54,0x20}, // s
    {0x04,0x3F,0x44,0x40,0x20}, // t
    {0x3C,0x40,0x40,0x20,0x7C}, // u
    {0x1C,0x20,0x40,0x20,0x1C}, // v
    {0x3C,0x40,0x30,0x40,0x3C}, // w
    {0x44,0x28,0x10,0x28,0x44}, // x
    {0x0C,0x50,0x50,0x50,0x3C}, // y
    {0x44,0x64,0x54,0x4C,0x44}, // z
    {0x00,0x08,0x36,0x41,0x00}, // {
    {0x00,0x00,0x7F,0x00,0x00}, // |
    {0x00,0x41,0x36,0x08,0x00}, // }
    {0x08,0x04,0x08,0x10,0x08}, // ~
};

/* ---- frame state ---------------------------------------------------------- */

#define BAND_ROWS   24
/* A 24-row band is painted as two 12-row pieces through one 466 x 12 buffer
 * (11,184 B). The whole-band buffer was 22,368 B, a block a long-running board's
 * internal DMA pool cannot always find: on 2026-10-31 a store on orb-B, with the
 * card holding the tile ring, had 19,456 B largest and refused both frames. The
 * band's geometry and the glass are unchanged; only the buffer is halved. */
#define PIECE_ROWS  12
#define GLYPH_W     5
#define GLYPH_H     7
#define SCALE       3                          /* glyphs land at 15x21 px      */
#define PITCH       ((GLYPH_W + 1) * SCALE)    /* 18 px advance                */
#define LINE1_Y     184                        /* stage band top row           */
/* §32.7: the store readout is ONE opaque window, not three floating bars. The
 * bands were formerly 184 / 252 / 300, leaving 44- and 24-row transparent gaps
 * through which the parked menu (or the CO530's retained clock GRAM after a warm
 * reset) showed — the "paints straight over the dial, looks bad" the operator
 * named — and a band starved mid-frame left a lone fragment stranded in a gap.
 * The three bands now stack edge-to-edge (184, 208, 232) so their union is a
 * single solid 72-row card across the middle of the glass: full-width, every
 * pixel written (black background, white text, colored bar), no transparency
 * for the old frame to bleed through. The one reused 24-row buffer is unchanged;
 * §6.2's "nothing on the paint path" budget still holds. */
#define LINE2_Y     208                        /* percent/KB band (contiguous) */
#define BAR_Y       232                        /* progress band (contiguous)   */
#define BAR_W       320
#define BAR_H       10

/* RGB565 in WIRE order (the panel takes bytes verbatim, big-endian per pixel).
 * White and black are symmetric; the two below are pre-swapped deliberately. */
#define COL_BG      0x0000u
#define COL_TEXT    0xFFFFu
#define COL_TRACK   0x0421u                    /* RGB565(32,32,32), swapped    */
#define COL_ARC     0xF507u                    /* RGB565(0,255,165), swapped   */

static uint16_t *s_band;                       /* 466 x 12 internal DMA RAM    */
/* The band was 22,368 B of internal DMA RAM, and holding it for the life of the boot
 * starved esp_wifi_init on orb-B (8 of its 10 static rx buffers, 2026-10-31): it is
 * the largest allocation that exists only for frames nobody sees once the dial is
 * up. It is released when the dial takes over and re-acquired for a store's frames,
 * from the display's tile ring when the heap cannot give it (the dial is parked
 * then, so the ring is idle). */
static bool      s_band_borrowed;              /* the band came out of the tile ring */
static bool      s_wiped;                      /* the cold-boot black fill ran       */
/* §32.5: set when a display_band_commit refused/timed out, so the caller knows the
 * s_band it is about to restamp may still be in flight and the overlay must abandon the
 * frame. The throttle reads it back to force the next tick to redraw what a starved band
 * left half-drawn — otherwise "no stage/percent/second changed" would skip the retry. */
static bool      s_band_starved;
static int64_t   s_first_us;                   /* first accepted draw          */
static uint32_t  s_last_ms;                    /* throttle clock               */
static char      s_last_stage[48];
static uint32_t  s_last_done;
static uint32_t  s_last_secs;
static bool      s_warned_no_panel;
static uint32_t  s_frames;                     /* whole frames painted (OTA1's card=)  */

uint32_t orb_boot_overlay_frames(void) { return s_frames; }

/* Deviation from §6.2's letter, recorded honestly: the progress figure is a
 * bar, not a ring arc. A ring at a visible radius crosses every row band, so
 * an honest arc costs ~18 band passes; the bar costs one, inside the same
 * "one reused buffer, nothing on the paint path" budget the section names. */

/* Clear the band and stamp one ASCII string centered at its top. Bytes that
 * are not printable ASCII render as '?': the overlay's contract is that it
 * always paints something legible from the word it was handed, and a font
 * with no lowercase-and-dash cover is no cover. Since v192 §2 the ruled
 * stage sentences arrive through orb_boot_overlay_word(), which folds the
 * word file's typographic set to "-" and "..." before the call; a '?' here
 * now means a character the fold set has no match for, or a direct caller
 * handing the glass raw bytes — the rule this file's mirror suite pins. */
/* Rows [r0, r0+n) of the band, into `out` (n rows). */
static uint32_t band_text(const char *s, uint16_t *out, int r0, int n)
{
    for (size_t i = 0; i < (size_t)SCREEN_WIDTH * n; i++) out[i] = COL_BG;

    const size_t len = strlen(s);
    const uint32_t w = (uint32_t)len * PITCH;
    int32_t x = ((int32_t)SCREEN_WIDTH - (int32_t)w) / 2;
    /* §32.3: a word wider than the panel used to center at a negative x, and the
     * clip guards ate BOTH its ends: the 2026-10-23 boot failure line ("theme load
     * failed" plus a 32-hex id) showed the mangled middle of itself. An over-wide
     * line now clips at the right edge only, so the head always reads. */
    if (x < 0)
        x = 0;
    uint32_t ink = 0;
    for (const char *p = s; *p; p++, x += PITCH) {
        unsigned char c = (unsigned char)*p;
        if (c < 0x20 || c > 0x7E) c = '?';
        const uint8_t *g = FONT5x7[c - 0x20];
        for (int col = 0; col < GLYPH_W; col++) {
            const uint8_t bits = g[col];
            if (!bits) continue;
            for (int row = 0; row < GLYPH_H; row++) {
                if (!(bits & (1u << row))) continue;
                const int32_t px = x + col * SCALE, py = row * SCALE;
                if (px >= SCREEN_WIDTH) break;
                for (int sy = 0; sy < SCALE; sy++) {
                    const int32_t ry = py + sy - r0;
                    if (ry < 0 || ry >= n) continue;
                    for (int sx = 0; sx < SCALE; sx++) {
                        const int32_t gx = px + sx;
                        if (gx < 0 || gx >= SCREEN_WIDTH) continue;
                        out[ry * SCREEN_WIDTH + gx] = COL_TEXT;
                        ink++;
                    }
                }
            }
        }
    }
    return ink;
}

/* The progress band: a track line and the filled fraction, done/total as a bar
 * of BAR_W px. Percent rides on the LINE2 band as text, so this band is pure
 * geometry and survives a caller whose words are long. */
static void band_bar(uint16_t *out, uint32_t done, uint32_t total, int r0, int n)
{
    for (size_t i = 0; i < (size_t)SCREEN_WIDTH * n; i++) out[i] = COL_BG;
    const uint32_t frac = total ? (done * BAR_W) / (total ? total : 1u) : 0u;
    const int32_t x0 = (SCREEN_WIDTH - BAR_W) / 2;
    for (uint32_t x = 0; x < BAR_W; x++) {
        const uint16_t c = (x < frac) ? COL_ARC : COL_TRACK;
        for (int32_t y = (BAND_ROWS - BAR_H) / 2; y < (BAND_ROWS + BAR_H) / 2; y++)
            if (y >= r0 && y < r0 + n) out[(y - r0) * SCREEN_WIDTH + x0 + (int32_t)x] = c;
    }
}

/* One band at row `y`, piece by piece: the text `s`, or the bar when s is NULL.
 * display_band_commit waits for its own transaction to retire, so the next piece
 * may stamp the buffer the moment it returns; any refusal abandons the rest. */
static esp_err_t band_paint(int y, const char *s, uint32_t done, uint32_t total, uint32_t *ink)
{
    for (int r0 = 0; r0 < BAND_ROWS; r0 += PIECE_ROWS) {
        const int n = BAND_ROWS - r0 < PIECE_ROWS ? BAND_ROWS - r0 : PIECE_ROWS;
        if (s) *ink += band_text(s, s_band, r0, n);
        else   band_bar(s_band, done, total, r0, n);
        const esp_err_t e = display_band_commit(y + r0, n, s_band);
        if (e != ESP_OK) return e;
    }
    return ESP_OK;
}

#define BAND_BYTES ((size_t)SCREEN_WIDTH * PIECE_ROWS * sizeof(uint16_t))

/* The band, from the heap or, failing that, from the display's tile ring. */
static bool band_get(void)
{
    if (s_band) return true;
    s_band = heap_caps_malloc(BAND_BYTES, MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA);
    if (!s_band && display_dma_borrow()) {
        s_band_borrowed = true;
        s_band = heap_caps_malloc(BAND_BYTES, MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA);
        if (!s_band) {
            display_dma_return();
            s_band_borrowed = false;
        }
    }
    if (s_band && !s_first_us) s_first_us = esp_timer_get_time();
    return s_band != NULL;
}

void orb_boot_overlay_release(void)
{
    if (!s_band) return;
    /* A band still on the wire owns the buffer; freeing it under the DMA would hand
     * the heap a block the SPI master is still reading. */
    if (display_band_quiet() != ESP_OK) {
        ESP_LOGW(TAG, "band release deferred: a band is still in flight");
        return;
    }
    heap_caps_free(s_band);
    s_band = NULL;
    s_band_starved = false;
    s_last_stage[0] = '\0';
    s_last_done = 0xFFFFFFFFu;
    s_last_secs = 0xFFFFFFFFu;
    if (s_band_borrowed) {
        s_band_borrowed = false;
        display_dma_return();          /* NO_MEM re-funds on the next flush: ignorable */
    }
}

/* Paint the whole panel black through the one reused band buffer, one
 * BAND_ROWS-tall commit per pass. §6.2: a cold boot and a store entry both
 * need the glass honest before the card lands — the CO530 holds its frame
 * across a warm reset, and LVGL's last menu or clock otherwise rides in the
 * rows the card does not cover. Costs one ~22 KB black fill over QSPI; both
 * callers pay it once. Requires s_band allocated and the panel up. */
static void overlay_fill_black(void)
{
    /* §32.5 residual (a): the memset below stamps the ONE reused s_band. After
     * a starved commit that buffer still belongs to an un-retired DMA — black
     * bleed-through on a few rows would be harmless on a backdrop, but the
     * same refuse-then-drain rule covers every stamp site in one place. */
    if (s_band_starved) display_band_quiet();
    memset(s_band, 0, BAND_BYTES);
    for (int y = 0; y < SCREEN_HEIGHT; y += PIECE_ROWS) {
        const int rows = (y + PIECE_ROWS > SCREEN_HEIGHT) ? SCREEN_HEIGHT - y : PIECE_ROWS;
        display_band_commit(y, rows, s_band);
    }
}

/* §32.8: the store's black backdrop. The cold-boot fill inside orb_boot_overlay
 * runs once per boot, so it cannot help an install that lands mid-run after
 * LVGL has drawn a live clock or menu: store_park_dial hides the dial, but a
 * hidden screen only stops LVGL re-rendering it — whatever sat on the glass
 * stays there, and the store card painted three opaque bands over the middle
 * while the menu showed above and below it (the "paints straight over the dial"
 * the operator named). The store door calls this right before its first
 * "storing" frame so the whole glass is black and the card sits on solid black.
 * It then clears the throttle bookkeeping so the following frame cannot be
 * skipped as "nothing changed". */
void orb_boot_overlay_backdrop(void)
{
    esp_lcd_panel_handle_t panel = display_get_panel();
    if (!panel) {
        if (!s_warned_no_panel) {
            ESP_LOGW(TAG, "backdrop refused: the panel is not up yet");
            s_warned_no_panel = true;
        }
        return;
    }
    if (!band_get()) {
        ESP_LOGW(TAG, "backdrop refused: no %u B of internal DMA RAM", (unsigned)BAND_BYTES);
        return;
    }
    overlay_fill_black();
    s_wiped = true;
    /* F5: a backdrop starts a new card, and the 4 s rule's seconds count from it. They
     * counted from the boot's first frame, so a reboot parked mid-run read "rebooting
     * 158s" (v1.9.16c bench, 23:32:39) for a wait that had just begun. */
    s_first_us = esp_timer_get_time();
    /* The whole glass just changed; a following stage word must repaint, so
     * forget the last frame and any starved state the backdrop cleared. */
    s_band_starved = false;
    s_last_stage[0] = '\0';
    s_last_done = 0xFFFFFFFFu;
    s_last_secs = 0xFFFFFFFFu;
}

void orb_boot_overlay(const char *stage, uint32_t done, uint32_t total, uint32_t secs)
{
    if (!stage || !stage[0]) return;
    esp_lcd_panel_handle_t panel = display_get_panel();
    if (!panel) {
        if (!s_warned_no_panel) {
            ESP_LOGW(TAG, "overlay refused: the panel is not up yet (%s)", stage);
            s_warned_no_panel = true;
        }
        return;
    }
    if (!band_get()) {
        ESP_LOGW(TAG, "overlay refused: no %u B of internal DMA RAM", (unsigned)BAND_BYTES);
        return;
    }
    if (!s_wiped) {
        s_wiped = true;

        /* §6.2, first: every boot wipes the panel black before the first stage
         * line. The CO530 holds its framebuffer across a warm reset — the panel
         * controller is powered and its GRAM survives an MCU restart — so after
         * one, the last life's image is still on the glass while the new boot
         * draws. The overlay paints three 24-row bands and nothing else; a
         * restart into a half-drawn store progress left that frozen bar showing
         * under every stage line this boot wrote, and orb-B wore exactly that
         * ghost on 2026-10-22 (a torn store's 47% bar under the fallback
         * sentences) where the operator could read neither. A cold boot pays one
         * black fill at ~22 KB over QSPI; a warm boot finally starts honest. */
        overlay_fill_black();
    }

    const int64_t now_us = esp_timer_get_time();

    /* §6.4's elapsed rule: with no caller-supplied figure, every frame drawn
     * 4 s or more after the first names its seconds, so a long boot says so on
     * the glass. A caller that knows better (the copy loop) passes secs. */
    if (secs == ORB_BOOT_OVERLAY_NO_SECS) {
        secs = 0;                          /* the caller's frame names no seconds */
    } else if (!secs) {
        const int64_t el = now_us - s_first_us;
        if (el >= 4000000) secs = (uint32_t)(el / 1000000);
    }

    /* §6.3's rate rule: same stage, same byte count and same named seconds
     * redraws at most at 10 Hz; a changed stage word, progress figure or
     * elapsed second always repaints at once. §32.5: a frame whose band was
     * starved (s_band_starved) never throttles — the last commit left it
     * half-drawn, so the next tick must retry it even when nothing else moved. */
    const bool stage_changed = strcmp(stage, s_last_stage) != 0;
    const uint32_t now_ms = (uint32_t)(now_us / 1000);
    if (!s_band_starved && !stage_changed && done == s_last_done && secs == s_last_secs &&
        now_ms - s_last_ms < 100)
        return;

    char line1[72];
    if (secs) snprintf(line1, sizeof line1, "%s %us", stage, (unsigned)secs);
    else      snprintf(line1, sizeof line1, "%s", stage);

    /* §32.5 residual (a): a starved frame left its band mid-wire, and that DMA
     * still owns s_band. commit()'s quiet-bus drain runs AFTER band_text has
     * already rewritten the buffer, which is the window the 2026-10-23 flicker
     * slipped through — the stale transaction latched half-old, half-new bytes
     * and the glass showed a second green bar for a frame before it settled.
     * Drain BEFORE stamping: on timeout abandon the beat with the buffer
     * untouched; s_band_starved stays set so the next tick retries. */
    if (s_band_starved && display_band_quiet() != ESP_OK) return;

    uint32_t ink = 0;
    /* §32.5: display_band_commit now surfaces ESP_ERR_TIMEOUT when a band's DMA
     * never retired within the ceiling, so a starved commit is distinguishable from
     * a landed one. The whole overlay paints into the ONE reused s_band, so once a
     * band is still in flight its bytes own that buffer: stamping the next line over
     * it is exactly the two-green-bars race the store of 2026-10-23 watched. On any
     * commit error we set `starved` and abandon the REST of this frame — never stamp
     * LINE2/BAR onto a buffer the panel may still be reading, and never let a refused
     * band abort the boot task the way ESP_ERROR_CHECK did. The attempt is still
     * recorded below, and starved rides into s_band_starved so the next beat is not
     * throttled into leaving the frame half-drawn. */
    bool starved = false;
    if (band_paint(LINE1_Y, line1, 0, 0, &ink) != ESP_OK) {
        starved = true;
    } else if (total) {
        char line2[48];
        snprintf(line2, sizeof line2, "%u%% %u/%u KB",
                 (unsigned)((done * 100u) / (total ? total : 1u)),
                 (unsigned)(done / 1024u), (unsigned)(total / 1024u));
        if (band_paint(LINE2_Y, line2, 0, 0, &ink) != ESP_OK) starved = true;
        else if (band_paint(BAR_Y, NULL, done, total, &ink) != ESP_OK) starved = true;
    }
    s_band_starved = starved;
    if (!starved) s_frames++;

    if (stage_changed) {
        ESP_LOGI(TAG, "stage \"%s\" at +%u ms (ink %u px)%s", stage,
                 (unsigned)(now_ms - (uint32_t)(s_first_us / 1000)), (unsigned)ink,
                 starved ? " (band starved — frame abandoned)" : "");
        strlcpy(s_last_stage, stage, sizeof s_last_stage);
    }
    s_last_ms = now_ms;
    s_last_done = done;
    s_last_secs = secs;
}