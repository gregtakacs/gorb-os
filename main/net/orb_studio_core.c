/* Studio Mode's decisions — contract in orb_studio_core.h, design in orb-os-net
 * docs/specs/o3-delivery-design.md §3 and §9, as built in docs/specs/o3-delivery-firmware.md.
 * Pure C: tools/host_studio_test.py compiles it as is. */
#include "orb_studio_core.h"

#include <stdio.h>
#include <string.h>

#include "orb_claim_core.h"   /* SM: O1's origin grammar, which site B's origin must pass */
#include "orb_json.h"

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

/* ---- the work answer (§3.2, §9.4 step 1) ----------------------------------------------------- */

/* One delivery object, opened at depth d (its members at d + 1). */
static bool read_delivery(orb_json_t *j, int d, uint32_t theme_max, orb_studio_delivery_t *o)
{
    unsigned seen = 0;
    orb_json_tok_t t;
    memset(o, 0, sizeof *o);
    for (;;) {
        const int32_t r = orb_json_next(j, &t);
        if (r == ORB_JSON_ERROR || r == ORB_JSON_END) return false;
        if (r == ORB_JSON_OBJ_END && t.depth == d) break;
        if (key_is(&t, "id")) {
            if (!once(&seen, 1) || !take_str(&t, r, o->id, sizeof o->id) || !orb_studio_id_ok(o->id))
                return false;
        } else if (key_is(&t, "kind")) {
            if (!once(&seen, 2) || !take_str(&t, r, o->kind, sizeof o->kind) || !kind_ok(o->kind))
                return false;
        } else if (key_is(&t, "size")) {
            if (!once(&seen, 4) || !take_size(&t, r, theme_max, &o->size)) return false;
        } else if (key_is(&t, "sha256")) {
            if (!once(&seen, 8) || !take_str(&t, r, o->sha256, sizeof o->sha256) || !sha_ok(o->sha256))
                return false;
        } else if (key_is(&t, "overwrite")) {
            if (!once(&seen, 16) || (r != ORB_JSON_TRUE && r != ORB_JSON_FALSE)) return false;
            o->overwrite = r == ORB_JSON_TRUE;
        } else if (!skip_value(j, r)) {
            return false;
        }
    }
    if (seen != 31) return false;                  /* every one of the five, each once */
    o->takeable = !strcmp(o->kind, "theme");
    return true;
}

int orb_studio_core_work(const char *body, size_t len, bool over, uint32_t theme_max,
                         orb_studio_work_t *w)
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
                if (!read_delivery(&j, 2, theme_max, &w->d[w->n])) goto bad;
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

/* ---- the session and check-in answers (§3.1, §3.6) -------------------------------------------- */

/* updates.firmware: null, or {version, cable}. Opened at depth d. */
static bool read_fw(orb_json_t *j, int d, orb_studio_updates_t *u)
{
    unsigned seen = 0;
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
            u->fw_cable = r == ORB_JSON_TRUE;
        } else if (!skip_value(j, r)) {
            return false;
        }
    }
    if (!(seen & 1)) return false;
    /* O3 has no firmware over the air: whatever the answer says, it needs the cable. */
    u->fw_cable = true;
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

/* The seed object's own text (one object, already skipped whole by the answer's reader). */
static bool read_seed(const char *b, size_t n, uint32_t app_max, uint32_t theme_max, orb_studio_seed_t *s)
{
    orb_json_t j;
    orb_json_tok_t t;
    unsigned seen = 0;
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
        } else if (!skip_value(&j, r)) {
            return false;
        }
    }
    if (!(seen & 1) || !tail_clean(&j)) return false;
    s->on = true;
    return true;
}

/* B11: "orb": {"name": …}, opened at depth 1. A name that breaks the grammar is left out. */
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
        } else if (!notice && key_is(&t, "seed")) {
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
            } else {
                seed_at = NULL;
            }
        } else if (!skip_value(&j, r)) {
            goto bad;
        }
    }
    if (!tail_clean(&j)) goto bad;
    if (seed_at && !seed_twice && !read_seed(seed_at, seed_n, app_max, theme_max, &u->seed))
        memset(&u->seed, 0, sizeof u->seed);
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

int orb_studio_core_checkin(const char *body, size_t len, bool over, orb_studio_updates_t *u)
{
    return read_answer(body, len, over, true, 0, 0, u);
}

int orb_studio_core_seed_plan(const orb_studio_seed_t *s, bool has_clock, int mark)
{
    if (!s || !s->on) return ORB_STUDIO_SEED_NONE;
    if (!has_clock) return ORB_STUDIO_SEED_BOTH;
    if (mark != 1) return ORB_STUDIO_SEED_SKIP;          /* the owner's own clock: never touched */
    return s->theme ? ORB_STUDIO_SEED_THEME : ORB_STUDIO_SEED_DONE;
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
        if (!orb_studio_slug_ok(apps[i].slug) || !orb_studio_version_ok(apps[i].version)) continue;
        bool dup = false;                        /* §3: no slug twice */
        for (int k = 0; k < i; k++)
            if (apps[k].slug && !strcmp(apps[k].slug, apps[i].slug)) dup = true;
        if (dup) continue;
        if (sent++) put(w, ",");
        put(w, "{\"slug\":");
        put_str(w, apps[i].slug);
        put(w, ",\"version\":");
        put_str(w, apps[i].version);
        put(w, "}");
    }
    put(w, "]");
}

static uint32_t clamp_kb(uint32_t kb) { return kb > ORB_STUDIO_FREEKB_MAX ? ORB_STUDIO_FREEKB_MAX : kb; }

/* The themes held on the card, in the shape the site's Apps row already shows for apps: the
 * id the site named the theme by, and the serial it carries. One writer for both bodies that
 * carry them - a report's `holds` (§3.5) and, since BF20 (§20), the session's own `themes`.
 * Cut from the back to leave `reserve` bytes for the tail: a body too full for the array
 * says so by being short, and the site still learns what it can believe. */
static void put_themes(wr_t *w, const orb_studio_holds_t *h, size_t reserve)
{
    put(w, "[");
    int sent = 0;
    for (int i = 0; i < h->n_themes && sent < ORB_STUDIO_THEMES_MAX && !w->bad; i++) {
        const orb_studio_theme_t *t = &h->themes[i];
        if (!orb_studio_theme_id_ok(t->id)) continue;
        /* {"id":"<64>","serial":4294967295} and the comma between: at most 99 bytes. */
        if (w->n + 100 + reserve > w->cap) break;
        if (sent++) put(w, ",");
        put(w, "{\"id\":");
        put_str(w, t->id);
        put(w, ",\"serial\":");
        putf_u(w, t->serial);
        put(w, "}");
    }
    put(w, "]");
}

int orb_studio_core_session_body(char *out, size_t cap, const orb_studio_holds_t *h, bool ask)
{
    wr_t w = { out, cap, 0, cap == 0 };
    if (!h || !h->firmware) return -1;
    put(&w, "{\"firmware\":");
    put_str(&w, h->firmware);
    put(&w, ",\"apps\":");
    put_apps(&w, h->apps, h->n_apps);
    /* BF20 (§20): what themes the card holds, in the shape the Apps row already reads for
     * apps. A card that cannot be listed now (`n_themes` is -1) says nothing about its
     * themes at all rather than an empty list the site would believe.
     * ,"freeKb":999999,"ask":true} — the most the rest of this body can cost. */
    if (h->n_themes >= 0) {
        put(&w, ",\"themes\":");
        put_themes(&w, h, 31);
    }
    put(&w, ",\"freeKb\":");
    putf_u(&w, clamp_kb(h->free_kb));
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
    if (r->holds) {
        if (!r->holds->firmware) return -1;
        put(&w, parts++ ? ",\"holds\":" : "\"holds\":");
        put_holds(&w, r->holds, 24);   /* "],\"freeKb\":" (11) + 8 digits + "}}" + NUL */
    }
    put(&w, "}");
    return (w.bad || parts == 0) ? -1 : (int)w.n;
}

static const char *const RESET_WORDS[] = { "poweron", "panic", "brownout", "wdt", "sw", "other" };

int orb_studio_core_checkin_body(char *out, size_t cap, const orb_studio_holds_t *h,
                                 const orb_studio_telemetry_t *t)
{
    wr_t w = { out, cap, 0, cap == 0 };
    if (!h || !h->firmware) return -1;
    put(&w, "{\"firmware\":");
    put_str(&w, h->firmware);
    put(&w, ",\"apps\":");
    put_apps(&w, h->apps, h->n_apps);
    put(&w, ",\"freeKb\":");
    putf_u(&w, clamp_kb(h->free_kb));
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

/* Text for the glass: printable ASCII only (orb_confirm's rule), a slug or version that is not
 * would not have passed the reader. */
static void cat(char *out, size_t cap, const char *s)
{
    const size_t n = strlen(out);
    if (n + 1 >= cap) return;
    snprintf(out + n, cap - n, "%s", s);
}

void orb_studio_core_prompt(const orb_studio_updates_t *u, char *out, size_t cap)
{
    if (!out || !cap) return;
    out[0] = 0;
    if (!u) return;
    for (int i = 0; i < u->n; i++) {
        char item[ORB_STUDIO_SLUG_MAX + ORB_STUDIO_VER_MAX + 8];
        const char *v = u->a[i].version;
        snprintf(item, sizeof item, "%s%s %s%s", i ? ", " : "", u->a[i].slug, *v == 'v' ? "" : "v", v);
        if (strlen(out) + strlen(item) + 48 >= cap) {     /* room for the tail below */
            cat(out, cap, i ? ", ..." : "...");
            break;
        }
        cat(out, cap, item);
    }
    if (u->n) cat(out, cap, ". ");
    if (u->fw) {
        char fw[ORB_STUDIO_FW_MAX + 48];
        snprintf(fw, sizeof fw, "firmware %s needs the cable (/setup). ", u->fw_version);
        if (strlen(out) + strlen(fw) + 32 < cap) cat(out, cap, fw);
    }
    if (u->n) cat(out, cap, "push: update now  turn: not now");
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
