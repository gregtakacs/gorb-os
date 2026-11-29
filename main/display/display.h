#pragma once
/**
 * Display subsystem — brings up QSPI + LVGL.
 */

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "esp_lcd_types.h"
#include "sdkconfig.h"   /* CONFIG_ORB_DEBUG_HTTP gates the fx bench seam */
#include "orb_ring.h"    /* orb_ring_lane_t: the ring's refresh seam below is typed in lanes */

#ifdef __cplusplus
extern "C" {
#endif

/** The one core the LCD bus lives on: the SPI2 interrupt is registered here
 *  (display.c, isr_cpu_id) and the LVGL task is pinned here (main.c). IDF's
 *  spi_bus_lock races across cores -- an acquire on one core and the
 *  trans-done ISR on the other can lose the bus hand-off, leaving the acquirer
 *  blocked forever (portMAX_DELAY). Seen twice overnight on orb-B, v1.1.45:
 *  lvgl parked in spi_device_acquire_bus holding the ring mutex, httpd behind
 *  it in display_dma_borrow, the bus lock showing LOCK set with no acquiring
 *  device and no BG work. Espressif's LCD note ("SPI bus lock has concurrency
 *  race in multi-core scenarios") prescribes exactly this pinning. Core 1 keeps
 *  the panel off the radio's core. display_band_commit hops a caller that is
 *  not pinned here onto a helper task that is, so the overlay obeys it too. */
#define DISPLAY_LCD_CORE 1

/** Bring up QSPI + panel + disp_on + the LVGL handle, WITHOUT arming the flush
 *  path. Call before anything that may take seconds in front of the glass
 *  (theme load, install) so the boot overlay has a live panel (§6.2). */
esp_err_t display_panel_early(void);

/** Initialize LVGL's flush path on the early panel. Call after the theme has
 *  resolved and before the LVGL task is created. Returns ESP_ERR_INVALID_STATE
 *  if display_panel_early() has not run. */
esp_err_t display_init(void);

/** Get the esp_lcd panel handle (for brightness, etc.). */
esp_lcd_panel_handle_t display_get_panel(void);

/** Paint one full-width band of RGB565 outside the LVGL pipeline and return
 *  only after its DMA has retired (§32.5). The boot overlay reuses one band
 *  buffer; an async submit would race the next band's stamp against the
 *  current band's wire bytes. Safe from any task once display_panel_early()
 *  has run: a caller not pinned to DISPLAY_LCD_CORE is served by a helper task
 *  that is, and blocks until it answers. Bad geometry answers
 *  ESP_ERR_INVALID_ARG. */
esp_err_t display_band_commit(int y, int rows, const uint16_t *band);

/** Drain the band seam to a quiet bus (§32.5 residual (a)). Waits until every
 *  in-flight band transaction has retired, up to the same 500 ms ceiling the
 *  commit path uses. A painter that shares one reused buffer with an earlier
 *  starved commit MUST call this before stamping it again — commit's own
 *  drain runs after the stamp and cannot protect it. ESP_ERR_TIMEOUT means a
 *  band may still be in flight: abandon the frame, do not stamp. */
esp_err_t display_band_quiet(void);

/**
 * Enable/disable the tear-effect (vertical-blanking) wait around each flush.
 * Only has an effect if the TE pin was proven live at init.
 */
void     display_set_te(bool on);

/** True when TE sync is currently active (pin live AND enabled). */
bool     display_te(void);

/** Cumulative microseconds spent waiting for TE (frame-budget telemetry). */
uint32_t display_te_wait_us(void);

/**
 * Full-page refresh benchmark counters, accumulated in the flush path: a frame is
 * booked from the submit of its first row-chunk to the DMA-completion of its last.
 * Snapshot the running totals (any out-param may be NULL); reset zeroes them.
 */
void display_bench_snapshot(uint32_t *frames, uint64_t *us_total, uint32_t *us_max);

/** Pixels + flush row-chunks handed to the panel since reset/before now. */
void display_bench_stats(uint64_t *pix, uint32_t *chunks);

/** Cumulative µs spent inside flush_cb (swap + mirror + TE wait + draw_bitmap
 *  submit — the whole callback, not just the submit phase). */
uint64_t display_bench_submit_us(void);

/** Commit-phase breakdown of the submit time (any out-param may be NULL):
 *  mirror = chunk byte-swap into s_fb, hook = the clock's L4 composite,
 *  te = wait_for_te, dma = the band submits (bounce copies, not wire time).
 *  Same monotonic totals as display_bench_submit_us(); read them as deltas. */
void display_bench_phases_us(uint64_t *mirror, uint64_t *hook,
                             uint64_t *te, uint64_t *dma);

/** LVGL render totals (either out-param may be NULL): us billed to the window
 *  between one flush_cb exit and the next entry, and the pixels LVGL drew in
 *  those windows (the sum of chunk areas). Dividing the two gives us/kpx, which
 *  is what separates a plate re-blit (a copy) from a transform (a re-sample).
 *  Read as deltas, like display_bench_phases_us(). */
void display_bench_render_us_px(uint64_t *us, uint64_t *px);

/** The panel-write witness: the longest TE-edge-to-last-band-done since the last
 *  read (reset by the read), the running count of frames whose write outlasted one
 *  panel scan, the running count of frames timed, and the scan length measured at
 *  init (0 when TE is off). Any out-param may be NULL. */
void display_bench_wire(uint32_t *max_us, uint32_t *overscan, uint32_t *frames,
                        uint32_t *scan_us);

/** lvgl_task's own loop: time inside lv_timer_handler, the sleep it asked for and
 *  the sleep it got. Running totals; read as deltas. */
/** The tile-vs-scan witness: the worst landing lag behind a scan that left row 0 at
 *  the TE edge since the last read (reset by it) and the row it was at, the running
 *  counts of tiles that lagged and tiles timed, and the TE pulse's high and low
 *  lengths measured at init. */
void display_bench_scan(int32_t *lag_max_us, uint32_t *lag_row, uint32_t *late_tiles,
                        uint32_t *tiles, uint32_t *te_high_us, uint32_t *te_low_us);

void display_bench_loop_add(uint32_t handler_us, uint32_t asked_ms, uint32_t slept_us);
void display_bench_loop(uint64_t *handler_us, uint64_t *asked_us, uint64_t *slept_us);

/* ---- Cadence probe (temporary instrumentation; set to 0 after capture) ----
 * The 7-vs-8 fps question is flush-cadence variance, and second-averages
 * cannot answer it: one 200 ms frame and five 132 ms frames read identically
 * to six uniform 150 ms frames. With the flag on, every committed frame is
 * booked into a small ring at its DMA-completion (the same site that bumps
 * the bench frame count), and display_cadence_drain() prints them as one
 * serial line each. Call the drain from the clock's per-second report so the
 * records land interleaved with the CAD tk tick lines (same clock task, so
 * log order equals event order within a second). */
#define DISPLAY_CADENCE_PROBE 0

/* ---- FPS-budget bench instrumentation (leave all four at 0 when not sweeping)
 * docs/history/fps-budget-benchmark-plan.md Phase 2: price one blended pixel against one
 * refreshed row. The commit hook paints DISPLAY_BENCH_PX solid-colour blocks,
 * 60x60 = 3600 px each, so the ladder 18/36/72/112 adds the planned
 * 65k/130k/259k/403k px/tick, blended through the very blend_px() the real
 * layers use. Blocks walk every tick so the flush gate cannot settle them out
 * of the DMA, and the CAD bands/px fields are the proof the ink shipped.
 * Measured result: docs/history/fps-budget-findings-2026-10-10.md. */
#define DISPLAY_BENCH 0
#define DISPLAY_BENCH_PX 0
/* DISPLAY_BENCH_ALPHA selects the operation: 255 takes blend_px's opaque
 * shortcut (swap + write, no maths, measured 76 ns/px); 128 runs the real
 * mix_16_16 the dial's layers pay (185-232 ns/px). Sweeping at 255 prices the
 * wrong op and makes the px curve look flat. */
#define DISPLAY_BENCH_ALPHA 255
/* 0 = every block stays inside the shipped GIF row band [128..335], pinning
 * the row union while only the blend count moves. 1 = blocks spread over the
 * whole page, so the same ink count moves the ROW union instead: the only way
 * to measure the row term without changing the art. */
#define DISPLAY_BENCH_SPREAD 0

#if DISPLAY_CADENCE_PROBE
/** Print-and-clear every cadence record booked since the last drain. */
void display_cadence_drain(void);
#endif


/**
 * Mark a closed range of panel rows as needing to go out with the next flush,
 * without writing any pixels. The clock's commit-time layer painter repaints
 * rows that LVGL was never asked to re-render (the wedge a rotating hand
 * vacates), so nothing else would put them in the band set — the mirror would
 * be right and the glass wrong. Range is clipped to the panel; LVGL-task only.
 */
void display_mark_rows(int32_t y0, int32_t y1);

/**
 * display_mark_rows for the clock's commit-time painter: same band marking,
 * but the rows are additionally registered as the clock's own, so
 * display_commit_row may later un-mark them if the re-composite reproduced
 * what the mirror already held.
 */
void display_mark_rows_clocked(int32_t y0, int32_t y1);

/**
 * Decide whether one row participates in the next flush. The clock's commit
 * hook owns this decision for every row it re-composites: it has the mirror,
 * so it can compare against what the glass already shows and skip the DMA of
 * rows whose repaint came out byte-identical (a rotating carriage re-blends
 * a whole disc every tick but visibly changes only its wedge). Sets both the
 * in-flight and not-yet-folded row sets so the answer sticks whichever side
 * of the frame-start fold the call lands on. LVGL-task only.
 */
void display_commit_row(int32_t y, bool send);

/* ---- the ring's own refresh (plan §64.11, docs/specs/rim-design.md §5) ----------
 * A ring-only step does not owe the app's rows: it owes the annulus, as the lanes
 * ring_lanes() found (rim-2). Those lanes go out INSIDE the flush's own commit — under the same
 * s_ring_mux, after that commit's bands, inside the blanking window the flush just waited for,
 * out of the tile ring the flush already owns — because that is the one place on the bus that
 * has already waited for the edge and holds the write-guard (§5.1). Nothing here is a second
 * submitter, nothing here writes s_fb (the lanes are read out of it, which is why /fb cannot
 * see the ring), and both entry points belong to the LVGL task like every other bus writer. */

/** True when the tiled path can carry a lane batch now: the mirror is up, the ring is funded at
 *  two tiles (a lane reuses the ping-pong buffers, so one tile and no park means no lanes), and
 *  the copy arc's own rule that the flush already applies. False is the degradation the ring
 *  service logs once and falls back to display_mark_rows() for (§5.1). */
bool display_ring_lanes_ready(void);

/** Send `n` lanes (row order, even-aligned) as one batch, taking s_ring_mux itself and waiting
 *  for a quiet bus first: for a ring step with no flush to ride — the retry the ring service
 *  makes when a commit did not carry its batch. LVGL task only, and never while the glass is
 *  held. Answers the windows submitted, 0 when the tiles, the mirror or the bus refused. */
int display_ring_lanes(const orb_ring_lane_t *lanes, int n);

/** The wall time of the last lane batch, microseconds, for the ring's governor (§6.3). 0 when
 *  no batch has run since boot. */
uint32_t display_ring_last_batch_us(void);

/**
 * Hook invoked at flush-commit AFTER every chunk (LVGL-rendered and pushed)
 * has been mirrored into the panel framebuffer but BEFORE the TE wait and the
 * band DMAs read it out. The clock uses this single safe window to composite
 * its overlay layers straight into the mirror (bypassing LVGL's ~500 cyc/px
 * rotated-blit re-composite). Runs on the LVGL task; pass NULL to detach.
 */
typedef void (*display_commit_hook_t)(void);
void display_set_commit_hook(display_commit_hook_t hook);

/** The panel mirror (byteswapped RGB565, stride == SCREEN_WIDTH) for direct
 *  compositing at commit time; NULL when the coalescing mirror is off.
 *  LVGL-task only, and only meaningful from inside the commit hook. */
uint16_t *display_fb_mirror(void);

/* ---- one-shot frame capture, so "it looks right" can be measured ----------
 *
 * The CO5300's GRAM is write-only over QSPI, so the panel cannot be read back
 * and the PSRAM mirror is the only full-frame record of what the glass shows.
 * Copying it from the HTTP task races the LVGL task mid-chunk and yields a
 * torn image with no way to tell, so a capture is ARMED and then performed by
 * the LVGL task itself, in the same post-composite window the clock's commit
 * hook uses (after every chunk is mirrored and after the clock's overlays are
 * in). What comes back is therefore a frame the panel actually received.
 *
 * A screen that never repaints never commits, so nothing copies: `wait` ms
 * elapses and the caller may fall back to display_capture_direct(), which
 * copies from the calling task and REPORTS itself as torn rather than pretending.
 *
 * Used only by the gated /api/v1/fb door; the state lives here either way,
 * because the mirror and the one safe copy site both do.
 */
bool      display_capture_present(void);   /* false = no PSRAM mirror in this build */
esp_err_t display_capture_arm(void);       /* ESP_ERR_NO_MEM if staging cannot alloc */
bool      display_capture_ready(uint32_t *seq, bool *torn);
const uint16_t *display_capture_data(void);/* valid until the next arm/direct */
size_t    display_capture_bytes(void);
/** Copy now, from this task. Reports torn=true. Refuses while a commit is mid-copy. */
esp_err_t display_capture_direct(uint32_t *seq);
/** Take back an arm no commit honoured: ARMED -> IDLE, READY untouched. The
 *  /api/v1/fb door calls it on every exit after arming, so a starved poll can
 *  never leave the slot held for the captures that follow. */
void      display_capture_disarm(void);

/**
 * Lend the display's tile ring (2 x 18,640 B of internal DMA RAM) to another
 * peripheral for one sequence, and take it back. The SD driver's bring-up and
 * every unaligned sdmmc_write_words ask the same pool for small DMA-capable
 * blocks, and with the radio associated that pool fragments below the ask:
 * measured, 125 bytes refused with 4,315 bytes free. Lending is the only lever
 * that works, because it is the one large freeable block on the board.
 *
 * While the loan is open the flush path DROPS frames rather than submitting
 * them (PSRAM-direct is not an option at this board's trans_queue_depth), so
 * the dial freezes on its last frame — the panel holds its own GRAM, so nothing
 * blanks — and re-sends the whole page from the mirror when the ring returns.
 *
 * display_dma_borrow() returns the bytes handed over, or 0 when there was
 * nothing to lend: a board that booted without the ring, or a nested call
 * inside a loan that already covers it. Refcounted, so pairs may nest. Safe
 * from any task; the free waits for in-flight tiles to retire.
 *
 * display_dma_return() takes the ring back. ESP_ERR_NO_MEM means the memory did
 * not come back THIS call; the loan is still closed, and the flush path re-funds
 * the ring on its next frame, so the dial recovers on its own and a caller may
 * ignore the status. Until it does, the glass holds its last frame.
 */
size_t  display_dma_borrow(void);
/* The same loan, and *held says whether the caller now holds a share of the count: true for a
 * first loan and for a nested one (which hands over 0 bytes yet still counts, so it must be
 * returned), false when nothing was lent at all. Pair display_dma_return() on *held, never on
 * the bytes, or a nested 0 leaves the count up and the ring is never re-funded. */
size_t  display_dma_borrow_counted(bool *held);
esp_err_t display_dma_return(void);
/** True while the ring is lent and the flush path drops frames on purpose —
 *  the explanation a stall probe must take before it believes the silence. */
bool    display_dma_lent(void);
/** One tile of the ring by pointer, for a large card read's bounce: nothing is
 *  freed, and the glass draws on the other tile meanwhile. NULL when none can be
 *  spared. Give it back with display_tile_return before releasing the card. */
void   *display_tile_lend(size_t *out_bytes);
void    display_tile_return(void *tile);
/** True while the ring is lent OR returned but not yet re-funded: every frame drops. */
bool    display_dma_parked(void);
/** Tile buffers in use now: 2 healthy, 1 short, 0 parked. */
int     display_tiles(void);
/** Frames sent to the panel since boot. */
uint32_t display_frames(void);
/** The ring's return when nothing else would make it: the flush path re-funds the
 *  ring and re-sends the frames it dropped, but a still page (the menu after a card
 *  walk) never flushes, so the panel kept the picture from before the read until a
 *  knob turn dirtied something. Once the loan is closed and the network has had its
 *  window, this re-funds and, if frames were dropped, invalidates the screen so the
 *  next pass sends the whole page. LVGL task only, once per pass. */
void    display_dma_service(void);

void display_bench_reset(void);

/* ---- the glass hold (the carousel, plan §54) ----
 * On: LVGL frames reach the mirror and stop there, so only display_fx_frame paints the
 * panel. Off: every row is re-sent on the next LVGL frame, which the call requests.
 * LVGL task only. */
void display_glass_hold(bool on);
/* §61: take the ring back from the card at once rather than after the network's window
 * (RING_NET_WINDOW_US), while on. The theme carousel holds it on while it is up. */
void display_ring_urgent(bool on);
/* The same, per holder, so one cannot clear another's: the carousel's (above), and the
 * map service's while the app on the glass waits for a render (radar-plan §6.15). */
enum { DISPLAY_URGENT_CAROUSEL = 1, DISPLAY_URGENT_MAP = 2, DISPLAY_URGENT_FILL = 4 };   /* FILL: theme-cache-plan */
void display_ring_urgent_for(uint8_t who, bool on);
bool display_glass_held(void);
/* LVGL frames that reached the mirror while the glass was held, counting up: the
 * carousel waits on it for the app it opened to draw before fading to it. */
uint32_t display_held_frames(void);
/* Debug builds: keep the next display_fx_frame for the bench's direct grab (the
 * carousel sets it on its settled frames). A no-op otherwise. */
void display_fx_shadow_next(bool on);

/* ---- whole-frame push outside LVGL (the carousel; the transition bench, orb_fx.c)
 *
 * The question the bench answers is what a shell transition costs when LVGL is
 * not in the frame at all: a painter fills each TILE_ROWS slab of the page
 * straight into the internal-DMA tile ring, and the slab goes out while the
 * next one is composed. compose(y, rows, dst, ctx) must write `rows` full-width
 * rows in WIRE order (byte-swapped RGB565, stride SCREEN_WIDTH) and nothing
 * else. s_fb is NOT written: the glass and the mirror disagree until the caller
 * pushes the mirror back (compose = copy out of display_fb_mirror()).
 *
 * LVGL task only, between flushes. Refused with ESP_ERR_INVALID_STATE while the
 * ring is lent or unfunded. te waits one blanking edge before the first slab. */
typedef void (*display_fx_compose_t)(int y, int rows, uint16_t *dst, void *ctx);
typedef struct {
    uint32_t te_us;        /* blanking wait before the first slab   */
    uint32_t compose_us;   /* inside compose(), summed over slabs   */
    uint32_t frame_us;     /* first slab start to last retire      */
    int      tiles;        /* ring depth this frame ran on          */
} display_fx_stats_t;
esp_err_t display_fx_frame(display_fx_compose_t compose, void *ctx, bool te,
                           display_fx_stats_t *st);
/* The same frame, never waiting: ESP_ERR_NOT_FINISHED while the card has the ring or
 * the bus is busy, for a caller (the carousel) that must keep its poll moving. */
esp_err_t display_fx_frame_try(display_fx_compose_t compose, void *ctx, bool te,
                               display_fx_stats_t *st);

#if CONFIG_ORB_DEBUG_HTTP

/* ---- the grid bench (plan §49.7): paced presentation and the hold log ----
 * pace10 > 0 presents each LVGL frame pace10/10 panel refreshes after the last (75
 * alternates 7 and 8); 0 = the shipped next-edge present. tag ORs bits into the next
 * presented frame's record (bit 0 = it carried a gear frame). holds_start clears and arms
 * the log; holds_stop disarms it and lends its arrays (edge times in us, tags) and the
 * measured refresh period. LVGL-task writers; read the arrays only after stop. */
void     display_bench_pace(int pace10);
void     display_bench_tag(uint8_t tag);
void     display_bench_holds_start(void);
uint32_t display_bench_holds_stop(const int64_t **t, const uint8_t **tag, uint32_t *period_us);
uint32_t display_te_period_us(void);
/* Work the present may run in the slack before its edge (pre-paint, plan §49.8): called
 * with the instant it must return by; NULL detaches. */
void     display_set_idle_hook(bool (*fn)(int64_t deadline_us));
#endif

/** LVGL passes completed: lvgl_task marks one after every lv_timer_handler()
 *  returns. A task that must not race a render in progress (the theme store,
 *  about to unmap the bank the old dial draws from) waits for this to advance
 *  twice: one pass may have started before it looked, the second began after. */
void     display_lvgl_pass_mark(void);
uint32_t display_lvgl_passes(void);
/** The LVGL pool as last sampled on the LVGL task (about 1 Hz): its size, free bytes,
 *  largest free block and high-water mark. All zero before the first sample. */
void     display_lv_mem(uint32_t *total, uint32_t *free_b, uint32_t *biggest, uint32_t *peak);

#ifdef __cplusplus
}
#endif
