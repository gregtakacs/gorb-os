/* orb_reach_core: see orb_reach_core.h. Pure C: no IDF include, tools/host_reach_test.py builds it. */
#include "orb_reach_core.h"

#include <stdio.h>
#include <string.h>

#include "orb_json.h"

/* ---- the origin and the request ---------------------------------------------------------------- */

bool orb_reach_core_origin(const char *origin, bool allow_http, char *host, size_t hcap,
                          int *port, bool *tls)
{
    if (!origin || !host || hcap == 0 || !port || !tls) return false;
    const char *p;
    if (!strncmp(origin, "https://", 8)) { p = origin + 8; *tls = true; *port = 443; }
    else if (allow_http && !strncmp(origin, "http://", 7)) { p = origin + 7; *tls = false; *port = 80; }
    else return false;
    size_t n = 0;
    while (p[n] && p[n] != ':' && p[n] != '/') {
        const char c = p[n];
        const bool ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
                        c == '-' || c == '.';
        if (!ok) return false;
        n++;
    }
    if (n == 0 || n > ORB_REACH_HOST_MAX || n + 1 > hcap) return false;
    if (p[n] == ':') {
        const char *q = p + n + 1;
        long v = 0;
        int digits = 0;
        while (*q >= '0' && *q <= '9' && digits < 6) { v = v * 10 + (*q - '0'); q++; digits++; }
        if (digits == 0 || *q != '\0' || v < 1 || v > 65535) return false;
        *port = (int)v;
    } else if (p[n] == '/') {
        if (p[n + 1] != '\0') return false;          /* a trailing slash alone is the origin */
    }
    memcpy(host, p, n);
    host[n] = '\0';
    return true;
}

static bool clean(const char *s)
{
    if (!s) return false;
    for (; *s; s++) if (*s == '\r' || *s == '\n') return false;
    return true;
}

int orb_reach_core_request(char *out, size_t cap, const char *host, int port, bool tls,
                          const char *path, const char *auth, const char *ua)
{
    if (!out || cap == 0) return -1;
    if (!clean(host) || !clean(path) || !clean(auth) || !clean(ua) || path[0] != '/') return -1;
    char hostport[ORB_REACH_HOST_MAX + 8];
    if ((tls && port == 443) || (!tls && port == 80)) snprintf(hostport, sizeof hostport, "%s", host);
    else snprintf(hostport, sizeof hostport, "%s:%d", host, port);
    const int n = snprintf(out, cap,
                           "GET %s HTTP/1.1\r\n"
                           "Host: %s\r\n"
                           "User-Agent: %s\r\n"
                           "Authorization: %s\r\n"
                           "Accept: application/json\r\n"
                           "Connection: keep-alive\r\n"
                           "\r\n",
                           path, hostport, ua, auth);
    if (n < 0 || (size_t)n >= cap) {
        memset(out, 0, cap);                         /* never a cut request holding half a token */
        return -1;
    }
    return n;
}

/* ---- the answer reader ------------------------------------------------------------------------ */

enum { S_STATUS = 0, S_HEAD, S_BODY, S_CSIZE, S_CDATA, S_CCRLF, S_TRAIL, S_EOF, S_DONE };

void orb_reach_resp_init(orb_reach_resp_t *r)
{
    memset(r, 0, sizeof *r);
    r->state = S_STATUS;
    r->content_len = -1;
}

static char lower(char c) { return (c >= 'A' && c <= 'Z') ? (char)(c - 'A' + 'a') : c; }

static bool name_is(const char *line, size_t n, const char *name)
{
    const size_t k = strlen(name);
    if (n <= k || line[k] != ':') return false;
    for (size_t i = 0; i < k; i++) if (lower(line[i]) != name[i]) return false;
    return true;
}

static const char *value_of(const char *line, const char *name)
{
    const char *v = line + strlen(name) + 1;
    while (*v == ' ' || *v == '\t') v++;
    return v;
}

static bool has_token(const char *v, const char *tok)
{
    const size_t k = strlen(tok);
    for (const char *p = v; *p; p++) {
        size_t i = 0;
        while (i < k && p[i] && lower(p[i]) == tok[i]) i++;
        if (i == k && (p == v || p[-1] == ' ' || p[-1] == ',') &&
            (p[k] == '\0' || p[k] == ' ' || p[k] == ',' || p[k] == ';'))
            return true;
    }
    return false;
}

/* A whole line in r->line (CR stripped). False: the answer is broken. */
static bool on_status(orb_reach_resp_t *r)
{
    const char *l = r->line;
    if (strncmp(l, "HTTP/1.", 7) != 0 || (l[7] != '0' && l[7] != '1') || l[8] != ' ') return false;
    if (l[9] < '1' || l[9] > '5' || l[10] < '0' || l[10] > '9' || l[11] < '0' || l[11] > '9') return false;
    if (l[12] != '\0' && l[12] != ' ') return false;
    r->status = (l[9] - '0') * 100 + (l[10] - '0') * 10 + (l[11] - '0');
    r->close = l[7] == '0';                      /* HTTP/1.0: closes unless it says keep-alive */
    r->content_len = -1;
    r->chunked = false;
    r->retry_after_s = 0;
    return true;
}

static bool on_header(orb_reach_resp_t *r, size_t n)
{
    const char *l = r->line;
    if (name_is(l, n, "content-length")) {
        const char *v = value_of(l, "content-length");
        int64_t x = 0;
        int d = 0;
        while (*v >= '0' && *v <= '9') {
            if (++d > 10) return false;
            x = x * 10 + (*v - '0');
            v++;
        }
        while (*v == ' ' || *v == '\t') v++;
        if (d == 0 || *v) return false;
        if (r->content_len >= 0 && r->content_len != x) return false;   /* two lengths that differ */
        r->content_len = x;
    } else if (name_is(l, n, "transfer-encoding")) {
        if (has_token(value_of(l, "transfer-encoding"), "chunked")) r->chunked = true;
        else return false;                       /* an encoding this reader does not undo */
    } else if (name_is(l, n, "connection")) {
        const char *v = value_of(l, "connection");
        if (has_token(v, "close")) r->close = true;
        else if (has_token(v, "keep-alive")) r->close = false;
    } else if (name_is(l, n, "retry-after")) {
        const char *v = value_of(l, "retry-after");
        uint32_t x = 0;
        int d = 0;
        while (*v >= '0' && *v <= '9' && d < 7) { x = x * 10 + (uint32_t)(*v - '0'); v++; d++; }
        r->retry_after_s = (d > 0 && (*v == '\0' || *v == ' ')) ? x : 0;   /* a date: ignored */
    }
    return true;
}

static void keep(orb_reach_resp_t *r, const char *p, size_t k)
{
    r->body_total += (uint32_t)k;
    const size_t room = ORB_REACH_BODY_MAX - r->body_n;
    const size_t c = k < room ? k : room;
    if (c) {
        memcpy(r->body + r->body_n, p, c);
        r->body_n += c;
        r->body[r->body_n] = '\0';
    }
    if (c < k) r->body_over = true;
}

/* The blank line after the headers. */
static int after_head(orb_reach_resp_t *r)
{
    if (r->status < 200) {                       /* 1xx: another status line follows */
        r->state = S_STATUS;
        return ORB_REACH_P_MORE;
    }
    if (r->status == 204 || r->status == 304) { r->state = S_DONE; return ORB_REACH_P_DONE; }
    if (r->chunked) { r->state = S_CSIZE; return ORB_REACH_P_MORE; }
    if (r->content_len >= 0) {
        if (r->content_len > 0x7fffffff) return ORB_REACH_P_BAD;
        r->left = (uint32_t)r->content_len;
        if (r->left == 0) { r->state = S_DONE; return ORB_REACH_P_DONE; }
        r->state = S_BODY;
        return ORB_REACH_P_MORE;
    }
    r->close = true;                             /* no length: the body runs to the close */
    r->state = S_EOF;
    return ORB_REACH_P_MORE;
}

static int on_chunk_size(orb_reach_resp_t *r)
{
    uint32_t x = 0;
    int d = 0;
    const char *p = r->line;
    for (;; p++) {
        int v;
        if (*p >= '0' && *p <= '9') v = *p - '0';
        else if (*p >= 'a' && *p <= 'f') v = *p - 'a' + 10;
        else if (*p >= 'A' && *p <= 'F') v = *p - 'A' + 10;
        else break;
        if (++d > 7) return ORB_REACH_P_BAD;
        x = x * 16 + (uint32_t)v;
    }
    if (d == 0 || (*p != '\0' && *p != ';' && *p != ' ')) return ORB_REACH_P_BAD;
    if (x == 0) { r->state = S_TRAIL; return ORB_REACH_P_MORE; }
    r->left = x;
    r->state = S_CDATA;
    return ORB_REACH_P_MORE;
}

int orb_reach_resp_feed(orb_reach_resp_t *r, const char *buf, size_t n, size_t *used)
{
    size_t i = 0;
    int rc = ORB_REACH_P_MORE;
    if (r->state == S_DONE) { if (used) *used = 0; return ORB_REACH_P_DONE; }
    while (i < n && rc == ORB_REACH_P_MORE) {
        if (r->state == S_BODY || r->state == S_CDATA) {
            size_t k = n - i;
            if (k > r->left) k = r->left;
            keep(r, buf + i, k);
            i += k;
            r->left -= (uint32_t)k;
            if (r->left == 0) {
                if (r->state == S_BODY) { r->state = S_DONE; rc = ORB_REACH_P_DONE; }
                else { r->state = S_CCRLF; r->line_n = 0; }
            }
            continue;
        }
        if (r->state == S_EOF) {
            keep(r, buf + i, n - i);
            i = n;
            continue;
        }
        const char c = buf[i++];
        if (c != '\n') {
            if (c == '\r') continue;
            if (r->line_n < ORB_REACH_LINE_MAX) r->line[r->line_n++] = c;
            else if (r->state != S_HEAD && r->state != S_TRAIL) rc = ORB_REACH_P_BAD;   /* a cut status or size line */
            continue;
        }
        r->line[r->line_n] = '\0';
        const size_t len = r->line_n;
        r->line_n = 0;
        switch (r->state) {
        case S_STATUS:
            if (len == 0) break;                     /* a stray CRLF before the status line */
            rc = on_status(r) ? ORB_REACH_P_MORE : ORB_REACH_P_BAD;
            if (rc == ORB_REACH_P_MORE) r->state = S_HEAD;
            break;
        case S_HEAD:
            if (len == 0) rc = after_head(r);
            else if (!on_header(r, len)) rc = ORB_REACH_P_BAD;
            break;
        case S_CSIZE:
            rc = on_chunk_size(r);
            break;
        case S_CCRLF:
            if (len != 0) rc = ORB_REACH_P_BAD;
            else r->state = S_CSIZE;
            break;
        case S_TRAIL:
            if (len == 0) { r->state = S_DONE; rc = ORB_REACH_P_DONE; }
            break;
        default:
            rc = ORB_REACH_P_BAD;
            break;
        }
    }
    if (used) *used = i;
    return rc;
}

bool orb_reach_resp_eof(const orb_reach_resp_t *r)
{
    return r && (r->state == S_EOF || r->state == S_DONE);
}

/* ---- the verdict ------------------------------------------------------------------------------ */

uint32_t orb_reach_core_retry_ms(uint32_t ra_s, uint32_t dflt_s, uint32_t rnd)
{
    uint32_t s = ra_s ? ra_s : dflt_s;
    if (s > ORB_REACH_RA_CAP_S) s = ORB_REACH_RA_CAP_S;
    if (s == 0) s = 1;
    const uint32_t base = s * 1000u;
    return base + (uint32_t)((uint64_t)base * (rnd % 2001u) / 10000u);   /* + 0..20.00 % */
}

uint32_t orb_reach_core_backoff_ms(uint32_t fails, uint32_t rnd)
{
    return orb_reach_core_retry_ms(fails <= 1 ? 30 : 60, 30, rnd);
}

/* A 200's body: {work: true, reason?, ms?} or {wait: false, why?}. */
static int read_200(const char *body, size_t n, orb_reach_verdict_t *v)
{
    orb_json_t j;
    orb_json_tok_t t;
    orb_json_begin(&j, body, n);
    if (orb_json_next(&j, &t) != ORB_JSON_OBJ || t.depth != 0) return ORB_REACH_A_ERROR;
    int work = -1, wait = -1;
    for (;;) {
        const int32_t r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return ORB_REACH_A_ERROR;
        if (r == ORB_JSON_OBJ_END && t.depth == 0) break;
        if (r == ORB_JSON_OBJ || r == ORB_JSON_ARR) {
            if (orb_json_skip(&j) == ORB_JSON_ERROR) return ORB_REACH_A_ERROR;
            continue;
        }
        if (t.key_trunc) continue;
        if (!strcmp(t.key, "work")) {
            if (r != ORB_JSON_TRUE && r != ORB_JSON_FALSE) return ORB_REACH_A_ERROR;
            work = r == ORB_JSON_TRUE;
        } else if (!strcmp(t.key, "wait")) {
            if (r != ORB_JSON_TRUE && r != ORB_JSON_FALSE) return ORB_REACH_A_ERROR;
            wait = r == ORB_JSON_TRUE;
        } else if (!strcmp(t.key, "reason") && r == ORB_JSON_STR && !t.str_trunc) {
            size_t k = 0;
            for (const char *p = t.str; *p && k < ORB_REACH_REASON_MAX; p++) {
                const char c = *p;
                if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' || c == '_') v->reason[k++] = c;
                else { k = 0; break; }                /* outside the site's grammar: no reason */
            }
            v->reason[k] = '\0';
        } else if (!strcmp(t.key, "ms") && r == ORB_JSON_NUM && t.num >= 0 && t.num < 2e9) {
            v->site_ms = (int32_t)t.num;
        }
    }
    if (wait == 0) return ORB_REACH_A_STOP;
    if (work == 1) return ORB_REACH_A_WORK;
    return ORB_REACH_A_ERROR;
}

bool orb_reach_core_code(const char *s, size_t n, char out[ORB_REACH_CODE_MAX + 1])
{
    size_t k = 0;
    out[0] = '\0';
    if (!s) return false;
    for (size_t i = 0; i < n && s[i]; i++) {
        const char c = s[i];
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' || c == '_')) {
            out[0] = '\0';                           /* outside the grammar: no word at all */
            return false;
        }
        if (k < ORB_REACH_CODE_MAX) out[k++] = c;     /* a longer word is cut, the rest still read */
    }
    out[k] = '\0';
    return k > 0;
}

int orb_reach_core_why(const char *code)
{
    if (!code || !code[0]) return ORB_REACH_WHY_NONE;
    if (!strcmp(code, "switched_off")) return ORB_REACH_WHY_SWITCHED_OFF;
    if (!strcmp(code, "not_covered")) return ORB_REACH_WHY_NOT_COVERED;
    if (!strcmp(code, "paused")) return ORB_REACH_WHY_PAUSED;
    if (!strcmp(code, ORB_REACH_CODE_DEFAULT)) return ORB_REACH_WHY_NOT_FOUND;
    return ORB_REACH_WHY_OTHER;
}

/* A 404's body: {code?, error?, message?}. The word is taken only from one whole object (a body
 * cut at ORB_REACH_BODY_MAX never closes, so it names nothing); "code" wins over "error". */
static void read_404(const char *body, size_t n, orb_reach_verdict_t *v)
{
    char code[ORB_REACH_CODE_MAX + 1] = "", err[ORB_REACH_CODE_MAX + 1] = "";
    snprintf(v->code, sizeof v->code, "%s", ORB_REACH_CODE_DEFAULT);
    if (!body || n == 0) return;
    orb_json_t j;
    orb_json_tok_t t;
    orb_json_begin(&j, body, n);
    if (orb_json_next(&j, &t) != ORB_JSON_OBJ || t.depth != 0) return;
    for (;;) {
        const int32_t r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return;
        if (r == ORB_JSON_OBJ_END && t.depth == 0) break;
        if (r == ORB_JSON_OBJ || r == ORB_JSON_ARR) {
            if (orb_json_skip(&j) == ORB_JSON_ERROR) return;
            continue;
        }
        if (t.key_trunc || r != ORB_JSON_STR) continue;
        if (!strcmp(t.key, "code")) (void)orb_reach_core_code(t.str, sizeof t.str, code);
        else if (!strcmp(t.key, "error")) (void)orb_reach_core_code(t.str, sizeof t.str, err);
    }
    if (code[0]) memcpy(v->code, code, sizeof v->code);
    else if (err[0]) memcpy(v->code, err, sizeof v->code);
}

void orb_reach_core_judge(int status, const char *body, size_t n, uint32_t retry_after_s,
                         uint32_t rnd, orb_reach_verdict_t *v)
{
    memset(v, 0, sizeof *v);
    v->site_ms = -1;
    if (status == 404) read_404(body, n, v);         /* the verdict itself is the switch's below */
    switch (status) {
    case 204: v->act = ORB_REACH_A_AGAIN; return;
    case 200: v->act = read_200(body ? body : "", body ? n : 0, v); return;
    case 404: v->act = ORB_REACH_A_STOP; return;
    case 401: v->act = ORB_REACH_A_UNLINKED; return;
    case 409:
        v->act = ORB_REACH_A_LATER;
        v->wait_ms = orb_reach_core_retry_ms(retry_after_s, ORB_REACH_REPLACED_S, rnd);
        return;
    case 429: case 503:
        v->act = ORB_REACH_A_LATER;
        v->wait_ms = orb_reach_core_retry_ms(retry_after_s, ORB_REACH_RA_DEFAULT_S, rnd);
        return;
    default:
        v->act = ORB_REACH_A_ERROR;
        return;
    }
}

/* ---- the bench's lines ------------------------------------------------------------------------ */

static int clip(int n, size_t cap)
{
    if (n < 0) return 0;
    return (size_t)n >= cap ? (int)(cap ? cap - 1 : 0) : n;
}

int orb_reach_core_line(char *out, size_t cap, const orb_reach_stats_t *s)
{
    if (!out || !cap || !s) return 0;
    const int n = snprintf(out, cap,
        "WAKE1 up=%lu on=%d site=%d reach=%d st=%s held_by=%lu int=%lu int_min=%lu int_win_min=%lu "
        "largest=%lu psram=%lu waits=%lu rt=%lu wakes=%lu works=%lu conns=%lu skips=%lu errs=%lu "
        "closes=%lu fps=%lu.%lu site_ms=%ld work_ms=%ld",
        (unsigned long)s->up_s, s->on ? 1 : 0, s->site ? 1 : 0, s->reach ? 1 : 0,
        s->state ? s->state : "?", (unsigned long)s->held_by, (unsigned long)s->int_free,
        (unsigned long)s->int_min, (unsigned long)s->int_win_min, (unsigned long)s->int_largest,
        (unsigned long)s->psram_free, (unsigned long)s->waits, (unsigned long)s->answers,
        (unsigned long)s->wakes, (unsigned long)s->works, (unsigned long)s->conns,
        (unsigned long)s->skips, (unsigned long)s->errors, (unsigned long)s->closes,
        (unsigned long)(s->fps_x10 / 10), (unsigned long)(s->fps_x10 % 10),
        (long)s->last_site_ms, (long)s->last_work_ms);
    return clip(n, cap);
}

int orb_reach_core_event(char *out, size_t cap, const char *reason, int32_t site_ms,
                        int32_t work_ms, int work_status)
{
    if (!out || !cap) return 0;
    const int n = snprintf(out, cap, "WAKE1 ev=wake reason=%s site_ms=%ld work_ms=%ld work=%d",
                           (reason && reason[0]) ? reason : "-", (long)site_ms, (long)work_ms, work_status);
    return clip(n, cap);
}

int orb_reach_core_stop_event(char *out, size_t cap, const char *code)
{
    if (!out || !cap) return 0;
    char w[ORB_REACH_CODE_MAX + 1];
    if (!code || !orb_reach_core_code(code, strlen(code), w)) snprintf(w, sizeof w, "%s", ORB_REACH_CODE_DEFAULT);
    const int n = snprintf(out, cap, "WAKE1 ev=stop code=%s", w);
    return clip(n, cap);
}

int orb_reach_core_json(char *out, size_t cap, const orb_reach_stats_t *s)
{
    if (!out || !cap || !s) return 0;
    const int n = snprintf(out, cap,
        "\"wake\":{\"on\":%s,\"site\":%s,\"reach\":%s,\"state\":\"%s\",\"heldBy\":%lu,"
        "\"intFree\":%lu,\"intMin\":%lu,\"intWinMin\":%lu,\"largest\":%lu,\"psram\":%lu,"
        "\"waits\":%lu,\"rt\":%lu,\"wakes\":%lu,\"works\":%lu,\"conns\":%lu,\"skips\":%lu,"
        "\"errors\":%lu,\"closes\":%lu,\"fpsX10\":%lu,\"siteMs\":%ld,\"workMs\":%ld}",
        s->on ? "true" : "false", s->site ? "true" : "false", s->reach ? "true" : "false",
        s->state ? s->state : "?", (unsigned long)s->held_by, (unsigned long)s->int_free,
        (unsigned long)s->int_min, (unsigned long)s->int_win_min, (unsigned long)s->int_largest,
        (unsigned long)s->psram_free, (unsigned long)s->waits, (unsigned long)s->answers,
        (unsigned long)s->wakes, (unsigned long)s->works, (unsigned long)s->conns,
        (unsigned long)s->skips, (unsigned long)s->errors, (unsigned long)s->closes,
        (unsigned long)s->fps_x10, (long)s->last_site_ms, (long)s->last_work_ms);
    if (n < 0 || (size_t)n >= cap) { out[0] = '\0'; return 0; }   /* never a broken object */
    return n;
}
