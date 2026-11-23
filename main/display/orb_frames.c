/* orb_frames.c — the frame-interval window's orb side (orb_frames.h).
 *
 * Two tasks touch the run: the display task stamps (orb_frames_stamp_, from lvgl_flush_cb's
 * commit) and the httpd task starts, polls and closes. The httpd server runs its handlers on
 * one task, so start/poll never race each other. The handoff with the stamp is a busy flag:
 * the stamp raises it, then reads the state; the closer sets the state, then waits for the
 * flag to drop before it sorts and frees. A barrier sits between each write and read, so
 * neither side can see the other's old value (the store-load order a spinlock would give,
 * without a lock in internal RAM). */
#include "orb_frames.h"
#include "orb_frames_core.h"

#include <stdio.h>
#include "esp_attr.h"
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

enum { ST_IDLE = 0, ST_RUN, ST_CLOSING, ST_DONE };

EXT_RAM_BSS_ATTR volatile uint8_t orb_frames_on;
EXT_RAM_BSS_ATTR static volatile uint8_t s_st;
EXT_RAM_BSS_ATTR static volatile uint8_t s_busy;
EXT_RAM_BSS_ATTR static orb_frames_run_t s_run;
EXT_RAM_BSS_ATTR static orb_frames_stats_t s_res;
EXT_RAM_BSS_ATTR static uint32_t s_ms;
EXT_RAM_BSS_ATTR static uint8_t s_capped;
EXT_RAM_BSS_ATTR static uint32_t s_psram_free, s_psram_largest;

void orb_frames_stamp_(int64_t t_us)
{
    s_busy = 1;
    __sync_synchronize();
    if (s_st == ST_RUN) orb_frames_rec(&s_run, t_us);
    __sync_synchronize();
    s_busy = 0;
}

static void close_run(int64_t now)
{
    orb_frames_on = 0;
    s_st = ST_CLOSING;
    __sync_synchronize();
    /* a stamp is a few instructions; 200 ms bounds a display task preempted mid-stamp */
    for (int i = 0; s_busy && i < 200; i++) vTaskDelay(pdMS_TO_TICKS(1));
    orb_frames_finish(&s_run, now, &s_res);
    heap_caps_free(s_run.iv);
    s_run.iv = NULL;
    s_run.cap = 0;
    s_psram_free = (uint32_t)heap_caps_get_free_size(MALLOC_CAP_SPIRAM);
    s_psram_largest = (uint32_t)heap_caps_get_largest_free_block(MALLOC_CAP_SPIRAM);
    s_st = ST_DONE;
}

orb_frames_start_t orb_frames_start(uint32_t ms, bool capped, char *b, size_t n)
{
    const int64_t now = esp_timer_get_time();
    if (s_st == ST_RUN && orb_frames_due(&s_run, now)) close_run(now);
    if (s_st == ST_RUN) {
        snprintf(b, n, "{\"error\":\"busy\",\"state\":\"running\",\"left_ms\":%u}",
                 (unsigned)orb_frames_left_ms(&s_run, now));
        return ORB_FRAMES_BUSY;
    }
    const uint32_t cap = orb_frames_cap_for(ms);
    uint32_t *buf = heap_caps_malloc((size_t)cap * sizeof *buf, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!buf) {
        snprintf(b, n, "{\"error\":\"no psram\",\"bytes\":%u}", (unsigned)(cap * sizeof *buf));
        return ORB_FRAMES_NOMEM;
    }
    s_ms = ms;
    s_capped = capped;
    orb_frames_begin(&s_run, buf, cap, esp_timer_get_time(), ms);
    __sync_synchronize();
    s_st = ST_RUN;
    orb_frames_on = 1;
    snprintf(b, n, "{\"state\":\"running\",\"ms\":%u,\"capped\":%s,\"max_ms\":%u,\"poll_after_ms\":%u}",
             (unsigned)ms, capped ? "true" : "false", (unsigned)ORB_FRAMES_MS_MAX, (unsigned)ms);
    return ORB_FRAMES_STARTED;
}

void orb_frames_poll(char *b, size_t n)
{
    const int64_t now = esp_timer_get_time();
    if (s_st == ST_RUN && orb_frames_due(&s_run, now)) close_run(now);
    if (s_st == ST_RUN) {
        snprintf(b, n, "{\"state\":\"running\",\"ms\":%u,\"left_ms\":%u,\"frames\":%u}",
                 (unsigned)s_ms, (unsigned)orb_frames_left_ms(&s_run, now), (unsigned)s_run.frames);
        return;
    }
    if (s_st != ST_DONE) {
        snprintf(b, n, "{\"state\":\"idle\"}");
        return;
    }
    int k = snprintf(b, n, "{\"state\":\"done\",\"ms\":%u,\"capped\":%s,", (unsigned)s_ms,
                     s_capped ? "true" : "false");
    if (k > 0 && (size_t)k < n) k += orb_frames_json(b + k, n - (size_t)k, &s_res);
    if (k > 0 && (size_t)k < n)
        snprintf(b + k, n - (size_t)k, ",\"psram_free\":%u,\"psram_largest\":%u}",
                 (unsigned)s_psram_free, (unsigned)s_psram_largest);
}
