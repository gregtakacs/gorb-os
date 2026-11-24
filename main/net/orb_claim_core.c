/* The cable claim's decisions — contract in orb_claim_core.h, design in
 * docs/specs/o1-claim-design.md. Pure C: tools/host_claim_test.py compiles it as is. */
#include "orb_claim_core.h"

#include <stdio.h>
#include <string.h>

#include "orb_json.h"

/* ---- the line guard ----------------------------------------------------------------- */

bool orb_serial_guard_feed(orb_serial_guard_t *g, const char *buf, size_t cap, bool *warn)
{
    const size_t n = strlen(buf);
    const bool ends = n > 0 && buf[n - 1] == '\n';
    if (warn) *warn = false;
    if (g->dropping) {                         /* the tail of a line already refused */
        if (ends) g->dropping = false;
        return false;
    }
    if (!ends && cap > 1 && n >= cap - 1) {    /* the buffer filled before the newline */
        g->dropping = true;
        if (warn) *warn = true;
        return false;
    }
    return true;
}

/* ---- grammar ------------------------------------------------------------------------ */

static int nib(int c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

/* PROV's hex rule (orb_net.c prov_hex): hex of the bytes, never truncated; "-" is empty,
 * which no origin can be. -1 for anything else, including a decoded NUL byte. */
static int unhex(const char *src, size_t n, char *out, size_t cap)
{
    if (n == 0 || n % 2 != 0 || n / 2 + 1 > cap) return -1;
    for (size_t i = 0; i < n / 2; i++) {
        const int hi = nib((unsigned char)src[2 * i]), lo = nib((unsigned char)src[2 * i + 1]);
        if (hi < 0 || lo < 0 || (hi | lo) == 0) return -1;
        out[i] = (char)((hi << 4) | lo);
    }
    out[n / 2] = '\0';
    return (int)(n / 2);
}

static bool code_ok(const char *s, size_t n)
{
    if (n != ORB_CLAIM_CODE_LEN) return false;
    for (size_t i = 0; i < n; i++)
        if (!((s[i] >= '0' && s[i] <= '9') || (s[i] >= 'a' && s[i] <= 'f'))) return false;
    return true;
}

static bool host_char(char c)
{
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
           c == '-' || c == '.';
}

bool orb_claim_origin_ok(const char *o, bool allow_http)
{
    if (!o) return false;
    const size_t len = strlen(o);
    if (len == 0 || len > ORB_CLAIM_ORIGIN_MAX) return false;
    const char *h;
    if (!strncmp(o, "https://", 8)) h = o + 8;
    else if (allow_http && !strncmp(o, "http://", 7)) h = o + 7;
    else return false;
    /* host: labels of host_char, none empty, none starting or ending with '-' */
    const char *p = h;
    size_t label = 0;
    char prev = '.';
    for (; *p && *p != ':'; p++) {
        const char c = *p;
        if (!host_char(c)) return false;
        if (c == '.') {
            if (label == 0 || prev == '-') return false;
            label = 0;
        } else {
            if (label == 0 && c == '-') return false;
            label++;
        }
        prev = c;
    }
    if (p == h || label == 0 || prev == '-') return false;   /* empty host, trailing '.' or '-' */
    if (*p == ':') {
        p++;
        unsigned long port = 0;
        int digits = 0;
        for (; *p; p++, digits++) {
            if (*p < '0' || *p > '9' || digits >= 5) return false;
            port = port * 10 + (unsigned long)(*p - '0');
        }
        if (digits == 0 || port == 0 || port > 65535) return false;
    }
    return *p == '\0';
}

static bool token_ok(const char *t)
{
    if (strlen(t) != ORB_CLAIM_TOKEN_LEN || strncmp(t, "orbd.", 5) != 0) return false;
    for (const char *p = t + 5; *p; p++) {
        const char c = *p;
        if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') ||
              c == '-' || c == '_'))
            return false;
    }
    return true;
}

static bool id_ok(const char *s)
{
    const size_t n = strlen(s);
    if (n == 0 || n > ORB_CLAIM_ID_MAX) return false;
    for (size_t i = 0; i < n; i++) {
        const char c = s[i];
        if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') ||
              c == '-' || c == '_'))
            return false;
    }
    return true;
}

/* ---- the state machine --------------------------------------------------------------- */

static void wipe(volatile char *p, size_t n) { while (n--) *p++ = 0; }

void orb_claim_core_init(orb_claim_sm_t *sm)
{
    memset(sm, 0, sizeof *sm);
    sm->state = ORB_CLAIM_IDLE;
}

const char *orb_claim_core_line(orb_claim_sm_t *sm, const char *operand, bool allow_http,
                                int64_t now_us)
{
    if (!operand) return "CLAIM-NAK bad-code";
    /* exactly "<code> <hex-origin>": one space, nothing before, between or after */
    const char *sp = strchr(operand, ' ');
    if (!sp || !code_ok(operand, (size_t)(sp - operand))) return "CLAIM-NAK bad-code";
    const char *hx = sp + 1;
    if (strchr(hx, ' ')) return "CLAIM-NAK bad-origin";
    char origin[ORB_CLAIM_ORIGIN_MAX + 1];
    if (unhex(hx, strlen(hx), origin, sizeof origin) < 0 || !orb_claim_origin_ok(origin, allow_http))
        return "CLAIM-NAK bad-origin";
    for (char *p = origin; *p; p++)
        if (*p >= 'A' && *p <= 'Z') *p = (char)(*p - 'A' + 'a');
    const bool same = sm->state != ORB_CLAIM_IDLE &&
                      !memcmp(sm->code, operand, ORB_CLAIM_CODE_LEN) && !strcmp(sm->origin, origin);
    if (same) return "CLAIM-ACK";                         /* a re-push of the line held */
    if (sm->state == ORB_CLAIM_CALLING || sm->state == ORB_CLAIM_ASKING ||
        sm->state == ORB_CLAIM_CONFIRMING) return "CLAIM-NAK busy";
    /* BF §3.3 H3.4: a card turned away keeps the glass quiet for 30 s, whatever code comes */
    if (sm->declined && now_us - sm->declined_us < ORB_CLAIM_DECLINED_WAIT_US) return "CLAIM-NAK declined-wait";
    sm->declined = false;
    /* IDLE takes it; HELD takes the newest (the page started the claim again), and a newer
     * code needs its own press: the press let one code go, not whatever the cable sends next */
    sm->pressed = false;
    memcpy(sm->code, operand, ORB_CLAIM_CODE_LEN);
    sm->code[ORB_CLAIM_CODE_LEN] = '\0';
    snprintf(sm->origin, sizeof sm->origin, "%s", origin);
    sm->held_us = now_us;
    sm->state = ORB_CLAIM_HELD;
    return "CLAIM-ACK";
}

bool orb_claim_core_confirm(orb_claim_sm_t *sm, bool linked)
{
    if (sm->state != ORB_CLAIM_HELD || !linked || sm->pressed) return false;
    sm->state = ORB_CLAIM_CONFIRMING;
    return true;
}

bool orb_claim_core_confirmed(orb_claim_sm_t *sm, bool yes, bool turned, int64_t now_us)
{
    if (sm->state != ORB_CLAIM_CONFIRMING) return false;
    if (!yes) {
        if (turned) {                              /* a hand said no: the quiet time starts */
            sm->declined = true;
            sm->declined_us = now_us;
        }
        return false;
    }
    sm->state = ORB_CLAIM_HELD;
    sm->pressed = true;
    return true;
}

bool orb_claim_core_start(orb_claim_sm_t *sm, bool leased, bool linked, int64_t now_us)
{
    if (sm->state != ORB_CLAIM_HELD || !leased) return false;
    if (linked && !sm->pressed) return false;      /* BF §3: no call before the card's press */
    if (now_us - sm->held_us >= ORB_CLAIM_HELD_US) return false;   /* expire() drops it */
    sm->state = ORB_CLAIM_CALLING;
    sm->call_us = now_us;
    sm->connect_retries = 0;
    sm->busy_retries = 0;
    return true;
}

/* WL (docs/specs/wl-wifi-link-firmware.md §3): the Wi-Fi link's setup code, accepted after a
 * physical press on the link's card. The same grammar as the cable's (the code, the origin);
 * it goes straight to CALLING because the link already holds a lease, and a claim machine that
 * is doing anything else refuses it whole. */
bool orb_claim_core_take(orb_claim_sm_t *sm, const char *code, const char *origin, bool allow_http,
                         int64_t now_us)
{
    if (sm->state != ORB_CLAIM_IDLE || !code || strlen(code) != ORB_CLAIM_CODE_LEN ||
        !code_ok(code, ORB_CLAIM_CODE_LEN) || !origin || !orb_claim_origin_ok(origin, allow_http))
        return false;
    memcpy(sm->code, code, ORB_CLAIM_CODE_LEN + 1);
    snprintf(sm->origin, sizeof sm->origin, "%s", origin);
    for (char *p = sm->origin; *p; p++)
        if (*p >= 'A' && *p <= 'Z') *p = (char)(*p - 'A' + 'a');
    sm->held_us = sm->call_us = now_us;
    sm->connect_retries = sm->busy_retries = 0;
    sm->offered = false;                            /* a fresh call: no offer, no takeover yet */
    sm->takeover = false;
    sm->reset = false;
    sm->pressed = false;                            /* WL §4: the takeover still asks on its own card */
    sm->state = ORB_CLAIM_CALLING;
    return true;
}

bool orb_claim_core_expire(orb_claim_sm_t *sm, int64_t now_us)
{
    if (sm->state != ORB_CLAIM_HELD || now_us - sm->held_us < ORB_CLAIM_HELD_US) return false;
    orb_claim_core_finish(sm);
    return true;
}

void orb_claim_core_finish(orb_claim_sm_t *sm)
{
    wipe(sm->code, sizeof sm->code);
    wipe(sm->origin, sizeof sm->origin);
    sm->state = ORB_CLAIM_IDLE;
    sm->held_us = sm->call_us = 0;
    sm->connect_retries = sm->busy_retries = 0;
    sm->offered = sm->takeover = sm->reset = false;
    sm->pressed = false;                       /* declined and its time stay: the quiet outlives it */
    sm->same = false;
}

bool orb_claim_core_busy(const orb_claim_sm_t *sm) { return sm->state != ORB_CLAIM_IDLE; }

/* ---- O4: the takeover (o4-ownership-design §5.1) ---------------------------------------- */

int orb_claim_core_ask(orb_claim_sm_t *sm, const char *linked_origin, int64_t now_us)
{
    if (sm->state != ORB_CLAIM_CALLING || !sm->offered || sm->takeover) return ORB_CLAIM_ASK_NO;
    if (!linked_origin || !linked_origin[0] || strcmp(linked_origin, sm->origin) != 0) return ORB_CLAIM_ASK_NO;
    if (sm->pressed) {                         /* BF §3: one claim, one press */
        sm->takeover = true;
        sm->offered = false;
        sm->call_us = now_us;                  /* the takeover call's own 90 s */
        sm->connect_retries = 0;
        sm->busy_retries = 0;
        return ORB_CLAIM_ASK_GO;
    }
    sm->state = ORB_CLAIM_ASKING;
    return ORB_CLAIM_ASK_CARD;
}

bool orb_claim_core_answered(orb_claim_sm_t *sm, bool yes, int64_t now_us)
{
    if (sm->state != ORB_CLAIM_ASKING || !yes) return false;
    sm->state = ORB_CLAIM_CALLING;
    sm->takeover = true;
    sm->offered = false;
    sm->call_us = now_us;                      /* the takeover call's own 90 s */
    sm->connect_retries = 0;
    sm->busy_retries = 0;
    return true;
}

/* ---- the body ------------------------------------------------------------------------- */

/* JSON string body of s into out; -1 when it does not fit. */
static int jstr(char *out, size_t cap, const char *s)
{
    size_t n = 0;
    for (; *s; s++) {
        const unsigned char c = (unsigned char)*s;
        char tmp[8];
        int k;
        if (c == '"' || c == '\\') k = snprintf(tmp, sizeof tmp, "\\%c", c);
        else if (c < 0x20 || c == 0x7f) k = snprintf(tmp, sizeof tmp, "\\u%04x", c);
        else { tmp[0] = (char)c; tmp[1] = 0; k = 1; }
        if (n + (size_t)k >= cap) return -1;
        memcpy(out + n, tmp, (size_t)k);
        n += (size_t)k;
    }
    out[n] = 0;
    return (int)n;
}

int orb_claim_core_body(char *out, size_t cap, const char *code, const uint8_t mac[6],
                        const char *firmware)
{
    if (!code || !code_ok(code, strlen(code)) || !mac || !firmware) return -1;
    char fw[2 * 6 * 32];
    if (jstr(fw, sizeof fw, firmware) < 0) return -1;
    const int n = snprintf(out, cap,
                           "{\"code\":\"%s\",\"hardwareId\":\"%02x:%02x:%02x:%02x:%02x:%02x\","
                           "\"board\":\"esp32s3\",\"firmware\":\"%s\"}",
                           code, mac[0], mac[1], mac[2], mac[3], mac[4], mac[5], fw);
    return (n < 0 || (size_t)n >= cap) ? -1 : n;
}

/* ---- the answer ------------------------------------------------------------------------ */

/* "\u0000" anywhere: orb_json would hand back a string that strlen cuts short, and a
 * checked id could then print as something shorter than what the site sent. */
static bool has_nul_escape(const char *b, size_t n)
{
    for (size_t i = 0; i + 6 <= n; i++)
        if (b[i] == '\\' && b[i + 1] == 'u' && b[i + 2] == '0' && b[i + 3] == '0' &&
            b[i + 4] == '0' && b[i + 5] == '0')
            return true;
    return false;
}

/* Only white space after the document. */
static bool tail_clean(const orb_json_t *j)
{
    for (const char *p = j->p; p < j->end; p++)
        if (*p != ' ' && *p != '\t' && *p != '\n' && *p != '\r') return false;
    return true;
}

/* A 200's body: one object, `token` and `orb.id` each once and well-formed, anything
 * else skipped. True when both were found. */
static bool parse_ok(const char *body, size_t len, orb_claim_link_t *link)
{
    if (has_nul_escape(body, len)) return false;
    orb_json_t j;
    orb_json_tok_t t;
    orb_json_begin(&j, body, len);
    if (orb_json_next(&j, &t) != ORB_JSON_OBJ || t.depth != 0) return false;
    bool got_tok = false, got_orb = false, got_id = false;
    for (;;) {
        const int32_t r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_OBJ_END && t.depth == 0) break;
        const bool known = !t.key_trunc;
        if (known && !strcmp(t.key, "token")) {
            if (got_tok || r != ORB_JSON_STR || t.str_trunc || !token_ok(t.str)) return false;
            memcpy(link->token, t.str, ORB_CLAIM_TOKEN_LEN + 1);     /* token_ok: exactly 48 */
            got_tok = true;
        } else if (known && !strcmp(t.key, "orb")) {
            if (got_orb || r != ORB_JSON_OBJ) return false;
            got_orb = true;
            for (;;) {
                const int32_t q = orb_json_next(&j, &t);
                if (q == ORB_JSON_ERROR || q == ORB_JSON_END) return false;
                if (q == ORB_JSON_OBJ_END && t.depth == 1) break;
                if (!t.key_trunc && !strcmp(t.key, "id")) {
                    if (got_id || q != ORB_JSON_STR || t.str_trunc || !id_ok(t.str)) return false;
                    memcpy(link->id, t.str, strlen(t.str) + 1);      /* id_ok: at most 64 */
                    got_id = true;
                } else if ((q == ORB_JSON_OBJ || q == ORB_JSON_ARR) && orb_json_skip(&j) == ORB_JSON_ERROR) {
                    return false;
                }
            }
        } else if ((r == ORB_JSON_OBJ || r == ORB_JSON_ARR) && orb_json_skip(&j) == ORB_JSON_ERROR) {
            return false;                       /* an unknown member, skipped whole */
        }
    }
    return got_tok && got_id && tail_clean(&j);
}

/* A refusal's `error` word, top level, or "" when there is none to read. */
static void error_word(const char *body, size_t len, char *out, size_t cap)
{
    out[0] = 0;
    if (!body || len == 0 || has_nul_escape(body, len)) return;
    orb_json_t j;
    orb_json_tok_t t;
    orb_json_begin(&j, body, len);
    if (orb_json_next(&j, &t) != ORB_JSON_OBJ) return;
    for (;;) {
        const int32_t r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END || (r == ORB_JSON_OBJ_END && t.depth == 0)) return;
        if (!t.key_trunc && !strcmp(t.key, "error") && r == ORB_JSON_STR && !t.str_trunc) {
            const size_t n = strlen(t.str);
            if (n < cap) memcpy(out, t.str, n + 1);   /* a word too long to be one reads as none */
            return;
        }
        if ((r == ORB_JSON_OBJ || r == ORB_JSON_ARR) && orb_json_skip(&j) == ORB_JSON_ERROR) return;
    }
}

bool orb_claim_core_flag(const char *body, size_t len, const char *key)
{
    if (!body || len == 0 || len > ORB_CLAIM_RESP_MAX || !key || has_nul_escape(body, len)) return false;
    orb_json_t j;
    orb_json_tok_t t;
    orb_json_begin(&j, body, len);
    if (orb_json_next(&j, &t) != ORB_JSON_OBJ || t.depth != 0) return false;
    bool found = false;
    for (;;) {
        const int32_t r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_OBJ_END && t.depth == 0) break;
        if (!t.key_trunc && !strcmp(t.key, key)) {
            if (found) return false;            /* twice: refused, never "the last one wins" */
            found = r == ORB_JSON_TRUE;
            if (!found) return false;
            continue;
        }
        if ((r == ORB_JSON_OBJ || r == ORB_JSON_ARR) && orb_json_skip(&j) == ORB_JSON_ERROR) return false;
    }
    return found && tail_clean(&j);
}

const char *orb_claim_core_handover(int status, const char *body, size_t len, bool over,
                                    orb_claim_link_t *link, bool *reset, bool *forget)
{
    *reset = false;
    *forget = false;
    if (status != 200 || orb_claim_core_answer(200, body, len, over, link) != NULL) {
        memset(link, 0, sizeof *link);
        return "unlinked";
    }
    *reset = orb_claim_core_flag(body, len, "resetContent");
    *forget = orb_claim_core_flag(body, len, "forgetWifi");
    return NULL;
}

const char *orb_claim_core_answer(int status, const char *body, size_t len, bool over,
                                  orb_claim_link_t *link)
{
    char w[32];
    switch (status) {
    case 200:
        memset(link, 0, sizeof *link);
        if (over || !body || len == 0 || len > ORB_CLAIM_RESP_MAX || !parse_ok(body, len, link)) {
            memset(link, 0, sizeof *link);     /* a token in a refused body is not kept */
            return "server";
        }
        return NULL;
    case 403: return "invalid";
    case 409:
        error_word(over ? NULL : body, len, w, sizeof w);
        return strcmp(w, "orb_limit") ? "owned" : "limit";
    case 410:
        error_word(over ? NULL : body, len, w, sizeof w);
        return strcmp(w, "claim_used") ? "expired" : "used";
    case 429: return "busy";
    case 400: case 413: case 415: return "refused";
    default: return "server";                  /* 5xx, a redirect, 401, 404, anything else */
    }
}

const char *orb_claim_core_judge(orb_claim_sm_t *sm, int transport, int status,
                                 const char *body, size_t len, bool over,
                                 uint32_t retry_after_s, int64_t now_us,
                                 orb_claim_link_t *link, uint32_t *retry_ms)
{
    *retry_ms = 0;
    const int64_t left_us = sm->call_us + ORB_CLAIM_DEADLINE_US - now_us;
    switch (transport) {
    case ORB_CLAIM_T_STATUS: break;
    case ORB_CLAIM_T_CONNECT:
        if (sm->connect_retries < 1 && left_us > (int64_t)ORB_CLAIM_CONNECT_RETRY_MS * 1000) {
            sm->connect_retries++;
            *retry_ms = ORB_CLAIM_CONNECT_RETRY_MS;
            return NULL;
        }
        return "no-internet";
    case ORB_CLAIM_T_TLS:   return "tls";
    case ORB_CLAIM_T_NOMEM: return "orb-error";
    default:                return "no-internet";   /* LOST: never re-sent (§4.3) */
    }
    const char *w = orb_claim_core_answer(status, body, len, over, link);
    if (!w) {
        snprintf(link->origin, sizeof link->origin, "%s", sm->origin);
        sm->reset = orb_claim_core_flag(body, len, "resetContent");   /* O4 §5.3 */
        /* BF §12 H12.9: a takeover's answer cannot vouch for the same owner, whatever it says */
        sm->same = !sm->takeover && orb_claim_core_flag(body, len, "sameOwner");
        return NULL;
    }
    /* O4 §3.2: the takeover door answers a token that is not this orb's with 401; to the
     * person at the cable that is "owned": it can't be moved from here. */
    if (sm->takeover && status == 401) return "owned";
    /* O4 §3.1: an orb another account owns, with the site's offer to take it over. */
    if (status == 409 && !sm->takeover && !strcmp(w, "owned") && !over)
        sm->offered = orb_claim_core_flag(body, len, "takeover");
    if (status == 429 && sm->busy_retries < ORB_CLAIM_BUSY_RETRIES) {
        uint32_t s = retry_after_s ? retry_after_s : ORB_CLAIM_BUSY_DEFAULT_S;
        if (s > ORB_CLAIM_BUSY_CAP_S) s = ORB_CLAIM_BUSY_CAP_S;
        if (left_us > (int64_t)s * 1000000) {
            sm->busy_retries++;
            *retry_ms = s * 1000;
            return NULL;
        }
    }
    return w;
}

/* ---- BF §12: the owner epoch ------------------------------------------------------------------- */

bool orb_claim_core_owner_changed(const orb_claim_sm_t *sm, bool move)
{
    return !(sm->same && !sm->takeover && !move);
}

uint32_t orb_owner_next(uint32_t epoch)
{
    const uint32_t n = epoch + 1u;
    return (n == 0u || n == ORB_OWNER_EPOCH_LOST) ? 1u : n;
}

size_t orb_owner_rec_write(uint32_t epoch, uint8_t owed, uint8_t *out, size_t cap)
{
    if (!out || cap < ORB_OWNER_REC_LEN || (owed & (uint8_t)~(ORB_OWNER_OWED_CONTENT | ORB_OWNER_OWED_WIFI))) return 0;
    out[0] = 1;
    out[1] = (uint8_t)(epoch >> 24);
    out[2] = (uint8_t)(epoch >> 16);
    out[3] = (uint8_t)(epoch >> 8);
    out[4] = (uint8_t)epoch;
    out[5] = owed;
    return ORB_OWNER_REC_LEN;
}

bool orb_owner_rec_read(const uint8_t *b, size_t n, uint32_t *epoch, uint8_t *owed)
{
    if (!b || n != ORB_OWNER_REC_LEN || b[0] != 1 ||
        (b[5] & (uint8_t)~(ORB_OWNER_OWED_CONTENT | ORB_OWNER_OWED_WIFI)))
        return false;
    *epoch = ((uint32_t)b[1] << 24) | ((uint32_t)b[2] << 16) | ((uint32_t)b[3] << 8) | (uint32_t)b[4];
    *owed = b[5];
    return true;
}

/* ---- BF §14: the home origin --------------------------------------------------------------------- */

const char *orb_claim_core_home_line(const char *operand, bool allow_http, char *out, size_t cap)
{
    if (!out || cap < ORB_CLAIM_ORIGIN_MAX + 1) return "HOME-NAK bad-origin";
    out[0] = '\0';
    if (!operand || !operand[0] || strchr(operand, ' ')) return "HOME-NAK bad-origin";
    if (unhex(operand, strlen(operand), out, cap) < 0 || !orb_claim_origin_ok(out, allow_http)) {
        out[0] = '\0';
        return "HOME-NAK bad-origin";
    }
    for (char *p = out; *p; p++)
        if (*p >= 'A' && *p <= 'Z') *p = (char)(*p - 'A' + 'a');
    return NULL;
}

const char *orb_claim_core_link_origin(const char *linked, const char *home, const char *def,
                                       bool allow_http)
{
    const char *o = linked && linked[0] ? linked : home && home[0] ? home : def;
    return o && orb_claim_origin_ok(o, allow_http) ? o : NULL;
}

/* ---- BF §15 ------------------------------------------------------------------------------------- */

bool orb_claim_core_setup_restart(const char *word, bool setup_boot, bool sta_up, bool creds,
                                  bool restarted)
{
    return word && !strcmp(word, "owned") && setup_boot && sta_up && creds && !restarted;
}

/* ---- the record --------------------------------------------------------------------------- */

static bool put(uint8_t *out, size_t cap, size_t *at, const char *s)
{
    const size_t n = strlen(s);
    if (n > 255 || *at + 1 + n > cap) return false;
    out[(*at)++] = (uint8_t)n;
    memcpy(out + *at, s, n);
    *at += n;
    return true;
}

static bool take(const uint8_t *b, size_t n, size_t *at, char *out, size_t cap)
{
    if (*at >= n) return false;
    const size_t k = b[(*at)++];
    if (k + 1 > cap || *at + k > n) return false;
    memcpy(out, b + *at, k);
    out[k] = 0;
    if (strlen(out) != k) return false;        /* a NUL inside a field */
    *at += k;
    return true;
}

size_t orb_claim_rec_write(const orb_claim_link_t *l, uint8_t *out, size_t cap)
{
    if (!orb_claim_origin_ok(l->origin, true) || !id_ok(l->id) || !token_ok(l->token)) return 0;
    size_t at = 0;
    if (cap < 1) return 0;
    out[at++] = 1;
    if (!put(out, cap, &at, l->origin) || !put(out, cap, &at, l->id) || !put(out, cap, &at, l->token))
        return 0;
    return at;
}

bool orb_claim_rec_read(const uint8_t *b, size_t n, orb_claim_link_t *l)
{
    memset(l, 0, sizeof *l);
    size_t at = 1;
    const bool ok = b && n >= 1 && b[0] == 1 &&
                    take(b, n, &at, l->origin, sizeof l->origin) &&
                    take(b, n, &at, l->id, sizeof l->id) &&
                    take(b, n, &at, l->token, sizeof l->token) && at == n &&
                    orb_claim_origin_ok(l->origin, true) && id_ok(l->id) && token_ok(l->token);
    if (!ok) memset(l, 0, sizeof *l);
    return ok;
}
