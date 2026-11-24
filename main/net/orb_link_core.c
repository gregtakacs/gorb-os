/* Every decision of the Wi-Fi link — contract in orb_link_core.h, design in
 * docs/specs/wl-wifi-link-firmware.md. Pure C: no IDF include, the clock passed in. */
#include "orb_link_core.h"

#include <stdio.h>
#include <string.h>

#include "orb_claim_core.h"   /* O1's origin grammar: the page's address must pass it too */
#include "orb_json.h"

#define US 1000000LL

static void wipe(volatile void *p, size_t n)
{
    volatile unsigned char *b = p;
    while (n--) *b++ = 0;
}

void orb_link_core_init(orb_link_sm_t *sm)
{
    wipe(sm, sizeof *sm);
    sm->state = ORB_LINK_IDLE;
}

void orb_link_core_finish(orb_link_sm_t *sm) { orb_link_core_init(sm); }

bool orb_link_core_begin(orb_link_sm_t *sm, int64_t now_us)
{
    if (sm->state != ORB_LINK_IDLE) return false;
    orb_link_core_init(sm);
    sm->state = ORB_LINK_STARTING;
    sm->start_us = now_us;
    return true;
}

bool orb_link_core_cancel(orb_link_sm_t *sm)
{
    /* CLAIMING belongs to O1's claim machine now: its call runs to its own end. */
    const bool running = sm->state != ORB_LINK_IDLE && sm->state != ORB_LINK_CLAIMING;
    if (running) orb_link_core_init(sm);
    return running;
}

/* ---- grammar ------------------------------------------------------------------------- */

static bool consonant(char c) { return c && strchr("BCDFGHJKLMNPQRSTVWXZ", c) != NULL; }

bool orb_link_user_ok(const char *s)
{
    if (!s || strlen(s) != ORB_LINK_USER_LEN) return false;
    for (int i = 0; i < ORB_LINK_USER_LEN; i++) {
        if (i == 4) { if (s[i] != '-') return false; }
        else if (!consonant(s[i])) return false;
    }
    return true;
}

static bool b64url(char c)
{
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' || c == '_';
}

bool orb_link_device_ok(const char *s)
{
    if (!s || strlen(s) != ORB_LINK_DEVICE_LEN) return false;
    for (int i = 0; i < ORB_LINK_DEVICE_LEN; i++)
        if (!b64url(s[i])) return false;
    return true;
}

bool orb_link_uri_ok(const char *s, bool allow_http)
{
    static const char path[] = "/link";
    if (!s) return false;
    const size_t n = strlen(s), p = sizeof path - 1;
    if (n > ORB_LINK_URI_MAX || n <= p || strcmp(s + n - p, path) != 0) return false;
    char origin[ORB_CLAIM_ORIGIN_MAX + 2];
    if (n - p > ORB_CLAIM_ORIGIN_MAX) return false;
    memcpy(origin, s, n - p);
    origin[n - p] = '\0';
    return orb_claim_origin_ok(origin, allow_http);
}

static bool code_ok(const char *s)
{
    if (!s || strlen(s) != ORB_LINK_CODE_LEN) return false;
    for (int i = 0; i < ORB_LINK_CODE_LEN; i++)
        if (!((s[i] >= '0' && s[i] <= '9') || (s[i] >= 'a' && s[i] <= 'f'))) return false;
    return true;
}

bool orb_link_account_ok(const char *s)
{
    if (!s || s[0] != '@') return false;
    const size_t n = strlen(s + 1);
    if (n < 3 || n > ORB_LINK_ACCOUNT_MAX - 1) return false;
    if (!(s[1] >= 'a' && s[1] <= 'z')) return false;
    for (size_t i = 2; i <= n; i++) {
        const char c = s[i];
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '-')) return false;
    }
    return true;
}

/* ---- bodies -------------------------------------------------------------------------- */

static bool name_sendable(const char *name)
{
    if (!name) return false;
    const size_t n = strlen(name);
    if (n > ORB_LINK_NAME_MAX) return false;
    for (size_t i = 0; i < n; i++)
        if ((unsigned char)name[i] < 0x20 || (unsigned char)name[i] > 0x7e) return false;
    return true;
}

/* A JSON string of printable ASCII: only `"` and `\` need escaping. */
static int put_str(char *out, size_t cap, size_t at, const char *s)
{
    if (at >= cap) return -1;
    out[at++] = '"';
    for (; *s; s++) {
        if (*s == '"' || *s == '\\') { if (at + 1 >= cap) return -1; out[at++] = '\\'; }
        if (at >= cap) return -1;
        out[at++] = *s;
    }
    if (at >= cap) return -1;
    out[at++] = '"';
    return (int)at;
}

static int put_raw(char *out, size_t cap, size_t at, const char *s)
{
    const size_t n = strlen(s);
    if (at + n >= cap) return -1;
    memcpy(out + at, s, n);
    return (int)(at + n);
}

static void mac_text(const uint8_t mac[6], char out[18])
{
    snprintf(out, 18, "%02x:%02x:%02x:%02x:%02x:%02x", mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
}

int orb_link_core_start_body(char *out, size_t cap, const uint8_t mac[6], const char *firmware,
                             const char *name)
{
    if (!out || !cap || !mac || !firmware) return -1;
    char m[18];
    mac_text(mac, m);
    int at = 0;
    if ((at = put_raw(out, cap, at, "{\"hardwareId\":")) < 0) return -1;
    if ((at = put_str(out, cap, at, m)) < 0) return -1;
    if ((at = put_raw(out, cap, at, ",\"board\":\"esp32s3\",\"firmware\":")) < 0) return -1;
    if (!name_sendable(firmware) || (at = put_str(out, cap, at, firmware)) < 0) return -1;
    if ((at = put_raw(out, cap, at, ",\"name\":")) < 0) return -1;
    if ((at = put_str(out, cap, at, name_sendable(name) ? name : "")) < 0) return -1;
    if ((at = put_raw(out, cap, at, "}")) < 0) return -1;
    out[at] = '\0';
    return at;
}

int orb_link_core_poll_body(const orb_link_sm_t *sm, char *out, size_t cap, const uint8_t mac[6])
{
    if (!sm || !out || !cap || !mac || !orb_link_device_ok(sm->device)) return -1;
    char m[18];
    mac_text(mac, m);
    int at = 0;
    if ((at = put_raw(out, cap, at, "{\"deviceCode\":")) < 0) return -1;
    if ((at = put_str(out, cap, at, sm->device)) < 0) return -1;
    if ((at = put_raw(out, cap, at, ",\"hardwareId\":")) < 0) return -1;
    if ((at = put_str(out, cap, at, m)) < 0) return -1;
    if ((at = put_raw(out, cap, at, "}")) < 0) return -1;
    out[at] = '\0';
    return at;
}

/* ---- reading answers ----------------------------------------------------------------- */

static bool has_nul_escape(const char *b, size_t n)
{
    for (size_t i = 0; i + 6 <= n; i++)
        if (b[i] == '\\' && b[i + 1] == 'u' && b[i + 2] == '0' && b[i + 3] == '0' &&
            b[i + 4] == '0' && b[i + 5] == '0')
            return true;
    return false;
}

static bool tail_clean(const orb_json_t *j)
{
    for (const char *p = j->p; p < j->end; p++)
        if (*p != ' ' && *p != '\t' && *p != '\n' && *p != '\r') return false;
    return true;
}

static bool readable(const char *body, size_t len, bool over)
{
    return !over && body && len > 0 && len <= ORB_LINK_RESP_MAX && !has_nul_escape(body, len);
}

/* An integer in [lo, hi], or false. */
static bool int_in(const orb_json_tok_t *t, int32_t r, long lo, long hi, long *out)
{
    if (r != ORB_JSON_NUM || !(t->num >= (double)lo && t->num <= (double)hi)) return false;
    const long v = (long)t->num;                  /* in range: the cast is defined */
    if ((double)v != t->num) return false;
    *out = v;
    return true;
}

/* The start's 200: one object, each known key at most once, unknown keys skipped whole. */
static bool parse_start(const char *body, size_t len, bool allow_http, orb_link_sm_t *sm,
                        long *life, long *interval)
{
    orb_json_t j;
    orb_json_tok_t t;
    orb_json_begin(&j, body, len);
    if (orb_json_next(&j, &t) != ORB_JSON_OBJ || t.depth != 0) return false;
    bool got_dev = false, got_user = false, got_uri = false, got_life = false, got_int = false;
    *interval = ORB_LINK_INTERVAL_DEF;
    for (;;) {
        const int32_t r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_OBJ_END && t.depth == 0) break;
        const char *k = t.key_trunc ? "" : t.key;
        if (!strcmp(k, "deviceCode")) {
            if (got_dev || r != ORB_JSON_STR || t.str_trunc || !orb_link_device_ok(t.str)) return false;
            memcpy(sm->device, t.str, ORB_LINK_DEVICE_LEN + 1);
            got_dev = true;
        } else if (!strcmp(k, "userCode")) {
            if (got_user || r != ORB_JSON_STR || t.str_trunc || !orb_link_user_ok(t.str)) return false;
            memcpy(sm->user, t.str, ORB_LINK_USER_LEN + 1);
            got_user = true;
        } else if (!strcmp(k, "verificationUri")) {
            if (got_uri || r != ORB_JSON_STR || t.str_trunc || !orb_link_uri_ok(t.str, allow_http)) return false;
            memcpy(sm->uri, t.str, strlen(t.str) + 1);          /* uri_ok: at most 68 */
            got_uri = true;
        } else if (!strcmp(k, "expiresIn")) {
            if (got_life || !int_in(&t, r, ORB_LINK_LIFE_MIN_S, ORB_LINK_LIFE_SITE_MAX, life)) return false;
            got_life = true;
        } else if (!strcmp(k, "interval")) {
            if (got_int || !int_in(&t, r, 1, ORB_LINK_INTERVAL_MAX, interval)) return false;
            got_int = true;
        } else if ((r == ORB_JSON_OBJ || r == ORB_JSON_ARR) && orb_json_skip(&j) == ORB_JSON_ERROR) {
            return false;
        }
    }
    return got_dev && got_user && got_uri && got_life && tail_clean(&j);
}

/* An approved poll's 200: `code` once and O1's grammar, `account` at most once (a handle or
 * null), unknown keys skipped. */
static bool parse_approved(const char *body, size_t len, orb_link_sm_t *sm)
{
    orb_json_t j;
    orb_json_tok_t t;
    orb_json_begin(&j, body, len);
    if (orb_json_next(&j, &t) != ORB_JSON_OBJ || t.depth != 0) return false;
    bool got_code = false, got_acct = false;
    for (;;) {
        const int32_t r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_OBJ_END && t.depth == 0) break;
        const char *k = t.key_trunc ? "" : t.key;
        if (!strcmp(k, "code")) {
            if (got_code || r != ORB_JSON_STR || t.str_trunc || !code_ok(t.str)) return false;
            memcpy(sm->code, t.str, ORB_LINK_CODE_LEN + 1);
            got_code = true;
        } else if (!strcmp(k, "account")) {
            if (got_acct) return false;
            got_acct = true;
            if (r == ORB_JSON_NULL) { sm->account[0] = '\0'; continue; }
            if (r != ORB_JSON_STR || t.str_trunc || !orb_link_account_ok(t.str)) return false;
            memcpy(sm->account, t.str, strlen(t.str) + 1);      /* account_ok: at most 25 */
        } else if ((r == ORB_JSON_OBJ || r == ORB_JSON_ARR) && orb_json_skip(&j) == ORB_JSON_ERROR) {
            return false;
        }
    }
    return got_code && tail_clean(&j);
}

/* A refusal's top-level `error` word, or "". */
static void error_word(const char *body, size_t len, bool over, char *out, size_t cap)
{
    out[0] = '\0';
    if (!readable(body, len, over)) return;
    orb_json_t j;
    orb_json_tok_t t;
    orb_json_begin(&j, body, len);
    if (orb_json_next(&j, &t) != ORB_JSON_OBJ) return;
    for (;;) {
        const int32_t r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END || (r == ORB_JSON_OBJ_END && t.depth == 0)) return;
        if (!t.key_trunc && !strcmp(t.key, "error") && r == ORB_JSON_STR && !t.str_trunc) {
            const size_t n = strlen(t.str);
            if (n < cap) memcpy(out, t.str, n + 1);
            return;
        }
        if ((r == ORB_JSON_OBJ || r == ORB_JSON_ARR) && orb_json_skip(&j) == ORB_JSON_ERROR) return;
    }
}

static uint32_t clamp_interval(long s)
{
    if (s < ORB_LINK_INTERVAL_MIN) return ORB_LINK_INTERVAL_MIN;
    if (s > ORB_LINK_INTERVAL_MAX) return ORB_LINK_INTERVAL_MAX;
    return (uint32_t)s;
}

/* ---- the start ----------------------------------------------------------------------- */

static const char *judge_start(orb_link_sm_t *sm, int transport, int status, const char *body,
                               size_t len, bool over, uint32_t retry_after_s, bool allow_http,
                               int64_t now_us, uint32_t *retry_ms)
{
    *retry_ms = 0;
    switch (transport) {
    case ORB_LINK_T_STATUS: break;
    case ORB_LINK_T_CONNECT:
        if (!sm->start_retried) { sm->start_retried = true; *retry_ms = 3000; return NULL; }
        return "no-internet";
    case ORB_LINK_T_TLS:   return "tls";
    case ORB_LINK_T_NOMEM: return "orb-error";
    default:               return "site-silent";     /* BF §14, LOST: the request went, no answer
                                                      * came; a start is never re-sent blind */
    }
    if (status == 200) {
        long life = 0, interval = 0;
        if (!readable(body, len, over) || !parse_start(body, len, allow_http, sm, &life, &interval))
            return "server";                       /* the caller wipes what the parse kept */
        if (life > ORB_LINK_LIFE_MAX_S) life = ORB_LINK_LIFE_MAX_S;
        sm->interval_s = clamp_interval(interval);
        sm->until_us = sm->start_us + (int64_t)life * US;
        sm->next_us = now_us + (int64_t)sm->interval_s * US;
        sm->fails = 0;
        sm->state = ORB_LINK_SHOWING;
        return NULL;
    }
    if (status == 429) {
        if (!sm->start_retried) {
            uint32_t s = retry_after_s ? retry_after_s : ORB_LINK_INTERVAL_DEF;
            if (s > ORB_LINK_START_RA_CAP) s = ORB_LINK_START_RA_CAP;
            sm->start_retried = true;
            *retry_ms = s * 1000u;
            return NULL;
        }
        return "busy";
    }
    if (status == 503) return "busy";
    if (status == 400 || status == 413 || status == 415) return "refused";
    if (status >= 300 && status < 400) return "redirect";   /* BF §16: never followed (a login proxy) */
    return "server";                                     /* 5xx, 404, anything */
}

const char *orb_link_core_started(orb_link_sm_t *sm, int transport, int status, const char *body,
                                  size_t len, bool over, uint32_t retry_after_s, bool allow_http,
                                  int64_t now_us, uint32_t *retry_ms)
{
    *retry_ms = 0;
    if (sm->state != ORB_LINK_STARTING) return "orb-error";   /* stopped: not acted on */
    const char *w = judge_start(sm, transport, status, body, len, over, retry_after_s, allow_http,
                                now_us, retry_ms);
    if (w) orb_link_core_init(sm);                 /* an ending, however: IDLE, every code wiped */
    return w;
}

/* ---- the poll ------------------------------------------------------------------------ */

bool orb_link_core_due(const orb_link_sm_t *sm, int64_t now_us)
{
    return sm->state == ORB_LINK_SHOWING && now_us >= sm->next_us && now_us < sm->until_us;
}

bool orb_link_core_expired(const orb_link_sm_t *sm, int64_t now_us)
{
    return sm->state == ORB_LINK_SHOWING && now_us >= sm->until_us;
}

/* A failure that may pass (a dropped connection, a 5xx): wait twice the interval, and the
 * third in a row ends the link. */
static int failed(orb_link_sm_t *sm, int64_t now_us, const char *why, const char **word)
{
    if (++sm->fails >= ORB_LINK_FAILS_MAX) { *word = why; return ORB_LINK_GO_END; }
    uint32_t wait = sm->interval_s * 2u;
    if (wait > ORB_LINK_INTERVAL_MAX) wait = ORB_LINK_INTERVAL_MAX;
    sm->next_us = now_us + (int64_t)wait * US;
    return ORB_LINK_GO_WAIT;
}

static void slower(orb_link_sm_t *sm)
{
    sm->interval_s = clamp_interval((long)sm->interval_s + ORB_LINK_SLOW_STEP);
}

static int judge_poll(orb_link_sm_t *sm, int transport, int status, const char *body, size_t len,
                      bool over, uint32_t retry_after_s, int64_t now_us, const char **word)
{
    if (now_us >= sm->until_us) { *word = "expired"; return ORB_LINK_GO_END; }
    switch (transport) {
    case ORB_LINK_T_STATUS: break;
    case ORB_LINK_T_TLS:   *word = "tls"; return ORB_LINK_GO_END;   /* a certificate won't heal */
    case ORB_LINK_T_NOMEM: return failed(sm, now_us, "orb-error", word);
    case ORB_LINK_T_CONNECT: return failed(sm, now_us, "no-internet", word);  /* no lease, DNS, route */
    default:               return failed(sm, now_us, "site-silent", word);    /* BF §14: no answer */
    }
    if (status == 200) {
        if (!readable(body, len, over) || !parse_approved(body, len, sm)) {
            *word = "server";                      /* the caller wipes what the parse kept */
            return ORB_LINK_GO_END;
        }
        if (sm->move) {
            /* SM R2: the owner confirmed by moving the orb on site A; a card here would
             * offer a second refusal the move's own answer already gave. */
            sm->state = ORB_LINK_CLAIMING;
            return ORB_LINK_GO_MOVE;
        }
        sm->state = ORB_LINK_ASKING;
        sm->ask_us = now_us;
        return ORB_LINK_GO_ASK;
    }
    if (status == 400) {
        char w[32];
        error_word(body, len, over, w, sizeof w);
        if (!strcmp(w, "authorization_pending")) {
            sm->fails = 0;
            sm->next_us = now_us + (int64_t)sm->interval_s * US;
            return ORB_LINK_GO_WAIT;
        }
        if (!strcmp(w, "slow_down")) {
            sm->fails = 0;
            slower(sm);
            sm->next_us = now_us + (int64_t)sm->interval_s * US;
            return ORB_LINK_GO_WAIT;
        }
        if (!strcmp(w, "access_denied")) { *word = "declined"; return ORB_LINK_GO_END; }
        if (!strcmp(w, "expired_token") || !strcmp(w, "invalid_grant")) { *word = "expired"; return ORB_LINK_GO_END; }
        *word = "refused";
        return ORB_LINK_GO_END;
    }
    if (status == 429) {
        slower(sm);
        uint32_t wait = retry_after_s;
        if (wait > ORB_LINK_BUSY_CAP_S) wait = ORB_LINK_BUSY_CAP_S;
        if (wait < sm->interval_s) wait = sm->interval_s;
        sm->next_us = now_us + (int64_t)wait * US;
        return ORB_LINK_GO_WAIT;
    }
    if (status >= 500) return failed(sm, now_us, "server", word);
    if (status == 413 || status == 415) { *word = "refused"; return ORB_LINK_GO_END; }
    if (status >= 300 && status < 400) { *word = "redirect"; return ORB_LINK_GO_END; }   /* BF §16 */
    *word = "server";                                    /* 404, 401, anything */
    return ORB_LINK_GO_END;
}

int orb_link_core_polled(orb_link_sm_t *sm, int transport, int status, const char *body,
                         size_t len, bool over, uint32_t retry_after_s, int64_t now_us,
                         const char **word)
{
    *word = NULL;
    if (sm->state != ORB_LINK_SHOWING) { *word = "orb-error"; return ORB_LINK_GO_END; }
    const int go = judge_poll(sm, transport, status, body, len, over, retry_after_s, now_us, word);
    if (go == ORB_LINK_GO_END) orb_link_core_init(sm);   /* an ending: IDLE, every code wiped */
    return go;
}

/* ---- the card ------------------------------------------------------------------------ */

bool orb_link_core_answered(orb_link_sm_t *sm, bool yes)
{
    if (sm->state != ORB_LINK_ASKING) return false;
    if (!yes) {
        orb_link_core_init(sm);
        return false;
    }
    sm->state = ORB_LINK_CLAIMING;
    return true;
}

/* ---- the glass ----------------------------------------------------------------------- */

static const char *host_of(const char *s)
{
    const char *h = s ? strstr(s, "://") : NULL;
    return h ? h + 3 : (s ? s : "");
}

void orb_link_core_qr_text(const orb_link_sm_t *sm, char *out, size_t cap)
{
    if (!out || !cap) return;
    out[0] = '\0';
    if (sm->state != ORB_LINK_SHOWING) return;
    const int n = snprintf(out, cap, "%s?c=%s", sm->uri, sm->user);
    if (n < 0 || (size_t)n >= cap) out[0] = '\0';
}

void orb_link_core_typed(const orb_link_sm_t *sm, char *out, size_t cap)
{
    if (!out || !cap) return;
    out[0] = '\0';
    if (sm->state != ORB_LINK_SHOWING) return;
    snprintf(out, cap, "%s", host_of(sm->uri));
}

int orb_link_core_card(char *out, size_t cap, const char *fmt, const char *account,
                       const char *nohandle, const char *origin)
{
    /* {a} and {h} are filled here, never by printf: the format is a words-file string and the
     * values came from a site, so neither is ever a printf format. */
    if (!out || !cap || !fmt) return -1;
    const char *a = (account && account[0]) ? account : (nohandle ? nohandle : "");
    const char *h = host_of(origin);
    size_t at = 0;
    for (const char *p = fmt; *p;) {
        const char *v = NULL;
        if (!strncmp(p, "{a}", 3)) v = a;
        else if (!strncmp(p, "{h}", 3)) v = h;
        if (v) {
            const size_t n = strlen(v);
            if (at + n >= cap) { out[0] = '\0'; return -1; }
            memcpy(out + at, v, n);
            at += n;
            p += 3;
            continue;
        }
        if (at + 1 >= cap) { out[0] = '\0'; return -1; }
        out[at++] = *p++;
    }
    out[at] = '\0';
    return (int)at;
}

void orb_link_core_tail(const uint8_t mac[6], char *out, size_t cap)
{
    if (!out || !cap) return;
    snprintf(out, cap, "%02x:%02x", mac[4], mac[5]);
}

/* ---- SM: the site move (docs/specs/sm-site-move-firmware.md) ------------------------------ */

bool orb_link_core_move_begin(orb_link_sm_t *sm, const char *origin, int64_t now_us)
{
    /* https, always: a move across the open internet carries a claim, whatever this build
     * lets its own site be. */
    if (sm->state != ORB_LINK_IDLE || !origin || !orb_claim_origin_ok(origin, false)) return false;
    orb_link_core_init(sm);
    sm->state = ORB_LINK_STARTING;
    sm->move = true;
    memcpy(sm->move_origin, origin, strlen(origin) + 1);   /* origin_ok: at most 63 */
    sm->start_us = now_us;
    return true;
}

int orb_link_core_move_code_body(const orb_link_sm_t *sm, char *out, size_t cap, int64_t now_us)
{
    if (!sm->move || sm->state != ORB_LINK_SHOWING || !orb_link_user_ok(sm->user)) return -1;
    const int64_t left = (sm->until_us - now_us) / US;
    if (left < 1) return -1;                       /* expired: there is nothing left to confirm */
    char secs[16];
    snprintf(secs, sizeof secs, "%lld", (long long)left);
    int at = 0;
    if ((at = put_raw(out, cap, at, "{\"userCode\":")) < 0) return -1;
    if ((at = put_str(out, cap, at, sm->user)) < 0) return -1;
    if ((at = put_raw(out, cap, at, ",\"expiresIn\":")) < 0) return -1;
    if ((at = put_raw(out, cap, at, secs)) < 0) return -1;
    if ((at = put_raw(out, cap, at, "}")) < 0) return -1;
    out[at] = '\0';
    return at;
}

const char *orb_link_core_move_reported(orb_link_sm_t *sm, int transport, int status,
                                        uint32_t retry_after_s, uint32_t *retry_ms)
{
    /* Judged as the start is, but with nothing to parse: site A's move/code answer's body
     * says nothing the orb reads; only its status does. */
    *retry_ms = 0;
    switch (transport) {
    case ORB_LINK_T_STATUS: break;
    case ORB_LINK_T_CONNECT:
        if (!sm->report_retried) { sm->report_retried = true; *retry_ms = 3000; return NULL; }
        return "no-internet";
    case ORB_LINK_T_TLS:   return "tls";
    case ORB_LINK_T_NOMEM: return "orb-error";
    default:               return "site-silent";   /* BF §14, LOST: a report is never re-sent blind */
    }
    if (status == 200 || status == 204) return NULL;
    if (status == 429) {
        if (!sm->report_retried) {
            uint32_t s = retry_after_s ? retry_after_s : ORB_LINK_INTERVAL_DEF;
            if (s > ORB_LINK_START_RA_CAP) s = ORB_LINK_START_RA_CAP;
            sm->report_retried = true;
            *retry_ms = s * 1000u;
            return NULL;
        }
        return "busy";
    }
    if (status == 503) return "busy";
    if (status == 400 || status == 413 || status == 415) return "refused";
    return "server";                                     /* 5xx, 404, 401, anything */
}

/* The claim's failure words, and nothing else: the report never echoes an answer's text. */
static bool report_word_ok(const char *s)
{
    if (!s || !s[0]) return false;
    const size_t n = strlen(s);
    if (n > 31) return false;
    for (size_t i = 0; i < n; i++)
        if ((unsigned char)s[i] < 0x20 || (unsigned char)s[i] > 0x7e) return false;
    return true;
}

int orb_link_core_move_done_body(const char *to, char *out, size_t cap, const char *failed)
{
    if (out && cap) out[0] = '\0';
    if (!to || !to[0]) return 0;
    int at = 0;
    if (failed) {
        if (!report_word_ok(failed)) return 0;
        if ((at = put_raw(out, cap, at, "{\"failed\":")) < 0) return 0;
        if ((at = put_str(out, cap, at, failed)) < 0) return 0;
    } else {
        if (!orb_claim_origin_ok(to, false)) return 0;
        if ((at = put_raw(out, cap, at, "{\"origin\":")) < 0) return 0;
        if ((at = put_str(out, cap, at, to)) < 0) return 0;
    }
    if ((at = put_raw(out, cap, at, "}")) < 0) return 0;
    out[at] = '\0';
    return at;
}

/* ---- BF §16: the owed report ------------------------------------------------------------------- */

bool orb_link_core_report_begin(orb_link_report_t *r, const char *from, const char *to, const char *word)
{
    memset(r, 0, sizeof *r);
    if (!from || !to || !orb_claim_origin_ok(from, false) || !orb_claim_origin_ok(to, false) ||
        !report_word_ok(word) || strlen(word) >= sizeof r->word)
        return false;
    snprintf(r->from, sizeof r->from, "%s", from);
    snprintf(r->to, sizeof r->to, "%s", to);
    snprintf(r->word, sizeof r->word, "%s", word);
    r->pending = true;
    return true;
}

int orb_link_core_report_body(const orb_link_report_t *r, char *out, size_t cap)
{
    if (out && cap) out[0] = '\0';
    if (!r->pending) return 0;
    return orb_link_core_move_done_body(r->to, out, cap, r->word);
}

void orb_link_core_report_sent(orb_link_report_t *r, int transport, int status)
{
    if (!r->pending) return;
    r->tries++;
    if ((transport == ORB_LINK_T_STATUS && status >= 200 && status < 300) || r->tries >= ORB_LINK_REPORT_TRIES)
        memset(r, 0, sizeof *r);                    /* heard, or given up on: nothing owed */
}

bool orb_link_core_move_header(const orb_link_sm_t *sm, const char *fmt, char *out, size_t cap)
{
    if (!out || !cap) return false;
    out[0] = '\0';
    if (!sm->move || (sm->state != ORB_LINK_STARTING && sm->state != ORB_LINK_SHOWING)) return false;
    /* printf, but the %s holds a host the grammar admits: of O1's host characters no '%'
     * is one, so the value can never itself be a format. */
    const int n = snprintf(out, cap, fmt, host_of(sm->move_origin));
    if (n < 0 || (size_t)n >= cap) { out[0] = '\0'; return false; }
    return true;
}
