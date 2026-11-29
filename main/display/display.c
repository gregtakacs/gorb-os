/**
 * Display bring-up for the CO5300 1.75" round AMOLED over QSPI.
 *
 * Uses the official espressif/esp_lcd_co5300 driver (component "espressif/esp_lcd_co5300").
 *
 * Key points discovered on hardware:
 *  - QSPI CO5300 needs 32-bit opcode-prefixed command framing; the vendor
 *    QSPI config macros handle that (lcd_cmd_bits = 32, flags.quad_mode).
 *  - The ESP32-S3 SPI GDMA can only DMA straight from internal RAM; a PSRAM
 *    source buffer is silently bounce-copied into an internal MALLOC_CAP_DMA
 *    temp first (spi_master.c: !esp_ptr_dma_capable -> alloc+memcpy). So LVGL
 *    draw buffers live in internal DMA RAM for a zero-copy fast path, and LVGL
 *    runs in PARTIAL render mode. A full 466x466 PSRAM frame is only viable as
 *    a staged one-transaction-per-frame push that pays the bounce copy.
 *  - Tear-free: the panel's GRAM is scanned out independently of our QSPI
 *    writes, so a write landing mid-scan shows new top + old bottom at once.
 *    The official driver's default init already sends TEARON (0x35,{0x00}), so
 *    the panel drives LCD_TE (GPIO13) at vertical blanking; we poll it and only
 *    queue a flush during blanking. See wait_for_te().
 */

#include "display.h"
#include "esp_attr.h"           /* EXT_RAM_BSS_ATTR: the bench hold log */
#include "board_config.h"
#include "orb_edge_arc.h"     /* the system arc, stamped into the tiles */
#include "orb_ring.h"         /* the OS ring, the arc's twin on the rim (ring-design §8) */
#include "orb_glass.h"        /* §70: the bench hold copy is a glass block */
#include "orb_frames.h"       /* /api/v1/debug/frames: the commit stamps a window */

#include <stdlib.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "esp_log.h"
#include "esp_check.h"
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_ops.h"
#include "esp_lcd_co5300.h"
#include "driver/spi_master.h"
#include "driver/gpio.h"
#include "lvgl.h"

static const char *TAG = "display";

/* Number of screen rows per LVGL partial buffer.
 * 466 px * 20 rows * 2 B = 18,640 B per buffer.
 *
 * This was 40 (37,280 B) and had to come down once networking was measured on
 * hardware, not on paper. The display needs FOUR internal-DMA buffers total: two
 * LVGL partial buffers plus the two-entry tile ring (TILE_ROWS must equal this,
 * asserted below). At 40 rows that is 4 x 37,280 = 149,120 B of internal DMA
 * RAM, and the measured internal heap after esp_wifi_init() is 80,631 B free /
 * 31,744 B largest -- so the ring could never fund itself, the driver fell back
 * to PSRAM-direct submit, and every band then needed a single contiguous 37,280 B
 * bounce buffer that no longer existed (largest block 31,744). Result: every
 * draw_bitmap returned ESP_ERR_NO_MEM and the screen went dead the moment WiFi
 * came up. At 20 rows the four buffers cost 74,560 B and each individual
 * allocation is 18,640 B -- comfortably inside the post-WiFi largest block, with
 * room left for the httpd scratch buffers.
 *
 * The price is ~2x the SPI transactions per full-frame commit (the per-tile cost
 * is the fixed esp_lcd command/CS setup, which measurement showed queue depth
 * does not change), i.e. somewhat lower frame rate on a whole-dial repaint. That
 * is the correct side of this trade: a slower dial is a dial, and a dead one is
 * not. If the dial proves too sluggish, buy the headroom back on the WiFi side
 * (fewer RX buffers / IRAM_OPT=n frees ~16.7 KB of DIRAM) rather than by
 * re-inflating this buffer -- 40 rows is only survivable if that largest-block
 * number is raised too, and re-measured. */
#define LVGL_BUF_LINES  20

static esp_lcd_panel_io_handle_t s_panel_io;
static esp_lcd_panel_handle_t    s_panel;
static lv_display_t             *s_lvgl_disp;
static uint16_t                 *s_scratch;   /* aligned re-pack buffer, internal DMA RAM (fallback path only) */

/* Panel mirror: last-flushed content of every pixel, wire-order RGB565, in
 * PSRAM (434 KB). The CO5300 GRAM is write-only over QSPI, so when the flush
 * callback must widen an odd-aligned dirty rect by a pad column it would
 * otherwise destroy pixels it never received data for — black padding is fine
 * on a black UI but paints hairlines across a picture-filled dial (the clock
 * plate). The mirror lets the pad column be RESTORED to its previous pixel
 * instead. Every flush path writes back into it; if allocation fails we fall
 * back to black padding and just log once. */
static uint16_t *s_fb;
#define FB(x, y) (s_fb[(size_t)(y) * SCREEN_WIDTH + (x)])


/* ---- Tear-effect (TE) sync state ----
 * The panel already drives LCD_TE (we don't send TEARON — the official driver's
 * default init table includes {0x35, 0x00}). s_te_live is decided once at init by
 * watching the pin actually toggle, so a depopulated/absent signal doesn't make us
 * burn the full timeout on every frame. s_te_enable lets it be A/B tested at run
 * time via a console command. Mirrors orb-os's s_teOn / display_set_te(). */
#if defined(PIN_LCD_TE) && (PIN_LCD_TE >= 0)
static volatile bool     s_te_live   = false;   /* pin proven to toggle at init */
static volatile bool     s_te_enable = true;    /* runtime gate (A/B toggle) */
static volatile uint32_t s_te_wait_us = 0;      /* cumulative us spent waiting, for /health */
#endif
/* The panel-write witness (flights fps bench, 2026-11-04): when the last wait
 * returned (the blanking edge this frame's bands chase), and one scan's length,
 * measured at init. A frame whose bands are still on the wire a whole scan after
 * the edge was overtaken by the panel's own scan-out: new pixels above the line,
 * old below. */
static volatile int64_t  s_te_edge_us;
static uint32_t          s_te_period_us;
static volatile uint32_t s_bench_wire_max_us;
static volatile uint32_t s_bench_overscan;
static volatile uint32_t s_bench_wired;
/* Each tile's last row, by its index this commit, and how far its landing trailed a
 * scan that left row 0 at the TE edge: (done - edge) - (row_end + 1) * scan / H.
 * Positive means a scan starting at the edge passed the tile's rows first. The TE
 * high and low lengths say which phase the edge opens. */
static volatile uint16_t s_tile_rend[64];
static volatile int32_t  s_bench_lag_max_us = INT32_MIN;
static volatile uint16_t s_bench_lag_row;
static volatile uint32_t s_bench_lag_tiles, s_bench_tiles_timed;
static uint32_t          s_te_high_us, s_te_low_us;
static uint64_t          s_loop_handler_us, s_loop_asked_us, s_loop_slept_us;

/* Block until the panel finishes a TE pulse (i.e. we are inside/just after
 * vertical blanking), so the queued QSPI write lands between scans. Ported from
 * orb-os's wait_for_te(): wait out the current HIGH, then wait out the LOW, so we
 * return on the rising edge that opens the blanking window. Bounded at 25 ms so a
 * missing pulse degrades to "no worse than tearing" instead of hanging the flush. */
static void wait_for_te(void)
{
#if defined(PIN_LCD_TE) && (PIN_LCD_TE >= 0)
    if (!s_te_live || !s_te_enable) {
        return;
    }
    const int64_t t0 = esp_timer_get_time();
    const int64_t deadline = t0 + 25000;                    /* 25 ms ceiling */
    while (gpio_get_level(PIN_LCD_TE) == 1 && esp_timer_get_time() < deadline) { }
    while (gpio_get_level(PIN_LCD_TE) == 0 && esp_timer_get_time() < deadline) { }
    s_te_edge_us = esp_timer_get_time();
    s_te_wait_us += (uint32_t)(s_te_edge_us - t0);
#endif
}

/* ---- Paced presentation and the hold log (the grid bench, plan §49.7) ----------
 *
 * A frame appears on the refresh edge its band DMA starts at (the wait below), so the
 * number of panel refreshes a frame stays up is the edge distance to the next one. At 60 Hz
 * only a rate that divides 60 holds every frame the same number of refreshes; anything else
 * wobbles. pace (tenths of a refresh) presents each frame exactly k refreshes after the last:
 * an early frame waits out the extra edges, a late one takes the next edge and the log
 * books it long. 75 alternates 7 and 8, the steadiest 8 fps a 60 Hz panel can show. The log
 * keeps every presented edge and a tag (bit 0: the frame carried a gear frame). */
#if CONFIG_ORB_DEBUG_HTTP
/* A minute at 20 fps is 1200 edges, and a verdict over less than the whole minute samples
 * only part of the seconds hand's turn (§49.15: 512 held the first ~25 s). In PSRAM: the
 * log is written once a frame and read once a run. */
#define HOLD_N 1536
static volatile int      s_pace10;
static int64_t           s_pace_last_edge;
static int               s_pace_acc;
static volatile uint8_t  s_tag_next;
static volatile bool     s_hold_rec;
EXT_RAM_BSS_ATTR static int64_t s_hold_t[HOLD_N];
EXT_RAM_BSS_ATTR static uint8_t s_hold_tag[HOLD_N];
static volatile uint32_t s_hold_n;
static bool (*volatile s_idle_hook)(int64_t deadline_us);
void display_set_idle_hook(bool (*fn)(int64_t deadline_us)) { s_idle_hook = fn; }
#endif
static void wait_for_te(void);
static void present_wait(void);

/* ---- Full-page refresh telemetry (benchmark) ----
 * One LVGL frame in PARTIAL mode is a burst of row-chunks: s_flush_in_flight goes
 * false->true on the first chunk of the frame, and the chunk flagged
 * lv_display_flush_is_last() closes it. We stamp t0 when the first chunk is
 * submitted, and when the DMA for the LAST chunk completes here we book the
 * elapsed time as that frame's refresh cost. Chunk DMAs on a single SPI bus
 * complete in submission order, so the trans-done following the last-chunk submit
 * is the last chunk's -> exactly one frame booked per frame. This spans the whole
 * commit path (TE wait + swap + repack + DMA); LVGL's own pixel fill happens in
 * lv_timer_handler before flush_cb and shows up between frames (in the measured
 * fps). Declared here (before the callback) because the callback books them. */
static volatile uint32_t s_bench_frames;
static volatile uint64_t s_bench_frame_us_total;
static volatile uint32_t s_bench_frame_us_max;
static volatile uint64_t s_bench_pix;      /* px handed to DMA (all chunks) */
static volatile uint32_t s_bench_chunks;   /* flush_cb calls (row-chunks)   */
static volatile uint64_t s_bench_submit_us;/* time spent inside flush_cb    */
/* Commit-phase breakdown of submit_us: where the ~145 ms sweep commit actually
 * goes (the fps line can only say "the flush is slow"). mirror = byte-swap of
 * each LVGL chunk into s_fb; hook = the clock's L4 composite; dma = the band
 * submits (bounce copies at queue depth 1, NOT the wire time -- the last
 * band's trans-done closes the frame window, so wire latency shows up in the
 * per-frame avg, not here); te = wait_for_te. */
static volatile uint64_t s_bench_mirror_us;
static volatile uint64_t s_bench_hook_us;
static volatile uint64_t s_bench_dma_us;
static volatile uint64_t s_bench_te_us;

/* ---- LVGL render window ------------------------------------------------------
 * The flush span minus mirror/te/dma is time spent OUTSIDE flush_cb, and the only
 * thing that runs there is LVGL rendering the next chunk. Naming it needs its own
 * clock: bill the gap between one flush_cb exit and the next entry, against the
 * pixels LVGL actually drew (the chunk areas). The result in us/kpx separates the
 * two candidate causes of the residual -- a plate re-blit is a straight copy and
 * lands near the mirror's own rate, while a rotated/alpha transform re-samples
 * every texel and costs an order more. orb_sched.c:222 already bills the plate
 * re-blit at "~250-300 cycles each" for L4 dials; this measures the claim on a
 * dial that uses no L4 at all. Inter-frame idle is NOT billed: the window is
 * re-armed at each frame start. */
static volatile uint64_t s_bench_render_us;
static volatile uint64_t s_bench_render_px;
static int64_t           s_render_t0;      /* 0 = window not armed */

#if DISPLAY_CADENCE_PROBE
/* Per-committed-frame record, booked at the last-band DMA completion (the
 * same site that bumps s_bench_frames). gap is the cadence itself; the rest
 * decompose it: gap = idle + dur, dur = sub + (LVGL re-render waits) and
 * sub's own phases are mirror/hook/te/dma, so a fat second is localisable
 * without a second capture. */
typedef struct {
    uint32_t gap, dur, idle, te, dma, sub, mir, hook, px;
    uint16_t ch, bands;
} cad_rec_t;
#define CAD_RING 64
static cad_rec_t s_cad_ring[CAD_RING];
static volatile uint8_t s_cad_head, s_cad_tail;   /* ISR produces, task drains */
/* Commit-start baselines, snapshotted when the first chunk opens a frame. One
 * frame is in flight at a time (LVGL blocks until flush_ready), so plain
 * statics across the task/ISR pair are race-free. */
static int64_t  s_cad_prev_done, s_cad_start;
static uint64_t s_cad_te0, s_cad_dma0, s_cad_sub0, s_cad_mir0, s_cad_hook0;
static uint64_t s_cad_pix0;
static uint32_t s_cad_ch0;
static uint8_t  s_cad_bands;
#endif
static volatile int64_t  s_frame_t0_us;
static volatile bool     s_last_pending;   /* last chunk submitted, awaiting DMA-done */

/* ---- Frame coalescing state (see lvgl_flush_cb) --------------------------
 * A single LVGL PARTIAL refresh hands us one row-chunk per flush_cb call (an
 * object taller than the 40-line buffer, or several disjoint invalid areas --
 * a hand's swept wedge, every GIF delta rect, the color swatch). Each chunk
 * used to be its own esp_lcd_panel_draw_bitmap: on the QSPI bus that per-call
 * serialization (~5.5 ms setup each) dominated the frame at ~17 calls -> 8 fps,
 * AND the rotated wedges/rects have odd x-bounds, so each flush widened to an
 * even column and restored the pad column from the panel mirror -- which the
 * not-yet-flushed neighbouring chunk had not updated yet, leaving a 1 px stale
 * hairline that walked as the box swept.
 *
 * Fix: coalesce. Mirror every chunk into the full-frame s_fb mirror as it
 * arrives (marking its rows dirty), release that LVGL buffer immediately, and
 * on the LAST chunk DMA the dirty rows merged into <= DB_MAX_BANDS full-width
 * horizontal bands taken straight from s_fb. Full-width (x=0..465) is always
 * even, so no pad column is ever synthesized and the stale-hairline race is
 * structurally impossible; and the whole frame commits behind a single TE wait
 * in one blanking window. s_fb is a complete mirror at that point, so every
 * byte we DMA is exactly what belongs on the glass. */
#define DB_MAX_BANDS 5

/* The x axis is already guarded for exactly this: the comment in dma_dirty_bands
 * notes bands are full-width so x is "always even" and "no odd pad column is
 * ever synthesized -> the stale-hairline race is structurally impossible". The
 * CO5300 drives 2 pixels per clock on both axes, so ROWS need the same
 * discipline, and nothing was giving it: the panel driver programs
 * RASET = (r0, r1) verbatim, so a band that begins on an ODD row -- which happens
 * whenever a dirty run starts off an odd row, i.e. constantly, since the
 * carriage's box moves by whole pixels -- addresses its window one row off and
 * paints correct pixels onto the wrong rows. That is the whole-row bob.
 * Snapping each band's edges to even (r0 down, r1 up) costs at most one extra
 * row of DMA per band and keeps the coalescing win; forcing a full-page flush
 * cures the bob too but throws away ~460k px/s of it. */
#define DB_EVEN_BANDS 1

/* Send each tile's DIRTY COLUMNS instead of the whole row width. Rows stay the
 * unit of dirty bookkeeping (that is what keeps the stale-hairline race out),
 * but a band's columns were always billed 0..465 regardless of where the ink
 * is. A rotated hand dirties a swept wedge, so a hand tick paid 466 px a row
 * for ink confined to the wedge: measured 284.6 dirty rows = 134,312 px = 61.9%
 * of the panel per frame (tools/bench/xclip_model.py over real mirror frames).
 * Per-TILE (not per-band) union of the rows' extents bills 79,511 px = 41%
 * less, and the tile loop already exists. Full width remains the floor for any
 * row whose extent no caller told us about -- a clock mark, a forced row, the
 * whole-page redraw -- so an L4 or GIF dial is unaffected byte for byte.
 *
 * MEASURED AND DECLINED FOR TEMPO: shipped off, kept as a one-character A/B.
 * Paired bench (orb-A, live Station, arms proven from each capture's own boot
 * line, both read over the same 8-19 s window of device time, via
 * tools/bench/ab_xclip.py):
 *   px/frame  95,714 -> 67,366  (-29.6%)
 *   dma          98 -> 78 ms/s  (-20.5%)
 *   te           72 -> 68 ms/s  ( -5.2%)
 *   fps         7.82 -> 7.45    (flat; both arms ranged [6-11], n=33)
 * The byte cut is real and the tempo cut is not, because the frame is ~90% LVGL
 * render (render ms/s 899 at 414 kpx/s = 2,170 us/kpx) and only ~10% band
 * submit. It also cannot be rescued by funding the tile ring: at steady state
 * the boot card mount leaves ONE buffer ("re-funded short: 1 of 2 buffers,
 * flushes serialize", t=7.2 s), which is why the narrower per-row copies sit on
 * the critical path -- and a depth-2 ring moves DMA off the path altogether,
 * which removes the last reason this could ever pay in fps. Its future is a
 * no-card dial or a build billed by the byte, not a faster dial. The real lever
 * is the render phase; see docs/app-platform-plan.md §29.
 * Set to 1 to enable. With 0 the commit is byte-identical to the shipped path. */
#define DB_XCLIP 0

static uint8_t  s_dirty_row[SCREEN_HEIGHT];   /* row marked this frame (task ctx) */

#if DB_XCLIP
/* Per-row dirty column window, valid only where s_dirty_row[r]. Empty is
 * x0 > x1. int16: a 466-px row index, and 932 B a table is the whole cost. */
static int16_t  s_dirty_x0[SCREEN_HEIGHT];
static int16_t  s_dirty_x1[SCREEN_HEIGHT];

/* Union one mark into the row set. Extents only ever GROW within a frame, so a
 * later mark can never lose coverage the way a plain overwrite would. */
static inline void mark_dirty_row(int32_t r, int32_t x0, int32_t x1)
{
    if (!s_dirty_row[r]) {
        s_dirty_row[r] = 1;
        s_dirty_x0[r] = (int16_t)x0;
        s_dirty_x1[r] = (int16_t)x1;
        return;
    }
    if (x0 < s_dirty_x0[r]) s_dirty_x0[r] = (int16_t)x0;
    if (x1 > s_dirty_x1[r]) s_dirty_x1[r] = (int16_t)x1;
}
#endif
static volatile int s_band_inflight;          /* bands DMA'd, awaiting trans-done  */
static bool     s_coalesce_mode = false;       /* true when the PSRAM mirror exists */

/* ---- L1: tile the coalesced bands through internal-DMA scratch ----------------
 * Submitting a band straight from the PSRAM mirror makes the SPI master
 * bounce-copy every 37 KB bus chunk (see the trans_queue_depth comment in
 * display_init): the bounce memcpy runs on the submitting task, serializes
 * behind the queue at depth 1, and costs ~30 ms/frame. Instead copy each band
 * in TILE_ROWS-row tiles into a ring of TILE_BUFS MALLOC_CAP_DMA ping-pong
 * buffers and submit those: the source is DMA-capable so the driver does zero
 * bounce work, and trans_queue_depth == the number of buffers we actually got
 * lets a later tile's command phase overlap an earlier tile's DMA. Note the
 * GPSPI bus drives ONE transaction at a time, so buffers beyond 2 buy headroom,
 * not throughput: measured, depth 3/4 left submit/s identical (the per-tile cost
 * is the fixed esp_lcd command/CS setup, not queue depth). A tile of
 * TILE_ROWS x 466 x 2 = 37,280 B equals the bus max_transfer_sz, so each tile
 * is ONE spi transaction and gets exactly ONE trans-done callback
 * (lcd_spi_post_trans_color_cb fires only on the last chunk, and hands
 * edata = NULL -- the driver gives us no buffer identity, so buffer reuse is
 * guarded ourselves): before writing tile t into buffer t % s_tiles_n we wait
 * until s_tile_done proves that buffer's previous tile's DMA completed.
 * Transactions retire strictly in FIFO order, so the callback count alone is
 * the proof. We allocate up to TILE_BUFS but drive the ring with s_tiles_n (how
 * many actually allocated), so a heap shortfall degrades to depth 2 rather
 * than the 30 ms/frame PSRAM-direct path; tiles disabled entirely (fewer than
 * 2 buffers) fall back to the proven PSRAM-direct submit at queue depth 1. */
#define USE_DMA_TILES 1            /* flip to 1 once the L0 baseline is captured */
#define TILE_ROWS     20           /* 466*20*2 == LVGL buf_bytes == bus max xfer */
#define TILE_BUFS      2           /* ring depth to attempt (bus is serialized: >2 is free headroom, not more fps) */
_Static_assert(TILE_ROWS == LVGL_BUF_LINES,
               "tile must exactly fill the LVGL buffer (= bus max_transfer_sz): "
               "one draw_bitmap == one SPI transaction == one trans-done");
_Static_assert(TILE_BUFS >= 2, "ring must hold at least 2 buffers to overlap DMA");
static uint16_t    *s_tile[TILE_BUFS] __attribute__((unused)); /* used when USE_DMA_TILES */
static volatile uint32_t s_tile_done;   /* tile trans-dones this commit (task resets) */
static int          s_tiles_n __attribute__((unused)); /* buffers actually allocated */
static bool         s_tiles_ok __attribute__((unused)); /* s_tiles_n >= 2, ring enabled */

/* ---- Tile-ring loan: internal DMA RAM handed to the SD bus -------------------
 * The ring is the largest freeable block of internal DMA RAM on the board
 * (TILE_BUFS x 18,640 B, allocated at MALLOC_CAP_INTERNAL|MALLOC_CAP_DMA), and
 * the SD driver's bring-up allocates small DMA-capable buffers out of the same
 * pool. The measured refusal is 125 bytes with 4,315 bytes free (docs/
 * app-platform-plan.md §17.5), so the shortage is CONTIGUITY, not total: no
 * radio buffer size produces a block that small, and the radio has to stay up
 * because the upload is the thing asking. Lending the ring produces two
 * contiguous 18,640 B blocks on command and costs the radio nothing.
 *
 * While lent, a flush must be DROPPED, not routed to PSRAM-direct. Direct
 * submit needs trans_queue_depth == 1 (see the queue-depth policy comment in
 * display_init); this loan path runs on a board whose IO was created at depth
 * s_tiles_n == 2, and at depth > 1 the SPI master's bounce copies pile up and
 * consume the internal DMA RAM the card is borrowing -- the loan would pay for
 * the stall and the stall would take the money back. Dropping is cheap because
 * the CO5300 holds its own GRAM: the glass keeps showing the last committed
 * frame, s_fb keeps taking every pixel meanwhile, and the whole page is re-sent
 * when the ring is funded back (s_ring_redraw).
 *
 * Refcounted, so a caller that holds the ring across an operation which itself
 * takes the card lock is not undercut by that inner return: only the outermost
 * lend frees, and only the outermost return re-funds. Today the one borrower is
 * orb_sd_lock() itself, which is never recursive, so the count only ever reaches
 * 1 -- it is there so the next borrower cannot corrupt the state of the first.
 *
 * s_ring_mux guards the ring against the LVGL task, which runs at priority 5
 * and preempts the worker asking for the loan: the ring is freed only with the
 * mutex held and only after the in-flight tiles have retired. */
static SemaphoreHandle_t s_ring_mux;
static int               s_ring_loan;      /* >0 == ring lent (nesting depth)  */
static bool              s_ring_parked;    /* flush path must drop, not submit */
static bool              s_ring_dropped;   /* at least one frame was dropped   */
static bool              s_ring_redraw;    /* first funded flush re-sends all  */
static size_t            s_ring_bytes;     /* one tile, remembered for restore */
static size_t            s_ring_freed;     /* bytes the current loan returned  */
/* When the last loan closed. The ring is re-funded by the flush path, not by the
 * return: see ring_refund_due(). 0 = no deferred refund pending. */
static int64_t           s_ring_returned_us;
/* One tile handed to the card by pointer (display_tile_lend), or NULL. While it is out
 * the ring runs on the other tile alone (s_tiles_n == 1, the depth-1 mode a short
 * refund already uses) and nothing is freed: the heap never sees the hole. */
static uint16_t         *s_tile_lent;

/* Rows the clock's commit-time painter marks between commits (display_mark_rows
 * while no LVGL frame is in flight). The commit-time frame-start snapshot in
 * lvgl_flush_cb folds them into s_dirty_row so a mark made in tick context,
 * before the frame's first chunk arrives, still rides this frame's band set. */
static uint8_t s_push_row[SCREEN_HEIGHT];
static volatile bool s_glass_held;   /* display_glass_hold: the carousel owns the panel */
static volatile uint32_t s_held_frames; /* LVGL frames that reached the mirror while held */
#if CONFIG_ORB_DEBUG_HTTP
/* While the glass is held, the mirror is not the glass: the direct capture reads this
 * copy of the last display_fx_frame instead, so a bench grab shows the carousel. */
static uint16_t *s_fx_shadow;
static bool      s_fx_shadow_next;   /* copy only the next frame: a settled one */
#endif

/* Rows the LVGL chunk path mirrored into s_fb THIS frame (LVGL rendered them
 * itself). The clock's commit-time flush gate must never un-dirty such a
 * row: its pixels came from LVGL's renderer and the panel has not seen them,
 * however the clock's own before/after compare turns out. Cleared at the
 * frame-start fold, set as chunks are mirrored. */
static uint8_t s_chunk_row[SCREEN_HEIGHT];


/* ---- esp_lcd color-transfer-done callback (QSPI DMA finished) ---- */
static bool IRAM_ATTR on_color_trans_done(esp_lcd_panel_io_handle_t io,
                                          esp_lcd_panel_io_event_data_t *edata,
                                          void *user_ctx)
{
    /* Count every retire, whoever submitted it: the ping-pong write-guard in
     * dma_dirty_bands and the wait in display_band_commit read the same FIFO
     * proof (one cb per draw_bitmap — a tile, a fallback PSRAM submit, and a
     * committed overlay band are each one bus transaction). §32.5 hoisted this
     * line out of the coalesce branch, where it had left every other submitter
     * uncalled. */
    if (s_band_inflight > 0) {
        if (s_te_edge_us && s_te_period_us && s_coalesce_mode) {
            const uint32_t rend = s_tile_rend[s_tile_done & 63u];
            const int32_t lag = (int32_t)(esp_timer_get_time() - s_te_edge_us) -
                                (int32_t)((rend + 1u) * s_te_period_us / SCREEN_HEIGHT);
            if (lag > s_bench_lag_max_us) { s_bench_lag_max_us = lag; s_bench_lag_row = (uint16_t)rend; }
            if (lag > 0) s_bench_lag_tiles++;
            s_bench_tiles_timed++;
        }
        s_band_inflight--; s_tile_done++;
    }
    if (s_coalesce_mode) {
        /* The only DMA that reaches here is the coalesced last-chunk band push.
         * Release the LVGL buffer (which LVGL re-arms for the NEXT frame) only
         * once the final band's DMA has completed, so the next frame cannot
         * mirror over s_fb while these bands are still being read out of it. */
        if (s_band_inflight == 0 && s_last_pending) {
            s_last_pending = false;
            lv_display_flush_ready((lv_display_t *)user_ctx);
            const uint32_t dur = (uint32_t)(esp_timer_get_time() - s_frame_t0_us);
            s_bench_frames++;
            s_bench_frame_us_total += dur;
            if (dur > s_bench_frame_us_max) s_bench_frame_us_max = dur;
            if (s_te_edge_us) {
                const uint32_t wire = (uint32_t)(esp_timer_get_time() - s_te_edge_us);
                if (wire > s_bench_wire_max_us) s_bench_wire_max_us = wire;
                if (s_te_period_us && wire > s_te_period_us) s_bench_overscan++;
                s_bench_wired++;
            }
#if DISPLAY_CADENCE_PROBE
            {
                const int64_t done = esp_timer_get_time();
                const uint8_t nh = (uint8_t)((s_cad_head + 1) % CAD_RING);
                if (nh != s_cad_tail) {          /* full: drop, never stall the ISR */
                    cad_rec_t *r = &s_cad_ring[s_cad_head];
                    r->gap   = s_cad_prev_done ? (uint32_t)(done - s_cad_prev_done) : 0;
                    r->dur   = dur;
                    r->idle  = s_cad_prev_done ? (uint32_t)(s_cad_start - s_cad_prev_done) : 0;
                    r->te    = (uint32_t)(s_bench_te_us     - s_cad_te0);
                    r->dma   = (uint32_t)(s_bench_dma_us    - s_cad_dma0);
                    r->sub   = (uint32_t)(s_bench_submit_us - s_cad_sub0);
                    r->mir   = (uint32_t)(s_bench_mirror_us - s_cad_mir0);
                    r->hook  = (uint32_t)(s_bench_hook_us   - s_cad_hook0);
                    r->px    = (uint32_t)(s_bench_pix       - s_cad_pix0);
                    r->ch    = (uint16_t)(s_bench_chunks    - s_cad_ch0);
                    r->bands = s_cad_bands;
                    s_cad_prev_done = done;
                    s_cad_head = nh;
                }
            }
#endif
        }
    } else {
        /* Fallback: one DMA per chunk, released as each completes (LVGL's own
         * double-buffer wait keeps the next chunk off the in-flight buffer). */
        lv_display_flush_ready((lv_display_t *)user_ctx);
        if (s_last_pending) {
            s_last_pending = false;
            const uint32_t dur = (uint32_t)(esp_timer_get_time() - s_frame_t0_us);
            s_bench_frames++;
            s_bench_frame_us_total += dur;
            if (dur > s_bench_frame_us_max) s_bench_frame_us_max = dur;
        }
    }
    return false;   /* no yield needed */
}

/* ---- the band-commit seam for painters outside LVGL (§32.5) ------------------
 *
 * The boot overlay reuses one 466x24 DMA buffer for every band it paints, and
 * a progress frame paints three back to back: stage, percent, bar. At
 * trans_queue_depth > 1 a returning draw_bitmap only means QUEUED, so the next
 * band's stamp lands on the previous band's in-flight wire bytes and the glass
 * shows correct lines arriving on each other's rows — what the bench operator
 * watched through the store of 2026-10-23. The LVGL path cannot suffer this
 * (its bands come out of s_fb, and the tile ring guards reuse off s_tile_done);
 * the overlay needs the same discipline, and this seam is it. Hold the ring
 * mutex so no LVGL commit interleaves, let other submitters' in-flight
 * transactions retire, submit, and do not return until THIS transaction's cb
 * has fired — FIFO order makes the counter the proof, exactly as the L1 comment
 * above the TILE_ROWS define argues. At queue depth 1 the submit already
 * blocked and its cb has run inline by the time we look.
 */
esp_err_t display_band_quiet(void)
{
    /* §32.5 residual (a): the ONE reused overlay band belongs to its DMA until
     * that transaction retires. A caller about to STAMP that buffer must drain
     * first — display_band_commit's own drain runs after the stamp, so on the
     * frame after a starved commit the stale DMA would read the new bytes.
     * Deliberately outside the ring mutex: it waits for retirement, it does not
     * submit, and holding the mutex while polling would starve every LVGL
     * commit behind a bus that is retiring anyway. 500 ms matches the commit
     * ceiling; on timeout the buffer may still be in flight and the caller
     * must abandon the frame, never stamp. */
    int64_t t0 = esp_timer_get_time();
    while (s_band_inflight > 0 && esp_timer_get_time() - t0 < 500000) vTaskDelay(1);
    return (s_band_inflight == 0) ? ESP_OK : ESP_ERR_TIMEOUT;
}

static esp_err_t band_commit_here(int y, int rows, const uint16_t *band)
{
    if (s_ring_mux) xSemaphoreTake(s_ring_mux, portMAX_DELAY);
    /* Start from a quiet bus, so s_tile_done can advance only for our own
     * transaction. 500 ms outlasts a full frame of tiles: whoever is inflight
     * here retired before the mutex was ours and is seconds from done. */
    int64_t t0 = esp_timer_get_time();
    while (s_band_inflight > 0 && esp_timer_get_time() - t0 < 500000) vTaskDelay(1);
    if (s_band_inflight > 0) {
        /* Still not quiet. Submitting here would compute `want` against a
         * counter someone else's transaction can advance, and the wait below
         * could return a false ESP_OK while OUR band still rides the wire —
         * the same restamp-in-flight race this seam exists to stop. Refuse
         * the submit instead: the caller abandons the frame and re-enters
         * through display_band_quiet(), which waits for the stale
         * transaction to retire before anything stamps the buffer again. */
        ESP_LOGW(TAG, "band at r%d refused: the bus is not quiet", y);
        if (s_ring_mux) xSemaphoreGive(s_ring_mux);
        return ESP_ERR_TIMEOUT;
    }
    const uint32_t want = s_tile_done + 1u;
    s_band_inflight++;
    esp_err_t e = esp_lcd_panel_draw_bitmap(s_panel, 0, y, SCREEN_WIDTH, y + rows, band);
    if (e != ESP_OK) {
        if (s_band_inflight > 0) s_band_inflight--;   /* refused pre-cb; no cb will come */
    } else {
        /* Always wait for THIS transaction's own trans_done, whatever the tile
         * ring is doing. §32.5 used to gate this on s_tiles_ok and, when the
         * ring was parked (an SD store parks it), fall through to a "depth 1:
         * blocked submit, cb ran" decrement that trusted the callback had
         * already run inline. That premise is false: esp_lcd_new_panel_io_spi
         * froze io_cfg.trans_queue_depth at panel-create from the ring funded
         * BEFORE the card mounted (measured 2 on this board), and a later park
         * or a short refund never lowers it. A returning draw_bitmap therefore
         * still means QUEUED, and dropping the inflight count without the
         * retire proved by `want` let the caller re-stamp the ONE reused s_band
         * while its DMA was still reading it — the bar's green pixels latched
         * into the LINE2 band ~24 rows up, the double green line the operator
         * watched through every store since. The count is the same proof the
         * coalesce path uses (line 305): on_color_trans_done advances
         * s_tile_done for any submitter while a band is inflight, independent
         * of the ring, so the wait holds at depth 1, depth 2, and parked. */
        t0 = esp_timer_get_time();
        while (s_tile_done < want && esp_timer_get_time() - t0 < 500000) vTaskDelay(1);
        if (s_tile_done < want) {
            /* Late, not gone: the cb balances the inflight count when it
             * arrives, so we do NOT decrement it here. But this band has NOT
             * retired, so its DMA still owns the caller's buffer — returning
             * ESP_OK here would tell the boot overlay the stamp landed and let
             * it re-stamp the one reused s_band in flight. Report the
             * starvation as an error so the caller skips the frame rather than
             * corrupting the next one; a QSPI that never retires leaves no other
             * trace, and this line is the store screen's error report. */
            ESP_LOGW(TAG, "band at r%d did not retire within 500 ms", y);
            e = ESP_ERR_TIMEOUT;
        }
    }
    if (s_ring_mux) xSemaphoreGive(s_ring_mux);
    return e;
}

/* ---- The band seam's core hop (DISPLAY_LCD_CORE, display.h) ----
 * Every acquire of the LCD bus must run on the core its trans-done ISR lives
 * on, or IDF's spi_bus_lock can lose the hand-off and park the acquirer for
 * good (the overnight freeze of 2026-11-02). LVGL is pinned there; the band
 * seam's callers are not -- the boot overlay runs on app_main (CPU0) and the
 * store's progress frames on whichever unpinned task runs the store. So every
 * caller hands its band to s_band_task, pinned to the LCD core, and blocks
 * until it answers. Every one, not "every one seen off core 1": an unpinned
 * task seen on core 1 can migrate before its acquire, and asking a task's
 * affinity links xTaskGetCoreID into IRAM for a case no caller has.
 *
 * The request rides the task notification as a pointer to the caller's own
 * stack frame, so the hop adds no queue and no .bss beyond the handle (the
 * boot margin at esp_wifi_start is ~2 KB): 4 B of internal RAM in all,
 * measured against the build without it. Its stack and TCB are PSRAM: it
 * never touches flash, and every caller sleeps on it while it runs. */
typedef struct {
    int y, rows;
    const uint16_t *band;
    esp_err_t e;
    TaskHandle_t caller;
} band_req_t;

static TaskHandle_t s_band_task;

static void band_task(void *arg)
{
    (void)arg;
    for (;;) {
        /* Take, not Wait: it returns the value too, and is already linked --
         * xTaskNotifyWait would add 236 B of kernel IRAM to a ~2 KB margin. */
        band_req_t *r = (band_req_t *)ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        if (!r) continue;
        r->e = band_commit_here(r->y, r->rows, r->band);
        xTaskNotifyGive(r->caller);
    }
}

static void band_task_start(void)
{
    if (s_band_task) return;
    if (xTaskCreatePinnedToCoreWithCaps(band_task, "lcd_band", 4096, NULL, 5,
                                        &s_band_task, DISPLAY_LCD_CORE,
                                        MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT) != pdPASS) {
        s_band_task = NULL;
        ESP_LOGE(TAG, "lcd_band task not started: overlay bands commit on the caller's core");
    }
}

esp_err_t display_band_commit(int y, int rows, const uint16_t *band)
{
    if (!s_panel || !band || rows <= 0 || y < 0 || y + rows > SCREEN_HEIGHT) {
        return ESP_ERR_INVALID_ARG;
    }
    if (!s_band_task) return band_commit_here(y, rows, band);
    band_req_t r = { .y = y, .rows = rows, .band = band, .e = ESP_FAIL,
                     .caller = xTaskGetCurrentTaskHandle() };
    ulTaskNotifyTake(pdTRUE, 0);                    /* no stale give answers us */
    /* One request at a time: a second caller retries until the hop is free. */
    while (xTaskNotify(s_band_task, (uint32_t)&r, eSetValueWithoutOverwrite) != pdPASS)
        vTaskDelay(1);
    ulTaskNotifyTake(pdTRUE, portMAX_DELAY);        /* band_commit_here is bounded (2 x 500 ms) */
    return r.e;
}


/* ---- LVGL 9 flush callback ----
 *
 * The CO5300 over QSPI requires each flush window to start on an EVEN column
 * and span an EVEN number of columns: the SPI GDMA engine in quad mode needs a
 * transfer length that is a multiple of 4 bytes (2 px * 2 B). When LVGL renders
 * a partial region with an odd x-start or odd width (e.g. the centered clock
 * label), flushing it verbatim shears/slants every row. The Arduino reference
 * lib solves this with a rounder_cb; LVGL 9 dropped rounder_cb, so we align the
 * rectangle here and re-pack the pixel rows into an even-width scratch buffer.
 *
 * Padding columns are filled black — invisible on the true-black AMOLED clock.
 */
/* RGB565 byte order.
 *
 * The CO5300 wants each 16-bit pixel sent big-endian over the wire (RRRRRGGG
 * byte first, then GGGBBBBB). The esp_lcd driver's draw_bitmap is a verbatim
 * tx_color — it does no reordering — and LVGL on the little-endian S3 stores
 * RGB565 low-byte-first. So every pixel we hand the panel is byte-swapped.
 *
 * This is invisible for grayscale (white/black text, the 0x1818/0x8080/0x9090
 * chips): those values are byte palindromes, so swapping them changes nothing.
 * It only betrays itself on saturated hues — which is why the clock looked
 * fine while the color picker's swatch was "way off". lv_color_hsv_to_rgb is
 * correct; the wire order was the culprit.
 *
 * We swap in place on px_map. Safe because LVGL re-renders the entire flush
 * rect from its own (unswapped) color state on every flush, so a given pixel
 * is only ever swapped once immediately before its DMA — never twice. */
static inline void rgb565_swap(uint16_t *px, size_t count)
{
    for (size_t i = 0; i < count; i++) {
        px[i] = (uint16_t)((px[i] >> 8) | (px[i] << 8));
    }
}

/* A single LVGL refresh can hand us several row-chunks (an object taller than
 * the partial buffer, e.g. the 170px swatch with a 40-row buffer, arrives as
 * ~5 calls). If we gate EVERY chunk on its own blanking, the chunks land in
 * ~5 different vertical-blanking periods — the DMA itself is quick (~3ms) but
 * each wait_for_te() can stall up to a whole frame. The panel then scans out
 * the top of the object in its new colour for ~30ms while the lower chunks are
 * still the previous colour: a horizontal split line that lingers while you
 * turn the knob fast.
 *
 * So we gate on TE only for the FIRST chunk of a frame and let the remaining
 * chunks of that same frame stream back-to-back (they're already serialized by
 * flush_ready). One frame = one blanking window, so the whole object commits
 * together. lv_display_flush_is_last() tells us when the frame's last chunk has
 * been handed over, which re-arms the gate for the next frame. Single-chunk
 * flushes (the clock label) are always "first and last", so their behaviour is
 * unchanged — this only affects tall multi-chunk objects. */
static bool s_flush_in_flight = false;

/* Fallback (no PSRAM mirror) path only: gates the single per-frame TE wait when
 * chunks are pushed one-by-one instead of coalesced at commit. */
static bool s_flush_in_flight_pad_gate_done = false;



/* Mirror one flush chunk's pixels into the full-frame panel mirror s_fb. LVGL
 * hands px_map as w*h contiguous wire-order-needful RGB565 (stride == w), the
 * byte-swapped-into-wire-order copy the panel wants is written straight into
 * s_fb at its true (x,y). Row stride of s_fb is SCREEN_WIDTH so a full-width
 * band is later DMA-able as one contiguous run without a repack scratch. */
static void mirror_chunk(int32_t x1, int32_t y1, int32_t w, int32_t h,
                         const uint16_t *src, int32_t stride)
{
    for (int r = 0; r < h; r++) {
        uint16_t *d = &FB(x1, y1 + r);
        const uint16_t *s = src + (size_t)r * stride;
        for (int c = 0; c < w; c++) {
            uint16_t v = s[c];
            d[c] = (uint16_t)((v >> 8) | (v << 8));
        }
    }
}

/* Coalesce the rows marked dirty this frame into <= DB_MAX_BANDS full-width
 * horizontal bands and DMA each straight from s_fb. Returns the band count
 * issued (>=1 always, so a frame with nothing dirty still reports cleanly). */
/* Re-fund the tile ring. Caller holds s_ring_mux. Used by display_dma_return()
 * and, when the card has not given the memory back, retried by the flush path
 * (which is the only other place allowed to allocate the ring, because it runs
 * on the LVGL task).
 *
 * One buffer is accepted, and it is the case that matters. A mounted card keeps
 * ~53 KB of the internal DMA pool, so after the mount this board can fund ONE
 * 18,640 B tile and never two (measured post-mount largest block 19,456 B). A
 * refund that insisted on two was never satisfiable after a successful mount --
 * the dial stayed dropped forever, the clock never reached its first paint, and
 * with CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y the bootloader rolled the whole
 * image back. Observed on orb-A 2026-10-14 for exactly that reason.
 *
 * A single tile is safe: the ring write-guard takes nbuf == 1 as "buffer 0 holds
 * the last tile", so every submit waits for the previous trans-done. That is
 * depth-1 serialization at DEPTH-1 IN PRACTICE while the IO object still says 2,
 * because only one transaction is ever outstanding -- no bounce copy, which is
 * the whole reason a loan must not fall back to PSRAM-direct. */
static bool ring_refund_due(void);   /* the network's window; defined by display_dma_return */

static esp_err_t ring_refund(void)
{
    if (!s_ring_bytes) return ESP_ERR_NOT_FOUND;      /* init never funded it   */
    uint16_t *t[TILE_BUFS] = { NULL };
    int n = 0;
    for (int i = 0; i < TILE_BUFS; i++) {
        t[i] = heap_caps_malloc(s_ring_bytes, MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA);
        if (!t[i]) break;
        n++;
    }
    if (n == 0) return ESP_ERR_NO_MEM;
    if (n < TILE_BUFS)
        ESP_LOGW(TAG, "tile ring re-funded short: %d of %d buffers, flushes serialize",
                 n, TILE_BUFS);
    for (int i = n; i < TILE_BUFS; i++) { free(t[i]); t[i] = NULL; }
    for (int i = 0; i < TILE_BUFS; i++) s_tile[i] = t[i];
    s_tiles_n   = n;
    s_tiles_ok  = true;
    s_ring_parked = false;
    s_tile_done = 0;
    s_band_inflight = 0;
    /* Set from s_ring_dropped, not unconditionally: a mount or a directory scan
     * that never spanned a frame costs the dial nothing at all, which matters
     * because this loan now rides the card lock and GET /themes takes it. An
     * unconditional full page would put a ~107 ms repaint behind every cheap
     * read. The mirror is not re-sent on a loan that dropped nothing, because
     * every frame that asked did get through. */
    if (s_ring_dropped) s_ring_redraw = true;
    s_ring_dropped = false;
    ESP_LOGI(TAG, "tile ring back: %d x %u B (largest internal DMA block %u B)",
             n, (unsigned)s_ring_bytes,
             (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA));
    return ESP_OK;
}

/* Band submit, guarded by the loan mutex: a borrow from another task cannot
 * free the ring while this window is inside it. */
static int dma_dirty_bands_locked(lv_display_t *disp);

/* ---- rim lanes: the ring's own refresh (docs/specs/rim-design.md §5, rim-3) ------
 *
 * A ring step used to cost 463 whole rows because the flush keeps one dirty span per row: the
 * 10k pixels the ring actually changed were carried by 215k pixels it did not. rim-2 gave the
 * annulus a cover of even-aligned rectangles (ring_lanes()); this is how they reach the glass.
 *
 * One decision shapes everything below: the batch rides the flush's own commit. That is the one
 * place which has already waited for the TE edge, already holds s_ring_mux, and already has the
 * tile ring's write-guard in hand, so the lanes go out after the commit's bands, in row order
 * (the panel scans top to bottom; submitting in scan order is what keeps a tear line honest when
 * a batch spans an edge), out of the same two internal-DMA tiles, and under the same
 * s_band_inflight / s_tile_done bookkeeping. A lane is one tile, so it is one transaction and one
 * trans-done, and the frame's flush_ready still comes from on_color_trans_done.
 *
 * The pixels are the mirror's, with orb_ring_disp_stamp() blended into them on the way out --
 * the same call the tile loop makes, over the same wire-order RGB565, so there is exactly one
 * blend in the tree and s_fb is never written. A lane whose rows this commit already
 * sent whole is DROPPED, because those tiles left with the ring already stamped into them at this
 * step's alpha: covered means sent, and re-sending the same pixels narrow would double the
 * windows to buy nothing (§5.3).
 *
 * Zero new internal RAM, the whole point of reusing the tile ring: no new internal statics (the
 * two counters here are PSRAM), no new DMA allocations, no new task, and no fallback that needs
 * one -- when the tiles cannot carry the batch the ring takes display_mark_rows() back. */
EXT_RAM_BSS_ATTR static uint32_t s_ring_batch_us;   /* the last lane batch's wall time         */

bool display_ring_lanes_ready(void)
{
#if USE_DMA_TILES
    /* Two tiles, a mirror to read, and a ring the card has not taken: exactly what the tile
     * flush needs, and the same condition its own degradation is built from. A one-buffer ring
     * cannot prove a lane's buffer free while the next band waits on that same tile, so lanes
     * are a two-buffer feature, like the copy arc's stamping. */
    return s_ring_mux && s_coalesce_mode && s_fb && s_tiles_n == 2 && !s_ring_parked;
#else
    return false;
#endif
}

uint32_t display_ring_last_batch_us(void) { return s_ring_batch_us; }

/** This commit's bands, as a row test: does any one of them cover [y0, y1] whole? */
static bool band_covers(const int32_t *r0, const int32_t *r1, int bands, int y0, int y1)
{
    for (int i = 0; i < bands; i++)
        if (r0[i] <= y0 && y1 <= r1[i]) return true;
    return false;
}

/** A lane the panel may be asked for: even start column and row, even width and height (the
 *  CO5300 clocks 2 px per cycle on both axes and CASET/RASET are programmed verbatim), inside
 *  the glass, and small enough for one tile. The geometry guarantees all of it (rim-2 §4.1), so
 *  a lane that fails here means the cover was corrupted and the honest answer is to lose pixels,
 *  never to shear a line. Counted and logged: a silent skip is a ring with a hole in it. */
static bool lane_legal(const orb_ring_lane_t *L)
{
    if (!L || L->x0 < 0 || L->y0 < 0 || L->x1 >= SCREEN_WIDTH || L->y1 >= SCREEN_HEIGHT) return false;
    if (L->x1 < L->x0 || L->y1 < L->y0) return false;
    if ((L->x0 & 1) || (L->y0 & 1)) return false;
    if (((L->x1 - L->x0 + 1) & 1) || ((L->y1 - L->y0 + 1) & 1)) return false;
    const int64_t px = (int64_t)(L->x1 - L->x0 + 1) * (L->y1 - L->y0 + 1);
    return px * 2 <= (int64_t)s_ring_bytes;
}


/** §5.1's call. LVGL task, s_ring_mux held, inside the commit's blanking window.
 *  `band_r0`/`band_r1`/`bands` are the row ranges THIS commit already submitted (empty when the
 *  batch rides no commit's bands at all) and `base_ti` the tile index the band loop stopped at,
 *  so the retirement proof and s_tile_rend stay continuous across the two halves of the frame.
 *  `frame` says an LVGL frame is waiting on flush_ready behind these windows: true from the
 *  commit, false from display_ring_lanes(), which signs for its own batch. Answers the number of
 *  windows actually submitted. */
static int send_ring_lanes_locked(const orb_ring_lane_t *lanes, int n,
                                  const int32_t *band_r0, const int32_t *band_r1, int bands,
                                  int base_ti, bool frame)
{
    if (!lanes || n <= 0 || !s_fb || s_tiles_n != 2 || s_ring_parked) return 0;
    if (orb_edge_arc_shown()) return 0;                     /* the copy arc wins the rim (§11)  */

    int try_n = 0, bad = 0;
    for (int i = 0; i < n && i < ORB_RING_LANES_MAX; i++) {
        if (!lane_legal(&lanes[i]))                                    { bad++; continue; }
        if (band_covers(band_r0, band_r1, bands, lanes[i].y0, lanes[i].y1)) continue;   /* covered means sent (§5.3) */
        try_n++;
    }
    if (bad)
        ESP_LOGW(TAG, "rim lanes: %d of %d windows illegal (alignment or size) -- skipped", bad, n);
    if (try_n == 0) return 0;                               /* covered or refused: nothing went out */

    /* Accounted for BEFORE anything waits: the ISR hands LVGL its buffer back the moment the
     * count reaches zero with a frame pending, and a commit that still has windows to submit
     * must never look finished to it. With bands already on the wire the count is a sum; with
     * none, this batch IS the commit, so it arms what the tile loop would have. */
    if (bands > 0) {
        /* The bands are retiring while this adds, and the ISR's s_band_inflight-- is a
         * read-modify-write too: a decrement lost between this load and store leaves the count
         * above zero for good, flush_ready never comes and LVGL waits on a frozen panel. The ISR
         * runs on this task's core (DISPLAY_LCD_CORE), so masking it here for the add is enough. */
        const UBaseType_t im = portSET_INTERRUPT_MASK_FROM_ISR();
        s_band_inflight += try_n;
        portCLEAR_INTERRUPT_MASK_FROM_ISR(im);
        const int64_t w0 = esp_timer_get_time();
        while (s_tile_done < (uint32_t)base_ti && esp_timer_get_time() - w0 < 100000) { }
        if (s_tile_done < (uint32_t)base_ti)
            ESP_LOGW(TAG, "rim lanes: no trans-done for %d band tiles in 100 ms -- writing over", base_ti);
    } else {
        s_tile_done     = 0;
        s_band_inflight = try_n;
        if (frame) s_last_pending = true;   /* flush_ready comes from the last lane's trans-done */
        base_ti = 0;
    }

    int last_ok[TILE_BUFS];
    for (int b = 0; b < TILE_BUFS; b++) last_ok[b] = -1;   /* every band retired: both buffers are free */
    const int nbuf = s_tiles_n;
    unsigned ti = (unsigned)base_ti;
    int sent = 0;
    const int64_t b0 = esp_timer_get_time();
    for (int i = 0; i < n && i < ORB_RING_LANES_MAX; i++) {
        const orb_ring_lane_t *L = &lanes[i];
        if (!lane_legal(L)) continue;
        if (band_covers(band_r0, band_r1, bands, L->y0, L->y1)) continue;
        const int w    = L->x1 - L->x0 + 1;
        const int rows = L->y1 - L->y0 + 1;
        const int b = (int)(ti % (unsigned)nbuf);
        if (last_ok[b] >= 0) {                             /* the same write-guard the band loop uses */
            const int64_t w0 = esp_timer_get_time();
            while (s_tile_done <= (uint32_t)last_ok[b] && esp_timer_get_time() - w0 < 100000) { }
        }
        uint16_t *tb = s_tile[b];
        /* One row at a time, stride = the lane's width: exactly the pointer arithmetic
         * orb_ring_disp_stamp()'s `tile + r*w - x0` already assumes, and why a lane narrower
         * than the glass needs no repack scratch. */
        for (int r = 0; r < rows; r++)
            memcpy(tb + (size_t)r * (size_t)w, &FB(L->x0, L->y0 + r), (size_t)w * sizeof(uint16_t));
        orb_ring_disp_stamp(L->y0, rows, tb, L->x0, w);     /* the shipped blend, over the mirror */
        s_bench_pix    += (uint64_t)w * (uint32_t)rows;    /* the ring's wire counted like every */
        s_bench_chunks++;                                   /* other submitter's, for /health   */
        s_tile_rend[ti & 63u] = (uint16_t)L->y1;            /* the panel-write witness's row     */
        const esp_err_t e = esp_lcd_panel_draw_bitmap(s_panel, L->x0, L->y0,
                                                      L->x0 + w, L->y1 + 1, tb);
        if (e != ESP_OK) {
            ESP_LOGE(TAG, "rim lane [x%d..%d r%d..%d] draw_bitmap failed: %s",
                     L->x0, L->x1, L->y0, L->y1, esp_err_to_name(e));
            /* no callback will come for this one; take it off the count with the ISR masked,
             * for the same reason as the add above, and finish the frame if it was the last */
            bool fire = false;
            const UBaseType_t im = portSET_INTERRUPT_MASK_FROM_ISR();
            if (s_band_inflight > 0) s_band_inflight--;
            if (s_band_inflight == 0 && s_last_pending) { s_last_pending = false; fire = true; }
            portCLEAR_INTERRUPT_MASK_FROM_ISR(im);
            if (fire && s_lvgl_disp) lv_display_flush_ready(s_lvgl_disp);
            continue;
        }
        last_ok[b] = (int)ti;
        ti++;
        sent++;
    }
    s_ring_batch_us = (uint32_t)(esp_timer_get_time() - b0);
    return sent;
}

/** The ring's turn in this commit (§5.2), s_ring_mux held: ask the glue what it owes, send it,
 *  and report the windows and the wall time back so the ring can run its own governor. The
 *  pending set is left in place when the tiles cannot carry it or the copy arc holds the rim, so
 *  the next commit (or the ring's own retry) sends it rather than losing the step. */
static int ring_lane_step(const int32_t *r0, const int32_t *r1, int bands, int base_ti, bool frame)
{
    if (!display_ring_lanes_ready() || orb_edge_arc_shown()) return 0;
    const orb_ring_lane_t *lanes = NULL;
    int i0 = 0, i1 = -1;
    if (orb_ring_disp_due_span(&lanes, &i0, &i1) <= 0) return 0;
    const int sent = send_ring_lanes_locked(lanes + i0, i1 - i0 + 1, r0, r1, bands, base_ti, frame);
    if (sent > 0 || bands > 0) orb_ring_disp_batch(sent, (int)s_ring_batch_us);
    return sent;
}

/** The ring's own entry point for a batch with no commit to ride — the retry the ring service
 *  makes when a step's pending set outlived the flush it was recorded for (a corner invalidate
 *  LVGL folded into a page it decided had not changed, a card loan that opened between the step
 *  and the commit). One lock, the same one every submitter takes; a quiet bus first, exactly as
 *  band_commit_here insists; a blanking window of our own, since nothing else waited for the
 *  edge for us; and the batch retired before the mutex goes back, so the next commit finds the
 *  counters as it expects them. Refused while the carousel holds the glass: that frame stamps the
 *  ring itself. LVGL task only, like every bus writer here. */
int display_ring_lanes(const orb_ring_lane_t *lanes, int n)
{
    if (!lanes || n <= 0 || !display_ring_lanes_ready() || s_glass_held) return 0;
    xSemaphoreTake(s_ring_mux, portMAX_DELAY);
    int sent = 0;
    int64_t t0 = esp_timer_get_time();
    while ((s_band_inflight > 0 || s_last_pending) && esp_timer_get_time() - t0 < 100000) vTaskDelay(1);
    if (s_band_inflight > 0 || s_last_pending) {
        ESP_LOGW(TAG, "rim lanes: bus not quiet in 100 ms -- batch dropped, the ring retries");
    } else {
        present_wait();
        sent = send_ring_lanes_locked(lanes, n, NULL, NULL, 0, 0, false);
        t0 = esp_timer_get_time();
        while (s_band_inflight > 0 && esp_timer_get_time() - t0 < 200000) vTaskDelay(1);
        if (s_band_inflight > 0)
            ESP_LOGW(TAG, "rim lanes: %d windows still on the wire after 200 ms", (int)s_band_inflight);
    }
    xSemaphoreGive(s_ring_mux);
    return sent;
}

static int dma_dirty_bands(lv_display_t *disp)
{
    if (!s_ring_mux) return dma_dirty_bands_locked(disp);   /* pre-init: nothing to guard */
    xSemaphoreTake(s_ring_mux, portMAX_DELAY);
    const int n = dma_dirty_bands_locked(disp);
    xSemaphoreGive(s_ring_mux);
    return n;
}

static int dma_dirty_bands_locked(lv_display_t *disp)
{
    /* Ring on loan to the card (see the tile-ring loan block): nothing is
     * submitted while the loan is open. PSRAM-direct is NOT the fallback here
     * -- this IO was created at trans_queue_depth 2, and a direct submit at
     * depth > 1 makes the SPI master pile up bounce copies in the very internal
     * DMA RAM the loan just handed over. So the frame is dropped: s_fb keeps
     * every pixel meanwhile, the CO5300 keeps showing its own GRAM (it is not
     * scanned, so a missed frame is a still image, never a blank or a flicker),
     * and the first funded build re-sends the whole page.
     *
     * A closed loan with the ring still unfunded is the case where the return
     * could not re-alloc because the card kept the memory. It is retried from
     * here rather than left stuck, because this runs on the LVGL task, which is
     * the one context allowed to allocate the ring. */
    if (s_ring_parked) {
        if (s_ring_loan > 0) {
            s_ring_dropped = true;   /* pixels missed: the return owes a full page */
            return 0;                /* loan open: drop the frame                  */
        }
        if (!ring_refund_due()) {                /* the network's window: drop */
            s_ring_dropped = true;
            return 0;
        }
        if (ring_refund() != ESP_OK) return 0;   /* card kept it: drop, retry */
        s_ring_returned_us = 0;
    }
    if (s_ring_redraw) {
        /* The glass missed at least one frame's pixels and s_fb is the only
         * complete picture of it. Re-mark every row so this band set covers the
         * panel. s_dirty_row only: the fold at the next frame start has already
         * run, so pushing into s_push_row would make the NEXT frame full too. */
        s_ring_redraw = false;
        memset(s_dirty_row, 1, sizeof(s_dirty_row));
#if DB_XCLIP
        /* A redraw owes the WHOLE panel, so every row's window opens to full
         * width. Inheriting a narrow window here would drop columns the glass
         * never saw -- the one way this feature could ghost. */
        for (int r = 0; r < SCREEN_HEIGHT; r++) {
            s_dirty_x0[r] = 0;
            s_dirty_x1[r] = SCREEN_WIDTH - 1;
        }
#endif
    }

    /* Contiguous dirty row-ranges, then merge toward DB_MAX_BANDS by bridging
     * the cheapest gaps. Bounded work: <= SCREEN_HEIGHT rows, a few passes. */
    int32_t r0[SCREEN_HEIGHT / 2 + 1], r1[SCREEN_HEIGHT / 2 + 1];
    int n = 0;
    int y = 0;
    while (y < SCREEN_HEIGHT) {
        if (!s_dirty_row[y]) { y++; continue; }
        r0[n] = y;
        while (y < SCREEN_HEIGHT && s_dirty_row[y]) y++;
        r1[n++] = y - 1;
    }
    /* Merge the closest-adjacent ranges until within the band budget. Bridging
     * a gap repaints those rows from s_fb with their current content -- cheap
     * and invisible -- versus paying another per-call QSPI serialization. */
    while (n > DB_MAX_BANDS) {
        int best = 0, best_gap = 0x7fffffff;
        for (int i = 0; i + 1 < n; i++) {
            int gap = r0[i + 1] - r1[i] - 1;
            if (gap < best_gap) { best_gap = gap; best = i; }
        }
        r1[best] = r1[best + 1];
        for (int i = best + 1; i + 1 < n; i++) { r0[i] = r0[i + 1]; r1[i] = r1[i + 1]; }
        n--;
    }
    if (n == 0) {
        /* Nothing of ours to send. The ring may still owe the glass a step, and the shortcut
         * that books an empty frame must not fire with lane windows on the wire (§5.2), so the
         * lanes are asked first and their count is what this commit reports: non-zero keeps the
         * caller from calling flush_ready under a batch the ISR still has to retire. */
        return ring_lane_step(NULL, NULL, 0, 0, true);
    }
#if DB_EVEN_BANDS
    /* Even start, even count: r0 down to even, r1 up so the span is even. */
    for (int i = 0; i < n; i++) {
        r0[i] &= ~1;
        if (((r1[i] - r0[i] + 1) & 1) != 0) r1[i]++;
        if (r1[i] >= SCREEN_HEIGHT) r1[i] = SCREEN_HEIGHT - 1;
    }
#endif

    /* s_fb is a COMPLETE mirror by commit time (every chunk was mirrored before
     * any DMA -- the commit is deferred to the last chunk), so every byte DMA'd
     * is exactly what belongs on the glass. Bands are full-width (x=0..465,
     * always even) so no odd pad column is ever synthesized -> the stale-
     * hairline race is structurally impossible. */

#if USE_DMA_TILES
    if (s_tiles_ok) {
        /* Tile mode: copy TILE_ROWS-row slabs of each band into ping-pong
         * internal-DMA buffers and submit them. DMA-capable source -> the SPI
         * master does no bounce work; queue depth 2 overlaps tile k+1's
         * command phase with tile k's DMA. One draw_bitmap == one transaction
         * == one trans-done, so s_band_inflight counts tiles. */
        int tiles = 0;
        for (int i = 0; i < n; i++)
            tiles += (r1[i] - r0[i] + TILE_ROWS) / TILE_ROWS;   /* ceil */
        s_band_inflight = tiles;
        s_tile_done     = 0;
        s_last_pending  = true;
        unsigned ti = 0;                      /* tile index this commit        */
        const int nbuf = s_tiles_n;           /* ring size actually allocated   */
        int last_ok[TILE_BUFS];               /* last successful tile idx per buf */
        for (int bi = 0; bi < nbuf; bi++) last_ok[bi] = -1;
        for (int i = 0; i < n; i++) {
            for (int row = r0[i]; row <= r1[i]; ) {
                int rows = r1[i] - row + 1;
                if (rows > TILE_ROWS) rows = TILE_ROWS;
                const int b = (int)(ti % (unsigned)nbuf);
                /* Write-guard: buffer b still holds tile last_ok[b]'s pixels;
                 * its DMA must have retired (s_tile_done FIFO-counts past it)
                 * before we overwrite. Bounded so a lost callback degrades to
                 * one corrupted tile, never a frozen flush. */
                if (last_ok[b] >= 0) {
                    const int64_t w0 = esp_timer_get_time();
                    while (s_tile_done <= (uint32_t)last_ok[b] &&
                           esp_timer_get_time() - w0 < 100000) { }
                    if (s_tile_done <= (uint32_t)last_ok[b]) {
                        ESP_LOGW(TAG, "tile %u: no trans-done for tile %d in 100 ms "
                                      "(inflight=%d done=%u) -- writing over",
                                 ti, last_ok[b], (int)s_band_inflight,
                                 (unsigned)s_tile_done);
                    }
                }
                uint16_t *tb = s_tile[b];
                /* The columns this tile owes: the union of its DIRTY rows'
                 * extents. A bridged gap row (inside a merged band, never
                 * marked dirty) needs no coverage -- the panel already holds
                 * its correct pixels -- so it stays out of the union. A tile
                 * with nothing dirty at all (a fully bridged tile) keeps full
                 * width, which preserves the shipped commit for that case.
                 * x0 snaps down and the count snaps up to even: the CO5300
                 * clocks 2 px per cycle and programs CASET verbatim, so an odd
                 * window shears. Widening past the ink is invisible -- s_fb is
                 * complete by commit time, so every extra column is correct. */
                int tx0 = 0, tx1 = SCREEN_WIDTH - 1;
#if DB_XCLIP
                int ux0 = SCREEN_WIDTH, ux1 = -1;
                for (int rr = row; rr < row + rows; rr++) {
                    if (!s_dirty_row[rr]) continue;
                    if (s_dirty_x0[rr] < ux0) ux0 = s_dirty_x0[rr];
                    if (s_dirty_x1[rr] > ux1) ux1 = s_dirty_x1[rr];
                }
                if (ux1 >= ux0) {
                    tx0 = ux0 & ~1;
                    tx1 = ux1;
                    if (((tx1 - tx0 + 1) & 1) != 0) tx1++;
                    if (tx1 >= SCREEN_WIDTH) tx1 = SCREEN_WIDTH - 1;
                }
#endif
                const int tw = tx1 - tx0 + 1;
#if DB_XCLIP
                for (int rr = 0; rr < rows; rr++)
                    memcpy(tb + (size_t)rr * (size_t)tw, &FB(tx0, row + rr),
                           (size_t)tw * sizeof(uint16_t));
#else
                memcpy(tb, &FB(0, row), (size_t)SCREEN_WIDTH * (size_t)rows * 2);
#endif
                if (orb_edge_arc_shown()) orb_edge_arc_stamp(row, rows, tb, tx0, tw);   /* copy wins the rim (ring-design §8) */
                else                       orb_ring_disp_stamp(row, rows, tb, tx0, tw);  /* the app ring, over the glass, never in s_fb */
                s_bench_pix    += (uint64_t)tw * (uint32_t)rows;
                s_bench_chunks++;
                s_tile_rend[ti & 63u] = (uint16_t)(row + rows - 1);
                const esp_err_t e = esp_lcd_panel_draw_bitmap(s_panel, tx0, row,
                                                              tx0 + tw,
                                                              row + rows, tb);
                if (e != ESP_OK) {
                    ESP_LOGE(TAG, "tile %u [r=%d..%d] draw_bitmap failed: %s",
                             ti, row, row + rows - 1, esp_err_to_name(e));
                    if (s_band_inflight > 0) s_band_inflight--;
                    if (s_band_inflight == 0 && s_last_pending) {
                        s_last_pending = false;
                        lv_display_flush_ready(disp);
                    }
                } else {
                    last_ok[b] = (int)ti;
                    ti++;
                }
                row += rows;
            }
        }
        /* The ring's own refresh, last into this same window (§5.1): its lanes, in row order,
         * minus the ones the bands above already carried at this step's alpha. This is the call
         * that turns a breathe step from 215,758 px of the app's rows into 19,912 px of the rim. */
        ring_lane_step(r0, r1, n, (int)ti, true);
        return n;
    }
#endif /* USE_DMA_TILES */

    /* Direct mode: DMA each band straight from the PSRAM mirror s_fb. A
     * full-width band is one contiguous run in s_fb (its row stride ==
     * SCREEN_WIDTH == the band width), so no repack scratch is needed.
     *
     * The SPI master cannot DMA from PSRAM (ESP32-S3 GPSPI has no EDMA), so it
     * bounce-copies each bus-sized chunk into a MALLOC_CAP_DMA temp; that is
     * why this mode requires trans_queue_depth==1 (see display_init) -- a
     * deeper queue piles up N simultaneous bounces and OOMs.
     * s_band_inflight MUST equal the number of draw_bitmap calls we ACTUALLY
     * enqueue; a failed submit gets no post-trans callback, so it is accounted
     * for inline or the LVGL task spins forever in wait_for_flushing. */
    s_band_inflight = n;
    s_tile_done     = 0;
    s_last_pending  = true;
    for (int i = 0; i < n; i++) {
        const int bh  = r1[i] - r0[i] + 1;
        const uint16_t *src = &FB(0, r0[i]);
        s_bench_pix  += (uint64_t)SCREEN_WIDTH * (uint32_t)bh;
        s_bench_chunks++;
        esp_err_t e = esp_lcd_panel_draw_bitmap(s_panel, 0, r0[i], SCREEN_WIDTH,
                                                 r1[i] + 1, src);
        if (e != ESP_OK) {
            ESP_LOGE(TAG, "coalesce band %d [r=%d..%d] draw_bitmap failed: %s (src=%p)",
                     i, (int)r0[i], (int)r1[i], esp_err_to_name(e), (const void *)src);
            if (s_band_inflight > 0) s_band_inflight--;
            if (s_band_inflight == 0 && s_last_pending) {
                s_last_pending = false;
                lv_display_flush_ready(disp);
            }
        }
    }
    return n;
}

static display_commit_hook_t s_commit_hook;   /* defined with the L4 API below */

/* ---- one-shot frame capture state (see display.h for the contract) --------
 * A three-state flag is the whole synchronisation: the LVGL task only ever
 * writes the staging buffer while state == CAP_ARMED, and it clears ARMED in
 * the same breath it sets READY, so a commit and a direct fallback copy can
 * never both be filling the buffer. Nothing here is freed once allocated:
 * a free racing a copy is the exact bug this feature must not ship with, and
 * 434 KB of PSRAM held for a bench door that a shipping build compiles out
 * entirely is the honest cost of not having that race. */
#define CAP_IDLE  0
#define CAP_ARMED 1
#define CAP_READY 2

static uint8_t   s_cap_state;
static bool      s_cap_torn;
static uint32_t  s_cap_seq;
static uint16_t *s_cap_buf;                   /* PSRAM, mirror image of one frame */
static size_t    s_cap_bytes;                 /* SCREEN_W * SCREEN_H * 2          */
static uint32_t  s_cap_copies;                /* captures taken, for the log      */
static uint32_t  s_cap_last_us;               /* cost of the copy, microseconds   */

/* Runs on the LVGL task, in the post-composite commit window. */
static void capture_maybe_copy(void)
{
    if (s_cap_state != CAP_ARMED || !s_cap_buf) return;
    const int64_t t0 = esp_timer_get_time();
#if CONFIG_ORB_DEBUG_HTTP
    memcpy(s_cap_buf, (s_glass_held && s_fx_shadow) ? s_fx_shadow : s_fb, s_cap_bytes);
#else
    memcpy(s_cap_buf, s_fb, s_cap_bytes);
#endif
    s_cap_last_us = (uint32_t)(esp_timer_get_time() - t0);
    s_cap_seq     = s_bench_frames;   /* frames retired BEFORE this one went out */
    s_cap_torn    = false;
    s_cap_state   = CAP_READY;
    s_cap_copies++;
    ESP_LOGI(TAG, "fb capture: %u B staged in %u us (frame %u, copy %u)",
             (unsigned)s_cap_bytes, (unsigned)s_cap_last_us,
             (unsigned)s_cap_seq, (unsigned)s_cap_copies);
}

static void lvgl_flush_cb(lv_display_t *disp, const lv_area_t *area,
                          uint8_t *px_map)
{
    const int32_t x1 = area->x1, y1 = area->y1, x2 = area->x2, y2 = area->y2;
    const int w = x2 - x1 + 1;
    const int h = y2 - y1 + 1;

    const int64_t t_entry = esp_timer_get_time();

    /* Close the render window this chunk's entry ends: everything between the
     * previous flush_cb exit and here was LVGL drawing, with no help from the
     * mirror/TE/DMA phases. Disarmed at frame start so the inter-frame idle
     * (the LVGL task handler's own sleep) is never billed as render. */
    /* Only a window that opened inside this frame is LVGL drawing: the one the
     * previous frame's last chunk armed spans the idle between frames, and billing
     * it read a 4 fps second as ~1000 ms of render (2026-11-04). */
    if (s_render_t0 && s_flush_in_flight) {
        s_bench_render_us += (uint64_t)(t_entry - s_render_t0);
        s_bench_render_px += (uint64_t)w * (uint64_t)h;
    }
    s_render_t0 = 0;

    /* First chunk of an LVGL frame: stamp the latency clock (the single TE wait
     * that gates the whole frame happens at commit time, in dma_dirty_bands).
     * Adopt any rows the clock marked between commits: they were painted in the
     * mirror outside LVGL (display_mark_rows) and must ride this frame's bands
     * even though LVGL never rendered those areas. Those marks carry no column
     * information, so they enter at full width. */
    if (!s_flush_in_flight) {
        s_render_t0 = 0;                      /* discard the inter-frame window */
#if DB_XCLIP
        memset(s_dirty_row, 0, sizeof(s_dirty_row));
        for (int r = 0; r < SCREEN_HEIGHT; r++)
            if (s_push_row[r]) mark_dirty_row(r, 0, SCREEN_WIDTH - 1);
#else
        memcpy(s_dirty_row, s_push_row, sizeof(s_dirty_row));
#endif
        memset(s_push_row, 0, sizeof(s_push_row));
        memset(s_chunk_row, 0, sizeof(s_chunk_row));
        s_frame_t0_us   = esp_timer_get_time();
        s_flush_in_flight = true;
#if DISPLAY_CADENCE_PROBE
        s_cad_start = s_frame_t0_us;
        s_cad_te0   = s_bench_te_us;
        s_cad_dma0  = s_bench_dma_us;
        s_cad_sub0  = s_bench_submit_us;
        s_cad_mir0  = s_bench_mirror_us;
        s_cad_hook0 = s_bench_hook_us;
        s_cad_pix0  = s_bench_pix;
        s_cad_ch0   = s_bench_chunks;
        s_cad_bands = 0;
#endif
    }

    const bool is_last = lv_display_flush_is_last(disp);

    if (s_fb) {
        /* Zero-copy-ish accumulate: byte-swap this chunk into the mirror, mark
         * its rows, and hand the LVGL buffer straight back -- the actual QSPI
         * push is deferred to the last chunk as a handful of band DMAs. */
        const int64_t t_mir = esp_timer_get_time();
        mirror_chunk(x1, y1, w, h, (const uint16_t *)px_map, w);
        s_bench_mirror_us += (uint64_t)(esp_timer_get_time() - t_mir);
#if DB_XCLIP
        /* LVGL's own area IS the extent: it rendered exactly these columns of
         * these rows, so this is a superset of the changed pixels, never a
         * subset. No guessing involved. */
        for (int r = y1; r <= y2; r++) {
            mark_dirty_row(r, x1, x2);
            s_chunk_row[r] = 1;
        }
#else
        for (int r = y1; r <= y2; r++) { s_dirty_row[r] = 1; s_chunk_row[r] = 1; }
#endif

        if (is_last) {
            s_flush_in_flight = false;
            /* L4: every chunk is now in the mirror; let the clock composite
             * its overlay layers directly before the bands read s_fb out. */
            const int64_t t_hook = esp_timer_get_time();
            if (s_commit_hook) s_commit_hook();
            s_bench_hook_us += (uint64_t)(esp_timer_get_time() - t_hook);
            /* Mirror now holds the complete frame — LVGL's chunks plus the
             * clock's overlays — and the bands about to read it out have not
             * been submitted, so this is the only point at which a copy is a
             * picture of a whole displayed frame rather than of a screenshot
             * race. Deliberately AFTER the hook for that reason. */
            capture_maybe_copy();
            /* The carousel holds the glass (display_glass_hold): the frame stays in the
             * mirror, current for the release, and nothing reaches the panel the
             * carousel is drawing on. Its rows are re-sent whole at the release. */
            if (s_glass_held) {
                s_held_frames++;
                s_last_pending = false;
                lv_display_flush_ready(disp);
                return;
            }
            const int64_t t_te = esp_timer_get_time();
            present_wait();
            s_bench_te_us += (uint64_t)(esp_timer_get_time() - t_te);
            const int64_t t_dma = esp_timer_get_time();
            int bands = dma_dirty_bands(disp);
            s_bench_dma_us += (uint64_t)(esp_timer_get_time() - t_dma);
            /* GET /api/v1/debug/frames: a frame that reaches the panel, stamped at its
             * TE-aligned commit (one PSRAM byte read when no window is open) */
            if (bands > 0) orb_frames_stamp(t_dma);
#if DISPLAY_CADENCE_PROBE
            s_cad_bands = (uint8_t)bands;
#endif
            if (bands == 0) {                 /* nothing dirty: book the frame */
                s_last_pending = false;
                lv_display_flush_ready(disp);
            }
            /* else: flush_ready is signalled by on_color_trans_done once the
             * last band's DMA completes. */
        } else {
            lv_display_flush_ready(disp);      /* buffer copied to s_fb: release */
        }
    } else {
        /* No PSRAM mirror: fall back to the per-chunk push. These are rare and
         * each keeps its own byte-swap + even-alignment in a scratch repack. */
        int32_t ax1 = x1 & ~1;
        int     aw  = (w + 1) & ~1;
        if (ax1 + aw > SCREEN_WIDTH) aw = (SCREEN_WIDTH - ax1) & ~1;

        if (!s_flush_in_flight_pad_gate_done) {   /* one blanking per frame */
            wait_for_te();
            s_flush_in_flight_pad_gate_done = true;
        }
        if (ax1 == x1 && aw == w) {
            rgb565_swap((uint16_t *)px_map, (size_t)w * h);
            esp_lcd_panel_draw_bitmap(s_panel, x1, y1, x2 + 1, y2 + 1, px_map);
        } else {
            const uint16_t *src = (const uint16_t *)px_map;
            const int left = x1 - ax1;
            for (int r = 0; r < h; r++) {
                uint16_t *d = s_scratch + (size_t)r * aw;
                const uint16_t *s = src + (size_t)r * w;
                for (int c = 0;  c < left;    c++) d[c] = 0x0000;
                for (int c = 0;  c < w;       c++) {
                    uint16_t v = s[c];
                    d[left + c] = (uint16_t)((v >> 8) | (v << 8));
                }
                for (int c = left + w; c < aw; c++) d[c] = 0x0000;
            }
            esp_lcd_panel_draw_bitmap(s_panel, ax1, y1, ax1 + aw, y2 + 1, s_scratch);
        }
        if (is_last) {
            s_flush_in_flight = false;
            s_flush_in_flight_pad_gate_done = false;
            s_last_pending = true;
            s_band_inflight = 1;
        }
    }
    s_bench_submit_us += (uint64_t)(esp_timer_get_time() - t_entry);
    s_render_t0 = esp_timer_get_time();       /* arm: what follows is LVGL drawing */
}


/* ---- LVGL tick source ---- */
static uint32_t lvgl_tick_cb(void)
{
    return (uint32_t)(xTaskGetTickCount() * portTICK_PERIOD_MS);
}

/* ---- Public API ---- */
/* Two-half bring-up, per docs/history/theme-delta-mmap-plan.md §6.2/§6.4: the panel
 * half runs EARLY, before the theme resolves, so a theme load that takes
 * seconds is spent in front of a live overlay instead of a dark dial. The
 * LVGL half is display_init() below: two calls that wire the flush path, which
 * must wait until after the theme because the flush mirrors into s_fb over the
 * dial's pixels. Everything between the halves draws nothing on its own: LVGL
 * paints only once lv_timer_handler runs, and the LVGL task is created last.
 * The buffer/ring/mirror allocations ride with the panel half so the io's
 * trans_queue_depth and user_ctx — both baked at creation — match what
 * display_init later arms. */
/* PSRAM pools LVGL gets beside its internal array, CONFIG_LV_MEM_SIZE each (§43.5). */
#define LV_PSRAM_POOLS 3
static void *s_buf1, *s_buf2;
static size_t s_buf_bytes;

esp_err_t display_panel_early(void)
{
    ESP_LOGI(TAG, "Bringing up CO5300 QSPI panel early (%dx%d)",
             SCREEN_WIDTH, SCREEN_HEIGHT);

    /* 1. LVGL core first, so the display handle exists before panel IO
     *    (the IO's trans-done callback carries it as user_ctx). */
    lv_init();
    lv_tick_set_cb(lvgl_tick_cb);
    /* §43.5: the wasm apps build their pages from LVGL's pool, and the 24 KB internal
     * array (CONFIG_LV_MEM_SIZE, kept small so httpd's stack fits on a provisioning
     * boot) peaked at 21,032 of 21,964 usable bytes on orb-A's first v1.2.0 boot, with
     * four pages built. A pool that runs dry fails silently: the widget is just absent.
     * PSRAM is the room the apps' move freed, so it joins as more TLSF pools; the
     * internal array stays where it is. LVGL sizes TLSF's index for CONFIG_LV_MEM_SIZE,
     * which refuses any one pool larger than that, so the PSRAM comes as pools of the
     * same size (one allocation never needed more than the whole internal pool). */
    for (int i = 0; i < LV_PSRAM_POOLS; i++) {
        void *lv_ext = heap_caps_malloc(CONFIG_LV_MEM_SIZE, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        if (!lv_ext || !lv_mem_add_pool(lv_ext, CONFIG_LV_MEM_SIZE)) {
            heap_caps_free(lv_ext);
            ESP_LOGW(TAG, "LVGL got %d of its %d PSRAM pools", i, LV_PSRAM_POOLS);
            break;
        }
    }

    const size_t buf_bytes = (size_t)SCREEN_WIDTH * LVGL_BUF_LINES * 2; /* RGB565 */
    s_buf_bytes = buf_bytes;
    s_buf1 = heap_caps_malloc(buf_bytes, MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA);
    s_buf2 = heap_caps_malloc(buf_bytes, MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA);
    s_scratch  = heap_caps_malloc(buf_bytes, MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA);
    if (!s_buf1 || !s_buf2 || !s_scratch) {
        free(s_buf1); free(s_buf2);
        s_buf1 = NULL; s_buf2 = NULL;
        s_scratch = NULL;
        ESP_LOGE(TAG, "Failed to allocate LVGL draw buffers in internal DMA RAM");
        return ESP_ERR_NO_MEM;
    }

    s_lvgl_disp = lv_display_create(SCREEN_WIDTH, SCREEN_HEIGHT);
    /* set_buffers/set_flush_cb deferred to display_init(): until the LVGL half
     * runs, no flush can be armed, so nothing between the halves can paint the
     * dial behind the overlay. Only lv_timer_handler flushes, and that task is
     * created after display_init(). */

    /* Panel mirror (see s_fb comment): CPU-only access, so PSRAM is fine and
     * costs us no internal DMA RAM. Black-init: matches the panel's post-reset
     * state and the flush path keeps every subsequent write in step. */
    s_fb = heap_caps_malloc((size_t)SCREEN_WIDTH * SCREEN_HEIGHT * 2,
                            MALLOC_CAP_SPIRAM);
    if (s_fb) {
        memset(s_fb, 0, (size_t)SCREEN_WIDTH * SCREEN_HEIGHT * 2);
        s_coalesce_mode = true;   /* whole-frame mirror present: coalesce flushes */
    } else {
        ESP_LOGW(TAG, "no PSRAM for panel mirror; odd-aligned flushes pad black");
    }

    /* 2. QSPI bus on SPI2 (GPSPI2) — dedicated data0..3 pins */
    spi_bus_config_t bus_cfg =
        CO5300_PANEL_BUS_QSPI_CONFIG(PIN_LCD_SCLK,
                                     PIN_LCD_D0, PIN_LCD_D1,
                                     PIN_LCD_D2, PIN_LCD_D3,
                                     buf_bytes);
    /* The trans-done ISR on the LVGL task's core (display.h DISPLAY_LCD_CORE). */
    bus_cfg.isr_cpu_id = (DISPLAY_LCD_CORE == 1) ? ESP_INTR_CPU_AFFINITY_1
                                                 : ESP_INTR_CPU_AFFINITY_0;
    ESP_RETURN_ON_ERROR(
        spi_bus_initialize(SPI2_HOST, &bus_cfg, SPI_DMA_CH_AUTO),
        TAG, "spi_bus_initialize");

#if USE_DMA_TILES
    /* The loan mutex guards the ring against any task that borrows it, so it
     * has to exist before anything can allocate the ring or lend it. */
    if (!s_ring_mux) s_ring_mux = xSemaphoreCreateMutex();
    s_ring_bytes = buf_bytes;
    /* Ping-pong tile buffers (see L1 comment above the TILE_ROWS define).
     * Sized exactly like the LVGL buffers == the bus max_transfer_sz, so each
     * tile is a single SPI transaction. Internal DMA RAM is the scarce
     * resource, so before asking for the ring we reclaim s_scratch, which is
     * only ever touched by the no-PSRAM pad-fallback path in lvgl_flush_cb:
     * with the coalescing mirror present (s_fb != NULL) that path is dead, so
     * freeing it hands back one full 37 KB buffer's worth of internal DMA RAM
     * to fund the deeper ring. We try for TILE_BUFS but run at whatever count
     * lands (s_tiles_n), so a shortfall degrades to depth 2, not the 30 ms
     * PSRAM-direct path. */
    if (s_coalesce_mode && s_scratch) {
        free(s_scratch);
        s_scratch = NULL;
    }
    for (int t = 0; t < TILE_BUFS; t++)
        s_tile[t] = heap_caps_malloc(buf_bytes, MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA);
    s_tiles_n = 0;
    while (s_tiles_n < TILE_BUFS && s_tile[s_tiles_n] != NULL) s_tiles_n++;
    s_tiles_ok = (s_tiles_n >= 2);
    if (!s_tiles_ok) {
        for (int t = 0; t < TILE_BUFS; t++) { free(s_tile[t]); s_tile[t] = NULL; }
        s_tiles_n = 0;
        ESP_LOGW(TAG, "tile buffers OOM; falling back to PSRAM-direct submit");
    }
    ESP_LOGI(TAG, "tile ring: %d x %u B internal DMA RAM (peak internal free %u B, largest block %u B)",
             s_tiles_ok ? s_tiles_n : 0, (unsigned)buf_bytes,
             (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA),
             (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA));
#endif

    /* 3. Panel IO — 32-bit commands + quad mode (QSPI CO5300 protocol) */
    esp_lcd_panel_io_spi_config_t io_cfg =
        CO5300_PANEL_IO_QSPI_CONFIG(PIN_LCD_CS, on_color_trans_done, s_lvgl_disp);
    io_cfg.pclk_hz = LCD_SPI_CLOCK_HZ;
    /* Queue-depth policy, set by the submit mode (see dma_dirty_bands):
     *
     * PSRAM-direct (trans_queue_depth==1): the ESP32-S3 GPSPI has no EDMA — it
     * can't source a descriptor from PSRAM — so the SPI master bounce-copies
     * every bus-sized chunk of a PSRAM transfer into its own internal
     * MALLOC_CAP_DMA temp (spi_master.c: !esp_ptr_dma_capable ->
     * heap_caps_aligned_alloc + memcpy). Those bounce buffers live until the
     * chunk's DMA completes, so a depth of N lets N pile up at once: a ~300 KB
     * full-width band = 8 chunks x 37 KB = ~296 KB demanded simultaneously ->
     * the aligned alloc fails -> draw_bitmap returns ESP_ERR_NO_MEM and the
     * chunk is silently dropped (no trans-done, flush never completes). Depth
     * 1 forces the driver to recycle each chunk's bounce before allocating the
     * next (peak ~1 bounce) — at the cost of serializing every bounce memcpy
     * behind the queue (~30 ms/frame).
     *
     * Tiled (depth == s_tiles_n): tile sources are internal DMA RAM, so NO
     * bounce work happens at all and s_tiles_n transactions can be in flight
     * safely — a later tile's command phase overlaps an earlier tile's DMA,
     * hiding the per-transaction esp_lcd setup that dominates flush time.
     * The ring write-guard in dma_dirty_bands (FIFO trans-done count, buffer
     * t % s_tiles_n) is what makes N buffers at depth N safe, since esp_lcd's
     * post-trans callback passes edata=NULL and gives no buffer identity. */
#if USE_DMA_TILES
    io_cfg.trans_queue_depth = s_tiles_ok ? s_tiles_n : 1;
#else
    io_cfg.trans_queue_depth = 1;
#endif
    ESP_RETURN_ON_ERROR(
        esp_lcd_new_panel_io_spi((esp_lcd_spi_bus_handle_t)SPI2_HOST,
                                 &io_cfg, &s_panel_io),
        TAG, "panel_io_spi");

    /* 4. CO5300 panel via the official vendor driver */
    co5300_vendor_config_t vendor_cfg = { 0 };
    vendor_cfg.flags.use_qspi_interface = 1;

    const esp_lcd_panel_dev_config_t panel_cfg = {
        .reset_gpio_num = PIN_LCD_RST,
        .rgb_ele_order  = LCD_RGB_ELEMENT_ORDER_RGB,
        .bits_per_pixel = 16,
        .vendor_config  = &vendor_cfg,
    };
    ESP_RETURN_ON_ERROR(
        esp_lcd_new_panel_co5300(s_panel_io, &panel_cfg, &s_panel),
        TAG, "new_panel_co5300");

    ESP_RETURN_ON_ERROR(esp_lcd_panel_reset(s_panel),             TAG, "panel_reset");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_init(s_panel),              TAG, "panel_init");

    /* Apply the round-panel GRAM offset: the visible 466 px map to GRAM
     * columns 6..471 (vendor init sets CASET 0x06..0x1DD). Without this the
     * rightmost columns show stale GRAM (green splotch) and the image shifts. */
    ESP_RETURN_ON_ERROR(esp_lcd_panel_set_gap(s_panel, LCD_COL_OFFSET, LCD_ROW_OFFSET),
                        TAG, "panel_set_gap");

    ESP_RETURN_ON_ERROR(esp_lcd_panel_disp_on_off(s_panel, true), TAG, "disp_on");
    band_task_start();   /* before the first overlay band (DISPLAY_LCD_CORE) */

    /* 5. Tear-effect sync. The panel is scanning by now and (its default init
     *    having sent TEARON) should be pulsing LCD_TE at vertical blanking.
     *    Configure the pin as a plain input, then PROVE the signal is actually
     *    moving before we ever spend time waiting on it — a pin that never
     *    toggles would burn the whole 25 ms timeout every frame. Better to find
     *    that out once, here, than to pay for it silently forever (mirrors the
     *    orb-os stash's toggle-probe). */
#if defined(PIN_LCD_TE) && (PIN_LCD_TE >= 0)
    {
        const gpio_config_t te_cfg = {
            .pin_bit_mask = 1ULL << PIN_LCD_TE,
            .mode         = GPIO_MODE_INPUT,
            .pull_up_en   = GPIO_PULLUP_DISABLE,
            .pull_down_en = GPIO_PULLDOWN_DISABLE,
            .intr_type    = GPIO_INTR_DISABLE,
        };
        ESP_RETURN_ON_ERROR(gpio_config(&te_cfg), TAG, "te_gpio_config");

        bool moved = false;
        const int first = gpio_get_level(PIN_LCD_TE);
        const int64_t t0 = esp_timer_get_time();
        while (esp_timer_get_time() - t0 < 50000) {          /* 50 ms window */
            if (gpio_get_level(PIN_LCD_TE) != first) { moved = true; break; }
        }
        s_te_live = moved;
        if (moved) {                        /* one scan: rising edge to rising edge */
            int64_t e[2] = { 0, 0 };
            const int64_t t1 = esp_timer_get_time();
            for (int k = 0; k < 2 && esp_timer_get_time() - t1 < 100000; k++) {
                while (gpio_get_level(PIN_LCD_TE) == 1 && esp_timer_get_time() - t1 < 100000) { }
                while (gpio_get_level(PIN_LCD_TE) == 0 && esp_timer_get_time() - t1 < 100000) { }
                e[k] = esp_timer_get_time();
            }
            if (e[0] && e[1] > e[0]) s_te_period_us = (uint32_t)(e[1] - e[0]);
            /* the high after an edge, then the low before the next */
            const int64_t t2 = esp_timer_get_time();
            while (gpio_get_level(PIN_LCD_TE) == 1 && esp_timer_get_time() - t2 < 100000) { }
            while (gpio_get_level(PIN_LCD_TE) == 0 && esp_timer_get_time() - t2 < 100000) { }
            const int64_t r0 = esp_timer_get_time();
            while (gpio_get_level(PIN_LCD_TE) == 1 && esp_timer_get_time() - r0 < 100000) { }
            const int64_t f0 = esp_timer_get_time();
            while (gpio_get_level(PIN_LCD_TE) == 0 && esp_timer_get_time() - f0 < 100000) { }
            s_te_high_us = (uint32_t)(f0 - r0);
            s_te_low_us  = (uint32_t)(esp_timer_get_time() - f0);
        }
        ESP_LOGI(TAG, "LCD_TE on GPIO%d: %s -> TE sync %s, scan %u us", PIN_LCD_TE,
                 moved ? "toggling" : "STUCK (no pulse in 50 ms)",
                 moved ? "ON" : "OFF", (unsigned)s_te_period_us);
    }
#endif

    ESP_LOGI(TAG, "Display ready (%dx%d), LVGL buffers: %u B x2 internal DMA RAM, tile ring depth %d",
             SCREEN_WIDTH, SCREEN_HEIGHT, (unsigned)buf_bytes,
#if USE_DMA_TILES
             s_tiles_ok ? s_tiles_n : 0);
#else
             0);
#endif

    /* One line naming the commit mode, so a bench run proves from the log which
     * arm is on the board instead of trusting which .bin was staged. The A/B
     * arms share a version stamp (same commit, same version.txt, -dirty either
     * way), so the stamp audit cannot tell them apart. */
    ESP_LOGI(TAG, "commit: rows coalesced, cols %s, ring %s",
             DB_XCLIP ? "CLIPPED to the dirty extent" : "FULL width (shipped)",
             s_coalesce_mode ? "PSRAM mirror" : "off");

    return ESP_OK;
}

/* The LVGL half: arm the flush path on the panel display_panel_early() brought
 * up. Call after the theme has resolved and before any task can render. */
esp_err_t display_init(void)
{
    if (!s_panel || !s_lvgl_disp || !s_buf1) return ESP_ERR_INVALID_STATE;
    lv_display_set_buffers(s_lvgl_disp, s_buf1, s_buf2, (uint32_t)s_buf_bytes,
                           LV_DISPLAY_RENDER_MODE_PARTIAL);
    lv_display_set_flush_cb(s_lvgl_disp, lvgl_flush_cb);
    ESP_LOGI(TAG, "LVGL flush armed; dial may paint");
    return ESP_OK;
}

esp_lcd_panel_handle_t display_get_panel(void)
{
    return s_panel;
}

/* ---- Runtime TE A/B controls + frame telemetry (mirrors orb-os display_set_te)
 *      These are safe to call from the console; they only flip a bool. ---- */
void display_set_te(bool on)
{
#if defined(PIN_LCD_TE) && (PIN_LCD_TE >= 0)
    s_te_enable = on;
    ESP_LOGI(TAG, "TE wait %s", on ? "on" : "off");
#else
    (void)on;
#endif
}

bool display_te(void)
{
#if defined(PIN_LCD_TE) && (PIN_LCD_TE >= 0)
    return s_te_live && s_te_enable;
#else
    return false;
#endif
}

uint32_t display_te_wait_us(void)
{
#if defined(PIN_LCD_TE) && (PIN_LCD_TE >= 0)
    return s_te_wait_us;
#else
    return 0;
#endif
}

/* ---- Full-page refresh benchmark counters (consumed by clock_view) ---- */
void display_bench_snapshot(uint32_t *frames, uint64_t *us_total, uint32_t *us_max)
{
    /* Single writer is the SPI ISR (on_color_trans_done), single reader is the
     * LVGL task; these counters only ever grow, so a torn read is at worst off by
     * one in-flight frame and is immediately corrected on the next report. No
     * critical section needed for a monotonic stats pull. */
    if (frames)    *frames    = s_bench_frames;
    if (us_total)  *us_total  = s_bench_frame_us_total;
    if (us_max)    *us_max    = s_bench_frame_us_max;
}

/* Pixels + row-chunks actually handed to the panel — tells a partial flush
 * (few thousand px) apart from a whole-screen invalidate (~217k px) without
 * reaching into LVGL's private display struct. */
void display_bench_stats(uint64_t *pix, uint32_t *chunks)
{
    if (pix)    *pix    = s_bench_pix;
    if (chunks) *chunks = s_bench_chunks;
}

uint64_t display_bench_submit_us(void)
{
    return s_bench_submit_us;
}

void display_bench_phases_us(uint64_t *mirror, uint64_t *hook,
                             uint64_t *te, uint64_t *dma)
{
    if (mirror) *mirror = s_bench_mirror_us;
    if (hook)   *hook   = s_bench_hook_us;
    if (te)     *te     = s_bench_te_us;
    if (dma)    *dma    = s_bench_dma_us;
}

/* Separate getter rather than two more out-params on the one above: that
 * signature is a published contract (display.h:73) and every caller would have
 * to change for a probe. */
void display_bench_wire(uint32_t *max_us, uint32_t *overscan, uint32_t *frames,
                        uint32_t *scan_us)
{
    if (max_us) *max_us = s_bench_wire_max_us;
    s_bench_wire_max_us = 0;              /* a per-report maximum */
    if (overscan) *overscan = s_bench_overscan;
    if (frames) *frames = s_bench_wired;
    if (scan_us) *scan_us = s_te_period_us;
}

void display_bench_scan(int32_t *lag_max_us, uint32_t *lag_row, uint32_t *late_tiles,
                        uint32_t *tiles, uint32_t *te_high_us, uint32_t *te_low_us)
{
    *lag_max_us = s_bench_lag_max_us == INT32_MIN ? 0 : s_bench_lag_max_us;
    *lag_row = s_bench_lag_row;
    s_bench_lag_max_us = INT32_MIN;      /* a per-report maximum */
    *late_tiles = s_bench_lag_tiles;
    *tiles = s_bench_tiles_timed;
    *te_high_us = s_te_high_us;
    *te_low_us = s_te_low_us;
}

void display_bench_loop_add(uint32_t handler_us, uint32_t asked_ms, uint32_t slept_us)
{
    s_loop_handler_us += handler_us;
    s_loop_asked_us   += (uint64_t)asked_ms * 1000u;
    s_loop_slept_us   += slept_us;
}

void display_bench_loop(uint64_t *handler_us, uint64_t *asked_us, uint64_t *slept_us)
{
    if (handler_us) *handler_us = s_loop_handler_us;
    if (asked_us) *asked_us = s_loop_asked_us;
    if (slept_us) *slept_us = s_loop_slept_us;
}

void display_bench_render_us_px(uint64_t *us, uint64_t *px)
{
    if (us) *us = s_bench_render_us;
    if (px) *px = s_bench_render_px;
}

#if DISPLAY_CADENCE_PROBE
void display_cadence_drain(void)
{
    while (s_cad_tail != s_cad_head) {
        const cad_rec_t *r = &s_cad_ring[s_cad_tail];
        ESP_LOGI(TAG, "CAD f=%u gap=%u dur=%u idle=%u te=%u dma=%u sub=%u "
                      "mir=%u hook=%u px=%u ch=%u bands=%u",
                 (unsigned)s_bench_frames,
                 (unsigned)r->gap, (unsigned)r->dur, (unsigned)r->idle,
                 (unsigned)r->te, (unsigned)r->dma, (unsigned)r->sub,
                 (unsigned)r->mir, (unsigned)r->hook,
                 (unsigned)r->px, (unsigned)r->ch, (unsigned)r->bands);
        s_cad_tail = (uint8_t)((s_cad_tail + 1) % CAD_RING);
    }
}
#endif

/* ---- L4: commit-time direct compositing (the clock's overlay painter) ---- */
void display_set_commit_hook(display_commit_hook_t hook)
{
    s_commit_hook = hook;
}

uint16_t *display_fb_mirror(void)
{
    return s_coalesce_mode ? s_fb : NULL;
}

/* ---- one-shot frame capture (the bench door; contract in display.h) ---- */
bool display_capture_present(void) { return s_fb != NULL; }
const uint16_t *display_capture_data(void) { return s_cap_buf; }
size_t display_capture_bytes(void) { return s_cap_bytes; }

bool display_capture_ready(uint32_t *seq, bool *torn)
{
    if (s_cap_state != CAP_READY) return false;
    if (seq)  *seq  = s_cap_seq;
    if (torn) *torn = s_cap_torn;
    return true;
}

/** The staging buffer, allocated once and never freed — see the state block
 *  above for why freeing it is the one thing not allowed to happen here. */
static esp_err_t capture_stage(void)
{
    if (s_cap_buf) return ESP_OK;
    const size_t n = (size_t)SCREEN_WIDTH * (size_t)SCREEN_HEIGHT * 2;
    s_cap_buf = heap_caps_malloc(n, MALLOC_CAP_SPIRAM);
    if (!s_cap_buf) return ESP_ERR_NO_MEM;
    s_cap_bytes = n;
    return ESP_OK;
}

esp_err_t display_capture_arm(void)
{
    if (!s_fb) return ESP_ERR_INVALID_STATE;
    const esp_err_t e = capture_stage();
    if (e != ESP_OK) return e;
    /* Armed last and nothing else touched first: until this store lands, the
     * LVGL task has no reason to look at the buffer at all. */
    s_cap_state = CAP_ARMED;
    return ESP_OK;
}

/** Take back an arm that no commit honoured. The one exit for CAP_ARMED
 *  besides a landing commit: orb_net.c's /api/v1/fb door polls for a bounded
 *  wait, and an arm that outlived the poll is a slot held by nobody — a
 *  commit-time copy can still fill it later, and display_capture_direct()
 *  refuses against it by design, so every later capture on a screen that
 *  stopped repainting inherited the wedge. Measured on orb-B 2026-10-27: one
 *  starved poll left the door refusing its own ?direct=1 fallback for two
 *  hours. Takes back ARMED and nothing else — a READY frame is the artifact
 *  whoever armed it came for, and the next arm overwrites it in place.
 *  Racing display_capture_direct() is impossible by position: only the
 *  single-slot httpd worker arms, and it refuses while armed (s_busy). */
void display_capture_disarm(void)
{
    if (s_cap_state == CAP_ARMED) s_cap_state = CAP_IDLE;
}

esp_err_t display_capture_direct(uint32_t *seq)
{
    if (!s_fb) return ESP_ERR_INVALID_STATE;
    /* A commit is about to copy this same buffer; waiting it out is cheaper
     * than explaining a half-written frame to someone debugging a dial. */
    if (s_cap_state == CAP_ARMED) return ESP_ERR_INVALID_STATE;
    const esp_err_t e = capture_stage();
    if (e != ESP_OK) return e;
    const int64_t t0 = esp_timer_get_time();
#if CONFIG_ORB_DEBUG_HTTP
    memcpy(s_cap_buf, (s_glass_held && s_fx_shadow) ? s_fx_shadow : s_fb, s_cap_bytes);
#else
    memcpy(s_cap_buf, s_fb, s_cap_bytes);
#endif
    s_cap_last_us = (uint32_t)(esp_timer_get_time() - t0);
    s_cap_seq     = s_bench_frames;
    s_cap_torn    = true;
    s_cap_state   = CAP_READY;
    s_cap_copies++;
    if (seq) *seq = s_cap_seq;
    return ESP_OK;
}

/* ---- Tile-ring loan (see the loan block above the flush path) ----
 * Lend the display's internal DMA RAM to the SD bus for one card sequence.
 * Returns the bytes actually handed over, or 0 when there was nothing to lend
 * (a board that booted without the ring, or a nested call inside a loan that
 * already covers it -- the nesting case reports 0 and the caller's memory is
 * already free either way).
 *
 * Task-safe from any task except the ISR. The LVGL task preempts the caller
 * (priority 5 vs the worker's 4/5), so the free happens under s_ring_mux with
 * the in-flight tiles drained first: s_band_inflight is retired by the SPI
 * driver's trans-done ISR, which does not take this mutex, so the drain cannot
 * deadlock against the task blocked behind it. */
static volatile uint32_t s_lv_passes;
/* The LVGL pool, sampled about once a second on the LVGL task (the only task that may
 * walk it). Wasm apps build their pages from this pool (§43), and a pool that runs
 * dry fails silently: lv_obj_create answers NULL and the widget just never appears. */
static volatile uint32_t s_lvm_total, s_lvm_free, s_lvm_biggest, s_lvm_peak;
static int64_t s_lvm_next_us;
void display_lvgl_pass_mark(void)
{
    s_lv_passes++;
    const int64_t now = esp_timer_get_time();
    if (now < s_lvm_next_us) return;
    s_lvm_next_us = now + 1000000;
    lv_mem_monitor_t m;
    lv_mem_monitor(&m);
    s_lvm_total = (uint32_t)m.total_size; s_lvm_free = (uint32_t)m.free_size;
    s_lvm_biggest = (uint32_t)m.free_biggest_size; s_lvm_peak = (uint32_t)m.max_used;
}
void display_lv_mem(uint32_t *total, uint32_t *free_b, uint32_t *biggest, uint32_t *peak)
{
    *total = s_lvm_total; *free_b = s_lvm_free; *biggest = s_lvm_biggest; *peak = s_lvm_peak;
}
uint32_t display_lvgl_passes(void)    { return s_lv_passes; }

size_t display_dma_borrow(void)
{
    bool held;
    return display_dma_borrow_counted(&held);
}

size_t display_dma_borrow_counted(bool *held)
{
    *held = false;
    if (!s_ring_mux) return 0;
    xSemaphoreTake(s_ring_mux, portMAX_DELAY);
    if (s_tile_lent) {                       /* a tile is out by pointer: freeing */
        xSemaphoreGive(s_ring_mux);          /* the ring would free the card's buffer */
        return 0;
    }
    if (s_ring_loan++ > 0) {                 /* nested: the outer loan covers it */
        *held = true;                        /* 0 bytes, but a share of the count to return */
        xSemaphoreGive(s_ring_mux);
        return 0;
    }
    if (!s_tiles_ok || !s_ring_bytes) {      /* nothing to lend */
        s_ring_loan = 0;
        xSemaphoreGive(s_ring_mux);
        return 0;
    }
    s_ring_parked = true;                    /* flush path drops from here */

    /* Drain, bounded by the same 100 ms the tile write-guard already uses (see
     * the guard in the tiled branch): two tiles are ~4 ms of wire at 80 MHz, so
     * a healthy retirement is over in one or two ticks and the bound is only
     * ever reached by a lost callback. The LVGL task blocks behind this mutex
     * for the duration, so the bound IS the worst-case dial stall. */
    const int64_t t0 = esp_timer_get_time();
    while (s_band_inflight > 0 && esp_timer_get_time() - t0 < 100000)
        vTaskDelay(1);
    if (s_band_inflight > 0) {
        /* Tiles still in flight: freeing now would hand the heap a block the
         * SPI master is still reading, the same race the write-guard exists for.
         * Withdraw the loan and keep submitting -- the card sequence proceeds
         * with whatever the pool happens to have. */
        s_ring_parked = false;
        s_ring_loan   = 0;
        xSemaphoreGive(s_ring_mux);
        ESP_LOGW(TAG, "tile borrow refused: %d tiles still in flight after 100 ms",
                 (int)s_band_inflight);
        return 0;
    }

    size_t freed = 0;
    for (int t = 0; t < TILE_BUFS; t++) {
        if (s_tile[t]) { freed += s_ring_bytes; free(s_tile[t]); s_tile[t] = NULL; }
    }
    s_tiles_ok  = false;
    s_tiles_n   = 0;
    s_ring_freed = freed;
    *held = true;
    xSemaphoreGive(s_ring_mux);
    ESP_LOGI(TAG, "tile ring borrowed by the card: %u B internal DMA RAM free "
                  "(largest block %u B)",
             (unsigned)freed,
             (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA));
    return freed;
}

/** True while the tile ring is lent out — the one state in which the flush
 *  path DROPS frames on purpose (display.h's loan contract), so the bench
 *  counters stand still without anything being wrong. Read unlocked, the way
 *  the flush path already reads the same int: a 32-bit load is the atomic
 *  word, and the answer names an instant, not an interval. input_router's
 *  switch probe asks this before treating a silent window as a stall; without
 *  it, a 20 s SD write would read exactly like a wedged pipeline. */
/* The ring is out (lent, or back but not yet re-funded): frames are dropped. */
bool display_dma_parked(void) { return s_ring_parked; }

/* Frames sent to the panel since boot, for a bench that wants its own window's rate. */
uint32_t display_frames(void) { return s_bench_frames; }

/* The tile buffers the flush path is driving now (0 while parked). /api/v1/status
 * shows it, because a ring that came back short (1) or not at all (0, parked) is
 * the glass's whole health and nothing on the panel says so. */
int display_tiles(void) { return s_ring_parked ? 0 : s_tiles_n; }

/* A tile of the ring, by pointer, for the card's large reads (orb_theme.c rd_at_bounced:
 * multi-block reads into PSRAM go through internal DMA memory). Owner, 2026-11-09: the
 * card had borrowed the whole ring by freeing it into the heap and allocating it back,
 * which a fragmented pool can refuse; then it asked the heap for 16 KB of its own on
 * every big read, which churned the same pool. This hands over one tile that stays
 * allocated, so the heap is not involved at all, and the glass keeps drawing on the
 * other tile at depth 1 meanwhile (a frame's tiles serialize; ~1 ms each at 80 MHz).
 * NULL when there is no second tile to spare (short ring, parked, or a loan open):
 * the caller reads the slow way. */
void *display_tile_lend(size_t *out_bytes)
{
#if USE_DMA_TILES
    if (!s_ring_mux) return NULL;
    xSemaphoreTake(s_ring_mux, portMAX_DELAY);
    if (s_tile_lent || s_ring_loan > 0 || s_ring_parked || s_tiles_n < 2 ||
        !s_tile[TILE_BUFS - 1]) {
        xSemaphoreGive(s_ring_mux);
        return NULL;
    }
    /* The tile may still be the source of a transfer in flight: drain as the
     * borrow does, and refuse rather than hand out memory the SPI master reads. */
    const int64_t t0 = esp_timer_get_time();
    while (s_band_inflight > 0 && esp_timer_get_time() - t0 < 100000)
        vTaskDelay(1);
    if (s_band_inflight > 0) {
        xSemaphoreGive(s_ring_mux);
        return NULL;
    }
    s_tile_lent = s_tile[TILE_BUFS - 1];
    s_tile[TILE_BUFS - 1] = NULL;
    s_tiles_n = TILE_BUFS - 1;
    xSemaphoreGive(s_ring_mux);
    *out_bytes = s_ring_bytes;
    return s_tile_lent;
#else
    (void)out_bytes;
    return NULL;
#endif
}

void display_tile_return(void *tile)
{
#if USE_DMA_TILES
    if (!tile || !s_ring_mux) return;
    xSemaphoreTake(s_ring_mux, portMAX_DELAY);
    if (tile == s_tile_lent) {
        s_tile[TILE_BUFS - 1] = s_tile_lent;
        s_tile_lent = NULL;
        s_tiles_n = TILE_BUFS;
    }
    xSemaphoreGive(s_ring_mux);
#else
    (void)tile;
#endif
}

bool display_dma_lent(void)
{
    return s_ring_loan > 0;
}

/* Take the ring back after a borrow. Returns ESP_ERR_NO_MEM when the memory did
 * not come back: the loan flag is cleared regardless, so the ring is NOT left
 * parked on a card that outstays its welcome -- the flush path re-funds it on
 * the next frame instead, which is the same retry the boot path already does.
 * A caller that ignores this return leaves the dial correct and merely stalled
 * for one more frame; it does not leak the loan. */
esp_err_t display_dma_return(void)
{
    if (!s_ring_mux) return ESP_OK;
    xSemaphoreTake(s_ring_mux, portMAX_DELAY);
    if (s_ring_loan == 0) {                  /* return without a borrow: no-op */
        xSemaphoreGive(s_ring_mux);
        return ESP_OK;
    }
    if (--s_ring_loan > 0) {                 /* inner return of a nested pair */
        xSemaphoreGive(s_ring_mux);
        return ESP_OK;
    }
    /* The ring is NOT taken back here. This return runs on the task that just
     * released the card -- in practice the httpd task, about to send the reply the
     * card read was for -- and an immediate 18,640 B re-fund left a 1,536 B largest
     * internal block at exactly that moment: one Wi-Fi frame fits, a multi-segment
     * reply does not, and the reply stalled after its headers until the send timed
     * out, holding the one httpd task for every request behind it (bench, orb-A,
     * 2026-10-31: v1.1.40 and v1.1.42 alike, "headers, then nothing" on the zone
     * table after a cut preview). Left PARKED with the loan closed, the flush path
     * re-funds it on the LVGL task once ring_refund_due() says the network has had
     * its window. Never PSRAM-direct meanwhile: at this board's queue depth of 2
     * that piles bounce copies into the very pool being protected. */
    s_ring_freed = 0;
    s_ring_returned_us = esp_timer_get_time();
    xSemaphoreGive(s_ring_mux);
    return ESP_OK;
}

/* Whether the flush path may take the ring back now. Immediately when the pool
 * can fund it and still leave the network a block worth having; otherwise only
 * once RING_NET_WINDOW_US has passed since the loan closed, because the dial must
 * come back whatever the network is doing -- a still dial is the cost, a frozen one
 * is not acceptable. Caller holds s_ring_mux. */
#define RING_NET_RESERVE   8192
#define RING_NET_WINDOW_US 1500000
/* §61: while a carousel that reads the card is up, the glass outranks the network's
 * window: every hold is short, and each one would otherwise still the carousel up to
 * RING_NET_WINDOW_US after the card was done. */
static volatile uint8_t s_ring_urgent;          /* DISPLAY_URGENT_* bits */
void display_ring_urgent_for(uint8_t who, bool on)
{
    if (on) s_ring_urgent |= who; else s_ring_urgent &= (uint8_t)~who;
}
void display_ring_urgent(bool on) { display_ring_urgent_for(DISPLAY_URGENT_CAROUSEL, on); }

static bool ring_refund_due(void)
{
    if (s_ring_returned_us == 0) return true;   /* parked by something else: as before */
    if (s_ring_urgent) return true;
    if (heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA) >=
        s_ring_bytes + RING_NET_RESERVE)
        return true;
    return esp_timer_get_time() - s_ring_returned_us >= RING_NET_WINDOW_US;
}


void display_dma_service(void)
{
    if (!s_ring_mux || !s_ring_parked) return;     /* funded, or never funded */
    bool owed = false;
    xSemaphoreTake(s_ring_mux, portMAX_DELAY);
    if (s_ring_parked && s_ring_loan == 0 && ring_refund_due() && ring_refund() == ESP_OK) {
        s_ring_returned_us = 0;
        owed = s_ring_redraw;          /* ring_refund set it from the dropped frames */
    }
    xSemaphoreGive(s_ring_mux);
    /* The redraw itself stays the flush path's (it re-marks every row); all this
     * owes it is a flush to run in. */
    if (owed) lv_obj_invalidate(lv_screen_active());
}

/* Rows the clock's commit-time painter is about to repaint without LVGL ever
 * having rendered them. They must join the band set or the panel never sees
 * them. Marked in both arrays so it works whether or not a frame is already
 * in flight (frame start folds s_push_row into s_dirty_row; a mark after that
 * fold has to land in s_dirty_row directly). */
void display_mark_rows(int32_t y0, int32_t y1)
{
    if (!s_coalesce_mode) return;
    if (y0 < 0) y0 = 0;
    if (y1 >= SCREEN_HEIGHT) y1 = SCREEN_HEIGHT - 1;
    for (int32_t r = y0; r <= y1; r++) {
        s_push_row[r]   = 1;
#if DB_XCLIP
        mark_dirty_row(r, 0, SCREEN_WIDTH - 1);
#else
        s_dirty_row[r]  = 1;
#endif
    }
}

/* Rows the clock's painter marked THROUGH THIS INTERFACE since the last
 * commit decision. display_commit_row may only clear a row this set holds:
 * a row the LVGL chunk path marked dirty carries pixels LVGL itself
 * rendered, and un-marking those would drop them from the flush. */
static uint8_t s_clock_marked[SCREEN_HEIGHT];

void display_mark_rows_clocked(int32_t y0, int32_t y1)
{
    if (!s_coalesce_mode) return;
    if (y0 < 0) y0 = 0;
    if (y1 >= SCREEN_HEIGHT) y1 = SCREEN_HEIGHT - 1;
    for (int32_t r = y0; r <= y1; r++) {
        s_push_row[r]      = 1;
#if DB_XCLIP
        mark_dirty_row(r, 0, SCREEN_WIDTH - 1);
#else
        s_dirty_row[r]     = 1;
#endif
        s_clock_marked[r]  = 1;
    }
}

void display_commit_row(int32_t y, bool send)
{
    if (!s_coalesce_mode) return;
    if (y < 0 || y >= SCREEN_HEIGHT) return;
    if (!s_clock_marked[y]) return;       /* not ours to decide */
    s_clock_marked[y] = 0;
    s_dirty_row[y]    = (send || s_chunk_row[y]) ? 1 : 0;  /* a row LVGL
        * rendered this frame rides regardless of the clock's compare */
    s_push_row[y]     = 0;                /* consumed: must not refold into the
                                             next frame and resend a stale row */
}

void display_bench_reset(void)
{
    s_bench_frames         = 0;
    s_bench_frame_us_total = 0;
    s_bench_frame_us_max   = 0;
    s_bench_pix            = 0;
    s_bench_chunks         = 0;
    s_bench_submit_us      = 0;
    s_bench_mirror_us      = 0;
    s_bench_render_us      = 0;
    s_bench_render_px      = 0;
    s_render_t0            = 0;
    s_bench_hook_us        = 0;
    s_bench_te_us          = 0;
    s_bench_dma_us         = 0;
}

/* ---- the glass hold (display.h) --------------------------------------------
 * While held, LVGL frames (and the stage's commit hook inside them) land in the
 * mirror and stop there; display_fx_frame is the only thing on the panel. The
 * release marks every row for the next frame and asks LVGL for one, so whatever
 * the mirror holds by then — the app the carousel opened — replaces the
 * carousel's last frame whole. LVGL task only. */
void display_glass_hold(bool on)
{
    if (s_glass_held == on) return;
#if CONFIG_ORB_DEBUG_HTTP
    /* §70: the glass region or nothing. It is a bench aid (a grab of the carousel's frames), and
     * over an app holding most of the region it was 424 KB of the general heap at every open
     * (Gold, 2026-11-21); without it a grab shows the mirror, the app under the carousel. */
    if (on && !s_fx_shadow)
        s_fx_shadow = orb_glass_alloc_only((size_t)SCREEN_WIDTH * SCREEN_HEIGHT * 2);
#endif
    s_glass_held = on;
#if CONFIG_ORB_DEBUG_HTTP
    /* the bench's copy of the held frames goes with the hold: kept, it was 434 KB of PSRAM
     * for every boot after the carousel's first open (owner, 2026-11-09). Its readers and
     * writers run on this task, while the glass is held. */
    if (!on && s_fx_shadow) { orb_glass_free(s_fx_shadow); s_fx_shadow = NULL; }
#endif
    if (!on) {
        memset(s_push_row, 1, sizeof(s_push_row));
        lv_obj_invalidate(lv_screen_active());
    }
}

bool display_glass_held(void) { return s_glass_held; }
uint32_t display_held_frames(void) { return s_held_frames; }

/* The copy costs ~10 ms a frame, a whole refresh: only the frames the carousel says
 * have settled are kept for a bench grab. */
void display_fx_shadow_next(bool on)
{
#if CONFIG_ORB_DEBUG_HTTP
    s_fx_shadow_next = on;
#else
    (void)on;
#endif
}

/* ---- whole-frame push outside LVGL (display.h) -----------------------------
 *
 * The tile path of dma_dirty_bands_locked() with the source swapped: instead of
 * memcpy out of s_fb, each slab is composed straight into the ring buffer it
 * ships from, so the cost read back is compose + wire with no LVGL render and no
 * mirror write. Same write-guard (a buffer is reused only once s_tile_done has
 * counted past the tile it last carried), same FIFO proof. s_last_pending stays
 * false for the whole frame, so the trans-done ISR never mistakes a bench slab
 * for the last band of an LVGL frame and calls flush_ready on nobody's behalf. */
static esp_err_t fx_frame(display_fx_compose_t compose, void *ctx, bool te,
                          display_fx_stats_t *st, bool wait);

esp_err_t display_fx_frame(display_fx_compose_t compose, void *ctx, bool te,
                           display_fx_stats_t *st)
{
    return fx_frame(compose, ctx, te, st, true);
}

/* The carousel's frame: never waits out a ring the card has borrowed. A frame that
 * cannot go now answers ESP_ERR_NOT_FINISHED and the caller draws it on its next poll;
 * waiting here held the router's poll, and the knob with it, for up to 3 s while the
 * hub read the card (Bronze, 2026-11-07). */
esp_err_t display_fx_frame_try(display_fx_compose_t compose, void *ctx, bool te,
                               display_fx_stats_t *st)
{
    return fx_frame(compose, ctx, te, st, false);
}

static esp_err_t fx_frame(display_fx_compose_t compose, void *ctx, bool te,
                          display_fx_stats_t *st, bool wait)
{
    if (!s_panel || !compose || !st) return ESP_ERR_INVALID_ARG;
    memset(st, 0, sizeof *st);
    if (!wait) {
        if (s_ring_parked && s_ring_loan == 0 && ring_refund_due()) {
            if (s_ring_mux) xSemaphoreTake(s_ring_mux, portMAX_DELAY);
            if (s_ring_parked && s_ring_loan == 0 && ring_refund() == ESP_OK) s_ring_returned_us = 0;
            if (s_ring_mux) xSemaphoreGive(s_ring_mux);
        }
        if (s_ring_parked || s_band_inflight > 0 || s_last_pending) return ESP_ERR_NOT_FINISHED;
    }
    /* A card read just before the run (the preview) lends the ring and the flush
     * path only re-funds it after the network's window. Wait that window out and
     * re-fund here, as the flush path would: this is the LVGL task too. */
    for (int64_t w0 = esp_timer_get_time(); wait && s_ring_parked && esp_timer_get_time() - w0 < 3000000; ) {
        if (s_ring_loan == 0 && ring_refund_due()) {
            if (s_ring_mux) xSemaphoreTake(s_ring_mux, portMAX_DELAY);
            if (s_ring_parked && s_ring_loan == 0 && ring_refund() == ESP_OK) s_ring_returned_us = 0;
            if (s_ring_mux) xSemaphoreGive(s_ring_mux);
        }
        if (s_ring_parked) vTaskDelay(pdMS_TO_TICKS(10));
    }
    if (s_ring_mux) xSemaphoreTake(s_ring_mux, portMAX_DELAY);
    esp_err_t e = ESP_OK;
    if (!s_tiles_ok || s_ring_parked || s_tiles_n < 1) {
        e = ESP_ERR_INVALID_STATE;
        goto out;
    }
    /* A quiet bus first: the LVGL frame before this call may still be reading
     * its last bands out of the ring. */
    int64_t t0 = esp_timer_get_time();
    while ((s_band_inflight > 0 || s_last_pending) &&
           esp_timer_get_time() - t0 < 500000) vTaskDelay(1);
    if (s_band_inflight > 0 || s_last_pending) { e = ESP_ERR_TIMEOUT; goto out; }

    if (te) {
        const int64_t tw = esp_timer_get_time();
        wait_for_te();          /* a no-op where the pin never proved live */
        st->te_us = (uint32_t)(esp_timer_get_time() - tw);
    }
    const int nbuf  = s_tiles_n;
    const int tiles = (SCREEN_HEIGHT + TILE_ROWS - 1) / TILE_ROWS;
    st->tiles = nbuf;
    s_tile_done     = 0;
    s_band_inflight = tiles;
    const int64_t f0 = esp_timer_get_time();
    int last_ok[TILE_BUFS];
    for (int b = 0; b < TILE_BUFS; b++) last_ok[b] = -1;
    unsigned ti = 0;
    for (int row = 0; row < SCREEN_HEIGHT; row += TILE_ROWS) {
        const int rows = (SCREEN_HEIGHT - row) < TILE_ROWS ? (SCREEN_HEIGHT - row) : TILE_ROWS;
        const int b = (int)(ti % (unsigned)nbuf);
        if (last_ok[b] >= 0) {
            const int64_t w0 = esp_timer_get_time();
            while (s_tile_done <= (uint32_t)last_ok[b] &&
                   esp_timer_get_time() - w0 < 100000) { }
        }
        const int64_t c0 = esp_timer_get_time();
        compose(row, rows, s_tile[b], ctx);
        st->compose_us += (uint32_t)(esp_timer_get_time() - c0);
#if CONFIG_ORB_DEBUG_HTTP
        if (s_glass_held && s_fx_shadow && s_fx_shadow_next)
            memcpy(s_fx_shadow + (size_t)row * SCREEN_WIDTH, s_tile[b],
                   (size_t)rows * SCREEN_WIDTH * 2);
#endif
        if (orb_edge_arc_shown()) orb_edge_arc_stamp(row, rows, s_tile[b], 0, SCREEN_WIDTH);   /* copy wins the rim (ring-design §8) */
        else                       orb_ring_disp_stamp(row, rows, s_tile[b], 0, SCREEN_WIDTH);  /* after the shadow: pixdiff reads the compose */
        s_bench_pix += (uint64_t)SCREEN_WIDTH * (uint32_t)rows;
        s_bench_chunks++;
        if (esp_lcd_panel_draw_bitmap(s_panel, 0, row, SCREEN_WIDTH, row + rows,
                                      s_tile[b]) != ESP_OK) {
            if (s_band_inflight > 0) s_band_inflight--;
            e = ESP_FAIL;
        } else {
            last_ok[b] = (int)ti;
        }
        ti++;
    }
    /* §5.3 from the carousel's side: every slab above left with the ring stamped into it at
     * this step's alpha, so this asks for the lanes the frame did NOT touch and normally gets 0
     * windows — the row of §11's table that says the carousel costs the ring nothing extra.
     * `frame` is false because a bench frame never leaves an LVGL flush waiting (see above). */
    {
        const int32_t all0 = 0, all1 = SCREEN_HEIGHT - 1;
        ring_lane_step(&all0, &all1, 1, (int)ti, false);
    }
    /* Retire everything before returning: the caller's next frame composes
     * into these same buffers. */
    t0 = esp_timer_get_time();
    while (s_band_inflight > 0 && esp_timer_get_time() - t0 < 200000) { }
    st->frame_us = (uint32_t)(esp_timer_get_time() - f0);
    if (s_band_inflight > 0) e = ESP_ERR_TIMEOUT;
out:
    if (s_ring_mux) xSemaphoreGive(s_ring_mux);
    return e;
}

/* Defined after wait_for_te and the TE witness state (s_te_edge_us, s_te_period_us). */
static void present_wait(void)
{
#if CONFIG_ORB_DEBUG_HTTP && defined(PIN_LCD_TE) && (PIN_LCD_TE >= 0)
    if (s_pace10 && s_te_live && s_te_enable && s_te_period_us && s_pace_last_edge) {
        s_pace_acc += s_pace10;
        const int k = s_pace_acc / 10;
        s_pace_acc -= k * 10;
        const int64_t target = s_pace_last_edge + (int64_t)k * s_te_period_us;
        /* The slack before the target edge is the pre-paint's to spend (plan §49.8): it
         * stops 2.5 ms short so the wait below still catches the target's own edge. */
        if (s_idle_hook) s_idle_hook(target - 2500);
        for (int guard = 0; guard < 16; guard++) {
            wait_for_te();
            if (s_te_edge_us >= target - (int64_t)(s_te_period_us / 2)) break;
        }
    } else {
        if (s_idle_hook) s_idle_hook(esp_timer_get_time() + 3000);
        wait_for_te();
    }
    s_pace_last_edge = s_te_edge_us;
    if (s_hold_rec) {
        const uint32_t i = s_hold_n;
        if (i < HOLD_N) { s_hold_t[i] = s_te_edge_us; s_hold_tag[i] = s_tag_next; s_hold_n = i + 1; }
    }
    s_tag_next = 0;
#else
    wait_for_te();
#endif
}

#if CONFIG_ORB_DEBUG_HTTP
void display_bench_pace(int pace10)
{
    s_pace10 = pace10 < 0 ? 0 : (pace10 > 200 ? 200 : pace10);
    s_pace_acc = 0;
}
void display_bench_tag(uint8_t tag) { s_tag_next |= tag; }
void display_bench_holds_start(void) { s_hold_rec = false; s_hold_n = 0; s_hold_rec = true; }
uint32_t display_bench_holds_stop(const int64_t **t, const uint8_t **tag, uint32_t *period_us)
{
    s_hold_rec = false;
    *t = s_hold_t; *tag = s_hold_tag;
#if defined(PIN_LCD_TE) && (PIN_LCD_TE >= 0)
    *period_us = s_te_period_us;
#else
    *period_us = 0;
#endif
    return s_hold_n;
}
#endif
#if CONFIG_ORB_DEBUG_HTTP
uint32_t display_te_period_us(void) { return s_te_period_us; }
#endif
