/* The Wi-Fi scan's decisions — contract in orb_scan_core.h, design in
 * docs/specs/bf-v191-bench-fixes-firmware.md §2 (BF1). Pure C: tools/host_scan_test.py compiles
 * this file as is, and orb_net.c is the only caller on the device. */
#include "orb_scan_core.h"

#include <string.h>

#define US_S 1000000LL

static orb_scan_ans_t ans_none(void)
{
    const orb_scan_ans_t a = { ORB_SCAN_DO_NONE, -1, 0, NULL };
    return a;
}

/* The soonest deadline still standing, in whole seconds from now (0: nothing left to wait for).
 * One one-shot serves every deadline, so the core is asked again at the earliest one and the
 * later ones survive as its own state: a 2 s retry never eats the 15 s that owes the ending.
 * Rounded UP — a deadline 13 s out must not be armed for 12 and settle the scan early. */
static uint32_t next_wait_s(const orb_scan_core_t *c, int64_t now_us)
{
    int64_t soon = 0;
    if (c->retry_at_us && (!soon || c->retry_at_us < soon)) soon = c->retry_at_us;
    if (c->defer_until_us && (!soon || c->defer_until_us < soon)) soon = c->defer_until_us;
    if ((c->want & ORB_SCAN_SRC_CONSOLE) && c->end_at_us &&
        (!soon || c->end_at_us < soon)) soon = c->end_at_us;
    if (!soon) return 0;
    const int64_t left = soon - now_us;
    return (left <= 0) ? 1u : (uint32_t)((left + US_S - 1) / US_S);
}

/* The latches of a fresh ask. Both retries and the single PROVSCAN-BUSY are per ask: A1.7's 50
 * SCAN lines in one second are one scan, at most one BUSY, and one ending. */
static void ask_fresh(orb_scan_core_t *c)
{
    c->retried_status = false;
    c->retried_empty = false;
    c->busy_printed = false;
}

/* The wait is over: try the driver now. The retry and BUSY latches survive, because this is the
 * same ask trying again, and the console's ending stays owed until it is said. */
static orb_scan_ans_t start_now(orb_scan_core_t *c, int64_t now_us)
{
    c->deferred = false;
    c->defer_until_us = 0;
    c->retry_at_us = 0;
    const orb_scan_ans_t a = { ORB_SCAN_DO_START, ORB_SCAN_ST_SCANNING,
                               next_wait_s(c, now_us), NULL };
    return a;
}

/* An answer went out: nobody is owed anything, and no deadline is left standing. */
static orb_scan_ans_t settle(orb_scan_core_t *c, int doing, int state, const char *line)
{
    c->want = 0;
    c->deferred = false;
    c->defer_until_us = 0;
    c->retry_at_us = 0;
    c->end_at_us = 0;
    const orb_scan_ans_t a = { doing, state, 0, line };
    return a;
}

/* The END or FAIL ending of §2.2.6. The word is owed to a console request only: a phone that
 * asked over the page reads the state instead, exactly as it did before this file existed. */
static orb_scan_ans_t ending(orb_scan_core_t *c, int state, const char *line)
{
    const bool owed = (c->want & ORB_SCAN_SRC_CONSOLE) != 0;
    return settle(c, (owed && line) ? ORB_SCAN_DO_PRINT : ORB_SCAN_DO_NONE, state,
                  owed ? line : NULL);
}

/* A failure or an empty list young enough to be the radio's fault rather than the room's
 * (§2.2.4, §2.2.5): keep the answer pending, and try once more in 2 s. */
static orb_scan_ans_t retry_soon(orb_scan_core_t *c, int64_t now_us)
{
    c->retry_at_us = now_us + (int64_t)ORB_SCAN_RETRY_S * US_S;
    const orb_scan_ans_t a = { ORB_SCAN_DO_WAIT, -1, next_wait_s(c, now_us), NULL };
    return a;
}

void orb_scan_core_init(orb_scan_core_t *c)
{
    memset(c, 0, sizeof *c);
}

orb_scan_ans_t orb_scan_core_request(orb_scan_core_t *c, int src, int state, bool joining,
                                     int64_t now_us, int64_t uptime_us)
{
    (void)uptime_us;                      /* the boot's age only decides what a DONE means */
    if ((src & ORB_SCAN_SRC_CONSOLE) && !(c->want & ORB_SCAN_SRC_CONSOLE)) {
        ask_fresh(c);                     /* a console request the core had not heard yet */
        c->end_at_us = now_us + (int64_t)ORB_SCAN_SETTLE_S * US_S;   /* §2.2.6's 15 s */
    }
    c->want |= src;

    orb_scan_ans_t a = ans_none();
    if (state == ORB_SCAN_ST_SCANNING) {
        /* A1.2: mid-scan is a no-op with no second line, so eager re-pushes cannot stack scans
         * on top of the one the air already holds. */
        a.wait_s = next_wait_s(c, now_us);
        a.doing = a.wait_s ? ORB_SCAN_DO_WAIT : ORB_SCAN_DO_NONE;
        return a;
    }
    if (joining) {
        /* §2.2.2: deferred, never dropped. Say BUSY once and keep the ask standing. */
        c->deferred = true;
        if (c->defer_until_us <= now_us)
            c->defer_until_us = now_us + (int64_t)ORB_SCAN_BUSY_S * US_S;
        a.state = ORB_SCAN_ST_BUSY;
        a.wait_s = next_wait_s(c, now_us);
        if ((src & ORB_SCAN_SRC_CONSOLE) && !c->busy_printed) {
            c->busy_printed = true;
            a.doing = ORB_SCAN_DO_PRINT;
            a.line = ORB_SCAN_LINE_BUSY;
        } else {
            a.doing = ORB_SCAN_DO_WAIT;
        }
        return a;
    }
    /* A1.2: BUSY, FAILED, READY and IDLE all re-arm, as the page's ?fresh already did. */
    ask_fresh(c);
    return start_now(c, now_us);
}

orb_scan_ans_t orb_scan_core_done(orb_scan_core_t *c, int state, int status, int records,
                                  int64_t now_us, int64_t uptime_us)
{
    if (state != ORB_SCAN_ST_SCANNING) {
        /* A1.6, and the guard scan_collect has always had: the ending went out already (or
         * nobody armed this one), so the driver's list still has to be freed and nothing more is
         * said. A deadline the deferred start left standing stays armed. */
        const orb_scan_ans_t a = { ORB_SCAN_DO_FREE, -1, next_wait_s(c, now_us), NULL };
        return a;
    }
    const bool early = uptime_us < (int64_t)ORB_SCAN_EARLY_S * US_S;
    if (status != 0) {
        /* §2.2.4: the driver aborted the scan, which is what it does around a connect. Young,
         * that is the radio's fault once; the second time, or later in the boot, is the truth. */
        if (!c->retried_status && early) {
            c->retried_status = true;
            return retry_soon(c, now_us);
        }
        return ending(c, ORB_SCAN_ST_FAILED, ORB_SCAN_LINE_ABORTED);
    }
    if (records == 0 && !c->retried_empty && early) {
        /* §2.2.5: an empty list inside the first 20 s of a boot is a radio that had not settled,
         * not a room with no networks. A real empty room prints END 0 about 4 s later. */
        c->retried_empty = true;
        return retry_soon(c, now_us);
    }
    return settle(c, ORB_SCAN_DO_LIST, -1, NULL);   /* the caller renders, mirrors, says READY */
}

orb_scan_ans_t orb_scan_core_event(orb_scan_core_t *c, int ev, int state, int64_t now_us)
{
    if (ev != ORB_SCAN_EV_GOT_IP && ev != ORB_SCAN_EV_DISASSOC) return ans_none();
    if (!c->deferred || state == ORB_SCAN_ST_SCANNING) return ans_none();
    /* §2.2.2: the first of a lease, a disassociation, or the 8 s. A disassociation costs the same
     * try: the ladder's next connect is seconds away, and a refusal comes back through
     * orb_scan_core_refused() rather than as silence. */
    return start_now(c, now_us);
}

orb_scan_ans_t orb_scan_core_timer(orb_scan_core_t *c, int state, int64_t now_us)
{
    (void)state;                 /* no scan is on the air to spare: a due deadline just starts one */
    orb_scan_ans_t a = ans_none();
    if (c->retry_at_us && now_us >= c->retry_at_us)
        return start_now(c, now_us);                    /* §2.2.4 / §2.2.5's one retry */
    if (c->deferred && now_us >= c->defer_until_us)
        return start_now(c, now_us);                    /* §2.2.2's 8 s */
    if ((c->want & ORB_SCAN_SRC_CONSOLE) && c->end_at_us && now_us >= c->end_at_us)
        return ending(c, ORB_SCAN_ST_FAILED, ORB_SCAN_LINE_TIMEOUT);   /* §2.2.6 */
    a.wait_s = next_wait_s(c, now_us);    /* not due yet: re-arm the sooner deadline */
    a.doing = a.wait_s ? ORB_SCAN_DO_WAIT : ORB_SCAN_DO_NONE;
    return a;
}

orb_scan_ans_t orb_scan_core_refused(orb_scan_core_t *c, int64_t now_us)
{
    orb_scan_ans_t a = ans_none();
    c->retry_at_us = 0;
    a.state = ORB_SCAN_ST_BUSY;
    if (c->want & ORB_SCAN_SRC_CONSOLE) {
        /* The console is still owed its one line, so the wait starts over — with the BUSY said at
         * most once per ask and the 15 s still running out underneath it. */
        c->deferred = true;
        c->defer_until_us = now_us + (int64_t)ORB_SCAN_BUSY_S * US_S;
        a.wait_s = next_wait_s(c, now_us);
        if (!c->busy_printed) {
            c->busy_printed = true;
            a.doing = ORB_SCAN_DO_PRINT;
            a.line = ORB_SCAN_LINE_BUSY;
        } else {
            a.doing = ORB_SCAN_DO_WAIT;
        }
        return a;
    }
    /* A page-only wait: §2.1's silent 409 is what a phone gets today, it has its own 20 s in the
     * handler, and its Rescan is a fresh ask. Nothing is left pending here to fake a wait. */
    c->deferred = false;
    c->defer_until_us = 0;
    c->want = 0;
    return a;
}

orb_scan_ans_t orb_scan_core_driver_fail(orb_scan_core_t *c, int64_t now_us)
{
    (void)now_us;
    return ending(c, ORB_SCAN_ST_FAILED, ORB_SCAN_LINE_DRIVER);
}

bool orb_scan_core_deferred(const orb_scan_core_t *c) { return c->deferred; }

bool orb_scan_core_wants_console(const orb_scan_core_t *c)
{
    return (c->want & ORB_SCAN_SRC_CONSOLE) != 0;
}

bool orb_scan_core_pending(const orb_scan_core_t *c)
{
    return c->want != 0 || c->deferred || c->retry_at_us != 0 || c->end_at_us != 0;
}

