#pragma once
/**
 * orb_link_core — every decision of Settings -> LINK TO ACCOUNT, the Wi-Fi link
 * (docs/specs/wl-wifi-link-firmware.md; the contract is orb-os-net
 * docs/specs/wl-wifi-link-design.md §2), with no IDF include and the clock always passed in,
 * so tools/host_link_test.py compiles this file verbatim and drives each hostile case without
 * a radio:
 *
 *   - the start call's body and the judgement of its answer (the user code, the device code,
 *     the page's address, the code's life and the poll's pace);
 *   - the state machine IDLE -> STARTING -> SHOWING -> ASKING -> CLAIMING -> IDLE, RAM only;
 *   - the poll's body, the judgement of each poll answer (RFC 8628's words) and the bounded
 *     pace: the interval floored and capped on the orb, slow_down and 429 adding to it, three
 *     failures in a row ending it, a hard deadline;
 *   - the approved answer: an O2 setup code for O1's claim machine, and the account to name on
 *     the glass before anything is claimed;
 *   - what the glass shows: the QR's text, the address to type, the card's body;
 *   - SM, the site move (docs/specs/sm-site-move-firmware.md): site A's authenticated answer
 *     says move:{origin}, and this machine runs the same link against site B with no press
 *     and no card — the body that reports the code to A, the judgement of that call, the
 *     move/done body, and the header the page shows.
 *
 * The glue (orb_claim.c) owns the task, the HTTPS client and the log, and holds its mutex
 * around every call that takes an orb_link_sm_t.
 */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "orb_claim_core.h"   /* O1's origin grammar, which site B's origin must pass too */

#define ORB_LINK_DEVICE_LEN    43         /* 256 bits as base64url                          */
#define ORB_LINK_USER_LEN      9          /* "XXXX-XXXX"                                    */
#define ORB_LINK_CODE_LEN      32         /* the poll's O2 setup code, O1's grammar         */
#define ORB_LINK_URI_MAX       68         /* https://<O1's 63-byte origin at most>/link     */
#define ORB_LINK_ACCOUNT_MAX   25         /* "@" + a handle of 3-24 (the site's HANDLE_RE)  */
#define ORB_LINK_NAME_MAX      32         /* the orb's own name (NET_NAME_MAX)              */
#define ORB_LINK_RESP_MAX      1024       /* the most of an answer that is read             */
#define ORB_LINK_BODY_MAX      256        /* the start body: four short keys                */
#define ORB_LINK_QR_MAX        (ORB_LINK_URI_MAX + 3 + ORB_LINK_USER_LEN)  /* "<uri>?c=<code>" */
#define ORB_LINK_LIFE_MAX_S    900        /* the orb gives up at 15 minutes, whatever        */
#define ORB_LINK_LIFE_MIN_S    60
#define ORB_LINK_LIFE_SITE_MAX 1800       /* a longer expiresIn is a broken answer          */
#define ORB_LINK_INTERVAL_DEF  5          /* RFC 8628 §3.2's default                        */
#define ORB_LINK_INTERVAL_MIN  5          /* the floor, whatever the site says              */
#define ORB_LINK_INTERVAL_MAX  60         /* the cap, slow_down included                    */
#define ORB_LINK_SLOW_STEP     5          /* RFC 8628 §3.5: slow_down adds 5 s              */
#define ORB_LINK_FAILS_MAX     3          /* transport failures / 5xx in a row end it       */
#define ORB_LINK_BUSY_CAP_S    60         /* a 429's Retry-After is waited at most this     */
#define ORB_LINK_START_RA_CAP  30         /* the start's one 429 retry waits at most this   */
#define ORB_LINK_ASK_MS        60000      /* the card's minute (K1's ORB_CONFIRM_WAIT_MS)   */

enum {
    ORB_LINK_IDLE = 0,
    ORB_LINK_STARTING,          /* a hand pressed; the start call is going               */
    ORB_LINK_SHOWING,           /* the code is on the glass; polling                     */
    ORB_LINK_ASKING,            /* confirmed on the site; the card names the account     */
    ORB_LINK_CLAIMING,          /* a press on the card: O1's claim machine has the code  */
};

/* One attempt's transport outcome (orb_claim_core's ORB_CLAIM_T_* numbering). */
enum {
    ORB_LINK_T_STATUS = 0,      /* a status line arrived                                 */
    ORB_LINK_T_CONNECT,         /* the connection failed before a byte was sent          */
    ORB_LINK_T_TLS,             /* the TLS handshake or the certificate failed           */
    ORB_LINK_T_LOST,            /* the request went out and no status came back         */
    ORB_LINK_T_NOMEM,           /* the orb could not make the call (memory)              */
};

typedef struct {
    int      state;
    char     device[ORB_LINK_DEVICE_LEN + 1];   /* never shown, never logged */
    char     user[ORB_LINK_USER_LEN + 1];
    char     uri[ORB_LINK_URI_MAX + 1];
    char     code[ORB_LINK_CODE_LEN + 1];       /* the approved poll's setup code */
    char     account[ORB_LINK_ACCOUNT_MAX + 1]; /* "" for an account with no handle */
    int64_t  start_us;          /* the press                                            */
    int64_t  until_us;          /* the code dies: min(expiresIn, 15 min) after the start */
    int64_t  next_us;           /* the next poll is due                                 */
    int64_t  ask_us;            /* the card went up                                     */
    uint32_t interval_s;
    int      fails;             /* transport failures / 5xx in a row                     */
    bool     start_retried;     /* the start's one retry (a connect or a 429) is spent   */
    bool     report_retried;    /* SM: the move/code call's one retry is spent           */
    bool     move;              /* SM: a site move, not a press; site B's link, no card  */
    char     move_origin[ORB_CLAIM_ORIGIN_MAX + 1];   /* site B, grammar-checked at begin */
} orb_link_sm_t;

void orb_link_core_init(orb_link_sm_t *sm);

/** A physical press with nothing running: IDLE -> STARTING. False when a link runs. */
bool orb_link_core_begin(orb_link_sm_t *sm, int64_t now_us);

/** Stopped (a second press, an injected press, the page left): back to IDLE, wiped. True
 *  when something was running. */
bool orb_link_core_cancel(orb_link_sm_t *sm);

/** The link ended, however: IDLE, every code wiped. */
void orb_link_core_finish(orb_link_sm_t *sm);

/* ---- the start (STARTING) ---------------------------------------------------------- */

/** {hardwareId, board, firmware, name}; its length, or -1 when it does not fit cap. A name
 *  longer than ORB_LINK_NAME_MAX, or with a control byte, is sent as "". */
int orb_link_core_start_body(char *out, size_t cap, const uint8_t mac[6], const char *firmware,
                             const char *name);

/** One start attempt, judged. NULL with *retry_ms 0: SHOWING (the codes kept, the first poll
 *  due one interval on). NULL with *retry_ms > 0: try again after that long (once). Else the
 *  word the link ends with: "busy", "refused", "server", "no-internet", "tls", "orb-error". */
const char *orb_link_core_started(orb_link_sm_t *sm, int transport, int status, const char *body,
                                  size_t len, bool over, uint32_t retry_after_s, bool allow_http,
                                  int64_t now_us, uint32_t *retry_ms);

/* ---- the poll (SHOWING) ------------------------------------------------------------ */

/** SHOWING and the next poll is due. */
bool orb_link_core_due(const orb_link_sm_t *sm, int64_t now_us);

/** SHOWING past its deadline: true, and the glue ends the link "expired". */
bool orb_link_core_expired(const orb_link_sm_t *sm, int64_t now_us);

/** {deviceCode, hardwareId}; its length, or -1. */
int orb_link_core_poll_body(const orb_link_sm_t *sm, char *out, size_t cap, const uint8_t mac[6]);

enum { ORB_LINK_GO_WAIT = 0, ORB_LINK_GO_ASK, ORB_LINK_GO_END, ORB_LINK_GO_MOVE };

/** One poll, judged. WAIT: next_us set. ASK: approved, sm->code and sm->account filled,
 *  state ASKING. MOVE (a move, SM): approved, sm->code and sm->account filled, state
 *  CLAIMING — a move is confirmed on the site, so no card goes up (docs/specs/
 *  sm-site-move-firmware.md §3). END: *word says why ("declined", "expired", "server",
 *  "no-internet", "tls", "refused", "orb-error"). */
int orb_link_core_polled(orb_link_sm_t *sm, int transport, int status, const char *body,
                         size_t len, bool over, uint32_t retry_after_s, int64_t now_us,
                         const char **word);

/* ---- the card (ASKING) ------------------------------------------------------------- */

/** The card answered. yes (a physical press): ASKING -> CLAIMING, true; the glue hands
 *  sm->code to O1's claim machine. Anything else: false, the code wiped, and the glue ends
 *  the link "not-confirmed". */
bool orb_link_core_answered(orb_link_sm_t *sm, bool yes);

/* ---- SM: the site move (docs/specs/sm-site-move-firmware.md) ---------------------------- */

/** Site A's answer said move: IDLE -> STARTING, sm->move and sm->move_origin set, the link
 *  runs against site B with no hand and no card. False unless IDLE, and false unless
 *  `origin` passes O1's grammar over https (never http, even in a dev build) — the same
 *  origin the glue already links to is refused by the glue, not here. */
bool orb_link_core_move_begin(orb_link_sm_t *sm, const char *origin, int64_t now_us);

/** The move/code body: {"userCode":…,"expiresIn":<seconds left>}; its length, or -1 (not a
 *  move, no code up, expired, or it does not fit cap). */
int orb_link_core_move_code_body(const orb_link_sm_t *sm, char *out, size_t cap, int64_t now_us);

/** One move/code call to site A, judged (its answer's body says nothing the orb reads).
 *  NULL with *retry_ms 0: reported, the poll may go on. NULL with *retry_ms > 0: try again
 *  after that long (the one budget: a connect failure, a 429's Retry-After capped to the
 *  start's bound, or a 503). Else the word the move ends with, as the start's judgement words
 *  it: "busy", "refused", "server", "no-internet", "tls", "orb-error". */
const char *orb_link_core_move_reported(orb_link_sm_t *sm, int transport, int status,
                                        uint32_t retry_after_s, uint32_t *retry_ms);

/** The move/done body: {"origin":"<site B>"} when the move went, {"failed":"<word>"} when
 *  it did not, `failed` outranking a moveTo captured at the last moment. 0 and out[0] == NUL
 *  when there is nothing to say (not a move, a word off the claim's grammar, or no origin);
 *  -1 when the body does not fit cap. BF §16: `to` is site B as the move's own road copied it
 *  when it began (NULL or "": not a move), never the state machine's, which an ending wipes. */
int orb_link_core_move_done_body(const char *to, char *out, size_t cap, const char *failed);

/* ---- BF §16: a failed move's report to site A, owed until A heard it -------------------------
 * (docs/specs/bf-v191-bench-fixes-firmware.md §16). RAM only; the glue's mutex guards it. */
#define ORB_LINK_REPORT_TRIES 3

typedef struct {
    bool    pending;
    uint8_t tries;                                  /* posts made, the first included */
    char    from[ORB_CLAIM_ORIGIN_MAX + 1];          /* site A: the record's, where it goes */
    char    to[ORB_CLAIM_ORIGIN_MAX + 1];            /* site B */
    char    word[32];                               /* why the move did not link at B */
} orb_link_report_t;

/** A failed move's report is owed: false (nothing owed) for an origin off O1's grammar or a
 *  word move/done would refuse. Replaces any report still owed. */
bool orb_link_core_report_begin(orb_link_report_t *r, const char *from, const char *to, const char *word);

/** Its body ({"failed":"<word>"}), or 0 when nothing is owed. */
int orb_link_core_report_body(const orb_link_report_t *r, char *out, size_t cap);

/** One post was made and this came back: a 2xx is heard (nothing owed any more); anything else
 *  is tried again at the next poll or check-in, ORB_LINK_REPORT_TRIES posts in all. */
void orb_link_core_report_sent(orb_link_report_t *r, int transport, int status);

/** A move's page header: `fmt` (the words file's, one %s) filled with site B's host, while
 *  STARTING or SHOWING. True when it wrote; false and out[0] == NUL otherwise. */
bool orb_link_core_move_header(const orb_link_sm_t *sm, const char *fmt, char *out, size_t cap);

/* ---- what the glass shows ---------------------------------------------------------- */

/** "<verificationUri>?c=<userCode>" while SHOWING; "" otherwise. */
void orb_link_core_qr_text(const orb_link_sm_t *sm, char *out, size_t cap);

/** The address to type, without its scheme ("theorb.studio/link"); "" when not SHOWING. */
void orb_link_core_typed(const orb_link_sm_t *sm, char *out, size_t cap);

/** printf-style card body: `fmt` holds two %s, the account then the host (an account with no
 *  handle reads as `nohandle`). Its length, or -1 when it does not fit cap. */
int orb_link_core_card(char *out, size_t cap, const char *fmt, const char *account,
                       const char *nohandle, const char *origin);

/** "ee:ff": the base MAC's last two bytes, which the site's confirm page names too. */
void orb_link_core_tail(const uint8_t mac[6], char *out, size_t cap);

/* ---- grammar ----------------------------------------------------------------------- */

/** XXXX-XXXX of RFC 8628 §6.1's 20 consonants (BCDFGHJKLMNPQRSTVWXZ). */
bool orb_link_user_ok(const char *s);
/** 43 of [A-Za-z0-9_-]. */
bool orb_link_device_ok(const char *s);
/** https://<host>[:port]/link, the origin part O1's grammar (orb_claim_origin_ok). */
bool orb_link_uri_ok(const char *s, bool allow_http);
/** "@" + [a-z][a-z0-9_-]{2,23}. */
bool orb_link_account_ok(const char *s);
