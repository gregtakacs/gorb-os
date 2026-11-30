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
 * Wake 2b (wake2b-design §2.1, §2.2; deploy order: the site first, so every field below lands on a
 * site whose parsers already read it): the session and check-in bodies carry the owner's switch
 * ("reach"), the check-in echoes the reason of the last wake the orb obeyed ("wake"), and a 404
 * on the wait names why the site stopped it (orb_reach_reported), kept in NVS beside the switch.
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
 *  site_wait: the last stored word of the site; post_nvs: runs orb_studio_nvs_on_radio on the
 *  radio task (internal stack), which writes the refusal word (orb_reach_nvs_on_radio). */
void orb_reach_init(bool (*leased)(void), void (*kick)(void), bool site_wait, bool (*post_nvs)(void));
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
/** Wake 2b: the site's last refusal of the wait, as ORB_REACH_WHY_* (NONE until a 404, and again
 *  after a 204 or a wake). Kept across a reboot (NVS storage/orb.site "reachwhy"). Any task. */
int  orb_reach_reported(void);
/** The same refusal's word ("not_covered", ...) into out: true when there is one (out "" when
 *  not). cap ORB_REACH_CODE_MAX + 1 holds every word. Any task. */
bool orb_reach_reported_word(char *out, size_t cap);
/** The radio task's turn (from orb_studio_nvs_on_radio): writes a changed refusal word. */
void orb_reach_nvs_on_radio(void);
/** Wake 2b: the reason of the last wake the orb obeyed since a check-in carried one, into out
 *  (cap ORB_REACH_REASON_MAX + 1): true when one is pending. Studio task. */
bool orb_reach_wake_echo(char *out, size_t cap);
/** A check-in carried `word` to the site: clear the echo, unless a newer wake replaced it. */
void orb_reach_wake_echo_sent(const char *word);
/** Wake 2b (wake2b-design §2.4): the word the STUDIO MODE page's reach row wears. */
typedef enum {
    ORB_REACH_DISPLAY_OFF = 0,    /* reachable remotely: off                                      */
    ORB_REACH_DISPLAY_ASLEEP,     /* on - asleep: on, but not heard of late (the factory orb too)   */
    ORB_REACH_DISPLAY_NOW,        /* on - reachable now: a fresh poll answer, or a claim pending     */
    ORB_REACH_DISPLAY_NOCOVER,    /* not covered by your plan: the site's own standing refusal       */
} orb_reach_display_t;
/** The row's state from passed-in values, whole and on its own (no module state, no clock):
 *  why is an orb_reach_reported() ORB_REACH_WHY_*, last_answer_ms the uptime-ms stamp of the last
 *  wait answer (0: never). notcovered outranks everything the dial itself could say; then off
 *  (switch off, or the site's switched_off); a paused, unknown or missing code is asleep; an
 *  answer within 120 s of now_ms (or a pending claim) is now; anything else is asleep. */
orb_reach_display_t orb_reach_display(bool switch_on, int why, int64_t last_answer_ms,
                                      bool claim_pending, int64_t now_ms);
/** The same decision, read from the module's own state and the monotonic clock. Any task. */
orb_reach_display_t orb_reach_display_state(void);
/** The counters now (any task). */
void orb_reach_stats(orb_reach_stats_t *s);
