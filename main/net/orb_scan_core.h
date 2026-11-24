#pragma once
/**
 * orb_scan_core — every decision the Wi-Fi scan makes (docs/specs/bf-v191-bench-fixes-firmware.md
 * §2), with no IDF include and the clock always passed in, so tools/host_scan_test.py compiles
 * this file verbatim and drives the bench's BF1 case without a radio.
 *
 * The finding: the first serial SCAN after an update reboot lands while the orb is still joining
 * its stored network. The driver refused the scan, the state went SCAN_BUSY with no console line
 * at all, and every later SCAN was ignored — the page read the silence as "no networks". The rule
 * the fix is: **a serial SCAN always settles with a line**, and a scan the radio could not run is
 * deferred rather than dropped.
 *
 * The core owns the decisions; orb_net.c keeps the driver calls, the record table and the log:
 *   - a request while the station is joining is DEFERRED (§2.2.2): PROVSCAN-BUSY once, and the
 *     start on the first of a lease, a disassociation, or 8 s;
 *   - a request re-arms from BUSY, FAILED and READY, and is a no-op mid-scan (§2.2.3), so eager
 *     re-pushes cannot stack scans;
 *   - a failed SCAN_DONE status within the first 20 s of a boot is retried once, 2 s later; the
 *     second failure says `PROVSCAN-FAIL aborted` (§2.2.4);
 *   - zero records in the first 20 s are retried once before being printed (§2.2.5), so a room
 *     with networks is never told it has none;
 *   - a console request always ends in one line within 15 s: END, or PROVSCAN-FAIL with `driver`
 *     (a scan_start or render failure) or `timeout` (§2.2.6);
 *   - a late SCAN_DONE frees the driver's list and prints nothing (§2.3 A1.6).
 *
 * It is one struct the radio task owns: orb_net.c holds it and calls from that task alone, and
 * the httpd task only reads orb_scan_core_deferred(), the same single-word rule s_scan_state
 * lives by. The glue applies each answer's fields and decides no transition of its own.
 */
#include <stdbool.h>
#include <stdint.h>

/* The scan's states: orb_net.c's SCAN_IDLE/SCANNING/READY/FAILED/BUSY, same values and same
 * order. The glue maps with scan_gl_state()/scan_core_state(), and host_scan_test.py lints that
 * every name maps to its number, so the two enums cannot drift apart quietly. */
enum { ORB_SCAN_ST_IDLE = 0, ORB_SCAN_ST_SCANNING, ORB_SCAN_ST_READY,
       ORB_SCAN_ST_FAILED, ORB_SCAN_ST_BUSY };

/* Who is owed an answer. CONSOLE is the serial door's SCAN line and the provisioning boot's own
 * scan — both read the list off the log's PROVSCAN lines, and only a CONSOLE request is owed the
 * PROVSCAN-FAIL ending of §2.2.6. PAGE is the phone's /api/v1/wifi/scan, which reads JSON. */
enum { ORB_SCAN_SRC_CONSOLE = 1, ORB_SCAN_SRC_PAGE = 2 };

/* A Wi-Fi event that can end a wait: the lease landed, or the join was refused. */
enum { ORB_SCAN_EV_GOT_IP = 1, ORB_SCAN_EV_DISASSOC = 2 };

/* What the caller must do now. NONE: nothing at all. START: call into the driver. WAIT: keep the
 * answer pending and arm the one-shot for wait_s. LIST: drain, render and mirror the list (the
 * caller settles the state — READY, or FAILED through orb_scan_core_driver_fail). FREE: drain and
 * free the driver's list and print nothing. PRINT: say `line` (§2.2.6's ending, or BUSY). */
enum { ORB_SCAN_DO_NONE = 0, ORB_SCAN_DO_START, ORB_SCAN_DO_WAIT, ORB_SCAN_DO_LIST,
       ORB_SCAN_DO_FREE, ORB_SCAN_DO_PRINT };

#define ORB_SCAN_BUSY_S     8       /* §2.2.2: a deferred scan starts at 8 s at the latest  */
#define ORB_SCAN_SETTLE_S  15       /* §2.2.6: a console request ends in one line within 15 s */
#define ORB_SCAN_RETRY_S    2       /* §2.2.4/§2.2.5: the one retry, this long after        */
#define ORB_SCAN_EARLY_S   20       /* "the first 20 s of a boot": retry once inside it     */

/* The lines of §1.1's table, verbatim. The count of a settled scan rides the PROVSCAN-END the
 * caller already prints, so it is not here. */
#define ORB_SCAN_LINE_BUSY      "PROVSCAN-BUSY"
#define ORB_SCAN_LINE_TIMEOUT   "PROVSCAN-FAIL timeout"
#define ORB_SCAN_LINE_ABORTED   "PROVSCAN-FAIL aborted"
#define ORB_SCAN_LINE_DRIVER    "PROVSCAN-FAIL driver"

typedef struct {
    int      want;             /* ORB_SCAN_SRC_* bits: who is still owed an answer    */
    int64_t  end_at_us;        /* the console's last line, or 0 once it has been said */
    int64_t  defer_until_us;   /* the 8 s of a deferred start, or 0                   */
    int64_t  retry_at_us;      /* the 2 s of a retry, or 0                            */
    bool     deferred;         /* a start waits for the join to settle                */
    bool     busy_printed;     /* PROVSCAN-BUSY was already said for this wait        */
    bool     retried_status;   /* §2.2.4's one retry is spent                         */
    bool     retried_empty;    /* §2.2.5's one retry is spent                         */
} orb_scan_core_t;

/** The answer: what to do, the state to settle to, how long to arm the one-shot for, and the line
 *  to say. state is -1 when the caller leaves it alone (a WAIT) or settles it itself (a LIST).
 *  wait_s is 0 when nothing is pending any more — the caller's cue to stop its timer. One
 *  deadline is armed at a time, the soonest, and the core re-decides when it fires, so a 2 s
 *  retry never eats the 15 s that owes the ending. */
typedef struct {
    int         doing;      /* ORB_SCAN_DO_*                            */
    int         state;      /* ORB_SCAN_ST_*, or -1 for leave it alone  */
    uint32_t    wait_s;     /* arm the one-shot for this many seconds   */
    const char *line;       /* what to print, or NULL for nothing       */
} orb_scan_ans_t;

void orb_scan_core_init(orb_scan_core_t *c);

/** A scan was asked for: src is CONSOLE (a serial SCAN line, or the provisioning boot's own scan)
 *  or PAGE (the phone's door, with or without ?fresh). `state` is the scan's state BEFORE this
 *  request — IDLE for the page door, which has just armed one; `joining` is whether the station is
 *  mid-join; `uptime_us` is the boot's age, which decides whether a failure or an empty list is
 *  believed yet (§2.2.4, §2.2.5). */
orb_scan_ans_t orb_scan_core_request(orb_scan_core_t *c, int src, int state, bool joining,
                                     int64_t now_us, int64_t uptime_us);

/** WIFI_EVENT_SCAN_DONE, posted with its status (0 is the driver's own ok) and the number of
 *  records the caller drained. */
orb_scan_ans_t orb_scan_core_done(orb_scan_core_t *c, int state, int status, int records,
                                  int64_t now_us, int64_t uptime_us);

/** A lease (ORB_SCAN_EV_GOT_IP) or a refusal (ORB_SCAN_EV_DISASSOC): the first of these, or the
 *  8 s, releases a deferred start (§2.2.2). */
orb_scan_ans_t orb_scan_core_event(orb_scan_core_t *c, int ev, int state, int64_t now_us);

/** The glue's one-shot fired: whichever deadline is due, in the core's own order. */
orb_scan_ans_t orb_scan_core_timer(orb_scan_core_t *c, int state, int64_t now_us);

/** esp_wifi_scan_start() said ESP_ERR_WIFI_STATE: a connect is in flight after all. The console's
 *  wait goes on and its PROVSCAN-BUSY is said once; a page-only wait stops pretending — §2.1's
 *  409 with no line is honest for a phone, which can tap Rescan. */
orb_scan_ans_t orb_scan_core_refused(orb_scan_core_t *c, int64_t now_us);

/** Any other scan_start error, or a list that could not be rendered: the console's ending is
 *  `PROVSCAN-FAIL driver` (§2.2.6), and a broken driver is not retried. */
orb_scan_ans_t orb_scan_core_driver_fail(orb_scan_core_t *c, int64_t now_us);

/** True while a start waits for the join to settle: the phone's door answers "scanning" rather
 *  than the 409 of §2.1, which is what §2.2.7 asks for. */
bool orb_scan_core_deferred(const orb_scan_core_t *c);

/** True while the console (a serial SCAN line, or the provisioning boot's scan) is still owed its
 *  one line: the glue's own one-shot mirror flag stays set exactly as long as this says yes. */
bool orb_scan_core_wants_console(const orb_scan_core_t *c);

/** True while someone is owed an answer. */
bool orb_scan_core_pending(const orb_scan_core_t *c);
