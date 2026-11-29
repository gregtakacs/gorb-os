#pragma once
/**
 * orb_reach: the wake channel's orb half (orb-os-net docs/specs/services-design.md §5.2-§5.3,
 * slice 2a "FW-W0", a bench build of the loop with no new work kinds).
 *
 * While the site's last session or check-in answer said `wait: true`, the owner's "Reachable
 * remotely" switch (Settings -> STUDIO MODE, default on) is on, the orb is linked and has a lease,
 * the studio task holds GET /api/orb/v1/wait on one kept-open connection in its idle turns
 * (orb_reach_run, in place of its idle sleep: no task, no TCB of its own in the internal pool),
 * with its mbedTLS session and its contexts in PSRAM. A 204 asks again at once; a wake (200 {work: true}) runs one
 * GET /api/orb/v1/work on the same connection and, when the site has work there, opens Studio
 * Mode, which fetches it the normal way; a 404 or {wait: false} stops until an answer says wait
 * again; 409/429/503 wait their Retry-After; a transport failure backs off 30 s, then 60 s.
 *
 * One TLS connection at a time (§5.2): before a Studio session, a check-in, a seed, a LAN upload or
 * install, or an orb_jobs job, its owner calls orb_reach_hold(), which closes the wait (and frees its
 * TLS context) before it returns; orb_reach_release() lets it re-open. The studio task's own work
 * cannot overlap the wait at all (one task); its holds close the connection on the spot. A re-open needs the same
 * internal room as a session's (ST_MIN_LARGEST); without it the task waits 20 s and counts a skip.
 *
 * The bench's numbers: one "WAKE1 ..." line on the serial log every minute and one per wake
 * (orb_reach_core_line / _event), and the same counters in /api/v1/status?full=1 ("wake").
 *
 * The token rides only the Authorization header of a request to the link's own origin; it is
 * never logged, printed or put in an answer.
 */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "orb_reach_core.h"

enum {
    ORB_REACH_BY_STUDIO = 1u << 0,   /* a session, a check-in or a seed (the studio task)          */
    ORB_REACH_BY_LAN    = 1u << 1,   /* a firmware, theme, app or bundle upload or install (LAN)    */
    ORB_REACH_BY_JOB    = 1u << 2,   /* an orb_jobs job                                             */
};

/** Once, from orb_studio_init on a normal boot. kick: wakes the studio task (any task);
 *  site_wait: the last stored word of the site. */
void orb_reach_init(bool (*leased)(void), void (*kick)(void), bool site_wait);
/** The studio task's idle turn, in place of its sleep: hold the wait (or sleep, when there is
 *  none to hold) for at most max_ms (UINT32_MAX: until something wakes the task, and at least
 *  once a minute for the bench line). Returns early on the task's notification. Studio task only. */
void orb_reach_run(uint32_t max_ms);
/** The site's word in a session or check-in answer (studio task). */
void orb_reach_site_says(bool wait);
/** The owner's switch (NVS storage/orb.site "reach", default on). The setter writes flash: the
 *  menu's LVGL task (internal stack) only. */
bool orb_reach_reachable(void);
void orb_reach_set_reachable(bool on);
/** Close the wait (and its TLS context) for `who`, returning once it is closed (at most ~15 s,
 *  a handshake in flight; on the studio task itself, at once); orb_reach_release lets it re-open
 *  once nothing holds it. Any task; holding twice for the same `who` is one hold. */
void orb_reach_hold(uint32_t who);
void orb_reach_release(uint32_t who);
/** The counters now (any task). */
void orb_reach_stats(orb_reach_stats_t *s);
