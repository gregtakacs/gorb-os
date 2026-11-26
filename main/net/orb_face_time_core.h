#pragma once
/**
 * orb_face_time_core — how long each theme was actually on the glass today (SH, orb-os-net
 * docs/specs/sh-design.md §10 "faceS", rule T5), as a pure decision and a pure table.
 *
 * THE RULE (T5, the whole of it): a theme accrues seconds while its own app is the one
 * showing and the display is awake. Dimmed counts; off (a level of 0), asleep, or behind
 * another app (or the shell, or a carousel over it) does not. The day is the UTC day.
 *
 * THE TABLE: at most ORB_FACE_MAX rows, newest-first by last shown, each the day's running
 * total for one theme id. A theme removed from the card keeps its row (and its seconds) until
 * the day ends or 64 newer themes push it out. The table is reset when the synced UTC day
 * moves forward; a clock stepped back never resets it and never counts against an earlier
 * day, so within a boot a row's number never goes down. Nothing is counted while the clock
 * is not synced, and a reader is told "not measured" (-1) then, never 0. Keeping it across a
 * reboot is not needed: the site keeps the day's largest number.
 *
 * No ESP-IDF, no clock, no allocation: the caller passes the uptime and the UTC seconds, so
 * tools/host_face_time_test.py compiles this file verbatim. The firmware glue (sampling the
 * router, the theme and the dim on the LVGL task, and the lock) is orb_face_time.c.
 */
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define ORB_FACE_MAX     64          /* rows: the check-in carries at most 64 themes        */
#define ORB_FACE_ID_MAX  64          /* a theme id: [a-z0-9_-]{1,64}, the site's grammar     */
#define ORB_FACE_DAY_S   86400u      /* faceS is 0..86400                                     */
#define ORB_FACE_DAY_MS  (ORB_FACE_DAY_S * 1000u)
#define ORB_FACE_GAP_MS  5000u       /* the most one tick credits: a stalled poll is not time */

typedef struct {
    char     id[ORB_FACE_ID_MAX + 1];
    uint32_t ms;                     /* today's milliseconds on the glass, capped at a day   */
} orb_face_ent_t;

typedef struct {
    orb_face_ent_t e[ORB_FACE_MAX];  /* newest-first by last shown                           */
    int            n;
    int64_t        day;              /* the UTC day the rows count (utc / 86400), -1 = none  */
    bool           on;               /* the last tick saw `cur` on the glass, synced, today  */
    uint32_t       at_ms;            /* that tick's uptime                                    */
    char           cur[ORB_FACE_ID_MAX + 1];
} orb_face_t;

/* What the glass is doing right now, as the glue reads it. */
typedef struct {
    const char *app_slug;   /* the router's current entry, NULL before the first switch       */
    bool        app_is_app; /* an app, not the shell (the menu)                               */
    bool        covered;    /* a carousel, a switch in flight or a card is over the app       */
    const char *live_slug;  /* the app the theme the paint path draws belongs to, NULL none   */
    const char *stem;       /* that theme's id (its card stem), NULL when it has none         */
    bool        dimmed;     /* the dim level is applied                                       */
    uint8_t     lit_pct;    /* the owner's lit level                                          */
    uint8_t     dim_pct;    /* the owner's dimmed level (0 = the glass goes dark)             */
} orb_face_view_t;

/** T5: the id of the theme accruing face time now, or NULL when none is. */
const char *orb_face_showing(const orb_face_view_t *v);

/** An empty table, no day yet. */
void orb_face_init(orb_face_t *f);

/** One sample. `now_ms` is the uptime (wrapping); `synced`/`utc_s` the wall clock; `id` the
 *  theme on the glass now (orb_face_showing's answer), NULL for none. The interval since the
 *  last tick is credited to the theme the last tick saw, at most ORB_FACE_GAP_MS of it. */
void orb_face_tick(orb_face_t *f, uint32_t now_ms, bool synced, int64_t utc_s, const char *id);

/** The day's whole seconds for `id`, 0..86400; 0 when it has not shown today; -1 when not
 *  measured (the clock is not synced, or it reads a day before the table's). */
int32_t orb_face_secs(const orb_face_t *f, const char *id, bool synced, int64_t utc_s);

#ifdef __cplusplus
}
#endif
