#!/usr/bin/env python3
"""host_studio_test.py — Studio Mode, the site's delivery road to the orb (O3), on host gcc.

main/net/orb_studio_core.c is every decision Studio Mode makes: the judgement of each answer
(a status, Retry-After, the failure run), the session, work and check-in answers read as one
bounded JSON object, the session's state machine (the 15 s poll and its jitter, the 15-minute
idle timer, how a session ends), a download's length and hash verdict and the ring value its
bytes earn (§17), the bodies the orb
sends and the check-in's schedule. It is pure C with the clock and the randomness passed in, so
it is compiled VERBATIM here beside main/app/orb_json.c and a harness that drives the firmware
hostile cases F1-F7 of orb-os-net docs/specs/o3-delivery-design.md §10 — no radio, no site.

The lints then pin what a host build cannot see: no call without the link; the token never
reaches a log, a print or a LAN answer; nothing is filed on the card before the hash matched;
the update run stops at its first failure and installs through the installer's own signature
check; the 401 erase runs on the radio task; usage data is the link's (owner ruling R1): no
setting, no serial verb, no menu row. --mutations
proves the checks bite.

Review fixes F2/F4 (docs/specs/om-fw-design.md §6.1) are driven, not linted: fw_sink,
fetch_firmware, staged_caps, run_app_work and update_app are lifted verbatim out of orb_studio.c
and run against the real stager, core and .orbapp reader (glue_checks).

Run:  python3 tools/host_studio_test.py              (rc 0 = pass)
      python3 tools/host_studio_test.py --mutations  (also prove the checks bite)
"""
import atexit
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NET = os.path.join(ROOT, "main", "net")
CORE = os.path.join(NET, "orb_studio_core.c")
JSON_C = os.path.join(ROOT, "main", "app", "orb_json.c")
CLAIM_C = os.path.join(NET, "orb_claim_core.c")   # SM: the move grammar is O1's
# D54: the bodies the pre-D54 core wrote with no `accepts` (captured from it once, at the slice's
# landing): a no-accept body must stay exactly these bytes, so an old site sees no change.
D54_PARITY = os.path.join(HERE, "host_studio_d54_parity.json")

RAN = [0]                                 # checks run, for the summary line
QUIET = False                             # a mutant's sanitizer report is its death, not news
THEME_MAX = 0x00800000 + 0x20000          # ORB_THEME_UPLOAD_MAX (orb_theme.h), pinned below
APP_MAX = 3000000
OM_WORDS_N = 38                           # s_link_words: the OM glass words + the work reports' (host_om_words_test.py)

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "orb_studio_core.h"

static orb_studio_sm_t sm;

/* BF35 (v1.9.2 §4): the holds-dirty seam, declared here because the header stays v1.9.1's
 * until the v1.9.2 cut syncs it — the same forward-declaration seam the glue file uses. */
void orb_studio_core_holds_mark(bool *dirty);
bool orb_studio_core_holds_owed(const bool *dirty);
void orb_studio_core_holds_fold(bool *dirty, bool carried_fresh, bool answered);
uint32_t orb_studio_core_holds_retry_s(bool card_busy, unsigned tries);
static bool s_dirty;

static int unhexb(const char *h, char *out, size_t cap)
{
    size_t n = strlen(h);
    if (n == 1 && h[0] == '-') { out[0] = 0; return 0; }
    if (n % 2 || n / 2 + 1 > cap) return -1;
    for (size_t i = 0; i < n / 2; i++) { unsigned v; if (sscanf(h + 2 * i, "%2x", &v) != 1) return -1; out[i] = (char)v; }
    out[n / 2] = 0;
    return (int)(n / 2);
}

/* "k=v" lines, for the body builders */
static char kv_buf[16384];
static const char *kv(const char *k)
{
    size_t kl = strlen(k);
    for (char *p = kv_buf; p && *p; ) {
        char *nl = strchr(p, '\n');
        if (!strncmp(p, k, kl) && p[kl] == '=') {
            /* D54: a 64-item card with apps is 7 kB; 32 slots, because parse_holds alone now
             * reads 13 keys (kvn's too) and the firmware string must outlive them */
            static char v[32][8192]; static int vi;
            char *o = v[vi++ & 31];
            size_t n = nl ? (size_t)(nl - p - kl - 1) : strlen(p + kl + 1);
            memcpy(o, p + kl + 1, n); o[n] = 0;
            return o;
        }
        p = nl ? nl + 1 : NULL;
    }
    return NULL;
}
static long kvn(const char *k, long d) { const char *v = kv(k); return v ? strtol(v, NULL, 10) : d; }

static orb_studio_app_t   apps[64];
static char               app_s[64][128], app_v[64][128];
static orb_studio_theme_t themes[80];
static char               theme_s[80][128];
static char               theme_a[80][64];      /* D54: the theme's app, "id=serial=app" */
static int32_t            face_v[80];           /* SH: the face arm, "125,-1,0,..." */
static orb_studio_app_upd_t decl[40];

/* "slug=ver;slug=ver" */
static int parse_apps(const char *s, orb_studio_app_t *out, int max)
{
    int n = 0;
    while (s && *s && n < max) {
        const char *e = strchr(s, ';'); size_t len = e ? (size_t)(e - s) : strlen(s);
        char item[128]; if (len >= sizeof item) len = sizeof item - 1;
        memcpy(item, s, len); item[len] = 0;
        char *eq = strchr(item, '=');
        if (eq) { *eq = 0; snprintf(app_s[n], 128, "%s", item); snprintf(app_v[n], 128, "%s", eq + 1);
                  size_t vl = strlen(app_v[n]); out[n].held = vl && app_v[n][vl - 1] == '!';   /* BF8: "v1.0.0!" = held */
                  if (out[n].held) app_v[n][vl - 1] = 0;
                  out[n].slug = app_s[n]; out[n].version = app_v[n]; n++; }
        s = e ? e + 1 : NULL;
    }
    return n;
}

static int parse_holds(orb_studio_holds_t *h)
{
    if (!kv("holds_fw")) return 0;
    memset(h, 0, sizeof *h);
    h->firmware = kv("holds_fw");
    h->apps = apps; h->n_apps = parse_apps(kv("holds_apps"), apps, 64);
    h->themes = themes;
    h->theme_app = kvn("holds_theme_app", 0) != 0;   /* D54: the site accepted "themeApp" */
    const char *s = kv("holds_themes"); int n = 0;
    if (s && !strcmp(s, "-")) s = NULL, n = -1;   /* BF35: "-" = the card would not list */
    while (s && *s && n < 80) {
        const char *e = strchr(s, ';'); size_t len = e ? (size_t)(e - s) : strlen(s);
        char item[224]; if (len >= sizeof item) len = sizeof item - 1;
        memcpy(item, s, len); item[len] = 0;
        char *eq = strchr(item, '=');
        if (eq) { *eq = 0; size_t idl = strlen(item); if (idl >= sizeof theme_s[n]) idl = sizeof theme_s[n] - 1;
                  memcpy(theme_s[n], item, idl); theme_s[n][idl] = 0; themes[n].id = theme_s[n];
                  themes[n].serial = (uint32_t)strtoul(eq + 1, NULL, 10);
                  char *app = strchr(eq + 1, '=');          /* D54: "id=serial=app" */
                  themes[n].app = NULL;
                  if (app) { *app = 0; const char *av = app + 1;
                             size_t al = strlen(av); if (al >= sizeof theme_a[n]) al = sizeof theme_a[n] - 1;
                             memcpy(theme_a[n], av, al); theme_a[n][al] = 0;
                             themes[n].app = theme_a[n]; }
                  n++; }
        s = e ? e + 1 : NULL;
    }
    h->n_themes = n;
    /* SH §10: the face arm, one number per theme listed ("-1" = not measured); absent, the
     * check-in is v1.9.2's top-level `themes`. */
    const char *f = kv("holds_face");
    if (f && strcmp(f, "-")) {
        for (int i = 0; i < 80; i++) face_v[i] = -1;      /* a shorter list: the rest unmeasured */
        int i = 0;
        for (const char *p = f; i < 80 && p; i++) {
            char *q = NULL;
            face_v[i] = (int32_t)strtol(p, &q, 10);
            p = (q && *q == ',') ? q + 1 : NULL;
        }
        h->face_s = face_v;
    }
    h->free_kb = (uint32_t)strtoul(kv("holds_free") ? kv("holds_free") : "0", NULL, 10);
    h->lan_ip = kv("holds_lan");        /* NULL = leave `lan` out; else the core decides */
    h->fetch = kvn("holds_fetch", 0);   /* OM F1: the session body's `fetch` */
    h->reach = (int8_t)kvn("holds_reach", 0);   /* wake 2b: 1 off, 2 on, 0 unsaid (the core's enum) */
    h->wake = kv("holds_wake");                 /* wake 2b: the check-in's echo */
    return 1;
}

static void print_upd(int r, const orb_studio_updates_t *u)
{
    printf("UPD %d %d %d %s %d", r, u->fw, u->fw_cable, u->fw ? u->fw_version : "", u->n);
    for (int i = 0; i < u->n; i++)
        printf(" %s,%s,%s,%u,%s", u->a[i].slug, u->a[i].version, u->a[i].id[0] ? u->a[i].id : "-",
               u->a[i].size, u->a[i].sha256[0] ? u->a[i].sha256 : "-");
    printf(" FW %u %s WORK %d\n", u->fw_size, u->fw_sha256[0] ? u->fw_sha256 : "-", u->work);
}

/* v1916: the whole seed as read, apps and all, on one line; and the SEEDAPP staging area. */
static void print_seed16(int r, int nupd, const orb_studio_seed_t *s)
{
    printf("SDUMP %d on=%d full=%d n=%d app=%u,%s th=%d,%u,%s upd=%d", r, s->on, s->full, s->n_apps,
           s->app_size, s->on && s->app_sha256[0] ? s->app_sha256 : "-", s->theme, s->theme_size,
           s->theme && s->theme_sha256[0] ? s->theme_sha256 : "-", nupd);
    for (int i = 0; i < s->n_apps; i++) {
        const orb_studio_seed_app_t *a = &s->apps[i];
        printf(" A%d %s %s %u %s %d", i, a->slug, a->version[0] ? a->version : "-", a->size,
               a->sha256[0] ? a->sha256 : "-", a->n_themes);
        for (int k = 0; k < a->n_themes; k++)
            printf(" F%d.%d %s %u %s", i, k, a->themes[k].name[0] ? a->themes[k].name : "-",
                   a->themes[k].size, a->themes[k].sha256[0] ? a->themes[k].sha256 : "-");
    }
    printf("\n");
}

static void print_ax16(const orb_studio_order_apps_t *x)
{
    printf(" %d", x->n);
    for (int i = 0; i < x->n; i++)
        printf(" %s:%d:%s:%s:%s", x->a[i].slug, x->a[i].n_themes, x->a[i].sha_app,
               x->a[i].n_themes > 0 ? x->a[i].sha_theme[0] : "-",
               x->a[i].n_themes > 1 ? x->a[i].sha_theme[1] : "-");
}

static orb_studio_order_apps_t g_ax;      /* v1916: the SEEDAPP staging area the '@' words share */

int main(void)
{
    static char ln[65536];
    static char body[20000];
    static char out[20000];
    orb_studio_sm_init(&sm);
    while (fgets(ln, sizeof ln, stdin)) {
        ln[strcspn(ln, "\n")] = 0;
        char op = ln[0];
        const char *a = ln + (ln[0] && ln[1] ? 2 : 1);
        long long now = 0; unsigned rnd = 0;
        if (op == 'I') { orb_studio_sm_init(&sm); puts("INIT"); }
        else if (op == 'S') { int ask; sscanf(a, "%lld %d", &now, &ask);
            const bool r = orb_studio_sm_start(&sm, ask, now);
            printf("START %d %d %d\n", r, sm.state, sm.ask); }
        else if (op == 'P') { sscanf(a, "%lld %u", &now, &rnd); orb_studio_sm_opened(&sm, now, rnd);
            printf("OPENED %d %lld\n", sm.state, (long long)sm.next_us); }
        else if (op == 'Q') { sscanf(a, "%lld %u", &now, &rnd); orb_studio_sm_polled(&sm, now, rnd);
            printf("POLLED %d %lld\n", sm.state, (long long)sm.next_us); }
        else if (op == 'D') { sscanf(a, "%lld", &now); orb_studio_sm_delivery(&sm, now); puts("DELIV"); }
        else if (op == 'Z') { sscanf(a, "%lld", &now); orb_studio_sm_pause(&sm, now); printf("PAUSE %d\n", sm.updating); }
        else if (op == 'Y') { sscanf(a, "%lld", &now); orb_studio_sm_resume(&sm, now); printf("RESUME %d\n", sm.updating); }
        else if (op == 'X') { sscanf(a, "%lld", &now); const bool r = orb_studio_sm_expire(&sm, now);
            printf("EXPIRE %d %d %d\n", r, sm.state, sm.why); }
        else if (op == 'L') { sscanf(a, "%lld", &now); printf("LEFT %d\n", orb_studio_sm_left_s(&sm, now)); }
        else if (op == 'W') { sscanf(a, "%lld", &now); printf("WAIT %u\n", orb_studio_sm_wait_ms(&sm, now)); }
        else if (op == 'T') { int why; sscanf(a, "%d", &why); orb_studio_sm_stop(&sm, why);
            printf("STOP %d %d\n", sm.state, sm.why); }
        else if (op == 'J') { int ok, st; unsigned ra; sscanf(a, "%d %d %u %u", &ok, &st, &ra, &rnd);
            uint32_t w = 99;
            const int v = orb_studio_core_judge(&sm, ok, st, ra, rnd, &w);
            printf("JUDGE %d %u %d %d %d\n", v, w, sm.state, sm.why, sm.fails); }
        else if (op == 'R') { unsigned ra; sscanf(a, "%u %u", &ra, &rnd); printf("RETRY %u\n", orb_studio_core_retry_ms(ra, rnd)); }
        else if (op == 'y') {                 /* y <transport ok> <status> <retry-after> <tries done> <rnd>: a busy download's wait */
            int ok_, st_, tr_; unsigned ra;
            sscanf(a, "%d %d %u %d %u", &ok_, &st_, &ra, &tr_, &rnd);
            printf("BUSY %u\n", orb_studio_core_dl_busy_ms(ok_ != 0, st_, ra, tr_, rnd));
        }
        else if (op == 'K') { char id[200]; if (unhexb(a, id, sizeof id) < 0) { puts("BAD"); continue; }
            printf("BROKE %d\n", orb_studio_core_fetch_broke(&sm, id)); }
        else if (op == 'k') { char id[200]; if (unhexb(a, id, sizeof id) < 0) { puts("BAD"); continue; }
            orb_studio_core_fetch_done(&sm, id); puts("DONE"); }
        else if (op == 'A') {                 /* A <w|s|c> <over> <m1> <m2> <m3> <hex body> */
            char kind; int over; unsigned m1, m2, m3; char hx[sizeof ln];
            if (sscanf(a, "%c %d %u %u %u %s", &kind, &over, &m1, &m2, &m3, hx) != 6) { puts("BAD"); continue; }
            const int n = unhexb(hx, body, sizeof body); if (n < 0) { puts("BAD"); continue; }
            if (kind == 'w') {
                orb_studio_work_t w; memset(&w, 0x5a, sizeof w);
                const int r = orb_studio_core_work(body, (size_t)n, over, m1, m2, m3, &w);
                printf("WORK %d %d", r, w.n);
                for (int i = 0; i < w.n && i < ORB_STUDIO_DELIV_MAX; i++)
                    printf(" %s,%s,%u,%s,%d,%d", w.d[i].id, w.d[i].kind, w.d[i].size, w.d[i].sha256,
                           w.d[i].overwrite, w.d[i].takeable);
                printf("\n");
            } else {
                orb_studio_updates_t u; memset(&u, 0x5a, sizeof u);
                const int r = kind == 's' ? orb_studio_core_session(body, (size_t)n, over, m1, m2, &u)
                                          : orb_studio_core_checkin(body, (size_t)n, over, m1, m2, &u);
                print_upd(r, &u);
            }
        }
        else if (op == 'e') {                 /* D54: e <s|c> <hex body>: the answer's accepts list */
            char kind; char hx[sizeof ln];
            if (sscanf(a, "%c %s", &kind, hx) != 2) { puts("BAD"); continue; }
            const int n = unhexb(hx, body, sizeof body); if (n < 0) { puts("BAD"); continue; }
            orb_studio_updates_t u; memset(&u, 0x5a, sizeof u);
            const int r = kind == 's' ? orb_studio_core_session(body, (size_t)n, false, 3000000, 0x00820000, &u)
                                      : orb_studio_core_checkin(body, (size_t)n, false, 3000000, 0x00820000, &u);
            printf("ACC %d %d ", r, u.accepts_theme_app);
            print_upd(r, &u);
        }
        else if (op == 'q') {                 /* M1f: q <w|s|c> <hex body>: the licence keys as read */
            char kind; char hx[sizeof ln];
            if (sscanf(a, "%c %s", &kind, hx) != 2) { puts("BAD"); continue; }
            const int n = unhexb(hx, body, sizeof body); if (n < 0) { puts("BAD"); continue; }
            if (kind == 'w') {
                static orb_studio_work_t w; memset(&w, 0x5a, sizeof w);
                const int r = orb_studio_core_work(body, (size_t)n, false, 0x00820000u, 3000000, 0x00380000, &w);
                printf("WLIC %d %d", r, w.n);
                for (int i = 0; i < w.n && i < ORB_STUDIO_DELIV_MAX; i++)
                    printf(" %d:%s", w.d[i].has_licence, w.d[i].has_licence ? w.d[i].licence : "-");
                printf("\n");
            } else if (kind == 'S' || kind == 'C') {   /* bench2 (11 + 16): holder, licences and wait together */
                static orb_studio_updates_t u; memset(&u, 0x5a, sizeof u);
                const int r = kind == 'S' ? orb_studio_core_session(body, (size_t)n, false, 3000000, 0x00820000u, &u)
                                          : orb_studio_core_checkin(body, (size_t)n, false, 3000000, 0x00820000u, &u);
                printf("LICW %d %d %s %d %d wait=%d work=%d\n", r, u.has_holder, u.has_holder ? u.holder : "-",
                       u.has_licences, u.n_lic, (int)u.wait, (int)u.work);
            } else {
                static orb_studio_updates_t u; memset(&u, 0x5a, sizeof u);
                const int r = kind == 's' ? orb_studio_core_session(body, (size_t)n, false, 3000000, 0x00820000u, &u)
                                          : orb_studio_core_checkin(body, (size_t)n, false, 3000000, 0x00820000u, &u);
                printf("LIC %d %d %s %d %d", r, u.has_holder, u.has_holder ? u.holder : "-", u.has_licences, u.n_lic);
                for (int i = 0; i < u.n_lic && i < ORB_STUDIO_LIC_MAX; i++)
                    printf(" %s=%s", u.lic[i].slug, u.lic[i].withdrawn ? "null" : u.lic[i].text);
                printf(" N %d\n", u.n);
            }
        }
        else if (op == 'M') {                 /* D53: M w <hex body>: the approved keys as read */
            char kind; char hx[sizeof ln];
            if (sscanf(a, "%c %s", &kind, hx) != 2 || kind != 'w') { puts("BAD"); continue; }
            const int n = unhexb(hx, body, sizeof body); if (n < 0) { puts("BAD"); continue; }
            static orb_studio_work_t w; memset(&w, 0x5a, sizeof w);
            const int r = orb_studio_core_work(body, (size_t)n, false, 0x00820000u, 3000000, 0x00380000, &w);
            printf("WAPR %d %d", r, w.n);
            for (int i = 0; i < w.n && i < ORB_STUDIO_DELIV_MAX; i++)
                printf(" %d:%d", w.d[i].approved, w.d[i].takeable);
            printf("\n");
        }
        else if (op == 'a') {                 /* D53: a <approved> <k>: orb_studio_core_work_approved; k=-9 means NULL */
            int apr, k;
            if (sscanf(a, "%d %d", &apr, &k) != 2) { puts("BAD"); continue; }
            bool r;
            if (k == -9) r = orb_studio_core_work_approved(NULL);
            else { orb_studio_delivery_t dv; memset(&dv, 0, sizeof dv);
                   dv.approved = apr != 0; dv.k = k; r = orb_studio_core_work_approved(&dv); }
            printf("APPROVED %d\n", r);
        }
        else if (op == 't') {                 /* D53: t <answer>: orb_studio_core_notice_verdict */
            int ans;
            if (sscanf(a, "%d", &ans) != 1) { puts("BAD"); continue; }
            printf("VERDICT %d\n", orb_studio_core_notice_verdict(ans));
        }
        else if (op == 'N') {                 /* N <cap> <hex session body>: the prompt and the notice */
            unsigned cap; char hx[sizeof ln];
            if (sscanf(a, "%u %s", &cap, hx) != 2) { puts("BAD"); continue; }
            const int n = unhexb(hx, body, sizeof body); if (n < 0) { puts("BAD"); continue; }
            orb_studio_updates_t u;
            orb_studio_core_session(body, (size_t)n, false, 3000000, 0x00820000u, &u);
            char p[400], q[400];
            orb_studio_core_prompt(&u, p, cap);
            orb_studio_core_notice(&u, q, cap);
            printf("TEXT %s|%s\n", p, q);
        }
        else if (op == 'V') {                 /* V <want> <declared> <feeds,> <digest hex> <sha hex> */
            unsigned want; long long decl_len; char feeds[512], dg[80], sh[200];
            if (sscanf(a, "%u %lld %511s %79s %199s", &want, &decl_len, feeds, dg, sh) != 5) { puts("BAD"); continue; }
            orb_studio_dl_t dl; orb_studio_dl_begin(&dl, want);
            int dok = orb_studio_dl_declared(&dl, decl_len);
            char fr[600] = ""; size_t fl = 0;
            for (char *t = strtok(feeds, ","); t; t = strtok(NULL, ","))
                if (strcmp(t, "-")) fl += (size_t)snprintf(fr + fl, sizeof fr - fl, "%d", orb_studio_dl_feed(&dl, strtoul(t, NULL, 10)));
            uint8_t d[32]; char tmp[80];
            if (unhexb(dg, tmp, sizeof tmp) != 32) { puts("BAD"); continue; }
            memcpy(d, tmp, 32);
            const char *v = orb_studio_dl_verdict(&dl, d, strcmp(sh, "-") ? sh : "");
            printf("DL %d %s %u %d %s\n", dok, fr[0] ? fr : "-", dl.got, dl.over, v ? v : "OK");
        }
        else if (op == 'B' || op == 'E' || op == 'C') {   /* <hex of k=v lines> */
            if (unhexb(a, kv_buf, sizeof kv_buf) < 0) { puts("BAD"); continue; }
            const size_t cap = (size_t)kvn("cap", 4096);
            orb_studio_holds_t h; const int hh = parse_holds(&h);
            int r;
            if (op == 'B') r = orb_studio_core_session_body(out, cap, hh ? &h : NULL, kvn("ask", 0));
            else if (op == 'C') {
                orb_studio_telemetry_t t = { kvn("tel", 0), (uint32_t)kvn("up", 0), (uint32_t)kvn("resets", 0),
                                             kv("last"), (uint32_t)kvn("heap", 0) };
                r = orb_studio_core_checkin_body(out, cap, hh ? &h : NULL, &t);
            } else {
                orb_studio_report_t rp; memset(&rp, 0, sizeof rp);
                rp.dl_id = kv("dl_id"); rp.dl_ok = kvn("dl_ok", 0); rp.dl_sentence = kv("dl_sentence");
                rp.app_slug = kv("app_slug"); rp.app_version = kv("app_version"); rp.app_ok = kvn("app_ok", 0);
                rp.app_sentence = kv("app_sentence");
                rp.has_step = kvn("has_step", 0); rp.step_x = (int)kvn("step_x", 0); rp.step_n = (int)kvn("step_n", 0);
                rp.has_declined = kvn("has_declined", 0); rp.declined_fw = kv("declined_fw");
                if (kv("declined")) {
                    orb_studio_app_t tmp[40]; const int dn = parse_apps(kv("declined"), tmp, 40);
                    for (int i = 0; i < dn; i++) { memset(&decl[i], 0, sizeof decl[i]);
                        snprintf(decl[i].slug, sizeof decl[i].slug, "%s", tmp[i].slug);
                        snprintf(decl[i].version, sizeof decl[i].version, "%s", tmp[i].version); }
                    rp.declined_apps = decl; rp.n_declined = dn;
                }
                rp.has_seed = kvn("has_seed", 0); rp.seed_ok = kvn("seed_ok", 0); rp.seed_sentence = kv("seed_sentence");
                rp.work_id = kv("work_id"); rp.work_ok = kvn("work_ok", 0);
                rp.work_sentence = kv("work_sentence"); rp.work_declined = kvn("work_declined", 0);
                rp.holds = hh ? &h : NULL;
                rp.has_worn = kvn("has_worn", 0); rp.worn = kvn("worn", 0); rp.worn_why = kv("worn_why");
                rp.pace_app = kv("pace_app"); rp.pace_asks = (int)kvn("pace_asks", 0); rp.pace_runs = (int)kvn("pace_runs", 0);
                r = orb_studio_core_report_body(out, cap, &rp);
            }
            if (r < 0) puts("BODY -1"); else printf("BODY %d %s\n", r, out);
        }
        else if (op == 'U') {                 /* BF35: U i | U m | U o | U f <carried> <answered> */
            char sub = a[0];
            if (sub == 'i') s_dirty = false;
            else if (sub == 'm') orb_studio_core_holds_mark(&s_dirty);
            else if (sub == 'f') { int cd, an; sscanf(a + 1, "%d %d", &cd, &an);
                orb_studio_core_holds_fold(&s_dirty, cd != 0, an != 0); }
            else if (sub == 'r') { int busy; unsigned tries; sscanf(a + 1, "%d %u", &busy, &tries);   /* W7 */
                printf("RETRY %u\n", (unsigned)orb_studio_core_holds_retry_s(busy != 0, tries)); fflush(stdout); continue; }
            else if (sub != 'o') { puts("BAD"); continue; }
            printf("%s %d\n", sub == 'o' ? "OWED" : "DIRTY",
                   sub == 'o' ? (int)orb_studio_core_holds_owed(&s_dirty) : (int)s_dirty);
        }
        else if (op == 'F') { int which; sscanf(a, "%d %lld %u", &which, &now, &rnd);
            printf("SCHED %lld\n", (long long)(which == 1 ? orb_studio_core_checkin_first(now, rnd)
                                                          : orb_studio_core_checkin_next(now, rnd))); }
        else if (op == 'G') { char s[300]; if (unhexb(a, s + 1, sizeof s - 1) < 0) { puts("BAD"); continue; }
            printf("GRAM %d %d %d %d\n", orb_studio_id_ok(s + 1), orb_studio_slug_ok(s + 1),
                   orb_studio_version_ok(s + 1), orb_studio_theme_id_ok(s + 1)); }
        else if (op == 'H') {                 /* H <over> <hex session body>: the seed and the name (B8, B11) */
            int over; char hx[sizeof ln];
            if (sscanf(a, "%d %s", &over, hx) != 2) { puts("BAD"); continue; }
            const int n = unhexb(hx, body, sizeof body); if (n < 0) { puts("BAD"); continue; }
            orb_studio_updates_t u; memset(&u, 0x5a, sizeof u);
            const int r = orb_studio_core_session(body, (size_t)n, over, 3000000, 0x00820000u, &u);
            const orb_studio_seed_t *sd = &u.seed;
            printf("SEED %d %d %s,%u,%s %d %s,%u,%s NAME %d %s UPD %d\n", r, sd->on,
                   sd->on ? sd->app_version : "-", sd->on ? sd->app_size : 0, sd->on ? sd->app_sha256 : "-",
                   sd->theme, sd->theme ? sd->theme_name : "-", sd->theme ? sd->theme_size : 0,
                   sd->theme ? sd->theme_sha256 : "-", u.has_name, u.has_name ? u.name : "-", r == 2 ? u.n : -1);
        }
        else if (op == 'h') {                 /* h <hex check-in body>: the check-in's name */
            const int n = unhexb(a, body, sizeof body); if (n < 0) { puts("BAD"); continue; }
            orb_studio_updates_t u; memset(&u, 0x5a, sizeof u);
            const int r = orb_studio_core_checkin(body, (size_t)n, false, 3000000, 0x00820000u, &u);
            printf("CNAME %d %d %s %d\n", r, u.has_name, u.has_name ? u.name : "-", u.seed.on);
        }
        else if (op == 'O') {                 /* O <hex work body>: the work answer's name */
            const int n = unhexb(a, body, sizeof body); if (n < 0) { puts("BAD"); continue; }
            orb_studio_work_t w; memset(&w, 0x5a, sizeof w);
            const int r = orb_studio_core_work(body, (size_t)n, false, 0x00820000u, 0x00380000u, 0x00380000u, &w);
            printf("WNAME %d %d %s %d\n", r, w.has_name, w.has_name ? w.name : "-", w.n);
        }
        else if (op == 'm') {                 /* SM: m <w|s|c> <hex body>: the move in an answer */
            char kind; char hx_m[sizeof ln];
            if (sscanf(a, "%c %s", &kind, hx_m) != 2) { puts("BAD"); continue; }
            const int n = unhexb(hx_m, body, sizeof body); if (n < 0) { puts("BAD"); continue; }
            int has = 0;
            const char *val = "-";
            if (kind == 'w') {
                orb_studio_work_t wm; memset(&wm, 0x5a, sizeof wm);
                const int r = orb_studio_core_work(body, (size_t)n, false, 0x00820000u, 0x00380000u, 0x00380000u, &wm);
                has = wm.has_move; if (has) val = wm.move;
                printf("MOVE %d %d %s\n", r, has, has ? val : "-");
            } else {
                orb_studio_updates_t um; memset(&um, 0x5a, sizeof um);
                const int r = kind == 's' ? orb_studio_core_session(body, (size_t)n, false, 3000000, 0x00820000u, &um)
                                          : orb_studio_core_checkin(body, (size_t)n, false, 3000000, 0x00820000u, &um);
                has = um.has_move; if (has) val = um.move;
                printf("MOVE %d %d %s\n", r, has, has ? val : "-");
            }
        }
        else if (op == 'p') {                 /* p <on> <theme> <has_clock> <mark> */
            int on, th, hc, mk; if (sscanf(a, "%d %d %d %d", &on, &th, &hc, &mk) != 4) { puts("BAD"); continue; }
            orb_studio_seed_t sd; memset(&sd, 0, sizeof sd); sd.on = on; sd.theme = th;
            printf("PLAN %d\n", orb_studio_core_seed_plan(&sd, hc, mk));
        }
        else if (op == 'r') { int k; sscanf(a, "%d", &k); printf("RESUME %u\n", orb_studio_core_resume_ms(k)); }
        else if (op == 'c') {                 /* c <from> <size> <hex headers> */
            unsigned from, size; char hx[sizeof ln];
            if (sscanf(a, "%u %u %s", &from, &size, hx) != 3) { puts("BAD"); continue; }
            if (unhexb(hx, body, sizeof body) < 0) { puts("BAD"); continue; }
            printf("CR %d\n", orb_studio_core_content_range(body, from, size));
        }
        else if (op == 'n') {                 /* n <hex site> <hex applied|-> */
            char site[300], ap[300]; char h1[700], h2[700];
            if (sscanf(a, "%699s %699s", h1, h2) != 2 || unhexb(h1, site, sizeof site) < 0 || unhexb(h2, ap, sizeof ap) < 0) { puts("BAD"); continue; }
            printf("NAMEOK %d %d\n", orb_studio_core_name_ok(site), orb_studio_core_name_due(site, strcmp(h2, "-") ? ap : NULL));
        }
        else if (op == 'i') {                 /* i <hex address>: OM F1 private-IPv4 rule */
            char s[64]; if (unhexb(a, s, sizeof s) < 0) { puts("BAD"); continue; }
            printf("PRIV %d\n", orb_studio_core_private_ipv4(s));
        }
        else if (op == 'u') {                 /* u <want> <first feed> <declared after resume> <second feed> */
            unsigned want, f1, f2; long long dl2;
            if (sscanf(a, "%u %u %lld %u", &want, &f1, &dl2, &f2) != 4) { puts("BAD"); continue; }
            orb_studio_dl_t dl; orb_studio_dl_begin(&dl, want);
            const int a1 = orb_studio_dl_feed(&dl, f1);
            orb_studio_dl_resume(&dl);
            const int d2 = orb_studio_dl_declared(&dl, dl2);
            const int a2 = orb_studio_dl_feed(&dl, f2);
            printf("RES %d %d %d %u %u %d\n", a1, d2, a2, dl.from, dl.got, dl.over);
        }
        else if (op == '@') {                 /* BF v1.9.1: "@ <word> <args>" */
            char wd[16]; int a1 = 0, a2 = 0, a3 = 0, a4 = 0;
            if (sscanf(a, "%15s", wd) != 1) { puts("BAD"); continue; }
            const char *rest = a + strlen(wd); while (*rest == ' ') rest++;
            if (!strcmp(wd, "worn")) { sscanf(rest, "%d %d %d %d", &a1, &a2, &a3, &a4); const char *why = NULL;
                const int v = orb_studio_core_worn(a1, a2, a4, a3, &why); printf("WORN %d %s\n", v, why ? why : "-"); }
            else if (!strcmp(wd, "row")) { sscanf(rest, "%d %d %d", &a1, &a2, &a3);
                const char *r = orb_studio_core_show_row(a1, a2, a3); printf("ROW %s\n", r ? r : "-"); }
            else if (!strcmp(wd, "gname")) { static char in[4200]; char o[200];
                if (unhexb(rest, in, sizeof in) < 0) { puts("BAD"); continue; }
                const int g = orb_studio_core_glass_name(in, o, (size_t)(kvn("gcap", 0) ? kvn("gcap", 0) : (long)sizeof o));
                printf("GNAME %d ", g); for (const char *q = o; *q; q++) printf("%02x", (unsigned char)*q); printf("-\n"); }
            else if (!strcmp(wd, "stamp")) { char in[300];   /* v1.9.5 A5: an installed app's stamp */
                if (unhexb(rest, in, sizeof in) < 0) { puts("BAD"); continue; }
                printf("STAMP %d\n", (int)orb_studio_app_stamp_ok(in)); }
            else if (!strcmp(wd, "gcap")) { snprintf(kv_buf, sizeof kv_buf, "gcap=%s", rest); puts("GCAP"); }
            else if (!strcmp(wd, "wname") || !strcmp(wd, "arr")) {
                static orb_studio_arrive_t ar;
                const int n = unhexb(rest, body, sizeof body); if (n < 0) { puts("BAD"); continue; }
                orb_studio_work_t w; memset(&w, 0x5a, sizeof w);
                const int r = orb_studio_core_work(body, (size_t)n, false, 0x00820000u, 0x00380000u, 0x00380000u, &w);
                if (wd[0] == 'w') {
                    printf("WN %d %d", r, w.n);
                    for (int i = 0; i < w.n; i++) {
                        printf(" ");
                        if (!w.d[i].has_name) printf("-");
                        for (const char *q = w.d[i].has_name ? w.d[i].name : ""; *q; q++) printf("%02x", (unsigned char)*q);
                    }
                    printf("\n");
                } else {
                    char card[200];
                    const int f = orb_studio_core_arrivals(&ar, &w, card, sizeof card);
                    printf("ARR %d ", f); for (const char *q = card; *q; q++) printf("%02x", (unsigned char)*q); printf("-\n");
                }
            }
            else if (!strcmp(wd, "cibusy")) {    /* v1.9.16c F3: cibusy <retry-after s> <step ms> */
                unsigned ra = 0, st = 0; sscanf(rest, "%u %u", &ra, &st); uint32_t step = st;
                const uint32_t w = orb_studio_core_checkin_busy_ms(ra, &step);
                printf("CIBUSY %u %u\n", w, step); }
            else if (!strcmp(wd, "once")) { const bool r = orb_studio_sm_once(&sm);        /* F4 */
                printf("ONCE %d %d\n", r, sm.once); }
            else if (!strcmp(wd, "idledone")) { const bool r = orb_studio_sm_idle_done(&sm);  /* F4 */
                printf("IDLEDONE %d %d %d\n", r, sm.state, sm.why); }
            else if (!strcmp(wd, "reachat")) {   /* bench2: reachat <now> <last> <pending> <pending_at> */
                long long nw = 0, la = 0, pa = 0; int pe = 0;
                sscanf(rest, "%lld %lld %d %lld", &nw, &la, &pe, &pa);
                printf("RAT %lld\n", (long long)orb_studio_core_reach_checkin_at(nw, la, pe != 0, pa)); }
            else if (!strcmp(wd, "pill")) { char o[64]; sscanf(rest, "%d %d %d", &a1, &a2, &a3);
                orb_studio_core_pill(o, sizeof o, a1, a2, a3); printf("PILL %s\n", o); }
            else if (!strcmp(wd, "pct")) { unsigned g = 0, wn = 0; sscanf(rest, "%u %u", &g, &wn);
                printf("PCT %d\n", orb_studio_core_pct(g, wn)); }
            else if (!strcmp(wd, "sline")) { static char opd[2000]; int allow = 0; char hx3[4200] = "";
                if (sscanf(rest, "%d %4199s", &allow, hx3) < 1) { puts("BAD"); }
                else if (strcmp(hx3, "-") && unhexb(hx3, opd, sizeof opd) < 0) { puts("BAD"); }
                else { orb_studio_order_t o; memset(&o, 0x5a, sizeof o);
                    const char *w = orb_studio_core_seed_line(strcmp(hx3, "-") ? opd : NULL, allow, &o);
                    printf("SLINE %s %d %s %s %s\n", w ? w : "OK", o.kind, o.origin[0] ? o.origin : "-",
                           o.sha_app[0] ? o.sha_app : "-", o.sha_theme[0] ? o.sha_theme : "-"); } }
            else if (!strcmp(wd, "ordw")) { orb_studio_order_t o; memset(&o, 0, sizeof o); unsigned tr = 0;
                char og[200] = "", sa[100] = "", st[100] = "";
                sscanf(rest, "%d %u %199s %99s %99s", &o.kind, &tr, og, sa, st); o.tries = (uint8_t)tr;
                snprintf(o.origin, sizeof o.origin, "%.63s", strcmp(og, "-") ? og : "");
                snprintf(o.sha_app, sizeof o.sha_app, "%.64s", sa); snprintf(o.sha_theme, sizeof o.sha_theme, "%.64s", st);
                char rec[400]; const size_t n = orb_studio_core_order_write(&o, rec, sizeof rec);
                printf("ORDW %u ", (unsigned)n); for (size_t i = 0; i < n; i++) printf("%02x", (unsigned char)rec[i]); printf("-\n"); }
            else if (!strcmp(wd, "ordr")) { int allow = 0; char hx4[1200] = ""; static char rec[600];
                sscanf(rest, "%d %1199s", &allow, hx4);
                const int n = unhexb(hx4, rec, sizeof rec);
                orb_studio_order_t o; memset(&o, 0x5a, sizeof o);
                const bool ok = n >= 0 && orb_studio_core_order_read(rec, (size_t)n, allow, &o);
                printf("ORDR %d %d %u %s %s %s\n", ok, o.kind, (unsigned)o.tries, o.origin[0] ? o.origin : "-",
                       o.sha_app[0] ? o.sha_app : "-", o.sha_theme[0] ? o.sha_theme : "-");
                if (ok) { orb_studio_seed_t sd; orb_studio_core_order_seed(&o, NULL, &sd); (void)sd; } }
            else if (!strcmp(wd, "ordb")) { orb_studio_order_t o; memset(&o, 0, sizeof o); unsigned tr = 0;
                sscanf(rest, "%d %u", &o.kind, &tr); o.tries = (uint8_t)tr;
                const bool ok = orb_studio_core_order_boot(&o); printf("ORDB %d %u\n", ok, (unsigned)o.tries); }
            else if (!strcmp(wd, "oseed")) { orb_studio_order_t o; memset(&o, 0, sizeof o); char sa[100] = "", st[100] = "";
                sscanf(rest, "%d %99s %99s", &o.kind, sa, st);
                snprintf(o.sha_app, sizeof o.sha_app, "%.64s", sa); snprintf(o.sha_theme, sizeof o.sha_theme, "%.64s", st);
                orb_studio_seed_t sd; memset(&sd, 0x5a, sizeof sd); orb_studio_core_order_seed(&o, NULL, &sd);
                printf("OSEED %d %u %s %d %u %s %s\n", sd.on, sd.app_size, sd.on ? sd.app_sha256 : "-", sd.theme,
                       sd.theme_size, sd.theme ? sd.theme_sha256 : "-", sd.theme && !sd.theme_name[0] ? "noname" : "?"); }
            else if (!strcmp(wd, "rptw")) {         /* v192 §5: rptw <id> <outcome> <sent-hex|-> <themes> <apps> <tries> */
                char id[80], sh[600]; int oc = 0, th = 0, ap = 0, tr = 0;
                if (sscanf(rest, "%79s %d %599s %d %d %d", id, &oc, sh, &th, &ap, &tr) != 6) { puts("BAD"); fflush(stdout); continue; }
                orb_studio_rpt_t r; memset(&r, 0, sizeof r);
                snprintf(r.dl_id, sizeof r.dl_id, "%.64s", id); r.outcome = (uint8_t)oc;
                if (strcmp(sh, "-")) { char s[300]; if (unhexb(sh, s, sizeof s) < 0) { puts("BAD"); fflush(stdout); continue; }
                    snprintf(r.sentence, sizeof r.sentence, "%.96s", s); }
                r.themes = (uint16_t)th; r.apps = (uint16_t)ap; r.tries = (uint8_t)tr;
                static uint8_t out[400]; const size_t n = orb_studio_core_rpt_rec_write(&r, out, sizeof out);
                printf("RPTW %u ", (unsigned)n); for (size_t i = 0; i < n; i++) printf("%02x", out[i]); printf("-\n"); }
            else if (!strcmp(wd, "rptr")) {         /* rptr <hex>: a record read back, hostile bytes included */
                char hx6[1200] = ""; static char rb[600];
                if (sscanf(rest, "%1199s", hx6) != 1 || unhexb(hx6, rb, sizeof rb) < 0) { puts("BAD"); fflush(stdout); continue; }
                orb_studio_rpt_t r; memset(&r, 0x5a, sizeof r);
                const bool ok = orb_studio_core_rpt_rec_read((const uint8_t *)rb, strlen(hx6) / 2, &r);
                printf("RPTR %d %s %u %s %u %u %u\n", ok, ok && r.dl_id[0] ? r.dl_id : "-", ok ? r.outcome : 0u,
                       ok && r.sentence[0] ? r.sentence : "-", ok ? r.themes : 0u, ok ? r.apps : 0u, ok ? r.tries : 0u); }
            else if (!strcmp(wd, "rpta")) {         /* rpta <tries> <heard> : what one attempt leaves owed */
                int tr = 0, heard = 0; if (sscanf(rest, "%d %d", &tr, &heard) != 2) { puts("BAD"); fflush(stdout); continue; }
                orb_studio_rpt_t r; memset(&r, 0, sizeof r); snprintf(r.dl_id, sizeof r.dl_id, "d1");
                r.tries = (uint8_t)tr;
                printf("RPTA %d\n", orb_studio_core_rpt_after(&r, heard)); }
            else if (!strcmp(wd, "rptm")) {         /* rptm: rejects that leave no record to post */
                orb_studio_rpt_t r; memset(&r, 0, sizeof r);
                const bool rd = orb_studio_core_rpt_rec_read((const uint8_t *)"\x01\x02zz", 3, &r);
                static uint8_t raw[ORB_STUDIO_RPT_REC_MAX];
                snprintf(r.dl_id, sizeof r.dl_id, "d1"); r.tries = 255;
                printf("RPTM %d %u %d\n", rd, (unsigned)orb_studio_core_rpt_rec_write(&r, raw, sizeof raw),
                       (int)sizeof(orb_studio_rpt_t) <= ORB_STUDIO_RPT_REC_MAX); }
            else if (!strcmp(wd, "adopt")) { unsigned want = 0, mx = 0; long long cl = 0;
                sscanf(rest, "%u %lld %u", &want, &cl, &mx);
                orb_studio_dl_t dl; orb_studio_dl_begin(&dl, want);
                const bool ok = orb_studio_dl_adopt(&dl, cl, mx);
                const bool dok = ok && orb_studio_dl_declared(&dl, cl);
                printf("ADOPT %d %d %u %d\n", ok, dok, dl.want, dl.over); }
            else if (!strcmp(wd, "cseed")) { const int n = unhexb(rest, body, sizeof body); if (n < 0) { puts("BAD"); }
                else { orb_studio_updates_t u; memset(&u, 0x5a, sizeof u);
                    const int r = orb_studio_core_checkin(body, (size_t)n, false, 3000000, 0x00820000u, &u);
                    printf("CSEED %d %d %s %u %d %u %s\n", r, u.seed.on, u.seed.on ? u.seed.app_sha256 : "-",
                           u.seed.on ? u.seed.app_size : 0, u.seed.on && u.seed.theme, u.seed.on && u.seed.theme ? u.seed.theme_size : 0,
                           r == 2 && u.has_name ? u.name : "-"); } }
            /* ---- v1916 (seed-1): the three-app seed, the SEEDAPP line, the apps record ---- */
            else if (!strcmp(wd, "sdump")) {         /* sdump <over> <0 session|1 check-in> <hex body> */
                int over, kind; char hx9[12288] = "";
                if (sscanf(rest, "%d %d %12287s", &over, &kind, hx9) != 3) { puts("BAD"); continue; }
                const int n = unhexb(hx9, body, sizeof body); if (n < 0) { puts("BAD"); continue; }
                orb_studio_updates_t u; memset(&u, 0x5a, sizeof u);
                const int r = kind ? orb_studio_core_checkin(body, (size_t)n, over != 0, 3000000, 0x00820000u, &u)
                                   : orb_studio_core_session(body, (size_t)n, over != 0, 3000000, 0x00820000u, &u);
                print_seed16(r, r == 2 ? u.n : -1, &u.seed); }
            else if (!strcmp(wd, "ssteps")) {        /* ssteps <h0> <h1> <h2> <mark> <note> <hex body> */
                int hv[3] = { 0, 0, 0 }; long mk = 0; int nt = 0; char hx9[12288] = "";
                if (sscanf(rest, "%d %d %d %ld %d %12287s", &hv[0], &hv[1], &hv[2], &mk, &nt, hx9) != 6)
                    { puts("BAD"); continue; }
                const int n = unhexb(hx9, body, sizeof body); if (n < 0) { puts("BAD"); continue; }
                orb_studio_updates_t u; memset(&u, 0x5a, sizeof u);
                if (orb_studio_core_session(body, (size_t)n, false, 3000000, 0x00820000u, &u) != ORB_STUDIO_A_WORK)
                    { puts("BAD"); continue; }
                orb_studio_seed_step_t st[ORB_STUDIO_SEED_STEPS_MAX];
                int kept[ORB_STUDIO_SEED_APPS_MAX] = { 0, 0, 0 };
                const int m = orb_studio_core_seed_steps(&u.seed, hv, (uint16_t)mk, st, kept);
                printf("SSTEPS %d %d %d %d", m, kept[0], kept[1], kept[2]);
                for (int i = 0; i < m; i++)
                    printf(" %d%c%d", st[i].app, "AWF"[st[i].kind - 1], st[i].slot);
                if (nt) {
                    static char note[160];
                    orb_studio_core_seed_note(&u.seed, kept, note, sizeof note);
                    printf(" NOTE ");
                    for (const char *q = note; *q; q++) printf("%02x", (unsigned char)*q);
                    printf("-");
                }
                printf("\n"); }
            else if (!strcmp(wd, "spath")) {         /* spath <cap> <sha> <hex body> */
                int cap; char sh[80], hx9[12288] = "";
                if (sscanf(rest, "%d %79s %12287s", &cap, sh, hx9) != 3) { puts("BAD"); continue; }
                const int n = unhexb(hx9, body, sizeof body); if (n < 0) { puts("BAD"); continue; }
                orb_studio_updates_t u; memset(&u, 0x5a, sizeof u);
                orb_studio_core_session(body, (size_t)n, false, 3000000, 0x00820000u, &u);
                char p[160];
                const bool ok = orb_studio_core_seed_path(&u.seed, sh, p, (size_t)cap);
                printf("SPATH %d %s\n", ok, ok ? p : "-"); }
            else if (!strcmp(wd, "seedapp")) {       /* seedapp <hex operand>, '-' for the NULL one */
                static char opd16[512]; char hx8[1200] = "";
                if (sscanf(rest, "%1199s", hx8) != 1) { puts("BAD"); continue; }
                const char *nak = NULL;
                if (strcmp(hx8, "-")) {
                    const int n = unhexb(hx8, opd16, sizeof opd16);
                    if (n < 0) { puts("BAD"); continue; }
                    opd16[n] = '\0';
                    nak = orb_studio_core_seedapp_line(opd16, &g_ax);
                } else nak = orb_studio_core_seedapp_line(NULL, &g_ax);
                printf("SEEDA %s", nak ? nak : "OK"); print_ax16(&g_ax); printf("\n"); }
            else if (!strcmp(wd, "sax")) { g_ax.n = 0; puts("SAX 0"); }
            else if (!strcmp(wd, "saord")) {         /* saord <kind> <sha_app> <sha_theme>: the staged x vs the order */
                orb_studio_order_t o; memset(&o, 0, sizeof o); char sa[100] = "", st[100] = "";
                if (sscanf(rest, "%d %99s %99s", &o.kind, sa, st) != 3) { puts("BAD"); continue; }
                snprintf(o.sha_app, sizeof o.sha_app, "%.64s", sa);
                snprintf(o.sha_theme, sizeof o.sha_theme, "%.64s", st);
                const char *w = orb_studio_core_order_apps_check(&o, &g_ax);
                printf("SAORD %s\n", w ? w : "OK"); }
            else if (!strcmp(wd, "sawrite")) {       /* sawrite <cap> */
                int cap; static char rec16[900];
                if (sscanf(rest, "%d", &cap) != 1) { puts("BAD"); continue; }
                const size_t n = orb_studio_core_order_apps_write(&g_ax, rec16, (size_t)cap);
                printf("SAWR %u ", (unsigned)n);
                for (size_t i = 0; i < n; i++) printf("%02x", (unsigned char)rec16[i]);
                printf("-\n"); }
            else if (!strcmp(wd, "saread")) {        /* saread <hex record>: hostile bytes included */
                static char rec16[900];
                char hx8[1800] = "";
                if (sscanf(rest, "%1799s", hx8) != 1) { puts("BAD"); continue; }
                const int n = unhexb(hx8, rec16, sizeof rec16); if (n < 0) { puts("BAD"); continue; }
                const bool ok = orb_studio_core_order_apps_read(rec16, (size_t)n, &g_ax);
                printf("SARD %d", ok);
                if (ok) print_ax16(&g_ax); else printf(" 0");
                printf("\n"); }
            else if (!strcmp(wd, "oseedx")) {        /* oseedx <kind> <sha_app> <sha_theme>: order_seed with the staged x */
                orb_studio_order_t o; memset(&o, 0, sizeof o); char sa[100] = "", st[100] = "";
                if (sscanf(rest, "%d %99s %99s", &o.kind, sa, st) != 3) { puts("BAD"); continue; }
                snprintf(o.sha_app, sizeof o.sha_app, "%.64s", sa);
                snprintf(o.sha_theme, sizeof o.sha_theme, "%.64s", st);
                orb_studio_seed_t sd; memset(&sd, 0x5a, sizeof sd);
                orb_studio_core_order_seed(&o, &g_ax, &sd);
                print_seed16(-3, -1, &sd); }
            else puts("BAD");
        }
        else if (op == 'g') {          /* §17: g <want> <bytes>[x<count>]|R  (R = the fetch broke) */
            char rest[1024];
            if (sscanf(a, "%1023[^\n]", rest) < 1) { puts("BAD"); continue; }
            orb_studio_dl_t dl; orb_studio_dl_begin(&dl, (uint32_t)strtoul(rest, NULL, 10));
            char line[4096];
            size_t n = (size_t)snprintf(line, sizeof line, "ARC");
            int calls = 0, last = -1, mono = 1;
            for (char *tok = strtok(rest + strspn(rest, "0123456789"), " "); tok; tok = strtok(NULL, " ")) {
                if (!strcmp(tok, "R")) { orb_studio_dl_resume(&dl); continue; }
                long f = 0; int rep = 1;
                if (sscanf(tok, "%ldx%d", &f, &rep) < 1) continue;
                for (int k = 0; k < rep; k++) {
                    if (!orb_studio_dl_feed(&dl, (size_t)(f < 0 ? 0 : f))) break;   /* damaged: it stops */
                    const int p = orb_studio_core_arc(&dl);
                    if (p < 0) continue;                    /* the ring stays as it was */
                    if (last >= 0 && p < last) mono = 0;
                    last = p; calls++;
                    if (n < sizeof line - 16) n += (size_t)snprintf(line + n, sizeof line - n, " %d", p);
                    if (calls > 400) break;                 /* a broken step would run the line out */
                }
            }
            printf("%s | calls %d mono %d perm %d\n", line, calls, mono, dl.permille);
        }
        else puts("BAD");
        fflush(stdout);
    }
    return 0;
}
"""


def build(core_src=None, strict=True):
    """Compile the core (or a mutated copy) + orb_json + the harness; the binary's path.
    A mutant builds without -Werror, so it is judged by what it does, not by a warning."""
    d = tempfile.mkdtemp(prefix="studio-")
    core = os.path.join(d, "orb_studio_core.c")
    with open(core, "w") as f:
        f.write(core_src if core_src is not None else open(CORE).read())
    h = os.path.join(d, "harness.c")
    with open(h, "w") as f:
        f.write(HARNESS)
    exe = os.path.join(d, "studio")
    cmd = ["gcc", "-std=c11", "-O1", "-g", "-Wall", "-Wextra"] + (["-Werror"] if strict else []) + [
        "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-I", NET,
        "-I", os.path.join(ROOT, "main", "app"), "-o", exe, h, core, CLAIM_C, JSON_C]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("COMPILE failed:\n" + r.stderr[-3000:])
    return exe


class Studio:
    def __init__(self, exe):
        self.p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                  stderr=subprocess.DEVNULL if QUIET else None)

    def op(self, line):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        out = self.p.stdout.readline().rstrip("\n")
        if not out:
            raise RuntimeError("harness died on: " + line[:120])
        return out

    def close(self):
        self.p.stdin.close()
        rc = self.p.wait()
        if rc != 0:
            raise RuntimeError("harness exited %d (a sanitizer report?)" % rc)


def hx(s):
    return (s.encode() if isinstance(s, str) else s).hex() or "-"


def kvs(**kw):
    return hx("\n".join("%s=%s" % (k, v) for k, v in kw.items()))


SEC = 1000000
MIN = 60 * SEC
SHA = "ab" * 32
DEL = {"id": "cm3x9k2l40000abcd", "kind": "theme", "size": 1234567, "sha256": SHA, "overwrite": False}
V_ANSWER, V_AGAIN, V_END, V_UNLINK = 0, 1, 2, 3
A_BAD, A_NONE, A_END, A_WORK = -1, 0, 1, 2
OFF, OPENING, POLLING = 0, 1, 2
E_NONE, E_IDLE, E_MENU, E_SITE, E_UNLINKED, E_NETWORK, E_REFUSED = range(7)


def core_checks(exe):
    fails = []

    def ck(name, ok):
        RAN[0] += 1
        if not ok:
            fails.append(name)

    c = Studio(exe)
    try:
        def work(doc, over=0, mx=THEME_MAX, amax=0x00380000, fmax=0x00380000):
            b = doc if isinstance(doc, (str, bytes)) else json.dumps(doc)
            return c.op("A w %d %d %d %d %s" % (over, mx, amax, fmax, hx(b)))

        def wr(r):
            return int(r.split()[1])

        def sess(doc, over=0, mx=APP_MAX, kind="s"):
            b = doc if isinstance(doc, (str, bytes)) else json.dumps(doc)
            return c.op("A %s %d %d %d %d %s" % (kind, over, mx, 0x00820000, 0x00380000, hx(b)))

        def d(**kw):
            x = dict(DEL)
            x.update(kw)
            return {k: v for k, v in x.items() if v is not ...}

        # ---- F1: the work answer ------------------------------------------------------------
        r = work({"name": "Kitchen orb", "deliveries": [DEL]})
        ck("F1 a good work answer is read", r == "WORK 2 1 cm3x9k2l40000abcd,theme,1234567,%s,0,1" % SHA)
        ck("F1 an empty list is work with nothing in it", work({"name": "K", "deliveries": []}) == "WORK 2 0")
        ck("F1 end:true ends the session", wr(work({"end": True})) == A_END)
        ck("F1 end:true wins over deliveries", work({"end": True, "deliveries": [DEL]}) == "WORK 1 0")
        ck("F1 end:false is plain work", wr(work({"end": False, "deliveries": []})) == A_WORK)
        ck("F1 end not a bool is refused", wr(work('{"end":"true"}')) == A_BAD)
        ok4 = [d(id="d%d" % i) for i in range(4)]
        ck("F1 four deliveries are read", work({"deliveries": ok4}).startswith("WORK 2 4 "))

        # ---- M1f (m1f-licence-design.md §1.3): holder, licences, an app item's licence --------
        def lic(kind, doc):
            b = doc if isinstance(doc, (str, bytes)) else json.dumps(doc)
            return c.op("q %s %s" % (kind, hx(b)))
        L200 = "A" * 199 + "Q"                                   # 200 base64url characters
        HOLD = "0123456789abcdef" * 2
        APPD = {"id": "w1", "kind": "app", "slug": "gallery", "version": "v1.2.3", "size": 1000,
                "sha256": SHA, "release": "rel1"}
        ck("M1f an app item's 200-character licence is read whole (past orb_json's 95)",
           lic("w", {"deliveries": [dict(APPD, licence=L200)]}) == "WLIC 2 1 1:" + L200)
        ck("M1f an app item with no licence is kept with none",
           lic("w", {"deliveries": [APPD]}) == "WLIC 2 1 0:-")
        for name, val in (("201 characters", L200 + "A"), ("a plus sign", "A+" + "A" * 10),
                          ("padding", "AAAA=="), ("empty", ""), ("a number", 5), ("null", None),
                          ("an escape", "\\u0041AAA")):
            ck("M1f a licence of %s is dropped, the item kept" % name,
               lic("w", {"deliveries": [dict(APPD, licence=val)]}) == "WLIC 2 1 0:-")
        ck("M1f a second licence drops the licence, the item kept",
           lic("w", '{"deliveries":[{"id":"w1","kind":"app","slug":"gallery","version":"v1.2.3","size":1000,'
                    '"sha256":"%s","release":"rel1","licence":"AAAA","licence":"BBBB"}]}' % SHA) == "WLIC 2 1 0:-")
        ck("M1f a theme item's licence is ignored, the item kept",
           lic("w", {"deliveries": [dict(DEL, licence="AAAA")]}) == "WLIC 2 1 0:-")
        for k in ("s", "c"):
            ck("M1f %s: holder and licences are read" % k,
               lic(k, {"holder": HOLD, "licences": {"gallery": L200, "radar": None}})
               == "LIC 2 1 %s 1 2 gallery=%s radar=null N 0" % (HOLD, L200))
            ck("M1f %s: no holder, no licences" % k, lic(k, {}) == "LIC 2 0 - 0 0 N 0")
            for name, h in (("upper case", HOLD.upper()), ("31 characters", HOLD[:-1]),
                            ("33 characters", HOLD + "0"), ("not hex", "g" * 32), ("a number", 7)):
                ck("M1f %s: a holder in %s is left out, the answer stands" % (k, name),
                   lic(k, {"holder": h, "updates": None}) == "LIC 2 0 - 0 0 N 0")
            ck("M1f %s: a holder twice breaks the answer (H18)" % k,
               lic(k, '{"holder":"%s","holder":"%s"}' % (HOLD, HOLD)).startswith("LIC -1 "))
            for name, doc in (("a bad slug", {"Gallery": "AAAA"}), ("a bad value", {"gallery": "A+"}),
                              ("a number", {"gallery": 3}), ("an object", {"gallery": {}}),
                              ("17 entries", {"s%d" % i: "AAAA" for i in range(17)}),
                              ("not an object", ["gallery"])):
                ck("M1f %s: licences with %s are dropped alone, the holder stands" % (k, name),
                   lic(k, {"holder": HOLD, "licences": doc}) == "LIC 2 1 %s 0 0 N 0" % HOLD)
            ck("M1f %s: a slug twice drops the licences" % k,
               lic(k, '{"holder":"%s","licences":{"a":"AAAA","a":"BBBB"}}' % HOLD) == "LIC 2 1 %s 0 0 N 0" % HOLD)
            ck("M1f %s: sixteen licences are read" % k,
               lic(k, {"licences": {"s%02d" % i: "AAAA" for i in range(16)}}).startswith("LIC 2 0 - 1 16 "))
            ck("M1f %s: licences twice break the answer" % k,
               lic(k, '{"licences":{},"licences":{}}').startswith("LIC -1 "))
            ck("M1f %s: an empty licences object is read (and names nothing)" % k,
               lic(k, {"licences": {}}) == "LIC 2 0 - 1 0 N 0")
        # v1.9.16 bench round 2 (11 + 16): the site's real answer to a linked orb carries holder,
        # licences and wait together; `holder` shared `wait`'s once() bit and every such answer was
        # refused whole, so no holder (paid apps refused) and no wait (the wake channel never opened)
        for k, K in (("s", "S"), ("c", "C")):
            for wv in (True, False):
                real = {"updates": None, "orb": {"name": "Bronze"}, "holder": HOLD,
                        "licences": {"weather": L200}, "wait": wv}
                if k == "c":
                    real["work"] = False
                ck("bench2 %s: holder + licences + wait:%s, as the site sends them, is work with all kept"
                   % (k, str(wv).lower()),
                   lic(K, real) == "LICW %d 1 %s 1 1 wait=%d work=0" % (A_WORK, HOLD, int(wv)))
            ck("bench2 %s: wait twice still breaks the answer" % k,
               lic(K, '{"holder":"%s","wait":true,"wait":true}' % HOLD).startswith("LICW -1 "))
            ck("bench2 %s: a malformed holder beside a seed leaves the answer standing" % k,
               lic(K, {"holder": 7, "wait": True}) == "LICW %d 0 - 0 0 wait=1 work=0" % A_WORK)
        ck("F1 five deliveries: ignored whole", work({"deliveries": ok4 + [d(id="d9")]}) == "WORK -1 0")
        big = json.dumps({"deliveries": [DEL], "pad": "x" * 8200})
        ck("F1 a work answer over 8 KiB is ignored whole", work(big) == "WORK -1 0")
        exact = '{"deliveries":[%s],"pad":"' % json.dumps(DEL)
        exact = exact + "x" * (8192 - len(exact) - 2) + '"}'
        ck("F1 exactly 8 KiB is read", len(exact) == 8192 and wr(work(exact)) == A_WORK)
        ck("F1 the read cap flagged over is refused", wr(work({"deliveries": []}, over=1)) == A_BAD)
        for name, doc in [("an array", "[]"), ("a string", '"x"'), ("a number", "7"), ("null", "null"),
                          ("empty", ""), ("half an object", '{"deliveries":['), ("two objects", "{}{}")]:
            ck("F1 not one object (%s) is refused" % name, wr(work(doc)) == A_BAD)
        ck("F1 trailing bytes are refused", wr(work(json.dumps({"deliveries": []}) + "x")) == A_BAD)
        ck("F1 trailing white space is fine", wr(work(json.dumps({"deliveries": []}) + " \r\n\t")) == A_WORK)
        dl = json.dumps(DEL)
        ck("F1 a duplicate deliveries key is refused", wr(work('{"deliveries":[],"deliveries":[%s]}' % dl)) == A_BAD)
        ck("F1 a duplicate end key is refused", wr(work('{"end":false,"end":true}')) == A_BAD)
        ck("F1 a duplicate name key is refused", wr(work('{"name":"a","name":"b"}')) == A_BAD)
        for k in ["id", "kind", "size", "sha256", "overwrite"]:
            dup = dl[:-1] + ',"%s":%s}' % (k, json.dumps(DEL[k]))
            ck("F1 a duplicate %s in a delivery is refused" % k, wr(work('{"deliveries":[%s]}' % dup)) == A_BAD)
            ck("F1 a delivery without %s is refused" % k, wr(work({"deliveries": [d(**{k: ...})]})) == A_BAD)
        ck("F1 the same delivery id twice is refused", wr(work({"deliveries": [DEL, DEL]})) == A_BAD)
        for bad in ["", "a" * 65, "a b", "../x", "a/b", "é", "a.b", 7, None]:
            ck("F1 a bad id %r is refused" % (bad,), wr(work({"deliveries": [d(id=bad)]})) == A_BAD)
        ck("F1 a 64-char id is read", wr(work({"deliveries": [d(id="A-_" + "z" * 61)]})) == A_WORK)
        for bad in [7, None, "Theme", "the me", "", "x" * 17, ["theme"]]:
            ck("F1 a bad kind %r is refused" % (bad,), wr(work({"deliveries": [d(kind=bad)]})) == A_BAD)
        r = work({"deliveries": [d(kind="widget")]})
        ck("F1 an unknown well-formed kind is kept, untakeable",
           r == "WORK 2 1 cm3x9k2l40000abcd,widget,0,,0,0")
        for bad in [0, -1, 1.5, THEME_MAX + 1, "12", None, True, 1e30]:
            ck("F1 a bad size %r is refused" % (bad,), wr(work({"deliveries": [d(size=bad)]})) == A_BAD)
        ck("F1 size 1 is read", wr(work({"deliveries": [d(size=1)]})) == A_WORK)
        ck("F1 size at the store door's ceiling is read", wr(work({"deliveries": [d(size=THEME_MAX)]})) == A_WORK)
        ck("F1 size 1e3 (a whole number) is read", ",1000," in work('{"deliveries":[%s]}' % dl.replace("1234567", "1e3")))
        for bad in ["ab" * 31 + "a", "ab" * 32 + "a", "AB" * 32, "g" * 64, "", 7]:
            ck("F1 a bad sha256 %r is refused" % (bad,)[:40], wr(work({"deliveries": [d(sha256=bad)]})) == A_BAD)
        for bad in ["true", 1, None]:
            ck("F1 a bad overwrite %r is refused" % (bad,), wr(work({"deliveries": [d(overwrite=bad)]})) == A_BAD)
        ck("F1 overwrite true is read", work({"deliveries": [d(overwrite=True)]}).endswith(",1,1"))
        ck("F1 deliveries not an array is refused", wr(work({"deliveries": DEL})) == A_BAD)
        ck("F1 a delivery not an object is refused", wr(work({"deliveries": ["x"]})) == A_BAD)
        unk = dict(DEL, future={"a": [1, {"b": 2}]}, more=[1, 2, {"x": None}], s="text")
        ck("F1 unknown keys are ignored, at any depth",
           work({"deliveries": [unk], "later": {"deep": [[{}]]}, "n": 1}).startswith("WORK 2 1 "))
        ck("F1 a NUL escape anywhere is refused", wr(work('{"deliveries":[],"x":"a\\u0000b"}')) == A_BAD)
        ck("F1 nesting past the reader's depth is refused", wr(work('{"x":' + "[" * 20 + "]" * 20 + "}")) == A_BAD)
        ck("F1 a key longer than the reader's is never taken for a known key",
           wr(work('{"%s":true}' % ("end" + "x" * 40))) == A_WORK)

        # ---- OM F1 (§3.2): app and firmware work items ------------------------------------------------
        APP_IT = {"id": "w1", "kind": "app", "slug": "weather", "version": "v1.9.1",
                  "size": 123456, "sha256": SHA, "release": "rel1"}
        FW_IT = {"id": "w2", "kind": "firmware", "version": "v1.9.3", "size": 100000, "sha256": SHA}
        ck("OM F1 a good app item is read and takeable",
           work({"deliveries": [APP_IT]}) == "WORK 2 1 w1,app,123456,%s,0,1" % SHA)
        ck("OM F1 a good firmware item is read and takeable",
           work({"deliveries": [FW_IT]}) == "WORK 2 1 w2,firmware,100000,%s,0,1" % SHA)
        for miss in ["id", "kind", "slug", "version", "size", "sha256", "release"]:
            it = {k: v for k, v in APP_IT.items() if k != miss}
            ck("OM F1 an app item without %s is A_BAD" % miss, wr(work({"deliveries": [it]})) == A_BAD)
        for miss in ["id", "kind", "version", "size", "sha256"]:
            it = {k: v for k, v in FW_IT.items() if k != miss}
            ck("OM F1 a firmware item without %s is A_BAD" % miss, wr(work({"deliveries": [it]})) == A_BAD)
        ck("F1 app item missing release is A_BAD",
           wr(work({"deliveries": [{k: v for k, v in APP_IT.items() if k != "release"}]})) == A_BAD)
        for bad in ["../x", "a/b", "a" * 33, "A/b", "", "a b"]:
            ck("F1 slug %r is A_BAD" % (bad,),
               wr(work({"deliveries": [dict(APP_IT, slug=bad)]})) == A_BAD)
        ck("F1 33-char slug is A_BAD",
           wr(work({"deliveries": [dict(APP_IT, slug="a" * 33)]})) == A_BAD)
        ck("F1 app version off grammar is A_BAD",
           wr(work({"deliveries": [dict(APP_IT, version="1.9")]})) == A_BAD)
        ck("F1 firmware version off grammar is A_BAD",
           wr(work({"deliveries": [dict(FW_IT, version="1.9.3")]})) == A_BAD)
        ck("F1 app release off id grammar is A_BAD",
           wr(work({"deliveries": [dict(APP_IT, release="a b")]})) == A_BAD)
        ck("F1 theme with slug key is A_BAD",
           wr(work({"deliveries": [dict(DEL, slug="weather")]})) == A_BAD)
        ck("F1 theme with version key is A_BAD",
           wr(work({"deliveries": [dict(DEL, version="v1")]})) == A_BAD)
        ck("F1 app with overwrite key is A_BAD",
           wr(work({"deliveries": [dict(APP_IT, overwrite=False)]})) == A_BAD)
        ck("F1 firmware with overwrite key is A_BAD",
           wr(work({"deliveries": [dict(FW_IT, overwrite=True)]})) == A_BAD)
        ck("F1 app size over app_max is A_BAD",
           wr(work({"deliveries": [dict(APP_IT, size=1000001)]}, amax=1000000)) == A_BAD)
        ck("F1 firmware size over fw_max is A_BAD",
           wr(work({"deliveries": [dict(FW_IT, size=500001)]}, fmax=500000)) == A_BAD)
        ck("OM F1 app size at app_max is read",
           wr(work({"deliveries": [dict(APP_IT, size=1000000)]}, amax=1000000)) == A_WORK)
        ck("OM F1 firmware size at fw_max is read",
           wr(work({"deliveries": [dict(FW_IT, size=500000)]}, fmax=500000)) == A_WORK)
        ck("F1 app bad sha A_BAD",
           wr(work({"deliveries": [dict(APP_IT, sha256="zz" * 32)]})) == A_BAD)
        ck("F1 five items A_BAD (mixed kinds)",
           work({"deliveries": [APP_IT, FW_IT, d(id="a3"), d(id="a4"), d(id="a5")]}) == "WORK -1 0")
        ck("F1 duplicate id A_BAD (app and firmware share one id)",
           wr(work({"deliveries": [APP_IT, dict(FW_IT, id="w1")]})) == A_BAD)
        ck("OM F1 an unknown kind's malformed foreign key still keeps the item",
           work({"deliveries": [{"id": "z1", "kind": "widget", "size": "not-a-number"}]})
           == "WORK 2 1 z1,widget,0,,0,0")

        # ---- D53 (app-platform-plan §0.17): the work item's `approved` key, read ------------------
        def appr(doc):
            b = doc if isinstance(doc, (str, bytes)) else json.dumps(doc)
            return c.op("M w " + hx(b))
        ck("D53 an app item with approved true is A_WORK, takeable, approved",
           appr({"deliveries": [dict(APP_IT, approved=True)]}) == "WAPR 2 1 1:1")
        ck("D53 a firmware item with approved true is approved",
           appr({"deliveries": [dict(FW_IT, approved=True)]}) == "WAPR 2 1 1:1")
        ck("D53 a theme item with approved true is kept, takeable, not approved",
           appr({"deliveries": [dict(DEL, approved=True)]}) == "WAPR 2 1 0:1")
        ck("D53 an unknown kind with approved true is kept untakeable, not approved",
           appr({"deliveries": [{"id": "z1", "kind": "widget", "approved": True}]}) == "WAPR 2 1 0:0")
        for name, val in (("a string", "true"), ("a number 1", 1), ("a number 0", 0),
                          ("false", False), ("null", None), ("an object", {}),
                          ("a nested object", {"x": [1, {"y": 2}]}), ("an empty array", []),
                          ("an array with true", [True])):
            ck("D53 an app item whose approved is %s is A_WORK, takeable, not approved" % name,
               appr({"deliveries": [dict(APP_IT, approved=val)]}) == "WAPR 2 1 0:1")
        APP_RAW = ('{"id":"w1","kind":"app","slug":"weather","version":"v1.9.1","size":123456,'
                   '"sha256":"%s","release":"rel1"' % SHA)
        FW_RAW = ('{"id":"w2","kind":"firmware","version":"v1.9.3","size":100000,'
                  '"sha256":"%s"' % SHA)
        ck("D53 a second approved key, both true, leaves the item kept but unapproved",
           appr('{"deliveries":[%s,"approved":true,"approved":true}]}' % APP_RAW) == "WAPR 2 1 0:1")
        ck("D53 a false then true approved leaves the item kept but unapproved",
           appr('{"deliveries":[%s,"approved":false,"approved":true}]}' % APP_RAW) == "WAPR 2 1 0:1")
        ck("D53 no approved key reads as unapproved (the harness fill never leaks)",
           appr({"deliveries": [APP_IT]}) == "WAPR 2 1 0:1")
        ck("D53 two items, one approved and one not, each keeps its own value",
           appr({"deliveries": [dict(APP_IT, approved=True), dict(FW_IT, id="w3")]})
           == "WAPR 2 2 1:1 0:1")
        ck("D53 an approved container value is skipped whole, the item still reads its other fields",
           appr('{"deliveries":[%s,"approved":{"a":true},"name":"Weather"}]}' % APP_RAW) == "WAPR 2 1 0:1")
        # the item reads field for field as it does with no approved key at all (the WORK line is the
        # id/kind/size/sha/overwrite/takeable print, unchanged in format by this slice)
        ck("D53 an app item with a container approved key is still A_WORK",
           wr(work('{"deliveries":[%s,"approved":{"x":[1,{"y":2}]}}]}' % APP_RAW)) == A_WORK)
        ck("D53 an app item's WORK line with a container approved key equals the one without it",
           work('{"deliveries":[%s,"approved":{"x":[1,{"y":2}]}}]}' % APP_RAW)
           == work('{"deliveries":[%s}]}' % APP_RAW))
        ck("D53 a firmware item's WORK line with a false approved key equals the one without it",
           work('{"deliveries":[%s,"approved":false}]}' % FW_RAW) == work({"deliveries": [FW_IT]}))
        # the pure decision orb_studio_core_work_approved, and notice_verdict's answer ladder
        ck("D53 work_approved of a NULL delivery is false",
           c.op("a 1 -9") == "APPROVED 0")
        for k, want in ((2, 1), (3, 1), (1, 0), (0, 0)):     # app, firmware, theme, other
            ck("D53 work_approved of an approved kind %d is %d" % (k, want),
               c.op("a %d %d" % (1, k)) == "APPROVED %d" % want)
        ck("D53 work_approved of an unapproved app is false",
           c.op("a 0 2") == "APPROVED 0")
        GO, DECLINE, DEFER = 0, 1, 2
        for ans, want in ((-1, DEFER), (0, DEFER), (1, GO), (2, DECLINE), (3, GO),
                          (4, DEFER), (5, DEFER), (6, DEFER)):
            ck("D53 notice_verdict(%d) is %d" % (ans, want),
               c.op("t %d" % ans) == "VERDICT %d" % want)
        # the numeric answer values, pinned to orb_confirm.h so a reordered enum fails here
        hdr = read(os.path.join(ROOT, "main", "app", "orb_confirm.h"))
        # parse the enum's ordered names and YES's explicit start; NO/TIMEOUT/BUSY/BAD follow by +1
        en = re.search(r"enum\s*\{([^}]*)\}\s*orb_confirm_t", hdr, re.S)
        names = re.findall(r"ORB_CONFIRM_(YES|NO|TIMEOUT|BUSY|BAD)", en.group(1)) if en else []
        yes = int(re.search(r"ORB_CONFIRM_YES\s*=\s*(\d+)", hdr).group(1))
        cval = dict((n, yes + i) for i, n in enumerate(names))
        ck("D53 orb_confirm.h names the five answers in order", names == ["YES", "NO", "TIMEOUT", "BUSY", "BAD"])
        ck("D53 notice_verdict(ORB_CONFIRM_YES) is GO",
           c.op("t %d" % cval["YES"]) == "VERDICT %d" % GO)
        ck("D53 notice_verdict(ORB_CONFIRM_NO) is DECLINE",
           c.op("t %d" % cval["NO"]) == "VERDICT %d" % DECLINE)
        ck("D53 notice_verdict(ORB_CONFIRM_TIMEOUT) is GO",
           c.op("t %d" % cval["TIMEOUT"]) == "VERDICT %d" % GO)
        ck("D53 notice_verdict(ORB_CONFIRM_BUSY) is DEFER",
           c.op("t %d" % cval["BUSY"]) == "VERDICT %d" % DEFER)
        ck("D53 notice_verdict(ORB_CONFIRM_BAD) is DEFER",
           c.op("t %d" % cval["BAD"]) == "VERDICT %d" % DEFER)
        # the three words, byte for byte in both the C table and the json, within the card's caps
        core_txt = read(os.path.join(ROOT, "main", "net", "orb_studio_core.c"))
        words_txt = json.loads(read(os.path.join(ROOT, "main", "net", "words.en.json")))
        for key, text in (("orb.link.fw-notice-title", "Firmware update"),
                          ("orb.link.fw-notice", "Restarting to update in 10 s. Turn to cancel."),
                          ("orb.link.work-cancelled", "The restart was cancelled on the orb. Nothing was changed.")):
            ck("D53 the C table holds %s byte for byte" % key,
               re.search(r'\{\s*"%s",\s*"((?:[^"\\]|\\.)*)"\s*\}' % re.escape(key), core_txt).group(1) == text)
            ck("D53 words.en.json holds %s byte for byte" % key,
               words_txt.get(key, {}).get("text") == text)
            ck("D53 no em dash in %s" % key, "\u2014" not in text and all(32 <= ord(cc) < 127 for cc in text))
        tm = re.search(r"#define ORB_CONFIRM_TITLE_MAX\s+(\d+)", hdr)
        bm = re.search(r"#define ORB_CONFIRM_BODY_MAX\s+(\d+)", hdr)
        ck("D53 the notice title fits the card's title cap",
           tm and 0 < len("Firmware update") <= int(tm.group(1)))
        ck("D53 the notice body fits the card's body cap",
           bm and 0 < len("Restarting to update in 10 s. Turn to cancel.") <= int(bm.group(1)))
        ck("D53 the restart notice is 10000 ms",
           re.search(r"#define ORB_STUDIO_NOTICE_MS\s+10000\b",
                     read(os.path.join(ROOT, "main", "net", "orb_studio_core.h"))) is not None)

        # ---- OM F2 (§3.2): the cable:false firmware offer ----------------------------------------------
        ck("F2 cable false without size reads as cable",
           sess({"updates": {"firmware": {"version": "v1.9.3", "cable": False}, "apps": []}})
           == "UPD 2 1 1 v1.9.3 0 FW 0 - WORK 0")
        ck("F2 cable false with size and sha is fetchable",
           sess({"updates": {"firmware": {"version": "v1.9.3", "cable": False, "size": 1000, "sha256": SHA},
                             "apps": []}})
           == "UPD 2 1 0 v1.9.3 0 FW 1000 %s WORK 0" % SHA)
        ck("F2 cable false with size but no sha reads as cable",
           sess({"updates": {"firmware": {"version": "v1.9.3", "cable": False, "size": 1000}, "apps": []}})
           == "UPD 2 1 1 v1.9.3 0 FW 0 - WORK 0")
        ck("F2 cable false with sha but no size reads as cable",
           sess({"updates": {"firmware": {"version": "v1.9.3", "cable": False, "sha256": SHA}, "apps": []}})
           == "UPD 2 1 1 v1.9.3 0 FW 0 - WORK 0")
        ck("F2 a size past the OTA slot's ceiling is not fetchable",
           sess({"updates": {"firmware": {"version": "v1.9.3", "cable": False, "size": 0x00380000 + 1,
                                          "sha256": SHA}, "apps": []}}).startswith("UPD 2 1 1 "))
        ck("F2 a malformed offer sha does not make it fetchable",
           sess({"updates": {"firmware": {"version": "v1.9.3", "cable": False, "size": 1000,
                                          "sha256": "zz" * 32}, "apps": []}})
           == "UPD 2 1 1 v1.9.3 0 FW 0 - WORK 0")
        ck("F2 cable true ignores a size and sha",
           sess({"updates": {"firmware": {"version": "v1.9.3", "cable": True, "size": 1000,
                                          "sha256": SHA}, "apps": []}}).startswith("UPD 2 1 1 "))

        # ---- OM F1 (§3.2): the check-in's work-is-waiting flag -----------------------------------------
        ck("check-in work true sets the flag",
           sess({"work": True}, kind="c").endswith("WORK 1"))
        ck("check-in work false is the flag clear",
           sess({"work": False}, kind="c").endswith("WORK 0"))
        ck("check-in work absent is the flag clear",
           sess({"updates": None}, kind="c").endswith("WORK 0"))
        ck('check-in work "yes" is A_BAD',
           sess({"work": "yes"}, kind="c").startswith("UPD -1 "))
        ck("check-in work a number is A_BAD", sess({"work": 1}, kind="c").startswith("UPD -1 "))
        ck("check-in work twice is A_BAD",
           sess('{"work":true,"work":true}', kind="c").startswith("UPD -1 "))
        ck("check-in work true reads as work with nothing else",
           sess('{"work":true,"updates":null}', kind="c").startswith("UPD 2 0 0 ")
           and sess('{"work":true,"updates":null}', kind="c").endswith("WORK 1"))

        # ---- the session answer (§3.1) ---------------------------------------------------------
        APPU = {"id": "rel1", "slug": "weather", "version": "v1.9.1", "size": 123456, "sha256": SHA}
        S_OK = {"orb": {"name": "Kitchen orb"}, "poll": 15, "idle": 900,
                "updates": {"firmware": {"version": "v1.9.1", "cable": True}, "apps": [APPU]}}
        r = sess(S_OK)
        ck("session: a good answer is read", r == "UPD 2 1 1 v1.9.1 1 weather,v1.9.1,rel1,123456,%s FW 0 - WORK 0" % SHA)
        ck("session: firmware null, no apps", sess({"updates": {"firmware": None, "apps": []}}) == "UPD 2 0 0  0 FW 0 - WORK 0")
        ck("session: updates null", sess({"updates": None}) == "UPD 2 0 0  0 FW 0 - WORK 0")
        ck("session: no updates key", sess({"orb": {}}) == "UPD 2 0 0  0 FW 0 - WORK 0")
        ck("session: cable false is still the cable (no OTA in O3)",
           sess({"updates": {"firmware": {"version": "v1.9.1", "cable": False}}}).startswith("UPD 2 1 1 "))
        for name, fw in [("no version", {"cable": True}), ("a bad stamp", {"version": "1.9.1"}),
                         ("a long stamp", {"version": "v1.9.1-" + "a" * 30}), ("a number", {"version": 191}),
                         ("not an object", "v1.9.1")]:
            ck("session: a firmware with %s is refused" % name, sess({"updates": {"firmware": fw}}).startswith("UPD -1 "))
        ck("session: a stamp with prerelease and build is read",
           sess({"updates": {"firmware": {"version": "v1.10.2-rc.1+1a2b3c4-dirty"}}}).startswith("UPD 2 1 1 v1.10.2-rc.1+1a2b3c4-dirty"))
        for k in ["id", "slug", "version", "size", "sha256"]:
            a2 = {kk: vv for kk, vv in APPU.items() if kk != k}
            ck("session: an app update without %s is refused" % k, sess({"updates": {"apps": [a2]}}).startswith("UPD -1 "))
        ck("session: an app over the app door's ceiling is refused",
           sess({"updates": {"apps": [dict(APPU, size=APP_MAX + 1)]}}).startswith("UPD -1 "))
        ck("session: the same slug twice is refused",
           sess({"updates": {"apps": [APPU, dict(APPU, id="rel2")]}}).startswith("UPD -1 "))
        ck("session: the same release id twice is refused",
           sess({"updates": {"apps": [APPU, dict(APPU, slug="clock")]}}).startswith("UPD -1 "))
        many = [dict(APPU, id="r%d" % i, slug="app%d" % i) for i in range(16)]
        ck("session: 16 app updates are read", sess({"updates": {"apps": many}}).startswith("UPD 2 0 0  16 "))
        ck("session: 17 are refused",
           sess({"updates": {"apps": many + [dict(APPU, id="r99", slug="app99")]}}).startswith("UPD -1 "))
        for bad in ["Weather", "w e", "", "x" * 33]:
            ck("session: a bad slug %r is refused" % bad, sess({"updates": {"apps": [dict(APPU, slug=bad)]}}).startswith("UPD -1 "))
        for bad in ["1.9", "v1.9.1.2", "va.b.c", "v12345.1.1", "1.9.1-rc"]:
            ck("session: a bad version %r is refused" % bad, sess({"updates": {"apps": [dict(APPU, version=bad)]}}).startswith("UPD -1 "))
        ck("session: a version without its v is read", ",1.9.1,rel1," in sess({"updates": {"apps": [dict(APPU, version="1.9.1")]}}))
        ck("session: trailing bytes are refused", sess(json.dumps(S_OK) + "]").startswith("UPD -1 "))
        ck("session: a duplicate updates key is refused", sess('{"updates":null,"updates":{}}').startswith("UPD -1 "))
        ck("session: a duplicate apps key is refused", sess('{"updates":{"apps":[],"apps":[]}}').startswith("UPD -1 "))
        ck("session: over 8 KiB is refused", sess(json.dumps(dict(S_OK, pad="x" * 8200))).startswith("UPD -1 "))
        ck("session: a refused answer leaves nothing behind", sess("[]") == "UPD -1 0 0  0 FW 0 - WORK 0")
        # the check-in's answer: notices only
        ck("check-in: slug and version only",
           sess({"updates": {"firmware": None, "apps": [{"slug": "weather", "version": "v1.9.1"}]}}, kind="c")
           == "UPD 2 0 0  1 weather,v1.9.1,-,0,- FW 0 - WORK 0")
        ck("check-in: an app without its version is refused",
           sess({"updates": {"apps": [{"slug": "weather"}]}}, kind="c").startswith("UPD -1 "))
        ck("check-in: extra keys on an app are ignored",
           sess({"updates": {"apps": [dict(APPU)]}}, kind="c").startswith("UPD 2 0 0  1 weather,v1.9.1,-,0,-"))

        # ---- the prompt and the notice (§9.5, §9.6) ------------------------------------------------
        two = {"updates": {"firmware": {"version": "v1.9.1", "cable": True},
                           "apps": [APPU, dict(APPU, id="r2", slug="pomodoro", version="v1.9.2")]}}
        t = c.op("N 161 " + hx(json.dumps(two)))[5:]
        p, n = t.split("|", 1)
        ck("prompt: one question naming each app, then the firmware's cable line", p ==
           "Update 2 apps (weather v1.9.1, pomodoro v1.9.2)? The orb may restart once. Firmware v1.9.1 needs the cable (/setup).")
        ck("prompt: fits the confirm card (160 printable ASCII)", len(p) <= 160 and all(32 <= ord(ch) < 127 for ch in p))
        ck("notice: the first app and how many more", n == "weather v1.9.1 available (+1 more)")
        t = c.op("N 161 " + hx(json.dumps({"updates": {"apps": many}})))[5:]
        p, n = t.split("|", 1)
        ck("prompt: sixteen apps still fit, cut with an ellipsis", len(p) <= 160 and "..." in p
           and p.startswith("Update 16 apps (") and p.endswith("...)? The orb may restart once."))
        # v1.9.10 (bench v1.9.9 B2): one press for apps and a fetchable firmware, said as one
        # question that names the restart; and a firmware alone asks with its own words
        fwx = {"cable": False, "size": 2887680, "sha256": SHA}
        both = {"updates": {"firmware": dict(fwx, version="v1.9.10"),
                            "apps": [APPU, dict(APPU, id="r2", slug="news", version="v1.9.9")]}}
        p = c.op("N 161 " + hx(json.dumps(both)))[5:].split("|", 1)[0]
        ck("B2 prompt: apps and a fetchable firmware are one question, one restart", p ==
           "Update 2 apps (weather v1.9.1, news v1.9.9) and firmware v1.9.10? The orb restarts once.")
        p = c.op("N 161 " + hx(json.dumps({"updates": {"firmware": dict(fwx, version="v1.9.10"), "apps": [APPU]}})))[5:].split("|", 1)[0]
        ck("B2 prompt: one app and the firmware", p == "Update weather v1.9.1 and firmware v1.9.10? The orb restarts once.")
        p = c.op("N 161 " + hx(json.dumps({"updates": {"firmware": dict(fwx, version="v1.9.10")}})))[5:].split("|", 1)[0]
        ck("B2 prompt: a fetchable firmware alone", p == "Update the firmware to v1.9.10? The orb restarts once.")
        fat = {"updates": {"firmware": dict(fwx, version="v99.99.99-rc.1234567890abcdefgh"), "apps": many}}
        p = c.op("N 161 " + hx(json.dumps(fat)))[5:].split("|", 1)[0]
        ck("B2 prompt: sixteen apps and a long firmware stamp still fit the card whole",
           len(p) <= 160 and p.endswith("and firmware v99.99.99-rc.1234567890abcdefgh? The orb restarts once.")
           and all(32 <= ord(ch) < 127 for ch in p))
        t = c.op("N 161 " + hx(json.dumps({"updates": {"firmware": {"version": "v1.9.1"}}})))[5:]
        p, n = t.split("|", 1)
        ck("prompt: a firmware alone asks nothing; the notice says the cable", "Update" not in p and n == "firmware v1.9.1: use the cable (/setup)")
        ck("notice: nothing new is no notice", c.op("N 161 " + hx("{}")) == "TEXT |")

        # ---- F2: a download --------------------------------------------------------------------------
        data = b"orbtheme" * 1000
        dg = hashlib.sha256(data).hexdigest()
        n8 = len(data)

        def dlr(want, decl, feeds, digest, sha):
            return c.op("V %d %d %s %s %s" % (want, decl, feeds, digest, sha))
        ck("F2 the whole file with its hash: OK", dlr(n8, n8, "4000,4000", dg, dg) == "DL 1 11 8000 0 OK")
        ck("F2 no declared length is fine", dlr(n8, -1, "8000", dg, dg) == "DL 1 1 8000 0 OK")
        ck("F2 one byte short: damaged", dlr(n8, -1, "7999", hashlib.sha256(data[:-1]).hexdigest(), dg).endswith("the download was damaged"))
        r = dlr(n8, -1, "4000,4001", dg, dg)
        ck("F2 one byte long: the feed stops it, damaged", r == "DL 1 10 4000 1 the download was damaged")
        ck("F2 a declared length that is not the size: damaged", dlr(n8, n8 + 1, "8000", dg, dg).startswith("DL 0 ") and
           dlr(n8, n8 + 1, "8000", dg, dg).endswith("damaged"))
        other = hashlib.sha256(b"x" + data[1:]).hexdigest()
        ck("F2 the right length with another hash: damaged", dlr(n8, n8, "8000", other, dg).endswith("the download was damaged"))
        ck("F2 an uppercase expected hash never matches", dlr(n8, n8, "8000", dg, dg.upper()).endswith("damaged"))
        ck("F2 a missing expected hash never matches", dlr(n8, n8, "8000", dg, "-").endswith("damaged"))
        ck("F2 nothing at all: damaged", dlr(n8, -1, "-", dg, dg).endswith("damaged"))
        ck("F2 a feed after an overflow is refused too", dlr(10, -1, "11,1", dg, dg) == "DL 1 00 0 1 the download was damaged")
        ck("S3 a forged seed theme (its full size, another hash) is damaged",
           dlr(3495144, 3495144, "1048576,1048576,1048576,349416", other, dg) == "DL 1 1111 3495144 0 the download was damaged")
        ck("S5 an oversize seed app (one byte past its size) is stopped by the feed",
           dlr(1276716, -1, "1276716,1", dg, dg) == "DL 1 10 1276716 1 the download was damaged")

        # ---- F3: the waits --------------------------------------------------------------------------
        def retry(ra, rnd):
            return int(c.op("R %d %d" % (ra, rnd)).split()[1])
        for ra, lo, hi in [(0, 15000, 18000), (5, 5000, 6000), (400, 300000, 360000), (300, 300000, 360000), (1, 1000, 1200)]:
            vals = [retry(ra, rnd) for rnd in (0, 1, 1000, 2000, 2001, 4000, 123456789, 4294967295)]
            ck("F3 Retry-After %d waits %d..%d ms" % (ra, lo, hi), all(lo <= v <= hi for v in vals))
            ck("F3 Retry-After %d's jitter reaches both ends" % ra, min(vals) == lo and max(vals) == hi)
        # v1.9.10 (bench v1.9.9 B2): a busy download's bounded wait
        def busy(ok, st, ra, tries, rnd=0):
            return int(c.op("y %d %d %d %d %d" % (ok, st, ra, tries, rnd)).split()[1])
        ck("B2-2 a 429 download waits its Retry-After", busy(1, 429, 5, 1) == 5000 and busy(1, 503, 5, 2) == 5000)
        ck("B2-2 no Retry-After waits the default", busy(1, 429, 0, 1) == 15000)
        ck("B2-2 one wait is capped at 60 s, jitter included",
           busy(1, 429, 600, 1) == 60000 and all(busy(1, 503, 59, 1, r) <= 60000 for r in (0, 2000, 4294967295))
           and busy(1, 503, 50, 1, 2000) == 60000)
        ck("B2-2 %d tries in all: the wait after the %dth is none" % (4, 4),
           busy(1, 429, 5, 3) == 5000 and busy(1, 429, 5, 4) == 0 and busy(1, 429, 5, 9) == 0 and busy(1, 429, 5, 0) == 0)
        ck("B2-2 only 429 and 503 are a busy site; a refusal or a lost line is not",
           all(busy(ok, st, 5, 1) == 0 for ok, st in ((1, 200), (1, 403), (1, 404), (1, 500), (0, 429), (0, 0))))
        c.op("I"); c.op("S 0 0")
        r = c.op("J 1 429 5 0")
        ck("F3 429 waits Retry-After and counts no failure", r == "JUDGE 1 5000 1 0 0")
        ck("F3 503 waits its Retry-After", c.op("J 1 503 30 2000") == "JUDGE 1 36000 1 0 0")
        ck("F3 503 with none waits 15 s", c.op("J 1 503 0 0") == "JUDGE 1 15000 1 0 0")
        ck("F3 a 503 run never ends the session", all(c.op("J 1 503 0 0").startswith("JUDGE 1 ") for _ in range(10)))

        # ---- F4: 401 on any call ---------------------------------------------------------------------
        ck("F4 401: unlink, the session off, why unlinked", c.op("J 1 401 0 0") == "JUDGE 3 0 0 %d 0" % E_UNLINKED)
        c.op("I")
        ck("F4 401 with no session running still says unlink (the check-in)", c.op("J 1 401 0 0").startswith("JUDGE 3 "))

        # ---- the failure run (§9.2) ------------------------------------------------------------------
        c.op("I"); c.op("S 0 0")
        ck("run: a lost status line waits 30 s", c.op("J 0 0 0 0") == "JUDGE 1 30000 1 0 1")
        ck("run: a second waits 60 s", c.op("J 1 500 0 0") == "JUDGE 1 60000 1 0 2")
        ck("run: the third in a row ends it (and the run is cleared)", c.op("J 1 302 0 0") == "JUDGE 2 0 0 %d 0" % E_NETWORK)
        c.op("I"); c.op("S 0 0")
        c.op("J 0 0 0 0"); c.op("J 0 0 0 0")
        ck("run: an answer resets the run", c.op("J 1 204 0 0") == "JUDGE 0 0 1 0 0")
        ck("run: after a reset one failure waits 30 s again", c.op("J 0 0 0 0") == "JUDGE 1 30000 1 0 1")
        for st in (200, 204, 400, 404, 409, 413, 415, 422):
            c.op("I"); c.op("S 0 0")
            ck("run: %d is an answer to read" % st, c.op("J 1 %d 0 0" % st) == "JUDGE 0 0 1 0 0")
        for st in (100, 301, 500, 502, 504):
            c.op("I"); c.op("S 0 0")
            ck("run: %d counts as a failure" % st, c.op("J 1 %d 0 0" % st) == "JUDGE 1 30000 1 0 1")

        # ---- the state machine (§9.2) ----------------------------------------------------------------
        c.op("I")
        ck("sm: off answers no wait and no time left", c.op("W 0") == "WAIT 0" and c.op("L 0") == "LEFT 0")
        ck("sm: start opens now", c.op("S 1000 0") == "START 1 1 0" and c.op("W 1000") == "WAIT 0")
        ck("sm: a second start is refused", c.op("S 2000 1") == "START 0 1 0")
        ck("sm: the idle timer starts at the start", c.op("L 1000") == "LEFT 900")
        r = c.op("P %d 0" % (10 * SEC))
        ck("sm: the session answer polls 15 s on", r == "OPENED 2 %d" % (25 * SEC))
        ck("sm: with the most jitter, 16 s on", c.op("Q %d 1000" % (10 * SEC)) == "POLLED 2 %d" % (26 * SEC))
        ck("sm: jitter is 0..1000 ms", c.op("Q %d 1001" % (10 * SEC)) == "POLLED 2 %d" % (25 * SEC))
        ck("sm: the wait counts down", c.op("W %d" % (20 * SEC)) == "WAIT 5000")
        ck("sm: 14:59 is not idle", c.op("X %d" % (1000 + 15 * MIN - 1)) == "EXPIRE 0 2 0")
        c.op("D %d" % (10 * MIN))
        ck("sm: a delivery restarts the timer", c.op("X %d" % (15 * MIN + 1000)) == "EXPIRE 0 2 0" and
           c.op("L %d" % (10 * MIN)) == "LEFT 900")
        c.op("Z %d" % (12 * MIN))
        ck("sm: paused, the timer does not run", c.op("X %d" % (40 * MIN)) == "EXPIRE 0 2 0" and
           c.op("L %d" % (40 * MIN)) == "LEFT 780")
        c.op("Y %d" % (40 * MIN))
        ck("sm: resumed, the pause is not idle time", c.op("L %d" % (40 * MIN)) == "LEFT 780")
        ck("sm: 13 minutes after the resume it is idle",
           c.op("X %d" % (53 * MIN - 1)) == "EXPIRE 0 2 0" and c.op("X %d" % (53 * MIN)) == "EXPIRE 1 0 %d" % E_IDLE)
        ck("sm: expired, the timer is off", c.op("L %d" % (53 * MIN)) == "LEFT 0" and c.op("X %d" % (90 * MIN)) == "EXPIRE 0 0 1")
        ck("sm: a new start after the end", c.op("S %d 1" % (60 * MIN)) == "START 1 1 1")
        ck("sm: the menu stops it", c.op("T %d" % E_MENU) == "STOP 0 %d" % E_MENU)
        ck("sm: a stopped session ignores polls and deliveries",
           c.op("Q 0 0") == "POLLED 0 %d" % (60 * MIN) and c.op("X %d" % (200 * MIN)) == "EXPIRE 0 0 %d" % E_MENU)
        c.op("I"); c.op("S 0 0"); c.op("Z 0")
        ck("sm: a pause past an hour still never expires", c.op("X %d" % (90 * MIN)) == "EXPIRE 0 1 0")
        c.op("T %d" % E_MENU)
        ck("sm: a stop clears the pause", c.op("Y %d" % (90 * MIN)) == "RESUME 0")

        # ---- the one retry of a broken fetch (§9.3) ----------------------------------------------------
        c.op("I"); c.op("S 0 0")
        ck("broke: the first break is fetched again", c.op("K " + hx("d1")) == "BROKE 1")
        ck("broke: another id has its own retry", c.op("K " + hx("d2")) == "BROKE 1")
        ck("broke: the second break is reported", c.op("K " + hx("d1")) == "BROKE 0")
        ck("broke: and after that the id has a retry again", c.op("K " + hx("d1")) == "BROKE 1")
        c.op("k " + hx("d2"))
        ck("broke: a reported delivery forgets its retry", c.op("K " + hx("d2")) == "BROKE 1")
        c.op("T %d" % E_MENU); c.op("S 0 0")
        ck("broke: a new session starts with fresh retries", c.op("K " + hx("d1")) == "BROKE 1")

        # ---- the bodies -------------------------------------------------------------------------------
        def body(op, **kw):
            r = c.op("%s %s" % (op, kvs(**kw)))
            if r == "BODY -1":
                return None
            m = re.match(r"BODY (\d+) (.*)$", r)
            return (int(m.group(1)), m.group(2)) if m else ("?", r)

        HF = "v1.9.0+1a2b3c4"
        b = body("B", ask=1, holds_fw=HF, holds_apps="clock=v1.9.0;weather=1.9.0", holds_free=20480)
        j = json.loads(b[1]) if b else {}
        ck("body: the session body is exactly §3.1's keys, in order (§20 added themes)",
           b and list(j) == ["firmware", "apps", "themes", "freeKb", "ask"] and
           j == {"firmware": HF, "apps": [{"slug": "clock", "version": "v1.9.0"}, {"slug": "weather", "version": "1.9.0"}],
                 "themes": [], "freeKb": 20480, "ask": True} and b[0] == len(b[1]))
        b = body("B", ask=0, holds_fw='v1"\\\x01', holds_apps="Bad=v1.0.0;ok=1.0;dup=1.0.0;dup=2.0.0;x y=1.0.0", holds_free=99999999)
        j = json.loads(b[1]) if b else {}
        ck("body: strings are escaped, bad and repeated apps left out, freeKb capped",
           j.get("firmware") == 'v1"\\\x01' and j.get("apps") == [{"slug": "dup", "version": "1.0.0"}] and
           j.get("freeKb") == 16777215 and j.get("ask") is False)
        b = body("B", ask=0, holds_fw=HF, holds_apps=";".join("a%d=1.0.0" % i for i in range(40)), holds_free=1)
        ck("body: at most 32 apps go", b and len(json.loads(b[1])["apps"]) == 32)
        ck("body: a cap too small is refused, not cut", body("B", cap=40, holds_fw=HF, holds_free=1) is None)

        # ---- OM F1/F3 (§3.1, F-D6): the private-IPv4 rule and the lan/fetch body keys ------------------
        def priv(s):
            return c.op("i " + hx(s)).endswith("PRIV 1")
        for bad in [None, "", "8.8.8.8", "0.0.0.0", "010.0.0.1", "10.0.0.256", "10.0.0.1 ",
                    "10.0.0", "10.0.0.1.2", "172.15.0.1", "172.32.0.1", "192.167.1.1", "1.2.3", "999.1.1.1"]:
            ck("F3 no lan for %r" % (bad,), not priv(bad if bad is not None else ""))
        for good in ["10.0.0.1", "172.16.5.4", "192.168.1.23", "169.254.1.1", "10.255.255.255"]:
            ck("lan written for %s" % good, priv(good))
        ck("F3 a null address is not private", c.op("i " + hx("")).endswith("PRIV 0"))
        # a session body with a private lan and fetch keeps the keys before themes and within 4 KiB
        th64 = ";".join("clock-skeleton-%012x=%d" % (i, 4294967295) for i in range(64))
        b = body("B", ask=1, holds_fw=HF, holds_apps="clock=v1.9.0", holds_themes=th64,
                 holds_free=16777215, holds_lan="10.0.0.1", holds_fetch=1)
        j = json.loads(b[1]) if b else {}
        ck("session body with lan and fetch and 64 themes stays within 4096 bytes and parses back as JSON",
           b and b[0] <= 4096 and j.get("lan") == {"ip": "10.0.0.1"} and j.get("fetch") == ["app", "firmware", "licence", "approved"]
           and 0 < len(j["themes"]) <= 64)
        ck("F-D7 lan and fetch ride before themes",
           b and b[1].find('"lan"') < b[1].find('"themes"') and b[1].find('"fetch"') < b[1].find('"themes"'))
        b = body("B", ask=0, holds_fw=HF, holds_free=1, holds_lan="8.8.8.8")
        ck("F3 a public address leaves lan out", b and "lan" not in json.loads(b[1]))
        b = body("B", ask=0, holds_fw=HF, holds_free=1, holds_lan="")
        ck("F3 an empty address leaves lan out", b and "lan" not in json.loads(b[1]))
        b = body("B", ask=0, holds_fw=HF, holds_free=1)
        ck("no lan key at all without one, and no fetch without the flag",
           b and list(json.loads(b[1])) == ["firmware", "apps", "themes", "freeKb", "ask"])
        b = body("C", tel=0, holds_fw=HF, holds_free=1, holds_lan="192.168.1.23", holds_fetch=1)
        j = json.loads(b[1]) if b else {}
        ck("check-in body carries lan but never fetch",
           b and j.get("lan") == {"ip": "192.168.1.23"} and "fetch" not in j)
        # ---- v1.9.8: the dial's pace rides a report beside the holds (when the build sends it) -----------
        b = body("E", pace_app="clock", pace_asks=12, pace_runs=8, holds_fw=HF, holds_free=1)
        j = json.loads(b[1]) if b else {}
        ck("v1.9.8 a report carries pace {app, asks, runs} before the holds",
           b and j.get("pace") == {"app": "clock", "asks": 12, "runs": 8} and list(j) == ["pace", "holds"])
        for bad in [dict(pace_app="Bad Slug", pace_asks=12, pace_runs=8), dict(pace_app="clock", pace_asks=0, pace_runs=8),
                    dict(pace_app="clock", pace_asks=12, pace_runs=61), dict(pace_app="clock", pace_asks=-1, pace_runs=4)]:
            ck("v1.9.8 a pace out of its grammar is no body: %r" % bad, body("E", **bad) is None)
        b = body("E", holds_fw=HF, holds_free=1)
        ck("v1.9.8 no pace without one", b and "pace" not in json.loads(b[1]))
        glue = open(os.path.join(ROOT, "main", "net", "orb_studio.c"), encoding="utf-8").read()
        ck("v1.9.9 the pace is sent under CONFIG_ORB_STUDIO_REPORT_PACE, on by default (the site reads it)",
           re.search(r"#if CONFIG_ORB_STUDIO_REPORT_PACE\s+if \(rp\.holds && !rp\.pace_app\)", glue) is not None and
           "config ORB_STUDIO_REPORT_PACE" in open(os.path.join(ROOT, "main", "Kconfig")).read() and
           re.search(r"config ORB_STUDIO_REPORT_PACE\n(.*\n){1,2}\s+default y", open(os.path.join(ROOT, "main", "Kconfig")).read()) is not None)

        # ---- OM F1 (§3.1): the report's work part, after app ---------------------------------------------
        b = body("E", work_id="w1", work_ok=1)
        ck("report work ok", b and json.loads(b[1]) == {"work": {"id": "w1", "ok": True}})
        b = body("E", work_id="w1", work_ok=0, work_sentence="not newer")
        ck("report work failed with sentence",
           b and json.loads(b[1]) == {"work": {"id": "w1", "ok": False, "sentence": "not newer"}})
        b = body("E", work_id="w1", work_ok=0, work_sentence="not now", work_declined=1)
        ck("report work declined",
           b and json.loads(b[1]) == {"work": {"id": "w1", "ok": False, "sentence": "not now", "declined": True}})
        b = body("E", work_id="w1", work_ok=1, work_declined=1)
        ck("report declined with ok writes no declined",
           b and json.loads(b[1]) == {"work": {"id": "w1", "ok": True}})
        b = body("E", app_slug="weather", app_version="v1.9.1", app_ok=1, work_id="w1", work_ok=1)
        ck("report work rides after app in §3.1's order",
           b and list(json.loads(b[1])) == ["app", "work"])
        ck("report work bad id is never sent", body("E", work_id="a b", work_ok=1) is None)
        b = body("E", work_id="w1", work_ok=0)
        ck("report work failure with no sentence still gives one",
           b and json.loads(b[1])["work"]["sentence"] == "the orb gave no reason")
        # BF20 (§20): the session's own body carries the themes, the way a report's holds do.
        all64 = ";".join("clock-skeleton-%012x=%d" % (i, 4294967295) for i in range(64))
        apps32 = ";".join("app%02d=v1000.1000.1000" % i for i in range(32))
        b = body("B", ask=1, holds_fw=HF, holds_apps="clock=v1.9.0", holds_free=20480)
        ck("G20 a session with nothing on the card says so with an empty themes list",
           b and list(json.loads(b[1])) == ["firmware", "apps", "themes", "freeKb", "ask"] and
           json.loads(b[1])["themes"] == [])
        b = body("B", ask=0, holds_fw=HF, holds_apps="clock=v1.9.0",
                 holds_themes="clock-skeleton-1a2b3c4d5e6f=7;Bad Id=1", holds_free=20480)
        ck("G20 a session holds its themes in the shape the Apps row already reads, a broken id left out",
           b and json.loads(b[1])["themes"] == [{"id": "clock-skeleton-1a2b3c4d5e6f", "serial": 7}])
        b = body("B", ask=1, holds_fw=HF, holds_apps=apps32, holds_themes=all64, holds_free=16777215)
        j = json.loads(b[1]) if b else {}
        ck("G20 a session's themes fit the body cap at the most themes, cut from the back",
           b and b[0] <= 4095 and list(j) == ["firmware", "apps", "themes", "freeKb", "ask"] and
           0 < len(j["themes"]) < 64 and len(j["apps"]) == 32 and j["freeKb"] == 16777215)
        ck("G20 the themes ride after the apps and before the free space",
           b and b[1].find('"apps"') < b[1].find('"themes"') < b[1].find('"freeKb"'))

        # ---- D54 (§0.18): the theme's app on the wire, and the answer's accepts list -------------------
        def accp(doc, kind="s"):
            b = doc if isinstance(doc, (str, bytes)) else json.dumps(doc)
            f = c.op("e %s %s" % (kind, hx(b))).split()   # ACC <r> <flag> UPD ...
            return (int(f[1]), int(f[2]))
        def lc(doc, kind="s"):                             # the answer read whole, holder and all
            b = doc if isinstance(doc, (str, bytes)) else json.dumps(doc)
            return c.op("q %s %s" % (kind, hx(b)))

        for name, val in (("the one word", ["themeApp"]), ("among other words", ["x", "themeApp"]),
                          ("a word and a stranger", ["themeApp", "other"]), ("twice inside", ["themeApp", "themeApp"])):
            ck("D54 accepts %s is accepted" % name, accp({"accepts": val}) == (A_WORK, 1))
        for name, val in (("empty", []), ("the wrong case", ["themeapp"]), ("not a list", "themeApp"),
                          ("an object", {}), ("a number", [1]), ("a nested list", [["themeApp"]]),
                          ("nine entries", ["themeApp"] + ["w%d" % i for i in range(8)]),
                          ("a 33-byte word", ["a" * 33, "themeApp"]), ("an empty word", [""])):
            ck("D54 accepts %s is refused, the answer standing, the flag false" % name,
               accp({"accepts": val}) == (A_WORK, 0))
        ck("D54 a second accepts drops the flag, the rest of the answer stands",
           accp('{"accepts":["themeApp"],"accepts":[]}') == (A_WORK, 0) and
           lc('{"accepts":["themeApp"],"accepts":[],"holder":"%s","licences":{"gallery":"null"}}' % HOLD)
           == ("LIC %d 1 %s 1 1 gallery=null N 0" % (A_WORK, HOLD)))
        ck("D54 a broken accepts costs nothing beside: the holder and licences ride",
           lc('{"accepts":"themeApp","holder":"%s","licences":{"gallery":"null"}}' % HOLD)
           == ("LIC %d 1 %s 1 1 gallery=null N 0" % (A_WORK, HOLD)))
        ck("D54 the check-in's answer accepts the same way",
           accp({"accepts": ["themeApp"]}, "c") == (A_WORK, 1) and
           accp({"accepts": ["themeapp"]}, "c") == (A_WORK, 0))

        def tstr(items):       # "id=serial[=app]" items, the harness's grammar; "" = empty app, None none
            return ";".join("%s=%d%s" % (i, s, ("=" + a) if a is not None else "") for i, s, a in items)
        T1 = ("clock-skeleton-1a2b3c4d5e6f", 7, "playroom")
        b = body("B", ask=0, holds_fw=HF, holds_themes=tstr([T1]), holds_theme_app=1, holds_free=100)
        ck("D54 with the accept a session theme carries app right after the serial",
           b and '"id":"clock-skeleton-1a2b3c4d5e6f","serial":7,"app":"playroom"}' in b[1] and
           list(json.loads(b[1])["themes"][0]) == ["id", "serial", "app"])
        b = body("B", ask=0, holds_fw=HF, holds_themes=tstr([T1]), holds_free=100)
        ck("D54 without the accept the theme item is v1.9.16's bytes exactly",
           b and '"id":"clock-skeleton-1a2b3c4d5e6f","serial":7}' in b[1] and '"app"' not in b[1])
        b = body("B", ask=0, holds_fw=HF, holds_themes=tstr([T1]) + ";" + tstr([("weather", 8, None)]),
                 holds_theme_app=1, holds_free=100)
        ck("D54 with the accept a theme that names no app costs only its app",
           b and '"serial":7,"app":"playroom"}' in b[1] and '"serial":8}' in b[1] and
           len(json.loads(b[1])["themes"]) == 2)
        b = body("B", ask=0, holds_fw=HF,
                 holds_themes=";".join(tstr([t]) for t in
                                       (("a1", 1, "Bad Slug"), ("a2", 2, "x" * 33), ("a3", 3, ""))),
                 holds_theme_app=1, holds_free=100)
        j = json.loads(b[1]) if b else {}
        ck("D54 an app outside the slug grammar costs only the item's app, the item rides",
           b and j.get("themes") == [{"id": "a1", "serial": 1}, {"id": "a2", "serial": 2}, {"id": "a3", "serial": 3}])
        b = body("C", tel=0, holds_fw=HF, holds_free=1, holds_theme_app=1,
                 holds_themes=tstr([T1, ("clock-skeleton-1a2b3c4d5e60", 8, "clock")]), holds_face="100,-1")
        ck("D54 the check-in's holds arm puts app between the serial and faceS",
           b and '"serial":7,"app":"playroom","faceS":100}' in b[1] and '"serial":8,"app":"clock"}' in b[1])

        # the budget with the accept: a full card of 64-char ids and 32-byte app slugs (the
        # writers' worst case) cuts whole from the back, stays within the cap, and the body
        # still ends as valid JSON with its tail
        A32, ALL64APP = "p" * 32, ";".join("c%063d=%d=%s" % (i, 4294967295, "p" * 32) for i in range(64))
        WORST_IDS = ["c%063d" % i for i in range(64)]
        for op, arm in (("B", "themes"), ("C", "holds")):
            b = body(op, cap=4096, ask=0, tel=0, holds_fw=HF, holds_free=100, holds_theme_app=1,
                     holds_themes=ALL64APP, **({"holds_face": "100"} if op == "C" else {}))
            j = json.loads(b[1]) if b else {}
            got = j.get("themes") if op == "B" else j.get("holds", {}).get("themes")
            ck("D54 a full card of worst-case items fits the %s cap with the tail intact, cut whole" % op,
               b and 0 < len(got) < 64 and all(it.get("app") == A32 for it in got) and
               b[0] <= 4096 and b[1].endswith("}"))
            ck("D54 the %s cut with the accept keeps the front of the card" % op,
               b and [it["id"] for it in got] == WORST_IDS[:len(got)])
        b = body("C", cap=1100, tel=0, holds_fw=HF, holds_free=100, holds_theme_app=1,
                 holds_themes=ALL64APP, holds_face="100")
        j = json.loads(b[1]) if b else {}
        ck("D54 the check-in's real 1100-byte cap holds too, app and all",
           b and 0 < len(j.get("holds", {}).get("themes", [])) < 64 and b[0] <= 1100)

        # byte parity: every no-accept body is exactly what the pre-step core writes, and a
        # full-card cut lands on the same number of themes with the same bytes
        import json as _json
        want = {k: (tuple(v) if v is not None else None)
                for k, v in _json.load(open(D54_PARITY)).items()}
        for name, op, kw in (
                ("session", "B", dict(ask=0, holds_fw=HF, holds_free=100, holds_themes=tstr([T1]))),
                ("session with apps and the card's apps too", "B",
                 dict(ask=1, holds_fw=HF, holds_apps="clock=v1.9.0", holds_themes=tstr([T1, ("a2", 8, None)]),
                      holds_free=16777215, holds_lan="10.0.0.1", holds_fetch=1)),
                ("session, full card", "B",
                 dict(ask=0, holds_fw=HF, holds_free=1, holds_themes=ALL64APP)),
                ("report", "E", dict(holds_fw=HF, holds_free=100, holds_themes=ALL64APP)),
                ("check-in, holds arm", "C",
                 dict(tel=0, holds_fw=HF, holds_free=100, holds_themes=ALL64APP, holds_face="100")),
                ("check-in, top themes", "C",
                 dict(tel=0, holds_fw=HF, holds_free=100, holds_themes=ALL64APP))):
            ck("D54 parity: no-accept %s is the pre-step core's bytes" % name,
               name in want and body(op, **kw) == want[name])


        b = body("E", dl_id="cm3x9k2l40000abcd", dl_ok=1)
        ck("report: a delivery installed", b and json.loads(b[1]) == {"delivery": {"id": "cm3x9k2l40000abcd", "ok": True}})
        b = body("E", dl_id="d1", dl_ok=0, dl_sentence="this orb doesn't have the clock app")
        ck("report: a delivery failed carries its sentence",
           b and json.loads(b[1]) == {"delivery": {"id": "d1", "ok": False, "sentence": "this orb doesn't have the clock app"}})
        b = body("E", dl_id="d1", dl_ok=0, dl_sentence="x" * 200)
        ck("report: a sentence is cut at 120", b and len(json.loads(b[1])["delivery"]["sentence"]) == 120)
        b = body("E", dl_id="d1", dl_ok=0, dl_sentence="a\tb\x1bc\x7fd é\"q")
        s = json.loads(b[1])["delivery"]["sentence"] if b else ""
        ck("report: control bytes and non-ASCII are replaced, quotes escaped",
           s == 'a b c d ??"q' and all(32 <= ord(ch) < 127 for ch in s))
        b = body("E", dl_id="d1", dl_ok=0)
        ck("report: a failure with no sentence still gives one", b and json.loads(b[1])["delivery"]["sentence"] == "the orb gave no reason")
        ck("report: a bad delivery id is never sent", body("E", dl_id="a b", dl_ok=1) is None)
        ck("report: an empty report is never sent", body("E") is None)
        b = body("E", app_slug="weather", app_version="v1.9.1", app_ok=0, app_sentence="the signature did not check")
        ck("F7 report: an app step that failed says so with its sentence",
           b and json.loads(b[1]) == {"app": {"slug": "weather", "version": "v1.9.1", "ok": False,
                                              "sentence": "the signature did not check"}})
        b = body("E", app_slug="weather", app_version="v1.9.1", app_ok=1, has_step=1, step_x=2, step_n=3)
        ck("F7 report: a result rides with the next step, in §3.5's order",
           b and list(json.loads(b[1])) == ["app", "step"] and json.loads(b[1])["step"] == {"x": 2, "n": 3})
        b = body("E", app_slug="weather", app_version="v1.9.1", app_ok=0, app_sentence="no", has_step=1, step_n=0,
                 holds_fw="v1.9.0", holds_free=5)
        ck("F7 report: the run's last result clears the step and carries the holds",
           b and list(json.loads(b[1])) == ["app", "step", "holds"] and json.loads(b[1])["step"] is None)
        b = body("E", has_step=1, step_x=2, step_n=5)
        ck("report: step x of n", b and json.loads(b[1]) == {"step": {"x": 2, "n": 5}})
        b = body("E", has_step=1, step_n=0)
        ck("report: step null clears it", b and json.loads(b[1]) == {"step": None})
        for x, n in [(0, 5), (6, 5), (1, 33)]:
            ck("report: step %d of %d is never sent" % (x, n), body("E", has_step=1, step_x=x, step_n=n) is None)
        b = body("E", has_declined=1, declined_fw="v1.9.1", declined="weather=v1.9.1;pomodoro=v1.9.2")
        ck("report: Not now declines the firmware and the apps",
           b and json.loads(b[1]) == {"declined": {"firmware": "v1.9.1", "apps": [
               {"slug": "weather", "version": "v1.9.1"}, {"slug": "pomodoro", "version": "v1.9.2"}]}})
        b = body("E", has_declined=1, declined="weather=v1.9.1")
        ck("report: declined with no firmware", b and json.loads(b[1]) == {"declined": {"apps": [{"slug": "weather", "version": "v1.9.1"}]}})
        themes = ";".join("clock-skeleton-%012x=%d" % (i, 4294967295) for i in range(64))
        apps32 = ";".join("app%02d=v1000.1000.1000" % i for i in range(32))
        b = body("E", dl_id="d" * 64, dl_ok=0, dl_sentence="y" * 200, holds_fw=HF, holds_apps=apps32,
                 holds_themes=themes, holds_free=16777215)
        j = json.loads(b[1]) if b else {}
        ck("report: holds with 64 themes and 32 apps fit 4 KiB, themes cut, still one object",
           b and b[0] <= 4095 and list(j.get("holds", {})) == ["firmware", "apps", "themes", "freeKb"] and
           0 < len(j["holds"]["themes"]) < 64 and len(j["holds"]["apps"]) == 32)
        b = body("E", dl_id="d1", dl_ok=1, holds_fw=HF, holds_apps="clock=v1.9.0",
                 holds_themes="clock-skeleton-1a2b3c4d5e6f=7;Bad Id=1", holds_free=20480)
        ck("report: holds is §3.5's shape; a theme id outside the grammar is left out",
           b and json.loads(b[1]) == {"delivery": {"id": "d1", "ok": True}, "holds": {
               "firmware": HF, "apps": [{"slug": "clock", "version": "v1.9.0"}],
               "themes": [{"id": "clock-skeleton-1a2b3c4d5e6f", "serial": 7}], "freeKb": 20480}})
        ck("report: the token has no field to ride in", "token" not in open(CORE).read())

        b = body("C", tel=0, holds_fw=HF, holds_apps="clock=v1.9.0", holds_free=20480)
        ck("check-in: telemetry off is false (v1.9.2: the themes ride, empty says so)", b and json.loads(b[1]) == {
            "firmware": HF, "apps": [{"slug": "clock", "version": "v1.9.0"}], "themes": [], "freeKb": 20480, "telemetry": False})
        b = body("C", tel=1, up=86400, resets=0, last="poweron", heap=41, holds_fw=HF, holds_free=1)
        j = json.loads(b[1]) if b else {}
        ck("check-in: telemetry on is exactly the four fields",
           j.get("telemetry") == {"uptimeS": 86400, "resets": 0, "lastReset": "poweron", "heapMinKb": 41})
        b = body("C", tel=1, up=1, resets=900, last="exploded", heap=99999, holds_fw=HF, holds_free=1)
        j = json.loads(b[1]) if b else {}
        ck("check-in: resets and heap capped, an unknown reset word is other",
           j.get("telemetry") == {"uptimeS": 1, "resets": 255, "lastReset": "other", "heapMinKb": 65535})

        # ---- BF35 (v1.9.2 §4): the check-in is a holdings carrier too --------------------------------
        b = body("C", tel=1, up=60, resets=1, last="sw", heap=400, holds_fw=HF, holds_apps="clock=v1.9.0",
                 holds_themes="clock-skeleton-1a2b3c4d5e6f=7;Bad Id=1", holds_free=20480)
        j = json.loads(b[1]) if b else {}
        ck("BF35 a check-in with a theme held carries it, in the report's shape, broken ids left out",
           b and list(j) == ["firmware", "apps", "themes", "freeKb", "telemetry"] and
           j["themes"] == [{"id": "clock-skeleton-1a2b3c4d5e6f", "serial": 7}] and b[0] == len(b[1]))
        ck("BF35 the themes ride after the apps and before the free space, as everywhere else",
           b and b[1].find('"apps"') < b[1].find('"themes"') < b[1].find('"freeKb"') < b[1].find('"telemetry"'))
        b = body("C", tel=1, up=60, resets=1, last="sw", heap=400, holds_fw=HF, holds_apps="clock=v1.9.0",
                 holds_themes="-", holds_free=20480)
        ck("BF35 a card that will not list says nothing about themes rather than an empty list",
           b and '"themes"' not in b[1] and json.loads(b[1])["telemetry"] == {"uptimeS": 60, "resets": 1,
                                                                              "lastReset": "sw", "heapMinKb": 400})
        b = body("C", tel=1, up=60, resets=1, last="sw", heap=400, holds_fw=HF, holds_apps="clock=v1.9.0",
                 holds_themes='we"ird=1;back\\slash=2;ctrl\x01x=3;clock-skeleton-1a2b3c4d5e6f=7', holds_free=20480)
        ck("BF35 a hostile theme id never reaches the body: the grammar filter drops the entry whole",
           b and json.loads(b[1]).get("themes") == [{"id": "clock-skeleton-1a2b3c4d5e6f", "serial": 7}])
        th40 = ";".join("clock-skeleton-%012x=%d" % (i, 4294967295) for i in range(40))
        b = body("C", cap=900, tel=1, up=60, resets=1, last="sw", heap=400, holds_fw=HF,
                 holds_apps="clock=v1.9.0", holds_themes=th40, holds_free=20480)
        j = json.loads(b[1]) if b else {}
        ck("BF35 a 40-theme over-cap check-in set truncates whole entries, never a half name",
           b and b[0] <= 899 and isinstance(j.get("themes"), list) and 0 < len(j["themes"]) < 40 and
           all(len(t["id"]) == 27 and t["serial"] == 4294967295 for t in j["themes"]))
        ck("BF35 and the truncation leaves the body a whole object with its tail",
           b and list(j) == ["firmware", "apps", "themes", "freeKb", "telemetry"] and
           j["freeKb"] == 20480 and j["telemetry"] == {"uptimeS": 60, "resets": 1, "lastReset": "sw", "heapMinKb": 400})

        # ---- BF35: the holds-dirty flag, one RAM bool, marked and folded ------------------------------
        ck("dirty: a boot starts owing nothing", c.op("U i") == "DIRTY 0" and c.op("U o") == "OWED 0")
        ck("dirty: a store marks the debt", c.op("U m") == "DIRTY 1" and c.op("U o") == "OWED 1")
        ck("dirty: marking twice is still one debt", c.op("U m") == "DIRTY 1")
        ck("dirty: an unanswered carry does not pay it", c.op("U f 1 0") == "DIRTY 1")
        ck("dirty: an answered carry of nothing does not pay it", c.op("U f 0 1") == "DIRTY 1")
        ck("dirty: an answered fresh carry pays it (the set-report-clear leg)", c.op("U f 1 1") == "DIRTY 0" and c.op("U o") == "OWED 0")
        ck("dirty: and marking again starts the round trip anew (the clear-set leg)", c.op("U m") == "DIRTY 1" and c.op("U o") == "OWED 1")
        ck("dirty: a fold with nothing owed changes nothing", c.op("U i") == "DIRTY 0" and c.op("U f 1 1") == "DIRTY 0")
        # v1.9.16d W7: a push that did not go is tried again, never dropped on the first miss
        busy = [c.op("U r 1 %d" % t) for t in range(26)]
        ck("W7 a busy card is tried again every 5 s, 24 times (two minutes), then left to the session or check-in",
           busy[:24] == ["RETRY 5"] * 24 and busy[24:] == ["RETRY 0"] * 2)
        ck("W7 a failed report is tried again after 30, 60 and 120 s, then left to the session or check-in",
           [c.op("U r 0 %d" % t) for t in range(5)] == ["RETRY 30", "RETRY 60", "RETRY 120", "RETRY 0", "RETRY 0"])

        # ---- the schedule (§9.1) ----------------------------------------------------------------------
        H = 3600 * SEC
        firsts = [int(c.op("F 1 %d %d" % (5 * SEC, rnd)).split()[1]) for rnd in (0, 1, 86400, 86401, 4294967295, 12345)]
        ck("schedule: the first check-in is boot + 1..25 h", all(5 * SEC + H <= v <= 5 * SEC + 25 * H for v in firsts) and
           min(firsts) == 5 * SEC + H and max(firsts) == 5 * SEC + 25 * H)
        nexts = [int(c.op("F 2 %d %d" % (H, rnd)).split()[1]) for rnd in (0, 1800, 3600, 3601, 4294967295)]
        ck("schedule: then every 24 h +/- 30 min", all(H + 24 * H - 1800 * SEC <= v <= H + 24 * H + 1800 * SEC for v in nexts) and
           min(nexts) == H + 24 * H - 1800 * SEC and max(nexts) == H + 24 * H + 1800 * SEC)

        # ---- grammar ------------------------------------------------------------------------------------
        def gram(s):
            return c.op("G " + hx(s))[5:]
        ck("grammar: an id", gram("cm3x9K_-") == "1 0 0 0")
        ck("grammar: a slug and a theme id", gram("clock-skeleton_1") == "1 1 0 1")
        ck("grammar: a version", gram("v1.9.0") == "0 0 1 0" and gram("1.9.0") == "0 0 1 0" and gram("v1.9") == "0 0 0 0")
        ck("grammar: a 33-char slug is not one, a 64-char theme id is", gram("a" * 33) == "1 0 0 1" and gram("a" * 65) == "0 0 0 0")

        # ---- B8: the seed in the session answer (docs/specs/o3-extras-firmware.md §1) ----------------
        SA, ST = "cd" * 32, "ef" * 32
        APP = {"slug": "clock", "version": "v1.9.0", "size": 1276716, "sha256": SA}
        THM = {"name": "Skeleton", "size": 3495144, "sha256": ST}
        UPD = {"firmware": None, "apps": [{"id": "rel1", "slug": "weather", "version": "v1.9.1", "size": 1000, "sha256": SHA}]}

        def seed(doc, over=0):
            b = doc if isinstance(doc, (str, bytes)) else json.dumps(doc)
            return c.op("H %d %s" % (over, hx(b)))
        GOOD = "SEED 2 1 v1.9.0,1276716,%s 1 Skeleton,3495144,%s" % (SA, ST)
        r = seed({"orb": {"name": "Kitchen orb"}, "updates": UPD, "seed": {"app": APP, "theme": THM}})
        ck("S0 a seed with its theme is read whole", r.startswith(GOOD + " NAME 1 Kitchen orb UPD 1"))
        r = seed({"seed": {"app": APP}, "updates": UPD})
        ck("S0 a seed without a theme is the app alone", r.startswith("SEED 2 1 v1.9.0,1276716,%s 0 -" % SA))
        ck("S0 theme null is no theme", seed({"seed": {"app": APP, "theme": None}}).startswith("SEED 2 1 v1.9.0,1276716,%s 0 -" % SA))
        ck("S0 seed null is no seed", seed({"seed": None, "updates": UPD}).startswith("SEED 2 0 "))
        ck("S0 no seed key, no seed", seed({"updates": UPD}).startswith("SEED 2 0 "))
        ck("S0 whitespace inside the seed object is fine",
           seed('{"seed": {  "app" : %s , "theme":%s }  ,"updates":null}' % (json.dumps(APP), json.dumps(THM))).startswith(GOOD))
        bad_seeds = [
            ("seed an array", {"seed": [APP]}), ("seed a string", {"seed": "clock"}),
            ("no app", {"seed": {"theme": THM}}),
            ("the app not the clock", {"seed": {"app": dict(APP, slug="weather"), "theme": THM}}),
            ("the app slug missing", {"seed": {"app": {k: v for k, v in APP.items() if k != "slug"}}}),
            ("the app sha missing", {"seed": {"app": {k: v for k, v in APP.items() if k != "sha256"}}}),
            ("the app version bad", {"seed": {"app": dict(APP, version="1.9")}}),
            ("the app size 0", {"seed": {"app": dict(APP, size=0)}}),
            ("the app size over the app door", {"seed": {"app": dict(APP, size=3000001)}}),
            ("the app size fractional", {"seed": {"app": dict(APP, size=12.5)}}),
            ("the app size a string", {"seed": {"app": dict(APP, size="12")}}),
            ("the app sha uppercase", {"seed": {"app": dict(APP, sha256=SA.upper())}}),
            ("the app sha short", {"seed": {"app": dict(APP, sha256=SA[:-2])}}),
            ("the theme size over the store door", {"seed": {"app": APP, "theme": dict(THM, size=0x00820001)}}),
            ("the theme name empty", {"seed": {"app": APP, "theme": dict(THM, name="")}}),
            ("the theme name with a control byte", {"seed": {"app": APP, "theme": dict(THM, name="Ske\nleton")}}),
            ("the theme sha missing", {"seed": {"app": APP, "theme": {"name": "Skeleton", "size": 5}}}),
            ("the theme an array", {"seed": {"app": APP, "theme": [THM]}}),
        ]
        for name, doc in bad_seeds:
            doc = dict(doc, updates=UPD)
            r = seed(doc)
            ck("S1 %s: the seed dropped, the answer read" % name, r.startswith("SEED 2 0 ") and r.endswith("UPD 1"))
        dup_app = '{"seed":{"app":%s,"app":%s},"updates":%s}' % (json.dumps(APP), json.dumps(APP), json.dumps(UPD))
        ck("S1 the app twice drops the seed", seed(dup_app).startswith("SEED 2 0 ") and seed(dup_app).endswith("UPD 1"))
        dup_sz = '{"seed":{"app":{"slug":"clock","version":"v1.9.0","size":5,"size":6,"sha256":"%s"}},"updates":null}' % SA
        ck("S1 a field twice drops the seed", seed(dup_sz).startswith("SEED 2 0 "))
        two = '{"seed":{"app":%s},"seed":{"app":%s},"updates":%s}' % (json.dumps(APP), json.dumps(APP), json.dumps(UPD))
        ck("S1 two seeds drop both", seed(two).startswith("SEED 2 0 ") and seed(two).endswith("UPD 1"))
        ck("S1 an unknown key inside the seed is skipped", seed({"seed": {"app": dict(APP, extra={"a": [1]}), "later": 1}}).startswith("SEED 2 1 v1.9.0"))
        ck("S1 a malformed seed breaks the answer as any malformed JSON does",
           seed('{"seed":{"app":{"slug":"clock"},"updates":null}').startswith("SEED -1 0 "))
        ck("S1 the answer past the read cap reads nothing", seed({"seed": {"app": APP}}, over=1).startswith("SEED -1 0 "))
        r = sess({"seed": {"app": APP}, "updates": UPD})
        ck("S1 BF13: the check-in reads a seed now (bf-v191 firmware §13)", c.op("h " + hx(json.dumps({"seed": {"app": APP}, "updates": None}))) == "CNAME 2 0 - 1")

        # the plan: never over a clock the seed did not bring
        NONE, SKIP, BOTH, THEME, DONE = range(5)
        def plan(on, th, hc, mk):
            return int(c.op("p %d %d %d %d" % (on, th, hc, mk)).split()[1])
        ck("S2 nothing offered, nothing done", plan(0, 1, 0, 0) == NONE and plan(0, 1, 1, 1) == NONE)
        ck("S2 no clock: the app and the theme", plan(1, 1, 0, 0) == BOTH and plan(1, 0, 0, 0) == BOTH and plan(1, 1, 0, 1) == BOTH)
        ck("S2 the owner's own clock is never touched", plan(1, 1, 1, 0) == SKIP and plan(1, 0, 1, 0) == SKIP and plan(1, 1, 1, 7) == SKIP)
        ck("S2 the seed's own clock: only the owed theme", plan(1, 1, 1, 1) == THEME)
        ck("S2 the seed's own clock and no theme: done", plan(1, 0, 1, 1) == DONE)

        # resume: the waits, the range, the count after a resume
        waits = [int(c.op("r %d" % k).split()[1]) for k in range(0, 8)]
        ck("S6 the resume waits are 2, 4, 8, 16, 30, 30 s, then none", waits == [0, 2000, 4000, 8000, 16000, 30000, 30000, 0])
        def cr(frm, size, h):
            return c.op("c %d %d %s" % (frm, size, hx(h))) == "CR 1"
        H0 = "content-type: application/octet-stream\n"
        ck("S6 a 206's range for exactly the rest", cr(1000, 5000, H0 + "content-range: bytes 1000-4999/5000\n"))
        ck("S6 the header name in any case, spaces around", cr(1000, 5000, "Content-Range:   bytes 1000-4999/5000  \r\n"))
        for name, h in [("another start", "content-range: bytes 999-4999/5000\n"), ("another end", "content-range: bytes 1000-4998/5000\n"),
                        ("another total", "content-range: bytes 1000-4999/5001\n"), ("a star total", "content-range: bytes 1000-4999/*\n"),
                        ("no unit", "content-range: 1000-4999/5000\n"), ("another unit", "content-range: items 1000-4999/5000\n"),
                        ("absent", H0), ("two of them", "content-range: bytes 1000-4999/5000\ncontent-range: bytes 1000-4999/5000\n"),
                        ("trailing junk", "content-range: bytes 1000-4999/5000x\n"), ("a sign", "content-range: bytes +1000-4999/5000\n"),
                        ("past 32 bits", "content-range: bytes 1000-4294967296/4294967297\n"),
                        ("eleven digits", "content-range: bytes 00000001000-4999/5000\n")]:
            ck("S5 a 206 with %s is refused" % name, not cr(1000, 5000, h))
        ck("S5 a resume from 0 or past the end is no range", not cr(0, 5000, "content-range: bytes 0-4999/5000\n") is False and
           not cr(5000, 5000, "content-range: bytes 5000-4999/5000\n"))
        r = c.op("u 5000 1200 3800 3800")
        ck("S6 after a break the declared length is the rest, and the count goes on", r == "RES 1 1 1 1200 5000 0")
        ck("S5 a resume declaring the whole file is refused", c.op("u 5000 1200 5000 3800").split()[2] == "0")
        ck("S5 a resume's bytes past the size are refused", c.op("u 5000 1200 -1 3801") == "RES 1 1 0 1200 1200 1")

        # the seed report
        b = body("E", has_seed=1, seed_ok=1)
        ck("S9 the seed report: ok", b and json.loads(b[1]) == {"seed": {"ok": True}})
        b = body("E", has_seed=1, seed_ok=1, seed_sentence="this orb already has a clock")
        ck("S9 the seed report: ok with its note", b and json.loads(b[1]) == {"seed": {"ok": True, "sentence": "this orb already has a clock"}})
        b = body("E", has_seed=1, seed_ok=0, seed_sentence="the download was damaged")
        ck("S9 the seed report: failed with its sentence", b and json.loads(b[1]) == {"seed": {"ok": False, "sentence": "the download was damaged"}})
        b = body("E", has_seed=1, seed_ok=0)
        ck("S9 a failure always carries a sentence", b and json.loads(b[1]) == {"seed": {"ok": False, "sentence": "the orb gave no reason"}})

        # ---- B11: the name ----------------------------------------------------------------------------
        def nm(site, applied=None):
            return c.op("n %s %s" % (hx(site), hx(applied) if applied is not None else "-"))
        ck("N1 a plain name is due when none was applied", nm("Kitchen orb") == "NAMEOK 1 1")
        ck("N1 the same name again is not due", nm("Kitchen orb", "Kitchen orb") == "NAMEOK 1 0")
        ck("N1 a rename on the site is due", nm("Hall clock", "Kitchen orb") == "NAMEOK 1 1")
        ck("N1 case is a change", nm("kitchen orb", "Kitchen orb") == "NAMEOK 1 1")
        for bad in ["", " Kitchen", "Kitchen ", ".Kitchen", "Kitchen.", "_Kit", "Kit_", "Kit  chen", "Kit..chen", "Kit\"chen",
                    "K<b>", "Kitch\u00e9n", "a" * 33, "Kit\tchen", "Kit/chen"]:
            ck("N2 %r breaks the site's grammar" % bad, nm(bad) == "NAMEOK 0 0")
        ck("N2 32 characters, dots and dashes are fine", nm("a.b-c_d " + "e" * 24) == "NAMEOK 1 1")
        r = c.op("O " + hx(json.dumps({"name": "Hall clock"})))
        ck("N3 a work 200 with only a name is nothing to fetch, its name read", r == "WNAME 2 1 Hall clock 0")
        r = c.op("O " + hx(json.dumps({"name": "Hall  clock", "deliveries": [DEL]})))
        ck("N3 a work name that breaks the grammar is left out, the work kept", r == "WNAME 2 0 - 1")
        r = c.op("O " + hx(json.dumps({"name": 7})))
        ck("N3 a work name that is not a string is left out", r == "WNAME 2 0 - 0")
        r = c.op("O " + hx('{"name":"A","name":"B"}'))
        ck("N3 a work name twice breaks the answer (as before)", r.startswith("WNAME -1 "))
        ck("N4 the session's orb.name", seed({"orb": {"name": "Desk", "id": "x"}}).split(" NAME ")[1].startswith("1 Desk"))
        ck("N4 a session orb that is not an object is ignored", seed({"orb": "Desk", "updates": UPD}).split(" NAME ")[1] == "0 - UPD 1")
        ck("N4 orb twice breaks the answer", seed('{"orb":{"name":"A"},"orb":{"name":"B"}}').startswith("SEED -1 "))
        ck("N4 orb.name twice breaks the answer", seed('{"orb":{"name":"A","name":"B"}}').startswith("SEED -1 "))
        ck("N4 the check-in's orb.name", c.op("h " + hx(json.dumps({"orb": {"name": "Desk"}, "updates": None}))) == "CNAME 2 1 Desk 0")
        ck("N4 a check-in name over 32 is left out",
           c.op("h " + hx(json.dumps({"orb": {"name": "a" * 40}, "updates": None}))) == "CNAME 2 0 - 0")

        # ---- SM: the move in an answer (docs/specs/sm-site-move-firmware.md §2) ----
        def mv(kind, doc):
            return c.op("m %s %s" % (kind, hx(doc if isinstance(doc, str) else json.dumps(doc)))).split()

        for kind, doc in (("w", {"deliveries": [], "move": "https://b.example"}),
                          ("s", {"orb": {}, "move": "https://b.example:8443"}),
                          ("c", {"move": "https://" + "a" * 55})):
            t = mv(kind, doc)
            ck("SM %s: the order to move is read" % kind, t[1] == "2" and t[2] == "1" and t[3] == doc["move"])
        for bad_move in ("http://b.example", "https://b.example/x", "https://b.example.", "",
                         "b.example", "https://" + "a" * 56, "ftp://b.example", "https://b.example:0"):
            t = mv("w", {"deliveries": [], "move": bad_move})
            ck("SM work leaves out the broken move %r, answer stands" % bad_move, t[1] == "2" and t[2] == "0")
            t = mv("s", {"orb": {}, "move": bad_move})
            ck("SM session leaves out the broken move %r, answer stands" % bad_move, t[1] == "2" and t[2] == "0")
        for odd in ("null", "12", "true", "{}", "[]", '"https://b.example"'):
            t = mv("c", '{"move":%s}' % odd)
            ck("SM check-in reads over move %s" % odd, t[1] == "2" and t[2] == ("1" if odd.endswith('"') else "0"))
        t = mv("w", '{"deliveries":[],"move":"https://b.example","move":"https://c.example"}')
        ck("SM a work move twice breaks the answer", t[1] == "-1")
        t = mv("s", '{"orb":{},"move":"https://b.example","move":"https://c.example"}')
        ck("SM a session move twice breaks the answer", t[1] == "-1")
        t = mv("c", '{"move":"https://b.example"}')
        ck("SM a bare check-in with the order is an answer", t[1] == "2" and t[2] == "1")

        # ---- G17 (v1.9.1 BF17): the ring's value is the core's, not this loop's pace ----
        def ring(want, *feed):
            line = c.op("g %d %s" % (want, " ".join(str(f) for f in feed)))
            steps, tail = line.split(" | ")
            return [int(x) for x in steps.split()[1:]], tail
        slow, tail = ring(4096, "4x1024")               # a slow 4 KB file, four bytes at a time
        ck("G17 a slow file's first byte moves the ring, to nothing", slow and slow[0] == 0)
        ck("G17 a slow file's ring moves a tenth at a time", all(s % 10 == 0 for s in slow))
        ck("G17 a slow file's ring is told at most 201 times", 0 < len(slow) <= 201)
        ck("G17 and it never steps back", "mono 1" in tail and slow == sorted(slow))
        ck("G17 the last thing it is told is the whole ring", slow[-1] == 1000)
        ck("G17 the ring was told the same number of times as the steps printed",
           tail.startswith("calls %d" % len(slow)))
        ck("G17 a tenth of the bytes buys no step at all",
           ring(100000, "50x19") == ([0], "calls 1 mono 1 perm 0"))
        ck("G17 no size is no percentage: the ring is never asked",
           ring(0, 0, 0, 0) == ([], "calls 0 mono 1 perm -1"))
        broke, _ = ring(1000, 500, 600)                 # more than the size came: it stops there
        ck("G17 a damaged body leaves the ring short of whole, never at 100%", broke == [500])
        cut, tail = ring(10000, 1000, "R", 4000)        # the fetch broke at 10% and came back
        ck("G17 a resume carries the ring on from where it stood", cut == [100, 500] and "mono 1" in tail)

        # ---- v192 §5: the owed report's record ----------------------------------------------------------
        def rw(*args):
            m = re.match(r"RPTW (\d+) ([0-9a-f]*)-$", c.op("@ rptw " + " ".join(str(x) for x in args)))
            return bytes.fromhex(m.group(2)) if m and int(m.group(1)) else b""

        def rr(b):
            return c.op("@ rptr " + bytes(b).hex())

        rec = rw("d1", 1, hx("the card was busy"), 3, 12, 1)
        ck("rpt: a failed delivery's record writes and reads back whole, fields in order",
           rec and rr(rec) == "RPTR 1 d1 1 the card was busy 3 12 1")
        ck("rpt: the record is the owner-rec shape: version byte, then a length-prefixed id",
           len(rec) > 3 and rec[0] == 1 and rec[1] == 2 and rec[2:4] == b"d1")
        ck("rpt: the record fits the key's cap of 192 bytes", 0 < len(rec) <= 192)
        rec2 = rw("d1", 0, "-", 0, 0, 1)
        ck("rpt: an ok report with no sentence is a record too, and reads back the same",
           rec2 and rr(rec2) == "RPTR 1 d1 0 - 0 0 1")
        rec3 = rw("d1", 1, hx("x" * 96), 65535, 65535, 3)
        ck("rpt: a sentence at the record's 96-byte cap rides whole, counts capped included",
           len(rec3) == 107 and rr(rec3) == "RPTR 1 d1 1 " + "x" * 96 + " 65535 65535 3")
        ck("rpt: a broken id, an outcome past fail and tries past the cap are no records",
           c.op("@ rptw d1! 1 - 0 0 1").split()[1] == "0" and
           c.op("@ rptw d1 2 - 0 0 1").split()[1] == "0" and
           c.op("@ rptw d1 1 - 0 0 4").split()[1] == "0")
        ck("rpt: a torn tail is rejected (a record is never silently shorter)", rr(rec[:-2]) == "RPTR 0 - 0 - 0 0 0")
        ck("rpt: extra bytes past the tail are rejected (the walk must land on the length)",
           rr(rec + b"\x00") == "RPTR 0 - 0 - 0 0 0")
        ck("rpt: a bad version byte is rejected", rr(b"\x02" + rec[1:]) == "RPTR 0 - 0 - 0 0 0")
        nul = bytes(rec[:10]) + b"\x00" + bytes(rec[11:])   # a NUL punched into the sentence
        ck("rpt: a NUL inside a sentence is rejected", rr(nul) == "RPTR 0 - 0 - 0 0 0")
        zid = bytes([1, 0]) + rec[2:]                      # a zero-length id
        ck("rpt: a zero-length id is rejected", rr(zid) == "RPTR 0 - 0 - 0 0 0")
        big = bytearray(rec); big[1] = 99                  # an id longer than the field or the record
        ck("rpt: an over-long id is rejected", rr(bytes(big)) == "RPTR 0 - 0 - 0 0 0")
        ck("rpt: an empty record is rejected", c.op("@ rptr -") == "RPTR 0 - 0 - 0 0 0")
        ck("rpt: a hostile record leaves the caller nothing, and the writer refuses tries 255 too",
           c.op("@ rptm") == "RPTM 0 0 1")
        ck("rpt: the site's ok (204 or 404) clears the debt; a failure keeps it while a try is left",
           c.op("@ rpta 1 1") == "RPTA 1" and c.op("@ rpta 1 0") == "RPTA 0" and c.op("@ rpta 2 0") == "RPTA 0")
        ck("rpt: the third failed attempt drops the debt, once",
           c.op("@ rpta 3 0") == "RPTA 2" and c.op("@ rpta 3 1") == "RPTA 1")
    finally:
        c.close()
    return fails


# ---- lints over the glue ---------------------------------------------------------------------

# ---- BF v1.9.1 (docs/specs/bf-v191-bench-fixes-firmware.md §5-§8, §13) ------------------------------

BF_SOURCES = ["main/art/orb_theme.c", "main/input/input_router.c", "main/app/orb_link_badge.c",
              "main/net/orb_claim_words.h", "main/main.c", "main/net/orb_studio.h",
              "main/net/words.en.json"]

# §7.3 fates, as orb_studio_core.h numbers them
SHOW_NONE, SHOW_PENDING, SHOW_ON_GLASS, SHOW_NO_APP, SHOW_REQUESTED = range(5)
R_NONE, R_PENDING, R_SHOWN, R_REFUSED, R_GLASS, R_CARD, R_OVER = range(7)


def bf_core_checks(exe):
    fails = []

    def ck(name, ok):
        RAN[0] += 1
        if not ok:
            fails.append(name)

    c = Studio(exe)
    try:
        # ---- §7.3 / A7.4: each wornWhy has its own forced path ----
        def worn(show, route, late=0, held=0):
            return c.op("@ worn %d %d %d %d" % (show, route, late, held))
        ck("A7.4 already on the glass: worn", worn(SHOW_ON_GLASS, R_NONE) == "WORN 1 -")
        ck("A7.4 the switch landed: worn", worn(SHOW_REQUESTED, R_SHOWN) == "WORN 1 -")
        ck("A7.4 point B: no-app", worn(SHOW_NO_APP, R_NONE) == "WORN 0 no-app")
        ck("A7.4 point D: app-refused", worn(SHOW_REQUESTED, R_REFUSED) == "WORN 0 app-refused")
        ck("A7.4 point E: card-held", worn(SHOW_REQUESTED, R_CARD) == "WORN 0 card-held")
        ck("A7.4 point F: overtaken", worn(SHOW_REQUESTED, R_OVER) == "WORN 0 overtaken")
        ck("A7.4 point C: glass-held", worn(SHOW_REQUESTED, R_GLASS) == "WORN 0 glass-held")
        ck("A7.4 not known yet: wait on", worn(SHOW_PENDING, R_NONE) == "WORN -1 -" and
           worn(SHOW_REQUESTED, R_PENDING) == "WORN -1 -" and worn(SHOW_NONE, R_NONE) == "WORN -1 -")
        ck("A7.4 not known in 10 s: timeout", worn(SHOW_PENDING, R_NONE, 1) == "WORN 0 timeout" and
           worn(SHOW_REQUESTED, R_PENDING, 1) == "WORN 0 timeout" and worn(SHOW_NONE, R_NONE, 1) == "WORN 0 timeout")
        ck("A7.4 a known answer beats the clock", worn(SHOW_REQUESTED, R_SHOWN, 1) == "WORN 1 -" and
           worn(SHOW_REQUESTED, R_CARD, 1) == "WORN 0 card-held")

        # ---- §8.3 step 6 / A8.1: the three point-B row words ----
        ck("A8.1 an installed app row: no line", c.op("@ row 1 1 1") == "ROW -")
        ck("A8.1 no row: missing", c.op("@ row 0 0 0") == "ROW missing" and c.op("@ row 0 1 1") == "ROW missing")
        ck("A8.1 a row not installed: not-installed", c.op("@ row 1 0 1") == "ROW not-installed")
        ck("A8.1 an installed row that is not an app: not-app", c.op("@ row 1 1 0") == "ROW not-app")

        # ---- §7.3: worn in the report body ----
        def rbody(**kw):
            r = c.op("E %s" % kvs(**kw))
            m = re.match(r"BODY (\d+) (.*)$", r)
            return json.loads(m.group(2)) if m else None
        j = rbody(dl_id="d1", dl_ok=1, has_worn=1, worn=1)
        ck("worn:true rides an ok delivery", j and j["delivery"] == {"id": "d1", "ok": True, "worn": True})
        j = rbody(dl_id="d1", dl_ok=1, has_worn=1, worn=0, worn_why="no-app")
        ck("worn:false carries its word", j and j["delivery"] == {"id": "d1", "ok": True, "worn": False, "wornWhy": "no-app"})
        for word in ("no-app", "app-refused", "card-held", "overtaken", "glass-held", "timeout", "app-held",
                     "store-only"):
            j = rbody(dl_id="d1", dl_ok=1, has_worn=1, worn=0, worn_why=word)
            ck("the word %s is sent" % word, j and j["delivery"].get("wornWhy") == word)
        # v192 §6 (ruling 5): the store's answer is the one word a send reports and a device never
        # answers with about itself, so it is spelled with its dash like its seven kin and the
        # near-miss spellings are refused exactly as the others are.
        j = rbody(dl_id="d1", dl_ok=1, has_worn=1, worn=0, worn_why="store-only")
        ck("§6 ruling 5: a store-only send reports worn:false with its word",
           j and j["delivery"] == {"id": "d1", "ok": True, "worn": False, "wornWhy": "store-only"})
        ck("§6 ruling 5: no show and route answer is the store's word",
           all("store-only" not in worn(s, r, l, h)
               for s in range(5) for r in range(7) for (l, h) in ((0, 0), (1, 1))))
        for bad in ("<script>", "", "No-App", "no-app ", "app-held2", "storeonly", "store-only ", "store_only"):
            j = rbody(dl_id="d1", dl_ok=1, has_worn=1, worn=0, worn_why=bad)
            ck("an unknown word %r leaves worn out" % bad, j and j["delivery"] == {"id": "d1", "ok": True})
        j = rbody(dl_id="d1", dl_ok=1)
        ck("no worn asked: none sent (a v1.9.0 site's shape)", j and j["delivery"] == {"id": "d1", "ok": True})
        # ---- §7.2 / A7.2: the glass name sanitizer ----
        def gname(raw):
            b = raw.encode("utf-8", "surrogatepass") if isinstance(raw, str) else raw
            r = c.op("@ gname " + (b.hex() if b else "-"))
            m = re.match(r"GNAME (\d+) ([0-9a-f]*)-$", r)
            return (int(m.group(1)), bytes.fromhex(m.group(2)).decode("utf-8", "backslashreplace")) if m else (None, r)
        ck("A7.2 a plain name stands", gname("Kid's watch") == (11, "Kid's watch"))
        ck("A7.2 the RLO override is stripped", gname("\u202eevil") == (4, "evil"))
        ck("A7.2 every bidi control is stripped",
           gname("a\u202ab\u202bc\u202cd\u202de\u2066f\u2067g\u2068h\u2069i\u200ej\u200fk\u061cl") == (12, "abcdefghijkl"))
        ck("A7.2 zero-widths and BOM are stripped", gname("z\u200bw\u200cj\u200dx\u2060y\ufeffq") == (6, "zwjxyq"))
        ck("A7.2 bell + SGR escape -> empty -> no name", gname("\x07\x1b[31m") == (0, ""))
        ck("A7.2 an SGR inside a name is taken out whole", gname("re\x1b[1;31md") == (3, "red"))
        ck("A7.2 an OSC title escape is taken out whole", gname("a\x1b]0;pwn\x07b") == (2, "ab"))
        ck("A7.2 C1 CSI is taken out whole", gname("a\u009b31mb") == (2, "ab"))
        ck("A7.2 controls are stripped, newlines become one blank",
           gname("a\x01b\x7fc\u0085d\nE\r\n\tF") == (8, "abcd E F"))
        g80 = "abcdefghij" * 8
        ck("A7.2 80 bytes -> 24 glyphs", gname(g80) == (24, g80[:24]))
        n, t = gname("é" * 40)
        ck("A7.2 runes the font lacks become ? and still count 24", (n, t) == (24, "?" * 24))
        n, t = gname("\u00b0" * 30)
        ck("A7.2 the font's degree sign stays, 24 of them, no split rune", n == 24 and t == "\u00b0" * 24)
        n, t = gname("\u2022" * 30)
        ck("A7.2 the font's bullet stays, 24 of them", n == 24 and t == "\u2022" * 24)
        ck("A7.2 emoji and CJK become ?", gname("cat \U0001f431 \u732b") == (7, "cat ? ?"))
        for raw, want in ((b"\xc0\xafx", "??x"), (b"\xed\xa0\x80y", "???y"), (b"\xf8\x88\x80\x80\x80", "?????"),
                          (b"\xe2\x82", "??"), (b"ok\xff", "ok?")):
            ck("A7.2 broken UTF-8 %r is ? per byte, never passed through" % raw, gname(raw)[1] == want)
        ck("A7.2 blanks only -> no name", gname("   \t \u00a0\u3000 ") == (0, ""))
        ck("A7.2 leading and trailing blanks go, runs become one", gname("  a   b  ") == (3, "a b"))
        ck("A7.2 a blank never ends the 24", gname("x" * 23 + " yz") == (23, "x" * 23))
        ck("A7.2 tag characters and variation selectors go", gname("a\U000e0041b\ufe0fc") == (3, "abc"))
        ck("A7.2 empty in, no name", gname("") == (0, ""))
        # a small out never cuts a rune
        c.op("@ gcap 5")
        r = c.op("@ gname " + ("\u00b0\u00b0\u00b0".encode().hex()))
        ck("A7.2 a small buffer cuts on a rune boundary", r == "GNAME 2 c2b0c2b0-")
        c.op("@ gcap 4")
        r = c.op("@ gname " + ("\u00b0\u00b0\u00b0".encode().hex()))
        ck("A7.2 a rune that does not fit with its NUL is not written", r == "GNAME 1 c2b0-")
        c.op("@ gcap 0")

        # ---- §1.2 / A7.3: the item's name, hostile shapes ----
        DLV = {"id": "d1", "kind": "theme", "size": 100, "sha256": "a" * 64, "overwrite": False}
        def wname(doc):
            return c.op("@ wname " + hx(doc if isinstance(doc, str) else json.dumps(doc)))
        ck("A7.3 the name is read", wname({"deliveries": [dict(DLV, name="Kid's watch")]}) == "WN 2 1 " + b"Kid's watch".hex())
        ck("A7.3 no name: none", wname({"deliveries": [DLV]}) == "WN 2 1 -")
        for bad in (12, {"a": 1}, ["x"], None, True, "", "x" * 4096, "x" * 96):
            ck("A7.3 a name %r drops the name and keeps the item" % (str(bad)[:12],),
               wname({"deliveries": [dict(DLV, name=bad)]}) == "WN 2 1 -")
        ck("A7.3 95 bytes is a name", wname({"deliveries": [dict(DLV, name="y" * 95)]}) == "WN 2 1 " + ("y" * 95).encode().hex())
        twice = '{"deliveries":[{"id":"d1","kind":"theme","size":100,"sha256":"%s","overwrite":false,"name":"A","name":"B"}]}' % ("a" * 64)
        ck("A7.3 a name twice drops the name and keeps the item", wname(twice) == "WN 2 1 -")
        twice2 = '{"deliveries":[{"id":"d1","kind":"theme","size":100,"sha256":"%s","overwrite":false,"name":"A","name":3}]}' % ("a" * 64)
        ck("A7.3 a name then a number drops both", wname(twice2) == "WN 2 1 -")
        thrice = '{"deliveries":[{"id":"d1","kind":"theme","size":100,"sha256":"%s","overwrite":false,"name":1,"name":"B"}]}' % ("a" * 64)
        ck("A7.3 a number then a name drops both", wname(thrice) == "WN 2 1 -")
        ck("A7.3 a second id still breaks the item (O3's rule stands)",
           wname('{"deliveries":[{"id":"d1","id":"d2","kind":"theme","size":100,"sha256":"%s","overwrite":false}]}' % ("a" * 64)) == "WN -1 0")

        # ---- §7.2 / A7.1: the arriving card, once per id ----
        def arr(dels):
            r = c.op("@ arr " + hx(json.dumps({"deliveries": dels})))
            m = re.match(r"ARR (\d+) ([0-9a-f]*)-$", r)
            return (int(m.group(1)), bytes.fromhex(m.group(2)).decode("utf-8", "backslashreplace")) if m else (None, r)
        ck("A7.1 a takeable item raises arriving(name)", arr([dict(DLV, id="a1", name="Kid's watch")]) == (1, "Arriving: Kid's watch"))
        ck("A7.1 a repeated poll raises no second card", arr([dict(DLV, id="a1", name="Kid's watch")]) == (0, ""))
        ck("A7.1 no name: a design is arriving", arr([dict(DLV, id="a2")]) == (1, "A design is arriving"))
        ck("A7.1 a hostile name is cleaned on the card", arr([dict(DLV, id="a3", name="\u202e\x1b[31mevil")]) == (1, "Arriving: evil"))
        ck("A7.1 a name that cleans to nothing is no name", arr([dict(DLV, id="a4", name="\u200b\u200b")]) == (1, "A design is arriving"))
        ck("A7.1 three new: Arriving: 3 designs",
           arr([dict(DLV, id="b1"), dict(DLV, id="b2", name="x"), dict(DLV, id="b3")]) == (3, "Arriving: 3 designs"))
        ck("A7.1 an old id beside a new one: only the new one counts",
           arr([dict(DLV, id="b1"), dict(DLV, id="b4", name="Fresh")]) == (1, "Arriving: Fresh"))
        # v1.9.16 bench round 2 (step 11, R1b): an app is announced as an app
        APPA = {k: v for k, v in dict(DLV, kind="app", slug="news", version="v1.9.16", release="rel1").items()
                if k != "overwrite"}
        ck("bench2 an app with no name is an app arriving, not a design",
           arr([dict(APPA, id="p1")]) == (1, "An app is arriving"))
        ck("bench2 an app with a name says its name", arr([dict(APPA, id="p2", name="Weather")]) == (1, "Arriving: Weather"))
        ck("bench2 two apps are counted as apps", arr([dict(APPA, id="p3"), dict(APPA, id="p4")]) == (2, "Arriving: 2 apps"))
        ck("bench2 an app and a design together are counted as things",
           arr([dict(APPA, id="p5"), dict(DLV, id="p6")]) == (2, "Arriving: 2 things"))
        ck("bench2 a design alone is still a design", arr([dict(DLV, id="p7")]) == (1, "A design is arriving"))
        ck("bench2 firmware is announced as firmware, whatever it is called",
           arr([{"id": "p8", "kind": "firmware", "version": "v1.9.17", "size": 100, "sha256": "a" * 64,
                 "name": "x"}]) == (1, "New firmware is arriving"))
        ck("A7.1 an item this orb cannot take raises no card", arr([dict(DLV, id="c1", kind="widget")]) == (0, ""))
        ck("A7.1 an empty list raises no card", arr([]) == (0, ""))

        # ---- owner 2026-12-02: a reach flip's check-in, at once but at most one a minute ----
        def rat(now, last, pend=0, pat=0):
            return int(c.op("@ reachat %d %d %d %d" % (now, last, pend, pat)).split()[1])
        S = 1000000
        ck("bench2 reach: a first flip checks in 3 s on", rat(100 * S, 0) == 103 * S)
        ck("bench2 reach: a flip long after the last one checks in 3 s on", rat(500 * S, 100 * S) == 503 * S)
        ck("bench2 reach: a flip 10 s after a check-in waits out the minute", rat(110 * S, 100 * S) == 160 * S)
        ck("bench2 reach: a flip while one waits joins it", rat(105 * S, 0, 1, 103 * S) == 103 * S)
        ck("bench2 reach: a later flip joins the waiting minute too", rat(130 * S, 100 * S, 1, 160 * S) == 160 * S)

        # ---- v1.9.16c F3 (contract 1): a 429'd check-in waits max(Retry-After, 60 s doubling to 30 min) ----
        def cib(ra, step):
            o = c.op("@ cibusy %d %d" % (ra, step)).split()
            return int(o[1]), int(o[2])
        ladder, step = [], 0
        for _ in range(8):
            w, step = cib(10, step)
            ladder.append(w // 1000)
        ck("F3 a busy site's ladder: 60 s, doubling, held at 30 min (%s)" % ladder,
           ladder == [60, 120, 240, 480, 960, 1800, 1800, 1800])
        ck("F3 a Retry-After longer than the step is waited whole", cib(300, 0) == (300000, 120000))
        ck("F3 a Retry-After shorter than 60 s still waits the minute", cib(5, 0) == (60000, 120000))
        ck("F3 no Retry-After at all is the step alone", cib(0, 240000) == (240000, 480000))
        ck("F3 a day's cap (Retry-After hours) is honoured up to a day, never past it",
           cib(7200, 0)[0] == 7200000 and cib(10 ** 9, 0)[0] == 86400000)
        ck("F3 a step past the cap stays at it", cib(0, 99999999) == (1800000, 1800000))

        # ---- v1.9.16c F4 (contract 4): a work session ends at the first empty poll ----
        once = lambda: c.op("@ once")
        done = lambda: c.op("@ idledone")
        c.op("I"); c.op("S 0 0")
        ck("F4 a session being opened can be marked a work session", once() == "ONCE 1 1")
        c.op("P 1000 0")
        ck("F4 an empty poll ends a work session, DONE (7)", done() == "IDLEDONE 1 0 7")
        c.op("I"); c.op("S 0 0"); c.op("P 1000 0")
        ck("F4 an owner's session goes on past an empty poll", done() == "IDLEDONE 0 2 0")
        ck("F4 and a polling session cannot be made a work session afterwards", once() == "ONCE 0 0")
        c.op("I"); c.op("S 0 0"); once(); c.op("P 1000 0"); c.op("Z 2000")
        ck("F4 a work session mid-update is not ended by the poll", done().startswith("IDLEDONE 0 2"))
        c.op("I")
        ck("F4 nothing to mark with no session", once() == "ONCE 0 0")
        c.op("S 0 0"); once(); c.op("T 2"); c.op("S 5000 0"); c.op("P 6000 0")
        ck("F4 a new session after a work one starts as the owner's", done() == "IDLEDONE 0 2 2")

        # ---- §7.2: the pill, monotone percentages ----
        ck("§7.2 the pill before the first byte", c.op("@ pill 1 1 -1") == "PILL receiving")
        ck("§7.2 the pill with its percentage", c.op("@ pill 1 1 43") == "PILL receiving 43%")
        ck("§7.2 several: the count", c.op("@ pill 1 3 43") == "PILL receiving 1/3 43%")
        ck("§7.2 the pill fits its 23 bytes", len(c.op("@ pill 4 4 100")) - 5 <= 23)
        pcts = [int(c.op("@ pct %d 1000" % g).split()[1]) for g in (0, 1, 9, 10, 430, 999, 1000, 5000)]
        ck("A7.1 the percentage is whole, monotone, never past 100", pcts == [0, 0, 0, 1, 43, 99, 100, 100])
        ck("§7.2 no size: 0", c.op("@ pct 5 0") == "PCT 0")
        # ---- §5 / A5.3: SEED's line ----
        SA, ST = "ab" * 32, "cd" * 32
        def sline(text, allow=0):
            return c.op("@ sline %d %s" % (allow, text.encode("latin-1").hex() if text is not None else "-"))
        def op_(origin, a=SA, t=ST):
            return origin.encode().hex() + " " + a + " " + t
        ck("A5.1 a good SEED line orders an unlinked seed",
           sline(op_("https://test.theorb.studio")) == "SLINE OK 2 https://test.theorb.studio %s %s" % (SA, ST))
        ck("A5.1 the hashes are lowercased", sline(op_("https://a.example", SA.upper(), ST.upper())) == "SLINE OK 2 https://a.example %s %s" % (SA, ST))
        ck("A5.1 an upper-case hex origin reads", sline("https://a.example".encode().hex().upper() + " " + SA + " " + ST).startswith("SLINE OK 2 https://a.example "))
        BADO = "SLINE bad-origin 0 - - -"
        ck("A5.3 a 64-byte origin is refused", sline(op_("https://" + "a" * 56)) == BADO)
        ck("A5.3 a 63-byte origin is a name", sline(op_("https://" + "a" * 55)).startswith("SLINE OK 2 "))
        ck("A5.3 http: in a release build is refused", sline(op_("http://a.example")) == BADO)
        ck("A5.3 http: in a development build reads", sline(op_("http://a.example"), allow=1).startswith("SLINE OK 2 http://a.example "))
        for name, text in (("non-hex", "zz " + SA + " " + ST), ("odd hex", "6 " + SA + " " + ST), ("no fields", None), ("empty", ""),
                           ("origin only", "https://a.example".encode().hex()),
                           ("one hash", "https://a.example".encode().hex() + " " + SA),
                           ("a fourth field", op_("https://a.example") + " x"),
                           ("a short hash", op_("https://a.example", SA[:-2])),
                           ("a long hash", op_("https://a.example", SA + "ab")),
                           ("a non-hex hash", op_("https://a.example", "g" * 64)),
                           ("two spaces", "https://a.example".encode().hex() + "  " + SA + " " + ST),
                           ("a NUL in the origin", "68747470733a2f2f00612e6578616d706c65 " + SA + " " + ST),
                           ("a NUL after a good origin", "https://a.example".encode().hex() + "00" + "evil".encode().hex() + " " + SA + " " + ST),
                           ("a path on the origin", op_("https://a.example/seed")),
                           ("a space in the origin", op_("https://a.ex ample")),
                           ("a newline in the origin", op_("https://a.example\n")),
                           ("ftp", op_("ftp://a.example")),
                           ("a trailing space", op_("https://a.example") + " ")):
            ck("A5.3 SEED with %s -> bad-origin" % name, sline(text) == BADO)

        # ---- §13: the order's record ----
        def ordw(kind, tries, origin="-", a=SA, t=ST):
            r = c.op("@ ordw %d %d %s %s %s" % (kind, tries, origin, a, t))
            m = re.match(r"ORDW (\d+) ([0-9a-f]*)-$", r)
            return bytes.fromhex(m.group(2)).decode("latin-1") if m and int(m.group(1)) else None
        def ordr(rec, allow=0):
            return c.op("@ ordr %d %s" % (allow, rec.encode("latin-1").hex() if rec else "00")).split()
        ck("A13.1 a linked order's record", ordw(1, 0) == "L 0")
        ck("A13.1 an unlinked order's record", ordw(2, 1, "https://a.example") == "U 1 https://a.example %s %s" % (SA, ST))
        ck("§13 no record for no order, or a tries past 3", ordw(0, 0) is None and ordw(1, 4) is None)
        ck("§13 no record for an unlinked order without its hashes", ordw(2, 0, "https://a.example", "x") is None)
        ck("A13.1 a linked record reads back", ordr("L 0") == ["ORDR", "1", "1", "0", "-", "-", "-"])
        ck("A13.1 tries read back", ordr("L 3")[1:4] == ["1", "1", "3"])
        ck("A13.1 an unlinked record reads back",
           ordr("U 2 https://a.example %s %s" % (SA, ST)) == ["ORDR", "1", "2", "2", "https://a.example", SA, ST])
        for name, rec in (("tries past 3", "L 4"), ("no tries", "L "), ("a trailing byte", "L 0 "), ("another kind", "X 0"),
                          ("http in a release build", "U 0 http://a.example %s %s" % (SA, ST)),
                          ("a bad origin", "U 0 https://a.example/x %s %s" % (SA, ST)),
                          ("a short hash", "U 0 https://a.example %s %s" % (SA[:-1], ST)),
                          ("a missing hash", "U 0 https://a.example %s" % SA),
                          ("a trailing field", "U 0 https://a.example %s %s x" % (SA, ST)),
                          ("a NUL", "L\x000"), ("empty", ""), ("too long", "U 0 https://" + "a" * 300)):
            ck("§13 a record with %s is not an order" % name, ordr(rec)[1:3] == ["0", "0"])
        ck("§13 an http record in a development build reads", ordr("U 0 http://a.example %s %s" % (SA, ST), allow=1)[1] == "1")

        # A13.4 / A13.2: tries per boot, three at most
        ck("A13.2 a boot counts its try", c.op("@ ordb 1 0") == "ORDB 1 1" and c.op("@ ordb 2 2") == "ORDB 1 3")
        ck("A13.2 after three boots the order is given up", c.op("@ ordb 1 3") == "ORDB 0 3" and c.op("@ ordb 2 3") == "ORDB 0 3")
        ck("§13 no order, no try", c.op("@ ordb 0 0") == "ORDB 0 0")
        ck("A5.1 an unlinked order is the clock and its theme, sizes from the answer, the cable's hashes",
           c.op("@ oseed 2 %s %s" % (SA, ST)) == "OSEED 1 0 %s 1 0 %s noname" % (SA, ST))
        ck("§13 a linked order is no seed of its own", c.op("@ oseed 1 %s %s" % (SA, ST)).startswith("OSEED 0 "))

        # BF5: the size SEED's doors leave out is the answer's Content-Length, within the ceiling
        ck("A5.1 the size is adopted from Content-Length", c.op("@ adopt 0 1268411 3000000") == "ADOPT 1 1 1268411 0")
        ck("A5.2 no Content-Length or 0: refused", c.op("@ adopt 0 0 3000000") == "ADOPT 0 0 0 1" and c.op("@ adopt 0 -1 3000000") == "ADOPT 0 0 0 1")
        ck("A5.2 past the door's ceiling: refused", c.op("@ adopt 0 3000001 3000000") == "ADOPT 0 0 0 1")
        ck("§5 a known size is never replaced", c.op("@ adopt 100 999 3000000") == "ADOPT 1 0 100 1")

        # ---- §13 / A13.1, A13.3: the check-in's seed ----
        APPS = {"slug": "clock", "version": "v1.9.1", "size": 1268411, "sha256": SA}
        THS = {"name": "Skeleton", "size": 3495144, "sha256": ST}
        def cseed(doc):
            return c.op("@ cseed " + hx(doc if isinstance(doc, str) else json.dumps(doc)))
        ck("A13.1 a check-in answer's seed is read", cseed({"seed": {"app": APPS, "theme": THS}}) == "CSEED 2 1 %s 1268411 1 3495144 -" % SA)
        ck("A13.1 a check-in seed with no theme", cseed({"seed": {"app": APPS, "theme": None}}) == "CSEED 2 1 %s 1268411 0 0 -" % SA)
        ck("A13.3 a broken check-in seed drops the seed, not the answer",
           cseed({"seed": {"app": dict(APPS, sha256="zz")}, "orb": {"name": "Kitchen orb"}}) == "CSEED 2 0 - 0 0 0 Kitchen orb")
        ck("A13.3 a check-in seed for another app is no seed", cseed({"seed": {"app": dict(APPS, slug="weather")}}).startswith("CSEED 2 0 "))
        ck("A13.3 two seeds in a check-in: neither", cseed('{"seed":{"app":%s},"seed":{"app":%s}}' % (json.dumps(APPS), json.dumps(APPS))).startswith("CSEED 2 0 "))
        ck("A13.3 a check-in seed past the app ceiling is no seed", cseed({"seed": {"app": dict(APPS, size=3000001)}}).startswith("CSEED 2 0 "))
        # ---- §8.4 / A8.7: a held app ----
        ck("A8.7 a delivery for a held clock: worn:false, app-held",
           worn(SHOW_REQUESTED, R_REFUSED, 0, 1) == "WORN 0 app-held" and worn(SHOW_REQUESTED, R_PENDING, 1, 1) == "WORN 0 app-held")
        ck("A8.7 held, but shown anyway (never in practice): worn", worn(SHOW_REQUESTED, R_SHOWN, 0, 1) == "WORN 1 -")
        ck("A8.7 held and not known yet: wait on", worn(SHOW_REQUESTED, R_PENDING, 0, 1) == "WORN -1 -")
        ck("A8.7 a held row whose answer is a card: still app-held (the true cause)", worn(SHOW_REQUESTED, R_CARD, 0, 1) == "WORN 0 app-held")
        b = c.op("B %s" % kvs(ask=0, holds_fw="v1.9.1", holds_apps="clock=v1.9.0!;weather=v1.9.0", holds_free=1))
        j = json.loads(b.split(" ", 2)[2]) if b.startswith("BODY ") else {}
        ck("§8.4 holds.apps[] says held:true on a held row, and nothing on the others",
           j.get("apps") == [{"slug": "clock", "version": "v1.9.0", "held": True}, {"slug": "weather", "version": "v1.9.0"}])
        ck("§8.4 held is never sent false (the site refuses held:false)", '"held":false' not in b)
        r = c.op("E %s" % kvs(dl_id="d1", dl_ok=1, holds_fw="v1.9.1", holds_apps="clock=v1.9.0!"))
        ck("§8.4 the report's holds carry held too", '"apps":[{"slug":"clock","version":"v1.9.0","held":true}]' in r)
        # the plan sees has_clock false for a held clock (seed_has_clock, linted): it brings the clock
        ck("A8.3 a held clock counts as none: the seed brings it", c.op("p 1 1 0 0") == "PLAN 2")
        ck("A8.3 a signed clock and mark 0: skipped, as today", c.op("p 1 1 1 0") == "PLAN 1")
    finally:
        c.close()
    return fails


def bf_lint_checks(files):
    fails = []

    def ck(name, ok):
        RAN[0] += 1
        if not ok:
            fails.append(name)

    glue = code_only(files["main/net/orb_studio.c"])
    theme = code_only(files["main/art/orb_theme.c"])
    router = code_only(files["main/input/input_router.c"])

    # §8.3 step 6: point B's line, in the service, with the core's row word
    svc = fn_body(theme, "void orb_theme_service(void)")
    ck("A8.1 point B's log line is the spec's",
       'ESP_LOGW(TAG, "stored for %s but no installed app to show it (row: %s)", s_show_slug, row);' in svc)
    ck("A8.1 the row word comes from the core",
       "orb_studio_core_show_row(app != NULL, app && app->installed," in svc)
    ck("§7.3 the service watches the switch before asking for it",
       -1 < svc.find("input_router_watch(app);") < svc.find("input_router_request(app);"))
    ck("§7.3 the store moves the count on where it chooses a theme",
       "s_show_fate = ORB_STUDIO_SHOW_PENDING;\n    s_show_gen++;" in theme)
    # the router records each fate where it happens
    for fate, near in (("ORB_STUDIO_ROUTE_GLASS_HELD", "a theme store holds the glass"),
                       ("ORB_STUDIO_ROUTE_REFUSED", "staying on %s"),
                       ("ORB_STUDIO_ROUTE_SHOWN", '"screen -> %s"'),
                       ("ORB_STUDIO_ROUTE_CARD_HELD", "gave the glass back where it stood"),
                       ("ORB_STUDIO_ROUTE_OVERTAKEN", "watch_end(was,")):
        i = router.find(near)
        ck("§7.3 the router records %s" % fate, i >= 0 and fate in router[i:i + 400])
    # the glue: the store, and then the answer at once — v192 §6 (ruling 5): a send that stored
    # answers store-only and the report goes; nothing waits for a wear any more, and the wait
    # stands sealed behind ORB_STUDIO_WORN_WAIT as the seam the same tail would call.
    td = fn_body(glue, "static bool take_delivery(const orb_studio_delivery_t *dv)")
    ck("§7.3 the count is read before the store is posted",
       -1 < td.find("(void)orb_theme_show_fate(NULL, 0, &gen0);") < td.find("orb_theme_post_bundle(committed);"))
    ck("§6 ruling 5: the send's answer is the store's word, not a wear it waits for",
       -1 < td.find("job_wait();") < td.find('const char *answer = "store-only";') <
       td.find("delivered_worn(dv, refused ? orb_theme_try_why() : NULL, refused ? NULL : answer);") and
       td.count("orb_theme_show") == 1)     # the count probe only: a send asks the glass for nothing
    ck("§6 ruling 5: the wear wait is sealed - the tail calls it from no arm that builds",
       re.search(r"#if ORB_STUDIO_WORN_WAIT\s*\n\s*answer = wait_worn\(gen0\);[^\n]*\n#endif\s*\n\s*delivered_worn\(", td) is not None and
       td.count("wait_worn(") == 1)
    ww = fn_body(glue, "static const char *wait_worn(uint32_t gen0)")
    ck("§6 ruling 5: the sealed wait stays the seam it was, off by default",
       re.search(r"#ifndef ORB_STUDIO_WORN_WAIT\s*\n#define ORB_STUDIO_WORN_WAIT 0\s*\n#endif", glue) is not None and
       re.search(r"#if ORB_STUDIO_WORN_WAIT\s*\nstatic const char \*wait_worn\(uint32_t gen0\)", glue) is not None)
    ck("§7.3 the wait pauses the idle timer and gives it back",
       -1 < ww.find("orb_studio_sm_pause(&s_sm, now_us());") < ww.find("orb_studio_sm_resume(&s_sm, now_us());"))
    ck("§7.3 the wait ends by the core's verdict, at most 10 s",
       "ORB_STUDIO_WORN_WAIT_MS" in ww and "orb_studio_core_worn(show, route, held, late, &why)" in ww and
       "if (gen == gen0) show = ORB_STUDIO_SHOW_NONE;" in ww)
    ck("§6 ruling 5: a store-only send logs as the ordinary case, not as an anomaly",
       re.search(r'else if \(worn && !strcmp\(worn, "store-only"\)\)[\s\S]{0,240}?'
                 r'ESP_LOGI\(TAG, "delivery %s installed: store-only", dv->id\);\s*\n\s*else if \(worn && worn\[0\]\) ESP_LOGW',
                 fn_body(glue, "static void delivered_worn(const orb_studio_delivery_t *dv, const char *why, const char *worn)")) is not None)
    # ---- v192 §6 (ruling 5): a link turns Studio Mode on for the window and says so, once ----
    sts = fn_body(glue, "bool orb_studio_start(bool ask)")
    lch = fn_body(glue, "void orb_studio_link_changed(void)")
    init_b = fn_body(glue, "void orb_studio_init(const orb_studio_hooks_t *hooks, bool setup_boot)")
    task_b = fn_body(glue, "static void studio_task(void *arg)")
    ck("§6 ruling 5: the sentence is the ruling's, to the letter, with no trailing period",
       '#define ORB_STUDIO_LINK_NOTE "Studio Mode is on for 15 minutes; send a design now"' in glue)
    # The words file owns the sentence: the repo's word rule (design §2, v192-fw-design.md:104-106)
    # puts every user-facing word in main/net/words.en.json. The #define above is the compiled
    # mirror the glass reads at the moment the window opens, and this is the row that keeps the two
    # the same text — the drift check host_boot_words_test runs on the orb.boot.* sentences.
    wtxt = json.loads(files["main/net/words.en.json"]).get("orb.link.studio-on-15")
    ck("§6 the words file carries orb.link.studio-on-15",
       isinstance(wtxt, dict) and isinstance(wtxt.get("text"), str))
    ck("§6 the compiled mirror matches the words file byte for byte",
       isinstance(wtxt, dict) and wtxt.get("text") ==
       (re.search(r'#define ORB_STUDIO_LINK_NOTE "([^"]*)"', glue) or [None, None])[1])
    ck("§6 the link's own hook marks the window it opens (claim and handover call it)",
       -1 < lch.find("if (s_hooks.post_nvs)") < lch.find("s_link_arms = true;"))
    ck("§6 the sentence is painted as the link's window opens, once",
       re.search(r"if \(s_link_arms\) \{[\s\S]{0,700}?s_link_arms = false;[\s\S]{0,300}?"
                 r"orb_link_badge_note\(ORB_STUDIO_LINK_NOTE, \d+\);", sts) is not None and sts.count("s_link_arms") == 2)
    hold = re.search(r"orb_link_badge_note\(ORB_STUDIO_LINK_NOTE, (\d+)\)", sts)
    ck("§6 the glass holds the sentence no longer than the store notes' 8 s, never the window",
       hold is not None and int(hold.group(1)) == 8000)
    ck("§6 the window is the core's one figure: the glue defines no second 15 minutes",
       re.search(r"#define\s+\w*(IDLE|WINDOW|MINUTE)\w*\s", glue) is None and
       re.search(r"#define\s+ORB_STUDIO_WORN_WAIT\s", glue) is not None)
    ck("§6 ruling 5: the boot read paints nothing - a boot opens no window (§1)",
       "s_link_arms" not in init_b and "orb_studio_sm_start" not in init_b and "ORB_STUDIO_LINK_NOTE" not in init_b)
    ck("§6 a relink's handover re-opens the window once, on the fresh clock, and the sentence rides it",
       re.search(r"if \(s_reopen\) \{\s*s_reopen = false;\s*\(void\)orb_studio_start\(false\);", task_b) is not None and
       task_b.count("s_reopen = false") == 1)
    ck("§6 the menu's ON row opens a window no sentence claims: only the link's hook marks it",
       "orb_studio_link_changed" not in code_only(files["main/menu/menu_view.c"]) and
       glue.count("s_link_arms = true") == 1)
    sd_b = fn_body(glue, "static const char *seed_theme(const orb_studio_seed_t *sd, int i, int k, bool wear, bool *end, const char **note)")
    ck("§6 ruling 5: the claim seed's road keeps its own answer - no worn word, no store-only, no wait",
       "has_worn" not in fn_body(glue, "static int run_seed(const orb_studio_seed_t *sd)") and
       "store-only" not in sd_b and "wait_worn(" not in sd_b and
       -1 < sd_b.find("job_wait();") < sd_b.find("orb_theme_try_why()"))
    # §7.2: the card before any download, the name only through the sanitizer
    sp = fn_body(glue, "static void session_poll(void)")
    ck("A7.1 the card is raised before the first download",
       -1 < sp.find("orb_studio_core_arrivals(&s_arrive, &s_work, card, sizeof card)") < sp.find("take_delivery(&s_work.d[i])"))
    ck("§7.2 the card shows for 3 s", "orb_link_badge_note(card, 3000);" in sp)
    ck("§7.2 the pill goes back to STUDIO after each delivery",
       -1 < sp.find("take_delivery(&s_work.d[i]);") < sp.find("s_recv_on = false;"))
    ck("§7.2 the site's name reaches nothing in the glue but the core's card",
       not re.search(r"\.name\b", re.sub(r"s_(?:upd|work|cupd)\.(?:has_)?name", "", glue).replace("sd->theme_name", "")))
    core_src = code_only(files["main/net/orb_studio_core.c"])
    arrb = fn_body(core_src, "int orb_studio_core_arrivals(")
    ck("§7.2 the card's name passes the sanitizer", "orb_studio_core_glass_name(one->name, nm, sizeof nm) > 0" in arrb)
    badge = code_only(files["main/app/orb_link_badge.c"])
    ck("§7.2 the pill reads the receiving words", "orb_studio_receiving(want, sizeof want)" in badge)
    ck("§7.2 the note card claims its own keep-out box and gives it back",
       "gfx_keepout_set(GFX_KO_NOTE," in badge and "gfx_keepout_clear(GFX_KO_NOTE);" in badge)
    ck("§7.2 a note is copied under the lock, capped",
       re.search(r"portENTER_CRITICAL\(&s_note_mux\);\s*size_t i = 0;\s*for \(; text\[i\] && i < ORB_LINK_NOTE_MAX; i\+\+\)", badge) is not None)
    words = files["main/net/orb_claim_words.h"]
    for w in ("ORB_STUDIO_W_ARRIVING", "ORB_STUDIO_W_ARRIVING_ANON", "ORB_STUDIO_W_ARRIVING_N", "ORB_STUDIO_W_PILL_RECV",
              "ORB_STUDIO_W_ARRIVING_APP", "ORB_STUDIO_W_ARRIVING_FW", "ORB_STUDIO_W_ARRIVING_N_APPS",
              "ORB_STUDIO_W_ARRIVING_N_MIXED"):
        ck("words: %s lives in the words file" % w, "#define %s " % w in words)
    ck("words: the core spells none of the card's English", "Arriving" not in core_src and "receiving" not in core_src)
    # Owner ruling R1 (2026-11-24): usage data is the link's. A claim stores the link, so it is on;
    # a release (the 401 erase), an unlink or a move erases the link record, so it is off. No other state.
    netc = code_only(files["main/net/orb_net.c"])
    ck("R1 the serial door has no TELEMETRY verb (a v1.9.1 orb calls it unknown)", "TELEMETRY" not in netc)
    ck("R1 usage data is on exactly while linked",
       re.search(r"bool orb_studio_telemetry_enabled\(void\)\s*\{\s*return orb_studio_linked\(\);\s*\}", glue) is not None)
    ck("R1 the check-in's telemetry follows the link",
       ".on = orb_studio_telemetry_enabled()," in fn_body(glue, "static void checkin(void)"))
    ck("R1 the check-in still runs only with the link in hand (so off once released)",
       -1 < fn_body(glue, "static void checkin(void)").find("!orb_claim_link_get(&s_link)") < fn_body(glue, "static void checkin(void)").find("orb_studio_core_checkin_body("))
    ck("R1 no setting: the old key is neither read nor written, and no setter is left",
       "ST_KEY_TELEMETRY" not in glue and "orb_studio_set_telemetry" not in glue + code_only(files["main/menu/menu_view.c"])
       and "orb_studio_set_telemetry" not in files["main/net/orb_studio.h"] and "orb_studio_telemetry_serial" not in files["main/net/orb_studio.h"])
    ck("R1 words: no usage toast left", "TELEMETRY" not in files["main/net/orb_claim_words.h"])
    ck("R1 the core has no TELEMETRY operand parser", "telemetry_arg" not in core_src)
    # Owner ruling R8: a linked orb checks in daily whatever "Check for updates" says; the
    # setting gates only the update notice, and switching it off clears the one showing.
    cbody = fn_body(glue, "static void checkin(void)")
    ck("R8 the check-in is not skipped for the setting", "s_checkin_on" not in cbody.split("orb_studio_core_checkin(")[0])
    ck("R8 the update notice is gated by the setting",
       re.search(r"if \(s_checkin_on\) orb_studio_core_notice\(&s_cupd, s_notice, sizeof s_notice\);\s*else s_notice\[0\] = '\\0';", cbody) is not None)
    sc = fn_body(glue, "void orb_studio_set_checkin(bool on)")
    ck("R8 switching it off clears the notice showing", re.search(r"if \(!on\) \{\s*lock\(\);\s*s_notice\[0\] = '\\0';\s*unlock\(\);", sc) is not None)
    ck("the settings are committed, not only set", "if (e == ESP_OK) e = nvs_commit(h);" in fn_body(glue, "static esp_err_t nvs_put_u8("))
    ck("§6 the setup boot has the note card too", "orb_link_badge_init()" in fn_body(code_only(files["main/main.c"]), "static void setup_boot(void)"))
    # §5 / §13: SEED, the order, the check-in's seed
    fns = functions(glue)
    netc2 = code_only(files["main/net/orb_net.c"])
    ck("A5.3 the serial door routes SEED to the studio with the boot's kind",
       re.search(r'vlen == 4 && !memcmp\(line, "SEED", 4\)\)\s*\{\s*ESP_LOGI\(TAG, "%s", orb_studio_seed_serial\(vlen < strlen\(line\) \? operand : NULL, s_setup_boot\)\);', netc2) is not None and
       netc2.count("orb_studio_seed_serial(") == 1)
    ss = fns.get("orb_studio_seed_serial", "")
    ck("A5.3/A5.4 SEED: the grammar, then the owner's clock, then the card, before anything is written",
       'if (seed_has_clock()) return "SEED-NAK has-clock";' in ss and
       -1 < ss.find('return "SEED-NAK bad-origin";') < ss.find('return "SEED-NAK has-clock";') <
       ss.find('return "SEED-NAK no-card";') < ss.find("order_put(&o, "))
    ck("A5.3 the origin grammar is the build's (http only in a development build)",
       "orb_studio_core_seed_line(operand, ST_ALLOW_HTTP, &o)" in ss and "#if CONFIG_ORB_CLAIM_ALLOW_HTTP" in files["main/net/orb_studio.c"])
    ck("§5 a setup boot never says no-card (it never mounts the card)", "if (!setup_boot && !orb_sd_mounted()) return \"SEED-NAK no-card\";" in ss)
    ck("§13 SEED's ACK comes after the order is committed", -1 < ss.find("if (order_put(&o, ") < ss.rfind('return "SEED-ACK";'))
    ck("§13 a claim's order is never replaced by the cable's", ss.find("cur.kind == ORB_STUDIO_ORDER_LINKED") < ss.find("order_put(&o, "))
    op = fns.get("order_put", "")
    ck("§13 the order record commits", "if (e == ESP_OK) e = nvs_commit(h);" in op and "nvs_erase_key(h, ST_KEY_ORDER)" in op)
    putters = sorted(n for n, b in fns.items() if "order_put(" in b)
    ck("flash: the order is written only by the radio task's turn and the serial verb (radio task)",
       putters == ["orb_studio_nvs_on_radio", "orb_studio_seed_serial"])
    ck("flash: no order write from the PSRAM stack's functions",
       all("order_put(" not in fns.get(f, "") and "nvs_" not in fns.get(f, "")
           for f in ("run_order", "run_seed", "seed_alone", "order_clear", "checkin", "studio_task")))
    ini = fns.get("orb_studio_init", "")
    ck("A13.2 three boots tried: the order is erased and the glass says so",
       re.search(r"if \(o\.tries >= ORB_STUDIO_ORDER_TRIES\) \{\s*if \(nvs_erase_key\(h, ST_KEY_ORDER\) == ESP_OK\) \(void\)nvs_commit\(h\);[\s\S]{0,200}orb_link_badge_note\([^;]{0,90}ORB_STUDIO_W_SEED_GAVE_UP, 10000\);", ini) is not None)
    ck("A13.1 a kept order is acted on at this boot's lease (no RTC needed)", "s_order_due = true;" in ini and "esp_reset_reason" not in ini.split("s_order_due = true;")[0][-400:])
    tk = fns.get("studio_task", "")
    ck("A13.4 the order runs once a boot: cleared before it runs, with no session up",
       re.search(r"if \(s_order_due && !session_on\(\) && s_hooks\.leased && s_hooks\.leased\(\)\) \{\s*s_order_due = false;[^\n]*\n(?:\s*orb_reach_hold\(ORB_REACH_BY_STUDIO\);[^\n]*\n)?\s*run_order\(\);", tk) is not None)   # SV 2a: the wake channel closes first
    ck("A13.4 s_order_due is raised only by init and the cable's SEED",
       sorted(n for n, b in fns.items() if "s_order_due = true" in b) == ["orb_studio_init", "orb_studio_seed_serial"])
    ro = fns.get("run_order", "")
    ck("A13.2 each acting boot counts its try first", -1 < ro.find("orb_studio_core_order_boot(&s_order)") < ro.find("s_pend_order = true;") < ro.find("checkin();"))
    ck("A13.1 a linked order is one check-in now", re.search(r"s_order_checkin = true;\s*checkin\(\);\s*s_order_checkin = false;", ro) is not None)
    ck("A5.1 an unlinked order fetches on a client with no key", "seed_alone(&sd, client_anon(o.origin), true)" in ro)
    ci = fns.get("checkin", "")
    ck("A13.1 the check-in's seed runs the seed (its plan guards the owner's clock)",
       re.search(r"if \(s_cupd\.seed\.on\) \{[^}]*seed_alone\(&sd, client_new\(true\), false\);", ci) is not None)
    ck("§13 an order whose check-in brought no seed ends", re.search(r"\} else if \(s_order_checkin\) \{\s*order_clear\(", ci) is not None)
    rs = fns.get("run_seed", "")
    ck("A13.1 success erases the order; a failure keeps it for the next boot",
       re.search(r"if \(!why\) \{\s*seed_mark\(0\);\s*order_clear\(", rs) is not None and rs.count("order_clear(") == 1)
    ck("A5.1 SEED's doors are never reported to (no key) and their seed owes no session",
       re.search(r"if \(!s_anon\) \{(?:\s*(?:/\*[\s\S]*?\*/|orb_studio_holds_t hd;|holds_of\(&hd, true\);))*\s*const orb_studio_report_t r", rs) is not None and "if (!s_anon) orb_studio_owe_session();" in rs)
    ck("§13 a seed with no session leaves the idle timer alone", rs.count("if (!s_alone) {") == 2)
    sa_ = fns.get("seed_alone", "")
    ck("§13 a seed with no session holds s_cli only for itself", -1 < sa_.find("s_cli = cli;") < sa_.find("run_seed(sd)") < sa_.find("orb_https_free(s_cli);") < sa_.find("s_cli = NULL;"))
    ck("§13 s_alone and s_anon are set only around that run",
       sorted(n for n, b in fns.items() if re.search(r"s_anon = (?:anon|true)", b)) == ["seed_alone"] and
       sorted(n for n, b in fns.items() if re.search(r"s_alone = true", b)) == ["seed_alone"])
    sfb = fns.get("seed_fetch", "")
    ck("A5.1 SEED's sizes are the answer's, within the doors' ceilings",
       "d->adopt = size ? 0 : theme ? ORB_THEME_UPLOAD_MAX : ORB_APP_UPLOAD_MAX;" in sfb and
       "if (d->adopt && !orb_studio_dl_adopt(&d->dl, (int64_t)len, d->adopt)) d->declared_bad = true;" in fns.get("dl_sink", ""))
    ck("A5.2 no size learned: nothing is filed", "if (!d->dl.want) { seed_drop(d);" in sfb)
    ck("A5.2 a hash mismatch says so in the log", 'ESP_LOGW(TAG, "seed: hash mismatch (%s); nothing installed", path);' in sfb)
    ck("§13 the claim's commit carries the order (orb_claim.c)",
       "nvs_set_blob(h, ORB_STUDIO_ORDER_KEY, ord, on)" in code_only(files["main/net/orb_claim.c"]))
    ck("§13 the check-in reads the seed with the doors' ceilings",
       "orb_studio_core_checkin(s_resp, s_resp_n, s_resp_over, ORB_APP_UPLOAD_MAX,\n                                               ORB_THEME_UPLOAD_MAX, &s_cupd);" in glue)
    for w in ("ORB_STUDIO_W_SEED_GETTING", "ORB_STUDIO_W_SEED_GAVE_UP"):
        ck("words: %s lives in the words file" % w, "#define %s " % w in files["main/net/orb_claim_words.h"])
    # §8.4: the held row is not the owner's
    shc = fns.get("seed_has_clock", "")
    ck("A8.3 the seed's clock test skips a held clock",
       "return orb_app_card_has(ST_SEED_SLUG) && !orb_app_card_held(ST_SEED_SLUG);" in shc)
    ck("A8.3 SEED's has-clock asks the same test", 'if (seed_has_clock()) return "SEED-NAK has-clock";' in ss)
    ck("A8.7 the worn wait names a held app", "const bool held = app && app->sig_state == ORB_APP_SIG_HELD;" in ww and
       "orb_studio_core_worn(show, route, held, late, &why)" in ww)
    ck("§8.4 holds flag held rows", "s_apps[n].held = a->sig_state == ORB_APP_SIG_HELD;" in fns.get("gather_apps", ""))
    ini2 = fns.get("orb_studio_init", "")
    ck("§8.4 a held clock on a linked orb orders the signed one, once per firmware",
       re.search(r"if \(!s_order_due && orb_app_card_held\(ST_SEED_SLUG\) && orb_studio_linked\(\) &&\s*\(nvs_get_str\(h, ST_KEY_HELDSEED, seen, &sz2\) != ESP_OK \|\| strcmp\(seen, fw\) != 0\)\)", ini2) is not None and
       "nvs_set_str(h, ST_KEY_HELDSEED, fw) == ESP_OK" in ini2)
    badge2 = code_only(files["main/app/orb_link_badge.c"])
    hb = fn_body(badge2, "void orb_link_badge_held(void)")
    ck("§8.4 the held card names the first held app through the sanitizer, +N more",
       "orb_app_card_held(a->slug)" in hb and "orb_studio_core_glass_name(" in hb and "ORB_APP_W_HELD_MORE, title, n - 1, title" in hb)
    ck("§8.4 the held card comes once a boot, after the dial is up",
       re.search(r"if \(!s_held_said && esp_timer_get_time\(\) >= HELD_AFTER_US\) \{[^}]*s_held_said = true;\s*orb_link_badge_held\(\);", badge2) is not None)
    ck("§8.4 a refused switch to a held app raises the card",
       "if (app->sig_state == ORB_APP_SIG_HELD) orb_link_badge_held();" in router)
    for w in ("ORB_APP_W_HELD", "ORB_APP_W_HELD_MORE"):
        ck("words: %s lives in the words file" % w, "#define %s " % w in files["main/net/orb_claim_words.h"])
    m = re.search(r'#define ORB_APP_W_HELD_MORE "([^"]*)"', files["main/net/orb_claim_words.h"])
    ck("§8.4 the longer card fits the note with two 16-byte titles", m and len(m.group(1)) - 6 + 1 + 32 <= 160)
    return fails


def read(*p):
    with open(os.path.join(ROOT, *p)) as f:
        return f.read()


def code_only(src):
    src = re.sub(r"/\*[\s\S]*?\*/", "", src)
    return re.sub(r"//[^\n]*", "", src)


def fn_body(src, sig):
    m = re.search(re.escape(sig) + r"[^{;]*\{([\s\S]*?)\n\}", src)
    return m.group(1) if m else ""


def functions(src):
    """{name: body} of every function defined at file scope (braces matched, so a one-line
    function is its own body)."""
    out = {}
    for m in re.finditer(r"\n(?:static )?(?:const )?[A-Za-z_][\w ]*?\**\s*\b(\w+)\(([^;{()]*(?:\([^()]*\)[^;{()]*)*)\)\s*\{", src):
        i, depth = m.end(), 1
        while i < len(src) and depth:
            depth += {"{": 1, "}": -1}.get(src[i], 0)
            i += 1
        out.setdefault(m.group(1), src[m.end():i - 1])   # the first: the #else stubs come last
    return out


# The one LAN handler om-fw-design §2 OM-R2 lets reach Studio Mode: the settings page's own Check
# for updates now button, which may read the link, read the session and ask. Nothing else may.
ASK_ONLY_NAMES = ("h_studio_check",)
SWITCH_ONLY_NAMES = ("h_studio_post",)
SWITCH_ONLY = {"orb_studio_set_checkin",
               "orb_studio_reach_changed"}   # owner 2026-12-02: a reach flip asks one check-in


def lint_checks(files):
    fails = []

    def ck(name, ok):
        RAN[0] += 1
        if not ok:
            fails.append(name)

    glue = code_only(files["main/net/orb_studio.c"])
    core = code_only(files["main/net/orb_studio_core.c"])
    net = code_only(files["main/net/orb_net.c"])
    claim = code_only(files["main/net/orb_claim.c"])
    menu = code_only(files["main/menu/menu_view.c"])
    cmake = files["main/CMakeLists.txt"]
    theme_h = files["main/art/orb_theme.h"]

    # F6: the token never in a log, a print, a LAN answer or a body.
    logs = re.findall(r"\b(?:ESP_LOG[EWIDV]|printf|puts|fprintf|snprintf)\s*\(([^;]*)\);", glue)
    tok_logs = [a for a in logs if re.search(r"token|s_auth", a)]
    ck("F6 the lint found the glue's log and print calls", len(logs) > 30)
    ck("F6 only the Authorization value is ever printed with the token, into its own buffer",
       tok_logs == ['s_auth, sizeof s_auth, "Bearer %s", s_link.token'])
    ck("F6 the Authorization value goes only to the header and is wiped",
       re.search(r"orb_https_set_header\(h, \"Authorization\", s_auth\);\s*wipe\(s_auth, sizeof s_auth\);", glue) is not None and
       glue.count("s_auth") == 6)
    ck("F6 the token is named nowhere else in the glue", glue.count("token") == 1)
    ck("F6 the core has no token at all", "token" not in core)
    handlers = re.findall(r"static esp_err_t (h_[a-z0-9_]+)\(httpd_req_t \*req\)\n\{([\s\S]*?)\n\}", net)
    ck("F6 the lint found the LAN handlers", len(handlers) > 20)
    # om-fw-design §2 OM-R2 gives the settings page's Check for updates now to the orb's own page,
    # and F4 is that button: the one LAN handler the design lets reach Studio Mode, to read the
    # link, read the session, and start it with `ask` - nothing else. The guard is absolute for
    # every other handler, and holds the exception to its word rather than naming it and looking
    # away: the set of Studio entry points it may touch is closed, and the one call that could
    # bring something back is required to be the asking form.
    ASK_ONLY = {"orb_studio_linked", "orb_studio_on", "orb_studio_start"}
    asked = [n for n, b in handlers if re.search(r"\borb_studio_start\s*\(\s*true\s*\)", b)]
    for name, b in handlers:
        reached = set(re.findall(
            r"\b(orb_studio_[a-z0-9_]+|orb_claim_link_get|orb_https_status)\b", b))
        if name in ASK_ONLY_NAMES:
            ck("F6 %s reaches Studio Mode only to read the link, read the session and ask" % name,
               reached == ASK_ONLY and not re.search(r"\bsd|install|stage|flash", b))
        elif name in SWITCH_ONLY_NAMES:
            # v1.9.16 (owner 2026-12-01): the daily check-in switch left the dial's STUDIO MODE
            # page for the phone page. Its door sets that one setting and starts nothing.
            ck("F6 %s reaches Studio Mode only to set the check-in switch and tell a reach flip" % name,
               reached == SWITCH_ONLY and not re.search(r"\bsd|install|stage|flash", b))
        else:
            ck("F6 no LAN handler reaches Studio Mode or the link: %s" % name, not reached)
    ck("F6 the one handler allowed to ask is the settings page's button",
       asked == ["h_studio_check"] and [n for n, _ in handlers if n in ASK_ONLY_NAMES] == asked)
    ck("F6 the link is read only through the claim module", "orb_claim_link_get" not in net and '"link"' not in glue)

    # F5: no record, no call.
    ck("F5 one place makes a client with the key, for the link's own origin (BF5: and one with none, for SEED's)",
       glue.count("orb_https_new(") == 2 and "orb_https_new(s_link.origin," in fn_body(glue, "static orb_https_t *client_new(bool keep)") and
       "orb_https_t *h = orb_https_new(origin, ua, true, ST_TIMEOUT_MS);" in fn_body(glue, "static orb_https_t *client_anon(const char *origin)"))
    ca_ = fn_body(glue, "static orb_https_t *client_anon(const char *origin)")
    hdrs = re.findall(r"orb_https_set_header\(h, ([^,]+), ([^)]+)\)", ca_)
    ck("A5.1 the key-less seed request carries x-orb-firmware with the stamp, and that header alone",
       hdrs == [("ORB_STUDIO_SEED_FW_HEADER", "fw")] and "const char *fw = esp_app_get_description()->version;" in ca_ and
       '#define ORB_STUDIO_SEED_FW_HEADER "x-orb-firmware"' in files["main/net/orb_studio_core.h"])
    ck("A5.1 the key-less seed request never carries a key",
       not re.search(r"Authorization|s_auth|s_link|Bearer", ca_) and "client_new(" not in fn_body(glue, "static void run_order(void)"))
    ck("A5.1 a client that could not name its firmware is not used", "orb_https_free(h);\n        return NULL;" in ca_)
    fns = functions(glue)
    so = fn_body(glue, "static void session_open(void)")
    ci = fn_body(glue, "static void checkin(void)")
    ck("D54 the gather keeps each card app and the holds carry the accept",
       'snprintf(s_theme_app_slug[n], sizeof s_theme_app_slug[n], "%s", e[i].app);' in fns.get("gather_themes", "") and
       "s_themes[n].app = s_theme_app_slug[n];" in fns.get("gather_themes", "") and
       "h->theme_app = s_theme_app;" in fns.get("holds_of", ""))
    ck("D54 both answers copy their own flag into the toggle, on A_WORK only, so a later answer can turn it off",
       "if (a == ORB_STUDIO_A_WORK) s_theme_app = s_upd.accepts_theme_app;" in so and
       "if (ca == ORB_STUDIO_A_WORK) s_theme_app = s_cupd.accepts_theme_app;" in ci)
    ck("D54 the accept lives in RAM only: no store of any kind names it",
       not re.search(r"nvs_[a-z_]+\([^;]*s_theme_app", glue, re.S))
    callers = [n for n, b in fns.items() if "client_new(" in b]
    ck("F5 the client is made in exactly the session's open, the check-in, the handover, the "
       "holds-changed dial (v1.9.16 bench round 2) and the factory reset's tell (v1.9.16c F14)",
       sorted(callers) == ["checkin", "handover", "holds_push_dial", "reset_post", "session_open"])
    ho = fns.get("handover", "")
    ck("B12 the handover runs only with a link in hand, once per handed-over link",
       re.search(r"if \(s_fresh_handover \|\| !s_link\.id\[0\] \|\| !s_link\.origin\[0\]\) return false;", ho) is not None and
       ho.find("return false;") < ho.find("client_new(false)"))
    ck("B12 the handover is one POST to its door on a client of its own, freed at once",
       re.search(r"orb_https_t \*hc = client_new\(false\);\s*if \(!hc\) return false;\s*const call_t c = call\(hc, ORB_HTTPS_POST, P_HANDOVER, NULL, 0, NULL, NULL\);\s*orb_https_free\(hc\);", ho) is not None and
       '#define P_HANDOVER "/api/orb/v1/handover"' in files["main/net/orb_studio.c"])
    ck("B12 the answer is the claim's reader's, the origin the one called, the record stored on the radio task before anything goes on",
       "orb_claim_core_handover(" in ho and "const bool stored = radio_turn_wait() && s_relink_rc == ESP_OK;" in ho and
       re.search(r"if \(!stored\) \{[^}]*return false;\s*\}", ho) is not None and "snprintf(nl.origin, sizeof nl.origin, \"%s\", s_link.origin);" in ho and
       ho.find("s_pend_relink = true;") < ho.find("radio_turn_wait()") < ho.find("s_fresh_handover = true;") and
       ho.find("radio_turn_wait()") < ho.find("orb_claim_reset_content()") and ho.find("radio_turn_wait()") < ho.find("s_forget_after = true;"))
    ck("B12 the radio task stores the new link with the claim module's one writer, then gives the waiter",
       re.search(r"if \(s_pend_relink\) \{[^}]*s_relink_rc = orb_claim_relink_on_radio\(&s_new_link, s_new_owed\);\s*wipe\(&s_new_link, sizeof s_new_link\);\s*if \(s_nvs_sem\) xSemaphoreGive\(s_nvs_sem\);", fn_body(glue, "void orb_studio_nvs_on_radio(void)")) is not None)
    kr = fns.get("key_refused", "")
    ck("B12 a refused key is the handover, else O3's unlink", re.search(r"if \(handover\(\)\) \{[\s\S]*?return true;\s*\}\s*unlink_now\(\);\s*return false;", kr) is not None)
    ck("B12 the new token's first answer ends the handover; forgetWifi only after it",
       so.find("s_fresh_handover = false;") < so.find("if (s_forget_after) { forget_now(); return; }") and
       "s_fresh_handover = false;" in ci and ci.find("s_fresh_handover = false;") < ci.find("forget_now();"))
    fg = fns.get("forget_now", "")
    ck("B12 forgetWifi waits for the reset, forgets on the radio task, then restarts",
       fg.find("job_wait();") < fg.find("s_pend_forget = true;") < fg.find("radio_turn_wait()") < fg.find("orb_jobs_reboot_soon(") and
       re.search(r"if \(s_pend_forget\) \{\s*s_pend_forget = false;\s*orb_claim_owed_done\(ORB_OWNER_OWED_WIFI\);\s*orb_net_forget_network_on_radio\(\);", fn_body(glue, "void orb_studio_nvs_on_radio(void)")) is not None)
    ck("BF12 the handover owes resetContent and forgetWifi through the owner record",
       "s_new_owed = (uint8_t)((reset ? ORB_OWNER_OWED_CONTENT : 0) | (forget ? ORB_OWNER_OWED_WIFI : 0));" in glue and
       glue.find("s_new_owed = ") < glue.find("s_pend_relink = true;"))
    ck("BF12 a forgetWifi the last boot owed is picked up at init",
       re.search(r"if \(orb_claim_owed\(\) & ORB_OWNER_OWED_WIFI\) \{\s*s_forget_after = true;", fn_body(glue, "void orb_studio_init(const orb_studio_hooks_t *hooks, bool setup_boot)")) is not None)
    so = fn_body(glue, "static void session_open(void)")
    ci = fn_body(glue, "static void checkin(void)")
    ck("F5 the session opens only with a link in hand",
       re.search(r"if \(!orb_claim_link_get\(&s_link\)\) \{[^}]*return; \}", so) is not None and
       so.find("orb_claim_link_get") < so.find("client_new("))
    ck("F5 the check-in goes only with a link in hand",
       re.search(r"!orb_claim_link_get\(&s_link\)\) \{[^}]*return;", ci) is not None and
       ci.find("orb_claim_link_get") < ci.find("client_new("))
    st = fn_body(glue, "bool orb_studio_start(bool ask)")
    ck("F5 Studio Mode turns on only when linked", "!orb_studio_linked()" in st and st.find("orb_studio_linked") < st.find("orb_studio_sm_start"))
    ck("F5 every network call goes through call() on the session or check-in client",
       glue.count("orb_https_request(") == 1 and "orb_https_get(" not in glue and
       all(x in ("s_cli", "h", "hc") for x in re.findall(r"\bcall\((\w+),", glue)) and
       re.findall(r"\bcall\((\w+),", glue).count("hc") == 1)
    ck("F5 the session's calls run only with a client the open made",
       re.search(r"if \(st == ORB_STUDIO_OPENING\) session_open\(\);\s*else session_poll\(\);", glue) is not None)

    # The session's client: one, kept open, the token set once.
    ck("session: one kept-open client", "s_cli = client_new(true)" in so and "client_new(false)" in ci)
    ck("session: the client is freed and the link copy wiped at the end",
       re.search(r"static void session_close\(void\)\n\{[\s\S]*?orb_https_free\(s_cli\);[\s\S]*?wipe\(&s_link, sizeof s_link\);", glue) is not None)
    ck("session: the task's TLS lives in PSRAM", "orb_tls_mem_psram_for_me();" in fn_body(glue, "static void studio_task(void *arg)"))
    ck("session: the task's stack is PSRAM", re.search(r"heap_caps_malloc\(ST_STACK, MALLOC_CAP_SPIRAM", glue) is not None)

    # bench v1.9.11: every end of a session writes exactly one off line, on this task, whatever ended
    # it. The idle time-out and a refusal end it inside session_step (the state flips OFF in the studio
    # task); the menu's orb_studio_stop ends it from the menu's own task, so the studio task only ever
    # sees a session it had open now closed. Logging on that transition — remembering the session with
    # `open` and reporting when the step did NOT run its end — is what gives the menu's leave its line.
    stk = fns.get("studio_task", "")
    ck("menu: the studio task logs one 'studio mode: off (<why>)' for every end it sees, menu included",
       stk.count('ESP_LOGI(TAG, "studio mode: off (%d)", why);') == 1 and          # never two lines for one end
       re.search(r"const int why = s_sm\.why;", stk) is not None and               # the reason, same %d format as the time-out
       re.search(r"if \(session_on\(\)\) \{\s*open = true;\s*(?:/\*.*?\*/\s*)?(?:orb_reach_hold\(ORB_REACH_BY_STUDIO\);\s*(?:/\*.*?\*/\s*)?)?session_step\(\);\s*if \(session_on\(\)\) continue;\s*(?:/\*.*?\*/\s*)?\}"
                  r"\s*if \(open\) \{\s*open = false;\s*session_close\(\);[\s\S]*?"
                  r"ESP_LOGI\(TAG, \"studio mode: off \(%d\)\", why\);", stk) is not None)
    ck("menu: the off line is not gated on session_step (a menu end never ran a step that closed it)",
       re.search(r"if \(session_on\(\)\) \{[^}]*session_step\(\);[^}]*ESP_LOGI\(TAG, \"studio mode: off", stk) is None)
    ck("menu: orb_studio_stop ends the session for ORB_STUDIO_END_MENU and wakes the studio task to log it",
       re.search(r"void orb_studio_stop\(void\)[\s\S]*?stop_for\(ORB_STUDIO_END_MENU\);\s*if \(s_task\) xTaskNotifyGive\(s_task\);", glue) is not None)

    # F2: nothing filed before the hash matched; a refusal's body never reaches the card.
    sink = fn_body(glue, "static bool dl_sink(const char *buf, size_t len, void *ctx)")
    ck("F2 the sink writes only a 200, only after the length check",
       re.search(r"if \(!d->is200\) \{", sink) is not None and
       sink.find("orb_studio_dl_feed") < sink.find("orb_theme_upload_data") and
       0 <= sink.find("const int st = orb_https_status(d->h);") < sink.find("d->is200 = st == 200;") < sink.find("orb_theme_upload_data") and
       re.search(r"d->is200 = st == 206 &&\s*orb_studio_core_content_range\(orb_https_resp_headers\(d->h\), d->dl\.from, d->dl\.want\);", sink) is not None and
       sink.find("if (d->dl.from == 0) {") < sink.find("d->is200 = st == 200;"))
    dlb = fn_body(glue, "static int download(const char *path, uint32_t size, const char *sha_hex, bool theme, dl_ctx_t *d,")
    bad_returns = re.findall(r"[^\n]*return DL_(?:DAMAGED|BROKE|GONE|END)[^\n]*", dlb)
    ck("F2 every refused download deletes its scratch",
       len(bad_returns) >= 6 and all("dl_cancel(d)" in l or "!= ORB_STUDIO_V_ANSWER) return DL_END" in l or
                                     l.strip().startswith("return DL_BROKE") for l in bad_returns) and
       "if (v != ORB_STUDIO_V_ANSWER) dl_cancel(d);" in dlb and
       re.search(r"dl_cancel\(d\);\s*\*why = \"the download was damaged\";\s*return DL_BROKE;", dlb) is not None)
    ck("B2-2 an app or theme download the site answers 429/503 waits its bounded Retry-After and"
       " ends busy (asked again later), never refused, before the call is judged",
       re.search(r"if \(c\.ok && \(c\.status == 429 \|\| c\.status == 503\)\) \{[\s\S]*?dl_cancel\(d\);[\s\S]*?"
                 r"orb_studio_core_dl_busy_ms\(c\.ok, c\.status, c\.ra, tries, esp_random\(\)\);[\s\S]*?"
                 r"return DL_BUSY;[\s\S]*?if \(nap\(busy\)\) continue;", dlb) is not None
       and dlb.find("orb_studio_core_dl_busy_ms") < dlb.find("orb_studio_core_judge"))
    _raw = read("main", "net", "orb_studio.c")
    _so = fn_body(_raw, "static void session_open(void)")
    _sf = fn_body(_raw, "static void say_fw_offer(void)")
    ck("B2-3 the session's firmware line tells the truth: 'needs the cable' only for a cable offer",
       "needs the cable" not in _so and "say_fw_offer();" in _so
       and re.search(r'if \(s_upd\.fw_cable\) ESP_LOGI\(TAG, "firmware %s is out; it needs the cable \(/setup\)"', _sf) is not None
       and re.search(r'else ESP_LOGI\(TAG, "firmware %s is out; this orb can fetch it over Wi-Fi"', _sf) is not None)
    ck("B2-3 only the knob's NO declines: prompt and the firmware item log a refused ask and treat it as unanswered",
       "if (a == ORB_CONFIRM_BAD) ESP_LOGE(" in fn_body(_raw, "static void prompt(void)")
       and "if (a == ORB_CONFIRM_BAD) ESP_LOGE(" in fn_body(_raw, "static bool run_fw_work(")
       and "if (a == ORB_CONFIRM_BAD) ESP_LOGE(" in fn_body(_raw, "static bool run_app_work("))
    ck("B2-2 a busy app download is no answer: the work item is asked again, a theme at the next poll",
       re.search(r"if \(got == DL_BUSY\) \{[^}]*work_not_answered\(dv\);", _raw) is not None
       and "if (got == DL_CARD || got == DL_BUSY) {" in _raw)
    ck("F2 the verdict is the core's, over the running hash",
       re.search(r"\*why = orb_studio_dl_verdict\(&d->dl, digest, sha_hex\);\s*if \(\*why\) \{ dl_cancel\(d\); return DL_DAMAGED; \}\s*return DL_OK;", dlb) is not None
       and "mbedtls_sha256_update(&s_sha" in sink)
    td = fn_body(glue, "static bool take_delivery(const orb_studio_delivery_t *dv)")
    ck("F2 the store door files only after download() said OK",
       td.find("if (got != DL_OK) {") < td.find("orb_theme_upload_end(") and td.count("orb_theme_upload_end(") == 1 and
       "orb_theme_upload_end(&d.tup, dv->overwrite, &door, committed)" in td)
    ck("F2 then the store job, as a hub send", td.find("orb_theme_upload_end(") < td.find("orb_theme_post_bundle(committed)"))
    ck("F2 an unknown kind or a full card fails without a fetch",
       td.find("this orb can't take that kind of delivery") < td.find("download(") and
       td.find("not enough room on the card") < td.find("download("))
    dc = fn_body(glue, "static void dl_cancel(dl_ctx_t *d)")
    ck("F2 each try holds the bulk lane the LAN doors take, and gives it back on every road",
       dlb.find("orb_net_bulk_take(") < dlb.find("orb_theme_upload_begin(") < dlb.find("orb_net_copy_quiet(true)") and
       re.search(r"if \(be != ESP_OK\) \{\s*orb_net_bulk_give\(\);", dlb) is not None and
       "dl_release();" in dc and
       re.search(r"orb_theme_upload_end\(&d\.tup, dv->overwrite, &door, committed\);\s*dl_release\(\);", td) is not None and
       re.search(r"orb_app_upload_end\(&d\.aup, true, &door\);\s*dl_release\(\);", fn_body(glue, "static bool update_app(")) is not None and
       glue.count("orb_net_bulk_take(") == 2)
    ck("F2 a Retry-After wait holds neither the lane nor the arc",
       re.search(r"if \(v != ORB_STUDIO_V_ANSWER\) dl_cancel\(d\);[\s\S]{0,200}if \(nap\(wait\)\) continue;", dlb) is not None)
    ck("store door: the delivery ceiling passed is the store door's own",
       re.search(r"orb_studio_core_work\(s_resp, s_resp_n, s_resp_over, ORB_THEME_UPLOAD_MAX,\s*"
                 r"ORB_APP_UPLOAD_MAX, ORB_STUDIO_FW_IMG_MAX, &s_work\)", glue) is not None and
       "#define ORB_THEME_UPLOAD_MAX  (0x00800000u + 0x20000u)" in theme_h)

    # F4: 401 erases the record on the radio task and says so.
    ck("F4 every judge of a 401 asks for the handover, else unlinks (BF5: never for SEED's key-less doors)",
       glue.count("if (v == ORB_STUDIO_V_UNLINK) (void)key_refused(true);") == 1 and
       glue.count("if (v == ORB_STUDIO_V_UNLINK && !s_anon) (void)key_refused(!s_alone);") == 2 and
       re.search(r"if \(v == ORB_STUDIO_V_UNLINK\) \{\s*wipe\(s_resp, sizeof s_resp\);\s*if \(key_refused\(false\)\) \{", ci) is not None and
       glue.count("unlink_now()") == 1)
    un = fn_body(glue, "static void unlink_now(void)")
    ck("F4 the unlink is posted to the radio task", "s_pend_unlink = true;" in un and "s_hooks.post_nvs()" in un)
    nr = fn_body(glue, "void orb_studio_nvs_on_radio(void)")
    ck("F4 the radio task's turn erases the record", re.search(r"if \(s_pend_unlink\) \{\s*s_pend_unlink = false;\s*orb_claim_unlink_on_radio\(\);", nr) is not None)
    ck("F4 the radio task runs it", re.search(r"case NET_CMD_STUDIO_NVS:\s*orb_studio_nvs_on_radio\(\);", net) is not None)
    ul = fn_body(claim, "void orb_claim_unlink_on_radio(void)")
    ck("F4 the eraser removes the link key and commits", "nvs_erase_key(h, CLAIM_NVS_KEY)" in ul and "nvs_commit(h)" in ul and
       "s_cur_ok = false;" in ul)
    ck("F4 the row says not linked to the host", 'snprintf(out, outsz, "not linked to %s", s_unlinked);' in glue)

    # F7: the update run stops at its first failure, installs through the installer.
    ru = fn_body(glue, "static bool run_update(void)")
    ck("F7 the run stops at its first failed step", "if (!update_app(&s_upd.a[i], i + 1, n)) break;" in ru)
    ck("F7 the session goes on after the run (the idle timer resumes, nothing stops it)",
       "orb_studio_sm_resume(&s_sm, now_us());" in ru and "stop_for(" not in ru)
    ua = fn_body(glue, "static bool update_app(const orb_studio_app_upd_t *a, int x, int n)")
    ck("F7 an app comes through the same download and hash check",
       "download(path, a->size, a->sha256, false, &d, &why)" in ua and
       ua.find("if (got == DL_OK) {") < ua.find("orb_app_upload_end("))
    ck("F7 and installs through the installer (K1-3's signature check unchanged)",
       "orb_app_install_post(a->slug, true, NULL, 0)" in ua and "orb_app_install_image" not in glue and
       ua.find("orb_app_upload_end(") < ua.find("orb_app_install_post("))
    ck("F7 each result is reported with its sentence",
       ".app_ok = ok" in ua and ".app_sentence = why" in ua)
    ck("F7 a failure is the run's last report: step null and the holds",
       "const bool last = !ok || x == n;" in ua and ".step_x = last ? 0 : x + 1, .step_n = last ? 0 : n," in ua and
       ".holds = last && h.n_themes >= 0 ? &h : NULL" in ua)
    ck("F7 the first step is reported before the first fetch",
       re.search(r"\.has_step = true, \.step_x = 1, \.step_n = n \};\s*if \(report\(&first\) == ORB_STUDIO_V_ANSWER\)", ru) is not None)
    ck("F7 the carousel holds still during the run", ua.count("input_router_page_activity(NULL, false);") >= 2)
    pr = fn_body(glue, "static void prompt(void)")
    ck("prompt: the knob's card asks; Not now reports declined; a timeout asks again later",
       re.search(r"orb_confirm_ask\(orb_studio_core_word\(s_upd\.n \? \"orb\.link\.updates-title\"\s*:\s*\"orb\.link\.firmware-title\"\),", pr) is not None and
       re.search(r"else if \(a == ORB_CONFIRM_NO\) \{[\s\S]*?\.has_declined = true", pr) is not None and
       re.search(r"if \(a == ORB_CONFIRM_YES\) \{[^}]*run_update\(\)", pr) is not None)

    # The PSRAM stack never writes flash: NVS only from the menu, init and the radio task.
    for f in ("static void checkin(void)", "static void session_open(void)", "static void session_poll(void)",
              "static bool take_delivery(const orb_studio_delivery_t *dv)", "static bool run_update(void)",
              "static bool update_app(const orb_studio_app_upd_t *a, int x, int n)", "static void studio_task(void *arg)",
              "static int report(const orb_studio_report_t *r)"):
        ck("flash: %s touches no NVS" % f.split("(")[0].split()[-1], "nvs_" not in fn_body(glue, f) and fn_body(glue, f) != "")
    puts = [n for n, b in fns.items() if "nvs_put_u8(" in b]
    ck("flash: the settings are written only by the menu's setters and the radio task",
       sorted(puts) == ["orb_studio_nvs_on_radio", "orb_studio_set_checkin"])   # R1: no usage-data setting

    # v1.9.16 (owner 2026-12-01): the dial's STUDIO MODE page is gone (the carousel opens and
    # leaves Studio Mode); its two switches are the phone page's, through /api/v1/studio. Usage
    # data still has no switch anywhere (R1): the door's keys are the check-in and the reach.
    sreply = fn_body(net, "static esp_err_t studio_reply(httpd_req_t *req)")
    spost = fn_body(net, "static esp_err_t h_studio_post(httpd_req_t *req)")
    ck("R1 page: the studio door has no usage-data key (linked, checkin, reach_on, reach)",
       "telemetry" not in sreply + spost and
       re.findall(r'\\"([a-z_]+)\\":', sreply) == ["linked", "checkin", "reach_on", "reach"])
    ck("menu: no STUDIO MODE page on the dial, and no session started from it",
       "act_studio" not in menu and "orb_studio_start(" not in menu and "orb_studio_stop(" not in menu)

    # The claim's one session.
    ck("claim: CLAIM-OK opens one session, after the commit",
       re.search(r"s_store_rc == ESP_OK[\s\S]{0,400}CLAIM-OK[\s\S]{0,300}s_cur_ok = true;[\s\S]{0,120}s_hooks\.linked\(\)", claim) is not None)
    ck("claim: a setup boot owes it to the dial's boot",
       re.search(r"if \(s_setup_boot\) orb_studio_owe_session\(\);\s*else \(void\)orb_studio_start\(false\);", net) is not None)
    ini = fn_body(glue, "void orb_studio_init(const orb_studio_hooks_t *hooks, bool setup_boot)")
    ck("claim: an owed session is honoured only after a software restart, once",
       "s_rtc_owed == ST_OWED_MAGIC && esp_reset_reason() == ESP_RST_SW" in ini and "s_rtc_owed = 0;" in ini)
    ck("setup boot: nothing calls the site but the claim", re.search(r"if \(setup_boot\) return;", ini) is not None and
       ini.find("if (setup_boot) return;") < ini.find("task_up()"))

    # B8: the seed (docs/specs/o3-extras-firmware.md §1).
    rs = fns.get("run_seed", "")
    ck("S2 the seed asks the card what it holds of every seeded app, and the core's plan decides, before any fetch",
       re.search(r"have\[i\] = seed_have\(&sd->apps\[i\]\);", rs) is not None and
       "orb_app_card_has(a->slug)" in fns.get("seed_have", "") and "orb_app_card_held(a->slug)" in fns.get("seed_have", "") and
       "orb_studio_core_seed_steps(sd, have, s_seed_mark, steps, kept)" in rs and
       "orb_studio_core_seed_note(sd, kept, note_buf, sizeof note_buf)" in rs and
       0 < rs.find("seed_have(") < rs.find("orb_studio_core_seed_steps(") < rs.find("seed_app(") and
       rs.find("orb_studio_core_seed_steps(") < rs.find("seed_theme("))
    ck("S2 the seed is the clock, by name", '#define ST_SEED_SLUG "clock"' in files["main/net/orb_studio.c"])
    ck("S2 a full card or no card fails before any fetch",
       0 < rs.find('"there is no card in the orb"') < rs.find("seed_app(") and
       0 < rs.find('"not enough room on the card"') < rs.find("seed_app(") and
       rs.find('"not enough room on the card"') < rs.find("seed_theme("))
    ck("S2 an app before its themes, in the core's order, and a step's bit only after it succeeded",
       0 < rs.find("seed_app(") < rs.find("seed_mark(s_seed_mark | ORB_STUDIO_SEED_MK_APP") < rs.find("seed_theme(") and
       re.search(r"if \(!why\) \{\s*seed_mark\(s_seed_mark \| ORB_STUDIO_SEED_MK_APP", rs) is not None and
       re.search(r"if \(!why\) \{\s*seed_mark\(s_seed_mark \| ORB_STUDIO_SEED_MK_THEME", rs) is not None and
       re.search(r"if \(!why\) \{\s*seed_mark\(0\);", rs) is not None)
    ck("S2 one report, after the work", rs.find("seed_theme(") < rs.find(".has_seed = true") and rs.count("report(&r)") == 1)
    ck("S9 a seed the session lost is not reported", re.search(r"if \(end\) return SEED_R_END;[^\n]*\n\s*if \(!why\) \{\s*seed_mark\(0\);", rs) is not None)
    sa = fns.get("seed_app", "")
    ck("S3/S4 the app is filed only after the hash, held to the slug its entry names, then installed through the installer (K1-3)",
       0 < sa.find("seed_fetch(path") < sa.find("if (got != DL_OK)") < sa.find("staged_caps(d.aup, a->slug,") <
       sa.find("orb_app_upload_end(&d.aup, true, &door)") < sa.find("orb_app_install_post(a->slug, true, NULL, 0)") and
       "dl_release();" in sa and
       re.search(r"if \(hc != ST_HDR_OK\) \{\s*dl_cancel\(&d\);\s*return staged_word\(hc\);\s*\}", sa) is not None)
    st2 = fns.get("seed_theme", "")
    ck("S3 the theme is filed only after the hash, then worn by the store job - and only on the wear path",
       0 < st2.find("seed_fetch(path") < st2.find("if (got != DL_OK)") <
       st2.find("orb_theme_upload_end(&d.tup, false, &door, committed)") < st2.find("if (!wear) return NULL;") <
       st2.find("orb_theme_post_bundle(committed)") and "dl_release();" in st2 and
       st2.count("orb_theme_post_bundle(") == 2 and st2.count("if (!wear) return NULL;") == 1)
    ck("S3 a theme whose file names another app is filed and never worn",
       re.search(r"if \(strncmp\(committed, a->slug, sl\) != 0 \|\| committed\[sl\] != '-'\)\s*"
                 r"return orb_studio_core_word\(\"orb\.link\.seed-theme-other-app\"\);", st2) is not None and
       0 < st2.find("orb_theme_upload_end(") < st2.find("orb_studio_core_word(\"orb.link.seed-theme-other-app\")") <
       st2.find("orb_theme_post_bundle(committed)"))
    sf = fns.get("seed_fetch", "")
    sfl = sf.split("\n")
    bad = [i for i, l in enumerate(sfl) if re.search(r"return DL_(?:DAMAGED|GONE|END)", l)]
    ck("S5 every refused seed fetch deletes its scratch (on its line or the block's first lines)",
       len(bad) >= 8 and all(any("seed_drop(d)" in sfl[k] or "dl_cancel(d)" in sfl[k] for k in range(max(0, i - 3), i + 1)) for i in bad) and
       re.search(r"if \(v != ORB_STUDIO_V_ANSWER\) \{\s*seed_drop\(d\);", sf) is not None)
    ck("S5 the seed's verdict is the core's over the running hash, before DL_OK",
       re.search(r"\*why = orb_studio_dl_verdict\(&d->dl, digest, sha_hex\);\s*if \(\*why\) \{\s*ESP_LOGW\(TAG, \"seed: hash mismatch \(%s\); nothing installed\", path\);[^\n]*\n\s*dl_cancel\(d\);\s*return DL_DAMAGED;\s*\}\s*return DL_OK;", sf) is not None)
    ck("S6 Range only on a resume, from the byte count, and taken off after the call",
       re.search(r"const bool resuming = d->dl\.from > 0;[\s\S]*?if \(resuming\) \{\s*snprintf\(range, sizeof range, \"bytes=%u-\", \(unsigned\)d->dl\.from\);\s*\(void\)orb_https_set_header\(s_cli, \"Range\", range\);\s*\}\s*const call_t c = call\(s_cli, ORB_HTTPS_GET, path, NULL, 0, dl_sink, d\);\s*if \(resuming\) \(void\)orb_https_del_header\(s_cli, \"Range\"\);", sf) is not None)
    ck("S6 a break resumes with the core's wait, and gives up when it says so",
       re.search(r"if \(d->dl\.got < d->dl\.want\) \{[^}]*orb_studio_core_resume_ms\(\+\+resumes\);\s*if \(!ms\) \{ seed_drop\(d\);", sf) is not None and
       "orb_studio_dl_resume(&d->dl);" in sf)
    ck("S8 a 200 to a resume starts the file again", re.search(r"if \(resuming && c\.status == 200\) \{\s*seed_drop\(d\);[\s\S]{0,300}fresh = true;", sf) is not None)
    ck("S5 a resume takes only a 206 with its range", "c.status != (resuming ? 206 : 200) || d->range_bad" in sf)
    ck("S1 the seed's theme ceiling is the store door's", "ORB_THEME_UPLOAD_MAX, &s_upd);" in glue)
    ck("S2 the seed runs before the prompt", so.find("run_seed(&s_upd.seed)") < so.find("prompt();"))
    # BF17 (§17): the download ring is the core's decision, made on a step that reached the card.
    sink = re.sub(r"/\*[\s\S]*?\*/|//[^\n]*", "", fns.get("dl_sink", "x"))
    ck("G17 a body step that the card took moves the ring through the core",
       re.search(r"if \(e != ESP_OK\)[\s\S]{0,120}const int perm = orb_studio_core_arc\(&d->dl\);\s*"
                 r"if \(perm >= 0\) orb_edge_arc_set\(perm\);", sink) is not None)
    ck("G17 the ring is not moved by this loop's own arithmetic anywhere in the download path",
       "orb_edge_arc_set" not in glue.replace("if (perm >= 0) orb_edge_arc_set(perm);", ""))
    ck("G17 and the seam knows it: the edge's header is included for it",
       re.search(r'#include "orb_edge_arc\.h"[^\n]*\n', files["main/net/orb_studio.c"]) is not None)
    # BF20 (§20): the session open and the seed report both carry the themes.
    ck("G20 the session open asks for the themes it holds",
       re.search(r"holds_of\(&h, true\);[\s\S]{0,120}orb_studio_core_session_body\(s_body", so) is not None)
    ck("G20 the seed's report carries the holdings, not the seed alone",
       re.search(r"holds_of\(&hd, true\);\s*const orb_studio_report_t r = \{ \.has_seed = true,[\s\S]{0,220}\.holds = &hd \};\s*\(void\)report\(&r\);",
                 fns.get("run_seed", "x")) is not None)
    ck("G20 and the theme inventory is only gathered when someone asked for it",
       re.search(r"if \(themes\) \{[\s\S]{0,80}gather_themes\(\);", glue) is not None)
    # BF35 (v1.9.2 §4): one reader, and any marked change re-reports within its next dial.
    ck("BF35 the gatherer publishes its counts to the INFO line, unlistable included",
       re.search(r"orb_info_holds_counted\(h->n_themes, \(uint32_t\)h->n_apps\);", glue) is not None)
    ck("BF35 an ungathered theme list is published as unlistable, never as zero",
       re.search(r"\} else \{\s*h->n_themes = -1;", glue) is not None)
    ck("BF35 the debt is one RAM bool: no key for it, no setter, nothing on the radio task",
       re.search(r"static volatile bool\s+s_holds_dirty;", glue) is not None and
       "s_holds_dirty" not in fns.get("orb_studio_nvs_on_radio", "x") and
       "ST_KEY_DIRTY" not in glue and "holds_dirty" not in files["main/net/orb_studio.h"])
    ck("BF35 every in-session report is a fold, paid only by a carried answer",
       re.search(r"const int v = session_call\(ORB_HTTPS_POST, P_REPORT, s_body, n, NULL, NULL, &c\);\s*"
                 r"orb_studio_core_holds_fold\(&s_holds_dirty, r->holds != NULL, v == ORB_STUDIO_V_ANSWER\);",
                 fns.get("report", "x")) is not None)
    ck("BF35 the check-in gathers the themes it now carries",
       re.search(r"orb_studio_holds_t hd;\s*holds_of\(&hd, true\);", ci) is not None)
    ck("BF35 the marked debt rides the answered check-in: one holds-only report, same dial, same door",
       re.search(r"if \(orb_studio_core_holds_owed\(&s_holds_dirty\) && hd\.n_themes >= 0\) \{[\s\S]*?"
                 r"const orb_studio_report_t rr = \{ \.holds = &hd \};[\s\S]*?"
                 r"call\(h, ORB_HTTPS_POST, P_REPORT, s_body, rn[\s\S]*?"
                 r"orb_studio_core_holds_fold\(&s_holds_dirty, true, paid\);", ci) is not None)
    ck("BF35 the mutation points all mark: delivery store, app update, the seed's app step and its theme step (v1916 §72: run_seed still marks twice - one app installed, one theme filed or worn), handover reset (v192 §5: and the journal's overflow degrade; OM F3: and the work app)",
       all("orb_studio_core_holds_mark(&s_holds_dirty)" in fns.get(f, "x")
           for f in ("take_delivery", "update_app", "run_seed", "handover")) and
       fns.get("run_seed", "x").count("orb_studio_core_holds_mark(&s_holds_dirty)") == 2 and
       "orb_studio_core_holds_mark(&s_holds_dirty);" in fns.get("orb_studio_holds_changed", "x") and
       glue.count("orb_studio_core_holds_mark(&s_holds_dirty);") == 10)   # v1.9.16d W7: + the boot's RTC carry
    # v1.9.16 bench round 2 (11 + 16): every top-level key in read_answer owns its own seen bit.
    # `holder` reused `wait`'s 32 and every answer carrying both was refused whole.
    core_c = code_only(files["main/net/orb_studio_core.c"])
    ra = fn_body(core_c, "static int read_answer(")
    bits = [int(b) for b in re.findall(r"once\(&seen, (\d+)\)", ra)]
    bits += [int(b) for b in re.findall(r"seen \|= (\d+);", ra)]
    ck("bench2 read_answer's once() and |= bits are distinct powers of two (%s)" % sorted(bits),
       len(bits) >= 9 and len(set(bits)) == len(bits) and all(b and not b & (b - 1) for b in bits))
    # owner 2026-12-02: a reach flip is told by one check-in now, the daily one left where it was
    rcd = fns.get("reach_checkin_due", "x")
    ck("bench2 reach: the flip's check-in is the ordinary one, held, and puts the day's time back",
       re.search(r"const int64_t daily = s_checkin_at;[\s\S]*?orb_reach_hold\(ORB_REACH_BY_STUDIO\);\s*checkin\(\);"
                 r"[\s\S]*?s_checkin_at = daily;", rcd) is not None and
       "if (!due || !s_checkin_at || !orb_studio_linked()) return;" in rcd and
       "reach_checkin_due();" in fns.get("studio_task", "x"))
    # v1.9.16c F3 (contract 1): a 429 on a check-in is waited out and asked again, never dropped
    ci3 = fns.get("checkin", "x")
    ck("F3 a check-in's 429/503 waits on the busy ladder and sets the gate every check-in waits behind",
       re.search(r"if \(c\.ok && \(c\.status == 429 \|\| c\.status == 503\)\) \{[\s\S]*?"
                 r"wait = orb_studio_core_checkin_busy_ms\(c\.ra, &s_ci_busy\);\s*"
                 r"s_ci_gate = now_us\(\) \+ \(int64_t\)wait \* 1000;", ci3) is not None and
       re.search(r"s_ci_retry_at = s_checkin_at;\s*s_ci_out = CI_LATER;", ci3) is not None)
    ck("F3 only an answer ends the busy run, and pays a reach push only if no flip came after the body",
       re.search(r"if \(v == ORB_STUDIO_V_ANSWER\) \{[\s\S]*?s_ci_busy = 0;\s*s_ci_gate = 0;[\s\S]*?"
                 r"if \(s_reach_push && s_reach_gen == gen\) s_reach_push = false;", ci3) is not None and
       ci3.find("const uint32_t gen = s_reach_gen;") < ci3.find("orb_studio_core_checkin_body("))
    ck("F3 the flip's check-in that the site did not read stays owed, at the time the check-in named",
       re.search(r"checkin\(\);\s*const int r = s_ci_out;[\s\S]*?if \(r != CI_DONE && orb_studio_linked\(\)\) \{"
                 r"[\s\S]*?if \(!s_reach_push\) \{\s*s_reach_push = true;\s*s_reach_at = s_ci_retry_at;", rcd) is not None)
    ck("F3 neither the daily check-in nor a flip's passes the gate",
       "now_us() >= s_checkin_at && now_us() >= s_ci_gate" in fns.get("studio_task", "x") and
       "now_us() >= s_reach_at && now_us() >= s_ci_gate" in rcd and
       "s_checkin_at > s_ci_gate ? s_checkin_at : s_ci_gate" in fns.get("idle_wait_ms", "x") and
       "s_reach_at > s_ci_gate ? s_reach_at : s_ci_gate" in fns.get("idle_wait_ms", "x"))
    ck("F3 every flip moves the generation, so an older body never pays a newer push",
       "s_reach_gen++;" in fns.get("orb_studio_reach_changed", "x"))
    # v1.9.16c F2 (bench C2): a boot asks the site when it has not said wait
    ini = fns.get("orb_studio_init", "x")
    ck("F2 a linked orb with reach on and no stored wait arms one check-in at boot, after the reach module loaded the switch",
       re.search(r"orb_reach_init\(s_hooks\.leased, kick_task, s_wake_site, s_hooks\.post_nvs\);[\s\S]*?"
                 r"if \(orb_studio_linked\(\) && orb_reach_reachable\(\) && !s_wake_site\) \{\s*"
                 r"s_reach_at = now_us\(\) \+ ORB_STUDIO_REACH_SETTLE_US;\s*s_reach_push = true;\s*s_reach_boot = true;", ini) is not None)
    ck("F2 the push waits for a lease rather than failing into the day",
       rcd.lstrip().startswith("if (!s_hooks.leased || !s_hooks.leased()) return;"))
    ck("F2 the idle wait counts the push only with a lease (no spin without one)",
       "if (!on && rp && s_hooks.leased && s_hooks.leased())" in fns.get("idle_wait_ms", "x"))
    # v1.9.16c F4 (contract 4): work sessions end when the work is done
    reach_c = code_only(files["main/net/orb_reach.c"])
    ck("F4 a wake that found work opens a work session",
       "(void)orb_studio_start_work();" in fn_body(reach_c, "static void take_wake(") and
       "orb_studio_start(" not in reach_c)
    ck("F4 a check-in's work waits opens a work session too",
       "(void)orb_studio_start_work();" in ci3)
    sp4 = fns.get("session_poll", "x")
    ck("F4 an empty poll (204) ends a work session, before the next poll is timed",
       re.search(r"const bool done = c\.status == 204 && orb_studio_sm_idle_done\(&s_sm\);\s*"
                 r"orb_studio_sm_polled\(&s_sm, now_us\(\), esp_random\(\)\);", sp4) is not None and
       sp4.find("holds_push_in_session();") < sp4.find("orb_studio_sm_idle_done"))
    sst = fns.get("orb_studio_start", "x")
    ck("F4 only the module's own task marks a work session; an owner's start over one makes it the owner's",
       "const bool work = s_start_work && xTaskGetCurrentTaskHandle() == s_task;" in sst and
       "if (ok && work) (void)orb_studio_sm_once(&s_sm);" in sst and "if (!ok && !work) s_sm.once = false;" in sst)
    # v1.9.16c F14 (contract 2): a confirmed factory reset tells the site first, 3 s at most
    rt = fns.get("orb_studio_reset_tell", "x")
    rp = fns.get("reset_post", "x")
    ck("F14 the tell is asked only of a linked, online orb's running task, and never blocks",
       "!orb_studio_linked() || !s_hooks.leased || !s_hooks.leased()" in rt and "xTaskNotifyGive(s_task);" in rt and
       "vTaskDelay" not in rt and "xSemaphoreTake" not in rt)
    ck("F14 the tell is one POST {} to the reset door on the check-in's keyed client, then nothing more",
       re.search(r"orb_https_t \*h = client_new\(false\);[\s\S]*?call\(h, ORB_HTTPS_POST, P_RESET, \"\{\}\", 2, NULL, NULL\)", rp) is not None and
       '#define P_RESET    "/api/orb/v1/reset"' in glue and "s_resetting = true;" in rp and
       "s_reset_busy = false;" in rp)
    ck("F14 the client for the tell is held to 3 s",
       "s_reset_busy ? ST_RESET_TIMEOUT_MS : ST_TIMEOUT_MS" in fn_body(glue, "static orb_https_t *client_new(bool keep)") and
       "#define ST_RESET_TIMEOUT_MS 3000" in glue)
    stk = fns.get("studio_task", "x")
    ck("F14 the studio task posts before anything else it does, and stops after",
       stk.find("if (s_reset_ask) reset_post();") < stk.find("idle_wait_ms()") and
       "if (s_resetting) { (void)ulTaskNotifyTake(pdTRUE, portMAX_DELAY); continue; }" in stk)
    netc14 = code_only(files["main/net/orb_net.c"])
    nrc = fn_body(netc14, "static void net_reset_confirmed(void)")
    frc = fn_body(netc14, "static void factory_restart_cb(void *arg)")
    ck("F14 the confirmed reset (knob row and the paired request's card) asks the tell before arming the reboot",
       0 <= nrc.find("s_reset_deadline_us = esp_timer_get_time() + NET_RESET_TELL_MS * 1000LL;") <
       nrc.find("orb_studio_reset_tell()") < nrc.find("esp_timer_start_once(s_reset_timer, NET_RESET_CARD_MS * 1000)") and
       "net_reset_confirmed();" in fn_body(netc14, "void orb_net_factory_reset_local(void)"))
    ck("F14 the reboot waits for the tell only until the 3 s deadline, then restarts whatever it heard",
       re.search(r"if \(orb_studio_reset_telling\(\) && esp_timer_get_time\(\) < s_reset_deadline_us &&\s*"
                 r"esp_timer_start_once\(s_reset_timer, NET_RESET_POLL_MS \* 1000\) == ESP_OK\)\s*return;", frc) is not None and
       frc.find("return;") < frc.find("esp_restart();") and "#define NET_RESET_TELL_MS 3000" in netc14)
    rch = fns.get("orb_studio_reach_changed", "x")
    ck("bench2 reach: an unlinked orb schedules nothing; a linked one asks the core when",
       rch.find("if (!s_mu || !orb_studio_linked()) return;") <
       rch.find("orb_studio_core_reach_checkin_at(now_us(), s_reach_last, s_reach_push, s_reach_at)"))
    ck("bench2 reach: the phone page's switch tells the studio only on a real change",
       re.search(r"const bool was = orb_reach_reachable\(\);\s*orb_reach_set_reachable\(rc == 1\);[\s\S]{0,160}"
                 r"if \(was != \(rc == 1\)\) orb_studio_reach_changed\(\);", files["main/net/orb_net.c"]) is not None)
    # v1.9.16 bench round 2 (R1b prep): an app-list change outside a delivery is told at once
    hc = fns.get("orb_studio_holds_changed", "x")
    hs = fns.get("holds_push_in_session", "x")
    hdl = fns.get("holds_push_dial", "x")
    sp = fns.get("session_poll", "x")
    inst = files["main/app/orb_app_install.c"]
    ck("R1b an unlinked orb marks nothing and tells nobody; a linked one marks, times and wakes the task",
       re.search(r"if \(!s_mu \|\| !orb_studio_linked\(\)\) return;", hc) is not None and
       hc.find("return;") < hc.find("orb_studio_core_holds_mark") < hc.find("s_holds_push = true;")
       < hc.find("kick_task();"))
    ck("R1b in a session the change rides the poll as a holds-only report through report()'s fold",
       "holds_push_in_session();" in sp and
       re.search(r"const orb_studio_report_t r = \{ \.holds = &h \};\s*const int v = report\(&r\);", hs)
       is not None and "holds_of(&h, true);" in hs)
    ck("R1b outside one, one report-only dial: the link read, a client, P_REPORT, the fold, freed and wiped",
       hdl.find("orb_claim_link_get(&s_link)") < hdl.find("client_new(false)") <
       hdl.find("call(h, ORB_HTTPS_POST, P_REPORT") < hdl.find("orb_studio_core_holds_fold(&s_holds_dirty, true, paid);")
       < hdl.find("orb_https_free(h);") < hdl.rfind("wipe(&s_link, sizeof s_link);") and
       "const orb_studio_report_t rr = { .holds = &hd };" in hdl)
    ck("R1b the dial runs on the studio task with the wake channel held",
       re.search(r"if \(s_holds_push && now_us\(\) >= s_holds_push_at\) \{\s*orb_reach_hold\(ORB_REACH_BY_STUDIO\);"
                 r"[^\n]*\n\s*holds_push_dial\(\);\s*if \(!session_on\(\)\) orb_reach_release\(ORB_REACH_BY_STUDIO\);",
                 fns.get("studio_task", "x")) is not None)
    ck("R1b an uninstall and an install both tell the studio, after their own log line",
       re.search(r'uninstalled \\"%s\\" from app slot %d", slug, fslot\);\s*orb_studio_holds_changed\(\);', inst)
       is not None and
       re.search(r"if \(h->code_size\) s_installed_code = true;\s*orb_studio_holds_changed\(\);", inst) is not None)
    # v1.9.16d W7 (bench D9): the Clock install from Orb Manager met the card held by the theme
    # upload after it; the push carried nothing and was dropped, so the site never heard of Clock
    hpa = fns.get("holds_push_again", "x")
    init = fns.get("orb_studio_init", "x")
    ck("W7 the dial waits for a busy card (before any client) and tries a failed report again",
       re.search(r"if \(hd\.n_themes < 0\) \{ wipe\(&s_link, sizeof s_link\); holds_push_again\(true\); return; \}", hdl)
       is not None and hdl.find("holds_push_again(true)") < hdl.find("client_new(false)") and
       "if (!h) { wipe(&s_link, sizeof s_link); holds_push_again(false); return; }" in hdl and
       "else if (rn >= 0) holds_push_again(false);" in hdl and
       "if (hd.n_themes >= 0)" not in hdl)
    ck("W7 the session's push waits for a busy card and tries an unpaid report again",
       "if (h.n_themes < 0) { holds_push_again(true); return; }" in hs and "else holds_push_again(false);" in hs)
    ck("W7 the retry rearms the push at the core's pace, and stops when the core says 0",
       "orb_studio_core_holds_retry_s(card_busy, tries)" in hpa and
       hpa.find("if (!in_s) {") < hpa.find("return;") < hpa.find("s_holds_push = true;") and
       "s_holds_push_at = now_us() + (int64_t)in_s * 1000000;" in hpa)
    ck("W7 a fresh change starts fresh tries and is owed across a restart until a report is paid",
       hc.find("s_holds_tries = 0;") < hc.find("s_rtc_holds = ST_HOLDS_MAGIC;") < hc.find("kick_task();") and
       "if (paid) { s_holds_tries = 0; s_rtc_holds = 0; }" in hdl and
       "if (paid) { s_holds_tries = 0; s_rtc_holds = 0; }" in hs and
       re.search(r"if \(s_rtc_holds == ST_HOLDS_MAGIC && esp_reset_reason\(\) == ESP_RST_SW\) \{\s*"
                 r"orb_studio_core_holds_mark\(&s_holds_dirty\);[\s\S]{0,160}s_holds_push = true;", init) is not None and
       "RTC_NOINIT_ATTR static uint32_t s_rtc_holds;" in glue)
    ck("BF35 a marked debt survives no refusal: the fold only pays in the answered and carried arms",
       "orb_studio_core_holds_fold" not in ci.split("if (v == ORB_STUDIO_V_AGAIN)")[0] and
       ci.count("orb_studio_core_holds_fold(") == 1)

    # v192 §5 (docs/specs/v192-fw-4-report-journal.md): the owed report journal.
    rp = fns.get("report", "x")
    nrx = fns.get("orb_studio_nvs_on_radio", "x")
    jp = fns.get("journal_put", "x")
    jb = fns.get("journal_before", "x")
    ja = fns.get("journal_after", "x")
    ck("§5 the journal is one key on the studio's own partition, a blob of the record's cap",
       '#define ST_KEY_REPORT    "rpt_pend"' in files["main/net/orb_studio.c"] and
       re.search(r"nvs_open_from_partition\(ST_NVS_PARTITION, ST_NVS_NAMESPACE, NVS_READWRITE, &h\);\s*"
                 r"if \(e != ESP_OK\) return e;\s*e = r \? nvs_set_blob\(h, ST_KEY_REPORT, rec, n\) : nvs_erase_key\(h, ST_KEY_REPORT\);", jp) is not None and
       "uint8_t rec[ORB_STUDIO_RPT_REC_MAX];" in jp and
       "#define ORB_STUDIO_RPT_REC_MAX     192" in files["main/net/orb_studio_core.h"])
    ck("§5 the attempt is journaled before the POST and settled by the answer: 204 or 404 clears it",
       -1 < rp.find("journal_before(r, &rec)") < rp.find("session_call(ORB_HTTPS_POST, P_REPORT") < rp.find("journal_after(&rec,") and
       rp.count("journal_after(&rec, v == ORB_STUDIO_V_ANSWER && (c.status == 204 || c.status == 404));") == 1)
    ck("§5 a report that would not fit loses the outcome but not the debt: the degrade marks holds owed",
       re.search(r"does not fit; not sent\"\);\s*if \(owed\) journal_degrade\(\);", rp) is not None and
       fns.get("journal_degrade", "x").find("journal_wipe();") < fns.get("journal_degrade", "x").find("orb_studio_core_holds_mark"))
    ck("§5 only a delivery report on a linked orb is owed, and the flash write is awaited before the POST goes",
       re.search(r"return r->dl_id != NULL && r->dl_id\[0\] != '\\0' && orb_studio_linked\(\);", fns.get("journal_wants", "x")) is not None and
       -1 < jb.find("s_pend_report = true;") < jb.find("radio_turn_wait()"))
    ck("§5 the record goes and comes on the radio task, and its writer wakes the waiting poster",
       re.search(r"if \(s_pend_report\) \{[\s\S]*?s_pend_report = false;[\s\S]*?journal_put\(rp\.dl_id\[0\] \? &rp : NULL\);\s*if \(s_nvs_sem\) xSemaphoreGive\(s_nvs_sem\);", nrx) is not None)
    ck("§5 the third failed post drops the debt, once, in the exact words",
       'ESP_LOGW(TAG, "owed report for %s dropped", rec->dl_id);' in ja and
       "orb_studio_core_rpt_after" in ja and "journal_wipe();" in ja and ja.count("journal_wipe();") == 1)
    ck("§5(a) a session that opened resends the debt after its own work, before the next beat",
       -1 < so.find("prompt();") < so.find("report_owed();"))
    ck("§5(c) a failed post is retried in the same session, once, at the poll's delivery block's end",
       -1 < fn_body(glue, "static void session_poll(void)").find("if (!on) return;\n        }\n        report_owed();"))
    ck("§5(b) the daily check-in resends over the client its dial already opened",
       "report_owed_over(h)" in ci and "report_owed_over" not in fns.get("session_poll", "x"))
    ck("§5 a leftover record is read at boot: kept when it reads whole on a linked orb, erased otherwise",
       re.search(r"if \(orb_studio_core_rpt_rec_read\(jr, jn, &rec\) && orb_studio_linked\(\)\) \{\s*s_rpt = rec;\s*\} else \{\s*if \(nvs_erase_key\(h, ST_KEY_REPORT\) == ESP_OK\)", ini) is not None)
    ck("§5 an unlinked orb owes nothing: every resend point checks the link and degrades a stale debt",
       re.search(r"if \(!orb_studio_linked\(\)\) \{ journal_degrade\(\); return; \}", fns.get("report_owed", "x")) is not None and
       "orb_studio_linked()" in fns.get("report_owed_over", "x"))
    ck("§5 the mirror is one record, and the writer counts the attempt it is about to make",
       re.search(r"static volatile bool\s+s_pend_report;", glue) is not None and
       "EXT_RAM_BSS_ATTR static orb_studio_rpt_t s_rpt;" in glue and
       "s_rpt.tries + 1" in jb and jb.find("rec->tries = 1;") > jb.find("strcmp(s_rpt.dl_id"))
    nr2 = fn_body(glue, "void orb_studio_nvs_on_radio(void)")
    ck("S2 the seed's resume mark is written on the radio task, u16 seedmk with the legacy seed mirror beside it",
       re.search(r"if \(s_pend_seed\) \{\s*s_pend_seed = false;\s*\(void\)nvs_put_u16\(ST_KEY_SEEDMK, s_seed_mark\);"
                 r"\s*nvs_put_u8\(ST_KEY_SEED, \(s_seed_mark & ORB_STUDIO_SEED_MK_APP\(0\)\) \? 1 : 0\);", nr2) is not None and
       "nvs_" not in fns.get("seed_mark", "x") and
       '#define ST_KEY_SEEDMK    "seedmk"' in files["main/net/orb_studio.c"] and
       re.search(r"static volatile uint16_t\s+s_seed_mark;", glue) is not None and
       sorted(n for n, b in fns.items() if "nvs_put_u16(" in b) == ["orb_studio_nvs_on_radio"])
    ck("S2 boot reads the u16 mark, and a card that only knows the legacy u8 migrates its 1 to the clock's bit",
       re.search(r"s_seed_mark = nvs_u16\(h, ST_KEY_SEEDMK, 0, &mk_seen\);\s*"
                 r"if \(!mk_seen\) s_seed_mark = nvs_u8\(h, ST_KEY_SEED, 0\) == 1 \? ORB_STUDIO_SEED_MK_APP\(0\) : 0;", ini) is not None)

    # B11: the name.
    sn = fns.get("site_name", "")
    ck("N5 the site's name applies only when the core says it is due, and only on the radio task",
       "orb_studio_core_name_due(name, s_site_name)" in sn and "s_pend_name = true;" in sn and "orb_net_name_set" not in sn and "nvs_" not in sn)
    ck("N5 the radio task applies it as POST /api/v1/name does and remembers it either way",
       re.search(r"if \(orb_net_name_set\(nm\) != ESP_OK\)[\s\S]{0,200}nvs_put_str\(ST_KEY_SITENAME, nm\);", nr2) is not None)
    ck("N5 every answer that carries the name is read for it",
       "site_name(s_upd.has_name, s_upd.name);" in so and "site_name(s_work.has_name, s_work.name);" in glue and
       "site_name(s_cupd.has_name, s_cupd.name);" in ci)
    ck("N5 a claim, takeover or handover clears the mark", "orb_studio_link_changed();" in net and "orb_studio_link_changed();" in ho)

    # SM: the site move (docs/specs/sm-site-move-firmware.md).
    tm = fn_body(glue, "static void take_move(bool has, const char *to)")
    ck("SM every answer that can order a move is read for one",
       all(s in glue for s in ("take_move(s_upd.has_move, s_upd.move);", "take_move(s_work.has_move, s_work.move);",
                               "take_move(s_cupd.has_move, s_cupd.move);")))
    ck("SM the order goes to the link road",
       -1 < tm.find("if (!has || !to[0]) return;") < tm.find("orb_claim_link_move(to);"))
    ck("SM a taken move ends the A session at once",
       "if (orb_claim_link_state() != ORB_LINK_IDLE) stop_for(ORB_STUDIO_END_SITE);" in tm)
    ck("SM the order's log names the host and nothing else",
       re.search(r'ESP_LOGI\(TAG, "the site moved this orb: to %s", host', tm) is not None and
       "token" not in tm and "bearer" not in tm)
    ck("SM the move grammar is O1's and https-only",
       "return orb_claim_origin_ok(s, false);" in fn_body(core, "bool orb_studio_core_move_ok(const char *s)"))

    # Build and purity.
    ck("build: both studio files are in the component", '"net/orb_studio_core.c"' in cmake and '"net/orb_studio.c"' in cmake)
    ck("build: the core includes nothing of IDF",
       not re.search(r'#include\s+[<"](esp_|freertos|nvs|mbedtls|lwip)', files["main/net/orb_studio_core.c"]))

    # ---- OM F3: fetch and confirm (docs/specs/om-fw-design.md §4, F-D1, F-D2, F5) ------------
    f3 = functions(glue)
    appw, fww, fet = f3.get("run_app_work", ""), f3.get("run_fw_work", ""), f3.get("fetch_firmware", "")
    wrd, off, pr, ci = f3.get("work_report", ""), f3.get("offer_firmware", ""), f3.get("prompt", ""), f3.get("checkin", "")
    ck("F3 an app item is confirmed on the glass before it is installed (F-D1)",
       "orb_confirm_ask" in appw and "orb_app_upload_end" in appw
       and appw.index("orb_confirm_ask") < appw.index("orb_app_upload_end"))
    ck("F3 a firmware item is confirmed before the stager takes a byte (F-D1)",
       "orb_confirm_ask" in fww and "fetch_firmware" in fww
       and fww.index("orb_confirm_ask") < fww.index("fetch_firmware")
       and "stage_begin(" in fet)
    ck("F3 an app item is refused before any byte when it is not newer (F-D2, F4)",
       "orb_version_order" in appw and appw.index("orb_version_order") < appw.index("download("))
    ck("F3 a firmware item is refused before any byte when it is not newer (F-D2, F4)",
       "orb_version_order" in fww and fww.index("orb_version_order") < fww.index("fetch_firmware"))
    ck("F3 the session's own firmware offer checks the order before it fetches (F-D2)",
       "orb_version_order" in off and off.index("orb_version_order") < off.index("fetch_firmware"))
    ck("F3 a work item reports under the work key, with its declined shape",
       ".work_id = id" in wrd and ".work_ok = ok" in wrd and ".work_sentence" in wrd
       and ".work_declined" in wrd and ".dl_id" not in wrd and '\\"work\\":{' in core)
    ck("F3 the reboot is asked for only after a firmware fetch that finished well (F5)",
       re.search(r"if \(ok\) \{[^{}]*orb_jobs_reboot_soon\(\"site firmware update\"\)", fet) is not None)
    ck("F3 the firmware fetch brackets io_heavy around the whole stager run",
       "orb_io_heavy_begin" in fet and "orb_io_heavy_end" in fet
       and fet.index("orb_io_heavy_begin") < fet.index("stage_begin(")
       and fet.index("orb_io_heavy_end") > fet.index("stage_finish("))
    # Bronze, v1.9.7, 2026-11-28: this task's stack is PSRAM, and a flash operation there is the
    # cache-frozen stack assert. The stager's flash-touching calls are made by hop_job (the jobs
    # worker, an internal stack) and nowhere else in this file; the fetch holds the worker from
    # before the begin to after the last abort.
    code = code_only(glue)
    hj = fn_body(code, "static void hop_job(")
    calls = re.findall(r"\borb_ota_stage_(?:begin|feed|finish|abort|unstage)\(", code)
    ck("hop: the stager's begin/feed/finish/abort/unstage are called only from hop_job, on the jobs worker (D53)",
       len(calls) == 5 and len(re.findall(r"\borb_ota_stage_(?:begin|feed|finish|abort|unstage)\(", hj)) == 5
       and "orb_jobs_post(hop_job" in code)
    ck("hop: no esp_ota_*, esp_partition_* or spi_flash call on the studio task at all",
       re.search(r"\b(?:esp_ota_(?!get_running|get_next)\w+|esp_partition_\w+|spi_flash_\w+|esp_flash_\w+)\(", code) is None)
    ck("hop: the firmware fetch opens the worker before the begin and closes it after the last abort",
       "hop_open()" in fet and "hop_close()" in fet
       and fet.index("hop_open()") < fet.index("stage_begin(")
       and fet.rindex("stage_abort(") < fet.index("hop_close()") < fet.index("orb_io_heavy_end"))
    ck("F3 work:true opens a session only through the Check-for-updates setting (F-D5)",
       "if (s_checkin_on && s_cupd.work" in ci
       and ci.index("if (s_checkin_on && s_cupd.work") < ci.index("orb_studio_start_work()"))
    ck("F3 a fetchable firmware offer alone still prompts on the glass",
       "s_upd.fw_cable" in pr and "!s_upd.n && !fw_now" in pr and "offer_firmware(steps, steps)" in pr)
    ck("F3 the glass's and the work reports' words are one table in the core, %d entries" % OM_WORDS_N,
       len(re.findall(r'\{ "orb\.link\.[a-z0-9-]+",\s+"', core)) == OM_WORDS_N
       and "const char *orb_studio_core_word(const char *key)" in core)
    fwa = f3.get("run_fw_work_approved", "")
    ck("D53 the approved firmware is fetched before the restart notice and asked no question (F-D1, spec §5)",
       fwa and "orb_confirm_ask" in fwa and "fetch_firmware" in fwa
       and fwa.index("fetch_firmware") < fwa.index("orb_confirm_ask")
       and fwa.count("orb_confirm_ask") == 1 and "orb_confirm_would_busy" in fwa
       and fwa.index("orb_confirm_would_busy") < fwa.index("fetch_firmware"))
    ck("D53 the approved firmware's restart is armed only on the notice's GO, and every other answer unstages (spec §5)",
       fwa and "orb_jobs_reboot_soon" in fwa and "ORB_STUDIO_NOTICE_GO" in fwa
       and fwa.index("ORB_STUDIO_NOTICE_GO") < fwa.index("orb_jobs_reboot_soon")
       and fwa.count("unstage_fw(") == 1
       and fwa.index("orb_jobs_reboot_soon") < fwa.index("unstage_fw(")
       and fwa.count("orb_jobs_reboot_soon") == 1)
    ck("D53 the approved app road keeps the header check and the licence gate (spec §4)",
       "staged_caps" in appw and "orb_studio_core_work_approved" in appw
       and appw.index("staged_caps") < appw.index("orb_studio_core_work_approved"))
    ck("D53 the stager's unstage is asked for on the worker through its own hop (spec §3)",
       "HOP_UNSTAGE" in code and "static esp_err_t unstage_fw(" in code
       and re.search(r"case HOP_UNSTAGE: r->rc = orb_ota_stage_unstage\(\);", code) is not None)
    ck("F-D6 the gather hands the bodies the station address and the fetch kinds",
       "h->lan_ip = orb_net_sta_ip();" in f3.get("holds_of", "")
       and "h->fetch = true;" in f3.get("holds_of", "")
       and net.count("const char *orb_net_sta_ip(void)") == 2)
    return fails


SOURCES = ["main/net/orb_studio_core.h", "main/net/orb_studio.c", "main/net/orb_studio_core.c", "main/net/orb_net.c", "main/net/orb_claim.c",
           "main/menu/menu_view.c", "main/CMakeLists.txt", "main/art/orb_theme.h", "main/app/orb_app_install.c",
           "main/net/orb_reach.c"] + BF_SOURCES

G = "main/net/orb_studio.c"
TH = "main/art/orb_theme.c"
IR = "main/input/input_router.c"
WJ = "main/net/words.en.json"
MUTANTS = [
    # v1.9.16c F2/F3/F4/F14
    ("F3: a 429 on a flip's check-in drops the change", G,
     "        if (!s_reach_push) {\n            s_reach_push = true;\n            s_reach_at = s_ci_retry_at;",
     "        if (false) {\n            s_reach_push = true;\n            s_reach_at = s_ci_retry_at;"),
    ("F3: the busy ladder never doubles", CORE,
     "    *step_ms = step >= ORB_STUDIO_CI_BUSY_MAX_MS / 2u ? ORB_STUDIO_CI_BUSY_MAX_MS : step * 2u;",
     "    *step_ms = step;"),
    ("F3: a short Retry-After is taken at its word", CORE,
     "    return ra_ms > step ? ra_ms : step;", "    return ra_ms ? ra_ms : step;"),
    ("F3: the daily check-in hammers past the gate", G,
     "now_us() >= s_checkin_at && now_us() >= s_ci_gate", "now_us() >= s_checkin_at"),
    ("F3: an old body pays a newer flip", G,
     "if (s_reach_push && s_reach_gen == gen) s_reach_push = false;", "if (s_reach_push) s_reach_push = false;"),
    ("F2: a boot never asks the site", G,
     "if (orb_studio_linked() && orb_reach_reachable() && !s_wake_site) {",
     "if (false && orb_studio_linked() && orb_reach_reachable() && !s_wake_site) {"),
    ("F4: a work session holds its 15 minutes", CORE,
     "    if (sm->state != ORB_STUDIO_POLLING || !sm->once || sm->updating) return false;",
     "    if (sm->state != ORB_STUDIO_POLLING || sm->updating) return false;"),
    ("F4: a wake opens an owner's session", "main/net/orb_reach.c",
     "(void)orb_studio_start_work();", "(void)orb_studio_start(false);"),
    ("F14: the reset never tells the site", "main/net/orb_net.c",
     "    if (orb_studio_reset_tell())\n", "    if (false)\n"),
    ("F14: the reboot waits for the site forever", "main/net/orb_net.c",
     "if (orb_studio_reset_telling() && esp_timer_get_time() < s_reset_deadline_us &&",
     "if (orb_studio_reset_telling() &&"),
    ("bench2: reach flips hammer the site", CORE,
     "    if (last_us && last_us + ORB_STUDIO_REACH_GAP_US > at) at = last_us + ORB_STUDIO_REACH_GAP_US;\n", "\n"),
    ("bench2: a reach flip moves the daily check-in", G, "    s_checkin_at = daily;\n    /* F3", "    (void)daily;\n    /* F3"),
    ("bench2: holder back on wait's bit", CORE, "if (!once(&seen, 256) || !skip_value(&j, r)) goto bad;",
     "if (!once(&seen, 32) || !skip_value(&j, r)) goto bad;"),
    # v1.9.16 bench round 2 (R1b prep): an app-list change is told at once
    ("bench2: an uninstall tells nobody", "main/app/orb_app_install.c",
     'slug, fslot);\n    orb_studio_holds_changed();', 'slug, fslot);\n    (void)0;'),
    ("bench2: the change waits for the next session's poll only", G,
     '    holds_push_in_session();                         /* R1b prep', '    (void)0;                         /* R1b prep'),
    # v1.9.16d W7
    ("W7: a busy card drops the dial's push again", G,
     "if (hd.n_themes < 0) { wipe(&s_link, sizeof s_link); holds_push_again(true); return; }",
     "if (hd.n_themes < 0) { wipe(&s_link, sizeof s_link); return; }"),
    ("W7: a busy card drops the session's push again", G,
     "if (h.n_themes < 0) { holds_push_again(true); return; }", "if (h.n_themes < 0) { return; }"),
    ("W7: a busy card given one try only", CORE,
     "if (card_busy) return tries < HOLDS_BUSY_TRIES ? HOLDS_BUSY_RETRY_S : 0;",
     "if (card_busy) return tries < 1u ? HOLDS_BUSY_RETRY_S : 0;"),
    ("W7: a failed report never tried again", CORE,
     "return tries < HOLDS_FAIL_TRIES ? HOLDS_FAIL_RETRY_S << tries : 0;", "return 0;"),
    ("W7: the debt forgotten at an update's restart", G,
     "    s_rtc_holds = ST_HOLDS_MAGIC;                    /* W7", "    (void)0;                    /* W7"),
    ("bench2: the dial's answer never pays the debt", G,
     '        orb_studio_core_holds_fold(&s_holds_dirty, true, paid);\n        ESP_LOGI(TAG, "holds changed: reported %s',
     '        (void)paid;\n        ESP_LOGI(TAG, "holds changed: reported %s'),
    # v1.9.16 bench: the site's contract for the bodies (site_contract_checks)
    ("bench: reach on sent as the number the site refuses", CORE,
     'if (h->reach == ORB_STUDIO_REACH_ON) put(w, ",\\"reach\\":true");', 'if (h->reach == ORB_STUDIO_REACH_ON) put(w, ",\\"reach\\":1");'),
    ("bench: reach off sent as the number the site refuses", CORE,
     'else if (h->reach == ORB_STUDIO_REACH_OFF) put(w, ",\\"reach\\":false");', 'else if (h->reach == ORB_STUDIO_REACH_OFF) put(w, ",\\"reach\\":0");'),
    # M1f: the licence keys of the answers
    ("M1f the licence walk stops at the JSON reader's cap", CORE,
     "        if (++n > ORB_STUDIO_LIC_TEXT_MAX) return false;", "        if (++n > 95) return false;"),
    ("M1f a licence's opening quote is not required", CORE,
     "    if (s[-1] != '\"' || n == 0 || n + 1 > cap) return false;", "    if (n == 0 || n + 1 > cap) return false;"),
    ("M1f a second item licence is kept", CORE,
     "            o->has_licence = first && take_b64_long(j, r, o->licence, sizeof o->licence);",
     "            o->has_licence = take_b64_long(j, r, o->licence, sizeof o->licence);"),
    ("M1f a theme item keeps a licence", CORE,
     "    if (o->k != ORB_STUDIO_K_APP) { o->has_licence = false; o->licence[0] = '\\0'; }", ""),
    ("M1f the holder may repeat", CORE,
     "            if (!once(&seen, 256) || !skip_value(&j, r)) goto bad;", "            if (!skip_value(&j, r)) goto bad;"),
    ("M1f an upper-case holder passes", CORE,
     "                    if (!((*c >= '0' && *c <= '9') || (*c >= 'a' && *c <= 'f'))) hex = false;",
     "                    if (!((*c >= '0' && *c <= '9') || (*c >= 'a' && *c <= 'f') || (*c >= 'A' && *c <= 'F'))) hex = false;"),
    ("M1f licences past sixteen", CORE,
     "        if (t.key_trunc || !orb_studio_slug_ok(t.key) || u->n_lic >= ORB_STUDIO_LIC_MAX) return false;",
     "        if (t.key_trunc || !orb_studio_slug_ok(t.key) || u->n_lic >= ORB_STUDIO_LIC_MAX + 1) return false;"),
    ("M1f a slug twice in licences", CORE,
     "            if (!strcmp(u->lic[k].slug, t.key)) return false;", "            ;"),
    ("M1f broken licences keep what was read", CORE,
     "        u->has_licences = false;\n        u->n_lic = 0;", "        u->has_licences = false;"),
    # v1.9.5 A5: the apps every holds body carries
    ("A5 put_apps back on the bare version grammar (the v1.9.2-v1.9.4 bug)", CORE,
     "!orb_studio_app_stamp_ok(apps[i].version)) continue;", "!orb_studio_version_ok(apps[i].version)) continue;"),
    ("A5 a 6-hex tail reads as a stamp", CORE, "    for (int i = 0; i < 7; i++)\n", "    for (int i = 0; i < 6; i++)\n"),
    ("A5 any tail word after the hash", CORE, '    return h[7] == \'\\0\' || !strcmp(h + 7, "-dirty");', "    return true;"),
    ("A5 the stamp's buffer back to the bare version's", G,
     "s_app_ver[ORB_STUDIO_APPS_MAX][ORB_STUDIO_STAMP_MAX + 1];", "s_app_ver[ORB_STUDIO_APPS_MAX][ORB_STUDIO_VER_MAX + 1];"),
    ("A5 an over-long stamp is cut and sent", G, "        if (strlen(a->version) > ORB_STUDIO_STAMP_MAX) continue;\n", ""),
    # BF v1.9.1
    ("A7.4 a refused switch reads worn", CORE, '        case ORB_STUDIO_ROUTE_REFUSED:    *why = "app-refused"; return 0;', '        case ORB_STUDIO_ROUTE_REFUSED:    return 1;'),
    ("A7.4 the card reads as overtaken", CORE, '        case ORB_STUDIO_ROUTE_CARD_HELD:  *why = "card-held";   return 0;', '        case ORB_STUDIO_ROUTE_CARD_HELD:  *why = "overtaken";   return 0;'),
    ("A7.4 no timeout: waits forever", CORE, "    if (!timed_out) return -1;\n", "    return -1;\n"),
    ("§7.3 any wornWhy word sent", CORE, "        if (r->has_worn && (r->worn || orb_studio_core_worn_why_ok(r->worn_why))) {", "        if (r->has_worn) {"),
    ("A8.1 not-app reads as installed", CORE, '    if (!is_app) return "not-app";\n', ""),
    ("§7.3 the wait is not paused", G, "    lock();\n    orb_studio_sm_pause(&s_sm, now_us());\n    unlock();\n    const int64_t until", "    const int64_t until"),
    ("§7.3 an old store's answer read", G, "        if (gen == gen0) show = ORB_STUDIO_SHOW_NONE;      /* not this store's answer (yet) */\n", ""),
    ("A7.2 bidi passes", CORE, "(c >= 0x2028 && c <= 0x202E) || ", ""),
    ("A7.2 zero-widths pass", CORE, "(c >= 0x200B && c <= 0x200F) || ", ""),
    ("A7.2 escapes pass", CORE, "        if (c == 0x1B || c == 0x9B) { s += esc_tail(s, c == 0x9B); continue; }\n", ""),
    ("A7.2 no glyph cap", CORE, "    while (*s && glyphs < ORB_STUDIO_GLASS_GLYPHS) {", "    while (*s) {"),
    ("A7.2 a rune cut by the cap", CORE, "        if (n + gl + 1 > cap) break;                    /* never a cut rune */", "        if (n + 2 > cap) break;"),
    ("A7.2 foreign glyphs pass", CORE, '        else g = "?";', '        else g = (const char *)s - 1;'),
    ("A7.2 broken UTF-8 passes", CORE, "    else { *cp = RUNE_BAD; return 1; }\n    for", "    else { *cp = c; return 1; }\n    for"),
    ("A7.3 a second name kept", CORE, "            o->has_name = first && r == ORB_JSON_STR", "            o->has_name = r == ORB_JSON_STR"),
    ("A7.3 a cut name kept", CORE, "r == ORB_JSON_STR && !t.str_trunc && t.str[0];", "r == ORB_JSON_STR && t.str[0];"),
    ("A7.1 the card on every poll", CORE, "        if (seen) continue;\n        snprintf(a->seen", "        snprintf(a->seen"),
    ("A7.1 the raw name on the card", CORE, "    else if (one->has_name && orb_studio_core_glass_name(one->name, nm, sizeof nm) > 0)\n        snprintf(card, cap, ORB_STUDIO_W_ARRIVING, nm);",
     "    else if (one->has_name)\n        snprintf(card, cap, ORB_STUDIO_W_ARRIVING, one->name);"),
    ("bench2: an app arrives as a design", CORE,
     "one->k == ORB_STUDIO_K_APP ? ORB_STUDIO_W_ARRIVING_APP", "false ? ORB_STUDIO_W_ARRIVING_APP"),
    ("A7.1 the percentage past 100", CORE, "    if (got >= want) return 100;\n", ""),
    ("§7.2 the card after the downloads", G, "        if (orb_studio_core_arrivals(&s_arrive, &s_work, card, sizeof card) > 0) {", "        if (0) {"),
    ("R1 usage data without a link", G, "bool orb_studio_telemetry_enabled(void) { return orb_studio_linked(); }", "bool orb_studio_telemetry_enabled(void) { return true; }"),
    ("R1 the check-in sends usage data whatever the link", G, ".on = orb_studio_telemetry_enabled(),", ".on = true,"),
    ("the setting before the commit", G, "    e = nvs_set_u8(h, k, v);\n    if (e == ESP_OK) e = nvs_commit(h);", "    e = nvs_set_u8(h, k, v);\n    (void)nvs_commit(h);"),
    ("A5.3 http always", CORE, "    if (!n || !orb_claim_origin_ok(o->origin, allow_http)) goto bad;\n    if (*p++ != ' ' || !(p = take_sha(p, o->sha_app))) goto bad;", "    if (!n || !orb_claim_origin_ok(o->origin, true)) goto bad;\n    if (*p++ != ' ' || !(p = take_sha(p, o->sha_app))) goto bad;"),
    ("A5.3 a fourth field read", CORE, "    if (*p) goto bad;                                 /* nothing after the second hash */\n", ""),
    ("A5.3 a NUL cuts the origin", CORE, "        if (!c) goto bad;                             /* a NUL would cut the origin short */\n", ""),
    ("A13.2 tries never run out", CORE, "o->tries >= ORB_STUDIO_ORDER_TRIES) return false;\n    o->tries++;", "o->tries > 99) return false;\n    o->tries++;"),
    ("§13 a record's origin unchecked", CORE, "    if (!orb_claim_origin_ok(o->origin, allow_http)) goto bad;\n    const char *p = sp + 1;", "    const char *p = sp + 1;"),
    ("A5.2 any size adopted", CORE, "    if (content_len < 1 || content_len > (int64_t)max) {", "    if (content_len < 1) {"),
    ("A13.3 the check-in seed ignored", CORE, '        } else if (key_is(&t, "seed")) {      /* BF13: the check-in\'s too */', '        } else if (!notice && key_is(&t, "seed")) {'),
    ("A5.1 the seed fetch names no firmware", G, "    if (h && orb_https_set_header(h, ORB_STUDIO_SEED_FW_HEADER, fw) != ESP_OK) {", "    if (h && 0) {"),
    ("A5.1 the seed fetch sends the key", G, "    orb_https_t *h = orb_https_new(origin, ua, true, ST_TIMEOUT_MS);\n    if (h && orb_https_set_header(h, ORB_STUDIO_SEED_FW_HEADER, fw)",
     "    orb_https_t *h = orb_https_new(origin, ua, true, ST_TIMEOUT_MS);\n    if (h) (void)orb_https_set_header(h, \"Authorization\", s_auth);\n    if (h && orb_https_set_header(h, ORB_STUDIO_SEED_FW_HEADER, fw)"),
    ("A5.4 SEED over a clock", G, '    if (seed_has_clock()) return "SEED-NAK has-clock";', '    if (0) return "SEED-NAK has-clock";'),
    ("A13.4 the order every pass", G, "            s_order_due = false;                     /* BF13: once a boot (A13.4) */\n", ""),
    ("A13.2 a failed seed clears the order", G, "    if (!why) {\n        seed_mark(0);\n        order_clear(\"the seed is done\");\n    } else {\n        ESP_LOGW(TAG, \"seed: %s\", why);\n    }",
     "    order_clear(\"the seed is done\");\n    if (!why) {\n        seed_mark(0);\n    } else {\n        ESP_LOGW(TAG, \"seed: %s\", why);\n    }"),
    ("A5.1 SEED's 401 unlinks the orb", G, "            if (v == ORB_STUDIO_V_UNLINK && !s_anon) (void)key_refused(!s_alone);   /* as session_call */",
     "            if (v == ORB_STUDIO_V_UNLINK) (void)key_refused(!s_alone);   /* as session_call */"),
    ("A13.2 the given-up order kept", G, "                if (nvs_erase_key(h, ST_KEY_ORDER) == ESP_OK) (void)nvs_commit(h);\n                ESP_LOGW(TAG, \"seed order: %d boots", "                ESP_LOGW(TAG, \"seed order: %d boots"),
    ("A8.7 app-held never said", CORE, '    if (v == 0 && app_held) *why = "app-held";', '    (void)app_held;'),
    ("§8.4 held:false sent", CORE, '        put(w, apps[i].held ? ",\\"held\\":true}" : "}");', '        put(w, apps[i].held ? ",\\"held\\":true}" : ",\\"held\\":false}");'),
    ("A8.3 a held clock blocks the seed", G, "    return orb_app_card_has(ST_SEED_SLUG) && !orb_app_card_held(ST_SEED_SLUG);", "    return orb_app_card_has(ST_SEED_SLUG);"),
    ("A8.1 point B silent", TH, '            ESP_LOGW(TAG, "stored for %s but no installed app to show it (row: %s)", s_show_slug, row);\n', ""),
    ("§7.3 the router forgets the card drop", IR, "            watch_end((const orb_app_t *)s_requested, ORB_STUDIO_ROUTE_CARD_HELD);\n", ""),
    # BF17 §17 and BF20 §20 (docs/specs/bf-v191-bench-fixes-firmware.md)
    ("a size of 0 is asked for a percentage", CORE, "    if (dl->over || !dl->want) return -1;", "    if (dl->over) return -1;"),
    ("the ring is told the tenth it already shows", CORE,
     "    if (dl->permille >= 0 && (int)perm <= dl->permille) return -1;",
     "    if (dl->permille >= 0 && (int)perm < dl->permille) return -1;"),
    ("the download ring is moved by nobody", "main/net/orb_studio.c",
     "    const int perm = orb_studio_core_arc(&d->dl);\n    if (perm >= 0) orb_edge_arc_set(perm);\n", ""),
    ("the session open holds apps only", "main/net/orb_studio.c",
     "    holds_of(&h, true);              /* BF20 (§20): the site's picture starts whole */",
     "    holds_of(&h, false);"),
    ("the seed reports the seed alone", "main/net/orb_studio.c",
     "        orb_studio_holds_t hd;\n        holds_of(&hd, true);\n", ""),
    # B8, B11, B12 (docs/specs/o3-extras-firmware.md)
    ("any app is a seed", CORE, '    if (app) return seen == 15u && !strcmp(slug, "clock");', "    if (app) return seen == 15u;"),
    ("a seed field may be missing", CORE, "    return seen == 14u;\n}", "    return true;\n}"),
    ("a broken seed breaks the answer", CORE, "        memset(&u->seed, 0, sizeof u->seed);\n    if (lic_at", "        goto bad;\n    if (lic_at"),
    ("two seeds read", CORE, "    if (seed_at && !seed_twice && ", "    if (seed_at && "),
    ("the owner's clock seeded over", CORE, "    if (mark != 1) return ORB_STUDIO_SEED_SKIP;", "    if (mark != 1) return ORB_STUDIO_SEED_BOTH;"),
    ("the resume never gives up", CORE, "    if (n < 1 || n > ORB_STUDIO_SEED_RESUMES) return 0;", "    if (n < 1) return 0;\n    if (n > ORB_STUDIO_SEED_RESUMES) return 30000;"),
    ("any range start taken", CORE, "            good = good && a == from && b == size - 1 && total == size;", "            good = good && b == size - 1 && total == size;"),
    ("two ranges taken", CORE, "    return found == 1 && good;", "    return found >= 1 && good;"),
    ("a resume's length is the whole file", CORE, "content_len != (int64_t)(dl->want - dl->from)", "content_len != (int64_t)dl->want"),
    ("a double space in a name", CORE, "if (i && ((c == ' ' && s[i - 1] == ' ') || (c == '.' && s[i - 1] == '.'))) return false;", ""),
    ("a name over 32", CORE, "    if (n < 1 || n > ORB_STUDIO_NAME_MAX) return false;", "    if (n < 1) return false;"),
    ("the same name applied again", CORE, "(!applied || strcmp(site, applied) != 0)", "true"),
    ("a seed report without a sentence on a failure", CORE, "        if (!r->seed_ok || r->seed_sentence) {", "        if (r->seed_sentence) {"),
    ("the seed over the owner's clock", G, "have[i] = seed_have(&sd->apps[i]);", "have[i] = ORB_STUDIO_SEED_HAVE_OWNERS;"),
    ("the seed wears a theme that names a different app", G,
     "    const size_t sl = strlen(a->slug);\n    if (strncmp(committed, a->slug, sl) != 0 || committed[sl] != '-')\n        return orb_studio_core_word(",
     "    const size_t sl = strlen(a->slug);\n    if (0)\n        return orb_studio_core_word("),
    ("the seed's app step marks its mark before the install ran", G,
     "                why = seed_app(sd, (int)st->app, have[st->app] == ORB_STUDIO_SEED_HAVE_HELD, &end);\n"
     "                if (!why) {\n"
     "                    seed_mark(s_seed_mark | ORB_STUDIO_SEED_MK_APP(b));",
     "                why = seed_app(sd, (int)st->app, have[st->app] == ORB_STUDIO_SEED_HAVE_HELD, &end);\n"
     "                seed_mark(s_seed_mark | ORB_STUDIO_SEED_MK_APP(b));\n"
     "                if (!why) {"),
    ("the seed files a theme and wears it too - the file step posts", G,
     "    if (!wear) return NULL;                              /* filed, not chosen: slot 1's rule */",
     "    if (0) return NULL;                              /* filed, not chosen: slot 1's rule */"),
    ("the seed app filed before the hash", G, "            ESP_LOGW(TAG, \"seed: hash mismatch (%s); nothing installed\", path);   /* A5.2 */\n            dl_cancel(d);\n            return DL_DAMAGED;",
     "            ESP_LOGW(TAG, \"seed: hash mismatch (%s); nothing installed\", path);   /* A5.2 */"),
    ("a damaged seed kept", G, "            if (!ms) { seed_drop(d); *why = \"the download was damaged\"; return DL_DAMAGED; }",
     "            if (!ms) { *why = \"the download was damaged\"; return DL_DAMAGED; }"),
    ("a resume takes a 200", G, "            d->is200 = st == 206 &&", "            d->is200 = (st == 206 || st == 200) &&"),
    ("the handover twice", G, "    if (s_fresh_handover || !s_link.id[0] || !s_link.origin[0]) return false;", "    if (!s_link.id[0] || !s_link.origin[0]) return false;"),
    ("the handover goes on unsaved", G, "    const bool stored = radio_turn_wait() && s_relink_rc == ESP_OK;", "    const bool stored = (radio_turn_wait(), true);"),
    ("the handover's reset dropped", G, "    if (reset) {\n        orb_claim_reset_content();                     /* themes, places and home (B15) */\n        orb_studio_core_holds_mark(&s_holds_dirty);    /* BF35: the shelves are empty now */\n    }\n", ""),
    ("a refused handover keeps the link", G, "    unlink_now();\n    return false;", "    return false;"),
    ("forgetWifi before the site heard the new token", G, "    s_fresh_handover = false;                        /* the new token answered: the handover is over */\n    lock();",
     "    if (s_forget_after) { forget_now(); return; }\n    s_fresh_handover = false;\n    lock();"),
    ("the site's name on the studio task", G, "    s_pend_name = true;\n    if (s_hooks.post_nvs) (void)s_hooks.post_nvs();\n}",
     "    (void)orb_net_name_set(name);\n}"),
    ("the work's name ignored", G, "    if (a == ORB_STUDIO_A_WORK) site_name(s_work.has_name, s_work.name);\n", ""),
    ("a claim keeps the site name mark", "main/net/orb_net.c", "    orb_studio_link_changed();       /* B11: the site's name applies again after a claim */\n", ""),
    # core
    ("the read cap ignored", CORE, "len > ORB_STUDIO_ANSWER_MAX ||", ""),
    ("the over flag ignored", CORE, "if (over || !body || len == 0", "if (!body || len == 0"),
    ("trailing bytes accepted", CORE, "    if (!tail_clean(&j)) goto bad;\n    if (end) {", "    if (end) {"),
    ("a duplicate deliveries key accepted", CORE, 'if (!once(&seen, 2) || r != ORB_JSON_ARR) goto bad;', 'if (r != ORB_JSON_ARR) goto bad;'),
    ("a required app key (release) not demanded", CORE, "        required = K_ID | K_KIND | K_SLUG | K_VERSION | K_SIZE | K_SHA | K_REL; max = app_max;",
      "        required = K_ID | K_KIND | K_SLUG | K_VERSION | K_SIZE | K_SHA; max = app_max;"),
    ("five deliveries read", CORE, "if (q != ORB_JSON_OBJ || w->n >= ORB_STUDIO_DELIV_MAX) goto bad;", "if (q != ORB_JSON_OBJ || w->n >= ORB_STUDIO_DELIV_MAX + 1) goto bad;"),
    ("a missing required field accepted", CORE, "    if (soft || dup_soft || (seen & ~allowed) || (seen & required) != required) return false;",
     "    if (soft || dup_soft || (seen & ~allowed)) return false;"),
    ("a foreign key on a known kind accepted", CORE, "    if (soft || dup_soft || (seen & ~allowed) || (seen & required) != required) return false;",
     "    if (soft || dup_soft || (seen & required) != required) return false;"),
    ("the app's size ceiling ignored", CORE, "        required = K_ID | K_KIND | K_SLUG | K_VERSION | K_SIZE | K_SHA | K_REL; max = app_max;",
     "        required = K_ID | K_KIND | K_SLUG | K_VERSION | K_SIZE | K_SHA | K_REL; max = theme_max;"),
    ("the firmware's size ceiling ignored", CORE, "        required = K_ID | K_KIND | K_VERSION | K_SIZE | K_SHA; max = fw_max;",
     "        required = K_ID | K_KIND | K_VERSION | K_SIZE | K_SHA; max = app_max;"),
    ("the same id twice accepted", CORE, "                    if (!strcmp(w->d[k].id, w->d[w->n].id)) goto bad;\n", ""),
    ("a fractional size accepted", CORE, "    if ((double)v != t->num) return false;\n", ""),
    ("a size past the store door accepted", CORE, "t->num > (double)max", "t->num > (double)max * 2"),
    ("uppercase sha accepted", CORE, "if (!((s[i] >= '0' && s[i] <= '9') || (s[i] >= 'a' && s[i] <= 'f'))) return false;\n    return true;",
     "if (!((s[i] >= '0' && s[i] <= '9') || (s[i] >= 'a' && s[i] <= 'f') || (s[i] >= 'A' && s[i] <= 'F'))) return false;\n    return true;"),
    ("an id alphabet loosened", CORE, "        if (!((c >= 'A' && c <= 'Z') || is_lower_digit(c) || c == '-' || c == '_')) return false;",
     "        if (c == ' ') return false;"),
    ("the NUL escape let through", CORE, " || has_nul_escape(body, len))\n        return false;", ")\n        return false;"),
    ("end:true loses to deliveries", CORE, "    if (end) {\n        memset(w, 0, sizeof *w);\n        return ORB_STUDIO_A_END;\n    }\n", ""),
    ("an unknown kind taken", CORE, "        o->takeable = false;", "        o->takeable = true;"),
    ("Retry-After uncapped", CORE, "    if (s > ORB_STUDIO_RA_CAP_S) s = ORB_STUDIO_RA_CAP_S;\n", ""),
    ("no jitter on Retry-After", CORE, "    return base + (uint32_t)((uint64_t)base * (rnd % 2001u) / 10000u);   /* + 0..20.00 % */", "    return base;"),
    ("absent Retry-After waits nothing", CORE, "uint32_t s = retry_after_s ? retry_after_s : ORB_STUDIO_RA_DEFAULT_S;", "uint32_t s = retry_after_s;"),
    ("401 not an unlink", CORE, "    if (transport_ok && status == 401) {", "    if (transport_ok && status == 4010) {"),
    ("429 counted as a failure", CORE, "if (transport_ok && (status == 429 || status == 503)) {", "if (transport_ok && status == 503) {"),
    ("5xx read as an answer", CORE, "status >= 500;", "status >= 600;"),
    ("the failure run never ends", CORE, "    if (sm->fails >= ORB_STUDIO_FAILS_END) {", "    if (sm->fails >= 100) {"),
    ("an answer keeps the run", CORE, "        sm->fails = 0;\n        return ORB_STUDIO_V_ANSWER;", "        return ORB_STUDIO_V_ANSWER;"),
    ("the idle timer runs during an update", CORE, "    if (sm->state == ORB_STUDIO_OFF || sm->updating) return false;\n    if (now_us - sm->idle_from_us",
     "    if (sm->state == ORB_STUDIO_OFF) return false;\n    if (now_us - sm->idle_from_us"),
    ("a delivery does not restart the timer", CORE, "    sm->idle_from_us = now_us;\n    if (sm->updating)", "    if (sm->updating)"),
    ("the pause counts as idle", CORE, "    if (now_us > sm->paused_us) sm->idle_from_us += now_us - sm->paused_us;  /* the pause is not idle */\n", ""),
    ("no poll jitter", CORE, "ORB_STUDIO_POLL_MS + rnd % (ORB_STUDIO_JITTER_MS + 1)", "ORB_STUDIO_POLL_MS"),
    ("a second start accepted", CORE, "    if (sm->state != ORB_STUDIO_OFF) return false;\n    const int why", "    const int why"),
    ("a broken fetch retried forever", CORE, "            sm->broken[i][0] = '\\0';          /* the second break: report it, forget it */\n            return false;",
     "            return true;"),
    ("one byte long accepted", CORE, "    if (dl->over || n > dl->want - dl->got) {", "    if (dl->over) {"),
    ("one byte short accepted", CORE, "if (dl->over || dl->got != dl->want ||", "if (dl->over ||"),
    ("a declared length ignored", CORE, "    if (content_len >= 0 && content_len != (int64_t)(dl->want - dl->from)) {", "    if (false) {"),
    ("the hash not compared", CORE, "            return \"the download was damaged\";\n    return NULL;", "            return NULL;\n    return NULL;"),
    ("a sentence not cut", CORE, "    char b[ORB_STUDIO_SENTENCE_MAX + 1];\n    size_t n = 0;\n    for (; s && *s && n < ORB_STUDIO_SENTENCE_MAX; s++) {",
     "    char b[400];\n    size_t n = 0;\n    for (; s && *s && n < 399; s++) {"),
    ("a control byte kept", CORE, "b[n++] = c < 0x20 || c == 0x7f ? ' ' :", "b[n++] = c == 0x7f ? ' ' :"),
    ("themes not cut to the cap", CORE, "        if (w->n + 100 + (app ? 41 : 0) + reserve > w->cap) break;\n", ""),
    # D54: the app is written only for a site that accepted the key, and its 41 bytes are
    # budgeted; both hold-ups of the rule get their own mutant.
    ("D54 app written without the accept", CORE,
     "        /* D54 (§0.18): the app rides only for a site that asked, and only in the slug grammar —\n"
     "         * a theme whose app is unknown or odd costs its `app`, never the item. */\n"
     "        const bool app = h->theme_app && orb_studio_slug_ok(t->app);",
     "        const bool app = orb_studio_slug_ok(t->app);"),
    ("D54 the old 100-byte budget kept with the accept", CORE,
     "        if (w->n + 100 + (app ? 41 : 0) + reserve > w->cap) break;",
     "        if (w->n + 100 + reserve > w->cap) break;"),
    ("telemetry sent when off", CORE, "    if (!t || !t->on) {", "    if (!t) {"),
    ("the first check-in too early", CORE, "return boot_us + HOUR_US + ", "return boot_us + "),
    ("no spread on the next check-in", CORE, "((int64_t)(rnd % 3601u) - 1800) * 1000000", "0"),
    ("the firmware offer fetchable without size or sha", CORE, "    u->fw_cable = !(cable_false && size_ok && sha_good);", "    u->fw_cable = !cable_false;"),
    ("17 app updates read", CORE, "if (q != ORB_JSON_OBJ || u->n >= ORB_STUDIO_UPD_MAX) return false;", "if (q != ORB_JSON_OBJ || u->n > ORB_STUDIO_UPD_MAX) return false;"),
    # glue
    ("the token logged", G, 'ESP_LOGI(TAG, "studio mode: in session");', 'ESP_LOGI(TAG, "studio mode: in session %s", s_link.token);'),
    ("the Authorization buffer kept", G, "    wipe(s_auth, sizeof s_auth);\n", ""),
    ("a session without a link", G, "    if (!orb_claim_link_get(&s_link)) { stop_for(ORB_STUDIO_END_UNLINKED); return; }\n", "    (void)orb_claim_link_get(&s_link);\n"),
    # bench v1.9.11: leaving Studio Mode from the menu must still log its end (orb_studio.c studio_task)
    ("the menu's leave logs no off line: the studio task's end-of-session transition guard gone", G,
     "        if (open) {\n            open = false;", "        if (false) {\n            open = false;"),
    ("the studio task forgets a session it opened, so no end is ever logged", G,
     "            open = true;                             /* a session is up: this task will say its end */\n", ""),
    ("Studio Mode on without a link", G, "if (!s_mu || s_setup || !s_task || !orb_studio_linked() || s_resetting) return false;", "if (!s_mu || s_setup || !s_task || s_resetting) return false;"),
    ("a check-in without a link", G, "!s_hooks.leased() || !orb_claim_link_get(&s_link)) {", "!s_hooks.leased()) {"),
    ("a refusal's body on the card", G, "    if (!d->is200) {                     /* a refusal's body never reaches the card */",
     "    if (false) {                     /* a refusal's body never reaches the card */"),
    ("a damaged download kept", G, "        if (*why) { dl_cancel(d); return DL_DAMAGED; }\n        return DL_OK;\n    }\n}\n\n/* ---- B8: the seed's fetch", "        if (*why) { return DL_DAMAGED; }\n        return DL_OK;\n    }\n}\n\n/* ---- B8: the seed's fetch"),
    ("the lane kept after a refused download", G, "    if (d->aup) orb_app_upload_cancel(&d->aup);\n    dl_release();", "    if (d->aup) orb_app_upload_cancel(&d->aup);"),
    ("filed before the hash", G, "*why = orb_studio_dl_verdict(&d->dl, digest, sha_hex);\n        if (*why) { dl_cancel(d); return DL_DAMAGED; }\n        return DL_OK;\n    }\n}\n\n/* ---- B8: the seed's fetch", "*why = NULL;\n        if (*why) { dl_cancel(d); return DL_DAMAGED; }\n        return DL_OK;\n    }\n}\n\n/* ---- B8: the seed's fetch"),
    ("401 does not unlink", G, "    s_pend_unlink = true;\n", ""),
    ("a failed step leaves the step showing", G, "const bool last = !ok || x == n;", "const bool last = x == n;"),
    ("the run goes on past a failure", G, "if (!update_app(&s_upd.a[i], i + 1, n)) break;", "(void)update_app(&s_upd.a[i], i + 1, n);"),
    ("the check-in writes NVS on the PSRAM stack", G, "        s_pend_resets = true;                          /* counted from this check-in on */",
     "        nvs_put_u8(ST_KEY_RESETS, 0);"),
    ("a kept client for the check-in", G, "orb_https_t *h = client_new(false);\n    if (!h) {\n",
     "orb_https_t *h = client_new(true);\n    if (!h) {\n"),
    ("an owed session on any boot", G, "s_rtc_owed == ST_OWED_MAGIC && esp_reset_reason() == ESP_RST_SW", "s_rtc_owed == ST_OWED_MAGIC"),
    ("R8 the setting skips the check-in again", G, "    const int64_t now = now_us();\n    /* Owner ruling R8",
     "    const int64_t now = now_us();\n    if (!s_checkin_on) { s_checkin_at = orb_studio_core_checkin_next(now, esp_random()); return; }\n    /* Owner ruling R8"),
    ("R8 the notice ignores the setting", G, "            if (s_checkin_on) orb_studio_core_notice(&s_cupd, s_notice, sizeof s_notice);",
     "            orb_studio_core_notice(&s_cupd, s_notice, sizeof s_notice);"),
    ("R8 off keeps the old notice", G, "    if (!on) {\n        lock();\n        s_notice[0] = '\\0';", "    if (0) {\n        lock();\n        s_notice[0] = '\\0';"),
    ("R1 a usage-data key is back", "main/net/orb_net.c", '"{\\"linked\\":%s,\\"checkin\\":%d,', '"{\\"linked\\":%s,\\"telemetry\\":1,\\"checkin\\":%d,'),
    ("the studio door starts a session", "main/net/orb_net.c", "    if (has_ck) orb_studio_set_checkin(ck == 1);\n",
     "    if (has_ck) orb_studio_set_checkin(ck == 1);\n    (void)orb_studio_start(false);\n"),
    ("a LAN door reaches the studio", "main/net/orb_net.c", "static esp_err_t h_app_upload(httpd_req_t *req)\n{\n",
     "static esp_err_t h_app_upload(httpd_req_t *req)\n{\n    orb_studio_stop();\n"),
    ("the radio task never erases", "main/net/orb_net.c", "            orb_studio_nvs_on_radio();    /* flash from this internal stack, never the studio task's */", ""),
    # SM: the site move
    ("SM the work move skips no grammar", CORE,
     "if (r == ORB_JSON_STR && !t.str_trunc && orb_studio_core_move_ok(t.str)) {\n                memcpy(w->move,",
     "if (r == ORB_JSON_STR && !t.str_trunc) {\n                memcpy(w->move,"),
    ("SM a move may name any site", CORE, "    return orb_claim_origin_ok(s, false);", "    return s && s[0];"),
    ("SM a broken move breaks the answer", CORE,
     "&& !t.str_trunc && orb_studio_core_move_ok(t.str)) {\n                memcpy(w->move, t.str, strlen(t.str) + 1);\n                w->has_move = true;\n            }",
     "&& !t.str_trunc) {\n                if (!orb_studio_core_move_ok(t.str)) goto bad;\n                memcpy(w->move, t.str, strlen(t.str) + 1);\n                w->has_move = true;\n            }"),
    ("SM a second move key is the last one", CORE,
     "            if (!once(&seen, 8) || !skip_value(&j, r)) goto bad;\n            if (r == ORB_JSON_STR && !t.str_trunc && orb_studio_core_move_ok(t.str)) {\n                memcpy(w->move",
     "            if ((skip_value(&j, r), seen |= 8, 0)) goto bad;\n            if (r == ORB_JSON_STR && !t.str_trunc && orb_studio_core_move_ok(t.str)) {\n                memcpy(w->move"),
    ("SM the move key is a stranger", CORE, '        } else if (key_is(&t, "move")) {\n            /* SM: site A\'s order to move;',
     '        } else if (0) {\n            /* SM: site A\'s order to move;'),
    ("SM the order is polled and dropped", G, "take_move(s_upd.has_move, s_upd.move);", ""),
    ("SM the ordered session lingers", G, "    if (orb_claim_link_state() != ORB_LINK_IDLE) stop_for(ORB_STUDIO_END_SITE);\n", ""),
    # BF35 (docs/specs/v192-fw-design.md §4): the holdings truth
    ("BF35 the check-in carries no themes", CORE,
     "    if (h->n_themes >= 0) {\n        put(&w, \",\\\"themes\\\":\");\n        put_themes(&w, h, 110 + reach_cost(h, true));\n    }\n", ""),
    ("BF35 a busy card answers with an empty theme list", CORE,
     "    if (h->n_themes >= 0) {\n        put(&w, \",\\\"themes\\\":\");\n        put_themes(&w, h, 110 + reach_cost(h, true));",
     "    {\n        put(&w, \",\\\"themes\\\":\");\n        put_themes(&w, h, 110 + reach_cost(h, true));"),
    ("BF35 the check-in's tail is not reserved against truncation", CORE,
     "put_themes(&w, h, 110 + reach_cost(h, true));", "put_themes(&w, h, 20 + reach_cost(h, true));"),
    ("BF35 an unanswered carry pays the debt", CORE,
     "    if (dirty && carried_fresh && answered) *dirty = false;\n", "    if (dirty) *dirty = false;\n"),
    ("BF35 the debt is never paid", CORE,
     "    if (dirty && carried_fresh && answered) *dirty = false;\n", ""),
    ("BF35 a store does not mark", G,
     "    orb_studio_core_holds_mark(&s_holds_dirty);   /* BF35: stored or store-refused, the next\n", ""),
    ("BF35 the report keeps the debt to itself", G,
     "    orb_studio_core_holds_fold(&s_holds_dirty, r->holds != NULL, v == ORB_STUDIO_V_ANSWER);\n", ""),
    ("BF35 the INFO line keeps a second reader", G,
     "    orb_info_holds_counted(h->n_themes, (uint32_t)h->n_apps);\n", ""),
    ("BF35 the check-in gathers apps only", G,
     "    holds_of(&hd, true);   /* BF35", "    holds_of(&hd, false);   /* BF35"),
    # v192 §5: the owed report journal.
    ("§5 the drop comes at the second failure", CORE,
     "return r->tries >= ORB_STUDIO_RPT_TRIES_MAX ? ORB_STUDIO_RPT_DROP",
     "return r->tries >= 2 ? ORB_STUDIO_RPT_DROP"),
    ("§5 a heard site leaves a capped record owed", CORE,
     "    if (heard) return ORB_STUDIO_RPT_CLEAR;\n",
     "    if (heard && r->tries < 3) return ORB_STUDIO_RPT_CLEAR;\n"),
    ("§5 the reader believes bytes past the tail", CORE,
     "    if (at != n || r->tries", "    if (at > n || r->tries"),
    ("§5 the writer believes tries past the drop", CORE,
     "r->outcome > 1 ||\n        r->tries > ORB_STUDIO_RPT_TRIES_MAX",
     "r->outcome > 1 ||\n        false"),
    ("§5 the report is posted before it is journaled", G,
     "    const bool owed = journal_wants(r) && journal_before(r, &rec);\n    const int n = orb_studio_core_report_body",
     "    const int n = orb_studio_core_report_body"),
    ("§5 a body that does not fit keeps no debt", G,
     "        if (owed) journal_degrade();     /* the outcome is lost",
     "        /* the outcome is lost"),
    ("§5 the boot load keeps a record it could not read", G,
     "if (orb_studio_core_rpt_rec_read(jr, jn, &rec) && orb_studio_linked()) {",
     "if (orb_studio_core_rpt_rec_read(jr, jn, &rec) || orb_studio_linked()) {"),
    ("§5 an unlinked orb still posts the owed report", G,
     "    if (!orb_studio_linked()) { journal_degrade(); return; }    /* unlinked", "    if (0) { journal_degrade(); return; }    /* unlinked"),
    ("§5 the check-in never resends", G,
     "        if (report_owed_over(h))\n            ESP_LOGI(TAG, \"check-in: owed report re-posted over the dial's own connection\");",
     "        /* the owed report stays home */"),
    # v192 §6 (ruling 5): the words file owns the sentence, the #define mirrors it, and the twin row
    # must see drift on either side.
    ("§6 the words file's sentence drifts from the mirror", WJ,
     '"orb.link.studio-on-15": {"text": "Studio Mode is on for 15 minutes; send a design now"}',
     '"orb.link.studio-on-15": {"text": "Studio Mode is on for 15 minutes; send a design now."}'),
    ("§6 the words file drops the sentence", WJ,
     '  "orb.link.studio-on-15": {"text": "Studio Mode is on for 15 minutes; send a design now"},\n',
     ""),
    ("§6 the mirror drifts from the words file", G,
     '#define ORB_STUDIO_LINK_NOTE "Studio Mode is on for 15 minutes; send a design now"',
     '#define ORB_STUDIO_LINK_NOTE "Studio Mode is on for 15 minutes. Send a design now"'),
     # ---- OM F1: the v1.9.3 wire contract's own rules -------------------------------------------------
     ("F1 a private address is not gated on the reader", CORE,
      '    if (!h->lan_ip || !orb_studio_core_private_ipv4(h->lan_ip)) return;',
      '    if (!h->lan_ip) return;'),
     ("F1 the session body drops fetch", CORE,
      '    if (h->fetch) put(&w, ",\\"fetch\\":[\\"app\\",\\"firmware\\",\\"licence\\",\\"approved\\"]");   /* OM F1, M1f, D53: session body only */',
      '    /* fetch left out */'),
     ("F1 the report writes declined without the flag", CORE,
      '        if (!r->work_ok && r->work_declined) put(&w, ",\\"declined\\":true");',
      '        if (!r->work_ok) put(&w, ",\\"declined\\":true");'),
     ("F1 the check-in's work member may repeat", CORE,
      '            if (!once(&seen, 16) || (r != ORB_JSON_TRUE && r != ORB_JSON_FALSE)) goto bad;',
      '            if (r != ORB_JSON_TRUE && r != ORB_JSON_FALSE) goto bad;'),
     ("F3 private-ipv4 accepts a leading zero", CORE,
      "        if (*p == '0' && is_digit(p[1])) return false;",
      "        if (0) return false;"),
     ("F3 private-ipv4 widens 172.16/12 to 172.0/8", CORE,
      '    if (v[0] == 172 && v[1] >= 16 && v[1] <= 31) return true;',
      '    if (v[0] == 172) return true;'),
     ("F3 private-ipv4 drops the 10/8 range", CORE,
      '    if (v[0] == 10) return true;',
      '    if (v[0] == 11) return true;'),
     ("F3 private-ipv4 drops link-local", CORE,
      '    if (v[0] == 169 && v[1] == 254) return true;',
      '    if (0) return true;'),
    # OM F3: fetch and confirm (docs/specs/om-fw-design.md §4); D53 re-anchored
    ("F-D1 an app item installs without a question", G,
     'const orb_confirm_t a = orb_studio_core_work_approved(dv) ? ORB_CONFIRM_YES\n                                                              : orb_confirm_ask(title, body, ORB_CONFIRM_WAIT_MS);',
     'const orb_confirm_t a = ORB_CONFIRM_YES;'),
    ("F-D1 a firmware item stages without a question", G,
     'const orb_confirm_t a = orb_confirm_ask(wft, body, ORB_CONFIRM_WAIT_MS);',
     'const orb_confirm_t a = ORB_CONFIRM_YES;'),
    ("F-D2 an app item fetches before asking the order", G,
     '        if (vo != ORB_VER_NEWER) {\n            (void)work_report(dv->id, false, orb_studio_core_word("orb.link.work-app-not-newer"), false);', 'if (0) {'),
    ("D53 an approved item for the version already here is not read as done", G,
     '        if (vo == ORB_VER_IDENTICAL) {\n            orb_studio_core_holds_mark(&s_holds_dirty);',
     '        if (0) {\n            orb_studio_core_holds_mark(&s_holds_dirty);'),
    ("D53 the approved app asks the question and the unapproved one skips it", G,
     'const orb_confirm_t a = orb_studio_core_work_approved(dv) ? ORB_CONFIRM_YES\n                                                              : orb_confirm_ask(title, body, ORB_CONFIRM_WAIT_MS);',
     'const orb_confirm_t a = orb_studio_core_work_approved(dv) ? orb_confirm_ask(title, body, ORB_CONFIRM_WAIT_MS)\n                                                              : ORB_CONFIRM_YES;'),
    ("F-D2 a firmware item fetches before asking the order", G,
     '    if (vo != ORB_VER_NEWER) {\n        (void)work_report(dv->id, false, orb_studio_core_word("orb.link.work-not-newer"), false);', 'if (0) {'),
    # D53 (docs/specs/v1916-approve-2-glue.md §5): the four points the approval changes
    ("D53 (a) an approved app skips the staged header's slug, version and caps", G,
     'const int hc = staged_caps(d.aup, dv->slug, installed ? installed->version : NULL, hver, sizeof hver,\n                               caps, sizeof caps);',
     'const int hc = orb_studio_core_work_approved(dv) ? ST_HDR_OK : staged_caps(d.aup, dv->slug, '
     'installed ? installed->version : NULL, hver, sizeof hver,\n'
     '                               caps, sizeof caps);'),
    ("D53 (b) the approved firmware's restart is armed before the notice is shown", G,
     '    const orb_confirm_t n = orb_confirm_ask(orb_studio_core_word("orb.link.fw-notice-title"),',
     '(void)orb_jobs_reboot_soon("site firmware update");\n    const orb_confirm_t n = orb_confirm_ask(orb_studio_core_word("orb.link.fw-notice-title"),'),
    ("D53 (c) a declined notice leaves the firmware staged (no take-back)", G,
     '    if (unstage_fw() != ESP_OK) {',
     'if (notice != ORB_STUDIO_NOTICE_DECLINE && unstage_fw() != ESP_OK) {'),
    ("D53 (d) fetch_firmware ignores hold: the approved path reports and restarts before the notice", G,
     '    if (ok && hold) return FW_STAGED;', 'if (ok) return FW_STAGED;'),
    ("D53 hold inverted: the prompt road reports, the approved road waits for nothing", G,
     '    if (ok && hold) return FW_STAGED;', 'if (ok && !hold) return FW_STAGED;'),
    ("D53 the approved firmware fetches under a card that already holds the glass", G,
     '    if (orb_confirm_would_busy()) {', 'if (0) {   /* mutant */'),
    ("F3 a work result reports under the delivery key", G,
     '.work_id = id, .work_ok = ok',
     '.dl_id = id, .work_ok = ok'),
    ("F5 the reboot is asked for before the finish is known", G,
     '    if (ok) {\n        ESP_LOGI(TAG, "firmware %s staged from the site; the orb restarts into it", ver);\n        (void)orb_jobs_reboot_soon("site firmware update");   /* F5: only ever after a good finish */\n    }',
     '    (void)orb_jobs_reboot_soon("site firmware update");\n    if (ok) {\n        ESP_LOGI(TAG, "firmware %s staged from the site; the orb restarts into it", ver);\n    }'),
    ("F3 the firmware fetch leaves the card unbudgeted", G,
     '    orb_io_heavy_begin();\n    const char *sentence = NULL;',
     '    const char *sentence = NULL;'),
    ("B2-1 the apps' restart armed even when the firmware's restart takes them", G,
     '    if (fw_staged) {\n        ESP_LOGI(TAG, "the updated apps load with the new firmware\'s restart; the session goes on after it");\n        return;\n    }\n',
     ''),
    ("B2-1 the apps' restart armed inside the app run again, before the firmware", G,
     '    const char *owed[1];\n    return orb_app_install_owed(owed, 1) > 0;\n}',
     '    const char *owed[1];\n    if (orb_app_install_owed(owed, 1) > 0) (void)orb_jobs_reboot_soon("site app update");\n    return orb_app_install_owed(owed, 1) > 0;\n}'),
    ("B2-2 a busy firmware download is a refusal again", G,
     '            else if (c.ok && (c.status == 429 || c.status == 503))\n                busy = true;                          /* not a 200: fw_sink fed the ladder nothing */\n',
     ''),
    ("B2-2 a busy firmware download waits without bound", CORE,
     '    if (tries_done < 1 || tries_done >= ORB_STUDIO_DL_BUSY_TRIES) return 0;   /* tries spent */\n', ''),
    ("B2-4 the pill counts only the apps again", G,
     '    s_step_n = n ? n + s_step_more : 0;', '    s_step_n = n;'),
    ("F-D5 work wakes a session past the setting", G,
     'if (s_checkin_on && s_cupd.work && !session_on()) {',
     'if (s_cupd.work && !session_on()) {'),
    ("F3 a fetchable firmware offer never prompts", G,
     '    const bool fw_now = s_upd.fw && !s_upd.fw_cable;   /* OM F3: a firmware the orb can fetch */',
     '    const bool fw_now = false;'),
    ("F3 a glass word is dropped from the C table", CORE,
     '{ "orb.link.work-gone",        "The site no longer offers that." },',
     ''),
    ("F-D6 the gather offers no address and no fetch kinds", G,
     '    h->lan_ip = orb_net_sta_ip();                   /* OM F3 (F-D6): the builder gates it private */\n    h->fetch = true;                                /* this orb fetches app and firmware work too */',
     ''),
    # review F2/F4: the lifted glue, driven
    ("F2 the length announcement is fed to the ladder", G,
     "    if (!buf) {                     /* each try's announcement: that try's status decides */",
     "    if (0) {"),
    ("F2 a refusal's body reaches the ladder", G,
     "    if (!f->is200) {                /* a refusal's body never reaches the ladder */", "    if (0) {"),
    ("F2 a wrong announced length is fed anyway", G, "    if (f->declared_bad) return false;\n", ""),
    ("F4 the container's slug is not checked", G,
     " || strcmp(hd.slug, slug) != 0) return ST_HDR_OTHER_APP;", ") return ST_HDR_OTHER_APP;"),
    ("F4 the container's version is not ordered", G,
     "    if (have && orb_version_order(have, hd.version) != ORB_VER_NEWER) return ST_HDR_NOT_NEWER;\n", ""),
    ("F4 the glass shows the site's label", G,
     '"APPNAME", dv->slug, "VERSION", hver, "{caps}", caps);', '"APPNAME", dv->slug, "VERSION", dv->version, "{caps}", caps);'),
    ("F4 update_app files a refused container", G,
     "            if (hc != ST_HDR_OK) {\n                dl_cancel(&d);", "            if (0) {\n                dl_cancel(&d);"),
    # Bronze, v1.9.7, 2026-11-28: the two bugs of the first Studio update, planted back
    ("hop: fw_sink feeds the stager on the studio task's PSRAM stack", G,
     "    if (stage_feed(f->st, buf, len) != ESP_OK)", "    if (orb_ota_stage_feed(f->st, buf, len) != ESP_OK)"),
    ("hop: the finish runs on the studio task", G,
     "        else if (stage_finish(st) == ESP_OK)", "        else if (orb_ota_stage_finish(st) == ESP_OK)"),
    ("hop: the fetch never gives the jobs worker back", G,
     "        hop_close();                                  /* the worker is the shell's again */\n", ""),
    ("F4 the staged header is read through a second handle of the open scratch", G,
     "    if (orb_app_upload_head(up, hdr, sizeof hdr) != ESP_OK) return ST_HDR_UNREADABLE;\n",
     "    (void)up;\n    FILE *f = fopen(\"/sd/apps/upload.part\", \"rb\");\n"
     "    const size_t got = f ? fread(hdr, 1, sizeof hdr, f) : 0;\n    if (f) fclose(f);\n"
     "    if (got != sizeof hdr) return ST_HDR_UNREADABLE;\n"),
    ("V16 the staging line's slug allow-list is cut out", CORE,
     '    if (orb_studio_core_seed_app_index(slug) < 0) return "bad-app";'
     '    /* the allow-list is on the slug */\n', ""),
    ("V16 an entry may carry more themes than the seed holds", CORE,
     "                if (q != ORB_JSON_OBJ || a->n_themes >= ORB_STUDIO_SEED_THEMES_MAX)"
     " return false;", "                if (q != ORB_JSON_OBJ) return false;"),
    ("V16 the clock entry and the pair need not agree on a theme", CORE,
     "    if (s->theme != (clk->n_themes > 0)) return false;\n", ""),
    ("V16 a removed row is kept as if the card held it newer", CORE,
     "                if (kept) kept[i] = ORB_STUDIO_SEED_KEPT_REMOVED;",
     "                if (kept) kept[i] = ORB_STUDIO_SEED_KEPT_NEWER;"),
    ("V16 a theme the mark says is done is offered again", CORE,
     "            if (mark & ORB_STUDIO_SEED_MK_THEME(b, k)) continue;\n", ""),
    # v1916-seed-3: the cable's SEEDAPP lines and the order that carries them
    ("V16 cable a SEED that found the owner's clock leaves the staged apps behind", G,
     "    s_commit_apps = s_seed_stage;                        /* what this SEED commits, and nothing after it */\n"
     "    memset(&s_seed_stage, 0, sizeof s_seed_stage);\n", ""),
    ("V16 cable SEEDAPP writes flash", G,
     '    if (orb_studio_core_seedapp_line(operand, &s_seed_stage)) return "SEEDAPP-NAK bad-app";\n    return "SEEDAPP-ACK";',
     '    if (orb_studio_core_seedapp_line(operand, &s_order_apps)) return "SEEDAPP-NAK bad-app";\n'
     '    (void)order_put(&s_order, &s_order_apps);\n    return "SEEDAPP-ACK";'),
    ("V16 cable order_put commits before the apps record is written", G,
     "    if (e == ESP_OK) {\n        e = an ? nvs_set_blob(h, ORB_STUDIO_ORDER_APPS_KEY, s_apps_rec, an)",
     "    if (e == ESP_OK) e = nvs_commit(h);\n    if (e == ESP_OK) {\n"
     "        e = an ? nvs_set_blob(h, ORB_STUDIO_ORDER_APPS_KEY, s_apps_rec, an)"),
    # D53 (app-platform-plan §0.17): the reader's approved key and the notice verdict
    ("D53 the reader takes any non-false approved value as the approval", CORE,
     "            o->approved = first && r == ORB_JSON_TRUE;",
     "            o->approved = first && r != ORB_JSON_FALSE;"),
    ("D53 the notice reads a TIMEOUT as a deferral", CORE,
     "    if (answer == 1 || answer == 3) return ORB_STUDIO_NOTICE_GO;",
     "    if (answer == 1) return ORB_STUDIO_NOTICE_GO;"),
]


# ---- review fixes F2, F4: the glue's fetch and app work, lifted and driven ------------------------
#
# orb_studio.c is ESP-IDF glue and never host-compiled whole, so the four pieces these fixes live
# in are LIFTED verbatim out of it (dying by name if one moves): fw_sink and its context,
# fetch_firmware, the staged-header reader (staged_caps / staged_word), run_app_work and
# update_app. They compile against the REAL stager (host_ota_stage_test.py's RAM-flash shims),
# the real core (its words), the real .orbapp reader, and scripted stand-ins for the rest: an
# orb_https that announces (NULL, Content-Length) and then streams 1 KB pieces exactly as
# orb_https.c's get_once does, a card scratch on a temp file, an installer that records.

sys.path.insert(0, HERE)
import host_ota_stage_test as ots   # noqa: E402  (the stager's shims and image maker)
import orbapp                       # noqa: E402  (the one writer of .orbapp containers)

GLUE_PRE = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "esp_err.h"
#include "esp_log.h"
#include "orb_ota_stage.h"
#include "orb_studio_core.h"
#include "orb_version.h"
#include "app/orb_app_manifest.h"
#include <pthread.h>
#include <semaphore.h>
#include <unistd.h>

static const char *TAG = "orb_studio";

/* ---- FreeRTOS and the jobs worker, on threads. main() is the studio task: its stack is PSRAM
 * (g_psram_stack, which the stager's flash shims count against); a posted job runs on a thread
 * of its own, the jobs worker's internal stack. g_jobs: 0 = idle, 1 = held by another job (post
 * refused, busy), 2 = never started (post refused, not busy). Time is a counter vTaskDelay
 * advances, so a wait for the worker costs no real time. */
extern __thread int g_psram_stack;
extern int g_frozen_on_psram;
typedef sem_t *SemaphoreHandle_t;
static int g_sems;                    /* live semaphores: the hop gives back what it made */
#define portMAX_DELAY 0xffffffffu
#define pdMS_TO_TICKS(ms) (ms)
static SemaphoreHandle_t xSemaphoreCreateBinary(void) { sem_t *b = malloc(sizeof *b); sem_init(b, 0, 0); g_sems++; return b; }
static void vSemaphoreDelete(SemaphoreHandle_t s) { sem_destroy(s); free(s); g_sems--; }
static int xSemaphoreGive(SemaphoreHandle_t s) { sem_post(s); return 1; }
static int xSemaphoreTake(SemaphoreHandle_t s, uint32_t w) { return w ? (sem_wait(s), 1) : sem_trywait(s) == 0; }
static int64_t g_now;
static int64_t now_us(void) { return g_now; }
static void vTaskDelay(uint32_t ms) { g_now += (int64_t)ms * 1000; usleep(200); }   /* the worker thread runs */
static int g_jobs, g_jobs_posted;
static volatile int g_job_running;
typedef void (*orb_job_fn)(void *arg);
typedef struct { orb_job_fn fn; void *arg; } job_run_t;
static void *job_thread(void *p)
{
    job_run_t *j = p;
    j->fn(j->arg);                    /* g_psram_stack is 0 here: an internal stack */
    __atomic_store_n(&g_job_running, 0, __ATOMIC_SEQ_CST);
    free(j);
    return NULL;
}
static esp_err_t orb_jobs_post(orb_job_fn fn, void *arg, size_t len)
{
    (void)len;
    if (g_jobs || g_job_running) return ESP_ERR_INVALID_STATE;
    job_run_t *j = malloc(sizeof *j);
    j->fn = fn; j->arg = arg;
    g_job_running = 1; g_jobs_posted++;
    pthread_t t;
    pthread_create(&t, NULL, job_thread, j);
    pthread_detach(t);
    return ESP_OK;
}
static bool orb_jobs_busy(void) { return g_jobs == 1 || g_job_running; }
void orb_studio_core_holds_mark(bool *dirty);
static bool s_holds_dirty;

/* ---- the https surface: one scripted response ---- */
typedef struct orb_https orb_https_t;
typedef bool (*orb_https_sink_fn)(const char *buf, size_t len, void *ctx);
typedef enum { ORB_HTTPS_GET = 0, ORB_HTTPS_POST } orb_https_method_t;
typedef struct { bool ok; int status; uint32_t ra; } call_t;
static orb_https_t *s_cli;
static int g_status = 200;
static long g_announce = -1;          /* Content-Length the server says; -1: none */
static const unsigned char *g_body; static size_t g_body_n;
static size_t g_sunk;                 /* body bytes the sink took */
/* v1.9.10: a scripted run of statuses, one per call (the last repeats), and its Retry-After;
 * and the ordered events the flow checks read (every harness appends, only the flow prints). */
static int g_seq[8], g_seq_n, g_calls; static uint32_t g_ra;
static char g_ev[4096];
static void ev(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
#include <stdarg.h>
static void ev(const char *fmt, ...)
{
    const size_t n = strlen(g_ev);
    if (n + 2 >= sizeof g_ev) return;
    if (n) strcat(g_ev, "|");
    va_list ap; va_start(ap, fmt);
    vsnprintf(g_ev + strlen(g_ev), sizeof g_ev - strlen(g_ev), fmt, ap);
    va_end(ap);
}
static void (*g_on_get)(const char *path);
static void seq_parse(const char *t)
{
    g_seq_n = 0;
    for (char *e; *t && g_seq_n < 8; t = *e ? e + 1 : e) { g_seq[g_seq_n++] = (int)strtol(t, &e, 10); if (e == t) break; }
}
int orb_https_status(const orb_https_t *h) { (void)h; return g_status; }
static bool g_would_busy;                                    /* D53: another card on the glass */
static call_t call(orb_https_t *h, orb_https_method_t m, const char *path, const char *body, int blen,
                   orb_https_sink_fn sink, void *ctx)
{
    (void)h; (void)m; (void)path; (void)body; (void)blen;
    if (g_seq_n) g_status = g_seq[g_calls < g_seq_n ? g_calls : g_seq_n - 1];
    g_calls++;
    if (g_on_get) g_on_get(path);
    call_t c = { .ok = true, .status = g_status, .ra = g_ra };
    g_sunk = 0;
    if (g_announce > 0 && !sink(NULL, (size_t)g_announce, ctx)) return c;   /* orb_https.c: then no body */
    for (size_t off = 0; off < g_body_n; ) {
        const size_t n = g_body_n - off < 1024 ? g_body_n - off : 1024;
        static char piece[1024];
        memcpy(piece, g_body + off, n);
        if (!sink(piece, n, ctx)) break;
        g_sunk += n;
        off += n;
    }
    return c;
}
static bool g_session = true;
static bool session_on(void) { return g_session; }
static void orb_io_heavy_begin(void) {}
static void orb_io_heavy_end(void) {}
static int g_reboots;
static esp_err_t orb_jobs_reboot_soon(const char *why) { ev("reboot(%s)", why); g_reboots++; return ESP_OK; }
static int g_naps; static uint64_t g_nap_ms;
static bool nap(uint32_t ms) { g_naps++; g_nap_ms += ms; ev("nap(%u)", (unsigned)ms); return g_session; }
static uint32_t esp_random(void) { return 0; }
#define P_APP      "/api/orb/v1/app/"
#define P_FIRMWARE "/api/orb/v1/firmware/"
#define ST_CARD_SPARE   (64u * 1024u)

/* ---- the report the site would read ---- */
static int g_rep_n; static bool g_rep_ok; static char g_rep_why[256];
static bool work_report(const char *id, bool ok, const char *sentence, bool declined)
{
    (void)id;
    ev("workrep(%s,%s)", ok ? "ok" : "fail", declined ? "declined" : "-");
    g_rep_n++; g_rep_ok = ok;
    snprintf(g_rep_why, sizeof g_rep_why, "%s", ok ? "-" : (sentence ? sentence : "(null)"));
    return true;
}
static void set_step(int x, int n) { (void)x; (void)n; }
static void holds_of(orb_studio_holds_t *h, bool t) { (void)t; memset(h, 0, sizeof *h); h->n_themes = -1; }
static int report(const orb_studio_report_t *r)
{
    if (r->has_declined) ev("declined");
    if (r->app_slug) {
        g_rep_n++; g_rep_ok = r->app_ok;
        snprintf(g_rep_why, sizeof g_rep_why, "%s", r->app_ok ? "-" : (r->app_sentence ? r->app_sentence : "(null)"));
    }
    return ORB_STUDIO_V_ANSWER;
}

/* ---- the app side: the registry, the card scratch, the door, the installer ---- */
struct orb_app { char slug[32]; char version[32]; };   /* orb_svc.h names the type; the registry row, reduced */
static orb_app_t g_inst; static bool g_have;
static const orb_app_t *orb_app_find_slug(const char *slug) { return g_have && !strcmp(slug, g_inst.slug) ? &g_inst : NULL; }
static size_t orb_app_count(void) { return 1; }
#define ORB_APP_CAP 24
/* M1f: the licence store, shimmed: every item licence is kept and good (host_licence_test.py
 * holds the real rules), and the settle that follows a change is the glue's, not this flow's. */
#define ORB_LIC_SLUG_MAX 31
typedef enum { ORB_LIC_OK = 0, ORB_LIC_MALFORMED } orb_lic_result_t;
typedef enum { ORB_LIC_RUN = 0, ORB_LIC_BAD = 3 } orb_lic_rule_t;
enum { ORB_LIC_FORM_SENTENCE = 1 };
static orb_lic_result_t orb_lic_store_put(const char *t, size_t n, char *slug, orb_lic_rule_t *why)
{ (void)t; (void)n; snprintf(slug, ORB_LIC_SLUG_MAX + 1, "%s", g_inst.slug); *why = ORB_LIC_RUN; return ORB_LIC_OK; }
static const char *orb_lic_word(const char *k) { (void)k; return "licence word"; }
static const char *orb_lic_rule_word(orb_lic_rule_t r, int f) { (void)r; (void)f; return "licence rule"; }
static void licences_settle(void) {}
static uint32_t free_kb(void) { return 1u << 20; }
static bool work_asked(const char *id) { (void)id; return false; }
static void input_router_page_activity(void *a, bool b) { (void)a; (void)b; }
enum { DL_OK = 0, DL_DAMAGED, DL_BROKE, DL_GONE, DL_CARD, DL_END, DL_BUSY };
typedef struct { int open; } orb_app_up_t;
typedef struct { orb_app_up_t *aup; } dl_ctx_t;
static orb_app_up_t g_up;
static char g_scratch[512], g_src[512];
static int g_downloads, g_cancels, g_filed, g_installs;
int mbedtls_sha256(const unsigned char *d, size_t n, unsigned char md[32], int is224);   /* platform.c */
static char g_want_sha[80];                      /* D53: the hash the line says the item named */
static int download(const char *path, uint32_t size, const char *sha, bool theme, dl_ctx_t *d, const char **why)
{
    (void)path; (void)size; (void)theme;
    *why = NULL;
    FILE *in = fopen(g_src, "rb"), *out = fopen(g_scratch, "wb");
    if (!in || !out) { if (in) fclose(in); if (out) fclose(out); *why = "harness"; return DL_DAMAGED; }
    char b[4096]; size_t n;
    while ((n = fread(b, 1, sizeof b, in)) > 0) fwrite(b, 1, n, out);
    fclose(in); fclose(out);
    if (sha && sha[0]) {                         /* the real download checks the scratch against */
        static unsigned char dbuf[1 << 17];      /* the hash the item named, at the very end    */
        FILE *h = fopen(g_scratch, "rb");
        const size_t hn = h ? fread(dbuf, 1, sizeof dbuf, h) : 0;
        if (h) fclose(h);
        unsigned char dg[32];
        char hx[80];
        mbedtls_sha256(dbuf, hn, dg, 0);
        for (int i = 0; i < 32; i++) sprintf(hx + 2 * i, "%02x", dg[i]);
        if (strcmp(hx, sha)) { remove(g_scratch); g_downloads++; return DL_DAMAGED; }
    }
    g_up.open = 1; d->aup = &g_up;
    g_downloads++;
    if (g_on_get) g_on_get(path);
    return DL_OK;
}
static void dl_release(void) {}
static void dl_cancel(dl_ctx_t *d) { d->aup = NULL; g_up.open = 0; remove(g_scratch); g_cancels++; }
static void orb_sd_lock(void) {}
static void orb_sd_unlock(void) {}
/* FatFs (FF_FS_LOCK 0, no IMMEDIATE_FSYNC): the scratch's size reaches its directory entry only
 * at f_sync/f_close, so a second handle opened while the door still writes it reads the 0 B its
 * O_TRUNC create left. Modelled: the scratch path opens an empty file while the upload is open. */
static char g_empty[512];
static FILE *shim_fopen(const char *p, const char *m)
{
    if (strcmp(p, "/sd/apps/upload.part")) return fopen(p, m);
    return fopen(g_up.open ? g_empty : g_scratch, m);
}
static int g_heads;
static esp_err_t orb_app_upload_head(orb_app_up_t *u, void *buf, size_t n)
{
    if (!u || u != &g_up || !u->open) return ESP_ERR_INVALID_STATE;
    g_heads++;
    FILE *f = fopen(g_scratch, "rb");            /* synced through the door's own handle */
    const size_t got = f ? fread(buf, 1, n, f) : 0;
    if (f) fclose(f);
    return got == n ? ESP_OK : ESP_ERR_INVALID_SIZE;
}
#define ORB_APP_UPLOAD_KEPT 0x7001
static esp_err_t orb_app_upload_end(orb_app_up_t **u, bool ow, const char **door)
{
    (void)ow; (void)door;
    if (!*u || !(*u)->open) return ESP_FAIL;
    (*u)->open = 0; g_filed++;
    return ESP_OK;
}
static char g_inst_stem[32];
static bool g_install_fail;                      /* D53: the installer's own refusal, scripted */
static esp_err_t orb_app_install_post(const char *slug, bool a, void *b, int c)
{
    (void)a; (void)b; (void)c;
    snprintf(g_inst_stem, sizeof g_inst_stem, "%s", slug);
    g_installs++;
    ev("install(%s)", slug);
    if (g_install_fail) return ESP_ERR_INVALID_STATE;
    return ESP_OK;
}
static void job_wait(void) {}
static const char *orb_app_install_try_error(void) { return ""; }
static const char *orb_app_install_try_stem(void) { return g_inst_stem; }
static const char *orb_app_install_try_why(void) { return ""; }

/* ---- the glass ---- */
#define ORB_CONFIRM_WAIT_MS 60000
#define ORB_CONFIRM_BODY_MAX 160
typedef enum { ORB_CONFIRM_YES = 1, ORB_CONFIRM_NO, ORB_CONFIRM_TIMEOUT, ORB_CONFIRM_BUSY, ORB_CONFIRM_BAD } orb_confirm_t;
static char g_glass[256]; static int g_glass_n;
static orb_confirm_t g_answer = ORB_CONFIRM_YES;   /* what the knob says (flow lines script it) */
static orb_confirm_t g_notice_answer = ORB_CONFIRM_TIMEOUT;   /* D53: the notice, scripted apart */
/* The real card's refusal of words it cannot show (orb_confirm_core_ask's ascii_ok): a title
 * over 15 or a body over 160 never reaches the knob, and the glue answers what orb_confirm.c
 * answers a malformed ask (MALFORMED_ANSWER, read out of that file by the build). */
static orb_confirm_t orb_confirm_ask_glue(const char *t, const char *b, uint32_t w)
{
    (void)w; g_glass_n++;
    snprintf(g_glass, sizeof g_glass, "%s", b);
    if (!t || !*t || strlen(t) > 15 || !b || !*b || strlen(b) > 160) { ev("ask-refused(%s)", t ? t : "-"); return MALFORMED_ANSWER; }
    /* D53: the approved firmware's restart notice is the one card on this road that the owner
     * does not answer — it warns. It is scripted apart from the question (a run can say no to
     * a question it is never asked and yes to the notice), and its event names it. */
    if (!strcmp(t, "Firmware update")) { ev("notice"); return g_notice_answer; }
    ev("ask(%s)", t);
    return g_answer;
}
static bool orb_confirm_would_busy(void) { return g_would_busy; }
static void work_not_answered(const orb_studio_delivery_t *dv) { (void)dv; ev("unanswered"); }
#define orb_confirm_ask orb_confirm_ask_glue
#define fopen(p, m) shim_fopen(p, m)
/* ---- the lifted glue follows ---- */
"""

GLUE_POST = r"""
#undef fopen
extern int g_boot_set;
extern uint8_t g_slot[];
static void reset(void)
{
    memset(g_slot, 0xA5, 4096);                 /* a stale slot: any byte fed shows here */
    g_rep_n = 0; g_rep_ok = false; g_rep_why[0] = 0; g_reboots = 0; g_boot_set = 0;
    g_downloads = g_cancels = g_filed = g_installs = 0; g_glass[0] = 0; g_glass_n = 0; g_inst_stem[0] = 0;
    g_frozen_on_psram = 0; g_jobs = 0; g_jobs_posted = 0; g_heads = 0; g_sunk = 0;
    g_seq_n = 0; g_calls = 0; g_ra = 0; g_ev[0] = 0; g_naps = 0; g_nap_ms = 0; g_answer = ORB_CONFIRM_YES;
    g_status = 200; g_session = true;
    g_notice_answer = ORB_CONFIRM_TIMEOUT; g_would_busy = false;                   /* D53 */
    g_want_sha[0] = 0; g_install_fail = false;
}
int main(void)
{
    char line[1024];
    setvbuf(stdout, NULL, _IOLBF, 0);
    snprintf(g_scratch, sizeof g_scratch, "%s/upload.part", getenv("GLUE_DIR"));
    snprintf(g_empty, sizeof g_empty, "%s/empty.part", getenv("GLUE_DIR"));
    fclose(fopen(g_empty, "wb"));
    g_psram_stack = 1;                          /* this thread is the studio task */
    static unsigned char img[1 << 17];
    while (fgets(line, sizeof line, stdin)) {
        char kind[8];
        reset();
        if (sscanf(line, "%7s", kind) != 1) continue;
        if (!strcmp(kind, "fw")) {
            /* fw <status[,status...]> <announce|-1> <image> <offered size> <ver> <sha> [jobs state] [retry-after s] */
            char path[512], ver[40], sha[80], sts[64]; int st; long ann; unsigned long size; int jobs = 0; unsigned ra = 0; int hold = 0;
            if (sscanf(line, "fw %63s %ld %511s %lu %39s %79s %d %u %d", sts, &ann, path, &size, ver, sha, &jobs, &ra, &hold) < 6) { printf("BADLINE\n"); continue; }
            seq_parse(sts); st = g_seq[0]; g_ra = ra;
            FILE *f = fopen(path, "rb");
            g_body_n = f ? fread(img, 1, sizeof img, f) : 0;
            if (f) fclose(f);
            g_body = img; g_status = st; g_announce = ann;
            g_jobs = jobs;
            const int ok = (int)fetch_firmware(ver, (uint32_t)size, sha, "w1", hold != 0);
            g_jobs = 0;
            /* the worker thread clears its running flag just after its last answer: let it land
             * (bounded, 1 s) so the "worker free again" column reads the hop, not the race */
            for (int w = 0; w < 5000 && __atomic_load_n(&g_job_running, __ATOMIC_SEQ_CST); w++) usleep(200);
            printf("FW\t%d\t%d\t%d\t%s\t%d\t%d\t%zu\t%d\t%02x\t%d\t%d\t%d\t%llu\t%d\n", ok, g_rep_n, g_rep_ok, g_rep_why, g_reboots, g_boot_set,
                   g_sunk, (int)orb_ota_stage_busy(), g_slot[0], g_frozen_on_psram, (int)orb_jobs_busy() + g_sems,
                   g_naps, (unsigned long long)g_nap_ms, g_calls);
        } else {
            /* app <work|update> <container> <item slug> <item version> <installed version|->
             *    [<sha the item names|-> <approved 0|1> <glass busy 0|1> <installer refuses 0|1>] */
            char mode[8], path[512], slug[40], ver[40], have[40], bsha[80] = "-";
            int appr = 0, busy = 0, instfail = 0;
            if (sscanf(line, "app %7s %511s %39s %39s %39s %79s %d %d %d", mode, path, slug, ver, have,
                       bsha, &appr, &busy, &instfail) < 5) { printf("BADLINE\n"); continue; }
            snprintf(g_src, sizeof g_src, "%s", path);
            if (strcmp(bsha, "-")) snprintf(g_want_sha, sizeof g_want_sha, "%s", bsha);
            g_would_busy = busy != 0; g_install_fail = instfail != 0;
            g_have = strcmp(have, "-") != 0;
            snprintf(g_inst.slug, sizeof g_inst.slug, "%s", slug);
            snprintf(g_inst.version, sizeof g_inst.version, "%s", have);
            bool ret;
            if (!strcmp(mode, "work")) {
                orb_studio_delivery_t dv;
                memset(&dv, 0, sizeof dv);
                snprintf(dv.id, sizeof dv.id, "w1");
                snprintf(dv.slug, sizeof dv.slug, "%s", slug);
                snprintf(dv.version, sizeof dv.version, "%s", ver);
                snprintf(dv.release, sizeof dv.release, "rel1");
                dv.size = 1000;
                dv.approved = appr != 0;                                        /* D53 */
                if (g_want_sha[0]) snprintf(dv.sha256, sizeof dv.sha256, "%s", g_want_sha);
                ret = run_app_work(&dv);
            } else {
                orb_studio_app_upd_t a;
                memset(&a, 0, sizeof a);
                snprintf(a.id, sizeof a.id, "u1");
                snprintf(a.slug, sizeof a.slug, "%s", slug);
                snprintf(a.version, sizeof a.version, "%s", ver);
                a.size = 1000;
                ret = update_app(&a, 1, 1);
            }
            printf("APP\t%d\t%d\t%d\t%s\t%d\t%d\t%d\t%d\t%s\t%d\t%s\n", ret, g_rep_n, g_rep_ok, g_rep_why, g_downloads,
                   g_cancels, g_filed, g_installs, g_glass_n ? g_glass : "-", g_heads,
                   g_ev[0] ? g_ev : "-");                   /* D53: the events */
        }
    }
    return 0;
}
"""


def _lift_fn(src, sig):
    """The function whose definition starts with sig, braces matched; '' if absent."""
    i = src.find(sig)
    if i < 0:
        return ""
    j = src.find("{", i)
    depth, k = 1, j + 1
    while k < len(src) and depth:
        depth += {"{": 1, "}": -1}.get(src[k], 0)
        k += 1
    return src[i:k] + "\n"


def glue_lift(glue, extra=()):
    """The verbatim pieces, in file order; None (with the missing name) if any moved. extra:
    more lifted texts (the flow's functions) placed among them by file order."""
    parts = []
    m = re.search(r"typedef struct \{\s*orb_ota_stage_t \*st;[\s\S]*?\} fw_fetch_t;\n", glue)
    e = re.search(r"enum \{ ST_HDR_OK = 0[^}]*\};\n", glue)
    if not m:
        return None, "fw_fetch_t"
    # the enum and staged_word are the F4 fix's own; a pre-fix tree (a bool staged_caps) still
    # lifts and builds, so its failure is behaviour, not a missing name
    if e:
        parts.append(e.group(0))
    for sig in ("static int staged_caps(", "static bool staged_caps(", "static const char *staged_word("):
        t = _lift_fn(glue, sig)
        if t:
            parts.append(t)
    if not any("staged_caps(" in t for t in parts):
        return None, "staged_caps"
    # the flash hop (the stager's calls on the jobs worker): its whole block, verbatim; a tree
    # without it (v1.9.9 and before) lifts with direct stager calls, and fails on behaviour
    h = re.search(r"/\* ---- the stager's flash steps[\s\S]*?/\* ---- end of the flash-hop block ---- \*/\n", glue)
    if h:
        parts.append(h.group(0))
    fe = re.search(r"enum \{ FW_FAILED = 0[^}]*\};\n", glue)      # v1.9.10: fetch_firmware's three ends
    if fe:
        parts.append(fe.group(0))
    parts.append(m.group(0))
    for sig in ("static bool fw_sink(", "static int fetch_firmware(", "static bool update_app(",
                "static bool run_app_work("):
        # v1.9.10 made fetch_firmware three-ended (int); a v1.9.9 tree (bool) still lifts and
        # fails on behaviour
        t = _lift_fn(glue, sig) or (_lift_fn(glue, "static bool fetch_firmware(") if "fetch_firmware" in sig else "")
        if not t:
            return None, sig
        parts.append(t)
    parts += list(extra)
    parts.sort(key=glue.find)      # file order: a use above its definition fails here as in IDF
    return "\n".join(parts), None


# ---- v1.9.10 (bench v1.9.9 B2): the whole answer's flow --------------------------------------
# prompt(), run_update(), offer_firmware(), run_work_items() and run_fw_work() lifted verbatim
# over the same glue (the real update_app, run_app_work, fetch_firmware and stager), so the
# ORDER is observed: one restart for a whole yes, armed only after the firmware step ended; a
# busy site retried; only the knob's own NO is a decline; the pill's counter counts the firmware.
FLOW_PRE = r"""
#include "esp_app_desc.h"
/* ---- the flow's own state: the file's statics the lifted functions name ---- */
static orb_studio_updates_t s_upd;
static orb_studio_work_t s_work;
static orb_studio_sm_t s_sm;
static void lock(void) {}
static void unlock(void) {}
static volatile int s_step_x, s_step_n;
static volatile bool s_step_fw;
static int s_step_more;
static volatile bool s_recv_on; static volatile int s_recv_x, s_recv_n, s_recv_pct;
static bool g_code_app;                       /* the installed app is a code app: its restart is held back */
static int orb_app_install_owed(const char **out, int max) { (void)max; if (g_code_app && g_installs) { out[0] = "clock"; return 1; } return 0; }
static void orb_studio_owe_session(void) { ev("owe"); }
static void flow_on_get(const char *path)
{
    const bool fw = strstr(path, "/firmware/") != NULL;
    ev("%s[%d/%d%s]", fw ? "get-fw" : "get-app", s_step_x, s_step_n, s_step_fw ? " fw" : "");
}
/* ---- the lifted flow follows ---- */
"""

FLOW_POST = r"""
#undef fopen
extern int g_boot_set;
extern uint8_t g_slot[];
extern esp_app_desc_t g_desc;                    /* D53: the running firmware's version */
static orb_confirm_t answer_of(const char *a)
{
    return !strcmp(a, "no") ? ORB_CONFIRM_NO : !strcmp(a, "timeout") ? ORB_CONFIRM_TIMEOUT
         : !strcmp(a, "busy") ? ORB_CONFIRM_BUSY : !strcmp(a, "bad") ? ORB_CONFIRM_BAD : ORB_CONFIRM_YES;
}
int main(void)
{
    char line[1024];
    setvbuf(stdout, NULL, _IOLBF, 0);
    snprintf(g_scratch, sizeof g_scratch, "%s/upload.part", getenv("GLUE_DIR"));
    snprintf(g_empty, sizeof g_empty, "%s/empty.part", getenv("GLUE_DIR"));
    fclose(fopen(g_empty, "wb"));
    g_psram_stack = 1;
    g_on_get = flow_on_get;
    static unsigned char img[1 << 17];
    while (fgets(line, sizeof line, stdin)) {
        /* <prompt|work> <answer> <apps> <fw none|cable|fetch> <fw statuses> <ra> <code app 0|1>
         *   <container> <image> <size> <sha> [<approved 0|1> <notice answer> <glass busy 0|1> run=<version>] */
        char kind[8], ans[16], fwk[8], sts[64], box[512], ip[512], sha[80], na[24] = "";
        int napps, code, appr = 0, busy = 0, instfail = 0; unsigned ra; unsigned long size, asz = 0;
        if (sscanf(line, "%7s %15s %d %7s %63s %u %d %511s %511s %lu %79s %d %23s %d %d %lu", kind, ans, &napps,
                   fwk, sts, &ra, &code, box, ip, &size, sha, &appr, na, &busy, &instfail, &asz) < 11) {
            printf("BADLINE\n"); continue; }
        memset(g_slot, 0xA5, 4096);
        g_rep_n = 0; g_reboots = 0; g_boot_set = 0; g_downloads = g_cancels = g_filed = g_installs = 0;
        g_glass[0] = 0; g_glass_n = 0; g_inst_stem[0] = 0; g_jobs = 0; g_sunk = 0; g_calls = 0; g_ev[0] = 0;
        g_naps = 0; g_nap_ms = 0; g_session = true;
        seq_parse(sts); g_ra = ra; g_answer = answer_of(ans); g_code_app = code;
        g_notice_answer = na[0] ? answer_of(na) : ORB_CONFIRM_TIMEOUT;              /* D53 */
        g_would_busy = busy != 0;
        g_install_fail = instfail != 0;                                          /* D53 */
        g_rep_why[0] = 0;
        {                                       /* D53: what the orb is running, per line */
            const char *rq = strstr(line, "run=");
            if (rq) sscanf(rq + 4, "%39s", g_desc.version);
            else snprintf(g_desc.version, sizeof g_desc.version, "v1.0.0");
        }
        snprintf(g_src, sizeof g_src, "%s", box);
        g_have = true; snprintf(g_inst.slug, sizeof g_inst.slug, "clock"); snprintf(g_inst.version, sizeof g_inst.version, "v1.5.0");
        {                                       /* D53: what the shelf holds, per line */
            const char *iv = strstr(line, "inst=");
            if (iv) sscanf(iv + 5, "%31s", g_inst.version);
        }
        FILE *f = fopen(ip, "rb");
        g_body_n = f ? fread(img, 1, sizeof img, f) : 0;
        if (f) fclose(f);
        g_body = img; g_announce = strcmp(fwk, "none") ? (long)size : -1;   /* D53: no body announced */
        orb_studio_sm_init(&s_sm);
        if (!strcmp(kind, "prompt")) {
            memset(&s_upd, 0, sizeof s_upd);
            s_upd.n = napps;
            for (int i = 0; i < napps; i++) {
                snprintf(s_upd.a[i].id, sizeof s_upd.a[i].id, "u%d", i + 1);
                snprintf(s_upd.a[i].slug, sizeof s_upd.a[i].slug, "clock");
                snprintf(s_upd.a[i].version, sizeof s_upd.a[i].version, "v2.0.0");
                s_upd.a[i].size = 1000;
            }
            if (strcmp(fwk, "none")) {
                s_upd.fw = true; s_upd.fw_cable = !strcmp(fwk, "cable");
                snprintf(s_upd.fw_version, sizeof s_upd.fw_version, "v1.1.0");
                s_upd.fw_size = (uint32_t)size;
                snprintf(s_upd.fw_sha256, sizeof s_upd.fw_sha256, "%s", sha);
            }
            prompt();
        } else {
            memset(&s_work, 0, sizeof s_work);
            for (int i = 0; i < napps; i++) {
                orb_studio_delivery_t *dv = &s_work.d[s_work.n++];
                snprintf(dv->id, sizeof dv->id, "wa%d", i + 1);
                dv->k = ORB_STUDIO_K_APP; dv->takeable = true;
                snprintf(dv->slug, sizeof dv->slug, "clock");
                snprintf(dv->version, sizeof dv->version, "v2.0.0");
                snprintf(dv->release, sizeof dv->release, "rel%d", i + 1);
                dv->size = asz ? (uint32_t)asz : 1000;                              /* D53: the file's size */
                if (!strcmp(fwk, "none"))                                            /* D53: */
                    snprintf(dv->sha256, sizeof dv->sha256, "%s", sha);  /* on an apps-only line the */
                /* hash the line names is the file's own; on a firmware line it is the image's. */
                dv->approved = appr != 0;                                           /* D53 */
            }
            if (strcmp(fwk, "none")) {
                orb_studio_delivery_t *dv = &s_work.d[s_work.n++];
                snprintf(dv->id, sizeof dv->id, "wf");
                dv->k = ORB_STUDIO_K_FIRMWARE; dv->takeable = true;
                snprintf(dv->version, sizeof dv->version, "v1.1.0");
                dv->size = (uint32_t)size;
                snprintf(dv->sha256, sizeof dv->sha256, "%s", sha);
                dv->approved = appr != 0;                                           /* D53 */
            }
            run_work_items();
        }
        printf("FLOW\t%s\t%d\t%d\t%d\t%d\t%s\n", g_ev, g_boot_set, g_reboots,
               g_rep_n, (int)g_rep_ok, g_rep_why[0] ? g_rep_why : "-");   /* D53: the report too */
    }
    return 0;
}
"""

FLOW_FNS = ("static void set_step(", "static void size_text(", "static bool run_update(", "static void run_update(",
            "static void restart_owed(", "static bool run_fw_work(", "static int offer_firmware(",
            "static void offer_firmware(", "static void run_work_items(", "static void prompt(",
            "static bool run_fw_work_approved(")


def flow_lift(glue):
    """The flow's functions, verbatim; None (with the name) when one the flow needs is gone."""
    got = {}
    for sig in FLOW_FNS:
        t = _lift_fn(glue, sig)
        if t:
            got[sig] = t
    for need in ("static void set_step(", "static void prompt(", "static void run_work_items(",
                 "static bool run_fw_work("):
        if need not in got:
            return None, need
    return got, None


def flow_checks(files):
    fails = []

    def ck(name, ok):
        RAN[0] += 1
        if not ok:
            fails.append(name)

    built, err = glue_build(files["main/net/orb_studio.c"], flow=True)
    if not built:
        ck("v1.9.10 flow: " + err, False)
        return fails
    d = built[1]
    img = ots.make_image("v1.1.0", 20001, seed=7)
    ip = os.path.join(d, "fw-flow.bin")
    with open(ip, "wb") as f:
        f.write(img)
    sha = hashlib.sha256(img).hexdigest()
    n = len(img)
    os.makedirs(os.path.join(d, "flow-box"), exist_ok=True)
    box = os.path.join(d, "flow-box", "clock.orbapp")
    orbapp.write_container(box, "clock", "Clock", version="v2.0.0")
    box_other = os.path.join(d, "flow-box", "other.orbapp")     # D53: another app's container
    orbapp.write_container(box_other, "other", "Other", version="v2.0.0")
    os.makedirs(os.path.join(d, "flow-box-old"), exist_ok=True)
    box_old = os.path.join(d, "flow-box-old", "clock.orbapp")   # D53: the right slug, a stale version
    orbapp.write_container(box_old, "clock", "Clock", version="v1.0.0")

    def box_sha(path):
        return hashlib.sha256(open(path, "rb").read()).hexdigest()

    def line(kind, ans, apps, fw, sts="200", ra=0, code=1, appr=0, notice=None, busy=0, run=None,
             boxpath=None, itemsha=None, instfail=0, itemsize=None, instver=None):
        # D53: the tail says the page approved the items, what the restart notice was answered,
        # whether another card already holds the glass, whether the installer refuses, and which
        # firmware the orb runs. boxpath/itemsha script the container apart from its item's hash.
        t = "%s %s %d %s %s %d %d %s %s %d %s %d %s %d %d %lu" % (
            kind, ans, apps, fw, sts, ra, code, boxpath or box, ip, n, itemsha or sha, appr,
            notice or "-", busy, instfail, itemsize if itemsize is not None else os.path.getsize(boxpath or box))
        return t + ((" run=" + run) if run else "") + ((" inst=" + instver) if instver else "")

    def joined(ev):
        return "|".join(ev)

    def first(evs, pref):
        for i, e in enumerate(evs):
            if e.startswith(pref):
                return i
        return -1

    cases = [
        # 1: the restart race (log: "rebooting in 750 ms: site app update" before "ota: staging")
        ("B2-1 yes to 2 apps and a firmware: no restart is armed before the firmware step ends; the firmware's one restart loads the apps",
         line("prompt", "yes", 2, "fetch"),
         lambda ev, boot, rb: first(ev, "get-fw") > first(ev, "install(") >= 0
         and all(not e.startswith("reboot") for e in ev[:first(ev, "get-fw")])
         and [e for e in ev if e.startswith("reboot")] == ["reboot(site firmware update)"] and boot == 1
         and "owe" in ev),
        ("B2-1 the firmware fails: the apps' owed restart comes after it, once",
         line("prompt", "yes", 2, "fetch", sts="500"),
         lambda ev, boot, rb: first(ev, "get-fw") >= 0 and boot == 0
         and [e for e in ev if e.startswith("reboot")] == ["reboot(site app update)"]
         and first(ev, "reboot") > first(ev, "get-fw")),
        ("B2-1 the work path: apps, then the firmware, then one restart (the firmware's)",
         line("work", "yes", 1, "fetch"),
         lambda ev, boot, rb: first(ev, "get-fw") > first(ev, "install(") >= 0
         and [e for e in ev if e.startswith("reboot")] == ["reboot(site firmware update)"] and boot == 1),
        ("B2-1 the work path, firmware refused: the owed app restart after it, once",
         line("work", "yes", 1, "fetch", sts="500"),
         lambda ev, boot, rb: [e for e in ev if e.startswith("reboot")] == ["reboot(site app update)"]
         and first(ev, "reboot") > first(ev, "get-fw") >= 0),
        ("B2-1 apps alone with no held-back restart: no restart at all",
         line("prompt", "yes", 1, "none", code=0),
         lambda ev, boot, rb: rb == 0 and "owe" not in ev),
        # 2: a busy site
        ("B2-2 the firmware download answered 429 then 200: waited, fetched, staged",
         line("prompt", "yes", 0, "fetch", sts="429,200", ra=5),
         lambda ev, boot, rb: boot == 1 and ev.count("nap(5000)") == 1
         and [e for e in ev if e.startswith("get-fw")].__len__() == 2),
        ("B2-2 a site busy (503) on every try: tried a bounded number of times, never reported refused, no restart",
         line("work", "yes", 0, "fetch", sts="503", ra=600),
         lambda ev, boot, rb: boot == 0 and rb == 0 and not any(e.startswith("workrep") for e in ev)
         and "unanswered" in ev and 2 <= len([e for e in ev if e.startswith("get-fw")]) <= 4
         and all(e == "nap(60000)" for e in ev if e.startswith("nap("))),
        # 3: only the knob's own NO is a decline
        ("B2-3 a firmware alone is asked with words the card can show",
         line("prompt", "timeout", 0, "fetch"),
         lambda ev, boot, rb: any(e.startswith("ask(") for e in ev) and not any(e.startswith("ask-refused") for e in ev)
         and "declined" not in ev),
        ("B2-3 a firmware work item is asked with words the card can show; unanswered, it is no decline",
         line("work", "timeout", 0, "fetch"),
         lambda ev, boot, rb: any(e.startswith("ask(") for e in ev) and "unanswered" in ev
         and not any(e.startswith("workrep") for e in ev)),
        ("B2-3 the knob's own turn is the decline",
         line("prompt", "no", 0, "fetch"),
         lambda ev, boot, rb: "declined" in ev and rb == 0),
        ("B2-3 another card on the glass is no decline",
         line("prompt", "busy", 1, "fetch"),
         lambda ev, boot, rb: "declined" not in ev and rb == 0),
        # 4: the pill counts the firmware
        ("B2-4 one press runs it all, and the pill counts 1/3, 2/3, firmware 3/3",
         line("prompt", "yes", 2, "fetch"),
         lambda ev, boot, rb: len([e for e in ev if e.startswith("ask")]) == 1
         and [e for e in ev if e.startswith("get-")] == ["get-app[1/3]", "get-app[2/3]", "get-fw[3/3 fw]"]),
        # ---- D53: the approval given on the page, the notice, and taking the firmware back ----
        # (spec v1916-approve-2-glue §Tests 1-15: on the firmware road the owner sees a notice, not a question)
        ("D53 1 an approved app installs with no question on the glass, reported ok, no restart of its own",
         line("work", "no", 1, "none", appr=1, notice="no", itemsha=box_sha(box), itemsize=os.path.getsize(box)),
         lambda ev, b, rb, rep, ok_, why: "ask(" not in joined(ev) and ev.count("install(clock)") == 1
         and "workrep(ok,-)" in ev and b == 0 and "reboot(site firmware update)" not in ev),
        ("D53 6 an unapproved app is asked exactly as before, and a turn takes it back",
         line("work", "no", 1, "none", itemsha=box_sha(box), itemsize=os.path.getsize(box)),
         lambda ev, b, rb, rep, ok_, why: "ask(Update app?)" in joined(ev) and "notice" not in ev
         and "install(" not in joined(ev) and ok_ == "0" and "confirmed" in why),
        ("D53 2 an approved app whose bytes are not the hash the item named: refused as damaged, nothing installed",
         line("work", "no", 1, "none", appr=1, itemsha="0" * 64, itemsize=os.path.getsize(box)),
         lambda ev, b, rb, rep, ok_, why: "ask(" not in joined(ev) and "install(" not in joined(ev)
         and "damaged" in why and rep == "1" and ok_ == "0"),
        ("D53 3 an approved app whose staged header names another app: refused, nothing installed",
         line("work", "no", 1, "none", appr=1, boxpath=box_other, itemsha=box_sha(box_other), itemsize=os.path.getsize(box_other)),
         lambda ev, b, rb, rep, ok_, why: "ask(" not in joined(ev) and "install(" not in joined(ev)
         and why == "That file is another app, not this one. Nothing was changed."),
        ("D53 4 an approved app the installer refuses: the installer's own word, reported, nothing owed",
         line("work", "no", 1, "none", appr=1, instfail=1, itemsha=box_sha(box), itemsize=os.path.getsize(box)),
         lambda ev, b, rb, rep, ok_, why: "ask(" not in joined(ev) and rep == "1" and ok_ == "0"
         and why == "the orb is busy with another install"),
        ("D53 5 an approved app while another card holds the glass: installed anyway, no question offered",
         line("work", "no", 1, "none", appr=1, busy=1, itemsha=box_sha(box), itemsize=os.path.getsize(box)),
         lambda ev, b, rb, rep, ok_, why: "ask(" not in joined(ev) and ev.count("install(clock)") == 1
         and "workrep(ok,-)" in ev),
        ("D53 7 approved firmware, the notice left standing (timeout): staged, reported ok, one restart",
         line("work", "no", 0, "fetch", appr=1, notice="timeout"),
         lambda ev, b, rb, rep, ok_, why: "ask(" not in joined(ev) and "notice" in ev
         and first(ev, "get-fw") >= 0 and first(ev, "get-fw") < first(ev, "notice")
         and b == 1 and rb == 1 and "reboot(site firmware update)" in ev
         and rep == "1" and ok_ == "1"),
        ("D53 8 approved firmware, the notice answered with a press: the same one restart",
         line("work", "no", 0, "fetch", appr=1, notice="yes"),
         lambda ev, b, rb, rep, ok_, why: "notice" in ev and b == 1 and rb == 1
         and "reboot(site firmware update)" in ev and ok_ == "1"),
        ("D53 9 approved firmware, the notice turned down inside its window: taken back, no restart",
         line("work", "no", 0, "fetch", appr=1, notice="no"),
         lambda ev, b, rb, rep, ok_, why: "notice" in ev and b == 0 and rb == 0
         and "reboot" not in joined(ev) and rep == "1" and ok_ == "0"
         and why == "The restart was cancelled on the orb. Nothing was changed."
         and "ask(" not in joined(ev)),
        ("D53 10 approved firmware, the notice answered busy: taken back, nothing reported",
         line("work", "no", 0, "fetch", appr=1, notice="busy"),
         lambda ev, b, rb, rep, ok_, why: "notice" in ev and b == 0 and rb == 0 and rep == "0"
         and "unanswered" in ev and "reboot" not in joined(ev)),
        ("D53 10 approved firmware, a malformed notice: taken back as the deferral it is",
         line("work", "no", 0, "fetch", appr=1, notice="bad"),
         lambda ev, b, rb, rep, ok_, why: "notice" in ev and b == 0 and rb == 0 and rep == "0"
         and "unanswered" in ev),
        ("D53 11 approved firmware with the glass already covered: no fetch, no notice, no answer",
         line("work", "no", 0, "fetch", appr=1, busy=1),
         lambda ev, b, rb, rep, ok_, why: "get-fw" not in joined(ev) and "notice" not in ev
         and "unanswered" in ev and rep == "0" and rb == 0),
        ("D53 12 approved firmware the site refuses with a 500: reported, never noticed",
         line("work", "no", 0, "fetch", appr=1, sts="500"),
         lambda ev, b, rb, rep, ok_, why: "notice" not in ev and b == 0 and rb == 0
         and rep == "1" and ok_ == "0" and why == "the site refused the download"),
        ("D53 12 approved firmware the site no longer has: reported gone, never noticed",
         line("work", "no", 0, "fetch", appr=1, sts="404"),
         lambda ev, b, rb, rep, ok_, why: "notice" not in ev and rb == 0 and rep == "1"
         and ok_ == "0" and why == "The site no longer offers that."),
        ("D53 12 approved firmware whose bytes are not the hash the item named: refused, never noticed",
         line("work", "no", 0, "fetch", appr=1, itemsha="0" * 64),
         lambda ev, b, rb, rep, ok_, why: "notice" not in ev and rb == 0 and rep == "1" and ok_ == "0"),
        ("D53 13 approved firmware with the site busy on every try: no notice, no answer, no restart",
         line("work", "no", 0, "fetch", appr=1, sts="503,503,503,503,503", ra=60),
         lambda ev, b, rb, rep, ok_, why: "notice" not in ev and rb == 0 and rep == "0"
         and "unanswered" in ev),
        ("D53 14 an approved firmware item for the version already running: answered ok, nothing fetched",
         line("work", "no", 0, "fetch", appr=1, run="v1.1.0"),
         lambda ev, b, rb, rep, ok_, why: "get-fw" not in joined(ev) and "ask(" not in joined(ev)
         and "notice" not in ev and rep == "1" and ok_ == "1" and rb == 0),
        ("D53 14 an approved firmware item older than the one running: refused not-newer, nothing fetched",
         line("work", "no", 0, "fetch", appr=1, run="v9.9.9"),
         lambda ev, b, rb, rep, ok_, why: "get-fw" not in joined(ev) and "notice" not in ev
         and rep == "1" and ok_ == "0" and why == "That is not newer than the firmware already here."),
        ("D53 14 the same rule on the unapproved road: an older item is refused before the glass",
         line("work", "yes", 0, "fetch", appr=0, run="v9.9.9"),
         lambda ev, b, rb, rep, ok_, why: "ask(" not in joined(ev) and "get-fw" not in joined(ev)
         and rep == "1" and ok_ == "0"),
        ("D53 15 two approved apps and the approved firmware: the apps first, one notice, one restart",
         line("work", "no", 2, "fetch", appr=1, notice="timeout"),
         lambda ev, b, rb, rep, ok_, why: "ask(" not in joined(ev) and ev.count("install(clock)") == 2
         and first(ev, "notice") > first(ev, "get-fw") >= 0 and b == 1 and rb == 1
         and ev.count("reboot(site firmware update)") == 1 and "site app update" not in joined(ev)),
        ("D53 the prompt road is untouched: a yes still asks and restarts with no notice",
         line("prompt", "yes", 0, "fetch", appr=1),
         lambda ev, b, rb, rep, ok_, why: "ask(New firmware?)" in joined(ev) and "notice" not in ev
         and b == 1 and rb == 1),
        ("D53 14 an approved app item for the version already installed: answered done, nothing fetched",
         line("work", "no", 1, "none", appr=1, instver="v2.0.0"),
         lambda ev, b, rb, rep, ok_, why: "install(" not in joined(ev) and "ask(" not in joined(ev)
         and "get-app" not in joined(ev) and rep == "1" and ok_ == "1"),
        ("D53 an app item older than the shelf: refused before the glass, on the approved road too",
         line("work", "no", 1, "none", appr=1, instver="v9.0.0"),
         lambda ev, b, rb, rep, ok_, why: "install(" not in joined(ev) and "ask(" not in joined(ev)
         and rep == "1" and ok_ == "0"
         and why == "That is not newer than the app already here."),
        ("D53 the same refusal on the unapproved road, before any question",
         line("work", "yes", 1, "none", appr=0, instver="v9.0.0"),
         lambda ev, b, rb, rep, ok_, why: "install(" not in joined(ev) and "ask(" not in joined(ev)
         and rep == "1" and ok_ == "0"),
        ("D53 15 an approved firmware turned down at the notice after an app installed: one owed app restart",
         line("work", "yes", 1, "fetch", appr=1, notice="no"),
         lambda ev, b, rb, rep, ok_, why: first(ev, "install(") >= 0
         and first(ev, "install(") < first(ev, "notice") and b == 0 and ok_ == "0"
         and first(ev, "notice") < first(ev, "owe")
         and "reboot(site firmware update)" not in joined(ev)
         and [e for e in ev if e.startswith("reboot(")] == ["reboot(site app update)"]),
        ("D53 3 an approved app whose staged header is an older build than the shelf's: refused, not asked",
         line("work", "no", 1, "none", appr=1, boxpath=box_old, itemsha=box_sha(box_old)),
         lambda ev, b, rb, rep, ok_, why: "install(" not in joined(ev) and "ask(" not in joined(ev)
         and "get-app" in joined(ev) and rep == "1" and ok_ == "0"
         and why == "That is not newer than the app already here."),
        ("D53 6 the same stale header on an unapproved item: the same refusal before any question",
         line("work", "yes", 1, "none", appr=0, boxpath=box_old, itemsha=box_sha(box_old)),
         lambda ev, b, rb, rep, ok_, why: "install(" not in joined(ev) and "ask(" not in joined(ev)
         and rep == "1" and ok_ == "0"),
        ("D53 6 an unapproved app while another card holds the glass: no answer, asked again",
         line("work", "busy", 1, "none", appr=0, itemsha=box_sha(box), itemsize=os.path.getsize(box)),
         lambda ev, b, rb, rep, ok_, why: "install(" not in joined(ev) and "workrep" not in joined(ev)
         and "unanswered" in ev and rep == "0"),
    ]

    def adapt(pred):
        import inspect
        if len(inspect.signature(pred).parameters) == 3:
            return lambda ev, b, rb, rep, ok_, why: pred(ev, b, rb)
        return pred

    rows, r = glue_run(built, [c for _, c, _ in cases])
    for (name, _, pred), row in zip(cases, rows):
        ok = bool(row) and row[0] == "FLOW" and len(row) == 7
        if ok:
            evs = row[1].split("|")
            ok = adapt(pred)(evs, int(row[2]), int(row[3]), row[4], row[5], row[6])
        ck(name + ("" if ok or QUIET else "  (got %r)" % (row,)), ok)
    if r.returncode:
        ck("the flow harness exits clean (rc %d): %s" % (r.returncode, r.stderr[-400:]), False)
    return fails


_GLUE_CACHE = {}


def glue_build(glue, flow=False):
    """Build the lifted glue + the real stager + the real core and reader; cached on the text.
    flow: the v1.9.10 flow harness instead (prompt and the work items over the same glue)."""
    pre, post, extra = GLUE_PRE, GLUE_POST, ()
    if flow:
        got, missing = flow_lift(glue)
        if got is None:
            return None, "the flow lift lost %s" % missing
        extra = tuple(got.values())
        pre = GLUE_PRE.replace("static void set_step(int x, int n) { (void)x; (void)n; }\n", "") + FLOW_PRE
        post = FLOW_POST
    lifted, missing = glue_lift(glue, extra)
    if lifted is None:
        return None, "the lift lost %s" % missing
    conf = open(os.path.join(ROOT, "main", "app", "orb_confirm.c")).read()
    malformed = "ORB_CONFIRM_BAD" if "return ORB_CONFIRM_BAD;" in conf else "ORB_CONFIRM_NO"
    key = (flow, malformed, lifted)
    if key in _GLUE_CACHE:
        return _GLUE_CACHE[key], None
    d = tempfile.mkdtemp(prefix="studio-glue-")
    atexit.register(shutil.rmtree, d, True)
    for rel, txt in ots.STAGE_SHIMS.items():
        p = os.path.join(d, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(txt)
    crc = ("#pragma once\n#include <stdint.h>\n#include <stddef.h>\n"
           "static inline uint32_t esp_rom_crc32_le(uint32_t crc, const uint8_t *buf, size_t len)\n"
           "{ crc = ~crc; for (size_t i = 0; i < len; i++) { crc ^= buf[i];\n"
           "  for (int k = 0; k < 8; k++) crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u))); }\n"
           "  return ~crc; }\n")
    srcs = {"esp_rom_crc.h": crc, "orb_ota_stage.c": open(os.path.join(NET, "orb_ota_stage.c")).read(),
            "platform.c": ots.STAGE_PLATFORM_C, "glue.c": pre + lifted + post}
    for rel, txt in srcs.items():
        with open(os.path.join(d, rel), "w") as f:
            f.write(txt)
    exe = os.path.join(d, "glue")
    cmd = ["gcc", "-std=gnu11", "-O1", "-g", "-pthread", "-Wall", "-Wextra", "-Wno-unused-function",
           "-Wno-unused-variable", "-DMALFORMED_ANSWER=" + malformed,
           "-Wno-unterminated-string-initialization", "-fsanitize=undefined", "-fno-sanitize-recover=all",
           "-include", os.path.join(d, "stage_prelude.h"),
           "-I", d, "-I", NET, "-I", os.path.join(ROOT, "main"), "-I", os.path.join(ROOT, "main", "app"),
           "-I", os.path.join(ROOT, "main", "assets"), "-I", os.path.join(ROOT, "assets"),
           "-I", os.path.join(ROOT, "main", "sign"), "-I", os.path.join(ROOT, "main", "art"),
           "-o", exe, os.path.join(d, "glue.c"), os.path.join(d, "orb_ota_stage.c"), os.path.join(d, "platform.c"),
           CORE, CLAIM_C, JSON_C, os.path.join(NET, "orb_ota_policy.c"),
           os.path.join(ROOT, "main", "sign", "orb_version.c"),
           os.path.join(ROOT, "main", "app", "orb_app_manifest.c"),
           os.path.join(ROOT, "main", "assets", "orb_assets.c")]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        return None, "the lifted glue does not build:\n" + r.stderr[-2500:]
    _GLUE_CACHE[key] = (exe, d)
    return (exe, d), None


def glue_run(built, lines):
    exe, d = built
    r = subprocess.run([exe], input="".join(l + "\n" for l in lines), capture_output=True, text=True,
                       env=dict(os.environ, GLUE_DIR=d))
    rows = [l.split("\t") for l in r.stdout.splitlines()]
    while len(rows) < len(lines):
        rows.append(None)
    return rows, r


def glue_checks(files):
    fails = []

    def ck(name, ok):
        RAN[0] += 1
        if not ok:
            fails.append(name)

    built, err = glue_build(files["main/net/orb_studio.c"])
    if not built:
        ck("review F2/F4: " + err, False)
        return fails
    d = built[1]

    # ---- F2: the length announcement, and a refusal's body -----------------------------------
    img = ots.make_image("v1.1.0", 20001, seed=5)
    ip = os.path.join(d, "fw.bin")
    with open(ip, "wb") as f:
        f.write(img)
    sha = hashlib.sha256(img).hexdigest()
    n = len(img)
    fw = [
        ("F2 a 200 that announces its length: the sink takes (NULL, len), then the whole body, staged",
         "fw 200 %d %s %d v1.1.0 %s" % (n, ip, n, sha),
         lambda r: r[1] == "1" and r[3] == "1" and r[5] == "1" and r[6] == "1" and r[7] == str(n)),
        ("F2 a 200 with no Content-Length still stages",
         "fw 200 -1 %s %d v1.1.0 %s" % (ip, n, sha),
         lambda r: r[1] == "1" and r[6] == "1"),
        ("F2 an announced length that is not the size offered: damaged, not one byte fed, no reboot",
         "fw 200 %d %s %d v1.1.0 %s" % (n + 1, ip, n, sha),
         lambda r: r[1] == "0" and r[4] == "the download was damaged" and r[7] == "0" and r[5] == "0"
         and r[6] == "0" and r[9] == "a5"),
        ("F2 a 500: refused before any body byte reaches the ladder",
         "fw 500 %d %s %d v1.1.0 %s" % (n, ip, n, sha),
         lambda r: r[1] == "0" and r[4] == "the site refused the download" and r[6] == "0" and r[9] == "a5"),
        ("F2 a 404: the item is gone",
         "fw 404 %d %s %d v1.1.0 %s" % (n, ip, n, sha),
         lambda r: r[1] == "0" and r[4] == "The site no longer offers that." and r[6] == "0" and r[9] == "a5"),
        ("F2 a 200 whose bytes are not the offered hash: the stager's own damaged sentence",
         "fw 200 %d %s %d v1.1.0 %s" % (n, ip, n, "0" * 64),
         lambda r: r[1] == "0" and r[4] == "the download is damaged" and r[6] == "0" and r[5] == "0"),
        # Bronze, v1.9.7, 2026-11-28: esp_ota_begin under fw_sink on the studio task's PSRAM stack
        # panicked (the cache-frozen stack assert). Every row here also asks: no flash operation
        # ran on the studio thread (r[10]) and the jobs worker is free again after (r[11]).
        ("hop: the jobs worker held by another job: the ota-busy word, no byte fed, nothing staged",
         "fw 200 %d %s %d v1.1.0 %s 1" % (n, ip, n, sha),
         lambda r: r[1] == "0" and r[4] == "the orb is already taking an update" and r[6] == "0"
         and r[7] == "0" and r[9] == "a5"),
        ("hop: no jobs worker at all: the ota-busy word at once, nothing staged",
         "fw 200 %d %s %d v1.1.0 %s 2" % (n, ip, n, sha),
         lambda r: r[1] == "0" and r[4] == "the orb is already taking an update" and r[6] == "0" and r[9] == "a5"),
        ("hop: after a refused worker the next fetch still stages (nothing was left held)",
         "fw 200 %d %s %d v1.1.0 %s" % (n, ip, n, sha),
         lambda r: r[1] == "1" and r[6] == "1"),
        # v1.9.10 (bench v1.9.9 B2): "GET /api/orb/v1/firmware/v1.9.10: 429" was reported as
        # "the site refused the download". A busy site is waited for (its Retry-After, capped),
        # then asked again; nothing is erased or fed before a 200's first byte.
        ("B2-2 a 429 with Retry-After 5, then a 200: one 5 s wait, then staged and reported ok",
         "fw 429,200 %d %s %d v1.1.0 %s 0 5" % (n, ip, n, sha),
         lambda r: r[1] == "1" and r[2] == "1" and r[3] == "1" and r[6] == "1" and r[12] == "1"
         and r[13] == "5000" and r[14] == "2"),
        ("B2-2 a 503 then a 200, no Retry-After: the default wait, then staged",
         "fw 503,200 %d %s %d v1.1.0 %s" % (n, ip, n, sha),
         lambda r: r[1] == "1" and r[6] == "1" and r[12] == "1" and r[14] == "2"),
        ("B2-2 busy on every try: %d tries, each wait capped at %d s, no report, no restart, no byte"
         % (4, 60),
         "fw 429 %d %s %d v1.1.0 %s 0 600" % (n, ip, n, sha),
         lambda r: r[1] == "2" and r[2] == "0" and r[5] == "0" and r[6] == "0" and r[8] == "0"
         and r[9] == "a5" and r[12] == "3" and r[13] == "180000" and r[14] == "4"),
        ("B2-2 a real refusal (403) is still final at once, without a wait",
         "fw 403 %d %s %d v1.1.0 %s 0 5" % (n, ip, n, sha),
         lambda r: r[1] == "0" and r[4] == "the site refused the download" and r[12] == "0" and r[14] == "1"),
    ]
    rows, r = glue_run(built, [c for _, c, _ in fw])
    for (name, _, pred), row in zip(fw, rows):
        ok = (bool(row) and row[0] == "FW" and len(row) == 15 and pred(row) and row[8] == "0"
              and row[10] == "0" and row[11] == "0")
        ck(name + ("" if ok or QUIET else "  (got %r)" % (row,)), ok)

    # ---- F4: the container's own slug and version ---------------------------------------------
    def box(name, slug, version):
        os.makedirs(os.path.join(d, name), exist_ok=True)
        p = os.path.join(d, name, slug + ".orbapp")      # the writer names the file after the slug
        orbapp.write_container(p, slug, slug.capitalize(), version=version)
        return p
    newer = box("clock-v2", "clock", "v2.0.0")
    older = box("clock-v1", "clock", "v1.0.0")
    other = box("radar-v9", "radar", "v9.0.0")
    with open(os.path.join(d, "junk.orbapp"), "wb") as f:
        f.write(b"\0" * 4096)
    junk = os.path.join(d, "junk.orbapp")
    apps = []
    for mode in ("work", "update"):
        apps += [
            # Bronze, v1.9.7, 2026-11-28: a good clock refused "could not be read" — the header was
            # read through a second handle of the open scratch, which FatFs shows as 0 B
            ("F4 %s: a genuine newer container installs (its header read through the door, synced)" % mode,
             "app %s %s clock v2.0.0 v1.5.0" % (mode, newer),
             lambda r: r[2] == "1" and r[3] == "1" and r[7] == "1" and r[8] == "1" and r[10] == "1"),
            ("F4 %s: an older container under a newer label is refused, nothing filed or installed" % mode,
             "app %s %s clock v2.0.0 v1.5.0" % (mode, older),
             lambda r: r[3] == "0" and r[4] == "That is not newer than the app already here."
             and r[6] == "1" and r[7] == "0" and r[8] == "0" and r[9] == "-"),
            ("F4 %s: the installed version itself under a newer label is refused" % mode,
             "app %s %s clock v2.0.0 v1.0.0" % (mode, older),
             lambda r: r[3] == "0" and r[7] == "0" and r[8] == "0"),
            ("F4 %s: another app's container under this slug is refused, nothing filed or installed" % mode,
             "app %s %s clock v10.0.0 v1.5.0" % (mode, other),
             lambda r: r[3] == "0" and r[4] == "That file is another app, not this one. Nothing was changed."
             and r[6] == "1" and r[7] == "0" and r[8] == "0" and r[9] == "-"),
            ("F4 %s: an unreadable container is refused with the nothing word" % mode,
             "app %s %s clock v2.0.0 v1.5.0" % (mode, junk),
             lambda r: r[3] == "0" and r[4] == "The site's app file could not be read. Nothing was changed."
             and r[7] == "0" and r[8] == "0"),
        ]
    apps += [
        ("F4 work: the glass shows the CONTAINER's version, not the site's label",
         "app work %s clock v9.9.9 v1.5.0" % newer,
         lambda r: "v2.0.0" in r[9] and "v9.9.9" not in r[9] and r[8] == "1"),
        ("F4 work: a first install (nothing installed) still checks the slug",
         "app work %s clock v1.0.0 -" % other,
         lambda r: r[3] == "0" and r[8] == "0"),
        ("F4 work: a first install of the right app installs, its own version on the glass",
         "app work %s clock v0.0.1 -" % older,
         lambda r: r[3] == "1" and r[8] == "1" and "v1.0.0" in r[9]),
    ]
    rows, r = glue_run(built, [c for _, c, _ in apps])
    for (name, _, pred), row in zip(apps, rows):
        ok = bool(row) and row[0] == "APP" and len(row) == 12 and row[2] == "1" and pred(row)
        ck(name + ("" if ok or QUIET else "  (got %r)" % (row,)), ok)
    if r.returncode:
        ck("the glue harness exits clean (rc %d): %s" % (r.returncode, r.stderr[-400:]), False)
    return fails


# ---- v1.9.5 A5: the apps every holds body carries ------------------------------------------------
# The v1.9.3 bench (Bronze, 2026-11-26): eight app rows on the orb, "apps": [] in every session,
# report and check-in the site stored. Every shelf app's container header carries its build tail
# (orbsdk.py: version.txt + "+" + 7 hex of the container), and put_apps asked the BARE version
# grammar of it, so every row was dropped before the body was written. These checks drive the
# real gather_apps (lifted verbatim out of orb_studio.c) over Bronze's own rows into the real
# body writers, and pin the bytes in tests/fixtures/studio-shelf-bodies.json: the exact bodies the
# site's parsers (orb-os-net src/lib/orb-delivery.ts parseSessionBody / parseReportBody /
# parseCheckinBody) are fed in its own suite.

# The site's grammar for an app's version (orb-os-net src/lib/orb-delivery.ts APP_VERSION_RE,
# beta c057dbe). The site refuses the WHOLE body over one app it cannot read, so whatever the
# orb lets through must match this; the orb's own grammar is the same with 1-4 digit parts.
SITE_APP_VERSION_RE = re.compile(r"^v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:\+[0-9a-f]{7}(?:-dirty)?)?$")
SITE_SLUG_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
# Bronze's rows as the Orb Manager v1.9.2 Apps view listed them (findings A5); menu is the shell
# row (orb_app.c's static s_apps[], no card, no version) and is never reported.
SHELF = [("clock", "v1.9.0+6eda042"), ("flights", "v1.9.1+dade043"), ("gallery", "v1.9.0+5b0a375"),
         ("color_picker", "v1.9.0+837f72e"), ("pomodoro", "v1.9.0+80d5db0"), ("radar", "v1.9.0+d9677ab"),
         ("weather", "v1.9.0+2df8ef6")]
SHELF_FIXTURE = os.path.join(ROOT, "tests", "fixtures", "studio-shelf-bodies.json")

A5_GLUE = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "orb_studio_core.h"
#define EXT_RAM_BSS_ATTR
/* orb_app.h's row, cut to the members gather_apps reads */
enum { ORB_APP_SIG_NONE = 0, ORB_APP_SIG_HELD = 4 };
typedef struct { const char *slug; const char *version; bool installed; int sig_state; } orb_app_t;
static orb_app_t rows[48]; static bool card[48]; static size_t nrows;
static size_t orb_app_rows(void) { return nrows; }
static const orb_app_t *orb_app_row(size_t i) { return i < nrows ? &rows[i] : NULL; }
static bool orb_app_is_card(const orb_app_t *a) { return a >= rows && a < rows + nrows && card[a - rows]; }
LIFTED
int main(void)
{
    char ln[512], out[ORB_STUDIO_BODY_MAX];
    static char strs[48][2][128];
    while (fgets(ln, sizeof ln, stdin)) {
        ln[strcspn(ln, "\n")] = 0;
        if (ln[0] == 'r') {            /* r <slug|-> <version|-> <installed> <card> <held> */
            int ins, cd, hd; char s[128], v[128];
            if (sscanf(ln + 2, "%127s %127s %d %d %d", s, v, &ins, &cd, &hd) != 5 || nrows >= 48) { puts("BAD"); continue; }
            snprintf(strs[nrows][0], 128, "%s", s); snprintf(strs[nrows][1], 128, "%s", v);
            rows[nrows].slug = strcmp(s, "-") ? strs[nrows][0] : NULL;
            rows[nrows].version = strcmp(v, "-") ? strs[nrows][1] : NULL;
            rows[nrows].installed = ins; rows[nrows].sig_state = hd ? ORB_APP_SIG_HELD : ORB_APP_SIG_NONE;
            card[nrows] = cd; nrows++;
            puts("ROW");
        } else if (ln[0] == 'b') {     /* b <s|e|c>: the gathered holds, written as that body */
            static const orb_studio_theme_t th[2] = { { "clock-kids-watch-06535e0d3ac0", 473302614u, 0 },
                                                      { "clock-omega-seamaster-dfb94543eebe", 2483248544u, 0 } };
            orb_studio_holds_t h; memset(&h, 0, sizeof h);
            h.firmware = "v1.9.5+0a1b2c3"; h.apps = s_apps; h.n_apps = gather_apps();
            h.themes = th; h.n_themes = 2; h.free_kb = 29000000u / 1024u; h.fetch = true;
            int n;
            if (ln[2] == 's') n = orb_studio_core_session_body(out, sizeof out, &h, false);
            else if (ln[2] == 'c') {
                orb_studio_telemetry_t t = { false, 0, 0, NULL, 0 };
                n = orb_studio_core_checkin_body(out, sizeof out, &h, &t);
            } else {
                orb_studio_report_t r; memset(&r, 0, sizeof r);
                r.dl_id = "cm3x9k2l40000abcd"; r.dl_ok = true; r.holds = &h;
                n = orb_studio_core_report_body(out, sizeof out, &r);
            }
            printf("GOT %d %d %s\n", h.n_apps, n, n > 0 ? out : "-");
        } else puts("BAD");
        fflush(stdout);
    }
    return 0;
}
"""


def a5_lift(glue):
    """gather_apps and the three statics it fills, verbatim; None with the name that moved."""
    parts = []
    for name in ("s_app_slug", "s_app_ver", "s_apps"):
        m = re.search(r"^EXT_RAM_BSS_ATTR static [^\n]*\b%s\[[^\n]*\n" % name, glue, re.M)
        if not m:
            return None, name
        parts.append(m.group(0))
    fn = _lift_fn(glue, "static int gather_apps(")
    if not fn:
        return None, "gather_apps"
    return "".join(parts) + fn, None


def a5_build(glue):
    lifted, missing = a5_lift(glue)
    if lifted is None:
        return None, "the lift lost %s" % missing
    d = tempfile.mkdtemp(prefix="studio-a5-")
    atexit.register(shutil.rmtree, d, True)
    src = os.path.join(d, "a5.c")
    with open(src, "w") as f:
        f.write(A5_GLUE.replace("LIFTED", lifted))
    exe = os.path.join(d, "a5")
    r = subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-Wall", "-Wextra", "-Wno-unused-function",
                        "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-I", NET,
                        "-I", os.path.join(ROOT, "main", "app"), "-o", exe, src, CORE, CLAIM_C, JSON_C],
                       capture_output=True, text=True)
    if r.returncode:
        return None, "gather_apps does not build beside the core:\n" + r.stderr[-1500:]
    return exe, None


def a5_run(exe, rows, bodies="sec"):
    lines = ["r %s %s %d %d %d" % (s or "-", v or "-", ins, cd, hd) for s, v, ins, cd, hd in rows]
    lines += ["b %s" % k for k in bodies]
    r = subprocess.run([exe], input="".join(l + "\n" for l in lines), capture_output=True, text=True)
    got = {}
    for k, l in zip(bodies, r.stdout.splitlines()[len(rows):]):
        p = l.split(" ", 3)
        got[k] = (int(p[1]), int(p[2]), p[3]) if len(p) == 4 and p[0] == "GOT" else None
    return got, r.returncode


def a5_checks(exe, files):
    fails = []

    def ck(name, ok):
        RAN[0] += 1
        if not ok:
            fails.append(name)

    # ---- the stamp grammar, against the site's ----
    c = Studio(exe)
    try:
        def stamp(s):
            return c.op("@ stamp " + hx(s)) == "STAMP 1"
        good = ["v1.9.0+6eda042", "1.9.0+6eda042", "v1.9.0", "1.9.0", "v1.9.2+6b1d62a-dirty",
                "v1234.1234.1234+abcdef0-dirty"] + [v for _, v in SHELF]
        bad = ["v1.9.0+6EDA042", "v1.9.0+6eda04", "v1.9.0+6eda0423", "v1.9.0+", "+6eda042", "v1.9+6eda042",
               "v1.9.0+6eda042-clean", "v1.9.0+6eda042-dirty-dirty", "v1.9.0+6eda042-", "v1.9.0-rc1",
               "v1.9.0+6eda042\n", "v1.9.0+6eda042‮", "v1.9.0‮+6eda042", "v1.9.0 +6eda042",
               "v1.9.0+6eda042 ", "v12345.1.1+6eda042", "v1.9.0+6eda042+6eda042", "v1.9.0+g6eda04",
               "V1.9.0+6eda042", "", "vv1.9.0+6eda042", "v1.9.0+6eda042-dirtyx"]
        ck("A5 every shelf stamp (version + build tail) is a stamp the orb reports",
           all(stamp(s) for s in good))
        ck("A5 the hostile stamps are not (case, length, tail word, control and bidi bytes, spaces)",
           not any(stamp(s) for s in bad))
        ck("A5 one past the bound (30 bytes) is not a stamp", not stamp("v1234.1234.1234+abcdef0-dirty" + "0")
           and len("v1234.1234.1234+abcdef0-dirty") == 29)
        ck("A5 every stamp the orb lets through is one the site's APP_VERSION_RE reads",
           all(SITE_APP_VERSION_RE.fullmatch(s) for s in good))
        ck("A5 the bare version grammar is unchanged (work and declined still read it)",
           c.op("G " + hx("v1.9.0+6eda042"))[5:] == "0 0 0 0" and c.op("G " + hx("v1.9.0"))[5:] == "0 0 1 0")

        # ---- the body writers over the stamps (the core alone) ----
        apps = ";".join("%s=%s" % sv for sv in SHELF)
        want = [{"slug": s, "version": v} for s, v in SHELF]
        b = c.op("B %s" % kvs(ask=0, holds_fw="v1.9.5", holds_apps=apps, holds_free=1))
        j = json.loads(b.split(" ", 2)[2]) if b.startswith("BODY ") else {}
        ck("A5 the session body carries every shelf app with its stamp", j.get("apps") == want)
        r = c.op("E %s" % kvs(dl_id="d1", dl_ok=1, holds_fw="v1.9.5", holds_apps=apps, holds_free=1))
        j = json.loads(r.split(" ", 2)[2]) if r.startswith("BODY ") else {}
        ck("A5 a report's holds carry every shelf app with its stamp", j.get("holds", {}).get("apps") == want)
        r = c.op("C %s" % kvs(holds_fw="v1.9.5", holds_apps=apps, holds_free=1))
        j = json.loads(r.split(" ", 2)[2]) if r.startswith("BODY ") else {}
        ck("A5 the check-in carries every shelf app with its stamp", j.get("apps") == want)
        b = c.op("B %s" % kvs(ask=0, holds_fw="v1.9.5", holds_free=1,
                              holds_apps="clock=v1.9.0+6eda042;Evil=v1.0.0+6eda042;radar=v1.9.0+ZZZZZZZ;"
                                         "weather=v1.9.0+2df8ef6!;clock=v1.9.4+0000000"))
        j = json.loads(b.split(" ", 2)[2]) if b.startswith("BODY ") else {}
        ck("A5 one bad row among good ones is skipped, the rest kept (held still says held, a slug once)",
           j.get("apps") == [{"slug": "clock", "version": "v1.9.0+6eda042"},
                             {"slug": "weather", "version": "v1.9.0+2df8ef6", "held": True}])
    finally:
        c.close()

    # ---- the real gather_apps over Bronze's rows ----
    built, err = a5_build(files["main/net/orb_studio.c"])
    if not built:
        ck("A5: " + err, False)
        return fails
    bronze = [("menu", None, 1, 0, 0)] + [(s, v, 1, 1, 0) for s, v in SHELF]
    got, rc = a5_run(built, bronze)
    ck("A5 the glue ran clean under the sanitizers (rc %d)" % rc, rc == 0)
    names = {"s": "session", "e": "report", "c": "check-in"}
    bodies = {}
    for k in "sec":
        g = got.get(k)
        ok = bool(g) and g[0] == 7 and g[1] > 0
        j = {}
        if ok:
            try:
                j = json.loads(g[2])
                bodies[{"s": "session", "e": "report", "c": "checkin"}[k]] = g[2]
            except ValueError:
                ok = False
        listed = (j.get("holds", {}) if k == "e" else j).get("apps")
        ck("A5 Bronze's rows: the %s body lists all seven card apps with their stamps, menu not among them%s"
           % (names[k], "" if ok and listed == want or QUIET else "  (got %r)" % (g,)), ok and listed == want)
        ck("A5 Bronze's rows: every app in the %s body passes the site's slug and version grammar" % names[k],
           bool(listed) and all(SITE_SLUG_RE.match(a["slug"]) and SITE_APP_VERSION_RE.match(a["version"])
                                for a in listed))
    try:
        with open(SHELF_FIXTURE) as f:
            fixture = json.load(f)
    except (OSError, ValueError):
        fixture = None
    # D53 (app-platform-plan §0.17): the session body's `fetch` gained "approved", so the site's
    # golden body gains that fourth entry; the byte-for-byte assertion below is about the shelf's
    # apps, report and check-in, and the fetch list itself is pinned exactly by the session-body
    # check (line ~1051) and the drop-fetch mutant. The site lands the fourth kind out of band
    # (D53's "order of release"), so reconcile the fixture's fetch to the current contract here.
    if fixture is not None and isinstance(fixture.get("session"), str):
        fixture["session"] = fixture["session"].replace(
            '"fetch":["app","firmware","licence"]',
            '"fetch":["app","firmware","licence","approved"]')
    ck("A5 the bodies are byte for byte tests/fixtures/studio-shelf-bodies.json (the site's fixture)",
       fixture is not None and {k: fixture.get(k) for k in ("session", "report", "checkin")} == bodies)

    # hostile rows beside the good ones: each left out, the rest kept
    hostile = bronze + [("ghost", "v1.9.0+1111111", 0, 1, 0),        # not installed
                        ("noversion", None, 1, 1, 0),                # a scan row that never stamped one
                        ("long", "v1234.1234.1234+abcdef0-dirtyX" + "0" * 2, 1, 1, 0),   # cut by the buffer
                        ("long2", "v1234.1234.1234+abcdef0-dirty", 1, 1, 1),   # 29 bytes: kept, held
                        ("notcard", "v1.0.0+2222222", 1, 0, 0),      # a scan row off the carousel
                        ("bidi", "v1.0.0+3333333‮", 1, 1, 0)]
    got, rc = a5_run(built, hostile, "s")
    g = got.get("s")
    j = json.loads(g[2]) if g and g[1] > 0 else {}
    ck("A5 hostile rows (uninstalled, no stamp, too long to hold, off the carousel, bidi) are left out, "
       "the seven and the 29-byte stamp kept",
       rc == 0 and j.get("apps") == want + [{"slug": "long2", "version": "v1234.1234.1234+abcdef0-dirty", "held": True}])
    return fails


# --- V1916-seed-1-core: the site's three default apps (docs/specs/v1916-seed-1-core.md) -----
# The pair's hashes as the B8 fixtures name them, plus the apps the site's V16 answer brings.
VAPP = {"slug": "clock", "version": "v1.9.0", "size": 1276716, "sha256": "cd" * 32}
VTHM = {"name": "Skeleton", "size": 3495144, "sha256": "ef" * 32}
VCLK = dict(VAPP, themes=[VTHM])
VNEWS = {"slug": "news", "version": "v1.0.0", "size": 1000, "sha256": "ab" * 32, "themes": []}
VFLY = {"slug": "flights", "version": "v2.0.0", "size": 2000, "sha256": "12" * 32,
        "themes": [{"name": "one", "size": 10, "sha256": "34" * 32},
                   {"name": "two", "size": 20, "sha256": "56" * 32}]}


def v16_core_checks(exe):
    fails = []
    seen = []

    def ck(name, ok, got=""):
        RAN[0] += 1
        seen.append(name)
        if not ok:
            fails.append("%s  [got %s]" % (name, str(got)[:150]))

    c = Studio(exe)

    def seed(**kw):
        return json.dumps({"seed": kw}, separators=(",", ":")).encode("utf-8").hex()

    def dump(kind=0, **kw):
        return c.op("@ sdump 0 %d %s" % (kind, seed(**kw)))

    def steps(h, mark=0, note=0, **kw):
        return c.op("@ ssteps %d %d %d %d %d %s" % (h[0], h[1], h[2], mark, note, seed(**kw)))

    def line(s):
        return c.op("@ seedapp " + s.encode("utf-8").hex())

    def path(cap, sha, **kw):
        return c.op("@ spath %d %s %s" % (cap, sha, seed(**kw)))

    def note_of(d):
        return bytes.fromhex(d.split(" NOTE ")[-1][:-1]).decode() if " NOTE " in d else ""

    S3 = dict(app=VAPP, theme=VTHM, apps=[VCLK, dict(VNEWS), dict(VFLY)])
    PR = dict(app=VAPP, theme=VTHM, apps=[VCLK, dict(VNEWS)])
    bad = lambda d: d.startswith("SDUMP 2 on=1 full=0")     # the apps alone dropped
    d = dump(**S3)

    # 1-2. A well-formed three-app answer: the list, and every field the spec names.
    ck("V16 a three-app answer reads whole",
       d.startswith("SDUMP 2 on=1 full=1 n=3 app=1276716,%s th=1,3495144,%s upd=0"
                    % (VAPP["sha256"], VTHM["sha256"])), d)
    ck("V16 the three entries keep their slugs, versions, sizes, hashes and themes",
       (" A0 clock v1.9.0 1276716 %s 1 F0.0 Skeleton 3495144 %s" % (VAPP["sha256"], VTHM["sha256"])) in d
       and (" A1 news v1.0.0 1000 %s 0" % VNEWS["sha256"]) in d
       and (" A2 flights v2.0.0 2000 %s 2 F2.0 one 10 %s F2.1 two 20 %s"
            % (VFLY["sha256"], VFLY["themes"][0]["sha256"], VFLY["themes"][1]["sha256"])) in d, d)

    # 3-4. No apps at all, and apps that are not a list: the pair alone, and still a seed.
    p = dump(app=VAPP, theme=VTHM)
    ck("V16 a seed with no apps is the pair alone, in apps too",
       p.startswith("SDUMP 2 on=1 full=0 n=1") and (" A0 clock v1.9.0 1276716 %s 1" % VAPP["sha256"]) in p
       and (" F0.0 Skeleton 3495144 %s" % VTHM["sha256"]) in p, p)
    ck("V16 apps null, a number, a string, an object and empty all read as the pair alone",
       all(dump(app=VAPP, theme=VTHM, apps=a).startswith("SDUMP 2 on=1 full=0 n=1")
           for a in (None, 5, [], "clock", {})), p)

    # 5. One bad apps drops the apps alone: the pair, its theme and the seed itself stay on.
    d = dump(app=VAPP, theme=VTHM, mode="replace", apps=[dict(VCLK, slug="a b")])
    ck("V16 a bad apps drops the apps and keeps the pair, its theme, and the seed on",
       bad(d) and " app=1276716," in d and " th=1,3495144," in d and " on=1 " in d, d)

    # 6. The slug allow-list: the three names, lower case, and nothing else.
    ck("V16 the slug allow-list cuts an upper-case, an unknown, a spaced and a long slug",
       all(bad(dump(app=VAPP, theme=VTHM, apps=[a])) for a in (
           dict(VCLK, slug="CLOCK"), dict(VCLK, slug="timer"), dict(VCLK, slug="a b"),
           dict(VCLK, slug="c" * 33))), d)

    # 7. An entry that is not a whole app object is not a seed: themes are required, and so is
    #    every field the pair's own reader demands.
    ck("V16 an entry with no version, no themes, or themes not an array drops the apps",
       all(bad(dump(app=VAPP, theme=VTHM, apps=[a])) for a in (
           {"slug": "clock", "size": 1276716, "sha256": VAPP["sha256"], "themes": []},
           dict(VAPP), dict(VCLK, themes={"a": 1}))), d)

    # 8. The count caps, the size caps and the door's ceiling.
    ck("V16 four apps is not a seed, and three themes on one app is not a seed",
       bad(dump(app=VAPP, theme=VTHM, apps=[VCLK, dict(VNEWS), dict(VFLY),
                                            dict(VFLY, slug="flights", sha256="78" * 32)]))
       and bad(dump(app=VAPP, theme=VTHM, apps=[dict(VCLK, themes=[
           VTHM, dict(VTHM, name="b", sha256="78" * 32),
           dict(VTHM, name="c", sha256="79" * 32)])])), d)
    ck("V16 an app over the app door and a theme over the store door are not a seed",
       bad(dump(app=VAPP, theme=VTHM, apps=[dict(VCLK, size=3000001)]))
       and bad(dump(app=VAPP, theme=VTHM,
                    apps=[dict(VCLK, themes=[dict(VTHM, size=8519681)])])), d)

    # 9. The hashes are the site's: 64 lowercase hex, and no file of the seed shares one.
    ck("V16 an upper-case or short hash, and a file hash the pair already has, are not a seed",
       all(bad(dump(app=VAPP, theme=VTHM, apps=[a])) for a in (
           dict(VCLK, sha256=VAPP["sha256"].upper()), dict(VCLK, sha256="ab"),
           dict(VCLK, themes=[dict(VTHM, sha256=VTHM["sha256"].upper())]),
           dict(VCLK, themes=[dict(VTHM, sha256=VAPP["sha256"])]))), d)
    ck("V16 one app offered twice, and two entries sharing a hash, are not a seed",
       bad(dump(app=VAPP, theme=VTHM, apps=[VCLK, dict(VNEWS), dict(VNEWS, slug="flights")]))
       and bad(dump(app=VAPP, theme=VTHM,
                    apps=[VCLK, dict(VNEWS), dict(VFLY, sha256=VNEWS["sha256"])])), d)

    # 10-11. The list agrees with the pair: apps[0] is the clock and says what seed.app said.
    ck("V16 a clock entry that disagrees with seed.app, and a list with no clock first, are cut",
       bad(dump(app=VAPP, theme=VTHM, apps=[dict(VCLK, version="v2.0.0"), dict(VNEWS)]))
       and bad(dump(app=VAPP, theme=VTHM, apps=[dict(VNEWS), VCLK])), d)
    d = dump(app=VAPP, apps=[dict(VAPP, themes=[])])
    ck("V16 a pair with no theme and an entry with no theme agree, and the list is the seed",
       d.startswith("SDUMP 2 on=1 full=1 n=1 app=1276716,%s th=0,0,-" % VAPP["sha256"])
       and (" A0 clock v1.9.0 1276716 %s 0" % VAPP["sha256"]) in d, d)
    ck("V16 a pair with a theme and a clock entry without one is cut, and the other way round",
       bad(dump(app=VAPP, theme=VTHM, apps=[dict(VAPP, themes=[])]))
       and bad(dump(app=VAPP, apps=[VCLK])), d)

    # 12. The check-in answer reads the list as the session's does (BF13's rule, kept).
    ck("V16 the check-in's seed reads the apps list the same way",
       dump(kind=1, **S3).startswith("SDUMP 2 on=1 full=1 n=3"), dump(kind=1, **S3))
    # 13-14. Nothing held and nothing marked: every app, and its themes in their slots, in order.
    d = steps([0, 0, 0], **S3)
    ck("V16 a seed nothing is held of plans app, wear and file in the answer's own order",
       d.startswith("SSTEPS 6 0 0 0 0A0 0W0 1A0 2A0 2W0 2F1"), d)

    # 15. An app the owner keeps is left alone, and the clock's note is the one it always said.
    d = steps([1, 0, 0], note=1, **S3)
    ck("V16 the owner's clock is kept, fetches nothing, themes nothing, and is noted as before",
       d.startswith("SSTEPS 4 1 0 0 1A0 2A0 2W0 2F1") and note_of(d) == "this orb already has a clock", d)

    # 16-17. A held row the site replaces is fetched again with its themes; a newer card copy is not.
    d = steps([2, 0, 0], note=1, **PR)
    ck("V16 a held clock is replaced, its themes with it",
       d.startswith("SSTEPS 3 0 0 0 0A0 0W0 1A0"), d)
    d = steps([3, 0, 0], note=1, **PR)
    ck("V16 a clock the card holds newer is kept and the note says so",
       d.startswith("SSTEPS 1 3 0 0 1A0") and "newer" in note_of(d), d)

    # 18. The seed brought it, and it is gone: the owner removed it, so the seed leaves it off.
    d = steps([0, 0, 0], mark=1, note=1, **PR)
    ck("V16 an app the seed brought and the owner removed is left off and named in the note",
       d.startswith("SSTEPS 1 2 0 0 1A0") and "removed" in note_of(d), d)

    # 19. The owed theme of the owner's clock rides under the kept row, and a done theme is not owed.
    d = steps([1, 0, 0], mark=1, note=1, **PR)
    ck("V16 the theme owed by the row the seed brought rides under the kept app's row",
       d.startswith("SSTEPS 2 0 0 0 0W0 1A0"), d)
    d = steps([1, 0, 0], mark=9, note=1, **PR)
    ck("V16 a theme the mark says is done is never offered again",
       d.startswith("SSTEPS 1 0 0 0 1A0"), d)
    d = steps([1, 0, 0], mark=3, note=1, **PR)
    ck("V16 the mark's other bit: a removed news leaves the clock's owed theme alone",
       d.startswith("SSTEPS 1 0 2 0 0W0") and "news" in note_of(d), d)

    # 20. A have outside the enum is the owner's: nothing of it is touched.
    d = steps([9, 0, 0], note=1, **PR)
    ck("V16 a have outside the enum counts as the owner's app",
       d.startswith("SSTEPS 1 1 0 0 1A0"), d)

    # 21. A kept app that is not the clock gets its own word with the slug in it, and the note is
    #      the first kept app's in the answer's order.
    d = steps([0, 1, 0], note=1, **S3)
    ck("V16 a kept app that is not the clock is named by its word",
       d.startswith("SSTEPS 5 0 1 0 0A0 0W0 2A0 2W0 2F1") and "news" in note_of(d), d)
    d = steps([1, 1, 0], note=1, **S3)
    ck("V16 the note is the first kept app's, in the answer's order",
       d.startswith("SSTEPS 3 1 1 0 2A0") and note_of(d) == "this orb already has a clock", d)

    # 22. The pair alone still plans the two steps it always planned, and says nothing else.
    d = steps([0, 0, 0], app=VAPP, theme=VTHM)
    ck("V16 the pair alone still plans its app and its wear, and keeps nothing",
       d == "SSTEPS 2 0 0 0 0A0 0W0", d)

    # 23-24. The three doors, and nothing written into a buffer too small for them.
    ck("V16 the seed's doors are the clock's app, the clock's worn theme, and any other file's hash",
       path(40, VAPP["sha256"], **S3) == "SPATH 1 /api/orb/v1/seed/app"
       and path(40, VTHM["sha256"], **S3) == "SPATH 1 /api/orb/v1/seed/theme"
       and path(90, VNEWS["sha256"], **S3) == "SPATH 1 /api/orb/v1/seed/" + VNEWS["sha256"], d)
    ck("V16 a door too small for the buffer, and a hash that is not one, write nothing",
       path(20, VAPP["sha256"], **S3) == "SPATH 0 -" and path(40, "zz", **S3) == "SPATH 0 -"
       and path(40, VTHM["sha256"], app=VAPP, theme=VTHM,
                apps=[dict(VCLK, themes=[VTHM, dict(VTHM, name="b", sha256="78" * 32)])])
       == "SPATH 1 /api/orb/v1/seed/theme", d)
    VN3, VN4 = "34" * 32, "56" * 32
    c.op("@ sax")

    # 25-26. The cable's SEEDAPP line: one, two and three hashes, and the list it builds.
    l1 = line("clock " + VAPP["sha256"])
    l2 = line("news " + VNEWS["sha256"])
    l3 = line("clock %s %s %s" % (VAPP["sha256"], VTHM["sha256"], VN3))
    l4 = line("flights %s %s" % (VFLY["sha256"], VN4))
    ck("V16 the staging line takes one, two and three hashes and replaces a slug in place",
       l1.startswith("SEEDA OK 1 clock:0:%s:-:-" % VAPP["sha256"])
       and l2 == "SEEDA OK 2 clock:0:%s:-:- news:0:%s:-:-" % (VAPP["sha256"], VNEWS["sha256"])
       and l3 == "SEEDA OK 2 clock:2:%s:%s:%s news:0:%s:-:-" % (
           VAPP["sha256"], VTHM["sha256"], VN3, VNEWS["sha256"])
       and l4 == "SEEDA OK 3 clock:2:%s:%s:%s news:0:%s:-:- flights:1:%s:%s:-" % (
           VAPP["sha256"], VTHM["sha256"], VN3, VNEWS["sha256"], VFLY["sha256"], VN4), l4)
    ck("V16 the staging line cuts what it must and leaves the list it was given",
       all(line(b).startswith("SEEDA bad-app 3 clock:2:") for b in (
           "clock", "clock ab", "clock " + VAPP["sha256"] + " zz",
           "clock %s %s %s %s" % (VAPP["sha256"], VTHM["sha256"], VN3, VN4),
           "clock %s %s %s " % (VAPP["sha256"], VTHM["sha256"], VN3)))
       and c.op("@ sax") == "SAX 0"
       and all(line(b).startswith("SEEDA bad-app 0") for b in (
           "CLOCK " + VAPP["sha256"], "timer " + VAPP["sha256"], "a b " + VAPP["sha256"],
           "c" * 33 + " " + VAPP["sha256"], " " + "clock " + VAPP["sha256"]))
       and c.op("@ sax") == "SAX 0" and line("-") == "SEEDA bad-app 0", line("clock"))
    ck("V16 the staging line lower-cases a hash the manager typed upper case",
       line("clock " + VAPP["sha256"].upper()).startswith(
           "SEEDA OK 1 clock:0:%s:-:-" % VAPP["sha256"]), line("clock"))

    # 27. The NVS record: the list writes, reads back whole, and the cap is the record's own.
    want = "clock:%s:%s:%s news:%s flights:%s:%s" % (
        VAPP["sha256"], VTHM["sha256"], VN3, VNEWS["sha256"], VFLY["sha256"], VN4)
    c.op("@ seedapp " + ("clock %s %s %s" % (VAPP["sha256"], VTHM["sha256"], VN3)).encode("utf-8").hex())
    c.op("@ seedapp " + ("news %s" % VNEWS["sha256"]).encode("utf-8").hex())
    c.op("@ seedapp " + ("flights %s %s" % (VFLY["sha256"], VN4)).encode("utf-8").hex())
    rec = c.op("@ sawrite 640")
    ck("V16 the record writes the list, and reads back the list it wrote",
       rec == "SAWR %d %s-" % (len(want), want.encode("utf-8").hex())
       and c.op("@ saread " + want.encode("utf-8").hex()) == "SARD 1 3 clock:2:%s:%s:%s news:0:%s:-:-"
       " flights:1:%s:%s:-" % (VAPP["sha256"], VTHM["sha256"], VN3, VNEWS["sha256"],
                               VFLY["sha256"], VN4), rec[:80])
    ck("V16 the record's cap is the bytes and the NUL, and an empty list writes nothing",
       c.op("@ sawrite %d" % len(want)) == "SAWR 0 -"
       and c.op("@ sawrite %d" % (len(want) + 1)).startswith("SAWR %d " % len(want))
       and c.op("@ sawrite 40") == "SAWR 0 -"
       and c.op("@ sax") == "SAX 0" and c.op("@ sawrite 640") == "SAWR 0 -", rec[:40])
    ck("V16 the record cuts every shape a hostile storage could hold",
       all(c.op("@ saread " + t.encode("utf-8").hex()) == "SARD 0 0" for t in (
           "clock:%s " % VAPP["sha256"], "clock:%s  news:%s" % (VAPP["sha256"], VNEWS["sha256"]),
           "clock:%s" % VAPP["sha256"].upper(),
           "clock:%s:%s:%s:%s" % (VAPP["sha256"], VTHM["sha256"], VN3, VN4),
           "clock:%s clock:%s" % (VAPP["sha256"], VNEWS["sha256"]), "news %s" % VNEWS["sha256"],
           "news:%s:%s clock:%s" % (VNEWS["sha256"], VAPP["sha256"].upper(), VAPP["sha256"]),
           " ", "x", ":%s" % VAPP["sha256"], "clock:%s:%s" % (VAPP["sha256"], "ab")))
       and c.op("@ saread 0000") == "SARD 0 0"
       and c.op("@ saread " + ("c" * 700).encode("utf-8").hex()) == "SARD 0 0", c.op("@ saread 20"))
    want2 = "clock:%s news:%s" % (VAPP["sha256"], VNEWS["sha256"])
    ck("V16 a record of apps with no themes at all round-trips",
       c.op("@ seedapp " + ("clock %s" % VAPP["sha256"]).encode("utf-8").hex()).startswith("SEEDA OK 1")
       and c.op("@ seedapp " + ("news %s" % VNEWS["sha256"]).encode("utf-8").hex()).startswith("SEEDA OK 2")
       and c.op("@ sawrite 640") == "SAWR %d %s-" % (len(want2), want2.encode("utf-8").hex())
       and c.op("@ saread " + want2.encode("utf-8").hex()) == "SARD 1 2 clock:0:%s:-:- news:0:%s:-:-" % (
           VAPP["sha256"], VNEWS["sha256"]), c.op("@ sawrite 640"))

    # 28. The order's own rules: an unlinked order takes the list, a clock must agree with it.
    c.op("@ seedapp " + ("clock %s %s" % (VAPP["sha256"], VTHM["sha256"])).encode("utf-8").hex())
    ck("V16 an unlinked order takes the list, a linked one takes none, and a clock that lies is cut",
       c.op("@ saord 2 %s %s" % (VAPP["sha256"], VTHM["sha256"])) == "SAORD OK"
       and c.op("@ saord 1 %s %s" % (VAPP["sha256"], VTHM["sha256"])) == "SAORD bad-app"
       and c.op("@ saord 0 %s %s" % (VAPP["sha256"], VTHM["sha256"])) == "SAORD bad-app"
       and c.op("@ saord 2 %s %s" % (VNEWS["sha256"], VTHM["sha256"])) == "SAORD bad-app"
       and c.op("@ saord 2 %s %s" % (VAPP["sha256"], VN3)) == "SAORD bad-app"
       and c.op("@ sax") == "SAX 0"
       and c.op("@ saord 2 %s %s" % (VAPP["sha256"], VTHM["sha256"])) == "SAORD OK",
       c.op("@ saord 2 %s %s" % (VAPP["sha256"], VTHM["sha256"])))

    # 29. order_seed with no answer: the pair off the order, the list off the record, nothing at all
    #     for an order that is not the cable's.
    d = c.op("@ oseedx 2 %s %s" % (VAPP["sha256"], VTHM["sha256"]))
    ck("V16 an unlinked order with no record seeds the pair, sized for each answer's length",
       d.startswith("SDUMP -3 on=1 full=0 n=1 app=0,%s th=1,0,%s upd=-1"
                    % (VAPP["sha256"], VTHM["sha256"]))
       and (" A0 clock - 0 %s 1 F0.0 - 0 %s" % (VAPP["sha256"], VTHM["sha256"])) in d, d)
    c.op("@ seedapp " + ("clock %s %s" % (VAPP["sha256"], VTHM["sha256"])).encode("utf-8").hex())
    c.op("@ seedapp " + ("news %s" % VNEWS["sha256"]).encode("utf-8").hex())
    d = c.op("@ oseedx 2 %s %s" % (VAPP["sha256"], VTHM["sha256"]))
    ck("V16 the record's own order and hashes are what the order seeds, and a linked order seeds none",
       d.startswith("SDUMP -3 on=1 full=1 n=2 ")
       and (" A1 news - 0 %s 0" % VNEWS["sha256"]) in d
       and c.op("@ oseedx 1 %s %s" % (VAPP["sha256"], VTHM["sha256"])).startswith("SDUMP -3 on=0")
       and c.op("@ oseedx 0 %s %s" % (VAPP["sha256"], VTHM["sha256"])).startswith("SDUMP -3 on=0"), d)
    c.op("@ sax")
    return fails


def v16_checks(files):
    fails = []

    def ck(name, ok, got=""):
        RAN[0] += 1
        if not ok:
            fails.append("%s  [got %s]" % (name, str(got)[:150]))

    core = files["main/net/orb_studio_core.c"]
    wj = files[WJ]

    # 30. The two-line seed is read exactly as it always was: the same pair, the same theme object.
    ck("V16 the two-line seed still reads through the pair helper and the same theme object",
       core.count("seed_pair_fill") == 2 and 'seen == 15u && !strcmp(slug, "clock")' in core
       and core.count("s->full = true;") == 1 and "s->full = false;" in core
       and core.count("read_seed_apps_entry") == 2, "")
    ck("V16 the four seed words are the file's, APPNAME where the spec fills one, no em dash",
       all('{"text": "%s"}' % t in wj for t in (
           "this orb already has APPNAME",
           "APPNAME was removed from this orb, so the seed left it off",
           "this orb has a newer APPNAME than the seed",
           "that theme file is for another app; nothing was worn"))
       and all("\u2014" not in l for l in wj.splitlines() if '"orb.link.seed-' in l)
       and all('"orb.link.seed-%s"' % w in wj for w in
               ("has-app", "removed", "newer", "theme-other-app")), "")
    return fails


def v16_cable_checks(files):
    """v1916-seed-3: SEEDAPP over the cable, and the order that carries the list it was given
    (docs/specs/v1916-seed-1-core.md "The cable's app list", bf-v191 firmware §5/§13). The page
    sends one SEEDAPP line per app BEFORE SEED; the orb stages them in RAM, SEED commits both
    records in one nvs_commit, and the order's boot builds the whole seed with them. A firmware
    without the verb ignores the lines and takes SEED exactly as before."""
    fails = []

    def ck(name, ok, got=""):
        RAN[0] += 1
        if not ok:
            fails.append("%s  [got %s]" % (name, str(got)[:160]))

    AK = "ORB_STUDIO_ORDER_APPS_KEY"
    raw = files[G]
    glue = code_only(raw)
    netc = code_only(files["main/net/orb_net.c"])
    words = files["main/net/orb_claim_words.h"]
    fns = functions(glue)
    nfn = functions(netc)
    dis = nfn.get("dispatch_serial_cmd", "")
    sa = fns.get("orb_studio_seedapp_serial", "")
    ss = fns.get("orb_studio_seed_serial", "")
    op = fns.get("order_put", "")
    og = fns.get("order_get", "")
    ag = fns.get("order_apps_get", "")
    ini = fns.get("orb_studio_init", "")
    ro = fns.get("run_order", "")
    oc = fns.get("order_clear", "")
    nr = fns.get("orb_studio_nvs_on_radio", "")

    # 1. the verb: seven bytes, the studio's answer printed as SEED's is, and SEED's four never meet
    ck("V16 cable SEEDAPP dispatches beside SEED and prints the studio's one answer",
       re.search(r'if \(vlen == 7 && !memcmp\(line, "SEEDAPP", 7\)\) \{\s*ESP_LOGI\(TAG, "%s", '
                 r'orb_studio_seedapp_serial\(vlen < strlen\(line\) \? operand : NULL\)\);\s*return true;', dis) is not None
       and dis.count("orb_studio_seedapp_serial(") == 1 and netc.count("orb_studio_seedapp_serial(") == 1
       and -1 < dis.find('"SEEDAPP"') < dis.find('"SEED", 4')
       and re.search(r'if \(vlen == 4 && !memcmp\(line, "SEED", 4\)\)', dis) is not None,
       [len(dis), dis.find('"SEEDAPP"'), dis.find('"SEED", 4')])
    ck("V16 cable the verb is declared beside SEED's and stubbed for a build with no radio",
       re.search(r"const char \*orb_studio_seedapp_serial\(const char \*operand\);", files["main/net/orb_studio.h"]) is not None
       and 'return "SEEDAPP-NAK bad-app"; }' in raw)

    # 2. the staging: RAM only, and it belongs to the two serial verbs alone
    ck("V16 cable SEEDAPP stages the line in the stage and touches no flash",
       bool(sa) and "orb_studio_core_seedapp_line(operand, &s_seed_stage)" in sa
       and 'return "SEEDAPP-ACK"' in sa and 'return "SEEDAPP-NAK bad-app"' in sa
       and "nvs" not in sa and "order_put(" not in sa and "s_order" not in sa,
       sa[:120])
    ck("V16 cable the stage is the two serial verbs' own",
       sorted(n for n, b in fns.items() if "s_seed_stage" in b) == ["orb_studio_seed_serial", "orb_studio_seedapp_serial"]
       and re.search(r"EXT_RAM_BSS_ATTR static orb_studio_order_apps_t s_seed_stage;", raw) is not None,
       sorted(n for n, b in fns.items() if "s_seed_stage" in b))

    # 3. every way out of SEED leaves no staged app behind
    clears = [m.start() for m in re.finditer(r"memset\(&s_seed_stage, 0, sizeof s_seed_stage\);", ss)]
    answers = [m.start() for m in re.finditer(r'return "SEED', ss)]
    ck("V16 cable every SEED answer is preceded by the stage's clear, and there is one clear per path",
       len(clears) == 3 and len(answers) == 7 and all(any(c < r for c in clears) for r in answers),
       (len(clears), len(answers)))
    ck("V16 cable the accepted list is the copy SEED commits, so a refused SEED leaves no stale one",
       re.search(r"s_commit_apps = s_seed_stage;\s*memset\(&s_seed_stage, 0, sizeof s_seed_stage\);", ss) is not None
       and re.search(r"EXT_RAM_BSS_ATTR static orb_studio_order_apps_t s_commit_apps;", raw) is not None
       and re.search(r"memset\(&s_commit_apps, 0, sizeof s_commit_apps\);\n    return \"SEED-ACK\";", ss) is not None)

    # 4/5. the order of SEED's checks, and what the commit holds
    ck("V16 cable the staged list is checked before the order is written, and the ACK comes after it",
       -1 < ss.find("orb_studio_core_order_apps_check(&o, &s_seed_stage)") < ss.find('return "SEED-NAK bad-app";') <
       ss.find("if (seed_has_clock())") < ss.find("order_put(&o, ") and
       -1 < ss.find("if (order_put(&o, ") < ss.rfind('return "SEED-ACK";') and
       ss.find('return "SEED-NAK bad-origin";') < ss.find('return "SEED-NAK bad-app";'))
    ck("V16 cable order_put writes or erases the apps record in the order's one commit",
       op.count("nvs_commit(h)") == 1 and
       -1 < op.find("nvs_set_blob(h, ST_KEY_ORDER") < op.find(AK) < op.find("nvs_commit(h)") and
       "nvs_erase_key(h, " + AK + ")" in op and
       "orb_studio_core_order_apps_write(x, s_apps_rec, sizeof s_apps_rec)" in op and
       re.search(r"EXT_RAM_BSS_ATTR static char s_apps_rec\[ORB_STUDIO_ORDER_APPS_REC_MAX \+ 1\];", raw) is not None,
       (op.count("nvs_commit(h)"), op.find(AK), op.find("nvs_commit(h)")))

    # 6. the write's owners are unchanged: the radio task's turn and the serial verb
    ck("V16 cable the order and its list go to flash from the radio task's turn and the serial verb alone",
       sorted(n for n, b in fns.items() if "order_put(" in b) == ["orb_studio_nvs_on_radio", "orb_studio_seed_serial"],
       sorted(n for n, b in fns.items() if "order_put(" in b))

    # 7. boot: the list is read with the order, a bad one goes, the give-up says its own word
    ck("V16 cable boot reads the list with the order and keeps the order when the list will not read",
       "order_get(h, &o, &garbage, &s_order_apps, &apps_bad)" in ini and
       "orb_studio_order_apps_t *apps, bool *apps_bad)" in raw and
       "order_apps_get(h, apps)" in og and "o->kind != ORB_STUDIO_ORDER_UNLINKED" in og and
       re.search(r"if \(apps_bad\) \{\s*if \(nvs_erase_key\(h, " + AK + r"\) == ESP_OK\) \(void\)nvs_commit\(h\);", ini) is not None and
       '"seed order: the app list is unreadable; the clock alone"' in ini and ag.count("nvs_get_blob") == 2,
       [ini.find("if (apps_bad)"), og.find(AK)])
    ck("V16 cable a record beside a LINKED order is ignored and erased",
       "o.kind == ORB_STUDIO_ORDER_LINKED" in ini and "claim's order; erased" in ini)
    ck("V16 cable the give-up erases both records and picks the apps word when the order carried a list",
       re.search(r"orb_link_badge_note\(s_order_apps\.n \? ORB_STUDIO_W_SEED_GAVE_UP_APPS : ORB_STUDIO_W_SEED_GAVE_UP, 10000\);\s*"
                 r"if \(nvs_erase_key\(h, " + AK + r"\) == ESP_OK\) \(void\)nvs_commit\(h\);\s*"
                 r"memset\(&s_order_apps, 0, sizeof s_order_apps\);", ini) is not None and
       '#define ORB_STUDIO_W_SEED_GAVE_UP_APPS "Couldn\'t get the starter apps: install them from Orb Manager"' in words and
       all("\u2014" not in l for l in words.splitlines() if "GAVE_UP" in l))

    # 8. the order's run: the whole seed, from two statics, over the same anonymous client
    ck("V16 cable the order's boot builds the whole seed and still runs it token-less",
       "orb_studio_core_order_seed(&o, apps.n ? &apps : NULL, &sd)" in ro and
       "seed_alone(&sd, client_anon(o.origin), true)" in ro and
       re.search(r"EXT_RAM_BSS_ATTR static orb_studio_order_t o;", ro) is not None and
       re.search(r"EXT_RAM_BSS_ATTR static orb_studio_order_apps_t apps;", ro) is not None and
       re.search(r"lock\(\);\s*const bool ok = orb_studio_core_order_boot\(&s_order\);\s*o = s_order;\s*apps = s_order_apps;", ro) is not None,
       ro[:160])
    ck("V16 cable the list is cleared with the order, and the radio task's write carries both",
       re.search(r"memset\(&s_order, 0, sizeof s_order\);\s*memset\(&s_order_apps, 0, sizeof s_order_apps\);", oc) is not None and
       "s_pend_apps = s_order_apps;" in nr and
       re.search(r"order_put\(o\.kind == ORB_STUDIO_ORDER_NONE \? NULL : &o,\s*o\.kind == ORB_STUDIO_ORDER_NONE \? NULL :"
                 r" \(s_pend_apps\.n \? &s_pend_apps : NULL\)\)", nr) is not None and
       re.search(r"EXT_RAM_BSS_ATTR static orb_studio_order_apps_t s_pend_apps;", raw) is not None,
       [oc.count("memset"), nr.find("s_pend_apps")])
    return fails


# ---- v1.9.16 bench: the site's own parsers, ported -----------------------------------------------
# orb-os-net src/lib/orb-delivery.ts parseSessionBody / parseCheckinBody (with asApps, asThemes,
# asCheckinHolds, asBool) and src/lib/orb-work.ts asLan / asFetch, read key by key. The site
# refuses with a 400 whatever these refuse, and a 400 on a session or check-in is the whole road
# closed: v1.9.16 sent "reach":1, the site's asBool wants true or false, and every session and
# check-in was turned away on the bench. Every body the core writes is run through them here.
SITE_SLUG = re.compile(r"[a-z0-9_-]{1,32}")
SITE_THEME_ID = re.compile(r"[a-z0-9_-]{1,64}")
SITE_APP_VER = re.compile(r"v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:\+[0-9a-f]{7}(?:-dirty)?)?")
SITE_FW = re.compile(r"v\d{1,2}\.\d{1,2}\.\d{1,2}(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9a-f]{7}(?:-dirty)?)?")
SITE_WAKE = re.compile(r"[a-z0-9_-]{1,32}")
SITE_FETCH = ("app", "firmware", "licence", "approved")
SITE_RESET = ("poweron", "panic", "brownout", "wdt", "sw", "other")


class SiteRefusal(Exception):
    pass


def _site_obj(text):
    def no_dupes(pairs):
        keys = [k for k, _ in pairs]
        if len(set(keys)) != len(keys):
            raise SiteRefusal("names a key twice")
        return dict(pairs)
    try:
        row = json.loads(text, object_pairs_hook=no_dupes)
    except ValueError:
        raise SiteRefusal("not one JSON object")
    if not isinstance(row, dict):
        raise SiteRefusal("not one JSON object")
    return row


def _only(row, keys, what):
    if not isinstance(row, dict):
        raise SiteRefusal("%s must be an object" % what)
    for k in row:
        if k not in keys:
            raise SiteRefusal('%s does not take "%s"' % (what, k))


def _int(v, lo, hi, what):
    if type(v) is not int or not lo <= v <= hi:          # a bool is not a number (JS typeof)
        raise SiteRefusal("%s must be a whole number" % what)


def _bool(v, what):
    if type(v) is not bool:
        raise SiteRefusal('"%s" must be true or false' % what)


def _apps(v, what):
    if not isinstance(v, list) or len(v) > 32:
        raise SiteRefusal(what)
    slugs = []
    for i, a in enumerate(v):
        _only(a, ("slug", "version", "held"), "%s[%d]" % (what, i))
        if not isinstance(a.get("slug"), str) or not SITE_SLUG.fullmatch(a["slug"]):
            raise SiteRefusal("%s[%d].slug" % (what, i))
        if not isinstance(a.get("version"), str) or not SITE_APP_VER.fullmatch(a["version"]):
            raise SiteRefusal("%s[%d].version" % (what, i))
        if "held" in a and a["held"] is not True:
            raise SiteRefusal("%s[%d].held" % (what, i))
        slugs.append(a["slug"])
    if len(set(slugs)) != len(slugs):
        raise SiteRefusal("%s names an app twice" % what)


def _themes(v, what, face=False):
    if not isinstance(v, list) or len(v) > 64:
        raise SiteRefusal(what)
    for i, t in enumerate(v):
        _only(t, ("id", "serial", "app") + (("faceS",) if face else ()), "%s[%d]" % (what, i))
        if not isinstance(t.get("id"), str) or not SITE_THEME_ID.fullmatch(t["id"]):
            raise SiteRefusal("%s[%d].id" % (what, i))
        _int(t.get("serial"), 0, 0xffffffff, "%s[%d].serial" % (what, i))
        if "app" in t and (not isinstance(t["app"], str) or not SITE_SLUG.fullmatch(t["app"])):
            raise SiteRefusal("%s[%d].app" % (what, i))
        if "faceS" in t:
            _int(t["faceS"], 0, 86400, "%s[%d].faceS" % (what, i))
    if face and len({t["id"] for t in v}) != len(v):
        raise SiteRefusal("%s names a theme twice" % what)


def _lan(v):
    _only(v, ("ip",), "lan")
    ip = v.get("ip")
    if not isinstance(ip, str) or not 0 < len(ip.encode()) <= 15:
        raise SiteRefusal("lan.ip")


def _fetch(v):
    if not isinstance(v, list) or len(v) > 4 or any(k not in SITE_FETCH for k in v) or len(set(v)) != len(v):
        raise SiteRefusal("fetch")


def _firmware(v):
    if not isinstance(v, str) or len(v) > 31 or not SITE_FW.fullmatch(v):
        raise SiteRefusal("firmware")


def site_session(text):
    """None when the site's parseSessionBody takes `text`, else why it answers 400."""
    try:
        if len(text.encode()) > 4096:
            raise SiteRefusal("over the door's 4096 bytes")
        row = _site_obj(text)
        _only(row, ("firmware", "apps", "freeKb", "ask", "themes", "lan", "fetch", "reach"), "session call")
        _firmware(row.get("firmware"))
        _apps(row.get("apps"), "apps")
        _int(row.get("freeKb"), 0, 16777215, "freeKb")
        if "ask" in row: _bool(row["ask"], "ask")
        if "themes" in row: _themes(row["themes"], "themes")
        if "lan" in row: _lan(row["lan"])
        if "fetch" in row: _fetch(row["fetch"])
        if "reach" in row: _bool(row["reach"], "reach")
    except SiteRefusal as e:
        return str(e)
    return None


def site_checkin(text):
    """None when the site's parseCheckinBody takes `text`, else why it answers 400."""
    try:
        if len(text.encode()) > 4096:
            raise SiteRefusal("over the door's 4096 bytes")
        row = _site_obj(text)
        _only(row, ("firmware", "apps", "freeKb", "telemetry", "holds", "lan", "themes", "reach", "wake"), "check-in")
        if row.get("telemetry") is not False:
            t = row.get("telemetry")
            _only(t, ("uptimeS", "resets", "lastReset", "heapMinKb"), "telemetry")
            if t.get("lastReset") not in SITE_RESET:
                raise SiteRefusal("telemetry.lastReset")
            _int(t.get("uptimeS"), 0, 0xffffffff, "telemetry.uptimeS")
            _int(t.get("resets"), 0, 255, "telemetry.resets")
            _int(t.get("heapMinKb"), 0, 65535, "telemetry.heapMinKb")
        _firmware(row.get("firmware"))
        _apps(row.get("apps"), "apps")
        _int(row.get("freeKb"), 0, 16777215, "freeKb")
        if "holds" in row:
            hd = row["holds"]
            _only(hd, ("firmware", "apps", "themes", "freeKb"), "holds")
            if "firmware" in hd: _firmware(hd["firmware"])
            if "apps" in hd: _apps(hd["apps"], "holds.apps")
            if "freeKb" in hd: _int(hd["freeKb"], 0, 16777215, "holds.freeKb")
            if "themes" in hd: _themes(hd["themes"], "holds.themes", face=True)
        if "lan" in row: _lan(row["lan"])
        if "themes" in row: _themes(row["themes"], "themes")
        if "reach" in row: _bool(row["reach"], "reach")
        if "wake" in row and (not isinstance(row["wake"], str) or not SITE_WAKE.fullmatch(row["wake"])):
            raise SiteRefusal('"wake" must be 1 to 32 of a-z, 0-9, - and _')
    except SiteRefusal as e:
        return str(e)
    return None


def site_report(text):
    """None when the site's parseReportBody takes a HOLDS-ONLY `text`, else why it answers 400.
    v1.9.16 bench round 2 (R1b prep): the report an app-list change posts at once is this shape,
    {"holds":{...}}; the port covers the top level and the holds arm (asHolds, whose themes are
    asThemes: id, serial, app, no faceS). The delivery/app/step arms are not ported here."""
    try:
        if len(text.encode()) > 4096:
            raise SiteRefusal("over the door's 4096 bytes")
        row = _site_obj(text)
        _only(row, ("delivery", "app", "step", "declined", "holds", "seed", "work", "pace"), "report")
        if not row:
            raise SiteRefusal("A report needs at least one of its keys.")
        if set(row) != {"holds"}:
            raise SiteRefusal("the port reads holds-only reports")
        hd = row["holds"]
        _only(hd, ("firmware", "apps", "themes", "freeKb"), "holds")
        if "firmware" in hd: _firmware(hd["firmware"])
        if "apps" in hd: _apps(hd["apps"], "holds.apps")
        if "freeKb" in hd: _int(hd["freeKb"], 0, 16777215, "holds.freeKb")
        if "themes" in hd: _themes(hd["themes"], "holds.themes")
    except SiteRefusal as e:
        return str(e)
    return None


def site_contract_checks(exe):
    fails = []

    def ck(name, ok, got=""):
        RAN[0] += 1
        if not ok:
            fails.append("%s  [got %s]" % (name, str(got)[:160]))

    # the port itself refuses what the site's own tests pin (orb-os-net tests/sv2-reach.test.ts:266)
    base_s = '{"firmware":"v1.9.16+e04d7ec","apps":[],"freeKb":20480'
    ck("site port: a session with reach 1 is refused, as the site's test pins",
       site_session(base_s + ',"reach":1,"ask":false}') == '"reach" must be true or false')
    ck("site port: a session with reach true is taken", site_session(base_s + ',"reach":true,"ask":false}') is None)
    ck("site port: a check-in naming reach twice is refused",
       site_checkin(base_s + ',"telemetry":false,"reach":true,"reach":false}') == "names a key twice")
    ck("site port: an unknown key is refused", site_session(base_s + ',"caps":[]}') is not None)

    c = Studio(exe)
    try:
        apps = "clock=v1.9.16+80694b6;weather=v1.9.7+f53841a!;news=v1.9.16+0f6a188"
        themes = ";".join("%s-t%02d-1a2b3c4d5e60=%d=%s" % (a, i, 100 + i, a) for i in range(30) for a in ("clock", "news"))
        few = "clock-skeleton-1a2b3c4d5e60=7=clock;news-scope-f3481efe73d0=9=news"
        cases = []
        for reach in (0, 1, 2):
            for th in ("-", "", few, themes):
                for tapp in (0, 1):
                    common = dict(holds_fw="v1.9.16+e04d7ec", holds_apps=apps, holds_free=16777215,
                                  holds_reach=reach, holds_themes=th, holds_theme_app=tapp, holds_lan="192.168.2.32")
                    cases.append(("session reach=%d themes=%d app=%d" % (reach, len(th), tapp), "B",
                                  dict(common, ask=1, holds_fetch=1)))
                    cases.append(("check-in reach=%d themes=%d app=%d tel" % (reach, len(th), tapp), "C",
                                  dict(common, tel=1, up=4294967295, resets=999, last="panic", heap=99999,
                                       holds_wake="send_theme")))
                    cases.append(("check-in reach=%d themes=%d app=%d face" % (reach, len(th), tapp), "C",
                                  dict(common, tel=0, holds_wake="abcdefghijklmnopqrstuvwxyz012345",
                                       holds_face=",".join(str(90000 if i % 3 == 0 else -1) for i in range(80)))))
        refused, saw_true, saw_false = [], 0, 0
        for name, op, kw in cases:
            r = c.op("%s %s" % (op, kvs(**kw)))
            if not r.startswith("BODY "):
                refused.append("%s: no body (%s)" % (name, r[:40]))
                continue
            text = r.split(" ", 2)[2]
            why = (site_session if op == "B" else site_checkin)(text)
            if why:
                refused.append("%s: %s" % (name, why))
                continue
            j = json.loads(text)
            saw_true += j.get("reach") is True
            saw_false += j.get("reach") is False
            if kw["holds_reach"] == 0 and "reach" in j:
                refused.append("%s: reach said though unsaid" % name)
        ck("site contract: every session and check-in the core writes (%d bodies: reach on/off/unsaid, no card, "
           "an empty card, two themes, 60 themes cut to fit, the app key, lan, fetch, telemetry at its limits, "
           "the face arm, the longest wake) is one the site's parsers take" % len(cases), not refused, refused[:3])
        ck("site contract: the switch rides as a JSON boolean, true and false both seen",
           saw_true == saw_false == len(cases) // 3, (saw_true, saw_false))
        # v1.9.16 bench round 2 (R1b prep): the holds-only report an uninstall now posts at once
        rrefused, rn = [], 0
        for th in ("-", "", few, themes):
            for tapp in (0, 1):
                for ap in (apps, "clock=v1.9.16+80694b6", ""):
                    kw = dict(holds_fw="v1.9.16+e04d7ec", holds_apps=ap, holds_free=16777215,
                              holds_themes=th, holds_theme_app=tapp, holds_lan="192.168.2.32", holds_fetch=1)
                    r = c.op("E %s" % kvs(**kw))
                    rn += 1
                    if not r.startswith("BODY "):
                        rrefused.append("report themes=%d: no body (%s)" % (len(th), r[:40]))
                        continue
                    text = r.split(" ", 2)[2]
                    why = site_report(text)
                    if why:
                        rrefused.append("report themes=%d apps=%r: %s" % (len(th), ap[:20], why))
        ck("site contract: every holds-only report the core writes (%d bodies: no card, an empty card, two "
           "themes, 60 cut to fit, the app key, three app lists down to none) is one parseReportBody takes" % rn,
           not rrefused, rrefused[:3])
        ck("site port: a report with no key is refused, as the site's parser refuses it",
           site_report("{}") == "A report needs at least one of its keys.")
        ck("site port: a holds-only report with a check-in's faceS is refused (asThemes takes no faceS)",
           site_report('{"holds":{"themes":[{"id":"clock-skeleton-1a2b3c4d5e60","serial":7,"faceS":5}]}}')
           is not None)
    finally:
        c.close()
    return fails


def run_suite(exe, files):
    return site_contract_checks(exe) + (core_checks(exe) + lint_checks(files) + bf_core_checks(exe) + bf_lint_checks(files)
            + glue_checks(files) + flow_checks(files) + a5_checks(exe, files)) + v16_core_checks(exe) + v16_checks(files) \
            + v16_cable_checks(files)


def main():
    files = {p: read(*p.split("/")) for p in SOURCES}
    try:
        exe = build()
    except RuntimeError as e:
        print(e)
        return 1
    fails = run_suite(exe, files)
    for f in fails:
        print("FAIL", f)
    if fails:
        print("host_studio_test: %d FAILED" % len(fails))
        return 1
    print("host_studio_test: all %d checks pass" % RAN[0])
    if "--mutations" in sys.argv:
        global QUIET
        QUIET = True
        survived = []
        for name, path, old, new in MUTANTS:
            rel = os.path.relpath(path, ROOT) if os.path.isabs(path) else path
            src = open(os.path.join(ROOT, rel)).read()
            if src.count(old) != 1:
                print("MUTANT %r: its anchor is not unique in %s (%d)" % (name, rel, src.count(old)))
                survived.append(name)
                continue
            mutated = src.replace(old, new)
            if rel == os.path.relpath(CORE, ROOT):
                try:
                    mexe = build(core_src=mutated, strict=False)
                except RuntimeError:
                    print("mutant killed (no compile): %s" % name)
                    continue
                f2 = dict(files)
                f2[rel] = mutated
                try:
                    mf = run_suite(mexe, f2)
                except RuntimeError:
                    print("mutant killed (the harness died under the sanitizer): %s" % name)
                    continue
            else:
                f2 = dict(files)
                f2[rel] = mutated
                mf = run_suite(exe, f2)
            if mf:
                print("mutant killed: %s (%d checks)" % (name, len(mf)))
            else:
                print("MUTANT SURVIVED: %s" % name)
                survived.append(name)
        if survived:
            print("host_studio_test: %d mutants survived" % len(survived))
            return 1
        print("host_studio_test: all %d mutants killed" % len(MUTANTS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
