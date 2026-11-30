#pragma once
/**
 * orb_reach_core: every decision the wake channel makes (orb-os-net docs/specs/services-design.md
 * §5.2-§5.3, slice 2a "FW-W0"), as pure C with the clock and the randomness passed in, so
 * tools/host_reach_test.py compiles it verbatim on host gcc beside main/app/orb_json.c:
 *
 *   - the link's origin read into host, port and scheme;
 *   - the one request the wait sends (GET /api/orb/v1/wait, keep-alive, the token in one header);
 *   - an HTTP/1.1 answer read byte by byte (status line, the headers it needs, a Content-Length or
 *     chunked body, at most ORB_REACH_BODY_MAX of it kept), so the connection can be kept;
 *   - the verdict on each answer (ask again, fetch work, stop, wait, back off);
 *   - the back-off after a transport failure, and the bench's lines for the serial log.
 *
 * Nothing here holds the token beyond the request buffer the caller owns and wipes.
 */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define ORB_REACH_PATH          "/api/orb/v1/wait"
#define ORB_REACH_WORK_PATH     "/api/orb/v1/work"
#define ORB_REACH_HOLD_MS       50000u   /* the site's hold (WAIT_HOLD_MS)                       */
#define ORB_REACH_SLACK_MS      15000u   /* the read gives the site this much more (§5.2)         */
#define ORB_REACH_BODY_MAX      512      /* answer bytes kept; the rest is read and dropped       */
#define ORB_REACH_LINE_MAX      256      /* a status or header line; a longer one is cut, not bad */
#define ORB_REACH_HOST_MAX      63       /* the claim's origin grammar (o1-claim §4.1)            */
#define ORB_REACH_REASON_MAX    32
#define ORB_REACH_CODE_MAX      23       /* a 404's code word, kept: code[24] (wake2b §2.2)      */
#define ORB_REACH_CODE_DEFAULT  "not_found"   /* a 404 that names no code (a site without codes) */
#define ORB_REACH_REPLACED_S    30       /* a 409 without Retry-After                             */
#define ORB_REACH_RA_DEFAULT_S  15       /* a 429/503 without Retry-After                         */
#define ORB_REACH_RA_CAP_S      300
#define ORB_REACH_ROOM_WAIT_MS  20000u   /* internal_room() failed: count a skip, wait this long  */

/** "https://host[:port]" (or "http://" when allow_http): host, port and tls. False for
 *  anything else, a host past ORB_REACH_HOST_MAX, a path, or a port outside 1-65535. */
bool orb_reach_core_origin(const char *origin, bool allow_http, char *host, size_t hcap,
                          int *port, bool *tls);

/** The request for path (ORB_REACH_PATH or ORB_REACH_WORK_PATH): bytes written, or -1 when it does
 *  not fit or a value carries a CR, an LF or a NUL (no header can be smuggled). auth is the whole
 *  header value ("Bearer <token>"). */
int orb_reach_core_request(char *out, size_t cap, const char *host, int port, bool tls,
                          const char *path, const char *auth, const char *ua);

/* ---- the answer reader ------------------------------------------------------------------------ */

enum {
    ORB_REACH_P_MORE = 0,    /* feed more bytes                                                   */
    ORB_REACH_P_DONE,        /* one whole answer; *used says how many of the fed bytes it took     */
    ORB_REACH_P_BAD,         /* not HTTP/1.x, a broken length or chunk: close the connection       */
};

typedef struct {
    int      state;
    char     line[ORB_REACH_LINE_MAX + 1];
    size_t   line_n;
    int      status;
    int64_t  content_len;      /* -1 = none given                                                */
    bool     chunked;
    bool     close;            /* the server said Connection: close (or HTTP/1.0 without keep-alive) */
    uint32_t retry_after_s;    /* 0 = none                                                       */
    uint32_t left;             /* body or chunk bytes still to come                              */
    char     body[ORB_REACH_BODY_MAX + 1];   /* NUL-terminated                                     */
    size_t   body_n;
    uint32_t body_total;
    bool     body_over;        /* the body was longer than ORB_REACH_BODY_MAX                     */
} orb_reach_resp_t;

void orb_reach_resp_init(orb_reach_resp_t *r);
/** Feed n bytes. P_DONE when an answer is whole (*used: how many of these bytes it took); P_BAD
 *  ends the connection. A 1xx answer is skipped whole, as HTTP says. */
int  orb_reach_resp_feed(orb_reach_resp_t *r, const char *buf, size_t n, size_t *used);
/** The peer closed the connection: true when that ends the answer (a body with no length runs
 *  to the close), false when the answer was cut short. */
bool orb_reach_resp_eof(const orb_reach_resp_t *r);

/* ---- the verdict ------------------------------------------------------------------------------ */

enum {
    ORB_REACH_A_AGAIN = 0,   /* 204: ask again at once, on the same connection                     */
    ORB_REACH_A_WORK,        /* 200 {work: true}: fetch the work, then ask again                    */
    ORB_REACH_A_STOP,        /* 404 or {wait: false}: stop until a session or check-in says wait;
                              * a 404's refusal word is in code                                    */
    ORB_REACH_A_UNLINKED,    /* 401: stop; the studio task's own calls deal with the link           */
    ORB_REACH_A_LATER,       /* 409 / 429 / 503: wait *wait_ms, then ask again                      */
    ORB_REACH_A_ERROR,       /* anything else: a failure, backed off like a transport failure       */
};

typedef struct {
    int      act;
    uint32_t wait_ms;                       /* LATER                                              */
    char     reason[ORB_REACH_REASON_MAX + 1];   /* WORK: the site's reason ("" when none)         */
    int32_t  site_ms;                       /* WORK: notify to answer on the site's clock, -1 none */
    /* 404 (wake2b §2.2): the refusal's word - "switched_off", "not_covered", "paused", or any word
     * of 1-23 of a-z 0-9 - _ (a longer one is cut to 23) - read from the body's "code", else its
     * "error". ORB_REACH_CODE_DEFAULT when the body is not one whole JSON object, names neither,
     * or names a word outside that grammar: a middlebox that ate the body fails nothing. "" for
     * every other answer. */
    char     code[ORB_REACH_CODE_MAX + 1];
} orb_reach_verdict_t;

void orb_reach_core_judge(int status, const char *body, size_t n, uint32_t retry_after_s,
                         uint32_t rnd, orb_reach_verdict_t *v);

/** The site's refusal words, as the dial reads them (orb_reach_reported). */
enum {
    ORB_REACH_WHY_NONE = 0,       /* no refusal heard since the last answer that woke the orb     */
    ORB_REACH_WHY_SWITCHED_OFF,   /* the owner's switch is off, as the site last heard it          */
    ORB_REACH_WHY_NOT_COVERED,    /* the account's plan does not cover the wake channel            */
    ORB_REACH_WHY_PAUSED,         /* the site has paused the channel                               */
    ORB_REACH_WHY_NOT_FOUND,      /* a 404 with no code: a site that has no codes yet               */
    ORB_REACH_WHY_OTHER,          /* a word this firmware does not know                            */
};
/** The word's ORB_REACH_WHY_* ("" or NULL: NONE). */
int orb_reach_core_why(const char *code);
/** s (n bytes, NUL-terminated or not) as a code word into out[ORB_REACH_CODE_MAX + 1]: true when
 *  it is 1+ of a-z 0-9 - _ (cut to ORB_REACH_CODE_MAX); false (out "") otherwise. The stored
 *  word is read back through this, so a flash that holds anything else holds nothing. */
bool orb_reach_core_code(const char *s, size_t n, char out[ORB_REACH_CODE_MAX + 1]);

/** The wait a Retry-After earns: ra (0 = absent: dflt) capped at 300 s, x (1 + rnd's 0-20 %). */
uint32_t orb_reach_core_retry_ms(uint32_t ra_s, uint32_t dflt_s, uint32_t rnd);
/** After the fails-th transport failure in a row (1 = the first): 30 s, then 60 s steady,
 *  x (1 + rnd's 0-20 %). */
uint32_t orb_reach_core_backoff_ms(uint32_t fails, uint32_t rnd);

/* ---- the bench's numbers (§5.3) --------------------------------------------------------------- */

typedef struct {
    uint32_t up_s;
    bool     on;            /* the wait runs: the site said wait, the owner's switch is on, linked */
    bool     site;          /* the site's last word: wait: true                                   */
    bool     reach;         /* the owner's Reachable remotely switch                               */
    const char *state;      /* "off", "idle", "hold", "held", "work", "later", "backoff", "room"   */
    uint32_t held_by;       /* the bits of what holds the channel closed (ORB_REACH_BY_*)            */
    uint32_t int_free, int_min, int_win_min, int_largest, psram_free;
    uint32_t waits;         /* waits sent                                                          */
    uint32_t answers;       /* answers read (204s, wakes and the rest): the round trips            */
    uint32_t wakes, works;  /* wake answers; work fetches done after them                         */
    uint32_t conns;         /* connections opened (each a TLS handshake): 1 + the reconnects       */
    uint32_t skips;         /* re-opens skipped for want of internal room                         */
    uint32_t errors;        /* transport failures and broken answers                              */
    uint32_t closes;        /* the wait closed for a session, a download or an install            */
    uint32_t fps_x10;       /* frames to the panel over the last window, x10                     */
    int32_t  last_site_ms;  /* the last wake: notify to answer, the site's clock (-1 none)        */
    int32_t  last_work_ms;  /* the last wake: answer read to work answered, the orb's clock (-1)   */
} orb_reach_stats_t;

/** The minute line: "WAKE1 up=… on=… …", one line, no newline. Bytes written (cut to cap). */
int orb_reach_core_line(char *out, size_t cap, const orb_reach_stats_t *s);
/** One wake's line: "WAKE1 ev=wake reason=… site_ms=… work_ms=… work=<status>". */
int orb_reach_core_event(char *out, size_t cap, const char *reason, int32_t site_ms,
                        int32_t work_ms, int work_status);
/** A 404's stop: "WAKE1 ev=stop code=<word>" (an empty or bad word prints not_found). */
int orb_reach_core_stop_event(char *out, size_t cap, const char *code);
/** The same counters as one JSON object for /api/v1/status ("wake":{…}), no trailing comma. */
int orb_reach_core_json(char *out, size_t cap, const orb_reach_stats_t *s);
