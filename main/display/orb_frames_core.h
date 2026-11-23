/* orb_frames_core.h — the frame-interval readout's pure part (GET /api/v1/debug/frames).
 *
 * The clock bench steps (docs/specs/clock-bench-prototypes.md, clock-text-design.md,
 * hand-gen-design.md) pass on "the fps holds and the p95 frame time moves under 5 %, over
 * 60 s after a 10 s settle". card_bench?op=idle gives only an fps over at most 20 s. This
 * records the interval between consecutive frames the display actually sent to the panel
 * (the commit stamp after the TE wait, display.c) for a window of up to ORB_FRAMES_MS_MAX,
 * and reduces it to frames, fps, mean, p50, p95 and max.
 *
 * Plain C99 with the clock handed in, so tools/host_frames_test.py compiles this file
 * verbatim on gcc. The orb side (orb_frames.c) owns the PSRAM buffer, the one-at-a-time
 * rule and the handoff between the display task that stamps and the httpd task that reads.
 *
 * Percentiles are nearest-rank over the sorted intervals: pN is the value at rank
 * ceil(N/100 * n) (1-based), so p50 of {1,2,3,4} is 2, p95 of 20 values is the 19th and
 * p100 is the max. No interpolation: every answer is an interval that really happened.
 */
#ifndef ORB_FRAMES_CORE_H
#define ORB_FRAMES_CORE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define ORB_FRAMES_MS_MAX   60000   /* the longest window; a longer ask is capped and says so */
#define ORB_FRAMES_FPS_ROOM 120     /* intervals kept per second of window (the panel runs ~60) */

/* One measurement. iv/cap are the caller's buffer; nothing here allocates. */
typedef struct {
    uint32_t *iv;        /* intervals, us, in arrival order (sorted by orb_frames_finish) */
    uint32_t  cap;       /* slots in iv */
    uint32_t  n;         /* intervals kept */
    uint32_t  over;      /* intervals that found iv full (counted, not kept) */
    uint32_t  frames;    /* frames committed inside the window */
    int64_t   t0, end;   /* the window, us on the caller's clock: [t0, end) */
    int64_t   prev;      /* the last frame's stamp, 0 = none yet */
} orb_frames_run_t;

typedef struct {
    uint32_t frames, intervals, over;
    uint32_t window_us;
    uint32_t mean_us, p50_us, p95_us, max_us;
    double   fps;
} orb_frames_stats_t;

/** Parse the door's ms argument. NULL or "" -> -1 (the caller polls). A decimal 1..any ->
 *  0 with *ms set, capped to ORB_FRAMES_MS_MAX and *capped true when it was. Anything else
 *  (0, a sign, a letter, more than 9 digits) -> -2. */
int      orb_frames_parse_ms(const char *arg, uint32_t *ms, bool *capped);
/** Slots a window of ms needs: ORB_FRAMES_FPS_ROOM a second, plus 16. */
uint32_t orb_frames_cap_for(uint32_t ms);
void     orb_frames_begin(orb_frames_run_t *r, uint32_t *buf, uint32_t cap, int64_t t0, uint32_t ms);
/** One committed frame at t. A stamp outside [t0, end) is not counted. */
void     orb_frames_rec(orb_frames_run_t *r, int64_t t);
bool     orb_frames_due(const orb_frames_run_t *r, int64_t now);
/** Milliseconds left in the window at now (0 when due). */
uint32_t orb_frames_left_ms(const orb_frames_run_t *r, int64_t now);
/** Nearest-rank percentile of n sorted values (0 when n == 0). */
uint32_t orb_frames_pct(const uint32_t *sorted, uint32_t n, uint32_t pct);
/** Close the run at now (the window is [t0, min(now, end))), sort iv and reduce it. */
void     orb_frames_finish(orb_frames_run_t *r, int64_t now, orb_frames_stats_t *s);
/** The done answer's numbers as JSON members (no braces), for the door to wrap. */
int      orb_frames_json(char *b, size_t n, const orb_frames_stats_t *s);

#ifdef __cplusplus
}
#endif
#endif
