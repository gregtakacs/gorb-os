/* Studio Mode's decisions — contract in orb_studio_core.h, design in orb-os-net
 * docs/specs/o3-delivery-design.md §3 and §9, as built in docs/specs/o3-delivery-firmware.md.
 * Pure C: tools/host_studio_test.py compiles it as is. */
#include "orb_studio_core.h"

#include <stdio.h>
#include <string.h>

#include "orb_claim_core.h"   /* SM: O1's origin grammar, which site B's origin must pass */
#include "orb_claim_words.h"  /* BF v1.9.1: the glass's words */
#include "orb_json.h"

_Static_assert(ORB_STUDIO_DNAME_RAW == ORB_JSON_STR_MAX, "a delivery's name is one orb_json string");

_Static_assert(ORB_STUDIO_MOVE_MAX == ORB_CLAIM_ORIGIN_MAX, "the move's origin is O1's bound");

/* ---- grammar ------------------------------------------------------------------------------ */

static bool is_lower_digit(char c) { return (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9'); }
static bool is_digit(char c) { return c >= '0' && c <= '9'; }

bool orb_studio_id_ok(const char *s)
{
    if (!s) return false;
    const size_t n = strlen(s);
    if (n == 0 || n > ORB_STUDIO_ID_MAX) return false;
    for (size_t i = 0; i < n; i++) {
        const char c = s[i];
        if (!((c >= 'A' && c <= 'Z') || is_lower_digit(c) || c == '-' || c == '_')) return false;
    }
    return true;
}

static bool lower_word_ok(const char *s, size_t max)
{
    if (!s) return false;
    const size_t n = strlen(s);
    if (n == 0 || n > max) return false;
    for (size_t i = 0; i < n; i++)
        if (!(is_lower_digit(s[i]) || s[i] == '-' || s[i] == '_')) return false;
    return true;
}

bool orb_studio_slug_ok(const char *s)     { return lower_word_ok(s, ORB_STUDIO_SLUG_MAX); }
bool orb_studio_theme_id_ok(const char *s) { return lower_word_ok(s, 64); }
static bool kind_ok(const char *s)         { return lower_word_ok(s, ORB_STUDIO_KIND_MAX); }

/* v?<maj>.<min>.<patch>, each 1-4 digits, at most ORB_STUDIO_VER_MAX bytes. */
bool orb_studio_version_ok(const char *s)
{
    if (!s || strlen(s) > ORB_STUDIO_VER_MAX) return false;
    const char *p = s + (*s == 'v');
    for (int part = 0; part < 3; part++) {
        int d = 0;
        while (is_digit(*p)) { p++; d++; }
        if (d < 1 || d > 4) return false;
        if (part < 2) {
            if (*p != '.') return false;
            p++;
        }
    }
    return *p == '\0';
}

/* v1.9.5 (A5): version_ok's grammar plus the build tail an installed app's header carries. */
bool orb_studio_app_stamp_ok(const char *s)
{
    if (!s || strlen(s) > ORB_STUDIO_STAMP_MAX) return false;
    const char *plus = strchr(s, '+');
    if (!plus) return orb_studio_version_ok(s);
    const size_t vn = (size_t)(plus - s);
    char ver[ORB_STUDIO_VER_MAX + 1];
    if (vn == 0 || vn > ORB_STUDIO_VER_MAX) return false;
    memcpy(ver, s, vn);
    ver[vn] = '\0';
    if (!orb_studio_version_ok(ver)) return false;
    const char *h = plus + 1;
    for (int i = 0; i < 7; i++)
        if (!((h[i] >= '0' && h[i] <= '9') || (h[i] >= 'a' && h[i] <= 'f'))) return false;
    return h[7] == '\0' || !strcmp(h + 7, "-dirty");
}

/* The O2 stamp grammar (orb-os-net src/lib/orbs.ts FIRMWARE_RE): v<1-2>.<1-2>.<1-2> digits,
 * an optional -prerelease of dot-separated [0-9A-Za-z-]+ parts, an optional +<7 hex>
 * with an optional -dirty; at most 31 bytes. */
static bool alnum_dash(char c) { return (c >= 'A' && c <= 'Z') || is_lower_digit(c) || c == '-'; }
static bool fw_ok(const char *s)
{
    if (!s || strlen(s) > ORB_STUDIO_FW_MAX || *s != 'v') return false;
    const char *p = s + 1;
    for (int part = 0; part < 3; part++) {
        int d = 0;
        while (is_digit(*p)) { p++; d++; }
        if (d < 1 || d > 2) return false;
        if (part < 2) {
            if (*p != '.') return false;
            p++;
        }
    }
    if (*p == '-') {
        p++;
        for (;;) {
            int k = 0;
            while (alnum_dash(*p)) { p++; k++; }
            if (k == 0) return false;
            if (*p != '.') break;
            p++;
        }
    }
    if (*p == '+') {
        p++;
        for (int i = 0; i < 7; i++, p++)
            if (!((*p >= '0' && *p <= '9') || (*p >= 'a' && *p <= 'f'))) return false;
        if (!strncmp(p, "-dirty", 6)) p += 6;
    }
    return *p == '\0';
}

static bool sha_ok(const char *s)
{
    if (!s || strlen(s) != 64) return false;
    for (int i = 0; i < 64; i++)
        if (!((s[i] >= '0' && s[i] <= '9') || (s[i] >= 'a' && s[i] <= 'f'))) return false;
    return true;
}

/* OM F1 (§3.1, F-D6): four decimal octets 0..255, no leading zeros, nothing after, and one
 * of the private ranges (10/8, 172.16/12, 192.168/16) or link-local (169.254/16). Manual
 * walk: sscanf's %hhu would swallow a leading zero and a trailing space both. */
bool orb_studio_core_private_ipv4(const char *s)
{
    if (!s) return false;
    unsigned v[4];
    const char *p = s;
    for (int part = 0; part < 4; part++) {
        if (!is_digit(*p)) return false;
        if (*p == '0' && is_digit(p[1])) return false;        /* a leading zero */
        unsigned x = 0;
        int n = 0;
        while (is_digit(*p)) {
            if (++n > 3) return false;                        /* over 255 anyway, stop early */
            x = x * 10u + (unsigned)(*p - '0');
            p++;
        }
        if (x > 255u) return false;
        v[part] = x;
        if (part < 3) {
            if (*p != '.') return false;
            p++;
        }
    }
    if (*p != '\0') return false;                             /* nothing after the fourth octet */
    if (v[0] == 10) return true;                              /* 10/8                           */
    if (v[0] == 172 && v[1] >= 16 && v[1] <= 31) return true; /* 172.16/12                      */
    if (v[0] == 192 && v[1] == 168) return true;              /* 192.168/16                     */
    if (v[0] == 169 && v[1] == 254) return true;              /* 169.254/16 link-local          */
    return false;                                             /* public or unusable: no lan   */
}

/* ---- the state machine (§9.2) ---------------------------------------------------------------- */

void orb_studio_sm_init(orb_studio_sm_t *sm)
{
    memset(sm, 0, sizeof *sm);
    sm->state = ORB_STUDIO_OFF;
}

bool orb_studio_sm_start(orb_studio_sm_t *sm, bool ask, int64_t now_us)
{
    if (sm->state != ORB_STUDIO_OFF) return false;
    const int why = sm->why;
    orb_studio_sm_init(sm);
    sm->why = why;
    sm->state = ORB_STUDIO_OPENING;
    sm->ask = ask;
    sm->idle_from_us = now_us;
    sm->next_us = now_us;
    return true;
}

bool orb_studio_sm_once(orb_studio_sm_t *sm)
{
    if (sm->state != ORB_STUDIO_OPENING) return false;
    sm->once = true;
    return true;
}

bool orb_studio_sm_idle_done(orb_studio_sm_t *sm)
{
    if (sm->state != ORB_STUDIO_POLLING || !sm->once || sm->updating) return false;
    orb_studio_sm_stop(sm, ORB_STUDIO_END_DONE);
    return true;
}

void orb_studio_sm_stop(orb_studio_sm_t *sm, int why)
{
    if (sm->state == ORB_STUDIO_OFF) return;
    sm->state = ORB_STUDIO_OFF;
    sm->why = why;
    sm->updating = false;
    sm->fails = 0;
    memset(sm->broken, 0, sizeof sm->broken);
}

static int64_t poll_due(int64_t now_us, uint32_t rnd)
{
    return now_us + (int64_t)(ORB_STUDIO_POLL_MS + rnd % (ORB_STUDIO_JITTER_MS + 1)) * 1000;
}

void orb_studio_sm_opened(orb_studio_sm_t *sm, int64_t now_us, uint32_t rnd)
{
    if (sm->state == ORB_STUDIO_OFF) return;
    sm->state = ORB_STUDIO_POLLING;
    sm->next_us = poll_due(now_us, rnd);
}

void orb_studio_sm_polled(orb_studio_sm_t *sm, int64_t now_us, uint32_t rnd)
{
    if (sm->state == ORB_STUDIO_OFF) return;
    sm->next_us = poll_due(now_us, rnd);
}

void orb_studio_sm_delivery(orb_studio_sm_t *sm, int64_t now_us)
{
    if (sm->state == ORB_STUDIO_OFF) return;
    sm->idle_from_us = now_us;
    if (sm->updating) sm->paused_us = now_us;
}

void orb_studio_sm_pause(orb_studio_sm_t *sm, int64_t now_us)
{
    if (sm->state == ORB_STUDIO_OFF || sm->updating) return;
    sm->updating = true;
    sm->paused_us = now_us;
}

void orb_studio_sm_resume(orb_studio_sm_t *sm, int64_t now_us)
{
    if (!sm->updating) return;
    sm->updating = false;
    if (now_us > sm->paused_us) sm->idle_from_us += now_us - sm->paused_us;  /* the pause is not idle */
}

bool orb_studio_sm_expire(orb_studio_sm_t *sm, int64_t now_us)
{
    if (sm->state == ORB_STUDIO_OFF || sm->updating) return false;
    if (now_us - sm->idle_from_us < ORB_STUDIO_IDLE_US) return false;
    orb_studio_sm_stop(sm, ORB_STUDIO_END_IDLE);
    return true;
}

int orb_studio_sm_left_s(const orb_studio_sm_t *sm, int64_t now_us)
{
    if (sm->state == ORB_STUDIO_OFF) return 0;
    const int64_t at = sm->updating ? sm->paused_us : now_us;
    const int64_t left = sm->idle_from_us + ORB_STUDIO_IDLE_US - at;
    return left > 0 ? (int)((left + 999999) / 1000000) : 0;
}

uint32_t orb_studio_sm_wait_ms(const orb_studio_sm_t *sm, int64_t now_us)
{
    if (sm->state == ORB_STUDIO_OFF || sm->next_us <= now_us) return 0;
    const int64_t ms = (sm->next_us - now_us + 999) / 1000;
    return ms > 0x7fffffff ? 0x7fffffffu : (uint32_t)ms;
}

/* ---- the judgement (§9.2, §9.3) --------------------------------------------------------------- */

uint32_t orb_studio_core_retry_ms(uint32_t retry_after_s, uint32_t rnd)
{
    uint32_t s = retry_after_s ? retry_after_s : ORB_STUDIO_RA_DEFAULT_S;
    if (s > ORB_STUDIO_RA_CAP_S) s = ORB_STUDIO_RA_CAP_S;
    const uint32_t base = s * 1000u;
    return base + (uint32_t)((uint64_t)base * (rnd % 2001u) / 10000u);   /* + 0..20.00 % */
}

int orb_studio_core_judge(orb_studio_sm_t *sm, bool transport_ok, int status,
                          uint32_t retry_after_s, uint32_t rnd, uint32_t *wait_ms)
{
    *wait_ms = 0;
    if (transport_ok && status == 401) {
        orb_studio_sm_stop(sm, ORB_STUDIO_END_UNLINKED);
        return ORB_STUDIO_V_UNLINK;
    }
    if (transport_ok && (status == 429 || status == 503)) {
        *wait_ms = orb_studio_core_retry_ms(retry_after_s, rnd);
        return ORB_STUDIO_V_AGAIN;
    }
    const bool failed = !transport_ok || status < 200 || (status >= 300 && status < 400) ||
                        status >= 500;
    if (!failed) {
        sm->fails = 0;
        return ORB_STUDIO_V_ANSWER;
    }
    /* The run: the call at its usual moment failed (the poll 15 s on), then 30 s, then 60 s
     * later; the third failure in a row ends the session. */
    sm->fails++;
    if (sm->fails >= ORB_STUDIO_FAILS_END) {
        orb_studio_sm_stop(sm, ORB_STUDIO_END_NETWORK);
        return ORB_STUDIO_V_END;
    }
    *wait_ms = sm->fails == 1 ? 30000u : 60000u;
    return ORB_STUDIO_V_AGAIN;
}

bool orb_studio_core_fetch_broke(orb_studio_sm_t *sm, const char *id)
{
    if (!id) return false;
    int free_slot = -1;
    for (int i = 0; i < ORB_STUDIO_DELIV_MAX; i++) {
        if (!strcmp(sm->broken[i], id)) {
            sm->broken[i][0] = '\0';          /* the second break: report it, forget it */
            return false;
        }
        if (free_slot < 0 && !sm->broken[i][0]) free_slot = i;
    }
    if (free_slot < 0) free_slot = 0;          /* a full table forgets its oldest */
    snprintf(sm->broken[free_slot], sizeof sm->broken[free_slot], "%s", id);
    return true;
}

void orb_studio_core_fetch_done(orb_studio_sm_t *sm, const char *id)
{
    if (!id) return;
    for (int i = 0; i < ORB_STUDIO_DELIV_MAX; i++)
        if (!strcmp(sm->broken[i], id)) sm->broken[i][0] = '\0';
}

/* ---- reading an answer ---------------------------------------------------------------------- */

/* "\u0000" anywhere: orb_json would hand back a string that strlen cuts short, so a checked
 * id could be shorter than what the site sent (O1's rule). */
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

/* The document opens one object, within the read cap, with no NUL escape. */
static bool doc_begin(orb_json_t *j, const char *body, size_t len, bool over)
{
    orb_json_tok_t t;
    if (over || !body || len == 0 || len > ORB_STUDIO_ANSWER_MAX || has_nul_escape(body, len))
        return false;
    orb_json_begin(j, body, len);
    return orb_json_next(j, &t) == ORB_JSON_OBJ && t.depth == 0;
}

/* The member just read is unknown: a container is skipped whole. */
static bool skip_value(orb_json_t *j, int32_t r)
{
    if (r == ORB_JSON_OBJ || r == ORB_JSON_ARR) return orb_json_skip(j) != ORB_JSON_ERROR;
    return true;
}

/* A string member's value: whole (not cut), into out. */
static bool take_str(const orb_json_tok_t *t, int32_t r, char *out, size_t cap)
{
    if (r != ORB_JSON_STR || t->str_trunc) return false;
    const size_t n = strlen(t->str);
    if (n + 1 > cap) return false;
    memcpy(out, t->str, n + 1);
    return true;
}

/* A whole number in 1..max. */
static bool take_size(const orb_json_tok_t *t, int32_t r, uint32_t max, uint32_t *out)
{
    if (r != ORB_JSON_NUM || !(t->num >= 1.0) || t->num > (double)max) return false;
    const uint32_t v = (uint32_t)t->num;
    if ((double)v != t->num) return false;
    *out = v;
    return true;
}

static bool key_is(const orb_json_tok_t *t, const char *k) { return !t->key_trunc && !strcmp(t->key, k); }

/* Each known key of one object at most once: bit i of *seen is names[i]. */
static bool once(unsigned *seen, unsigned bit)
{
    if (*seen & bit) return false;
    *seen |= bit;
    return true;
}

/* ---- M1f: a licence's base64url, longer than orb_json keeps a string -------------------------
 *
 * The JSON reader keeps at most ORB_JSON_STR_MAX bytes of a string; a licence is up to 200. The
 * string just read ends at j->p - 1 (its closing quote), and base64url holds no quote and no
 * backslash, so walking back over the alphabet from there meets the opening quote exactly when
 * the value was plain base64url. Anything else (an escape, another character) stops the walk
 * on a byte that is not the quote, and the value is refused. The walk never passes the opening
 * quote, which the reader already found inside the buffer. */
static bool b64url_char(char c)
{
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' || c == '_';
}

static bool take_b64_long(const orb_json_t *j, int32_t r, char *out, size_t cap)
{
    if (r != ORB_JSON_STR || !j->p) return false;
    const char *e = j->p - 1;                    /* the closing quote */
    if (*e != '"') return false;
    const char *s = e;
    size_t n = 0;
    while (b64url_char(s[-1])) {
        s--;
        if (++n > ORB_STUDIO_LIC_TEXT_MAX) return false;
    }
    if (s[-1] != '"' || n == 0 || n + 1 > cap) return false;
    memcpy(out, s, n);
    out[n] = '\0';
    return true;
}

/* ---- the work answer (§3.2, §9.4 step 1) ----------------------------------------------------- */

/* The §3.2 kind keys, as bit i of the `seen` mask a delivery's members set: the five a
 * theme needs, the two only an app carries (slug, release), firmware's stamp, plus name. */
#define K_ID      1u
#define K_KIND    2u
#define K_SIZE    4u
#define K_SHA     8u
#define K_OVER   16u
#define K_NAME   32u
#define K_SLUG   64u
#define K_VERSION 128u
#define K_REL    256u
#define K_KNOWN (K_ID | K_KIND | K_SIZE | K_SHA | K_OVER | K_NAME | K_SLUG | K_VERSION | K_REL)

/* One delivery object, opened at depth d (its members at d + 1). OM F1 (§3.2): `kind`
 * decides the required keys; theme_max, app_max and fw_max are the size ceilings of the
 * three kinds' doors. A hard fault (id or kind off grammar, or either of them twice, or
 * more than one kind) means the whole answer is broken; a soft fault (a member of a
 * known kind off its own grammar) is only decided once `kind` is known, so an item of an
 * unknown kind - whose other keys are skipped whole - can carry a malformed one. */
static bool read_delivery(orb_json_t *j, int d, uint32_t theme_max, uint32_t app_max,
                          uint32_t fw_max, orb_studio_delivery_t *o)
{
    unsigned seen = 0;
    bool dup_soft = false;                  /* a non-(id|kind) known key, twice */
    bool lic_seen = false;                   /* M1f: a licence came (kept only once, and good) */
    bool appr_seen = false;                   /* D53: an approved key came (kept only once, and true) */
    bool soft = false;                       /* a known member off grammar */
    double size_raw = 0;                     /* size checked against the kind's max at the end */
    bool over_raw = false;
    orb_json_tok_t t;
    memset(o, 0, sizeof *o);
    for (;;) {
        const int32_t r = orb_json_next(j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_OBJ_END && t.depth == d) break;
        if (key_is(&t, "id")) {                   /* required for every kind, always checked */
            if (!once(&seen, K_ID) || !take_str(&t, r, o->id, sizeof o->id) || !orb_studio_id_ok(o->id))
                return false;
        } else if (key_is(&t, "kind")) {          /* required, and it decides the rest */
            if (!once(&seen, K_KIND) || !take_str(&t, r, o->kind, sizeof o->kind) || !kind_ok(o->kind))
                return false;
            o->k = !strcmp(o->kind, "theme") ? ORB_STUDIO_K_THEME
                 : !strcmp(o->kind, "app") ? ORB_STUDIO_K_APP
                 : !strcmp(o->kind, "firmware") ? ORB_STUDIO_K_FIRMWARE
                 : ORB_STUDIO_K_OTHER;
        } else if (key_is(&t, "name")) {
            /* BF7: optional and only ever shown, so a bad one costs the name, never the item:
             * anything but one whole string of 1..95 bytes is dropped, and so is a name sent
             * twice (which one would the glass believe?). Allowed on any known kind. */
            if (!skip_value(j, r)) return false;
            const bool first = !(seen & K_NAME);
            seen |= K_NAME;
            o->has_name = first && r == ORB_JSON_STR && !t.str_trunc && t.str[0];
            if (o->has_name) memcpy(o->name, t.str, strlen(t.str) + 1);
            else o->name[0] = '\0';
        } else if (key_is(&t, "licence")) {
            /* M1f: optional, as the name is: a bad one or a second one costs the licence,
             * never the item (the install then says why). Only an app item keeps it. */
            const bool first = !lic_seen;
            lic_seen = true;
            o->has_licence = first && take_b64_long(j, r, o->licence, sizeof o->licence);
            if (!o->has_licence) o->licence[0] = '\0';
            if (!skip_value(j, r)) return false;
        } else if (key_is(&t, "approved")) {
            /* D53 (app-platform-plan §0.17): the owner's approval, untrusted input read like the
             * licence: before the unknown-kind skip and for every kind. Only a lone literal JSON
             * true counts; a second approved key (whatever either value) or any other value costs
             * the approval, never the item. A container value is skipped whole. It sets no seen
             * bit, so it is never a foreign key that breaks a known kind's answer. */
            const bool first = !appr_seen;
            appr_seen = true;
            o->approved = first && r == ORB_JSON_TRUE;
            if (!skip_value(j, r)) return false;
        } else if ((seen & K_KIND) && o->k == ORB_STUDIO_K_OTHER) {
            if (!skip_value(j, r)) return false;  /* an unknown kind: everything else skipped */
        } else if (key_is(&t, "size")) {          /* a number kept raw, its door named by kind */
            if (!once(&seen, K_SIZE)) { dup_soft = true; }
            else if (r != ORB_JSON_NUM) soft = true;
            else size_raw = t.num;
        } else if (key_is(&t, "overwrite")) {
            if (!once(&seen, K_OVER)) dup_soft = true;
            else if (r != ORB_JSON_TRUE && r != ORB_JSON_FALSE) soft = true;
            else over_raw = r == ORB_JSON_TRUE;
        } else if (key_is(&t, "sha256")) {
            if (!once(&seen, K_SHA)) dup_soft = true;
            else if (!take_str(&t, r, o->sha256, sizeof o->sha256) || !sha_ok(o->sha256)) soft = true;
        } else if (key_is(&t, "slug")) {
            if (!once(&seen, K_SLUG)) dup_soft = true;
            else if (!take_str(&t, r, o->slug, sizeof o->slug) || !orb_studio_slug_ok(o->slug))
                soft = true;
        } else if (key_is(&t, "version")) {
            if (!once(&seen, K_VERSION)) dup_soft = true;
            else if (!take_str(&t, r, o->version, sizeof o->version)) soft = true;
        } else if (key_is(&t, "release")) {
            if (!once(&seen, K_REL)) dup_soft = true;
            else if (!take_str(&t, r, o->release, sizeof o->release) || !orb_studio_id_ok(o->release))
                soft = true;
        } else if (!skip_value(j, r)) {
            return false;                         /* unknown member: skipped, stays uncounted */
        }
    }
    /* id and kind are required whatever the kind is; their absence breaks the whole answer. */
    if ((seen & K_ID) == 0 || (seen & K_KIND) == 0) return false;
    if (o->k == ORB_STUDIO_K_OTHER) {             /* kept, never fetched, other keys ignored */
        o->takeable = false;
        o->approved = false;                     /* D53: an untakeable item is never approved */
        return true;
    }
    /* A known kind: any soft fault, a doubled member, a foreign key or a missing one, is whole-
     * answer broken. required is the must-appear set, allowed the set that may appear at all. */
    unsigned required, allowed;
    uint32_t max;
    if (o->k == ORB_STUDIO_K_THEME) {
        required = K_ID | K_KIND | K_SIZE | K_SHA | K_OVER; max = theme_max;
    } else if (o->k == ORB_STUDIO_K_APP) {
        required = K_ID | K_KIND | K_SLUG | K_VERSION | K_SIZE | K_SHA | K_REL; max = app_max;
    } else {
        required = K_ID | K_KIND | K_VERSION | K_SIZE | K_SHA; max = fw_max;
    }
    allowed = required | K_NAME;                  /* an app or firmware may carry the name too */
    if (soft || dup_soft || (seen & ~allowed) || (seen & required) != required) return false;
    if (o->k == ORB_STUDIO_K_APP && !orb_studio_version_ok(o->version)) return false;
    if (o->k == ORB_STUDIO_K_FIRMWARE && !fw_ok(o->version)) return false;
    if (!(size_raw >= 1.0) || size_raw > (double)max) return false;
    const uint32_t sz = (uint32_t)size_raw;
    if ((double)sz != size_raw) return false;
    o->size = sz;
    o->overwrite = over_raw;
    o->takeable = true;
    if (o->k != ORB_STUDIO_K_APP) { o->has_licence = false; o->licence[0] = '\0'; }
    if (o->k != ORB_STUDIO_K_APP && o->k != ORB_STUDIO_K_FIRMWARE) o->approved = false;  /* D53: only an app or firmware keeps it */
    return true;
}

int orb_studio_core_work(const char *body, size_t len, bool over, uint32_t theme_max,
                         uint32_t app_max, uint32_t fw_max, orb_studio_work_t *w)
{
    orb_json_t j;
    orb_json_tok_t t;
    unsigned seen = 0;
    bool end = false;
    memset(w, 0, sizeof *w);
    if (!doc_begin(&j, body, len, over)) return ORB_STUDIO_A_BAD;
    for (;;) {
        const int32_t r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) goto bad;
        if (r == ORB_JSON_OBJ_END && t.depth == 0) break;
        if (key_is(&t, "end")) {
            if (!once(&seen, 1) || (r != ORB_JSON_TRUE && r != ORB_JSON_FALSE)) goto bad;
            end = r == ORB_JSON_TRUE;
        } else if (key_is(&t, "deliveries")) {
            if (!once(&seen, 2) || r != ORB_JSON_ARR) goto bad;
            for (;;) {
                const int32_t q = orb_json_next(&j, &t);
                if (q == ORB_JSON_ARR_END && t.depth == 1) break;
                if (q != ORB_JSON_OBJ || w->n >= ORB_STUDIO_DELIV_MAX) goto bad;
                if (!read_delivery(&j, 2, theme_max, app_max, fw_max, &w->d[w->n])) goto bad;
                for (int k = 0; k < w->n; k++)             /* one id twice: which one wins? */
                    if (!strcmp(w->d[k].id, w->d[w->n].id)) goto bad;
                w->n++;
            }
        } else if (key_is(&t, "name")) {
            /* B11: the site's name for the orb; one that breaks the grammar is left out */
            if (!once(&seen, 4) || !skip_value(&j, r)) goto bad;
            if (r == ORB_JSON_STR && !t.str_trunc && orb_studio_core_name_ok(t.str)) {
                memcpy(w->name, t.str, strlen(t.str) + 1);
                w->has_name = true;
            }
        } else if (key_is(&t, "move")) {
            /* SM: site A's order to move; one that breaks the grammar is left out, and the
             * answer goes on being the answer it was (docs/specs/sm-site-move-firmware.md §1) */
            if (!once(&seen, 8) || !skip_value(&j, r)) goto bad;
            if (r == ORB_JSON_STR && !t.str_trunc && orb_studio_core_move_ok(t.str)) {
                memcpy(w->move, t.str, strlen(t.str) + 1);
                w->has_move = true;
            }
        } else if (!skip_value(&j, r)) {
            goto bad;
        }
    }
    if (!tail_clean(&j)) goto bad;
    if (end) {
        memset(w, 0, sizeof *w);
        return ORB_STUDIO_A_END;
    }
    return ORB_STUDIO_A_WORK;
bad:
    memset(w, 0, sizeof *w);
    return ORB_STUDIO_A_BAD;
}

/* D53 (app-platform-plan §0.17): the reader already forced `approved` false for every kind
 * that is not app or firmware, so this reads the field directly; a NULL has no approval. */
bool orb_studio_core_work_approved(const orb_studio_delivery_t *dv)
{
    if (!dv) return false;
    return dv->approved && (dv->k == ORB_STUDIO_K_APP || dv->k == ORB_STUDIO_K_FIRMWARE);
}

/* D53: the restart notice's answer, read. `answer` is an orb_confirm_t value as an int: 1 YES
 * (a press) and 3 TIMEOUT (nobody turned) both let the restart go on; 2 NO (a turn or a long
 * press) declines it; 4 BUSY and 5 BAD, and every other value, defer it to the next session. */
int orb_studio_core_notice_verdict(int answer)
{
    if (answer == 1 || answer == 3) return ORB_STUDIO_NOTICE_GO;      /* ORB_CONFIRM_YES / _TIMEOUT */
    if (answer == 2) return ORB_STUDIO_NOTICE_DECLINE;               /* ORB_CONFIRM_NO */
    return ORB_STUDIO_NOTICE_DEFER;                                  /* BUSY, BAD, or anything else */
}

/* ---- the session and check-in answers (§3.1, §3.6) -------------------------------------------- */

/* updates.firmware: null, or {version, cable[, size, sha256]}. Opened at depth d. OM F1
 * (§3.2): `cable: false` with a size (1..ORB_STUDIO_FW_IMG_MAX) and a valid sha256 is a
 * fetchable offer (fw_cable false, fw_size, fw_sha256); anything short of that reads as the
 * cable-only announcement it was - fw_cable true, rest of the answer unchanged. */
static bool read_fw(orb_json_t *j, int d, orb_studio_updates_t *u)
{
    unsigned seen = 0;
    bool cable_false = false;
    bool size_ok = false;
    bool sha_good = false;
    orb_json_tok_t t;
    for (;;) {
        const int32_t r = orb_json_next(j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_OBJ_END && t.depth == d) break;
        if (key_is(&t, "version")) {
            if (!once(&seen, 1) || !take_str(&t, r, u->fw_version, sizeof u->fw_version) ||
                !fw_ok(u->fw_version))
                return false;
        } else if (key_is(&t, "cable")) {
            if (!once(&seen, 2) || (r != ORB_JSON_TRUE && r != ORB_JSON_FALSE)) return false;
            cable_false = r == ORB_JSON_FALSE;
        } else if (key_is(&t, "size")) {
            uint32_t sz;
            if (!once(&seen, 4)) return false;
            size_ok = take_size(&t, r, ORB_STUDIO_FW_IMG_MAX, &sz);
            if (size_ok) u->fw_size = sz;
        } else if (key_is(&t, "sha256")) {
            if (!once(&seen, 8)) return false;
            sha_good = take_str(&t, r, u->fw_sha256, sizeof u->fw_sha256) && sha_ok(u->fw_sha256);
        } else if (!skip_value(j, r)) {
            return false;
        }
    }
    if (!(seen & 1)) return false;
    /* Only a complete `cable: false` offer is fetchable; the rest is the cable's. */
    u->fw_cable = !(cable_false && size_ok && sha_good);
    if (u->fw_cable) { u->fw_size = 0; u->fw_sha256[0] = '\0'; }
    u->fw = true;
    return true;
}

/* One app update. A session's carries id, size and sha256 (it is fetched); a check-in's
 * only slug and version (a notice). */
static bool read_app(orb_json_t *j, int d, bool notice, uint32_t app_max, orb_studio_app_upd_t *o)
{
    unsigned seen = 0;
    orb_json_tok_t t;
    memset(o, 0, sizeof *o);
    for (;;) {
        const int32_t r = orb_json_next(j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_OBJ_END && t.depth == d) break;
        if (key_is(&t, "slug")) {
            if (!once(&seen, 1) || !take_str(&t, r, o->slug, sizeof o->slug) || !orb_studio_slug_ok(o->slug))
                return false;
        } else if (key_is(&t, "version")) {
            if (!once(&seen, 2) || !take_str(&t, r, o->version, sizeof o->version) ||
                !orb_studio_version_ok(o->version))
                return false;
        } else if (!notice && key_is(&t, "id")) {
            if (!once(&seen, 4) || !take_str(&t, r, o->id, sizeof o->id) || !orb_studio_id_ok(o->id))
                return false;
        } else if (!notice && key_is(&t, "size")) {
            if (!once(&seen, 8) || !take_size(&t, r, app_max, &o->size)) return false;
        } else if (!notice && key_is(&t, "sha256")) {
            if (!once(&seen, 16) || !take_str(&t, r, o->sha256, sizeof o->sha256) || !sha_ok(o->sha256))
                return false;
        } else if (!skip_value(j, r)) {
            return false;
        }
    }
    return seen == (notice ? 3u : 31u);
}

/* The "updates" object, opened at depth 1 (members at 2). */
static bool read_updates(orb_json_t *j, bool notice, uint32_t app_max, orb_studio_updates_t *u)
{
    unsigned seen = 0;
    orb_json_tok_t t;
    for (;;) {
        const int32_t r = orb_json_next(j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_OBJ_END && t.depth == 1) break;
        if (key_is(&t, "firmware")) {
            if (!once(&seen, 1)) return false;
            if (r == ORB_JSON_NULL) continue;
            if (r != ORB_JSON_OBJ || !read_fw(j, 2, u)) return false;
        } else if (key_is(&t, "apps")) {
            if (!once(&seen, 2) || r != ORB_JSON_ARR) return false;
            for (;;) {
                const int32_t q = orb_json_next(j, &t);
                if (q == ORB_JSON_ARR_END && t.depth == 2) break;
                if (q != ORB_JSON_OBJ || u->n >= ORB_STUDIO_UPD_MAX) return false;
                if (!read_app(j, 3, notice, app_max, &u->a[u->n])) return false;
                for (int k = 0; k < u->n; k++)               /* one app offered twice */
                    if (!strcmp(u->a[k].slug, u->a[u->n].slug) ||
                        (!notice && !strcmp(u->a[k].id, u->a[u->n].id)))
                        return false;
                u->n++;
            }
        } else if (!skip_value(j, r)) {
            return false;
        }
    }
    return true;
}

/* ---- B8: the seed, read as a document of its own ------------------------------------------- */

/* seed.app or seed.theme, opened at depth d: every field once, each required. */
static bool read_seed_part(orb_json_t *j, int d, bool app, uint32_t max, orb_studio_seed_t *s)
{
    unsigned seen = 0;
    orb_json_tok_t t;
    char slug[ORB_STUDIO_SLUG_MAX + 1] = "";
    for (;;) {
        const int32_t r = orb_json_next(j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_OBJ_END && t.depth == d) break;
        if (app && key_is(&t, "slug")) {
            if (!once(&seen, 1) || !take_str(&t, r, slug, sizeof slug)) return false;
        } else if (app && key_is(&t, "version")) {
            if (!once(&seen, 2) || !take_str(&t, r, s->app_version, sizeof s->app_version) ||
                !orb_studio_version_ok(s->app_version))
                return false;
        } else if (!app && key_is(&t, "name")) {
            if (!once(&seen, 2) || !take_str(&t, r, s->theme_name, sizeof s->theme_name) ||
                !s->theme_name[0])
                return false;
            for (const char *c = s->theme_name; *c; c++)
                if ((unsigned char)*c < 0x20 || *c == 0x7f) return false;
        } else if (key_is(&t, "size")) {
            if (!once(&seen, 4) || !take_size(&t, r, max, app ? &s->app_size : &s->theme_size)) return false;
        } else if (key_is(&t, "sha256")) {
            char *sha = app ? s->app_sha256 : s->theme_sha256;
            if (!once(&seen, 8) || !take_str(&t, r, sha, 65) || !sha_ok(sha)) return false;
        } else if (!skip_value(j, r)) {
            return false;
        }
    }
    if (app) return seen == 15u && !strcmp(slug, "clock");   /* the seed is the clock, only */
    return seen == 14u;
}

/* v1916 (app-platform-plan §72): the seed's list of default apps, in order. A slug's index here
 * is its bit in the resume mark; no other slug is ever seeded. */
int orb_studio_core_seed_app_index(const char *slug)
{
    static const char *const kSlugs[ORB_STUDIO_SEED_APPS_MAX] = { "clock", "news", "flights" };
    if (!slug) return -1;
    for (int i = 0; i < ORB_STUDIO_SEED_APPS_MAX; i++)
        if (!strcmp(slug, kSlugs[i])) return i;
    return -1;
}

/* The legacy pair as apps[] (v1916): the list IS the pair, apps[0] the clock. Every seed answers
 * with apps[]; a seed whose apps half fails any rule answers with this, full false. */
static void seed_pair_fill(orb_studio_seed_t *s)
{
    memset(s->apps, 0, sizeof s->apps);
    orb_studio_seed_app_t *a = &s->apps[0];
    s->full = false;
    s->n_apps = 1;
    memcpy(a->slug, "clock", 6);
    memcpy(a->version, s->app_version, sizeof s->app_version);
    a->size = s->app_size;
    memcpy(a->sha256, s->app_sha256, 65);
    if (s->theme) {
        a->n_themes = 1;
        memcpy(a->themes[0].name, s->theme_name, sizeof s->theme_name);
        a->themes[0].size = s->theme_size;
        memcpy(a->themes[0].sha256, s->theme_sha256, 65);
    }
}

/* One themes[] entry of seed.apps, opened at depth d: name, size, sha256, each once - the same
 * fields and rules as the seed.theme part's, size against the store door's ceiling. */
static bool read_seed_theme_file(orb_json_t *j, int d, uint32_t max, orb_studio_seed_file_t *f)
{
    unsigned seen = 0;
    orb_json_tok_t t;
    for (;;) {
        const int32_t r = orb_json_next(j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_OBJ_END && t.depth == d) break;
        if (key_is(&t, "name")) {
            if (!once(&seen, 2) || !take_str(&t, r, f->name, sizeof f->name) || !f->name[0])
                return false;
            for (const char *c = f->name; *c; c++)
                if ((unsigned char)*c < 0x20 || *c == 0x7f) return false;
        } else if (key_is(&t, "size")) {
            if (!once(&seen, 4) || !take_size(&t, r, max, &f->size)) return false;
        } else if (key_is(&t, "sha256")) {
            if (!once(&seen, 8) || !take_str(&t, r, f->sha256, sizeof f->sha256) || !sha_ok(f->sha256))
                return false;
        } else if (!skip_value(j, r)) {
            return false;
        }
    }
    return seen == 14u;                     /* the name, the size and the hash, each once */
}

/* One apps[] entry: an object with slug, version, size, sha256 and themes, each once (seen's
 * bits 1, 2, 4, 8, 16). A slug off the three is a defect. */
static bool read_seed_apps_entry(orb_json_t *j, int d, uint32_t app_max, uint32_t theme_max,
                                 orb_studio_seed_app_t *a)
{
    unsigned seen = 0;
    orb_json_tok_t t;
    for (;;) {
        const int32_t r = orb_json_next(j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_OBJ_END && t.depth == d) break;
        if (key_is(&t, "slug")) {
            if (!once(&seen, 1) || !take_str(&t, r, a->slug, sizeof a->slug) ||
                orb_studio_core_seed_app_index(a->slug) < 0)
                return false;
        } else if (key_is(&t, "version")) {
            if (!once(&seen, 2) || !take_str(&t, r, a->version, sizeof a->version) ||
                !orb_studio_version_ok(a->version))
                return false;
        } else if (key_is(&t, "size")) {
            if (!once(&seen, 4) || !take_size(&t, r, app_max, &a->size)) return false;
        } else if (key_is(&t, "sha256")) {
            if (!once(&seen, 8) || !take_str(&t, r, a->sha256, sizeof a->sha256) || !sha_ok(a->sha256))
                return false;
        } else if (key_is(&t, "themes")) {
            if (!once(&seen, 16)) return false;                 /* required, and an array */
            if (r != ORB_JSON_ARR) return false;
            for (;;) {
                const int32_t q = orb_json_next(j, &t);
                if (q == ORB_JSON_ARR_END && t.depth == d + 1) break;
                if (q != ORB_JSON_OBJ || a->n_themes >= ORB_STUDIO_SEED_THEMES_MAX) return false;
                if (!read_seed_theme_file(j, d + 2, theme_max, &a->themes[a->n_themes])) return false;
                a->n_themes++;
            }
        } else if (!skip_value(j, r)) {
            return false;
        }
    }
    return seen == 31u;
}

/* No file hash twice, across the whole list read so far. */
static bool seed_sha_seen(const orb_studio_seed_t *s, const orb_studio_seed_app_t *a)
{
    for (int k = 0; k < s->n_apps; k++) {
        if (!strcmp(s->apps[k].sha256, a->sha256)) return true;
        for (int t = 0; t < s->apps[k].n_themes; t++)
            if (!strcmp(s->apps[k].themes[t].sha256, a->sha256)) return true;
    }
    for (int t = 0; t < a->n_themes; t++) {
        if (!strcmp(a->sha256, a->themes[t].sha256)) return true;
        for (int u = 0; u < t; u++)
            if (!strcmp(a->themes[t].sha256, a->themes[u].sha256)) return true;
    }
    return false;
}

/* seed.apps (v1916): the array of app manifests, its own captured text. True with s->apps
 * filled and s->full set; false on any defect, which drops apps alone - the caller keeps the
 * pair. The entry reader writes straight into s->apps: pair_fill clears what a half-read left. */
static bool read_seed_apps(const char *b, size_t n, uint32_t app_max, uint32_t theme_max,
                           orb_studio_seed_t *s)
{
    orb_json_t j;
    orb_json_tok_t t;
    orb_json_begin(&j, b, n);
    if (orb_json_next(&j, &t) != ORB_JSON_ARR || t.depth != 0) return false;
    for (;;) {
        const int32_t r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_ARR_END && t.depth == 0) break;
        if (r != ORB_JSON_OBJ || s->n_apps >= ORB_STUDIO_SEED_APPS_MAX) return false;
        orb_studio_seed_app_t *a = &s->apps[s->n_apps];
        memset(a, 0, sizeof *a);
        if (!read_seed_apps_entry(&j, 1, app_max, theme_max, a)) return false;
        for (int k = 0; k < s->n_apps; k++)            /* one app offered twice */
            if (!strcmp(s->apps[k].slug, a->slug)) return false;
        if (seed_sha_seen(s, a)) return false;         /* one file hash twice */
        s->n_apps++;
    }
    if (!tail_clean(&j) || s->n_apps < 1) return false;
    /* Cross-rules with the pair: apps[0] is the clock and must say what seed.app and seed.theme
     * said; a theme the pair has is the clock's themes[0], and the clock brings no other theme
     * when the pair has none (the site's V16 answers agree, or apps is not trusted). */
    const orb_studio_seed_app_t *clk = &s->apps[0];
    if (strcmp(clk->slug, "clock") || strcmp(clk->version, s->app_version) ||
        clk->size != s->app_size || strcmp(clk->sha256, s->app_sha256))
        return false;
    if (s->theme != (clk->n_themes > 0)) return false;
    if (s->theme && (strcmp(clk->themes[0].name, s->theme_name) ||
                     clk->themes[0].size != s->theme_size ||
                     strcmp(clk->themes[0].sha256, s->theme_sha256)))
        return false;
    s->full = true;
    return true;
}

/* The seed object's own text (one object, already skipped whole by the answer's reader). */
static bool read_seed(const char *b, size_t n, uint32_t app_max, uint32_t theme_max, orb_studio_seed_t *s)
{
    orb_json_t j;
    orb_json_tok_t t;
    unsigned seen = 0;
    const char *apps_at = NULL;
    size_t apps_n = 0;
    bool apps_twice = false;
    memset(s, 0, sizeof *s);
    orb_json_begin(&j, b, n);
    if (orb_json_next(&j, &t) != ORB_JSON_OBJ || t.depth != 0) return false;
    for (;;) {
        const int32_t r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_OBJ_END && t.depth == 0) break;
        if (key_is(&t, "app")) {
            if (!once(&seen, 1) || r != ORB_JSON_OBJ || !read_seed_part(&j, 1, true, app_max, s)) return false;
        } else if (key_is(&t, "theme")) {
            if (!once(&seen, 2)) return false;
            if (r == ORB_JSON_NULL) continue;
            if (r != ORB_JSON_OBJ || !read_seed_part(&j, 1, false, theme_max, s)) return false;
            s->theme = true;
        } else if (key_is(&t, "apps")) {              /* v1916: read alone after, like the answer's seed */
            /* Skipped whole here: a broken apps half drops apps alone (the pair answer stands).
             * A second apps drops both. 'apps: null' is no apps. */
            if (seen & 8) apps_twice = true;
            seen |= 8;
            const char *at = j.p;                     /* the opening bracket, behind any blanks */
            while (r == ORB_JSON_ARR && at > b && *at != '[') at--;
            if (!skip_value(&j, r)) return false;
            if (r == ORB_JSON_ARR && at >= b && *at == '[') {
                apps_at = at;
                apps_n = (size_t)(j.p - at);
            }
        } else if (!skip_value(&j, r)) {
            return false;
        }
    }
    if (!(seen & 1) || !tail_clean(&j)) return false;
    s->on = true;
    if (!(apps_at && !apps_twice && read_seed_apps(apps_at, apps_n, app_max, theme_max, s))) seed_pair_fill(s);
    return true;
}

/* B11: "orb": {"name": …}, opened at depth 1. A name that breaks the grammar is left out. */
/* M1f: the `licences` object, as a document of its own: at most ORB_STUDIO_LIC_MAX members, each
 * a slug (the slug grammar) naming one licence string or null, no slug twice. Anything else
 * breaks the object, and the caller drops the licences alone. */
static bool read_licences(const char *b, size_t n, orb_studio_updates_t *u)
{
    orb_json_t j;
    orb_json_tok_t t;
    if (!doc_begin(&j, b, n, false)) return false;
    for (;;) {
        const int32_t r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_OBJ_END && t.depth == 0) break;
        if (t.key_trunc || !orb_studio_slug_ok(t.key) || u->n_lic >= ORB_STUDIO_LIC_MAX) return false;
        for (int k = 0; k < u->n_lic; k++)
            if (!strcmp(u->lic[k].slug, t.key)) return false;
        if (r == ORB_JSON_NULL) {
            u->lic[u->n_lic].withdrawn = true;
        } else if (!take_b64_long(&j, r, u->lic[u->n_lic].text, sizeof u->lic[u->n_lic].text)) {
            return false;
        }
        memcpy(u->lic[u->n_lic].slug, t.key, strlen(t.key) + 1);
        u->n_lic++;
    }
    if (!tail_clean(&j)) return false;
    u->has_licences = true;
    return true;
}

/* D54 (plan §0.18): the answer's `accepts` — the site's list of wire keys it reads. At most 8
 * entries of 1..32 bytes, each one string; `themeApp` among them says the bodies may name the app
 * of every theme. Read as a document of its own, exactly like the licences: anything else (not an
 * array, one entry too many, a non-string, an empty or over-long entry, a nested value, the key
 * twice) costs the flag alone — the answer stands as if the key had never come. Unknown words are
 * ignored: a site that accepts other things is not a broken site. */
#define ORB_STUDIO_ACCEPTS_MAX 8
#define ORB_STUDIO_ACCEPT_WORD 32

static bool read_accepts(const char *b, size_t n, bool *theme_app)
{
    orb_json_t j;
    orb_json_tok_t t;
    orb_json_begin(&j, b, n);
    if (orb_json_next(&j, &t) != ORB_JSON_ARR || t.depth != 0) return false;
    int items = 0;
    bool hit = false;
    for (;;) {
        const int32_t r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_ARR_END && t.depth == 0) break;
        if (r != ORB_JSON_STR) return false;          /* a number, a nested value, a bool */
        if (++items > ORB_STUDIO_ACCEPTS_MAX) return false;
        if (t.str_trunc) return false;
        const size_t k = strlen(t.str);
        if (k < 1 || k > ORB_STUDIO_ACCEPT_WORD) return false;
        if (!strcmp(t.str, "themeApp")) hit = true;
    }
    if (!tail_clean(&j)) return false;
    *theme_app = hit;
    return true;
}

static bool read_orb(orb_json_t *j, char *name, bool *has)
{
    unsigned seen = 0;
    orb_json_tok_t t;
    for (;;) {
        const int32_t r = orb_json_next(j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_OBJ_END && t.depth == 1) break;
        if (key_is(&t, "name")) {
            if (!once(&seen, 1) || !skip_value(j, r)) return false;
            if (r == ORB_JSON_STR && !t.str_trunc && orb_studio_core_name_ok(t.str)) {
                memcpy(name, t.str, strlen(t.str) + 1);
                *has = true;
            }
        } else if (!skip_value(j, r)) {
            return false;
        }
    }
    return true;
}

static int read_answer(const char *body, size_t len, bool over, bool notice, uint32_t app_max,
                       uint32_t theme_max, orb_studio_updates_t *u)
{
    orb_json_t j;
    orb_json_tok_t t;
    unsigned seen = 0;
    const char *seed_at = NULL;
    size_t seed_n = 0;
    bool seed_twice = false;
    const char *lic_at = NULL;
    size_t lic_n = 0;
    const char *acc_at = NULL;                        /* D54: `accepts`, read alone after */
    size_t acc_n = 0;
    bool acc_twice = false;
    memset(u, 0, sizeof *u);
    if (!doc_begin(&j, body, len, over)) goto bad;
    for (;;) {
        const int32_t r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) goto bad;
        if (r == ORB_JSON_OBJ_END && t.depth == 0) break;
        if (key_is(&t, "updates")) {
            if (!once(&seen, 1)) goto bad;
            if (r == ORB_JSON_NULL) continue;
            if (r != ORB_JSON_OBJ || !read_updates(&j, notice, app_max, u)) goto bad;
        } else if (key_is(&t, "orb")) {
            if (!once(&seen, 2)) goto bad;
            if (r == ORB_JSON_OBJ) {
                if (!read_orb(&j, u->name, &u->has_name)) goto bad;
            } else if (!skip_value(&j, r)) {
                goto bad;
            }
        } else if (key_is(&t, "move")) {
            /* SM: same rule as the work answer's: grammar-broken is left out, answer stands */
            if (!once(&seen, 8) || !skip_value(&j, r)) goto bad;
            if (r == ORB_JSON_STR && !t.str_trunc && orb_studio_core_move_ok(t.str)) {
                memcpy(u->move, t.str, strlen(t.str) + 1);
                u->has_move = true;
            }
        } else if (key_is(&t, "holder")) {    /* M1f: the orb's account tag */
            /* v1.9.16 bench round 2 (11 + 16): its own bit. It shared `wait`'s 32, so every answer
             * carrying both (the site sends both to a linked orb) was refused whole: no holder
             * (paid apps refused), no wait (the wake channel never opened). host_studio_test
             * holds every once() bit in this reader distinct. */
            if (!once(&seen, 256) || !skip_value(&j, r)) goto bad;
            if (r == ORB_JSON_STR && !t.str_trunc && strlen(t.str) == ORB_STUDIO_HOLDER_HEX) {
                bool hex = true;
                for (const char *c = t.str; *c; c++)
                    if (!((*c >= '0' && *c <= '9') || (*c >= 'a' && *c <= 'f'))) hex = false;
                if (hex) {
                    memcpy(u->holder, t.str, ORB_STUDIO_HOLDER_HEX + 1);
                    u->has_holder = true;
                }
            }
        } else if (key_is(&t, "licences")) {  /* M1f: read alone after, like the seed */
            if (!once(&seen, 64)) goto bad;
            const char *at = j.p;
            while (r == ORB_JSON_OBJ && at > body && *at != '{') at--;
            if (!skip_value(&j, r)) goto bad;
            if (r == ORB_JSON_OBJ && at >= body && *at == '{') {
                lic_at = at;
                lic_n = (size_t)(j.p - at);
            }
        } else if (key_is(&t, "accepts")) {  /* D54 (§0.18): the site's wire-key list */
            /* Skipped whole here and read alone after, like the seed: a broken list drops the
             * flag, never the answer. A second `accepts` drops both. */
            if (seen & 128) acc_twice = true;
            seen |= 128;
            const char *at = j.p;
            while (r == ORB_JSON_ARR && at > body && *at != '[') at--;
            if (!skip_value(&j, r)) goto bad;
            if (!acc_twice && !acc_at && r == ORB_JSON_ARR && at >= body && *at == '[') {
                acc_at = at;
                acc_n = (size_t)(j.p - at);
            }
        } else if (key_is(&t, "work")) {      /* OM F1 (§3.2): the check-in's work-is-waiting */
            if (!once(&seen, 16) || (r != ORB_JSON_TRUE && r != ORB_JSON_FALSE)) goto bad;
            u->work = r == ORB_JSON_TRUE;
        } else if (key_is(&t, "wait")) {      /* SV 2a (services-design §5.2): hold GET /wait */
            if (!once(&seen, 32) || (r != ORB_JSON_TRUE && r != ORB_JSON_FALSE)) goto bad;
            u->wait = r == ORB_JSON_TRUE;
        } else if (key_is(&t, "seed")) {      /* BF13: the check-in's too */
            /* Skipped whole here and read alone after: a broken seed drops the seed, never the
             * answer (the prompt still comes). A second seed drops both. */
            if (seen & 4) seed_twice = true;
            seen |= 4;
            const char *at = j.p;                   /* the opening brace, behind any blanks */
            while (r == ORB_JSON_OBJ && at > body && *at != '{') at--;
            if (!skip_value(&j, r)) goto bad;
            if (r == ORB_JSON_OBJ && at >= body && *at == '{') {
                seed_at = at;
                seed_n = (size_t)(j.p - at);
            }                               /* a broken seed leaves seed_at as it stood */
        } else if (!skip_value(&j, r)) {
            goto bad;
        }
    }
    if (!tail_clean(&j)) goto bad;
    if (seed_at && !seed_twice && !read_seed(seed_at, seed_n, app_max, theme_max, &u->seed))
        memset(&u->seed, 0, sizeof u->seed);
    if (lic_at && !read_licences(lic_at, lic_n, u)) {
        u->has_licences = false;
        u->n_lic = 0;
        memset(u->lic, 0, sizeof u->lic);
    }
    if (acc_at && !acc_twice) {
        bool ta = false;
        if (read_accepts(acc_at, acc_n, &ta)) u->accepts_theme_app = ta;
    }
    return ORB_STUDIO_A_WORK;
bad:
    memset(u, 0, sizeof *u);
    return ORB_STUDIO_A_BAD;
}

int orb_studio_core_session(const char *body, size_t len, bool over, uint32_t app_max,
                            uint32_t theme_max, orb_studio_updates_t *u)
{
    return read_answer(body, len, over, false, app_max, theme_max, u);
}

int orb_studio_core_checkin(const char *body, size_t len, bool over, uint32_t app_max,
                            uint32_t theme_max, orb_studio_updates_t *u)
{
    return read_answer(body, len, over, true, app_max, theme_max, u);
}

int orb_studio_core_seed_plan(const orb_studio_seed_t *s, bool has_clock, int mark)
{
    if (!s || !s->on) return ORB_STUDIO_SEED_NONE;
    if (!has_clock) return ORB_STUDIO_SEED_BOTH;
    if (mark != 1) return ORB_STUDIO_SEED_SKIP;          /* the owner's own clock: never touched */
    return s->theme ? ORB_STUDIO_SEED_THEME : ORB_STUDIO_SEED_DONE;
}

/* v1916 (app-platform-plan §72): the install steps of a seed, against what the card holds and the
 * resume mark. The planning table, per app i with b its slug's index:
 *   NONE      + APP(b) clear  APP step, then one step per theme slot whose THEME(b,k) is clear
 *   NONE      + APP(b) set    no step, kept REMOVED (the owner removed what the seed brought)
 *   OWNERS    + APP(b) set    no APP step, the theme slots still owed (and only they may be owed)
 *   OWNERS    + APP(b) clear  no step, kept OWNERS
 *   HELD      + any           APP step, then the slots whose THEME(b,k) is clear
 *   HELD_NEWER+ any           no step, kept NEWER
 * A have outside the enum counts as OWNERS. A theme step for slot 0 is a WEAR, for slot 1 a FILE. */
int orb_studio_core_seed_steps(const orb_studio_seed_t *s, const int *have, uint16_t mark,
                               orb_studio_seed_step_t *out, int *kept)
{
    if (!s || !s->on || !out) return 0;
    int n = 0;
    if (kept)
        for (int i = 0; i < ORB_STUDIO_SEED_APPS_MAX; i++) kept[i] = 0;
    for (int i = 0; i < s->n_apps; i++) {
        const int b = orb_studio_core_seed_app_index(s->apps[i].slug);
        if (b < 0) continue;                            /* the reader and order_seed allow no other */
        const bool brought = (mark & ORB_STUDIO_SEED_MK_APP(b)) != 0;
        const int hv = have ? have[i] : ORB_STUDIO_SEED_HAVE_NONE;
        bool owned = hv == ORB_STUDIO_SEED_HAVE_OWNERS;
        bool go_app = false;
        switch (hv) {
        case ORB_STUDIO_SEED_HAVE_NONE:
            if (brought) {
                if (kept) kept[i] = ORB_STUDIO_SEED_KEPT_REMOVED;
            } else {
                go_app = true;
            }
            break;
        case ORB_STUDIO_SEED_HAVE_OWNERS:
            if (!brought) {
                if (kept) kept[i] = ORB_STUDIO_SEED_KEPT_OWNERS;
            }
            break;
        case ORB_STUDIO_SEED_HAVE_HELD:
            go_app = true;
            break;
        case ORB_STUDIO_SEED_HAVE_HELD_NEWER:
            if (kept) kept[i] = ORB_STUDIO_SEED_KEPT_NEWER;
            break;
        default:                                        /* outside the enum: the owner's, never touched */
            if (!brought) {
                if (kept) kept[i] = ORB_STUDIO_SEED_KEPT_OWNERS;
            }
            owned = true;
            break;
        }
        if (go_app) {
            out[n].app = (uint8_t)i;
            out[n].kind = ORB_STUDIO_STEP_APP;
            out[n].slot = 0;
            n++;
        }
        /* The theme slots owed: for the owner's clock only when the seed brought it (the one row
         * of the table where themes ride under a kept app); never under a removed or newer app. */
        const bool themes = (go_app || (owned && brought));
        if (!themes) continue;
        for (int k = 0; k < s->apps[i].n_themes; k++) {
            if (mark & ORB_STUDIO_SEED_MK_THEME(b, k)) continue;
            out[n].app = (uint8_t)i;
            out[n].kind = (uint8_t)(k ? ORB_STUDIO_STEP_FILE : ORB_STUDIO_STEP_WEAR);
            out[n].slot = (uint8_t)k;
            n++;
        }
    }
    return n;
}

/* The door a seed file is fetched from. The clock's app and its worn theme have their own doors;
 * everything else rides the generic one, named by the file's own hash. */
bool orb_studio_core_seed_path(const orb_studio_seed_t *s, const char *sha, char *out, size_t cap)
{
    if (out && cap) out[0] = '\0';
    if (!s || !s->on || !out || !cap || !sha || !sha_ok(sha)) return false;
    const char *fixed = NULL;
    if (!strcmp(sha, s->app_sha256)) fixed = "/api/orb/v1/seed/app";
    else if (s->theme && !strcmp(sha, s->theme_sha256)) fixed = "/api/orb/v1/seed/theme";
    if (fixed) {
        if (strlen(fixed) + 1 > cap) return false;
        memcpy(out, fixed, strlen(fixed) + 1);
        return true;
    }
    const int n = snprintf(out, cap, "/api/orb/v1/seed/%s", sha);
    if (n < 0 || (size_t)n >= cap) {
        out[0] = '\0';
        return false;
    }
    return true;
}

/* The report's ok-sentence for the first kept app: the owner's clock keeps today's glue bytes
 * exactly; every other kept app is its word, APPNAME the slug. */
void orb_studio_core_seed_note(const orb_studio_seed_t *s, const int *kept, char *out, size_t cap)
{
    if (out && cap) out[0] = '\0';
    if (!s || !kept || !out || !cap) return;
    for (int i = 0; i < s->n_apps; i++) {
        if (!kept[i]) continue;
        if (kept[i] == ORB_STUDIO_SEED_KEPT_OWNERS && !strcmp(s->apps[i].slug, "clock")) {
            snprintf(out, cap, "%s", "this orb already has a clock");
            return;
        }
        const char *key = "orb.link.seed-newer";
        if (kept[i] == ORB_STUDIO_SEED_KEPT_OWNERS) key = "orb.link.seed-has-app";
        else if (kept[i] == ORB_STUDIO_SEED_KEPT_REMOVED) key = "orb.link.seed-removed";
        orb_studio_core_word_fill(out, cap, key, "APPNAME", s->apps[i].slug, NULL, NULL, NULL, NULL);
        return;
    }
}

uint32_t orb_studio_core_resume_ms(int n)
{
    static const uint32_t W[ORB_STUDIO_SEED_RESUMES] = { 2000, 4000, 8000, 16000, 30000, 30000 };
    if (n < 1 || n > ORB_STUDIO_SEED_RESUMES) return 0;
    return W[n - 1];
}

static bool hdr_name_is(const char *p, const char *e, const char *name)
{
    const size_t k = strlen(name);
    if ((size_t)(e - p) != k) return false;
    for (size_t i = 0; i < k; i++) {
        char c = p[i];
        if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
        if (c != name[i]) return false;
    }
    return true;
}

/* A decimal of at most 10 digits whose value fits uint32_t, starting at *pp and moving it on. */
static bool take_dec(const char **pp, const char *end, uint32_t *out)
{
    const char *p = *pp;
    uint64_t v = 0;
    int n = 0;
    while (p < end && is_digit(*p) && n < 11) { v = v * 10u + (uint64_t)(*p - '0'); p++; n++; }
    if (n == 0 || n > 10 || v > 0xFFFFFFFFull) return false;
    *out = (uint32_t)v;
    *pp = p;
    return true;
}

bool orb_studio_core_content_range(const char *hdrs, uint32_t from, uint32_t size)
{
    if (!hdrs || size == 0 || from >= size) return false;
    int found = 0;
    bool good = false;
    for (const char *l = hdrs; *l; ) {
        const char *nl = strchr(l, '\n');
        const char *e = nl ? nl : l + strlen(l);
        const char *colon = memchr(l, ':', (size_t)(e - l));
        if (colon && hdr_name_is(l, colon, "content-range")) {
            found++;
            const char *p = colon + 1;
            while (p < e && (*p == ' ' || *p == '\t')) p++;
            const char *v_end = e;
            while (v_end > p && (v_end[-1] == ' ' || v_end[-1] == '\t' || v_end[-1] == '\r')) v_end--;
            uint32_t a = 0, b = 0, total = 0;
            good = (size_t)(v_end - p) > 6 && !memcmp(p, "bytes ", 6);
            if (good) {
                p += 6;
                good = take_dec(&p, v_end, &a) && p < v_end && *p++ == '-' &&
                       take_dec(&p, v_end, &b) && p < v_end && *p++ == '/' &&
                       take_dec(&p, v_end, &total) && p == v_end;
            }
            good = good && a == from && b == size - 1 && total == size;
        }
        l = nl ? nl + 1 : e;
    }
    return found == 1 && good;                           /* one Content-Range, and the right one */
}

bool orb_studio_core_name_ok(const char *s)
{
    if (!s) return false;
    const size_t n = strlen(s);
    if (n < 1 || n > ORB_STUDIO_NAME_MAX) return false;
    for (size_t i = 0; i < n; i++) {
        const char c = s[i];
        const bool ok = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || is_digit(c) ||
                        c == ' ' || c == '.' || c == '_' || c == '-';
        if (!ok) return false;
        if (i && ((c == ' ' && s[i - 1] == ' ') || (c == '.' && s[i - 1] == '.'))) return false;
    }
    const char a = s[0], z = s[n - 1];
    if (a == ' ' || a == '.' || a == '_' || z == ' ' || z == '.' || z == '_') return false;
    return true;
}

bool orb_studio_core_name_due(const char *site, const char *applied)
{
    return orb_studio_core_name_ok(site) && (!applied || strcmp(site, applied) != 0);
}

/* SM: O1's grammar, https-only: the move's claim is worth more than the link's, and it
 * crosses to a server this build knows nothing about. */
bool orb_studio_core_move_ok(const char *s)
{
    return orb_claim_origin_ok(s, false);
}

/* ---- a download (§9.4 step 3) ------------------------------------------------------------------ */

void orb_studio_dl_begin(orb_studio_dl_t *dl, uint32_t want)
{
    dl->want = want;
    dl->got = 0;
    dl->from = 0;
    dl->over = false;
    dl->permille = -1;                     /* §17: the ring has been told nothing yet */
}

bool orb_studio_dl_adopt(orb_studio_dl_t *dl, int64_t content_len, uint32_t max)
{
    if (dl->want) return true;
    if (content_len < 1 || content_len > (int64_t)max) {
        dl->over = true;
        return false;
    }
    dl->want = (uint32_t)content_len;
    return true;
}

void orb_studio_dl_resume(orb_studio_dl_t *dl)
{
    dl->from = dl->got;
}

bool orb_studio_dl_declared(orb_studio_dl_t *dl, int64_t content_len)
{
    if (content_len >= 0 && content_len != (int64_t)(dl->want - dl->from)) {
        dl->over = true;                        /* a declared length that is not the size */
        return false;
    }
    return true;
}

bool orb_studio_dl_feed(orb_studio_dl_t *dl, size_t n)
{
    if (dl->over || n > dl->want - dl->got) {
        dl->over = true;
        return false;
    }
    dl->got += (uint32_t)n;
    return true;
}

int orb_studio_core_arc(orb_studio_dl_t *dl)
{
    if (dl->over || !dl->want) return -1;                 /* no size, or a damaged body */
    const uint32_t p = dl->got >= dl->want ? 1000u
                                            : (uint32_t)(((uint64_t)dl->got * 1000u) / dl->want);
    /* whole tenths only, and the last tenth is the whole ring; `dl` keeps what the ring
     * was told, so the value never moves back down the glass - a stall that recovers is
     * shown by the next step up, not by a ring that was never given back. */
    const uint32_t perm = p >= 1000u ? 1000u : p / 10u * 10u;
    if (dl->permille >= 0 && (int)perm <= dl->permille) return -1;        /* nothing to tell */
    dl->permille = (int)perm;
    return (int)perm;
}

const char *orb_studio_dl_verdict(const orb_studio_dl_t *dl, const uint8_t digest[32],
                                  const char *sha_hex)
{
    static const char hexd[] = "0123456789abcdef";
    if (dl->over || dl->got != dl->want || !digest || !sha_ok(sha_hex)) return "the download was damaged";
    for (int i = 0; i < 32; i++)
        if (sha_hex[2 * i] != hexd[digest[i] >> 4] || sha_hex[2 * i + 1] != hexd[digest[i] & 15])
            return "the download was damaged";
    return NULL;
}

/* ---- the bodies (§3.1, §3.5, §3.6) ----------------------------------------------------------------- */

typedef struct { char *p; size_t cap, n; bool bad; } wr_t;

static void put(wr_t *w, const char *s)
{
    const size_t k = strlen(s);
    if (w->bad || w->n + k + 1 > w->cap) { w->bad = true; return; }
    memcpy(w->p + w->n, s, k + 1);
    w->n += k;
}

static void putf_u(wr_t *w, unsigned long v)
{
    char b[24];
    snprintf(b, sizeof b, "%lu", v);
    put(w, b);
}

/* A JSON string, quoted and escaped. */
static void put_str(wr_t *w, const char *s)
{
    put(w, "\"");
    for (; s && *s && !w->bad; s++) {
        const unsigned char c = (unsigned char)*s;
        char tmp[8];
        if (c == '"' || c == '\\') snprintf(tmp, sizeof tmp, "\\%c", c);
        else if (c < 0x20 || c == 0x7f) snprintf(tmp, sizeof tmp, "\\u%04x", c);
        else { tmp[0] = (char)c; tmp[1] = 0; }
        put(w, tmp);
    }
    put(w, "\"");
}

/* A sentence (§3: at most 120 characters, no control characters): control bytes and every
 * non-ASCII byte become a space or '?', then cut. */
static void put_sentence(wr_t *w, const char *s)
{
    char b[ORB_STUDIO_SENTENCE_MAX + 1];
    size_t n = 0;
    for (; s && *s && n < ORB_STUDIO_SENTENCE_MAX; s++) {
        const unsigned char c = (unsigned char)*s;
        b[n++] = c < 0x20 || c == 0x7f ? ' ' : c >= 0x80 ? '?' : (char)c;
    }
    while (n && b[n - 1] == ' ') n--;
    b[n] = 0;
    put_str(w, n ? b : "the orb gave no reason");
}

static void put_apps(wr_t *w, const orb_studio_app_t *apps, int n)
{
    put(w, "[");
    int sent = 0;
    for (int i = 0; i < n && sent < ORB_STUDIO_APPS_MAX; i++) {
        /* v1.9.5 (A5): the stamp, not the bare version. Every shelf app's header carries its
         * build tail (v1.9.0+6eda042), and version_ok here dropped every one of them: the
         * site was told "apps": [] by every orb holding the shelf. */
        if (!orb_studio_slug_ok(apps[i].slug) || !orb_studio_app_stamp_ok(apps[i].version)) continue;
        bool dup = false;                        /* §3: no slug twice */
        for (int k = 0; k < i; k++)
            if (apps[k].slug && !strcmp(apps[k].slug, apps[i].slug)) dup = true;
        if (dup) continue;
        if (sent++) put(w, ",");
        put(w, "{\"slug\":");
        put_str(w, apps[i].slug);
        put(w, ",\"version\":");
        put_str(w, apps[i].version);
        put(w, apps[i].held ? ",\"held\":true}" : "}");   /* BF8: true or absent, never false */
    }
    put(w, "]");
}

static uint32_t clamp_kb(uint32_t kb) { return kb > ORB_STUDIO_FREEKB_MAX ? ORB_STUDIO_FREEKB_MAX : kb; }

/* The themes held on the card, in the shape the site's Apps row already shows for apps: the
 * id the site named the theme by, and the serial it carries. One writer for both bodies that
 * carry them - a report's `holds` (§3.5) and, since BF20 (§20), the session's own `themes`.
 * Since D54 (plan §0.18) an item may name its app too, and only for a site that accepted the
 * key: without it every byte and the cut point are exactly what they were.
 * Cut from the back to leave `reserve` bytes for the tail: a body too full for the array
 * says so by being short, and the site still learns what it can believe. */
static void put_themes(wr_t *w, const orb_studio_holds_t *h, size_t reserve)
{
    put(w, "[");
    int sent = 0;
    for (int i = 0; i < h->n_themes && sent < ORB_STUDIO_THEMES_MAX && !w->bad; i++) {
        const orb_studio_theme_t *t = &h->themes[i];
        if (!orb_studio_theme_id_ok(t->id)) continue;
        /* D54 (§0.18): the app rides only for a site that asked, and only in the slug grammar —
         * a theme whose app is unknown or odd costs its `app`, never the item. */
        const bool app = h->theme_app && orb_studio_slug_ok(t->app);
        /* {"id":"<64>","serial":4294967295} and the comma between: at most 99 bytes, plus
         * ,"app":"<32>" — 41 more — on the item that carries one. */
        if (w->n + 100 + (app ? 41 : 0) + reserve > w->cap) break;
        if (sent++) put(w, ",");
        put(w, "{\"id\":");
        put_str(w, t->id);
        put(w, ",\"serial\":");
        putf_u(w, t->serial);
        if (app) {
            put(w, ",\"app\":");
            put_str(w, t->app);
        }
        put(w, "}");
    }
    put(w, "]");
}

/* OM F1 (§3.1, F-D6): the station's private LAN address, when the orb has one that is
 * private. Written before `themes` so the existing cut-to-fit keeps the whole body legal;
 * a public or malformed address (or none) costs no bytes at all. */
static void put_lan(wr_t *w, const orb_studio_holds_t *h)
{
    if (!h->lan_ip || !orb_studio_core_private_ipv4(h->lan_ip)) return;
    put(w, ",\"lan\":{\"ip\":");
    put_str(w, h->lan_ip);
    put(w, "}");
}

/* Wake 2b: the switch's ",\"reach\":true|false" and the check-in's ",\"wake\":\"<reason>\"" - each only
 * when the caller said it - and the bytes they take, so the themes leave them room. */
static bool wake_ok(const char *w)
{
    size_t k = 0;
    if (!w) return false;
    for (; w[k]; k++) {
        const char c = w[k];
        if (k >= ORB_STUDIO_WAKE_MAX ||
            !((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' || c == '_')) return false;
    }
    return k > 0;
}

static size_t reach_cost(const orb_studio_holds_t *h, bool with_wake)
{
    /* ,"reach":false is 14 bytes (,"reach":true 13): the larger of the two, said or not */
    size_t n = (h->reach == ORB_STUDIO_REACH_ON || h->reach == ORB_STUDIO_REACH_OFF) ? 14 : 0;
    if (with_wake && wake_ok(h->wake)) n += 10 + strlen(h->wake);
    return n;
}

static void put_reach(wr_t *w, const orb_studio_holds_t *h, bool with_wake)
{
    /* v1.9.16 bench: a JSON boolean, the site's contract (wake2b-design §2.1). Its parser
     * refuses a number with a 400, so "reach":1 turned every session and check-in away. */
    if (h->reach == ORB_STUDIO_REACH_ON) put(w, ",\"reach\":true");
    else if (h->reach == ORB_STUDIO_REACH_OFF) put(w, ",\"reach\":false");
    if (with_wake && wake_ok(h->wake)) {
        put(w, ",\"wake\":");
        put_str(w, h->wake);
    }
}

int orb_studio_core_session_body(char *out, size_t cap, const orb_studio_holds_t *h, bool ask)
{
    wr_t w = { out, cap, 0, cap == 0 };
    if (!h || !h->firmware) return -1;
    put(&w, "{\"firmware\":");
    put_str(&w, h->firmware);
    put(&w, ",\"apps\":");
    put_apps(&w, h->apps, h->n_apps);
    put_lan(&w, h);
    if (h->fetch) put(&w, ",\"fetch\":[\"app\",\"firmware\",\"licence\",\"approved\"]");   /* OM F1, M1f, D53: session body only */
    /* BF20 (§20): what themes the card holds, in the shape the Apps row already reads for
     * apps. A card that cannot be listed now (`n_themes` is -1) says nothing about its
     * themes at all rather than an empty list the site would believe.
     * ,"freeKb":999999,"ask":true} — the most the rest of this body can cost. */
    if (h->n_themes >= 0) {
        put(&w, ",\"themes\":");
        put_themes(&w, h, 31 + reach_cost(h, false));
    }
    put(&w, ",\"freeKb\":");
    putf_u(&w, clamp_kb(h->free_kb));
    put_reach(&w, h, false);                         /* wake 2b: never the echo, which is the check-in's */
    put(&w, ask ? ",\"ask\":true}" : ",\"ask\":false}");
    return w.bad ? -1 : (int)w.n;
}

/* holds, with themes cut to what leaves `reserve` bytes free in the buffer. */
static void put_holds(wr_t *w, const orb_studio_holds_t *h, size_t reserve)
{
    put(w, "{\"firmware\":");
    put_str(w, h->firmware);
    put(w, ",\"apps\":");
    put_apps(w, h->apps, h->n_apps);
    put(w, ",\"themes\":");
    put_themes(w, h, reserve);
    put(w, ",\"freeKb\":");
    putf_u(w, clamp_kb(h->free_kb));
    put(w, "}");
}

int orb_studio_core_report_body(char *out, size_t cap, const orb_studio_report_t *r)
{
    wr_t w = { out, cap, 0, cap == 0 };
    int parts = 0;
    if (!r) return -1;
    put(&w, "{");
    if (r->dl_id) {
        if (!orb_studio_id_ok(r->dl_id)) return -1;
        put(&w, parts++ ? ",\"delivery\":{\"id\":" : "\"delivery\":{\"id\":");
        put_str(&w, r->dl_id);
        put(&w, r->dl_ok ? ",\"ok\":true" : ",\"ok\":false,\"sentence\":");
        if (!r->dl_ok) put_sentence(&w, r->dl_sentence);
        if (r->has_worn && (r->worn || orb_studio_core_worn_why_ok(r->worn_why))) {
            put(&w, r->worn ? ",\"worn\":true" : ",\"worn\":false,\"wornWhy\":");
            if (!r->worn) put_str(&w, r->worn_why);
        }
        put(&w, "}");
    }
    if (r->app_slug) {
        if (!orb_studio_slug_ok(r->app_slug) || !orb_studio_version_ok(r->app_version)) return -1;
        put(&w, parts++ ? ",\"app\":{\"slug\":" : "\"app\":{\"slug\":");
        put_str(&w, r->app_slug);
        put(&w, ",\"version\":");
        put_str(&w, r->app_version);
        put(&w, r->app_ok ? ",\"ok\":true" : ",\"ok\":false,\"sentence\":");
        if (!r->app_ok) put_sentence(&w, r->app_sentence);
        put(&w, "}");
    }
    if (r->work_id) {
        if (!orb_studio_id_ok(r->work_id)) return -1;
        put(&w, parts++ ? ",\"work\":{\"id\":" : "\"work\":{\"id\":");
        put_str(&w, r->work_id);
        put(&w, r->work_ok ? ",\"ok\":true" : ",\"ok\":false,\"sentence\":");
        if (!r->work_ok) put_sentence(&w, r->work_sentence);
        if (!r->work_ok && r->work_declined) put(&w, ",\"declined\":true");
        put(&w, "}");
    }
    if (r->has_seed) {
        put(&w, parts++ ? ",\"seed\":" : "\"seed\":");
        put(&w, r->seed_ok ? "{\"ok\":true" : "{\"ok\":false");
        if (!r->seed_ok || r->seed_sentence) {
            put(&w, ",\"sentence\":");
            put_sentence(&w, r->seed_sentence);
        }
        put(&w, "}");
    }
    if (r->has_step) {
        put(&w, parts++ ? ",\"step\":" : "\"step\":");
        if (r->step_n == 0) {
            put(&w, "null");
        } else {
            if (r->step_x < 1 || r->step_x > r->step_n || r->step_n > 32) return -1;
            put(&w, "{\"x\":");
            putf_u(&w, (unsigned long)r->step_x);
            put(&w, ",\"n\":");
            putf_u(&w, (unsigned long)r->step_n);
            put(&w, "}");
        }
    }
    if (r->has_declined) {
        put(&w, parts++ ? ",\"declined\":{" : "\"declined\":{");
        int k = 0;
        if (r->declined_fw && fw_ok(r->declined_fw)) {
            put(&w, "\"firmware\":");
            put_str(&w, r->declined_fw);
            k++;
        }
        put(&w, k ? ",\"apps\":[" : "\"apps\":[");
        int sent = 0;
        for (int i = 0; i < r->n_declined && sent < ORB_STUDIO_APPS_MAX; i++) {
            const orb_studio_app_upd_t *a = &r->declined_apps[i];
            if (!orb_studio_slug_ok(a->slug) || !orb_studio_version_ok(a->version)) continue;
            if (sent++) put(&w, ",");
            put(&w, "{\"slug\":");
            put_str(&w, a->slug);
            put(&w, ",\"version\":");
            put_str(&w, a->version);
            put(&w, "}");
        }
        put(&w, "]}");
    }
    if (r->pace_app) {
        if (!orb_studio_slug_ok(r->pace_app) || r->pace_asks < 1 || r->pace_asks > 60 ||
            r->pace_runs < 1 || r->pace_runs > 60) return -1;
        put(&w, parts++ ? ",\"pace\":{\"app\":" : "\"pace\":{\"app\":");
        put_str(&w, r->pace_app);
        put(&w, ",\"asks\":");
        putf_u(&w, (unsigned long)r->pace_asks);
        put(&w, ",\"runs\":");
        putf_u(&w, (unsigned long)r->pace_runs);
        put(&w, "}");
    }
    if (r->holds) {
        if (!r->holds->firmware) return -1;
        put(&w, parts++ ? ",\"holds\":" : "\"holds\":");
        put_holds(&w, r->holds, 24);   /* "],\"freeKb\":" (11) + 8 digits + "}}" + NUL */
    }
    put(&w, "}");
    return (w.bad || parts == 0) ? -1 : (int)w.n;
}

/* ---- BF7: the arriving card (§7.2) ----------------------------------------------------------------------- */

#define RUNE_BAD 0xFFFFFFFFu

/* One UTF-8 rune at s: its bytes (>= 1) and its code point, RUNE_BAD for any malformed,
 * overlong, surrogate or out-of-range sequence (one byte consumed, so the walk resyncs). */
static int rune_at(const unsigned char *s, uint32_t *cp)
{
    const unsigned c = s[0];
    int n;
    uint32_t v, min;
    if (c < 0x80) { *cp = c; return 1; }
    if (c >= 0xC2 && c <= 0xDF)      { n = 2; v = c & 0x1F; min = 0x80; }
    else if (c >= 0xE0 && c <= 0xEF) { n = 3; v = c & 0x0F; min = 0x800; }
    else if (c >= 0xF0 && c <= 0xF4) { n = 4; v = c & 0x07; min = 0x10000; }
    else { *cp = RUNE_BAD; return 1; }
    for (int i = 1; i < n; i++) {
        if ((s[i] & 0xC0) != 0x80) { *cp = RUNE_BAD; return 1; }   /* a NUL stops here too */
        v = v << 6 | (s[i] & 0x3Fu);
    }
    if (v < min || v > 0x10FFFF || (v >= 0xD800 && v <= 0xDFFF)) { *cp = RUNE_BAD; return 1; }
    *cp = v;
    return n;
}

/* Nothing on the glass at all: controls, bidi controls, zero-widths, joiners, fillers, tags. */
static bool rune_invisible(uint32_t c)
{
    return c < 0x20 || (c >= 0x7F && c <= 0x9F) || c == 0xAD || c == 0x34F || c == 0x61C ||
           c == 0x115F || c == 0x1160 || c == 0x17B4 || c == 0x17B5 || (c >= 0x180B && c <= 0x180F) ||
           (c >= 0x200B && c <= 0x200F) || (c >= 0x2028 && c <= 0x202E) || (c >= 0x2060 && c <= 0x206F) ||
           c == 0x3164 || (c >= 0xFE00 && c <= 0xFE0F) || c == 0xFEFF || c == 0xFFA0 ||
           (c >= 0xFFF0 && c <= 0xFFFB) || (c >= 0x1D173 && c <= 0x1D17A) || (c >= 0xE0000 && c <= 0xE0FFF);
}

/* An escape sequence's tail after ESC (or C1 CSI, csi true): CSI to its final byte, OSC to BEL
 * or ST, else one byte. The bytes consumed. */
static size_t esc_tail(const unsigned char *s, bool csi)
{
    size_t i = 0;
    if (!csi) {
        if (s[0] == '[') { csi = true; i = 1; }
        else if (s[0] == ']') {
            for (i = 1; s[i]; i++) {
                if (s[i] == 0x07) return i + 1;
                if (s[i] == 0x1B && s[i + 1] == '\\') return i + 2;
            }
            return i;
        } else {
            return s[0] >= 0x20 && s[0] < 0x7F ? 1 : 0;
        }
    }
    for (; s[i]; i++)
        if (s[i] >= 0x40 && s[i] <= 0x7E) return i + 1;      /* the final byte */
        else if (s[i] < 0x20 || s[i] > 0x3F) return i;       /* not a CSI byte: it ends here */
    return i;
}

int orb_studio_core_glass_name(const char *in, char *out, size_t cap)
{
    if (!out || !cap) return 0;
    out[0] = '\0';
    if (!in) return 0;
    const unsigned char *s = (const unsigned char *)in;
    size_t n = 0;
    int glyphs = 0;
    bool space = false;                                 /* a blank is owed before the next glyph */
    while (*s && glyphs < ORB_STUDIO_GLASS_GLYPHS) {
        uint32_t c;
        s += rune_at(s, &c);
        if (c == 0x1B || c == 0x9B) { s += esc_tail(s, c == 0x9B); continue; }
        if (c == '\t' || c == '\n' || c == '\r' || c == '\v' || c == '\f' || c == ' ' ||
            c == 0xA0 || (c >= 0x2000 && c <= 0x200A) || c == 0x202F || c == 0x205F || c == 0x3000) {
            space = glyphs > 0;                         /* leading blanks dropped, runs made one */
            continue;
        }
        if (c != RUNE_BAD && rune_invisible(c)) continue;
        const char *g;
        char one[2] = { 0, 0 };
        if (c >= 0x20 && c < 0x7F) { one[0] = (char)c; g = one; }
        else if (c == 0xB0) g = "\xC2\xB0";             /* the menu font's two non-ASCII glyphs */
        else if (c == 0x2022) g = "\xE2\x80\xA2";
        else g = "?";
        const size_t gl = strlen(g) + (space ? 1 : 0);
        if (space && glyphs + 1 >= ORB_STUDIO_GLASS_GLYPHS) break;   /* no room for blank + glyph */
        if (n + gl + 1 > cap) break;                    /* never a cut rune */
        if (space) { out[n++] = ' '; glyphs++; space = false; }
        memcpy(out + n, g, strlen(g));
        n += strlen(g);
        glyphs++;
    }
    out[n] = '\0';
    return glyphs;
}

int orb_studio_core_arrivals(orb_studio_arrive_t *a, const orb_studio_work_t *w, char *card, size_t cap)
{
    if (card && cap) card[0] = '\0';
    if (!a || !w) return 0;
    int fresh = 0, themes = 0, apps = 0;
    const orb_studio_delivery_t *one = NULL;
    for (int i = 0; i < w->n && i < ORB_STUDIO_DELIV_MAX; i++) {
        const orb_studio_delivery_t *d = &w->d[i];
        if (!d->takeable) continue;
        bool seen = false;
        for (int k = 0; k < ORB_STUDIO_SEEN_MAX && !seen; k++) seen = !strcmp(a->seen[k], d->id);
        if (seen) continue;
        snprintf(a->seen[a->next], sizeof a->seen[a->next], "%s", d->id);
        a->next = (a->next + 1) % ORB_STUDIO_SEEN_MAX;
        if (!fresh++) one = d;
        if (d->k == ORB_STUDIO_K_APP) apps++;
        else if (d->k != ORB_STUDIO_K_FIRMWARE) themes++;
    }
    if (!fresh || !card || !cap) return fresh;
    /* v1.9.16 bench round 2: the card says what is coming, an app as an app (step 11 and R1b
     * announced Weather and News as "A design is arriving") */
    if (fresh > 1) {
        snprintf(card, cap, themes == fresh ? ORB_STUDIO_W_ARRIVING_N
                            : apps == fresh ? ORB_STUDIO_W_ARRIVING_N_APPS : ORB_STUDIO_W_ARRIVING_N_MIXED,
                 fresh);
        return fresh;
    }
    char nm[3 * ORB_STUDIO_GLASS_GLYPHS + 1];
    if (one->k == ORB_STUDIO_K_FIRMWARE)
        snprintf(card, cap, "%s", ORB_STUDIO_W_ARRIVING_FW);
    else if (one->has_name && orb_studio_core_glass_name(one->name, nm, sizeof nm) > 0)
        snprintf(card, cap, ORB_STUDIO_W_ARRIVING, nm);
    else
        snprintf(card, cap, "%s", one->k == ORB_STUDIO_K_APP ? ORB_STUDIO_W_ARRIVING_APP
                                                            : ORB_STUDIO_W_ARRIVING_ANON);
    return fresh;
}

int orb_studio_core_pct(uint32_t got, uint32_t want)
{
    if (!want) return 0;
    if (got >= want) return 100;
    return (int)((uint64_t)got * 100u / want);
}

void orb_studio_core_pill(char *out, size_t cap, int x, int n, int pct)
{
    if (!out || !cap) return;
    char cnt[24] = "", pc[8] = "";
    if (n > 1 && n <= ORB_STUDIO_DELIV_MAX && x >= 1 && x <= n) snprintf(cnt, sizeof cnt, " %d/%d", x, n);
    if (pct >= 0) snprintf(pc, sizeof pc, " %d%%", pct > 100 ? 100 : pct);
    snprintf(out, cap, "%s%s%s", ORB_STUDIO_W_PILL_RECV, cnt, pc);
}

/* ---- BF5/BF13: the cable's SEED verb and the order ------------------------------------------------------- */

static int hexval(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

/* One field of exactly 64 hex digits, lowercased into out[65]; its end, or NULL. */
static const char *take_sha(const char *p, char *out)
{
    for (int i = 0; i < 64; i++) {
        const int v = hexval(p[i]);
        if (v < 0) return NULL;
        out[i] = "0123456789abcdef"[v];
    }
    out[64] = '\0';
    return p + 64;
}

const char *orb_studio_core_seed_line(const char *operand, bool allow_http, orb_studio_order_t *o)
{
    memset(o, 0, sizeof *o);
    if (!operand) return "bad-origin";
    const char *p = operand;
    size_t n = 0;
    while (p[0] && p[0] != ' ') {                     /* the origin, two hex digits a byte */
        const int hi = hexval(p[0]), lo = p[1] ? hexval(p[1]) : -1;
        if (hi < 0 || lo < 0 || n >= ORB_STUDIO_MOVE_MAX) goto bad;
        const char c = (char)(hi << 4 | lo);
        if (!c) goto bad;                             /* a NUL would cut the origin short */
        o->origin[n++] = c;
        p += 2;
    }
    o->origin[n] = '\0';
    if (!n || !orb_claim_origin_ok(o->origin, allow_http)) goto bad;
    if (*p++ != ' ' || !(p = take_sha(p, o->sha_app))) goto bad;
    if (*p++ != ' ' || !(p = take_sha(p, o->sha_theme))) goto bad;
    if (*p) goto bad;                                 /* nothing after the second hash */
    o->kind = ORB_STUDIO_ORDER_UNLINKED;
    return NULL;
bad:
    memset(o, 0, sizeof *o);
    return "bad-origin";
}

/* "L <tries>" or "U <tries> <origin> <sha-app> <sha-theme>" */
size_t orb_studio_core_order_write(const orb_studio_order_t *o, char *out, size_t cap)
{
    int n = -1;
    if (!o || !out || !cap || o->tries > ORB_STUDIO_ORDER_TRIES) return 0;
    if (o->kind == ORB_STUDIO_ORDER_LINKED)
        n = snprintf(out, cap, "L %u", (unsigned)o->tries);
    else if (o->kind == ORB_STUDIO_ORDER_UNLINKED && sha_ok(o->sha_app) && sha_ok(o->sha_theme) &&
             o->origin[0] && !strchr(o->origin, ' '))
        n = snprintf(out, cap, "U %u %s %s %s", (unsigned)o->tries, o->origin, o->sha_app, o->sha_theme);
    return n > 0 && (size_t)n < cap ? (size_t)n : 0;
}

bool orb_studio_core_order_read(const char *rec, size_t n, bool allow_http, orb_studio_order_t *o)
{
    char b[ORB_STUDIO_ORDER_REC_MAX + 1];
    memset(o, 0, sizeof *o);
    if (!rec || n < 3 || n > ORB_STUDIO_ORDER_REC_MAX || memchr(rec, 0, n)) return false;
    memcpy(b, rec, n);
    b[n] = '\0';
    if (b[1] != ' ' || b[2] < '0' || b[2] > '0' + ORB_STUDIO_ORDER_TRIES) return false;
    o->tries = (uint8_t)(b[2] - '0');
    if (b[0] == 'L' && n == 3) {
        o->kind = ORB_STUDIO_ORDER_LINKED;
        return true;
    }
    if (b[0] != 'U' || b[3] != ' ') goto bad;
    char *sp = strchr(b + 4, ' ');
    if (!sp || (size_t)(sp - (b + 4)) > ORB_STUDIO_MOVE_MAX) goto bad;
    memcpy(o->origin, b + 4, (size_t)(sp - (b + 4)));
    o->origin[sp - (b + 4)] = '\0';
    if (!orb_claim_origin_ok(o->origin, allow_http)) goto bad;
    const char *p = sp + 1;
    if (!(p = take_sha(p, o->sha_app)) || *p++ != ' ') goto bad;
    if (!(p = take_sha(p, o->sha_theme)) || *p) goto bad;
    o->kind = ORB_STUDIO_ORDER_UNLINKED;
    return true;
bad:
    memset(o, 0, sizeof *o);
    return false;
}

bool orb_studio_core_order_boot(orb_studio_order_t *o)
{
    if (!o || o->kind == ORB_STUDIO_ORDER_NONE || o->tries >= ORB_STUDIO_ORDER_TRIES) return false;
    o->tries++;
    return true;
}

void orb_studio_core_order_seed(const orb_studio_order_t *o, const orb_studio_order_apps_t *x,
                                orb_studio_seed_t *s)
{
    memset(s, 0, sizeof *s);
    if (!o || o->kind != ORB_STUDIO_ORDER_UNLINKED) return;
    s->on = true;
    snprintf(s->app_sha256, sizeof s->app_sha256, "%s", o->sha_app);
    s->theme = true;
    snprintf(s->theme_sha256, sizeof s->theme_sha256, "%s", o->sha_theme);
    /* v1916: the same pair as apps[], sizes 0 (each answer's Content-Length adopts them) and
     * names and versions "" (the cable binds bytes, it does not name them). The clock is first;
     * a staged clock may add its second theme; then the staged non-clock apps, staged order. */
    orb_studio_seed_app_t *clk = &s->apps[0];
    memcpy(clk->slug, "clock", 6);
    memcpy(clk->sha256, o->sha_app, 65);
    clk->n_themes = 1;
    memcpy(clk->themes[0].sha256, o->sha_theme, 65);
    s->n_apps = 1;
    int ci = -1;
    if (x)
        for (int k = 0; k < x->n; k++)
            if (!strcmp(x->a[k].slug, "clock")) ci = k;
    if (ci >= 0 && x->a[ci].n_themes > 1) {
        clk->n_themes = 2;
        memcpy(clk->themes[1].sha256, x->a[ci].sha_theme[1], 65);
    }
    for (int k = 0; k < (x ? x->n : 0); k++) {
        if (k == ci || s->n_apps >= ORB_STUDIO_SEED_APPS_MAX) continue;
        orb_studio_seed_app_t *a = &s->apps[s->n_apps++];
        memcpy(a->slug, x->a[k].slug, strlen(x->a[k].slug) + 1);
        memcpy(a->sha256, x->a[k].sha_app, 65);
        for (int t = 0; t < x->a[k].n_themes; t++) {
            memcpy(a->themes[t].sha256, x->a[k].sha_theme[t], 65);
            a->n_themes++;
        }
    }
    s->full = x && x->n > 0;
}

/* v1916: SEEDAPP "<slug> <sha-app>[ <sha-theme>[ <sha-theme>]]". One space between fields, no
 * trailing space; hashes may arrive in either case and are stored lowercase. A slug already
 * staged is replaced in place. *x keeps its old contents on any refusal. */
const char *orb_studio_core_seedapp_line(const char *operand, orb_studio_order_apps_t *x)
{
    if (!operand || !x) return "bad-app";
    const char *p = operand;
    const char *sp = strchr(p, ' ');
    const size_t sl = sp ? (size_t)(sp - p) : strlen(p);
    char slug[ORB_STUDIO_SLUG_MAX + 1];
    if (!sp || sl > ORB_STUDIO_SLUG_MAX) return "bad-app";
    memcpy(slug, p, sl);
    slug[sl] = '\0';
    if (orb_studio_core_seed_app_index(slug) < 0) return "bad-app";    /* the allow-list is on the slug */
    char sha_app[65], th0[65], th1[65];
    if (!(p = take_sha(sp + 1, sha_app))) return "bad-app";
    int n_themes = 0;
    if (*p) {                                                        /* the first theme, then the second */
        if (*p++ != ' ') return "bad-app";                           /* exactly one space between fields */
        if (!(p = take_sha(p, th0))) return "bad-app";
        n_themes = 1;
        if (*p) {
            if (*p++ != ' ') return "bad-app";
            if (!(p = take_sha(p, th1))) return "bad-app";           /* a third theme, or an extra field */
            n_themes = 2;
            if (*p) return "bad-app";                                /* nothing after the second theme */
        }
    }
    int at = x->n;
    for (int k = 0; k < x->n; k++)
        if (!strcmp(x->a[k].slug, slug)) at = k;                      /* replace in place */
    if (at >= ORB_STUDIO_SEED_APPS_MAX) return "bad-app";             /* a fourth app */
    memcpy(x->a[at].slug, slug, sl + 1);
    memcpy(x->a[at].sha_app, sha_app, 65);
    x->a[at].n_themes = n_themes;
    memcpy(x->a[at].sha_theme[0], th0, 65);
    if (n_themes > 1) memcpy(x->a[at].sha_theme[1], th1, 65);
    if (at == x->n) x->n = at + 1;
    return NULL;
}

/* The staged list against SEED's order. The clock, if staged, must agree with the cable line
 * field for field; no file hash appears twice in the whole list. */
const char *orb_studio_core_order_apps_check(const orb_studio_order_t *o, const orb_studio_order_apps_t *x)
{
    if (!x || x->n < 0 || x->n > ORB_STUDIO_SEED_APPS_MAX) return "bad-app";
    if (o && o->kind != ORB_STUDIO_ORDER_UNLINKED) return "bad-app";
    if (x->n == 0) return NULL;                                    /* nothing staged fits any order */
    for (int i = 0; i < x->n; i++) {
        if (orb_studio_core_seed_app_index(x->a[i].slug) < 0 || !sha_ok(x->a[i].sha_app)) return "bad-app";
        if (x->a[i].n_themes < 0 || x->a[i].n_themes > ORB_STUDIO_SEED_THEMES_MAX) return "bad-app";
        for (int t = 0; t < x->a[i].n_themes; t++)
            if (!sha_ok(x->a[i].sha_theme[t])) return "bad-app";
        if (o && !strcmp(x->a[i].slug, "clock")) {
            if (strcmp(x->a[i].sha_app, o->sha_app) || x->a[i].n_themes < 1 ||
                strcmp(x->a[i].sha_theme[0], o->sha_theme))
                return "bad-app";
        }
        for (int k = 0; k < i; k++) {
            if (!strcmp(x->a[k].slug, x->a[i].slug)) return "bad-app";
            for (int t = -1; t < x->a[i].n_themes; t++) {
                const char *h = t < 0 ? x->a[i].sha_app : x->a[i].sha_theme[t];
                for (int u = -1; u < x->a[k].n_themes; u++)
                    if (!strcmp(h, u < 0 ? x->a[k].sha_app : x->a[k].sha_theme[u])) return "bad-app";
            }
        }
    }
    return NULL;
}

/* The apps record: one "<slug>:<sha>[:<sha>[:<sha>]]" per app, joined by one space, staged order. */
size_t orb_studio_core_order_apps_write(const orb_studio_order_apps_t *x, char *out, size_t cap)
{
    size_t n = 0;
    if (!x || !out || !cap || orb_studio_core_order_apps_check(NULL, x)) return 0;
    if (x->n == 0) return 0;                                       /* nothing staged: no record */
    for (int i = 0; i < x->n; i++) {
        const int r = snprintf(out + n, cap - n, "%s%s:%s%s%s%s%s", i ? " " : "", x->a[i].slug,
                               x->a[i].sha_app,
                               x->a[i].n_themes > 0 ? ":" : "", x->a[i].n_themes > 0 ? x->a[i].sha_theme[0] : "",
                               x->a[i].n_themes > 1 ? ":" : "", x->a[i].n_themes > 1 ? x->a[i].sha_theme[1] : "");
        if (r < 0 || n + (size_t)r >= cap) return 0;
        n += (size_t)r;
    }
    return n;
}

/* A record read back: parsed in place, no copy of it on a stack. True only for what
 * order_apps_write could have written: slugs from the three and none twice, hashes 64 lowercase
 * hex and none twice, 1..3 themes per app, one space between entries, none at the end. */
bool orb_studio_core_order_apps_read(const char *rec, size_t n, orb_studio_order_apps_t *x)
{
    if (!rec || !x || n < 1 || n > ORB_STUDIO_ORDER_APPS_REC_MAX || memchr(rec, 0, n)) return false;
    memset(x, 0, sizeof *x);
    size_t at = 0;
    while (at < n) {                                       /* one entry per space-separated field */
        const char *sp = memchr(rec + at, ' ', n - at);
        const size_t e = sp ? (size_t)(sp - rec) : n;
        if (e == at || x->n >= ORB_STUDIO_SEED_APPS_MAX) return false;
        const char *p = rec + at;
        const char *c = memchr(p, ':', e - at);
        if (!c) return false;
        const size_t sl = (size_t)(c - p);
        char slug[ORB_STUDIO_SLUG_MAX + 1];
        if (sl > ORB_STUDIO_SLUG_MAX) return false;
        memcpy(slug, p, sl);
        slug[sl] = '\0';
        if (orb_studio_core_seed_app_index(slug) < 0) return false;
        for (int k = 0; k < x->n; k++)
            if (!strcmp(x->a[k].slug, slug)) return false;               /* a slug twice */
        int hashes = 0;
        p = c;
        char sha[65];
        while (p < rec + e) {                              /* ":<64 lowercase hex>" x1..3, the app's first */
            if (*p != ':' || (size_t)(rec + e - p) < 65) return false;
            for (int k = 0; k < 64; k++) {
                const char q = p[1 + k];
                if (!((q >= '0' && q <= '9') || (q >= 'a' && q <= 'f'))) return false;
            }
            if (!(p = take_sha(p + 1, sha))) return false;
            if (p < rec + e && *p != ':') return false;
            if (hashes == 0) memcpy(x->a[x->n].sha_app, sha, 65);
            else memcpy(x->a[x->n].sha_theme[hashes - 1], sha, 65);
            if (++hashes > 1 + ORB_STUDIO_SEED_THEMES_MAX) return false; /* a fourth hash */
        }
        if (hashes < 1) return false;                                    /* the app's hash is required */
        memcpy(x->a[x->n].slug, slug, sl + 1);
        x->a[x->n].n_themes = hashes - 1;
        x->n++;
        at = e;
        if (at < n) {
            if (rec[at] != ' ' || at + 1 >= n) return false;             /* a double or trailing space */
            at++;
        }
    }
    if (x->n < 1) return false;
    if (orb_studio_core_order_apps_check(NULL, x)) return false;         /* the write's list rules once more */
    return true;
}

/* ---- v1.9.2 §5: the owed report ------------------------------------------------------------------- */

/* The record, length-prefixed like the claim's link and orb_owner_rec_write: a byte missing at the
 * end is a torn record, not a shorter one, so the walk must land exactly on the length read. */
#define RPT_REC_VER 1

static bool rpt_put(uint8_t *out, size_t cap, size_t *at, const char *s, size_t max)
{
    const size_t n = strlen(s);
    if (n > max || *at + 1 + n > cap) return false;
    out[(*at)++] = (uint8_t)n;
    memcpy(out + *at, s, n);
    *at += n;
    return true;
}

static bool rpt_take(const uint8_t *b, size_t n, size_t *at, char *out, size_t cap)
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

static bool rpt_take_u16(const uint8_t *b, size_t n, size_t *at, uint16_t *out)
{
    if (*at + 2 > n) return false;
    *out = (uint16_t)(((uint16_t)b[*at] << 8) | b[*at + 1]);
    *at += 2;
    return true;
}

size_t orb_studio_core_rpt_rec_write(const orb_studio_rpt_t *r, uint8_t *out, size_t cap)
{
    if (!r || !out || cap < 1 || !r->dl_id[0] || !orb_studio_id_ok(r->dl_id) || r->outcome > 1 ||
        r->tries > ORB_STUDIO_RPT_TRIES_MAX) return 0;
    char cut[ORB_STUDIO_RPT_SENTENCE_MAX + 1];
    snprintf(cut, sizeof cut, "%.*s", ORB_STUDIO_RPT_SENTENCE_MAX, r->sentence);
    size_t at = 0;
    out[at++] = RPT_REC_VER;
    if (!rpt_put(out, cap, &at, r->dl_id, ORB_STUDIO_ID_MAX) || at + 1 > cap) return 0;
    out[at++] = r->outcome;
    if (!rpt_put(out, cap, &at, cut, ORB_STUDIO_RPT_SENTENCE_MAX)) return 0;
    if (at + 5 > cap) return 0;                     /* two counts and the tries */
    out[at++] = (uint8_t)(r->themes >> 8);
    out[at++] = (uint8_t)r->themes;
    out[at++] = (uint8_t)(r->apps >> 8);
    out[at++] = (uint8_t)r->apps;
    out[at++] = r->tries;
    return at;
}

bool orb_studio_core_rpt_rec_read(const uint8_t *b, size_t n, orb_studio_rpt_t *r)
{
    memset(r, 0, sizeof *r);
    size_t at = 1;
    if (!b || n < 3 || n > ORB_STUDIO_RPT_REC_MAX || b[0] != RPT_REC_VER) return false;
    if (!rpt_take(b, n, &at, r->dl_id, sizeof r->dl_id) || at + 1 > n) return false;
    r->outcome = b[at++];
    if (r->outcome > 1 || !rpt_take(b, n, &at, r->sentence, sizeof r->sentence)) return false;
    if (!rpt_take_u16(b, n, &at, &r->themes) || !rpt_take_u16(b, n, &at, &r->apps) || at + 1 > n) return false;
    r->tries = b[at++];
    if (at != n || r->tries > ORB_STUDIO_RPT_TRIES_MAX || !orb_studio_id_ok(r->dl_id)) {
        memset(r, 0, sizeof *r);
        return false;
    }
    return true;
}

int orb_studio_core_rpt_after(const orb_studio_rpt_t *r, bool heard)
{
    if (!r || !r->dl_id[0]) return ORB_STUDIO_RPT_CLEAR;  /* nothing owed: nothing to keep */
    if (heard) return ORB_STUDIO_RPT_CLEAR;
    return r->tries >= ORB_STUDIO_RPT_TRIES_MAX ? ORB_STUDIO_RPT_DROP : ORB_STUDIO_RPT_KEEP;
}

/* ---- BF7/BF8: worn ----------------------------------------------------------------------------------- */

/* v1.92 ruling 5 (design §6) appends the eighth word LAST: "store-only" is the answer a design
 * that went to the store and never to the glass reports, and the one word in the list this
 * function never returns about a device - orb_studio_core_worn() answers a claim it can make, and
 * a store-only send makes none. It is here so the report that carries it validates, journals
 * (step 4) and decodes, and so the site and the report agree on one spelling. */
static const char *const WORN_WHYS[] = { "no-app", "app-refused", "card-held", "overtaken", "glass-held",
                                         "timeout", "app-held", "store-only" };

bool orb_studio_core_worn_why_ok(const char *w)
{
    for (size_t i = 0; w && i < sizeof WORN_WHYS / sizeof WORN_WHYS[0]; i++)
        if (!strcmp(w, WORN_WHYS[i])) return true;
    return false;
}

static int worn_verdict(int show, int route, bool timed_out, const char **why)
{
    *why = NULL;
    if (show == ORB_STUDIO_SHOW_ON_GLASS) return 1;
    if (show == ORB_STUDIO_SHOW_NO_APP) { *why = "no-app"; return 0; }
    if (show == ORB_STUDIO_SHOW_REQUESTED) {
        switch (route) {
        case ORB_STUDIO_ROUTE_SHOWN:      return 1;
        case ORB_STUDIO_ROUTE_REFUSED:    *why = "app-refused"; return 0;
        case ORB_STUDIO_ROUTE_GLASS_HELD: *why = "glass-held";  return 0;
        case ORB_STUDIO_ROUTE_CARD_HELD:  *why = "card-held";   return 0;
        case ORB_STUDIO_ROUTE_OVERTAKEN:  *why = "overtaken";   return 0;
        default: break;
        }
    }
    if (!timed_out) return -1;
    *why = "timeout";
    return 0;
}

int orb_studio_core_worn(int show, int route, bool app_held, bool timed_out, const char **why)
{
    const int v = worn_verdict(show, route, timed_out, why);
    if (v == 0 && app_held) *why = "app-held";        /* BF8 §8.4: one word for the true cause */
    return v;
}

const char *orb_studio_core_show_row(bool found, bool installed, bool is_app)
{
    if (!found) return "missing";
    if (!installed) return "not-installed";
    if (!is_app) return "not-app";
    return NULL;
}

/* SH (orb-os-net docs/specs/sh-design.md §10): the check-in's `holds` arm,
 * {"themes":[{"id","serial","app"?,"faceS"?},...]}. The pairs are the ones the card listed, verbatim
 * (an id outside the grammar left out, an id twice sent once - the site refuses a theme named
 * twice), newest bake first (an unstated bake last, ties in the card's order), at most 64, cut
 * whole from the back to leave `reserve` bytes for the tail. `faceS` rides only when measured:
 * absent is "not measured", and 0 would be a claim that the theme never showed. */
#define CHECKIN_SORT_MAX (2 * ORB_STUDIO_THEMES_MAX)
static void put_checkin_holds(wr_t *w, const orb_studio_holds_t *h, size_t reserve)
{
    uint16_t ord[CHECKIN_SORT_MAX];
    int n = 0;
    for (int i = 0; i < h->n_themes && n < CHECKIN_SORT_MAX; i++) {
        const orb_studio_theme_t *t = &h->themes[i];
        if (!orb_studio_theme_id_ok(t->id)) continue;
        bool dup = false;
        for (int k = 0; k < n && !dup; k++)
            if (!strcmp(h->themes[ord[k]].id, t->id)) dup = true;
        if (dup) continue;
        const uint32_t b = t->baked_s;      /* a stable insertion: the newest bake first */
        int k = n;
        for (; k > 0; k--) {
            if (h->themes[ord[k - 1]].baked_s >= b) break;
            ord[k] = ord[k - 1];
        }
        ord[k] = (uint16_t)i;
        n++;
    }
    put(w, ",\"holds\":{\"themes\":[");
    int sent = 0;
    for (int k = 0; k < n && sent < ORB_STUDIO_THEMES_MAX && !w->bad; k++) {
        const orb_studio_theme_t *t = &h->themes[ord[k]];
        /* D54 (§0.18): the app rides after the serial and before the face seconds, for a site
         * that accepted it and for a theme whose app passes the slug grammar. */
        const bool app = h->theme_app && orb_studio_slug_ok(t->app);
        /* {"id":"<64>","serial":4294967295,"faceS":86400} and the comma: at most 108 bytes,
         * plus ,"app":"<32>" — 41 more — on the item that carries one. */
        if (w->n + 110 + (app ? 41 : 0) + reserve > w->cap) break;
        if (sent++) put(w, ",");
        put(w, "{\"id\":");
        put_str(w, t->id);
        put(w, ",\"serial\":");
        putf_u(w, t->serial);
        if (app) {
            put(w, ",\"app\":");
            put_str(w, t->app);
        }
        const int32_t fs = h->face_s[ord[k]];
        if (fs >= 0) {
            put(w, ",\"faceS\":");
            putf_u(w, (unsigned long)(fs > 86400 ? 86400 : fs));
        }
        put(w, "}");
    }
    put(w, "]}");
}

static const char *const RESET_WORDS[] = { "poweron", "panic", "brownout", "wdt", "sw", "other" };

int orb_studio_core_checkin_body(char *out, size_t cap, const orb_studio_holds_t *held,
                                 const orb_studio_telemetry_t *t)
{
    wr_t w = { out, cap, 0, cap == 0 };
    /* SH (sh-design §10): with the face arm the themes ride in `holds` instead (the site's
     * check-in grammar names `holds` and no top-level `themes`), so the BF35 writer below is
     * shown an unlisted card and stays silent. */
    orb_studio_holds_t arm;
    const orb_studio_holds_t *h = held;
    if (held && held->face_s) { arm = *held; arm.n_themes = -1; h = &arm; }
    if (!h || !h->firmware) return -1;
    put(&w, "{\"firmware\":");
    put_str(&w, h->firmware);
    put(&w, ",\"apps\":");
    put_apps(&w, h->apps, h->n_apps);
    put_lan(&w, h);   /* OM F1 (§3.1, F-D6): the check-in body gains `lan` (never `fetch`) */
    /* BF35 (v1.9.2 §4): the daily check-in carries the themes too - the one reader's whole
     * answer, the same shape the session body and a report's holds already use. Nothing
     * held says `"themes":[]` (present); a card that cannot be listed now (`n_themes` -1)
     * says nothing about its themes rather than an empty list the site would believe.
     * ,"freeKb":8digits + ,"telemetry":{...90 max...} + NUL — the most the tail can cost. */
    if (h->n_themes >= 0) {
        put(&w, ",\"themes\":");
        put_themes(&w, h, 110 + reach_cost(h, true));
    }
    /* SH: the face arm, where the themes rode - the same tail budget plus its closing "}".
     * A card that cannot be listed says nothing: no `holds` at all. */
    if (held->face_s && held->n_themes >= 0) put_checkin_holds(&w, held, 112 + reach_cost(held, true));
    put(&w, ",\"freeKb\":");
    putf_u(&w, clamp_kb(h->free_kb));
    put_reach(&w, h, true);
    if (!t || !t->on) {
        put(&w, ",\"telemetry\":false}");
    } else {
        const char *word = "other";
        for (size_t i = 0; i < sizeof RESET_WORDS / sizeof RESET_WORDS[0]; i++)
            if (t->last_reset && !strcmp(t->last_reset, RESET_WORDS[i])) word = RESET_WORDS[i];
        put(&w, ",\"telemetry\":{\"uptimeS\":");
        putf_u(&w, t->uptime_s);
        put(&w, ",\"resets\":");
        putf_u(&w, t->resets > 255 ? 255 : t->resets);
        put(&w, ",\"lastReset\":");
        put_str(&w, word);
        put(&w, ",\"heapMinKb\":");
        putf_u(&w, t->heap_min_kb > 65535 ? 65535 : t->heap_min_kb);
        put(&w, "}}");
    }
    return w.bad ? -1 : (int)w.n;
}

/* ---- BF35 (v1.9.2 §4): a holdings report the orb is owed ------------------------------------------- */

/* A holds change this boot has not told the site about. The debt is exactly one RAM bool:
 * surviving nothing is the design, because the boot that loses it reports its whole holds
 * anyway (the seed's report, BF20's session open). These three decide when the debt is
 * raised, whether a dial must pay it, and when it clears; the bool itself belongs to the
 * task in orb_studio.c. The header stays v1.9.1's until the v1.9.2 cut syncs it. */
void orb_studio_core_holds_mark(bool *dirty)
{
    if (dirty) *dirty = true;
}

bool orb_studio_core_holds_owed(const bool *dirty)
{
    return dirty != NULL && *dirty;
}

/* After a POST /report: it settles the debt only when the body it sent carried a fresh
 * gather AND the site answered; a refused, broken or holds-less report leaves it owed. */
void orb_studio_core_holds_fold(bool *dirty, bool carried_fresh, bool answered)
{
    if (dirty && carried_fresh && answered) *dirty = false;
}

/* v1.9.16d W7: a pushed holds report that did not go, tried again rather than left for the next
 * session or the daily check-in. The bench's Clock install from Orb Manager met a card the next
 * upload (its theme) held, so the report carried nothing and was dropped: the site then offered
 * "Also install Clock". A busy card is tried every 5 s for two minutes (an upload holds it for
 * tens of seconds); a call that failed (no client, the network, a refusal) after 30, 60 and 120 s.
 * `tries` is how many retries have already gone; 0 = stop, the session or check-in pays it. */
#define HOLDS_BUSY_RETRY_S   5u
#define HOLDS_BUSY_TRIES     24u
#define HOLDS_FAIL_RETRY_S   30u
#define HOLDS_FAIL_TRIES     3u
uint32_t orb_studio_core_holds_retry_s(bool card_busy, unsigned tries)
{
    if (card_busy) return tries < HOLDS_BUSY_TRIES ? HOLDS_BUSY_RETRY_S : 0;
    return tries < HOLDS_FAIL_TRIES ? HOLDS_FAIL_RETRY_S << tries : 0;
}

/* ---- the schedule and the words ----------------------------------------------------------------- */

#define HOUR_US (3600LL * 1000000)

int64_t orb_studio_core_checkin_first(int64_t boot_us, uint32_t rnd)
{
    return boot_us + HOUR_US + (int64_t)(rnd % (24u * 3600u + 1u)) * 1000000;
}

int64_t orb_studio_core_checkin_next(int64_t now_us, uint32_t rnd)
{
    return now_us + 24 * HOUR_US + ((int64_t)(rnd % 3601u) - 1800) * 1000000;
}

uint32_t orb_studio_core_checkin_busy_ms(uint32_t retry_after_s, uint32_t *step_ms)
{
    uint32_t step = *step_ms;
    if (step < ORB_STUDIO_CI_BUSY_MIN_MS) step = ORB_STUDIO_CI_BUSY_MIN_MS;
    if (step > ORB_STUDIO_CI_BUSY_MAX_MS) step = ORB_STUDIO_CI_BUSY_MAX_MS;
    *step_ms = step >= ORB_STUDIO_CI_BUSY_MAX_MS / 2u ? ORB_STUDIO_CI_BUSY_MAX_MS : step * 2u;
    const uint32_t ra = retry_after_s > ORB_STUDIO_CI_RA_MAX_S ? ORB_STUDIO_CI_RA_MAX_S : retry_after_s;
    const uint32_t ra_ms = ra * 1000u;                        /* 86,400,000: fits 32 bits */
    return ra_ms > step ? ra_ms : step;
}

int64_t orb_studio_core_reach_checkin_at(int64_t now_us, int64_t last_us, bool pending, int64_t pending_at)
{
    if (pending) return pending_at;                         /* later flips coalesce */
    int64_t at = now_us + ORB_STUDIO_REACH_SETTLE_US;
    if (last_us && last_us + ORB_STUDIO_REACH_GAP_US > at) at = last_us + ORB_STUDIO_REACH_GAP_US;
    return at;
}

/* Text for the glass: printable ASCII only (orb_confirm's rule), a slug or version that is not
 * would not have passed the reader. */
static void cat(char *out, size_t cap, const char *s)
{
    const size_t n = strlen(out);
    if (n + 1 >= cap) return;
    snprintf(out + n, cap - n, "%s", s);
}

/* ---- OM F3 (docs/specs/om-fw-design.md §2, §4): the glass's fetch-and-confirm words.
 * One pure table, the byte-for-byte mirror of the orb.link.* rows of this flow in
 * main/net/words.en.json; tools/host_om_words_test.py pins both directions, and a caller
 * reads only this C copy. Placeholders: APPNAME, VERSION (bare, as the cable line's),
 * {caps} and {size}. The rows after work-gone are the sentences a work report sends the site
 * (review F6); the lower-case ones keep the bytes the site already read. */
static const struct { const char *key; const char *text; } s_link_words[] = {
    { "orb.link.add-app-title",    "Add app?" },
    { "orb.link.add-app",          "A site wants to add APPNAME (VERSION). Caps: {caps}. Confirm on the orb." },
    { "orb.link.add-app-nothing",  "The site's app file could not be read. Nothing was changed." },
    { "orb.link.update-app-title", "Update app?" },
    { "orb.link.update-app",       "A site wants to update APPNAME to VERSION. Caps: {caps}. Confirm on the orb." },
    { "orb.link.firmware-title",   "New firmware?" },
    { "orb.link.firmware",         "Firmware VERSION is offered ({size}). Confirm on the orb." },
    { "orb.link.work-not-newer",   "That is not newer than the firmware already here." },
    { "orb.link.work-not-now",     "The update was not confirmed. Nothing was changed." },
    { "orb.link.work-no-slot",     "The orb has no free app slot. Nothing was changed." },
    { "orb.link.work-no-room",     "The card has no room for that. Nothing was changed." },
    { "orb.link.work-gone",        "The site no longer offers that." },
    { "orb.link.work-app-not-newer", "That is not newer than the app already here." },
    { "orb.link.work-broke-off",    "the download broke off" },
    { "orb.link.work-site-refused", "the site refused the download" },
    { "orb.link.work-damaged",      "the download was damaged" },
    { "orb.link.work-no-memory",    "the orb is short on memory" },
    { "orb.link.work-ota-busy",     "the orb is already taking an update" },
    { "orb.link.work-install-busy", "the orb is busy with another install" },
    { "orb.link.work-not-app",      "not a valid app file" },
    { "orb.link.work-refused",      "the orb refused" },
    { "orb.link.work-other-app",    "That file is another app, not this one. Nothing was changed." },
    /* v1.9.10 (bench v1.9.9 B2): the session's one update question, its counter and the busy site */
    { "orb.link.updates-title",     "UPDATES" },
    { "orb.link.updates-apps-fw",   "Update APPS and firmware VERSION? The orb restarts once." },
    { "orb.link.updates-apps",      "Update APPS? The orb may restart once." },
    { "orb.link.updates-fw",        "Update the firmware to VERSION? The orb restarts once." },
    { "orb.link.updates-fw-cable",  "Firmware VERSION needs the cable (/setup)." },
    { "orb.link.updates-count",     "COUNT apps" },
    { "orb.link.pill-step",         "update {x}/{n}" },
    { "orb.link.pill-fw-step",      "firmware {x}/{n}" },
    { "orb.link.work-site-busy",    "the site was busy; the orb asks again later" },
    /* v1916 (app-platform-plan §72): what a kept app says, and a theme file for another app */
    { "orb.link.seed-has-app",      "this orb already has APPNAME" },
    { "orb.link.seed-removed",      "APPNAME was removed from this orb, so the seed left it off" },
    { "orb.link.seed-newer",        "this orb has a newer APPNAME than the seed" },
    { "orb.link.seed-theme-other-app", "that theme file is for another app; nothing was worn" },
    /* D53 (app-platform-plan §0.17): the approved firmware's restart notice, and the sentence a
     * cancelled restart reports. The title is the glass's 15-char cap; the body is the owner's
     * own words, byte for byte. */
    { "orb.link.fw-notice-title",   "Firmware update" },
    { "orb.link.fw-notice",         "Restarting to update in 10 s. Turn to cancel." },
    { "orb.link.work-cancelled",    "The restart was cancelled on the orb. Nothing was changed." },
};

const char *orb_studio_core_word(const char *key)
{
    if (!key) return NULL;
    for (unsigned i = 0; i < sizeof s_link_words / sizeof s_link_words[0]; i++)
        if (!strcmp(s_link_words[i].key, key)) return s_link_words[i].text;
    return NULL;
}

/* out = tpl with the first stand of each mark filled by its value; a NULL value fills "".
 * Cut to fit, always terminated; a NULL tpl leaves out empty. */
static void word_fill(char *out, size_t cap, const char *tpl,
                      const char *m1, const char *v1, const char *m2, const char *v2,
                      const char *m3, const char *v3)
{
    const struct { const char *m; const char *v; } p[3] = { { m1, v1 }, { m2, v2 }, { m3, v3 } };
    if (!out || !cap) return;
    out[0] = '\0';
    if (!tpl) return;
    size_t n = 0;
    const char *s = tpl;
    while (*s && n + 1 < cap) {
        const char *val = NULL;
        for (unsigned k = 0; k < 3 && !val; k++) {
            if (!p[k].m) continue;
            const size_t ml = strlen(p[k].m);
            if (!strncmp(s, p[k].m, ml)) {
                val = p[k].v ? p[k].v : "";
                s += ml;
                const size_t room = cap - n;
                const int w = snprintf(out + n, room, "%s", val);
                if (w < 0) { val = NULL; break; }
                n += (size_t)w >= room ? room - 1 : (size_t)w;
            }
        }
        if (!val) out[n++] = *s++;
    }
    out[n] = '\0';
}

void orb_studio_core_word_fill(char *out, size_t cap, const char *key,
                               const char *m1, const char *v1, const char *m2, const char *v2,
                               const char *m3, const char *v3)
{
    word_fill(out, cap, orb_studio_core_word(key), m1, v1, m2, v2, m3, v3);
}

void orb_studio_core_prompt(const orb_studio_updates_t *u, char *out, size_t cap)
{
    if (!out || !cap) return;
    out[0] = 0;
    if (!u) return;
    /* v1.9.10 (bench v1.9.9 B2): one question that says what one press does, every step of it
     * named, and how often the orb restarts. The knob's own line under the card says press and
     * turn, so the body carries no second set of knob words. */
    const bool fw_now = u->fw && !u->fw_cable;
    char apps[ORB_STUDIO_PROMPT_MAX + 1] = "";
    if (u->n > 1) {
        char count[12];
        snprintf(count, sizeof count, "%d", u->n);
        word_fill(apps, sizeof apps, orb_studio_core_word("orb.link.updates-count"),
                  "COUNT", count, NULL, NULL, NULL, NULL);
        cat(apps, sizeof apps, " (");
    }
    /* the list is cut with an ellipsis so the whole question still fits the card */
    const size_t room = cap > 100 ? cap - 100 : 0;
    for (int i = 0; i < u->n; i++) {
        char item[ORB_STUDIO_SLUG_MAX + ORB_STUDIO_VER_MAX + 8];
        const char *v = u->a[i].version;
        snprintf(item, sizeof item, "%s%s %s%s", i ? ", " : "", u->a[i].slug, *v == 'v' ? "" : "v", v);
        if (strlen(apps) + strlen(item) + 6 >= room) {
            cat(apps, sizeof apps, i ? ", ..." : "...");
            break;
        }
        cat(apps, sizeof apps, item);
    }
    if (u->n > 1) cat(apps, sizeof apps, ")");
    const char *key = u->n && fw_now ? "orb.link.updates-apps-fw"
                    : u->n           ? "orb.link.updates-apps"
                    : fw_now         ? "orb.link.updates-fw" : NULL;
    if (key)
        word_fill(out, cap, orb_studio_core_word(key), "APPS", apps,
                  "VERSION", u->fw_version, NULL, NULL);
    if (u->fw && u->fw_cable) {
        char fw[ORB_STUDIO_FW_MAX + 48];
        word_fill(fw, sizeof fw, orb_studio_core_word("orb.link.updates-fw-cable"),
                  "VERSION", u->fw_version, NULL, NULL, NULL, NULL);
        if (out[0] && strlen(out) + 1 + strlen(fw) < cap) cat(out, cap, " ");
        if (strlen(out) + strlen(fw) < cap) cat(out, cap, fw);
    }
}

int orb_studio_core_steps(int n_apps, bool fw_now) { return (n_apps > 0 ? n_apps : 0) + (fw_now ? 1 : 0); }

uint32_t orb_studio_core_dl_busy_ms(bool transport_ok, int status, uint32_t retry_after_s,
                                    int tries_done, uint32_t rnd)
{
    if (!transport_ok || (status != 429 && status != 503)) return 0;   /* not a busy site */
    if (tries_done < 1 || tries_done >= ORB_STUDIO_DL_BUSY_TRIES) return 0;   /* tries spent */
    uint32_t sec = retry_after_s ? retry_after_s : ORB_STUDIO_RA_DEFAULT_S;
    if (sec > ORB_STUDIO_DL_BUSY_CAP_S) sec = ORB_STUDIO_DL_BUSY_CAP_S;
    const uint32_t base = sec * 1000u;
    uint32_t ms = base + (uint32_t)((uint64_t)base * (rnd % 2001u) / 10000u);   /* + 0..20 % */
    if (ms > ORB_STUDIO_DL_BUSY_CAP_S * 1000u) ms = ORB_STUDIO_DL_BUSY_CAP_S * 1000u;
    return ms;
}

void orb_studio_core_notice(const orb_studio_updates_t *u, char *out, size_t cap)
{
    if (!out || !cap) return;
    out[0] = 0;
    if (!u) return;
    if (u->n) {
        const char *v = u->a[0].version;
        snprintf(out, cap, "%s %s%s available", u->a[0].slug, *v == 'v' ? "" : "v", v);
        if (u->n > 1) {
            char more[24];
            snprintf(more, sizeof more, " (+%d more)", u->n - 1);
            cat(out, cap, more);
        }
    } else if (u->fw) {
        snprintf(out, cap, "firmware %s: use the cable (/setup)", u->fw_version);
    }
}
