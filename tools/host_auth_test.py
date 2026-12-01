#!/usr/bin/env python3
"""
Host tests for the K2 auth core (docs/specs/k2-design.md §2–§9).

Builds main/net/orb_auth.c plus a small verb driver with the system compiler, runs the driver as
a subprocess, and talks to it over a pipe. The rng the core is handed is a queue the suite fills,
so ids, secrets, the boot id and both pairing keys are known in advance, and the clock is a number
the suite sets. Every refusal is therefore reproducible and every assertion exact.

Signing, pairing and wrapping on the Python side come from apps/sdk/orbauth.py — the phone's copy
of the same rules — so agreement between the two is measured and not assumed; and the shipped
vectors in tests/fixtures/k2-auth-vectors.json are verified by the C core itself, not only by the
Python that generated them.

Usage: python3 tools/host_auth_test.py [--mutations]
--mutations is the suite's other half: each named security check in orb_auth.c is weakened in turn
and these tests must fail. Nothing here needs a device, an IDF tree or the network.
"""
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
APP = os.path.join(ROOT, "main", "app")
SRC = os.path.join(NET, "orb_auth.c")
VECTORS = os.path.join(ROOT, "tests", "fixtures", "k2-auth-vectors.json")
sys.path.insert(0, os.path.join(ROOT, "apps", "sdk"))
import orbauth as o  # noqa: E402

T0 = 1_700_000_000_000                  # the fake wall clock, ms
EPOCH = T0 // 1000
BOOT = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"   # the boot id the fixture uses, and the suite keeps
FAILURES = []
CHECKS = [0]

CLASS_NAMES = ["open", "captive", "pairing", "wifi_setup", "wifi", "firmware", "never", "debug",
               "pairadmin", "control", "files", "themes", "apps", "settings", "read", "reset",
               "page", "pageopen"]


def check(ok, msg):
    CHECKS[0] += 1
    if not ok:
        FAILURES.append(msg)
        print("  FAIL: %s" % msg)
    return bool(ok)


def find_cc():
    for c in ([os.environ["CC"]] if os.environ.get("CC") else []) + ["cc", "gcc", "clang"]:
        if shutil.which(c):
            return c
    return None


CC = find_cc()
if not CC:
    print("orb_auth: no C compiler on PATH, skipping the host suite")
    sys.exit(0)

# ------------------------------------------------------------------ the C driver
DRIVER_C = r"""
/* Verb driver for tools/host_auth_test.py: one verb line in, one three-field line out. Values
   that may hold a space travel hex-encoded; a response's fields are split on "|". */
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "orb_auth.h"

/* v1.9.2 §9 (docs/specs/v192-fw-design.md, ruling 10): the connection posture a refusal asks for.
   orb_auth.c answers it; orb_auth.h is the firmware's header, so the driver — like the writer in
   orb_net.c — declares the half it calls. */
bool orb_auth_refusal_close(const char *code);
/* wm-1: the one live invite. orb_auth.h keeps these behind the same guard the reset machine's
   already needed for, so the driver declares its own half. */
#if defined(ORB_TEST_MAIN)
extern int orb_auth_invite_mint(orb_auth_t *a, int caller, const char *nonce_hex, bool json_ct,
                                const char *body, size_t n, int64_t now, char *out, size_t cap);
extern int orb_auth_invite_wait(orb_auth_t *a, int json_ct, int64_t now, char *out, size_t cap);
extern int orb_auth_invite_cancel(orb_auth_t *a, int json_ct, int64_t now, char *out, size_t cap);
extern bool orb_auth_invite_glass(orb_auth_t *a, int64_t now, char hex[33]);
extern bool orb_auth_invite_glass_live(orb_auth_t *a, int64_t now);
extern void orb_auth_invite_glass_cancel(orb_auth_t *a);
extern bool orb_auth_paired_note_take(orb_auth_t *a, char name[ORB_AUTH_NAME_MAX + 1]);
#endif

#define CLASS_COUNT 18
static const char *const CLASS_NAMES[CLASS_COUNT] = {
    "open", "captive", "pairing", "wifi_setup", "wifi", "firmware", "never", "debug",
    "pairadmin", "control", "files", "themes", "apps", "settings", "read", "reset",
    "page", "pageopen" };

static orb_auth_t A;
static uint64_t CL;                       /* the suite's clock, ms; `clock <ms>` sets it */
static uint8_t RQ[8192];                 /* the rng queue the suite fills */
static size_t RQ_N, RQ_I;
static char S0[64], S1[4200], S2[4200];

static void rng_pop(uint8_t *out, size_t n)
{
    size_t i;
    for (i = 0; i < n; i++)
        out[i] = RQ_N ? RQ[RQ_I++ % RQ_N] : (uint8_t)(31 * (RQ_I + 1) + 7 * i + 3);
}
static void reset(void) { S0[0] = '0'; S0[1] = 0; S1[0] = 0; S2[0] = 0; }
static void emit(void) { printf("%s|%s|%s\n", S0, S1, S2); fflush(stdout); }
static void say(const char *fmt, ...)
{
    va_list ap;
    reset();
    va_start(ap, fmt);
    vsnprintf(S1, sizeof S1, fmt, ap);
    va_end(ap);
    emit();
}

static char LN[400000];
static char *TK[64];
static int NT, TI;
static int next_verb(void)
{
    size_t l;
    char *s;
    if (!fgets(LN, sizeof LN, stdin)) return 0;
    l = strlen(LN);
    while (l && (LN[l - 1] == '\n' || LN[l - 1] == '\r')) LN[--l] = 0;
    s = LN;
    NT = 0;
    while (*s && NT < 64) {
        char *sp = strchr(s, ' ');
        TK[NT++] = s;
        if (!sp) break;
        *sp = 0;
        s = sp + 1;
    }
    TI = 1;
    return 1;
}
static const char *T(void) { return TI < NT ? TK[TI++] : ""; }
static const char *TK_(void)            /* "-" is the line's spelling of an empty argument */
{
    const char *t = T();
    return t && strcmp(t, "-") == 0 ? "" : t;
}
static long long LL(void) { return TI < NT ? strtoll(TK[TI++], NULL, 10) : 0; }

static size_t unhex(const char *h, uint8_t *o, size_t cap);
/* hex back into text: free-text arguments travel over the pipe hex-encoded, so that a name with
   a space in it survives the driver's space-separated line. */
static void untxt(const char *h, char *o, size_t cap)
{
    size_t n = unhex(h, (uint8_t *)o, cap - 1);
    o[n] = '\0';
}
static size_t unhex(const char *h, uint8_t *o, size_t cap)
{
    size_t n = strlen(h) / 2, i;
    if (n > cap) n = cap;
    for (i = 0; i < n; i++) {
        const char a = h[2 * i], b = h[2 * i + 1];
        int hi = a >= 'a' ? a - 'a' + 10 : a - '0', lo = b >= 'a' ? b - 'a' + 10 : b - '0';
        o[i] = (uint8_t)((hi << 4) | (lo & 15));
    }
    return n;
}
static void tohex(const uint8_t *b, size_t n, char *o)
{
    size_t i;
    for (i = 0; i < n; i++) sprintf(o + 2 * i, "%02x", b[i]);
    o[2 * n] = 0;
}
static int kind_num(const char *w)
{
    if (!strcmp(w, "manager")) return ORB_KIND_MANAGER;
    if (!strcmp(w, "phone")) return ORB_KIND_PHONE;
    if (!strcmp(w, "sdk")) return ORB_KIND_SDK;
    if (!strcmp(w, "key")) return ORB_KIND_KEY;
    return 0;
}
static int mnum(const char *m)
{
    if (!strcmp(m, "GET")) return ORB_AUTH_M_GET;
    if (!strcmp(m, "POST")) return ORB_AUTH_M_POST;
    return ORB_AUTH_M_OTHER;
}
static void txt(char *out, size_t cap, const char *hex)
{
    size_t n = unhex(hex, (uint8_t *)out, cap - 1);
    out[n] = 0;
}
/* A record laid down by hand: known ids and known secrets are the point of a host suite, and the
   struct is public so that exactly this is possible. */
static void setc(int i, const char *id16, const char *name, const char *kindw, int type,
                 int scopes, const char *sechex, long long created, long long use)
{
    orb_caller_t *c = &A.callers[i];
    int k;
    memset(c, 0, sizeof *c);
    c->used = 1;
    unhex(id16, c->id, 8);
    strncpy(c->name, name, ORB_AUTH_NAME_MAX);
    c->kind = (uint8_t)kind_num(kindw);
    c->type = (uint8_t)type;
    c->scopes = (uint8_t)scopes;
    unhex(sechex, c->secret, 32);
    c->created = (uint32_t)created;
    c->last_use = (uint32_t)use;
    c->last_use_saved = (uint32_t)use;
    A.ncallers = 0;
    for (k = 0; k < ORB_AUTH_MAX_CALLERS; k++)
        if (A.callers[k].used) A.ncallers++;
    A.dirty = 1;
}
static void wipe_all(void) { memset(&A, 0, sizeof A); }

/* One request, every header the gate reads, the verdict and the answer body together. */
static void v_chk(void)
{
    char mh[80], sg[80], bt[40], cl[20], tm[20], nc[40], st[64], ap[64], md[64], js[224], aux[160];
    const char *ms, *target, *host, *au;
    /* Each reader pulls the next token, so one comes per statement: the order the compiler
     * evaluates several of them inside a single expression is not mine to pick. The
     * Authorization holds a space, so it travels hexed like the rest of the text. */
    ms = TK_(); target = TK_(); host = TK_();
    txt(aux, sizeof aux, TK_()); au = aux;
    orb_auth_req_t r;
    orb_auth_verdict_t v;
    int n;

    memset(&r, 0, sizeof r);
    r.now_ms = (int64_t)CL;
    txt(mh, sizeof mh, T());
    txt(sg, sizeof sg, T());
    txt(bt, sizeof bt, T());
    txt(cl, sizeof cl, T());
    txt(tm, sizeof tm, T());
    txt(nc, sizeof nc, T());
    txt(st, sizeof st, T());
    txt(ap, sizeof ap, T());
    txt(md, sizeof md, T());
    r.method = mnum(ms);
    r.method_str = ms;
    r.target = target;
    r.host = *host ? host : NULL;
    r.authorization = *au ? au : NULL;
    r.body = *mh ? mh : NULL;
    r.sig = *sg ? sg : NULL;
    r.boot = *bt ? bt : NULL;
    r.caller = *cl ? cl : NULL;
    r.time = *tm ? tm : NULL;
    r.nonce = *nc ? nc : NULL;
    r.sta_ip = *st ? st : "";
    r.ap_ip = *ap ? ap : "";
    r.mdns_host = *md ? md : "";
    r.port = (unsigned)LL();
    r.content_len = (size_t)LL();
    r.setup_boot = LL() != 0;
    r.now = LL();
    /* page-auth §3.3: X-Orb-Page ("~" spells absent, so "-" can be the empty header), and the
     * peer as 16 hex bytes with its readable flag. Absent from older lines: NULL, zeros, 0. */
    {
        const char *pt = T();
        static char ptok[400];
        if (*pt && strcmp(pt, "~") != 0) { txt(ptok, sizeof ptok, strcmp(pt, "-") ? pt : ""); r.page_tok = ptok; }
        unhex(T(), r.peer, 16);
        r.peer_ok = LL() != 0;
    }
    orb_auth_check(&A, &r, &v);
    n = v.status ? orb_auth_refusal_json(&A, v.code, r.now, js, sizeof js) : 0;
    snprintf(S1, sizeof S1, "%d;%s;%d;%s;%d;%d;%d", v.status, v.code ? v.code : "", v.caller,
             v.cls >= 0 && v.cls < CLASS_COUNT ? CLASS_NAMES[v.cls] : "?",
             v.bearer ? 1 : 0, v.body_armed ? 1 : 0, v.page);
    if (v.body_armed) tohex(v.body_want, 32, S2);
    else if (n > 0) snprintf(S2, sizeof S2, "%s", js);
    emit();
}

/* The three pairing routes and the glass, in the order §3 walks them. */
static void v_pair(void)
{
    const char *w = TK[0];
    int ct = (int)LL();
    char body[1100], out[1600];
    int st;
    txt(body, sizeof body, T());
    if (!strcmp(w, "begin")) st = orb_auth_pair_begin(&A, ct != 0, body, strlen(body), CL, out, sizeof out);
    else if (!strcmp(w, "reveal")) st = orb_auth_pair_reveal(&A, ct != 0, body, strlen(body), CL, out, sizeof out);
    else st = orb_auth_pair_wait(&A, ct != 0, body, strlen(body), CL, out, sizeof out);
    reset();
    snprintf(S0, sizeof S0, "%d", st);
    snprintf(S1, sizeof S1, "%s", out);
    emit();
}
static void v_glass(void)
{
    char code[8], name[ORB_AUTH_NAME_MAX + 1];
    uint8_t kind = 0;
    CL = (uint64_t)LL();
    if (!orb_auth_pair_on_glass(&A, (int64_t)CL, code, name, &kind)) { say("-"); return; }
    snprintf(S1, sizeof S1, "%s;%s;%u", code, name, (unsigned)kind);
    emit();
}
static void v_ans(void)
{
    const char *w = T();
    CL = (uint64_t)LL();
    orb_auth_pair_answer(&A, *w == 'y', (int64_t)CL);
    say("%d", A.p_st);
}
/* wm-1: the three invite routes, the glass, and the note. The clock is the driver's `cl`, ms. */
static void v_imin(void)
{
    char out[400], nonce[80], body[1200];
    int ci = (int)LL(), ct = (int)LL(), st;
    const char *nc = TK_();
    strncpy(nonce, nc, sizeof nonce - 1);
    nonce[sizeof nonce - 1] = 0;
    txt(body, sizeof body, TK_());
    st = orb_auth_invite_mint(&A, ci, nonce, ct != 0, body, strlen(body), (int64_t)CL,
                              out, sizeof out);
    reset();
    snprintf(S0, sizeof S0, "%d", st);
    snprintf(S1, sizeof S1, "%s", out);
    emit();
}
static void v_iiact(void)
{
    const char *w = TK[0];
    int ci = (int)LL(), ct = (int)LL();
    char body[100], out[400];
    int st;
    CL = (uint64_t)LL();
    txt(body, sizeof body, TK_());
    st = (w[1] == 'w') ? orb_auth_invite_wait(&A, ci, ct != 0, body, strlen(body),
                                              (int64_t)CL, out, sizeof out)
                       : orb_auth_invite_cancel(&A, ci, ct != 0, body, strlen(body),
                                                (int64_t)CL, out, sizeof out);
    reset();
    snprintf(S0, sizeof S0, "%d", st);
    snprintf(S1, sizeof S1, "%s", st ? out : "");
    emit();
}
static void v_igl(void)
{
    char hex[33];
    CL = (uint64_t)LL();
    if (!orb_auth_invite_glass(&A, (int64_t)CL, hex)) { say("-"); return; }
    say("%s", hex);
}
static void v_inote(void)
{
    char nm[ORB_AUTH_NAME_MAX + 1];
    nm[0] = 0;
    say(orb_auth_paired_note_take(&A, nm) ? "TAKEN %s" : "NONE", nm);
}
/* The three reset routes, the card and the physical knob (K2b §3). */
static void v_reset(void)
{
    const char *w = TK[0];
    const int ci = (int)LL();
    const int ct = (int)LL();
    char body[1100], out[1600];
    int st;
    txt(body, sizeof body, T());
    if (!strcmp(w, "rreq"))
        st = orb_auth_reset_request(&A, ci, ct != 0, body, strlen(body), CL, out, sizeof out);
    else if (!strcmp(w, "rwait"))
        st = orb_auth_reset_wait(&A, ci, ct != 0, body, strlen(body), CL, out, sizeof out);
    else
        st = orb_auth_reset_cancel(&A, ci, ct != 0, body, strlen(body), CL, out, sizeof out);
    reset();
    snprintf(S0, sizeof S0, "%d", st);
    snprintf(S1, sizeof S1, "%s", out);
    emit();
}
static void v_rglass(void)
{
    char name[ORB_AUTH_NAME_MAX + 1];
    uint8_t kind = 0;
    int st;
    CL = (uint64_t)LL();
    name[0] = 0;                       /* the core leaves the buffers alone when nothing is up */
    st = orb_auth_reset_on_glass(&A, (int64_t)CL, name, &kind);
    say("%d;%s;%u", st, st == ORB_RESET_NONE ? "" : name,
        (unsigned)(st == ORB_RESET_NONE ? 0 : kind));
}
static void v_rans(void)
{
    const char *w = T();
    bool ok;
    CL = (uint64_t)LL();
    ok = orb_auth_reset_answer(&A, *w == 'y', (int64_t)CL);
    reset();
    snprintf(S0, sizeof S0, "%u", (unsigned)A.r_st);
    snprintf(S1, sizeof S1, "%d", ok ? 1 : 0);
    emit();
}
static void v_rmidx(void) { say(orb_auth_remove_index(&A, (int)LL()) ? "1" : "0"); }
static void v_cable(void)
{
    char name[64], id[17], sec[65];
    const char *nak;
    untxt(T(), name, sizeof name);
    CL = (uint64_t)LL();
    nak = orb_auth_cable_pair(&A, name, (int64_t)CL, id, sec);
    say(nak ? "%s" : "%s %s", nak ? nak : id, nak ? "" : sec);
}
static void v_keys(void)
{
    char body[1100], out[1600], nc[40];
    int st, ct;
    long long creator = LL();
    ct = (int)LL();
    txt(nc, sizeof nc, TK_());
    txt(body, sizeof body, T());
    st = orb_auth_keys_create(&A, (int)creator, nc, ct != 0, body, strlen(body), (int64_t)(CL / 1000),
                              out, sizeof out);
    reset();
    snprintf(S0, sizeof S0, "%d", st);
    snprintf(S1, sizeof S1, "%s", out);
    emit();
}
static void v_paired(void)
{
    char out[3000];
    int st = orb_auth_paired_json(&A, (int)LL(), out, sizeof out);
    reset();
    snprintf(S0, sizeof S0, "%d", st);
    snprintf(S1, sizeof S1, "%s", out);
    emit();
}
static void v_prm(void)
{
    char body[600], out[300];
    int ct = (int)LL(), st;
    txt(body, sizeof body, T());
    st = orb_auth_paired_remove(&A, ct != 0, body, strlen(body), out, sizeof out);
    reset();
    snprintf(S0, sizeof S0, "%d", st);
    snprintf(S1, sizeof S1, "%s", out);
    emit();
}
/* page-auth §3.1: the open verb, its body parser, the rows and the target parse. */
static void v_popen(void)
{
    char slug[64], out[400];
    uint8_t peer[16];
    int ci = (int)LL(), st, ok;
    txt(slug, sizeof slug, TK_());
    memset(peer, 0, sizeof peer);
    unhex(T(), peer, 16);
    ok = (int)LL();
    st = orb_auth_page_open(&A, ci, slug, peer, ok != 0, (int64_t)CL, out, sizeof out);
    reset();
    snprintf(S0, sizeof S0, "%d", st);
    snprintf(S1, sizeof S1, "%s", out);
    emit();
}
static void v_ppar(void)
{
    char body[800], slug[ORB_AUTH_PAGE_SLUG_MAX];
    const char *bad;
    int ct = (int)LL();
    txt(body, sizeof body, TK_());
    bad = orb_auth_parse_page_open(ct != 0, body, strlen(body), slug, sizeof slug);
    say("%s", bad ? bad : slug);
}
static void v_prows(void)
{
    char o[2400], slug[ORB_AUTH_PAGE_SLUG_MAX], tk[33], cid[17], pr[33];
    int k;
    size_t at = 0;
    o[0] = 0;
    for (k = 0; k < ORB_AUTH_PAGE_SESSIONS; k++) {
        const orb_page_sess_t *x = &A.pages[k];
        if (!orb_auth_page_row(&A, k, slug, tk)) continue;
        tohex(x->caller, 8, cid);
        tohex(x->peer, 16, pr);
        at += (size_t)snprintf(o + at, sizeof o - at, "%s%d,%s,%s,%s,%s,%lld,%lld", at ? " " : "", k,
                               slug, tk, cid, pr, (long long)x->born_ms, (long long)x->last_ms);
    }
    say("%s", o);
}
static void v_ptgt(void)
{
    char t[400], slug[ORB_AUTH_PAGE_SLUG_MAX], tk[33];
    int k;
    txt(t, sizeof t, TK_());
    k = orb_auth_page_target(t, slug, tk);
    say("%d;%s;%s", k, slug, tk);
}

static void v_knobp(void)
{
    char body[700];
    orb_knob_t k;
    const char *bad;
    int ct = (int)LL();
    txt(body, sizeof body, T());
    bad = orb_auth_parse_knob(ct != 0, body, strlen(body), &k);
    if (bad) say("%s", bad);
    else say("%d %d %d", (int)k.turn, (int)k.press, (int)k.hold);
}
static void v_showp(void)
{
    char body[700], slug[64];
    const char *bad;
    int ct = (int)LL();
    txt(body, sizeof body, T());
    slug[0] = 0;
    bad = orb_auth_parse_show(ct != 0, body, strlen(body), slug, sizeof slug);
    say(bad ? "%s" : "%s", bad ? bad : slug);
}
static void v_take(void)
{
    long long ms = LL();
    int ok = orb_auth_knob_take(&A, ms) ? 1 : 0;
    say("%d %u", ok, (unsigned)A.k_tok);
}
static void v_arm(void)
{
    orb_auth_body_t b;
    uint8_t want[32], data[1400];
    size_t clen, chunk, extra;
    clen = (size_t)LL(); chunk = (size_t)LL(); extra = (size_t)LL();
    size_t n = unhex(T(), data, sizeof data), at = 0;
    int ok = 1;
    if (unhex(T(), want, 32) != 32) { say("rig"); return; }
    orb_auth_body_arm(&b, want, clen);
    while (at < n && ok) {
        size_t k = n - at < chunk ? n - at : chunk;
        ok = orb_auth_body_feed(&b, data + at, k) ? 1 : 0;
        at += k;
    }
    while (extra-- && ok) ok = orb_auth_body_feed(&b, "x", 1) ? 1 : 0;
    say("%d %d %d", ok, (int)b.bad, (int)b.armed);
}
static void v_blob(void)
{
    uint8_t b[ORB_AUTH_BLOB_MAX], in[ORB_AUTH_BLOB_MAX + 8];
    char hex[3];
    size_t n, i;
    const char *mode = TK_();
    if (!strcmp(mode, "w")) {
        S2[0] = 0;
        n = orb_auth_blob_write(&A, b, sizeof b);
        for (i = 0; i < n; i++) { sprintf(hex, "%02x", b[i]); strcat(S2, hex); }
        snprintf(S1, sizeof S1, "%u", (unsigned)n);
        emit();
    } else {
        n = unhex(T(), in, sizeof in);
        if (!orb_auth_blob_read(&A, in, n)) say("0 %u %u", (unsigned)A.ncallers,
                                             (unsigned)A.callers[0].used);
        else say("1 %u", (unsigned)A.ncallers);
    }
}

int main(void)
{
    while (next_verb()) {
        const char *w = TK[0];
        reset();
        if (!strcmp(w, "push")) {
            RQ_N = unhex(T(), RQ, sizeof RQ);
            RQ_I = 0;
            say("%u", (unsigned)RQ_N);
        }
        else if (!strcmp(w, "init")) {
            orb_auth_init(&A, rng_pop);
            tohex(A.boot, 16, S1);
            emit();
        }
        else if (!strcmp(w, "wipe")) { wipe_all(); say("1"); }
        else if (!strcmp(w, "boothex")) { tohex(A.boot, 16, S1); emit(); }
        else if (!strcmp(w, "clock")) { CL = (uint64_t)LL(); say("%llu", (unsigned long long)CL); }
        else if (!strcmp(w, "size")) { say("%u", (unsigned)sizeof(orb_auth_t)); }
        /* K2b: the card's fields are appended, so the pairing's and the bucket's stay put. */
        else if (!strcmp(w, "rfields"))
            say("%d", offsetof(orb_auth_t, r_st) > offsetof(orb_auth_t, rng) &&
                     offsetof(orb_auth_t, r_begin) > offsetof(orb_auth_t, r_name) ? 1 : 0);
        /* ki-1: the confirm-card input, and the question the confirm ask asks. `ext` sets
           A.ext_card exactly as orb_net does around its core calls; `held` answers
           orb_auth_card_held at the given clock. */
        else if (!strcmp(w, "ext")) { A.ext_card = LL() != 0; say("%d", A.ext_card ? 1 : 0); }
        else if (!strcmp(w, "held")) say("%d", orb_auth_card_held(&A, (int64_t)LL()) ? 1 : 0);
        else if (!strcmp(w, "heldn")) say("%d", orb_auth_card_held(NULL, 0) ? 1 : 0);
        else if (!strcmp(w, "setc")) {
            int si = (int)LL();
            const char *sid = T();
            const char *snm = T();
            const char *skd = T();
            int sty = (int)LL();
            int ssc = (int)LL();
            const char *ssk = T();
            long long scr = LL();
            long long suu = LL();
            setc(si, sid, snm, skd, sty, ssc, ssk, scr, suu);
            say("%u", (unsigned)A.ncallers);
        }
        else if (!strcmp(w, "clr")) {
            int i = (int)LL();
            memset(&A.callers[i], 0, sizeof A.callers[i]);
            A.ncallers = 0;
            for (i = 0; i < ORB_AUTH_MAX_CALLERS; i++) if (A.callers[i].used) A.ncallers++;
            A.dirty = 1;
            say("%u", (unsigned)A.ncallers);
        }
        else if (!strcmp(w, "count")) say("%u", (unsigned)A.ncallers);
        else if (!strcmp(w, "dirty")) say("%d", orb_auth_dirty(&A, LL()) ? 1 : 0);
        else if (!strcmp(w, "save")) { orb_auth_saved(&A); say("%d", (int)A.dirty); }
        else if (!strcmp(w, "scope")) {
            int ci = (int)LL();
            int cs = (int)LL();
            A.callers[ci].scopes = (uint8_t)cs;
            say("%u", (unsigned)A.callers[0].scopes);
        }
        else if (!strcmp(w, "rclass")) {
            const char *p = TK_();
            int c = (int)orb_auth_route_class(p, strlen(p), mnum(T()));
            say("%s", c >= 0 && c < CLASS_COUNT ? CLASS_NAMES[c] : "?");
        }
        else if (!strcmp(w, "may")) {
            int cix = (int)LL();
            const char *cn = T();
            int c;
            for (c = 0; c < CLASS_COUNT; c++) if (!strcmp(CLASS_NAMES[c], cn)) break;
            say("%d", orb_auth_may(&A.callers[cix], (orb_auth_class_t)c) ? 1 : 0);
        }
        else if (!strcmp(w, "host")) {
            char h[96];
            const char *hs, *has, *hap, *hmd;
            unsigned hp;
            txt(h, sizeof h, TK_());
            hs = h; has = TK_(); hap = TK_(); hmd = TK_(); hp = (unsigned)LL();
            say("%d", orb_auth_host_ok(hs, has, hap, hmd, hp) ? 1 : 0);
        }
        else if (!strcmp(w, "sentence")) { const char *ss = orb_auth_sentence(T()); say(ss ? "%s" : "", ss ? ss : ""); }
        else if (!strcmp(w, "statusof")) say("%d", orb_auth_status_of(T()));
        else if (!strcmp(w, "closeof")) say("%d", orb_auth_refusal_close(T()) ? 1 : 0);
        else if (!strcmp(w, "refusal")) {
            char buf[ORB_AUTH_REFUSAL_MAX + 16];
            char rcode[24];
            long long rnow;
            int n;
            snprintf(rcode, sizeof rcode, "%s", T());
            rnow = LL();
            n = orb_auth_refusal_json(&A, rcode, rnow, buf, sizeof buf);
            if (n <= 0) strcpy(S1, "none");
            else snprintf(S1, sizeof S1, "%s", buf);
            emit();
        }
        else if (!strcmp(w, "chk")) v_chk();
        else if (!strcmp(w, "glassg")) {          /* F18: is this door closed by a card? */
            char gt[256];
            txt(gt, sizeof gt, TK_());
            const int gm = (int)LL();
            say("%d", orb_auth_glass_gated(gt, gm) ? 1 : 0);
        }
        else if (!strcmp(w, "glassj")) {          /* F18: and the body it answers */
            char gt[256], gj[200];
            txt(gt, sizeof gt, TK_());
            const int gc = (int)LL();
            const int gn = orb_auth_glass_busy_json(gt, gj, (size_t)gc);
            say("%d:%s", gn, gn > 0 ? gj : "");
        }
        else if (!strcmp(w, "portal")) {
            char pu[64];
            const char *pap;
            unsigned pp;
            pap = TK_(); pp = (unsigned)LL();
            say("%d:%s", orb_auth_portal_url(pap, pp, pu, sizeof pu), pu);
        }
        else if (!strcmp(w, "begin") || !strcmp(w, "reveal") || !strcmp(w, "wait")) v_pair();
        else if (!strcmp(w, "imin")) v_imin();
        else if (!strcmp(w, "iwait") || !strcmp(w, "icancel")) v_iiact();
        else if (!strcmp(w, "igl")) v_igl();
        else if (!strcmp(w, "igll")) say("%d", orb_auth_invite_glass_live(&A, (int64_t)CL) ? 1 : 0);
        else if (!strcmp(w, "iglc")) { orb_auth_invite_glass_cancel(&A); say("ok"); }
        /* the invite's own state, unpinned by any clock: what §2.1's one-at-a-time rule left up */
        else if (!strcmp(w, "ist")) say("%s", A.i_st == ORB_INVITE_NONE ? "none" :
                                        A.i_st == ORB_INVITE_USED ? "used" :
                                        A.i_glass ? "glass" : "route");
        else if (!strcmp(w, "inote")) v_inote();
        else if (!strcmp(w, "glass")) v_glass();
        else if (!strcmp(w, "ans")) v_ans();
        else if (!strcmp(w, "rreq") || !strcmp(w, "rwait") || !strcmp(w, "rcancel")) v_reset();
        else if (!strcmp(w, "rglass")) v_rglass();
        else if (!strcmp(w, "rans")) v_rans();
        else if (!strcmp(w, "rmidx")) v_rmidx();
        else if (!strcmp(w, "cable")) v_cable();
        else if (!strcmp(w, "keys")) v_keys();
        else if (!strcmp(w, "paired")) v_paired();
        else if (!strcmp(w, "prm")) v_prm();
        else if (!strcmp(w, "knobp")) v_knobp();
        else if (!strcmp(w, "popen")) v_popen();
        else if (!strcmp(w, "ppar")) v_ppar();
        else if (!strcmp(w, "prows")) v_prows();
        else if (!strcmp(w, "ptgt")) v_ptgt();
        else if (!strcmp(w, "pcount")) say("%d", orb_auth_page_count(&A, (int64_t)LL()));
        else if (!strcmp(w, "pwipe")) { memset(A.pages, 0, sizeof A.pages); say("1"); }
        else if (!strcmp(w, "pbytes")) {         /* any session byte left anywhere in pages[] */
            const uint8_t *pb = (const uint8_t *)A.pages;
            size_t pi, nz = 0;
            for (pi = 0; pi < sizeof A.pages; pi++) nz += pb[pi] != 0;
            say("%u", (unsigned)nz);
        }
        else if (!strcmp(w, "showp")) v_showp();
        else if (!strcmp(w, "take")) v_take();
        else if (!strcmp(w, "arm")) v_arm();
        else if (!strcmp(w, "clear")) { orb_auth_clear(&A); say("%u", (unsigned)A.ncallers); }
        /* BF §12: the owner epoch (the glue's input), a caller's own, and the purge */
        else if (!strcmp(w, "epoch")) { A.epoch = (uint32_t)strtoul(T(), NULL, 10); say("%u", (unsigned)A.epoch); }
        else if (!strcmp(w, "cepoch")) { int i = (int)LL(); A.callers[i].epoch = (uint32_t)strtoul(T(), NULL, 10); say("%u", (unsigned)A.callers[i].epoch); }
        else if (!strcmp(w, "purge")) { int n = orb_auth_purge_epoch(&A); say("%d %u %d", n, (unsigned)A.ncallers, (int)A.dirty); }
        else if (!strcmp(w, "blob")) v_blob();
        /* v1.9.8: orb_auth_caller_word(kind, dev), and a slot's dev set as a later pairing would */
        else if (!strcmp(w, "cword")) { int k = (int)LL(); int d = (int)LL();
                                         const char *cw = orb_auth_caller_word((uint8_t)k, (uint8_t)d);
                                         say("%s", cw ? cw : "-"); }
        else if (!strcmp(w, "cdev")) { int ci = (int)LL(); A.callers[ci].dev = (uint8_t)LL(); say("1"); }
        else if (!strcmp(w, "kinit")) { A.k_tok = ORB_AUTH_KNOB_TOKENS; A.k_next = 0; A.k_last = 0; say("1"); }
        else if (!strcmp(w, "dump")) {
            orb_caller_t *c = &A.callers[(int)LL()];
            char sec[65], id[17];
            if (!c->used) strcpy(S1, "");
            else {
                tohex(c->id, 8, id);
                tohex(c->secret, 32, sec);
                snprintf(S1, sizeof S1, "%s;%s;%s;%u;%u;%u;%u;%u;%s;%u", id, sec,
                         orb_auth_kind_name(c->kind), (unsigned)c->type, (unsigned)c->scopes,
                         c->created, c->last_use, c->last_use_saved, c->name, (unsigned)c->epoch);
            }
            emit();
        }
        else say("unknown verb %s", w);
    }
    return 0;
}
"""


def compile_cc(out="orb_auth_host_driver", extra=None, src=None, keys=True):
    """Builds the driver against orb_auth.c, or against the text in `src` (a mutation). `keys`
    turns the API-key switch on (-DORB_AUTH_KEYS=1, the suite's own default: every key test
    below is the switch on); keys=False builds the firmware's v1.9.8 default, no define at all."""
    d = os.path.join(tempfile.gettempdir(), "orbauth-host-%d" % os.getpid())
    # Per process, not one shared path: the mutants run in forked workers now, and two suites
    # (this one's workers, or two worktrees' runs) writing one orb_auth_under_test.c read each
    # other's half-written file. The exe was already named per mutant; the source is per worker.
    os.makedirs(d, exist_ok=True)
    src_c = os.path.join(d, "auth_driver.c")
    with open(src_c, "w") as f:
        f.write(DRIVER_C)
    orb_c = SRC
    if src is not None:
        orb_c = os.path.join(d, "orb_auth_under_test.c")
        with open(orb_c, "w") as f:
            f.write(src)
    exe = os.path.join(d, out)
    cmd = [CC] + (list(extra) if extra else ["-std=c99", "-Wall", "-Wextra", "-Werror", "-O1"]) + \
          (["-DORB_AUTH_KEYS=1"] if keys else []) + ["-I", NET, "-I", APP, "-o", exe, src_c, orb_c, os.path.join(NET, "orb_crypto.c"),
           os.path.join(APP, "orb_json.c")]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode:
        sys.stderr.write("".join("%s: %s\n" % (CC, l) for l in p.stderr.splitlines()[:40]))
        raise SystemExit(1)
    return exe


class Pipe:
    """The driver as a subprocess: one verb line in, three fields out."""

    def __init__(self, exe):
        self.p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def v(self, *args):
        # A space-separated verb line cannot carry an empty argument, and the C tokenizer would
        # eat the space in front of the next one; "-" stands for empty, and the driver knows it.
        line = " ".join("-" if a is None or a == "" else str(a) for a in args)
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        got = self.p.stdout.readline()
        if not got:
            raise SystemExit("orb_auth: the test driver stopped answering after: %s" % line[:120])
        f = got.rstrip("\n").split("|")
        while len(f) < 3:
            f.append("")
        return f[0], f[1], f[2]

    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            self.p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.p.kill()


P = None
NONCE = "00112233445566778899aabbccddeeff"
STA = "192.168.1.7"
MDNS = "orb-abc123.local"


def hx(b):
    return b.hex() if isinstance(b, (bytes, bytearray)) else str(b).encode().hex()


class Verdict:
    def __init__(self, s0, s1, s2):
        st, code, caller, cls, bearer, armed, page = s1.split(";")
        self.page = int(page)
        self.status = int(st)
        self.code = code
        self.caller = int(caller)
        self.cls = cls
        self.bearer = bearer == "1"
        self.armed = armed == "1"
        self.extra = s2                      # body_want hex when armed, else the answer body
        self.id = s0

    @property
    def json(self):
        return json.loads(self.extra)

    def __repr__(self):
        return "Verdict(status=%s, code=%r, caller=%s, cls=%r)" % (
            self.status, self.code, self.caller, self.cls)


def clock(ms=T0):
    P.v("clock", ms)
    return ms


def boot_from_rng(boot_hex=BOOT):
    """Wipes the state, feeds the rng queue and inits: the boot id comes out as asked."""
    P.v("wipe")
    P.v("push", hx(bytes.fromhex(boot_hex)))
    P.v("init")
    return P.v("boothex")[1]


NN = [0]


def next_nonce():
    NN[0] += 1
    return "%032x" % NN[0]


def peer16(ip):
    """An IPv4 address as the core keeps it: ::ffff:a.b.c.d, 16 bytes."""
    return bytes(10) + b"\xff\xff" + bytes(int(x) for x in ip.split("."))


def gate(method, path, query="", body=b"", cid=None, secret=None, t=None, nonce=None,
         boot_hex=BOOT, auth=None, clen=None, setup=False, host=MDNS, port=80, sig=None,
         addrs=(STA, "", MDNS), now=EPOCH, page_tok=None, peer=None, peer_ok=None):
    """One request through orb_auth_check, signed by the SDK with the values as sent. The nonce
    comes from a counter, so two calls are two different requests unless one is asked for."""
    target = path + (("?" + query) if query else "")
    bodyh = hashlib.sha256(body if body else b"").hexdigest()
    if nonce is None:
        nonce = next_nonce()
    if sig is None and secret is not None:
        sig = o.sign(secret, method, target, body, EPOCH if t is None else t, nonce,
                     boot_hex, cid or "")["X-Orb-Sig"]
    ts = str(EPOCH if t is None else t)
    _, s1, s2 = P.v("chk", method, target, host, hx(auth or ""), hx(bodyh), hx(sig or ""),
                    hx(boot_hex), hx(cid or ""), hx(ts), hx(nonce), hx(addrs[0]), hx(addrs[1]),
                    hx(addrs[2]), port, len(body) if clen is None else clen, 1 if setup else 0, now,
                    "~" if page_tok is None else (hx(page_tok) if page_tok else "-"),
                    hx(peer16(peer) if peer else bytes(16)),
                    (1 if peer else 0) if peer_ok is None else (1 if peer_ok else 0))
    return Verdict("", s1, s2)


def st_of(method, path, **kw):
    return gate(method, path, **kw).status


V = json.load(open(VECTORS))
MGR = "010203040506070809"          # a manager record the suite lays down, and its secret
MGR_ID = "a1b2c3d4e5f60718"
MGR_SEC = bytes.fromhex(V["sign"]["secret"])


def clean_list():
    """Empty list, one manager at slot 0 with the fixture's id and secret, boot as in the vectors."""
    boot_from_rng()
    P.v("setc", 0, MGR_ID, "Test-Cell", "manager", 0, 31, hx(MGR_SEC), EPOCH, 0)
    P.v("save")
    clock()


# ------------------------------------------------------------------------ the tests
def t_vectors():
    """The shipped vectors, through the C core rather than only through the Python that made them."""
    s = V["sign"]
    check(o.canonical(s["method"], s["target"], s["body_sha"], s["time"], s["nonce"], s["boot"],
                      s["caller"]).decode() == s["canonical"],
          "the SDK's canonical string is not the fixture's")
    # The core must accept exactly this signature, on exactly this request.
    clean_list()
    v = gate("POST", "/api/v1/config", body=bytes.fromhex(s["body"]), cid=s["caller"],
             t=s["time"], nonce=s["nonce"], boot_hex=s["boot"], sig=s["sig"], now=s["time"])
    check(v.status == 0 and v.caller == 0, "the fixture's signature does not pass the core: %r" % v)
    # ... and one flipped bit in it must not.
    bad = ("0" if s["sig"][0] != "0" else "1") + s["sig"][1:]
    v = gate("POST", "/api/v1/config", body=bytes.fromhex(s["body"]), cid=s["caller"],
             t=s["time"], nonce="11112233445566778899aabbccddeeff", boot_hex=s["boot"], sig=bad,
             now=s["time"])
    check(v.status == 401 and v.code == "bad_signature", "a flipped signature bit passed: %r" % v)
    # A body swapped under a signature that hashed another body (§4's point).
    v = gate("POST", "/api/v1/config", body=b'{"tz":"PST"}', cid=s["caller"], t=s["time"],
             nonce="21112233445566778899aabbccddeeff", boot_hex=s["boot"], sig=s["sig"],
             now=s["time"])
    check(v.status == 401 and v.code == "bad_signature", "a swapped body passed on the old hash")
    # A declared-no-body request cannot carry some other body's hash.
    v = gate("POST", "/api/v1/config", body=b"", cid=s["caller"], t=s["time"],
             nonce="31112233445566778899aabbccddeeff", boot_hex=s["boot"], sig=s["sig"], clen=0,
             now=s["time"])
    check(v.status == 401 and v.code == "bad_signature",
          "content-length 0 with X-Orb-Body of another request: %r" % v)
    # The wrap vector: the core's own keys_create must produce the fixture's wrapped bytes.
    w = V["wrap"]
    clean_list()
    P.v("setc", 0, w["key_id"], "Creator", "phone", 0, 31, hx(bytes.fromhex(w["creator_secret"])),
        EPOCH, 0)
    P.v("save")
    kid = bytes.fromhex(w["key_id"])
    ksec = bytes.fromhex(w["key_secret"])
    P.v("push", hx(kid + ksec))                  # the new id (8) and the new secret (32), in order
    st, out = P.v("keys", 0, 1, hx(w["nonce"]), hx('{"name":"Kettle","type":"signed",'
                                                  '"scopes":["read","control"]}'))[:2]
    j = json.loads(out)
    check(st == "200" and j["id"] == w["key_id"] and j["wrapped"] == w["wrapped"],
          "the core's wrap is not the fixture's: %s %s" % (st, out))
    check(o.unwrap(w["wrapped"], bytes.fromhex(w["creator_secret"]), w["key_id"], w["nonce"])
          == ksec, "the SDK cannot unwrap what it just wrapped")
    check(w["wrapped"] != hx(ksec), "the wrapped answer is the key itself")
    # The pairing vector: both sides' code digits, and the secret from the fixture's shared value.
    p = V["pairing"]
    check(o.code(bytes.fromhex(p["pk_caller"]), bytes.fromhex(p["pk_orb"])) == p["code"],
          "the SDK's code is not the fixture's")
    check(o.pair_secret(bytes.fromhex(p["shared"]), bytes.fromhex(p["pk_caller"]),
                        bytes.fromhex(p["pk_orb"])) == bytes.fromhex(p["secret"]),
          "the SDK's pairing secret is not the fixture's")
    # wm-1 §7: the invite carry-on, the same two oracles. The mint itself (a fresh id from the
    # core's rng each run) is t_invite_flow's; the vector freezes the wrap and the proof.
    IV = V["invite"]
    iv = bytes.fromhex(IV["invite"])
    check(o.wrap16(iv, bytes.fromhex(IV["creator_secret"]), IV["invite_id"], IV["nonce"]).hex()
          == IV["wrapped"], "the twin's invite wrap drifted")
    check(IV["invite_id"] != w["key_id"] and IV["nonce"] != w["nonce"] and IV["wrapped"] !=
          IV["invite"], "the invite vector reuses the wrap vector's inputs or says the invite")
    check(o.invite_proof(iv, bytes.fromhex(IV["pair_id"]), bytes.fromhex(IV["pk_caller"]),
                         bytes.fromhex(IV["pk_orb"]), IV["name"]).hex() == IV["proof"],
          "the twin's invite proof drifted")
    check(o.invite_proof(iv, bytes.fromhex(IV["pair_id"]), bytes.fromhex(p["pk_orb"]),
                         bytes.fromhex(IV["pk_caller"]), IV["name"]).hex() != IV["proof"],
          "the invite proof does not care which key is which")
    check(o.invite_proof(iv, bytes.fromhex(IV["pair_id"]), bytes.fromhex(IV["pk_caller"]),
                         bytes.fromhex(IV["pk_orb"]), "Someone else").hex() != IV["proof"],
          "the invite proof does not care what the caller is called")
    # ... and the core's mint reproduces the vector byte for byte: the caller laid down with the
    # vector's creator secret, a queue that says the vector's id then the vector's invite, the
    # vector's nonce. The mint draws the id first, so the queue is laid out in that order.
    P.v("setc", 0, MGR_ID, "Test-Cell", "phone", 0, 31,
        hx(bytes.fromhex(IV["creator_secret"])), EPOCH, 0)
    P.v("push", IV["invite_id"] + IV["invite"])
    st, s1 = P.v("imin", 0, 1, IV["nonce"], hx(b"{}"))[:2]
    check(st == "200" and json.loads(s1) == {"id": IV["invite_id"], "wrapped": IV["wrapped"],
                                             "expires": IV["expires"]},
          "the core's mint is not the vector's: %s %s" % (st, s1))


def t_host():
    """§8 step 1 and §6: who may knock."""
    clean_list()
    for h, want in [(MDNS, 1), ("ORB-ABC123.LOCAL", 1), ("orb-abc123.local.", 1),
                    (MDNS + ":80", 1), (STA, 1), ("192.168.1.8", 0), ("localhost", 0),
                    ("127.0.0.1", 0), ("orb-abc123.local:8080", 0), ("evil.com", 0),
                    (MDNS + ".evil.com", 0), ("", 0), ("orb-abc123.local.", 1)]:
        got = P.v("host", hx(h), STA, "", MDNS, 80)[1]
        check(got == ("1" if want else "0"), "host_ok(%r) = %s, wanted %d" % (h, got, want))
    check(P.v("host", hx(STA), "", "", "", 80)[1] == "0", "an empty sta_ip must never match")
    check(P.v("host", hx(MDNS), hx(STA), "", "", 0)[1] == "0", "port 0 must not match")
    v = gate("GET", "/api/v1/status", host="evil.example")
    check(v.status == 421 and v.code == "wrong_host", "a foreign Host got %r" % v)
    v = gate("GET", "/generate_204", host="anything.example")
    check(v.status == 0, "the captive probes must not need our Host: %r" % v)
    v = gate("GET", "/", host=STA)
    check(v.status == 0, "an OPEN route only needs the host check to hold: %r" % v)
    v = gate("GET", "/", host="1.2.3.4.in-addr.arpa")
    check(v.status == 421 and v.code == "wrong_host",
          "an OPEN route with someone else's Host is still refused: %r" % v)
    check(P.v("rclass", "/api/v1/nothing", "GET")[1] == "never", "an unknown route is not NEVER")
    check(P.v("rclass", "/api/v1/pair/begin", "GET")[1] == "never",
          "a POST route answered GET: must be NEVER")
    check(P.v("rclass", "/api/v1/debug/anything", "GET")[1] == "debug", "no debug prefix")
    # K2b §3.1: the factory reset is a signed route of its own class, three ways.
    for p in ["/api/v1/factory", "/api/v1/factory/wait", "/api/v1/factory/cancel"]:
        check(P.v("rclass", p, "POST")[1] == "reset", "%s is not the reset class" % p)
        check(P.v("rclass", p, "GET")[1] == "never", "%s answers a GET" % p)
    # §4: NEVER answers 403 forbidden, and it answers that before anyone's signature is read.
    v = gate("POST", "/api/v1/nothing")
    check(v.status == 403 and v.code == "forbidden", "a NEVER door with no signature: %r" % v)
    v = gate("POST", "/api/v1/factory", cid=MGR_ID, secret=MGR_SEC)
    check(v.status == 0 and v.cls == "reset", "the LAN door to a reset is shut: %r" % v)
    v = gate("POST", "/api/v1/ota", cid=MGR_ID, secret=MGR_SEC)
    check(v.status == 0, "a manager may reach the firmware route (§6): %r" % v)
    v = gate("GET", "/api/v1/nothing", cid=MGR_ID, secret=MGR_SEC)
    check(v.status == 403 and v.code == "forbidden", "a route outside the table: %r" % v)


# One route per class, as the gate sees it (§6's table).
CLASS_ROUTE = {
    "read": ("GET", "/api/v1/config"), "settings": ("POST", "/api/v1/reboot"),
    "themes": ("POST", "/api/v1/sd/theme"), "apps": ("POST", "/api/v1/apps/install"),
    "files": ("POST", "/api/v1/sd/mkdir"), "control": ("POST", "/api/v1/control/knob"),
    "pairadmin": ("GET", "/api/v1/paired"), "wifi": ("POST", "/api/v1/wifi/mode"),
    "wifi_setup": ("GET", "/api/v1/wifi/scan"), "firmware": ("POST", "/api/v1/ota"),
    "debug": ("GET", "/api/v1/screen"), "reset": ("POST", "/api/v1/factory"),
    "pageopen": ("POST", "/api/v1/pages/open"),
}
ALL_SCOPES = 31
ROWS = {"manager": ("a1b2c3d4e5f60718", MGR_SEC),
        "phone": ("1111111122222222", bytes([1] * 32)),
        "sdk": ("3333333344444444", bytes([2] * 32)),
        "key": ("5555555566666666", bytes([3] * 32)),
        "bearer": ("7777777788888888", bytes([4] * 32)),
        "ro": ("9999999900000000", bytes([5] * 32))}
MAY = {  # class -> the kinds §6 lets through, as K2b §1 amends it: a phone is a person
    "read": ["manager", "phone", "sdk", "key", "ro"],
    "settings": ["manager", "phone", "sdk", "key"],
    "themes": ["manager", "phone", "sdk", "key"],
    "apps": ["manager", "phone", "sdk", "key"],
    "files": ["manager", "phone", "sdk"],
    "control": ["manager", "phone", "sdk", "key", "bearer"],
    "pairadmin": ["manager", "phone", "sdk"],
    "wifi": ["manager", "phone", "sdk"],
    "wifi_setup": ["manager", "phone", "sdk"],
    "firmware": ["manager", "phone", "sdk"],
    "debug": ["manager", "phone", "sdk"],
    "reset": ["manager", "phone", "sdk"],
    "pageopen": ["manager", "phone", "sdk"],      # page-auth owner Q3: persons only
}


def t_rights():
    """§6's rights, as the gate answers them rather than as orb_auth_may answers them."""
    clean_list()
    kinds = {"phone": (1, 0, ALL_SCOPES), "sdk": (2, 0, ALL_SCOPES), "key": (3, 1, ALL_SCOPES),
             "bearer": (4, 2, 16), "ro": (5, 1, 1)}
    word = {"phone": "phone", "sdk": "sdk", "key": "key", "bearer": "key", "ro": "key"}
    for who, (i, ty, sc) in kinds.items():
        P.v("setc", i, ROWS[who][0], who, word[who], ty, sc, hx(ROWS[who][1]), EPOCH, 0)
    P.v("save")
    for cls, who_ok in MAY.items():
        m, path = CLASS_ROUTE[cls]
        for who, (cid, sec) in ROWS.items():
            kw = {"cid": cid, "secret": sec}
            if cls == "control":
                kw["body"] = b'{"turn":1}'
            v = gate(m, path, **kw)
            if who == "bearer":
                # §8: a bearer key is not on the list of things that may sign, so the gate
                # answers it unpaired rather than forbidden, before any rights are read.
                check(v.status == 401 and v.code == "unpaired",
                      "a bearer key signing on %s: %r, §8 says unpaired" % (cls, v))
                continue
            check((v.status != 403) == (who in who_ok),
                  "%s on %s: %r, §6 says %s" % (who, cls, v, who in who_ok))
    # A bearer key reaches control and nothing else, and only by its header (§5).
    tok = o.bearer_header(ROWS["bearer"][0], ROWS["bearer"][1])
    v = gate("POST", "/api/v1/control/knob", body=b'{"press":true}', auth=tok)
    check(v.status == 0 and v.bearer and v.cls == "control", "a bearer key on control: %r" % v)
    for cls in ["read", "settings", "pairadmin", "firmware", "debug", "themes", "apps", "reset",
                "pageopen"]:
        m, path = CLASS_ROUTE[cls]
        v = gate(m, path, auth=tok)
        check(v.status == 403 and v.code == "forbidden", "a bearer key on %s: %r" % (cls, v))
    # A bearer key may not sign, and a signed key may not ride the header (§8 steps 5 and 6).
    # On a route the class check would not wave through: an OPEN route answers before either.
    v = gate("GET", "/api/v1/paired", cid=ROWS["bearer"][0], secret=ROWS["bearer"][1])
    check(v.status == 401 and v.code == "unpaired", "a bearer key signed a request: %r" % v)
    v = gate("GET", "/api/v1/paired", cid=ROWS["ro"][0], secret=ROWS["ro"][1],
             auth=o.bearer_header(ROWS["ro"][0], ROWS["ro"][1]))
    check(v.status == 401 and v.code == "unpaired", "a signed key rode the bearer header: %r" % v)
    # A token that is not shaped like one of ours, and one that is shaped right but is not on
    # the list, both answer unpaired, like any unknown caller (§8 step 5).
    for bad, want in [("Bearer orbk_zzzzzzzzzzzzzzzz_" + "0" * 64, "unpaired"),
                      ("Bearer orbk_7777777788888888_" + "0" * 63, "unpaired"),
                      ("Bearer orbk_777777788888888_" + "0" * 64, "unpaired"),
                      ("Bearer 7777777788888888_" + "0" * 64, "unpaired"),
                      ("Bearer orbk_7777777788888888_" + "0" * 32 + "_" + "0" * 31,
                       "unpaired"),
                      ("Bearer orbk_7777777788888888_" + "0" * 64, "unpaired"),
                      ("Basic Zm9vOmJhcg==", "unpaired")]:
        v = gate("POST", "/api/v1/control/knob", body=b'{"press":true}', auth=bad)
        check(v.status == 401 and v.code == want,
              "%r answered %r, §8 says %r" % (bad[:28], v.code, want))
    # During a set-up boot the Wi-Fi doors are open to anyone (§6); outside it they are not.
    v = gate("GET", "/api/v1/wifi/scan", setup=True)
    check(v.status == 0 and v.cls == "wifi_setup", "set-up's scan is closed: %r" % v)
    v = gate("GET", "/api/v1/wifi/scan")
    check(v.status == 401 and v.code == "unpaired", "an unpaired scan outside set-up: %r" % v)
    v = gate("POST", "/api/v1/wifi/join", body=b'{"ssid":"x"}', setup=True)
    check(v.status == 0, "set-up's join is closed: %r" % v)


AP = "192.168.4.1"


def t_sdwipe():
    """sdw-design §4.2: the setup page's SD card erase ask. WIFI_SETUP: open in a setup boot under
    the orb's own names, unsigned refused outside one, a foreign Host 421 always (a rebound page or
    a captive browser's probe name never reaches the handler), a GET is no route at all."""
    clean_list()
    hot = ("", AP, MDNS)
    ask = b'{"confirm":"ERASE"}'
    for host in [AP, MDNS]:
        v = gate("POST", "/api/v1/setup/sdwipe", body=ask, host=host, setup=True, addrs=hot)
        check(v.status == 0 and v.cls == "wifi_setup",
              "setup boot, the erase ask under its own %r must reach the handler: %r" % (host, v))
    for host in ["evil.example", "connectivitycheck.gstatic.com", "192.168.4.2", AP + ":8080"]:
        v = gate("POST", "/api/v1/setup/sdwipe", body=ask, host=host, setup=True, addrs=hot)
        check(v.status == 421 and v.code == "wrong_host",
              "setup boot, the erase ask under a foreign Host %r: %r" % (host, v))
    v = gate("POST", "/api/v1/setup/sdwipe", body=ask)
    check(v.status == 401 and v.code == "unpaired",
          "outside a setup boot an unsigned erase ask must be refused: %r" % v)
    v = gate("POST", "/api/v1/setup/sdwipe", body=ask, host="evil.example")
    check(v.status == 421, "outside a setup boot, a foreign Host: %r" % v)
    v = gate("GET", "/api/v1/setup/sdwipe", host=AP, setup=True, addrs=hot)
    check(v.status == 403 and v.cls == "never", "a GET of the erase door is no route: %r" % v)


def t_portal():
    """F16: the setup hotspot's captive page. A phone's sign-in browser asks under the probe's
    own name (the captive DNS answers every name with the hotspot), so during a setup boot a GET
    whose Host is not ours is sent to the orb's own address instead of a 421 it cannot read past.
    Nothing a handler answers runs for that Host, a non-GET is still refused, and outside a setup
    boot, or with no hotspot, the K2 check is exactly what it was."""
    clean_list()
    check(P.v("portal", AP, 80)[1] == "19:http://192.168.4.1/", "the portal URL on port 80")
    check(P.v("portal", AP, 8080)[1] == "24:http://192.168.4.1:8080/",
          "a non-80 port must be in the portal URL")
    check(P.v("portal", "", 80)[1].startswith("0:"), "no hotspot, no portal URL")
    check(P.v("portal", AP, 0)[1].startswith("0:"), "port 0 is no portal")
    hot = ("", AP, MDNS)                         # a setup boot: the hotspot only
    for host in ["connectivitycheck.gstatic.com", "captive.apple.com", "evil.example",
                 "192.168.4.2", AP + ":8080"]:
        for path in ["/", "/api/v1/status", "/api/v1/wifi/scan", "/api/v1/paired"]:
            v = gate("GET", path, host=host, setup=True, addrs=hot)
            check(v.status == 302 and v.code == "portal",
                  "setup boot, GET %s under %r must go to the portal: %r" % (path, host, v))
    # The orb's own names are served as before.
    for host in [AP, MDNS, AP + ":80"]:
        v = gate("GET", "/", host=host, setup=True, addrs=hot)
        check(v.status == 0, "setup boot, GET / under its own %r: %r" % (host, v))
    # A foreign Host never reaches a door that changes the orb, setup boot or not.
    for path, body in [("/api/v1/wifi/join", b'{"ssid":"x"}'), ("/api/v1/wifi/ap", b"{}"),
                       ("/api/v1/pair/begin", b"{}"), ("/api/v1/factory", b"{}")]:
        v = gate("POST", path, body=body, host="evil.example", setup=True, addrs=hot)
        check(v.status == 421 and v.code == "wrong_host",
              "setup boot, POST %s under a foreign Host: %r" % (path, v))
    # No Host at all is not a captive browser: still 421, as k2-3 says.
    v = gate("GET", "/", host="", setup=True, addrs=hot)
    check(v.status == 421 and v.code == "wrong_host", "setup boot, no Host: %r" % v)
    # A setup flag with no hotspot up (no AP address) has no portal to send anyone to.
    v = gate("GET", "/", host="evil.example", setup=True)
    check(v.status == 421 and v.code == "wrong_host", "setup flag, no hotspot: %r" % v)
    # Normal mode, with or without an AP address in the list: K2's 421, unchanged.
    for addrs in [(STA, "", MDNS), (STA, AP, MDNS)]:
        for path in ["/", "/api/v1/status", "/api/v1/paired"]:
            v = gate("GET", path, host="evil.example", addrs=addrs)
            check(v.status == 421 and v.code == "wrong_host",
                  "normal mode, GET %s under a foreign Host (%r): %r" % (path, addrs, v))
    # The captive probes themselves still answer any Host, in or out of setup.
    v = gate("GET", "/generate_204", host="connectivitycheck.gstatic.com", setup=True, addrs=hot)
    check(v.status == 0 and v.cls == "captive", "setup boot, the probe: %r" % v)


def t_keys():
    """§5: what a key may be, what comes back, and what it cannot do."""
    for ty, sc, want in [("signed", ["read"], 200), ("signed", ["read", "control"], 200),
                         ("bearer", ["control"], 200), ("bearer", ["read", "control"], 400),
                         ("bearer", ["read"], 400), ("signed", [], 400),
                         ("signed", ["nonsense"], 400), ("signed", ["read", "read"], 400),
                         ("signed", ["apps"], 200), ("nonsense", ["read"], 400),
                         ("signed", ["read", "settings", "themes", "apps", "control"], 200)]:
        clean_list()
        st, s1 = P.v("keys", 0, 1, hx(NONCE), bodj({"name": "K", "type": ty, "scopes": sc}))[:2]
        check(st == str(want), "type %r scopes %r -> %s, wanted %d" % (ty, sc, st, want))
    # K2b §1: a phone holds `apps`, so it may mint one — and the subset rule still bites a
    # caller that does not hold the scope. A caller that is not a person may not reach the
    # route at all; a key may not mint anything.
    clean_list()
    P.v("setc", 1, "1111111122222222", "Phone", "phone", 0, ALL_SCOPES,
        hx(bytes([1] * 32)), EPOCH, 0)
    st = P.v("keys", 1, 1, hx(NONCE), bodj({"name": "K", "type": "signed",
                                           "scopes": ["apps"]}))[0]
    check(st == "200", "a phone cannot mint an apps key (§1)")
    P.v("setc", 1, "1111111122222222", "Phone", "phone", 0, 1 | 2 | 4 | 16,
        hx(bytes([1] * 32)), EPOCH, 0)
    st = P.v("keys", 1, 1, hx(NONCE), bodj({"name": "K", "type": "signed",
                                           "scopes": ["apps"]}))[0]
    check(st == "400", "a phone minted an apps key it does not hold")
    st = P.v("keys", 1, 1, hx(NONCE), bodj({"name": "K", "type": "signed",
                                           "scopes": ["read", "settings"]}))[0]
    check(st == "200", "a phone cannot mint a key inside its own scopes")
    st = P.v("keys", 9, 1, hx(NONCE), bodj({"name": "K", "type": "signed", "scopes": ["read"]}))[0]
    check(st == "403", "keys_create accepted a caller that is not there")
    P.v("setc", 2, "5555555566666666", "K", "key", 1, 31, hx(bytes([3] * 32)), EPOCH, 0)
    st = P.v("keys", 2, 1, hx(NONCE), bodj({"name": "K", "type": "signed", "scopes": ["read"]}))[0]
    check(st == "403", "a key minted a key")
    # The wrap: the creator alone can undo it, and the answer never holds the key itself.
    clean_list()
    P.v("push", hx(bytes(range(8, 48))))
    st, s1 = P.v("keys", 0, 1, hx(NONCE), bodj({"name": "Kettle", "type": "signed",
                                               "scopes": ["read", "control"]}))[:2]
    j = json.loads(s1)
    sec = bytes(range(16, 48))
    check(st == "200" and set(j) == {"id", "type", "scopes", "wrapped"}, "a key answer: %s" % s1)
    check(j["type"] == "signed" and j["scopes"] == ["read", "control"], "a key answer's fields: %r" % j)
    check(len(j["id"]) == 16 and len(j["wrapped"]) == 64, "a key answer's shapes: %r" % j)
    check(o.unwrap(j["wrapped"], MGR_SEC, j["id"], NONCE) == sec, "the wrap does not undo")
    check(hx(sec) not in s1 and "secret" not in s1, "the answer carried the key itself")
    st = P.v("keys", 0, 1, "zz" + NONCE[2:], bodj({"name": "K", "type": "signed",
                                                  "scopes": ["read"]}))[0]
    check(st == "400", "a malformed X-Orb-Nonce was not bad_request")
    # The new key signs at once, inside its scopes and no wider.
    check(gate("GET", "/api/v1/config", cid=j["id"], secret=sec).status == 0,
          "a new signed key cannot read")
    v = gate("POST", "/api/v1/apps/install", cid=j["id"], secret=sec, body=b"{}")
    check(v.status == 403 and v.code == "forbidden", "a read+control key installed an app: %r" % v)
    # A bearer key: the token the SDK builds from the unwrapped bytes is what the gate wants.
    clean_list()
    P.v("push", hx(bytes(range(40, 80))))
    st, s1 = P.v("keys", 0, 1, hx(NONCE), bodj({"name": "Remote", "type": "bearer",
                                               "scopes": ["control"]}))[:2]
    j = json.loads(s1)
    tok = o.bearer_header(j["id"], bytes(range(48, 80)))
    check(tok.startswith("Bearer orbk_") and len(tok) == 7 + 86, "the SDK's token shape: %r" % tok)
    v = gate("POST", "/api/v1/control/knob", body=b'{"turn":-3}', auth=tok)
    check(v.status == 0 and v.bearer, "a fresh bearer key cannot control: %r" % v)
    v = gate("GET", "/api/v1/paired", auth=tok)
    check(v.status == 403, "a bearer key read the paired list: %r" % v)


def t_time_and_nonce():
    """§4 and §8 steps 7 to 11: the boot, the window, the replay store."""
    clean_list()
    kw = {"cid": MGR_ID, "secret": MGR_SEC}
    for d, want in [(0, 0), (299, 0), (300, 0), (301, 401), (-300, 0), (-301, 401),
                    (3000, 401), (-3000, 401)]:
        v = gate("GET", "/api/v1/paired", t=EPOCH + d, **kw)
        check(v.status == want, "X-Orb-Time %+d: %r, wanted %d" % (d, v, want))
        if want == 401:
            j = v.json
            check(v.code == "stale_time" and j["code"] == "stale_time" and
                  j["error"] == "the request's time is more than five minutes from the orb's clock"
                  and j["epoch"] == EPOCH and j["boot"] == BOOT,
                  "stale_time's answer is not §8's: %r" % j)
    v = gate("GET", "/api/v1/paired", boot_hex="00" * 16, **kw)
    check(v.status == 401 and v.code == "stale_boot", "a foreign boot id: %r" % v)
    if v.status == 401:
        j = v.json
        check(j["error"] == "the orb restarted since this was signed"
              and j["epoch"] == EPOCH, "stale_boot's answer: %r" % j)
    for tm in ["", "-5", "5.0", "1e9", "0x10", "1234567890123", " 12", "12 ", "+12"]:
        clean_list()
        _, s1, s2 = P.v("chk", "GET", "/api/v1/paired", MDNS, "", hx(hashlib.sha256(b"").hexdigest()),
                        "0" * 64, hx(BOOT), hx(MGR_ID), hx(tm), hx(next_nonce()), hx(STA), "",
                        hx(MDNS), 80, 0, 0, EPOCH)
        check(s1.split(";")[0] == "401" and json.loads(s2)["code"] == "stale_time",
              "X-Orb-Time %r was not stale_time: %s" % (tm, s1))
    # The signature must be recomputed for the odd time values, so check them unsigned: the
    # order is boot, then time, then the hex fields, then the HMAC (§8's steps 7 to 9).
    for f, code in [("boot", "stale_boot"), ("time", "stale_time"), ("nonce", "bad_signature"),
                    ("body", "bad_signature"), ("sig", "bad_signature"), ("caller", "unpaired")]:
        clean_list()
        args = {"boot": "zz" + BOOT[2:], "time": "x", "nonce": "Q" * 32, "body": "0" * 63,
                "sig": "0" * 63, "caller": "n0t hexadecimal"}
        h = o.sign(MGR_SEC, "GET", "/api/v1/paired", b"", EPOCH, NONCE, BOOT, MGR_ID)
        h["X-Orb-" + f[0].upper() + f[1:]] = args[f]
        if f == "body":
            h["X-Orb-Body"] = "0" * 63
        _, s1 = P.v("chk", "GET", "/api/v1/paired", MDNS, "", hx(h["X-Orb-Body"]), hx(h["X-Orb-Sig"]),
                    hx(h["X-Orb-Boot"]), hx(h["X-Orb-Caller"]), hx(h["X-Orb-Time"]),
                    hx(h["X-Orb-Nonce"]), hx(STA), "", hx(MDNS), 80, 0, 0, EPOCH)[:2]
        check(s1.split(";")[1] == code, "a bad %s answered %s, wanted %s" % (f, s1, code))
    # A caller id that is not in the list, and one that is not hex.
    clean_list()
    v = gate("GET", "/api/v1/paired", cid="a1b2c3d4e5f60719", secret=MGR_SEC)
    check(v.status == 401 and v.code == "unpaired", "an unknown caller id: %r" % v)
    # One nonce, once: the same request twice is a replay, and the second time changes nothing.
    clean_list()
    v = gate("GET", "/api/v1/paired", nonce="a" * 32, **kw)
    check(v.status == 0, "the first use of a nonce was refused: %r" % v)
    v = gate("GET", "/api/v1/paired", nonce="a" * 32, **kw)
    check(v.status == 401 and v.code == "replayed"
          and v.json["error"] == "this request was already used",
          "a replayed nonce: %r" % v)
    # X-Orb-Time 0 is refused: the replay store marks an empty slot with t == 0, so a request
    # stored at time 0 would be replayable while an unset clock (it starts at 0 at boot) is
    # within five minutes of it.
    clean_list()
    v = gate("GET", "/api/v1/paired", t=0, nonce="c" * 32, now=100, **kw)
    check(v.status == 401 and v.code == "stale_time", "X-Orb-Time 0 on an unset clock: %r" % v)
    v = gate("GET", "/api/v1/paired", t=0, nonce="c" * 32, now=100, **kw)
    check(v.status == 401, "X-Orb-Time 0 twice on an unset clock, the second time: %r" % v)
    v = gate("GET", "/api/v1/paired", t=1, nonce="d" * 32, now=100, **kw)
    check(v.status == 0, "X-Orb-Time 1 on an unset clock was refused: %r" % v)
    # A refused request must not spend a nonce (§8 step 11's ordering).
    clean_list()
    v = gate("GET", "/api/v1/paired", nonce="b" * 32, cid="ffffffffffffffff", secret=MGR_SEC)
    check(v.status == 401 and v.code == "unpaired", "an unsigned request: %r" % v)
    v = gate("GET", "/api/v1/paired", nonce="b" * 32, **kw)
    check(v.status == 0, "a refused request spent the nonce")
    clock()


SLOTS = 32                          # ORB_AUTH_NONCE_SLOTS, per caller since F17


def eight_callers():
    """Eight managers in slots 0..7, each with its own id and secret."""
    boot_from_rng()
    out = []
    for i in range(8):
        cid = "%016x" % (0xc0de0000 + i)
        sec = hashlib.sha256(b"caller %d" % i).digest()
        P.v("setc", i, cid, "Caller-%d" % i, "manager", 0, 31, hx(sec), EPOCH, 0)
        out.append({"cid": cid, "secret": sec})
    P.v("save")
    clock()
    return out


def t_replay_store():
    """F17 (bench integration-7): one 96-entry store for the whole orb, live for 300 s, filled
    in ~2.5 min of ordinary polling, and every signed caller got 429 busy. Now one store per
    caller that evicts its oldest entry under a floor no request may go back below."""
    cs = eight_callers()
    # 1 req/s from each of 8 callers for longer than the whole window, with the hub's busiest
    # second on the bench (13 requests) from caller 0 every 10 s: never refused.
    sent = {i: [] for i in range(8)}
    refused = []
    for s_ in range(0, 2 * 300 + 30):
        for i, kw in enumerate(cs):
            for _ in range(13 if (i == 0 and s_ % 10 == 0) else 1):
                n = next_nonce()
                v = gate("GET", "/api/v1/apps", t=EPOCH + s_, now=EPOCH + s_, nonce=n, **kw)
                if v.status != 0:
                    refused.append((s_, i, v))
                sent[i].append((EPOCH + s_, n))
    check(not refused, "sustained 1 req/s from 8 callers was refused %d times, first %r"
          % (len(refused), refused[:1]))
    now = EPOCH + 2 * 300 + 30
    # A replay inside the window is refused, whether its nonce is still stored (2 s old) or
    # long evicted (250 s old), and the second sending of the replay too.
    for age in (2, 31, 120, 250, 299):
        for i in (0, 3, 7):
            t, n = [x for x in sent[i] if x[0] == now - 1 - age][0]
            for _ in range(2):
                v = gate("GET", "/api/v1/apps", t=t, now=now, nonce=n, **cs[i])
                check(v.status == 401 and v.code == "replayed",
                      "caller %d's request from %d s ago was accepted again: %r" % (i, age, v))
    # ... and one older than the window is stale_time, as it always was.
    t, n = sent[5][0]
    v = gate("GET", "/api/v1/apps", t=t, now=now, nonce=n, **cs[5])
    check(v.status == 401 and v.code == "stale_time", "a replay from %d s ago: %r" % (now - t, v))
    # A nonce another caller has live is spent for this one too (§4: one nonce, one request).
    t, n = [x for x in sent[0] if x[0] == now - 3][0]
    v = gate("GET", "/api/v1/apps", t=now, now=now, nonce=n, **cs[2])
    check(v.status == 401 and v.code == "replayed", "caller 0's live nonce under caller 2: %r" % v)
    # A new request a few seconds out of order (inside the store's span) is still accepted.
    v = gate("GET", "/api/v1/apps", t=now - 6, now=now, **cs[2])
    check(v.status == 0, "a request signed 6 s before the newest was refused: %r" % v)

    # A flood from one caller (200 requests a second for 10 s) never refuses the others, and
    # every replay of the flood is refused afterwards.
    cs = eight_callers()
    flood = []
    other_refused = []
    flood_429 = 0
    for s_ in range(10):
        for _ in range(200):
            n = next_nonce()
            v = gate("GET", "/api/v1/apps", t=EPOCH + s_, now=EPOCH + s_, nonce=n, **cs[1])
            if v.status == 0:
                flood.append((EPOCH + s_, n))
            elif v.code == "busy":
                flood_429 += 1
        for i in (0, 2, 3, 4, 5, 6, 7):
            v = gate("GET", "/api/v1/apps", t=EPOCH + s_, now=EPOCH + s_, **cs[i])
            if v.status != 0:
                other_refused.append((s_, i, v))
    check(not other_refused, "one caller's flood refused another: %r" % other_refused[:1])
    check(flood_429 > 0 and all(v == SLOTS for v in [len([f for f in flood if f[0] == EPOCH + k])
                                                     for k in range(10)]),
          "the flooder kept %d a second, wanted %d, and %d were busy" %
          (len(flood) // 10, SLOTS, flood_429))
    v = gate("GET", "/api/v1/apps", t=EPOCH + 10, now=EPOCH + 10, nonce="%032x" % 0xb1, **cs[1])
    check(v.status == 0, "the flooder is still refused a second later: %r" % v)
    escaped = [f for f in flood
               if gate("GET", "/api/v1/apps", t=f[0], now=EPOCH + 10, nonce=f[1],
                       **cs[1]).status != 401]
    check(not escaped, "%d of the flood's %d requests were accepted twice" % (len(escaped), len(flood)))
    # The busy answer is still §8's sentence, and it is the flooding caller's alone.
    for k in range(SLOTS):
        gate("GET", "/api/v1/apps", t=EPOCH + 20, now=EPOCH + 20, **cs[6])
    v = gate("GET", "/api/v1/apps", t=EPOCH + 20, now=EPOCH + 20, **cs[6])
    check(v.status == 429 and v.code == "busy"
          and v.json["error"] == "too many signed requests at once; try again in a minute",
          "the %dth request in one second: %r" % (SLOTS + 1, v))
    v = gate("GET", "/api/v1/apps", t=EPOCH + 20, now=EPOCH + 20, **cs[4])
    check(v.status == 0, "caller 4 was refused while caller 6 was busy: %r" % v)
    # A slot a new pairing reuses starts with a clean store: the old caller's floor does not
    # refuse the new caller's first request.
    for k in range(SLOTS + 1):
        gate("GET", "/api/v1/apps", t=EPOCH + 40 + k, now=EPOCH + 40 + k, **cs[3])
    sec = hashlib.sha256(b"new caller").digest()
    P.v("setc", 3, "%016x" % 0xfeed, "Newcomer", "manager", 0, 31, hx(sec), EPOCH, 0)
    v = gate("GET", "/api/v1/apps", t=EPOCH + 30, now=EPOCH + 80,
             cid="%016x" % 0xfeed, secret=sec)
    check(v.status == 0, "a new caller in a reused slot met the old caller's floor: %r" % v)
    clock()


def t_glass_gate():
    """F18 (owner ruling 2026-11-21): a question card on the glass closes every door that changes
    what the orb runs, with F14's 409 confirm_busy body; reads and plain card uploads stay open.
    The gate (h_gate) asks orb_auth_glass_gated, then orb_confirm_would_busy, whose card half is
    orb_auth_card_held — checked here too, for a RESET card and a pairing card."""
    POST, GET = 2, 1
    closed = ["/api/v1/apps/install?id=clock", "/api/v1/apps/install?id=clock&defer=1",
              "/api/v1/apps/uninstall?id=clock", "/api/v1/ota", "/api/v1/sd/bundle?id=radar-scope",
              "/api/v1/sd/theme", "/api/v1/sd/theme?overwrite=1"]
    open_ = [("/api/v1/apps", GET), ("/api/v1/status", GET), ("/api/v1/log", GET),
             ("/api/v1/sd", GET), ("/api/v1/sd/ls?path=%2F", GET), ("/api/v1/sd/write?path=x", POST),
             ("/api/v1/sd/app", POST), ("/api/v1/sd/app?overwrite=1", POST),
             ("/api/v1/factory/cancel", POST), ("/api/v1/factory/wait", POST),
             ("/api/v1/control/knob", POST), ("/api/v1/control/show", POST),
             ("/api/v1/pair/wait", POST), ("/api/v1/paired", GET), ("/api/v1/apps/settings", GET),
             ("/api/v1/apps/install", GET), ("/api/v1/ota", GET), ("/api/v1/otax", POST),
             ("/api/v1/apps/installx", POST), ("/api/v1/sd/themes", POST), ("", POST)]
    for t in closed:
        check(P.v("glassg", hx(t), POST)[1] == "1", "%s is not closed by a card on the glass" % t)
    for t, m in open_:
        check(P.v("glassg", hx(t), m)[1] == "0", "%s %s is closed by a card on the glass" % (m, t))
    sent = "another question is on the orb's glass; try again"
    for t, stem in [("/api/v1/apps/install?id=clock", "clock"),
                    ("/api/v1/apps/install?defer=1&id=pomodoro", "pomodoro"),
                    ("/api/v1/sd/bundle?id=radar-scope.v2", "radar-scope.v2"),
                    ("/api/v1/ota", None), ("/api/v1/sd/theme?overwrite=1", None),
                    ('/api/v1/apps/install?id=a"b', None), ("/api/v1/apps/install?id=a%22b", None),
                    ("/api/v1/apps/install?id=" + "x" * 65, None), ("/api/v1/apps/install?id=", None),
                    ("/api/v1/apps/install?xid=clock", None)]:
        r = P.v("glassj", hx(t), 200)[1]
        n, _, body = r.partition(":")
        try:
            j = json.loads(body)
        except ValueError:
            j = None
        check(j == {"error": "confirm_busy", "code": "confirm_busy", "stem": stem, "detail": sent}
              and int(n) == len(body),
              "the glass refusal for %s: %r" % (t[:60], r))
    check(P.v("glassj", hx("/api/v1/ota"), 40)[1].startswith("-1:"), "a short buffer was overrun")
    # the card half of orb_confirm_would_busy: a waiting RESET card and a pairing card hold the
    # glass, and once it is over the doors open again (the same request then goes through)
    clean_list()
    check(P.v("held", T0)[1] == "0", "a fresh core holds the glass")
    rid = asked()
    check(P.v("held", T0 + 10)[1] == "1", "an armed RESET card does not hold the glass")
    st = P.v("rcancel", 0, 1, bodj({"reset": rid}))[0]
    check(st == "200" and P.v("held", T0 + 20)[1] == "0",
          "a cancelled RESET card still holds the glass (%s)" % st)
    rid = asked()
    check(P.v("held", T0 + 121 * 1000)[1] == "0", "a timed-out RESET card (120 s) still holds")


def t_body():
    """§4's body hash, streamed: the guard is the hash, not the declared length."""
    clean_list()
    kw = {"cid": MGR_ID, "secret": MGR_SEC}
    body = b'{"tz":"UTC"}'
    want = hashlib.sha256(body).hexdigest()
    v = gate("POST", "/api/v1/config", body=body, **kw)
    check(v.status == 0 and v.armed and v.extra == want, "a body route's verdict: %r" % v)
    # The body cap belongs to the routes that carry one, not to the gate (§3, §5, §7): 415 for
    # the content type, 413 past 512 bytes, at every one of those doors.
    big = hx(b"x" * 513)
    for verb, line in [("pair/begin", ("begin", 1, big)), ("pair/reveal", ("reveal", 1, big)),
                       ("pair/wait", ("wait", 1, big)), ("keys", ("keys", 0, 1, hx(NONCE), big)),
                       ("paired/remove", ("prm", 1, big))]:
        st, s1 = P.v(*line)[:2]
        check(st == "413" and json.loads(s1)["code"] == "too_large",
              "%s at 513 bytes: %s %s" % (verb, st, s1))
    for verb, line in [("pair/begin", ("begin", 0, hx(b'{"name":"x"}'))),
                       ("keys", ("keys", 0, 0, hx(NONCE), hx(b'{"name":"x"}'))),
                       ("paired/remove", ("prm", 0, hx(b'{"id":"%s"}' % ROWS["key"][0].encode()))),
                       ("control/show", ("showp", 0, hx(b'{"app":"clock"}'))),
                       ("control/knob", ("knobp", 0, hx(b'{"turn":1}')))]:
        got = P.v(*line)[1]
        expect = "json_only" if line[0] in ("showp", "knobp") else \
            '{"error":"send this as application/json","code":"json_only"}'
        check(got == expect, "%s without application/json: %s" % (verb, got))
    check(P.v("showp", 1, big)[1] == "too_large", "control/show took 513 bytes")
    check(P.v("knobp", 1, big)[1] == "too_large", "control/knob took 513 bytes")
    # Streaming the exact bytes passes; one wrong byte, one extra byte, or stopping short does not.
    def fed(data, chunk, clen=None, extra=0, hash_of=None):
        """The verdict first (that is where the hash is armed), then the streamed bytes."""
        n = len(body) if clen is None else clen
        P.v("chk", "POST", "/api/v1/config", MDNS, "", hx(hash_of or want), "0" * 64, hx(BOOT),
            hx(MGR_ID), hx(str(EPOCH)), hx(next_nonce()), hx(STA), "", hx(MDNS), 80,
            n, 0, EPOCH)
        return P.v("arm", n, chunk, extra, hx(data), hash_of or want)[1]
    check(fed(body, 1) == "1 0 0", "the whole body in 1-byte pieces failed")
    check(fed(body, 7) == "1 0 0", "the whole body in 7-byte pieces failed")
    check(fed(b'{"tz":"PST"}', 3) == "0 1 0", "a swapped body did not go bad")
    check(fed(body, 4, clen=len(body) + 1, extra=1) == "0 1 0", "one byte more than declared passed")
    check(fed(body[:5], 5, hash_of=want) == "1 0 1", "stopping early says anything but wait")
    # A declared-no-body request whose X-Orb-Body is not the empty hash is a signature from a
    # request that had a body (§4).
    v = gate("POST", "/api/v1/config", body=b"", clen=0, **kw)
    check(v.status == 0, "a bodyless POST was refused: %r" % v)
    check(not v.armed, "a bodyless request armed the guard")
    clean_list()
    h = o.sign(MGR_SEC, "POST", "/api/v1/config", body, EPOCH, NONCE, BOOT, MGR_ID)
    _, s1 = P.v("chk", "POST", "/api/v1/config", MDNS, "", h["X-Orb-Body"], h["X-Orb-Sig"], hx(BOOT),
                hx(MGR_ID), hx(str(EPOCH)), hx(NONCE), hx(STA), "", hx(MDNS), 80, 0, 0,
                EPOCH)[:2]
    check(s1.split(";")[1] == "bad_signature",
          "no body with another body's hash: %s" % s1)


def bodj(d):
    """A body with no spaces in it, hexed for the pipe."""
    return hx(json.dumps(d, separators=(",", ":")).encode())


def pair(name="Phone-One", kind="phone", kc=None, commit=None, device=None):
    """Steps 1 and 2 of §3 against the core: returns (pair id, skC, pkC, begin, reveal).
    `device` is v1.9.8's optional field, sent only when given."""
    skc, pkc = kc if kc else o.keypair()
    body = {"name": name, "kind": kind, "commit": commit if commit else o.commit(pkc)}
    if device is not None:
        body["device"] = device
    _, s1 = P.v("begin", 1, bodj(body))[:2]
    begin = json.loads(s1)
    _, s1 = P.v("reveal", 1, bodj({"pair": begin["pair"], "pub": hx(pkc)}))[:2]
    return begin["pair"], skc, pkc, begin, json.loads(s1)


def t_pair():
    """§3: the whole handshake, with the code checked against what the other side computes."""
    clean_list()
    pid, skc, pkc, begin, rev = pair()
    check(rev == {"state": "confirm"}, "reveal did not answer confirm: %r" % rev)
    check(begin["expires"] == 120, "begin's expires is not §3's 120: %r" % begin)
    pko = bytes.fromhex(begin["orb_pub"])
    want = o.code(pkc, pko)
    glass = P.v("glass", T0 + 5000)[1].split(";")
    check(glass[0] == want, "the glass shows %r, the phone computes %r" % (glass[0], want))
    check(glass[1] == "Phone-One" and glass[2] == "2", "the glass does not name the caller: %r" % glass)
    _, s1 = P.v("wait", 1, bodj({"pair": pid}))[:2]
    check(s1 == '{"state":"confirm"}', "wait before the press is not confirm: %s" % s1)
    P.v("ans", "yes", T0 + 9000)
    w = json.loads(P.v("wait", 1, bodj({"pair": pid}))[1])
    check(w.get("state") == "paired" and len(w.get("id", "")) == 16, "wait after the press: %r" % w)
    # Both sides derive the same secret from the exchange, and it is that caller's key already.
    secret = o.pair_secret(o.x25519(skc, pko), pkc, pko)
    check(int(P.v("count")[1]) == 2, "the list should hold the manager and the phone")
    rows = [P.v("dump", i)[1] for i in range(8)]
    row = [r for r in rows if r and r.split(";")[2] == "phone"]
    check(len(row) == 1 and row[0].split(";")[0] == w["id"] and
          bytes.fromhex(row[0].split(";")[1]) == secret,
          "the stored caller is not the paired one: %r" % (row,))
    # K2b §1: what the pairing stores for a person is every scope, `apps` included.
    check(int(row[0].split(";")[4]) == ALL_SCOPES,
          "a paired phone's scopes are %s, §1 says all five" % row[0].split(";")[4])
    v = gate("GET", "/api/v1/status", cid=w["id"], secret=secret)
    check(v.status == 0, "a freshly paired caller cannot sign: %r" % v)
    # A capture of the exchange yields nothing that signs (§3 step 5): the secret never crossed.
    wire = json.dumps([begin, rev, w])
    check(hx(secret) not in wire and hx(skc) not in wire and len(secret) == 32,
          "the secret or a private key crossed the wire")
    # The kept answer window closes 30 s after it was granted.
    clock(T0 + 9000 + 31 * 1000)
    st, s1 = P.v("wait", 1, bodj({"pair": pid}))[:2]
    check(st == "410" and json.loads(s1)["code"] == "no_pairing",
          "a kept answer past 30 s is not 410 no_pairing: %s %s" % (st, s1))


def t_pair_device():
    """v1.9.8 (owner, 2026-11-28): a Lenovo PC showed as "phone" because the page always paired
    as one. The page now says what it runs on in begin's optional "device"; the orb keeps it in
    the record (a spare blob byte older firmware writes zero and never reads), the paired list
    says it as "device", and a pairing made before v1.9.8 — every one said "phone" — says
    "device", the word for not knowing, rather than guess."""
    def paired_as(device, name="Lenovo"):
        clean_list()
        pid = pair(name, device=device)[0]
        P.v("ans", "yes", T0 + 9000)
        w = json.loads(P.v("wait", 1, bodj({"pair": pid}))[1])
        rows = json.loads(P.v("paired", 1)[1])["callers"]
        return w, [c for c in rows if c["id"] == w.get("id")]
    for device, want in [("computer", "computer"), ("phone", "phone"), ("device", "device"),
                         (None, "device")]:
        w, row = paired_as(device)
        check(w.get("state") == "paired" and len(row) == 1 and row[0]["kind"] == "phone"
              and row[0].get("device") == want,
              "paired with device %r: the list says %r, want kind phone, device %r" % (device, row, want))
    # the glass's own list and card say the same word
    clean_list()
    pair("Lenovo", device="computer")
    g = P.v("glass", T0 + 5000)[1].split(";")
    check(P.v("cword", 2, 2)[1] == "computer" and P.v("cword", 2, 0)[1] == "device" and
          P.v("cword", 1, 0)[1] == "manager" and P.v("cword", 4, 1)[1] == "key",
          "orb_auth_caller_word: %r" % [P.v("cword", k, d)[1] for k, d in ((2, 2), (2, 0), (1, 0), (4, 1))])
    check(g[1] == "Lenovo", "the glass card for a computer: %r" % g)
    # what begin refuses: a device for a caller that is not the page, and words it does not know
    for kind, device in [("manager", "computer"), ("sdk", "phone"), ("phone", "laptop"),
                         ("phone", 3), ("phone", "Computer")]:
        clean_list()
        st, s1 = P.v("begin", 1, bodj({"name": "X", "kind": kind, "commit": o.commit(o.keypair()[1]),
                                       "device": device}))[:2]
        check(st == "400" and json.loads(s1)["code"] == "bad_request",
              "begin took kind %r device %r: %s %s" % (kind, device, st, s1))
    # the record keeps it across a reboot; an old record (spare byte zero) and a byte this
    # firmware does not know both read as unknown, and neither refuses the list
    w, _ = paired_as("computer")
    hexed = P.v("blob", "w")[2]
    P.v("wipe"); P.v("init")
    check(P.v("blob", "r", hexed)[1].startswith("1"), "the blob with a computer did not read back")
    row = [c for c in json.loads(P.v("paired", 0)[1])["callers"] if c["id"] == w["id"]]
    check(len(row) == 1 and row[0].get("device") == "computer", "a computer after a reload: %r" % row)
    blob = bytearray.fromhex(hexed)
    slot = [i for i in range(8) if blob[2 + i * 92 + 43] == 1 and blob[2 + i * 92 + 40] == 2][0]
    check(blob[2 + slot * 92 + 85] == 2, "the computer is not in the record's byte 85")
    for byte, want in [(0, "device"), (7, "device"), (1, "phone")]:
        b2 = bytearray(blob)
        b2[2 + slot * 92 + 85] = byte
        b2[-32:] = hashlib.sha256(bytes(b2[:-32])).digest()
        P.v("wipe"); P.v("init")
        ok = P.v("blob", "r", b2.hex())[1].startswith("1")
        row = [c for c in json.loads(P.v("paired", 0)[1])["callers"] if c["id"] == w["id"]]
        check(ok and len(row) == 1 and row[0].get("device") == want,
              "a record with device byte %d reads as %r, want %r" % (byte, row, want))
    # the byte is a person's only: a key's or a manager's record writes it zero
    clean_list()
    P.v("setc", 2, KEY_ID, "Kettle", "key", 1, 31, hx(bytes([3] * 32)), EPOCH, 0)
    P.v("cdev", 0, 2); P.v("cdev", 2, 2)
    blob = bytes.fromhex(P.v("blob", "w")[2])
    check(blob[2 + 0 * 92 + 85] == 0 and blob[2 + 2 * 92 + 85] == 0,
          "a manager's or a key's record wrote a device byte")


def t_pair_refusals():
    """The wrong end of §3, one door at a time."""
    clean_list()
    st, s1 = P.v("begin", 0, bodj({"name": "A", "kind": "phone", "commit": "00" * 32}))[:2]
    check(st == "415" and json.loads(s1)["code"] == "json_only", "no Content-Type: %s %s" % (st, s1))
    st, s1 = P.v("begin", 1, hx(b"x" * 600))[:2]
    check(st == "413" and json.loads(s1)["code"] == "too_large", "a 600-byte begin: %s %s" % (st, s1))
    for body in [b'{"name":"A","kind":"phone"}',
                 b'{"name":"A","kind":"phone","commit":"' + b"0" * 64 + b'","x":1}',
                 b'{"name":"A","kind":"phone","commit":"0"}</dev/null',
                 b'{"name":"A","kind":"phone","commit":"zz' + b"0" * 62 + b'"}',
                 b'{"name":"A","name":"B","kind":"phone","commit":"' + b"0" * 64 + b'"}',
                 b'[1,2]', b'{"name":"A","kind":"phone","commit":{"h":"' + b"0" * 64 + b'"}}',
                 b'{"name":"A",']:
        st, s1 = P.v("begin", 1, hx(body))[:2]
        check(st == "400" and json.loads(s1)["code"] == "bad_request",
              "a bad begin was not 400 bad_request: %r -> %s %s" % (body, st, s1))
    for name in ["", "x" * 33, 'say"hi"', "line\nbreak", bytes([0x7f]).decode("latin-1")]:
        clean_list()
        st = P.v("begin", 1, bodj({"name": name, "kind": "phone", "commit": "00" * 32}))[0]
        check(st == "400", "the name %r was accepted" % (name,))
    clean_list()
    for kind in ["key", "nonsense", ""]:
        st = P.v("begin", 1, bodj({"name": "ok", "kind": kind, "commit": "00" * 32}))[0]
        check(st == "400", "kind %r was accepted for pairing" % kind)
    clean_list()
    P.v("begin", 1, bodj({"name": "Busy", "kind": "phone", "commit": o.commit(bytes(32))}))
    st, s1 = P.v("begin", 1, bodj({"name": "Twice", "kind": "phone",
                                  "commit": o.commit(bytes(32))}))[:2]
    check(st == "409" and json.loads(s1)["code"] == "pairing_busy",
          "a second begin while one waits: %s %s" % (st, s1))
    clean_list()
    skc, pkc = o.keypair()
    pid = json.loads(P.v("begin", 1, bodj({"name": "Swap", "kind": "phone",
                                           "commit": o.commit(pkc)}))[1])["pair"]
    st, s1 = P.v("reveal", 1, bodj({"pair": pid, "pub": hx(bytes(32))}))[:2]
    check(st == "400" and json.loads(s1)["code"] == "bad_commit", "a wrong commitment: %s %s" % (st, s1))
    st, s1 = P.v("reveal", 1, bodj({"pair": pid, "pub": hx(pkc)}))[:2]
    check(st == "410" and json.loads(s1)["code"] == "no_pairing",
          "a reveal after the bad_commit that dropped it: %s %s" % (st, s1))
    st = P.v("begin", 1, bodj({"name": "Again", "kind": "phone",
                               "commit": o.commit(bytes(32))}))[0]
    check(st == "200", "a begin after a bad_commit is refused (%s)" % st)
    # A begin nobody revealed is dropped after 30 s, so the next one is not "busy".
    clean_list()
    P.v("begin", 1, bodj({"name": "Stale", "kind": "phone", "commit": o.commit(bytes(32))}))
    clock(T0 + 31 * 1000)
    st = P.v("begin", 1, bodj({"name": "Next", "kind": "phone", "commit": o.commit(bytes(32))}))[0]
    check(st == "200", "a begin 31 s old still holds the door")
    # A cancel on the glass, and an expiry, both answer the poll 410.
    clean_list()
    pid, skc, pkc, begin, rev = pair()
    P.v("ans", "no", T0 + 6000)
    st, s1 = P.v("wait", 1, bodj({"pair": pid}))[:2]
    check(st == "410" and json.loads(s1)["code"] == "no_pairing",
          "a cancelled pairing is not 410 no_pairing: %s %s" % (st, s1))
    clean_list()
    pid, skc, pkc, begin, rev = pair()
    clock(T0 + 121 * 1000)
    st = P.v("wait", 1, bodj({"pair": pid}))[0]
    check(st == "410", "a reveal 121 s old is still answerable (%s)" % st)
    # An unknown pair id, and a wait for someone else's pairing.
    clean_list()
    st = P.v("wait", 1, bodj({"pair": "00" * 8}))[0]
    check(st == "410", "wait for a pairing that never began: %s" % st)
    # Eight callers refuse at either door, and the press that races them ends 410 full.
    clean_list()
    for i in range(1, 8):
        P.v("setc", i, "%02x" % i * 8, "Fill-%d" % i, "phone", 0, 31, hx(bytes([i] * 32)), EPOCH, 0)
    check(int(P.v("count")[1]) == 8, "the filler list does not hold 8")
    st, s1 = P.v("begin", 1, bodj({"name": "Ninth", "kind": "phone",
                                  "commit": o.commit(bytes(32))}))[:2]
    check(st == "409" and json.loads(s1)["code"] == "full", "a ninth begin: %s %s" % (st, s1))
    st, s1 = P.v("keys", 0, 1, hx(NONCE), bodj({"name": "Ninth", "type": "signed",
                                               "scopes": ["read"]}))[:2]
    check(st == "409" and json.loads(s1)["code"] == "full", "a ninth key: %s %s" % (st, s1))
    check(P.v("cable", hx("Ninth"), T0)[1] == "full", "a ninth cable pairing")
    clean_list()
    pid, skc, pkc, begin, rev = pair()
    for i in range(1, 8):
        P.v("setc", i, "%02x" % (i + 9) * 8, "Late-%d" % i, "phone", 0, 31,
            hx(bytes([i] * 32)), EPOCH, 0)
    P.v("ans", "yes", T0 + 7000)
    st, s1 = P.v("wait", 1, bodj({"pair": pid}))[:2]
    check(st == "410" and json.loads(s1)["code"] == "full",
          "a press with eight stored is not 410 full: %s %s" % (st, s1))
    clean_list()
    P.v("ans", "yes", T0)
    check(int(P.v("count")[1]) == 1, "a press with nothing on the glass made a caller")


# ------------------------------------------------------------------ §9's list
def t_paired():
    """§9: what the list says, who may call, and what a removal does to the caller."""
    clean_list()
    P.v("setc", 1, ROWS["phone"][0], "Kitchen·Cell", "phone", 0, 31, hx(ROWS["phone"][1]),
        EPOCH - 500, EPOCH - 100)
    P.v("setc", 2, ROWS["key"][0], "Read-only", "key", 1, 1, hx(ROWS["key"][1]), EPOCH, 0)
    P.v("setc", 3, ROWS["bearer"][0], "Remote", "key", 2, 16, hx(ROWS["bearer"][1]), EPOCH, 7)
    P.v("save")
    st, s1 = P.v("paired", 0)[:2]
    j = json.loads(s1)
    check(st == "200", "the paired list was not 200: %s" % st)
    check(j["max"] == 8 and j["you"] == MGR_ID, "the list's head: %r" % j)
    check([c["id"] for c in j["callers"]] == [MGR_ID, ROWS["phone"][0], ROWS["key"][0],
                                              ROWS["bearer"][0]],
          "the list is not in slot order: %r" % j["callers"])
    c0, c1, c2, c3 = j["callers"]
    check(c0["name"] == "Test-Cell" and c0["kind"] == "manager" and c0["created"] == EPOCH
          and c0["last_use"] == 0, "a person row: %r" % c0)
    check("type" not in c0 and "scopes" not in c0, "a person row carries key fields: %r" % c0)
    check(c1["kind"] == "phone" and c1["last_use"] == EPOCH - 100, "a phone's row: %r" % c1)
    check(c2["type"] == "signed" and c2["scopes"] == ["read"], "a signed key's row: %r" % c2)
    check(c3["type"] == "bearer" and c3["scopes"] == ["control"], "a bearer key's row: %r" % c3)
    # The list names the caller who asked, and 413 when it would not fit (§9's answer shape).
    check(json.loads(P.v("paired", 2)[1])["you"] == ROWS["key"][0], "the list's you is wrong")
    check(json.loads(P.v("paired", 9)[1])["you"] == "", "an out-of-range you filled an id")

    # POST /api/v1/paired/remove: the row goes, RAM and NVS at once.
    st, s1 = P.v("prm", 1, hx(json.dumps({"id": ROWS["key"][0]}).encode()))[:2]
    check(st == "200" and json.loads(s1) == {"removed": ROWS["key"][0]},
          "removing a caller: %s %s" % (st, s1))
    check(int(P.v("count")[1]) == 3, "the count did not follow the removal")
    check(P.v("dirty")[1] == "1", "the removal did not mark the list dirty")
    v = gate("GET", "/api/v1/config", cid=ROWS["key"][0], secret=ROWS["key"][1])
    check(v.status == 401 and v.code == "unpaired",
          "the removed caller's next request: %r (§9 says 401 unpaired)" % v)
    # A caller may remove itself (§9's sentence about the Settings page).
    st, s1 = P.v("prm", 1, hx(json.dumps({"id": ROWS["phone"][0]}).encode()))[:2]
    check(st == "200", "a caller cannot remove itself: %s %s" % (st, s1))
    # Unknown, malformed, non-hex, too big and non-JSON each answer their own way.
    st, s1 = P.v("prm", 1, hx(json.dumps({"id": "0011223344556677"}).encode()))[:2]
    check(st == "404" and json.loads(s1)["code"] == "no_such_caller",
          "removing a caller that is not there: %s %s" % (st, s1))
    for body in [b'{"id":"zz11223344556677"}', b'{"id":"001122334455667"}',
                 b'{"id":"00112233445566778"}', b'{}', b'{"name":"x"}', b'[1]', b'{"id":3}']:
        st, s1 = P.v("prm", 1, hx(body))[:2]
        check(st == "400" and json.loads(s1)["code"] == "bad_request",
              "a bad remove body %r: %s %s" % (body, st, s1))
    st, s1 = P.v("prm", 0, hx(b'{"id":"' + ROWS["bearer"][0].encode() + b'"}'))[:2]
    check(st == "415" and json.loads(s1)["code"] == "json_only", "a remove with no Content-Type")
    st, s1 = P.v("prm", 1, hx(b'{"id":"0011223344556677","pad":"' + b"p" * 600 + b'"}'))[:2]
    check(st == "413" and json.loads(s1)["code"] == "too_large", "a 600-byte remove body")
    # The two-press page removes by slot, and refuses a slot nobody holds.
    clean_list()
    check(P.v("rmidx", 3)[1] == "0", "remove_index answered yes for an empty slot")
    check(P.v("rmidx", -1)[1] == "0" and P.v("rmidx", 8)[1] == "0", "remove_index has no bounds")
    check(P.v("rmidx", 0)[1] == "1", "remove_index refused the manager")
    check(int(P.v("count")[1]) == 0 and P.v("dirty")[1] == "1",
          "remove_index did not empty the list or mark it dirty")


# ---------------------------------------------------------------- §7's control
def t_control():
    """§7: the two bodies, the range they allow, and the one bucket in front of them."""
    ok = [('{"turn":1}', "1 0 0"), ('{"turn":-1}', "-1 0 0"), ('{"turn":10}', "10 0 0"),
          ('{"turn":-10}', "-10 0 0"), ('{"press":true}', "0 1 0"), ('{"hold":true}', "0 0 1")]
    for body, want in ok:
        check(P.v("knobp", 1, hx(body))[1] == want, "knob %r answered %r, wanted %r"
              % (body, P.v("knobp", 1, hx(body))[1], want))
    bad = ['{"turn":0}', '{"turn":11}', '{"turn":-11}', '{"turn":1.5}', '{"turn":-0.5}',
           '{"turn":1e999}', '{"turn":1e99}', '{"turn":"1"}', '{"turn":null}', '{"turn":true}',
           '{"turn":[]}', '{"turn":{}}', '{"press":false}', '{"press":"true"}', '{"hold":1}',
           '{}', '{"x":1}', '{"turn":1,"press":true}', '{"turn":1,"x":2}', '{"press":true,"hold":true}',
           '{"turn":1,"turn":2}', '[1]', 'not json', '{"turn":1', '', ' ']
    for body in bad:
        st = P.v("knobp", 1, hx(body.encode()))[1]
        check(st == "bad_request", "knob %r answered %r, wanted bad_request" % (body, st))
    check(P.v("knobp", 0, hx(b'{"turn":1}'))[1] == "json_only", "knob with no Content-Type")
    check(P.v("knobp", 1, hx(b'{"turn":1,"pad":"' + b"p" * 600 + b'"}'))[1] == "too_large",
          "a 600-byte knob body")

    good = [('{"slug":"pomodoro"}', "pomodoro"), ('{"slug":"x"}', "x"),
            ('{"slug":"a_9"}', "a_9"), ('{"slug":"%s"}' % ("z" * 31), "z" * 31)]
    for body, want in good:
        check(P.v("showp", 1, hx(body.encode()))[1] == want,
              "show %r answered %r, wanted %r" % (body, P.v("showp", 1, hx(body.encode()))[1], want))
    for body in ['{}', '{"slug":""}', '{"slug":"Pomodoro"}', '{"slug":"po-mo"}',
                 '{"slug":"%s"}' % ("z" * 32,), '{"slug":3}', '{"slug":null}', '{"slug":[]}',
                 '{"slug":"pomodoro","type":"headline"}', '{"text":"hello"}',
                 '{"slug":"pomodoro","slug":"x"}', '{"SLUG":"pomodoro"}', '{"slug":pomodoro}']:
        st = P.v("showp", 1, hx(body.encode()))[1]
        check(st == "bad_request", "show %r answered %r, wanted bad_request" % (body, st))
    check(P.v("showp", 0, hx(b'{"slug":"pomodoro"}'))[1] == "json_only", "show without JSON")
    check(P.v("showp", 1, hx(b'{"slug":"pomodoro","pad":"' + b"p" * 600 + b'"}'))[1] == "too_large",
          "a 600-byte show body")

    # The bucket: five at once, then one back every 250 ms, and never a burst after a wait.
    def burst(n, ms):
        P.v("kinit")
        out = [P.v("take", ms + i)[1] for i in range(n)]
        return out
    got = burst(7, T0)
    check(all(g.startswith("1") for g in got[:5]), "the first five were refused: %r" % got)
    check(got[5].startswith("0") and got[6].startswith("0"), "the 6th and 7th were let through: %r" % got)
    check(got[5].split()[1] == "0", "a denied event still spent a token: %r" % got[5])
    P.v("kinit")
    g = P.v("take", T0)[1]
    check(g == "1 4", "the first take is not 4 left: %r" % g)
    for _ in range(4):    # the refill edges are only visible from an empty bucket
        g = P.v("take", T0)[1]
        check(g.startswith("1"), "the drain was refused early: %r" % g)
    g = P.v("take", T0)[1]
    check(g == "0 0", "the drained bucket still gave: %r" % g)
    for ms, want in [(T0 + 249, "0 0"), (T0 + 250, "1 0"), (T0 + 499, "0 0"), (T0 + 500, "1 0")]:
        g = P.v("take", ms)[1]
        check(g == want, "take at the refill edge %r: %r" % (ms, g))
    P.v("kinit")
    g = P.v("take", T0 + 10000)[1]
    check(g == "1 4", "a long wait did not refill the bucket: %r" % g)
    # A clock that jumps backwards (an SNTP answer lands) costs the one request it lets
    # through and mints nothing: the next token waits a full interval from the jumped-to now.
    clock_ms = T0 + 4
    g = P.v("take", clock_ms)[1]
    check(g == "1 3", "the backwards jump did not cost exactly one token: %r" % g)
    g = P.v("take", clock_ms + 2)[1]
    check(g == "1 2", "a backwards clock spent more than one token: %r" % g)
    g = P.v("take", clock_ms + 3)[1]
    check(g == "1 1", "the spend-down went wrong: %r" % g)
    g = P.v("take", clock_ms + 4)[1]
    check(g == "1 0", "the spend-down went wrong twice: %r" % g)
    g = P.v("take", clock_ms + 249)[1]
    check(g.startswith("0"), "a backwards clock minted a burst: %r" % g)
    g = P.v("take", clock_ms + 251)[1]
    check(g == "1 0", "the refill after a jump never came: %r" % g)


def t_slow_down():
    """§7's bucket seen through the gate: the 6th request in a second is 429 slow_down."""
    clean_list()
    P.v("kinit")
    codes, codes2 = [], []
    for i in range(7):
        v = gate("POST", "/api/v1/control/knob", body=b'{"press":true}', cid=MGR_ID,
                 secret=MGR_SEC, nonce="%032x" % (i + 1))
        codes.append(v.status)
        if v.status == 429:
            codes2.append(v)
    check(codes[:5] == [0] * 5 and codes[5] == 429 and codes[6] == 429,
          "the burst answered %r" % (codes,))
    v = codes2[0]
    check(v.code == "slow_down" and v.json["error"] == "too many knob events; slow down",
          "slow_down's answer: %r" % v.json)
    # A refused event spends nothing else: no nonce, and no last_use either.
    v = gate("POST", "/api/v1/control/knob", body=b'{"press":true}', cid=MGR_ID,
             secret=MGR_SEC, nonce="f" * 32)
    check(v.status == 429, "a token-less event got a nonce slot: %r" % v)
    clock(T0 + 300)
    v = gate("POST", "/api/v1/control/knob", body=b'{"press":true}', cid=MGR_ID,
             secret=MGR_SEC, nonce="f" * 32)
    check(v.status == 0, "the bucket did not refill after 300 ms: %r" % v)
    clock()


# ------------------------------------------------------- §3's cable, and §2's blob
def t_cable():
    """The serial PAIR verb: the cable is the proof, so a name in and a key out."""
    clean_list()
    P.v("push", hx(bytes.fromhex("c8d9eaf5b6a7c8d9") + bytes(range(0x40, 0x68))))
    st = P.v("cable", hx("Studio"), T0)[1].split(" ")
    check(len(st) == 2 and len(st[0]) == 16 and len(st[1]) == 64, "the cable's answer: %r" % st)
    check(int(P.v("count")[1]) == 2, "the cable did not store a caller")
    row = P.v("dump", 1)[1].split(";")
    check(row[0] == st[0] and row[1] == st[1] and row[2] == "manager" and row[3] == "0"
          and row[4] == "31" and row[8] == "Studio", "what the cable stored: %r" % row)
    # The caller the cable made may sign at once, and reach everything a manager reaches.
    v = gate("POST", "/api/v1/paired/remove", body=json.dumps({"id": st[0]},
             separators=(",", ":")).encode(), cid=st[0], secret=bytes.fromhex(st[1]))
    check(v.status == 0, "the cable's own caller cannot sign a removal: %r" % v)
    st2 = P.v("prm", 1, hx(json.dumps({"id": st[0]}, separators=(",", ":")).encode()))[0]
    check(st2 == "200", "the cable's own caller cannot remove itself: %s" % st2)
    check(P.v("cable", hx(""), T0)[1] == "bad-name", "the cable took an empty name")
    check(P.v("cable", hx("x" * 33), T0)[1] == "bad-name", "the cable took a 33-byte name")
    check(P.v("cable", hx('say"hi"'), T0)[1] == "bad-name", "the cable took a name to escape")
    # Eight callers and the cable is refused too, at the same word as every other door.
    for i in range(1, 8):
        P.v("setc", i, "%02x" % (i * 17) * 8, "Full-%d" % i, "phone", 0, 31,
            hx(bytes([i] * 32)), EPOCH, 0)
    check(P.v("cable", hx("Ninth"), T0)[1] == "full", "the cable paired a ninth caller")


def t_blob():
    """§2: one versioned blob whose hash is the whole story, and the save rule."""
    clean_list()
    P.v("setc", 1, ROWS["phone"][0], "Pomodór", "phone", 0, 31, hx(ROWS["phone"][1]),
        EPOCH - 1000, EPOCH - 50)
    P.v("setc", 2, ROWS["bearer"][0], "Remote", "key", 2, 16, hx(ROWS["bearer"][1]), EPOCH, 0)
    hexed = P.v("blob", "w")[2]
    blob = bytes.fromhex(hexed)
    check(len(blob) == 770, "the blob is %d bytes, BF §12's v2 says 770" % len(blob))
    check(blob[0] == 2 and blob[1] == 3, "the blob's version and count: %r" % blob[:2])
    # A reload into a spent orb brings every field back, and the state says it is stored.
    P.v("wipe")
    P.v("init")
    check(P.v("blob", "r", hexed)[1].startswith("1 3"), "the blob did not read back")
    check(int(P.v("count")[1]) == 3, "the reloaded list is not three callers deep")
    for i in (0, 1, 2):
        check(P.v("dump", i)[1] != "", "the reloaded slot %d is empty" % i)
    row = P.v("dump", 1)[1].split(";")
    check(row[0] == ROWS["phone"][0] and row[1] == hx(ROWS["phone"][1]) and row[2] == "phone"
          and row[4] == "31" and int(row[5]) == EPOCH - 1000 and int(row[6]) == EPOCH - 50
          and row[8] == "Pomodór", "what came back in slot 1: %r" % row)
    v = gate("GET", "/api/v1/status", cid=ROWS["phone"][0], secret=ROWS["phone"][1])
    check(v.status == 0, "a reloaded caller cannot sign: %r" % v)
    check(P.v("dirty")[1] == "0", "a reload left the list dirty")
    # Every byte is inside the check: one flip anywhere loads nothing at all.
    for off in (0, 1, 2, 45, 100, 2 + 92 + 88, 300, 600, 737, 769):
        bad = bytearray(blob)
        bad[off] ^= 0x01
        P.v("setc", 5, "5a5a5a5a5a5a5a5a", "Canary", "phone", 0, 31, hx(bytes([9] * 32)), EPOCH, 0)
        check(P.v("blob", "r", bad.hex())[1].startswith("0"), "a flip at %d was accepted" % off)
        check(int(P.v("count")[1]) == 0, "a rejected blob left %d callers behind" % int(P.v("count")[1]))
    for n in (0, 1, 737, 738, 769, 771, 1540):
        check(P.v("blob", "r", hexed[:2 * n] if n < 770 else hexed + "00" * (n - 770))[1]
              .startswith("0"), "a blob %d bytes long was accepted" % n)
    # §11's trailing garbage: the writer's exact length is the only accepted one, so a
    # valid blob with bytes after it — even a whole second blob — loads nothing at all.
    check(P.v("blob", "r", hexed + hx(b"\xde\xad"))[1].startswith("0"),
          "two trailing bytes after a valid blob were accepted")
    P.v("setc", 5, "5a5a5a5a5a5a5a5a", "Canary", "phone", 0, 31, hx(bytes([9] * 32)), EPOCH, 0)
    check(P.v("blob", "r", hexed + hexed)[1].startswith("0"), "a doubled blob was accepted")
    check(int(P.v("count")[1]) == 0, "the doubled blob left %d callers behind" % int(P.v("count")[1]))
    # A blob whose records do not match its count, and one that is an erased page.
    forged = bytearray(blob)
    forged[1] = 2
    h = hashlib.sha256(bytes(forged[:738])).hexdigest()
    check(P.v("blob", "r", forged[:738].hex() + h)[1].startswith("0"), "a wrong count was accepted")
    for n in (738, 770):
        check(P.v("blob", "r", "ff" * n)[1].startswith("0"), "an erased page of %d was accepted" % n)
        check(P.v("blob", "r", "00" * n)[1].startswith("0"), "an all-zero page of %d was accepted" % n)
    # A record that could not have been written: a signed key whose scopes byte reaches
    # past the five, or says none. The hash is made to fit, so only the record can refuse it.
    clean_list()
    P.v("setc", 1, ROWS["key"][0], "Half", "key", 1, 31, hx(ROWS["key"][1]), EPOCH, 0)
    kblob = bytes.fromhex(P.v("blob", "w")[2])
    for scopes in (0x21, 0x80, 0x00):
        forged = bytearray(kblob)
        forged[2 + 92 + 40 + 2] = scopes                      # slot 1's flags: kind, type, scopes
        h = hashlib.sha256(bytes(forged[:738])).hexdigest()
        check(P.v("blob", "r", forged[:738].hex() + h)[1].startswith("0"),
              "a stored key with scopes 0x%02x was accepted" % scopes)
        check(int(P.v("count")[1]) == 0,
              "a stored key with scopes 0x%02x left %d callers behind" % (scopes, int(P.v("count")[1])))

    # §2's save rule: a change is dirty at once; a last_use rides along once an hour.
    clean_list()
    P.v("save")
    check(P.v("dirty", EPOCH)[1] == "0", "a stored list with nothing changed is dirty")
    v = gate("GET", "/api/v1/paired", cid=MGR_ID, secret=MGR_SEC)
    check(v.status == 0, "the warm-up request was refused: %r" % v)
    check(P.v("dirty", EPOCH)[1] == "1", "a caller's first use did not ask to be stored")
    P.v("save")
    v = gate("GET", "/api/v1/paired", cid=MGR_ID, secret=MGR_SEC, t=EPOCH + 600,
             now=EPOCH + 600)
    check(v.status == 0, "the second request was refused: %r" % v)
    check(P.v("dirty", EPOCH + 600)[1] == "0",
          "a last_use bump asked for a write inside the hour")
    check(P.v("dirty", EPOCH + 3600)[1] == "1",
          "an hour of last_use drift did not ask for a flush")
    P.v("save")
    P.v("setc", 4, "4444444455555555", "New", "phone", 0, 31, hx(bytes([8] * 32)), EPOCH, EPOCH)
    check(P.v("dirty", EPOCH + 3600)[1] == "1", "a new caller did not mark the list dirty")
    P.v("save")
    check(P.v("dirty", EPOCH + 3600)[1] == "0", "orb_auth_saved left it dirty")


def v1_of(blob2):
    """The v1.9.0 shape of a v2 blob: version 1, records of 88 B (no epoch), its own hash."""
    body = bytes([1, blob2[1]]) + b"".join(blob2[2 + i * 92:2 + i * 92 + 88] for i in range(8))
    return body + hashlib.sha256(body).digest()


def t_owner_epoch():
    """BF §12 (docs/specs/bf-v191-bench-fixes-firmware.md §12): an owner change signs out every
    caller paired before it, the moment the gate's epoch moves, and the purge drops them."""
    PH, PHS = ROWS["phone"]
    KY, KYS = ROWS["key"]
    BR, BRS = ROWS["bearer"]
    BEARER = "Bearer orbk_%s_%s" % (BR, BRS.hex())
    knob = json.dumps({"turn": 1}, separators=(",", ":")).encode()

    def setup():
        clean_list()
        P.v("setc", 1, PH, "Phone", "phone", 0, 31, hx(PHS), EPOCH, 0)
        P.v("setc", 2, KY, "Kettle", "key", 1, 31, hx(KYS), EPOCH, 0)
        P.v("setc", 3, BR, "Remote", "key", 2, 16, hx(BRS), EPOCH, 0)
        P.v("kinit")
        P.v("save")

    setup()
    # H12.12 first: nothing has changed owner, so everyone works at epoch 0.
    check(gate("GET", "/api/v1/paired", cid=PH, secret=PHS).status == 0, "H12.12 a phone at epoch 0 is refused at epoch 0")
    check(gate("POST", "/api/v1/control/knob", body=knob, auth=BEARER).status == 0, "H12.12 a bearer key at epoch 0 is refused")
    # The owner changes: the gate's epoch moves (before the link commits, under the gate's lock).
    P.v("epoch", 1)
    who = [("phone", PH, PHS), ("manager", MGR_ID, MGR_SEC), ("signed key", KY, KYS)]
    doors = [("GET", "/api/v1/paired", b""), ("POST", "/api/v1/name", json.dumps({"name": "Mine"}).encode()),
             ("POST", "/api/v1/config", b'{"tz":"UTC"}'), ("POST", "/api/v1/control/knob", knob),
             ("GET", "/api/v1/status", b"")]
    for name, cid, sec in who:
        for m, path, body in doors:
            v = gate(m, path, body=body, cid=cid, secret=sec)
            if path == "/api/v1/status":
                check(v.status == 0, "H12.1 the open status door is not the epoch's: %s %r" % (name, v))
                continue
            check(v.status == 401 and v.code == "paired_before_owner_change",
                  "H12.1/H12.2/H12.3 the old owner's %s at %s %s: %r" % (name, m, path, v))
    v = gate("POST", "/api/v1/control/knob", body=knob, auth=BEARER)
    check(v.status == 401 and v.code == "paired_before_owner_change", "H12.3 a bearer key minted before the change: %r" % v)
    v = gate("POST", "/api/v1/config", body=b"{}", auth=BEARER)
    check(v.status == 401 and v.code == "paired_before_owner_change",
          "H12.3 the bearer's refusal comes before its class (no hint of what it may do): %r" % v)
    # Only the record's own holder learns why: a forged signature or a stranger's bearer is as before.
    v = gate("GET", "/api/v1/paired", cid=PH, secret=bytes([0x55] * 32))
    check(v.status == 401 and v.code == "bad_signature", "H12.1 a forged signature for an old caller says why: %r" % v)
    v = gate("POST", "/api/v1/control/knob", body=knob, auth="Bearer orbk_%s_%s" % (BR, "00" * 32))
    check(v.status == 401 and v.code == "unpaired", "H12.3 a wrong bearer secret learns the epoch: %r" % v)
    # The refusal spends no nonce: the same request is good again if the epoch were the caller's.
    nonce = next_nonce()
    v = gate("GET", "/api/v1/paired", cid=PH, secret=PHS, nonce=nonce)
    check(v.code == "paired_before_owner_change", "H12.6 the race request: %r" % v)
    P.v("epoch", 0)
    check(gate("GET", "/api/v1/paired", cid=PH, secret=PHS, nonce=nonce).status == 0,
          "H12.6 a refused request spent its nonce")
    P.v("epoch", 1)
    check(orb_sentence_ok(), "BF §12 the refusal's sentence and status are §12.1's")
    # H12.7: the new owner pairs a phone before the purge has run: it is the current epoch's.
    P.v("push", hx(bytes.fromhex("c8d9eaf5b6a7c8d9") + bytes(range(0x40, 0x68))))
    st = P.v("cable", hx("New owner"), T0)[1].split(" ")
    check(len(st) == 2, "H12.7 the cable pair after the change: %r" % st)
    v = gate("GET", "/api/v1/paired", cid=st[0], secret=bytes.fromhex(st[1]))
    check(v.status == 0, "H12.7 a caller paired after the change is refused: %r" % v)
    # The purge: every old caller, any kind, and only those.
    check(P.v("purge")[1] == "4 1 1", "H12.1 the purge drops the four old callers, keeps the new one, and is dirty: %s"
          % P.v("dump", 4)[1])
    check([P.v("dump", i)[1] for i in range(4)] == ["", "", "", ""], "H12.1 an old caller's record outlived the purge")
    check(P.v("dump", 4)[1].split(";")[9] == "1", "H12.7 the new caller is not of epoch 1")
    v = gate("GET", "/api/v1/paired", cid=PH, secret=PHS)
    check(v.status == 401 and v.code == "unpaired", "H12.1 after the purge the old phone is a stranger: %r" % v)
    check(gate("GET", "/api/v1/paired", cid=st[0], secret=bytes.fromhex(st[1])).status == 0, "H12.7 the purge took the new phone")
    blob = bytes.fromhex(P.v("blob", "w")[2])
    check(all(bytes.fromhex(x) not in blob for x in (PH, MGR_ID, KY, BR)) and PHS not in blob and BRS not in blob,
          "H12.1 an old caller's id or secret is still in the stored list")
    P.v("save")
    check(P.v("purge")[1] == "0 1 0", "a purge with nothing stale changes nothing and is not dirty")
    # H12.8: a same-account re-claim keeps the epoch; the glue never moves it, so nothing goes.
    setup()
    check(P.v("purge")[1] == "0 4 0", "H12.8 the epoch unchanged, the purge keeps every caller")

    # Page sessions: an old owner's open page closes with the epoch, not only with the purge.
    setup()
    P.v("push", tk(1))
    check(popen(1, "gallery")[0] == 200, "the phone could not open a page")
    check(pg("GET", "/api/v1/apps/gallery/list", tk(1)).status == 0, "the page was not admitted")
    P.v("epoch", 2)
    v = pg("GET", "/api/v1/apps/gallery/list", tk(1))
    check(v.status == 403 and v.code == "page_closed", "H12.1 an old owner's page outlives the change: %r" % v)
    setup()
    P.v("push", tk(2))
    check(popen(1, "gallery")[0] == 200, "the phone could not open a second page")
    P.v("epoch", 2)
    P.v("purge")
    check(P.v("pbytes")[1] == "0", "H12.1 the purge left an old owner's page session's bytes behind")
    check(P.v("pcount", T0)[1] == "0", "H12.1 the purge left an old owner's page session")
    # A reset card asked for by an old caller goes with it (a new owner's glass is not theirs).
    setup()
    st, s1 = P.v("rreq", 1, 1, bodj(RESET_ASK))[:2]
    check(st == "200", "the phone could not ask for a reset: %s %s" % (st, s1))
    P.v("epoch", 3)
    P.v("purge")
    check(P.v("rglass", T0 + 2000)[1].startswith("0"), "H12.1 the old owner's reset card survived the purge: %r"
          % P.v("rglass", T0 + 2000)[1])

    # H12.4: a power cut after the commit and before the purge was written. The list on flash
    # still holds the old callers (at epoch 0); the boot reads the new epoch first, so the very
    # first request is refused, and the boot's own purge drops them.
    setup()
    stored = P.v("blob", "w")[2]
    boot_from_rng()
    P.v("epoch", 1)
    check(P.v("blob", "r", stored)[1].startswith("1 4"), "H12.4 the stored list did not load")
    clock()
    v = gate("GET", "/api/v1/paired", cid=MGR_ID, secret=MGR_SEC)
    check(v.status == 401 and v.code == "paired_before_owner_change", "H12.4 the first request after the cut: %r" % v)
    check(P.v("purge")[1] == "4 0 1", "H12.4 the boot's purge did not drop the old list")
    # H12.12: a v1.9.0 blob (no epochs) loads at epoch 0 and works until the first owner change.
    setup()
    P.v("cepoch", 1, 7)
    v2 = bytes.fromhex(P.v("blob", "w")[2])
    v1 = v1_of(v2)
    check(len(v1) == 738, "the v1 rig is not 738 bytes")
    boot_from_rng()
    check(P.v("blob", "r", v1.hex())[1].startswith("1 4"), "H12.12 a v1.9.0 list did not load")
    clock()
    check([P.v("dump", i)[1].split(";")[9] for i in range(4)] == ["0"] * 4, "H12.12 a v1 caller is not at epoch 0")
    check(gate("GET", "/api/v1/paired", cid=PH, secret=PHS).status == 0, "H12.12 a v1 caller cannot sign at epoch 0")
    P.v("epoch", 1)
    check(gate("GET", "/api/v1/paired", cid=PH, secret=PHS).code == "paired_before_owner_change",
          "H12.12 a v1 caller outlives the first owner change")
    bad = bytearray(v1)
    bad[0] = 3
    check(P.v("blob", "r", bad.hex())[1].startswith("0"), "a version-3 blob was accepted")
    bad = bytearray(v1)
    bad[100] ^= 1
    check(P.v("blob", "r", bad.hex())[1].startswith("0"), "a flipped v1 blob was accepted")
    # The epoch round-trips through the v2 blob, and is inside its hash.
    boot_from_rng()
    check(P.v("blob", "r", v2.hex())[1].startswith("1 4"), "the v2 list did not load")
    check(P.v("dump", 1)[1].split(";")[9] == "7", "the stored epoch did not come back: %r" % P.v("dump", 1)[1])
    bad = bytearray(v2)
    bad[2 + 92 + 91] ^= 1
    check(P.v("blob", "r", bad.hex())[1].startswith("0"), "a flipped epoch byte was accepted")


def orb_sentence_ok():
    return (P.v("sentence", "paired_before_owner_change")[1] == "this orb has a new owner since this was paired: pair again"
            and P.v("statusof", "paired_before_owner_change")[1] == "401")


def t_factory_reset():
    """§11's factory row: the list is empty in RAM, and dirty so the blob is rewritten."""
    clean_list()
    P.v("setc", 3, "3333333333333333", "Three", "phone", 0, 31, hx(bytes([3] * 32)), EPOCH, 0)
    pid, skc, pkc, begin, rev = pair("Cancel Me")
    check(P.v("glass", T0 + 1000)[1] != "-", "nothing was on the glass to begin with")
    P.v("clear")
    check(int(P.v("count")[1]) == 0, "a factory reset left callers behind")
    check(json.loads(P.v("paired", 0)[1])["callers"] == [],
          "the paired list after a factory reset still names callers")
    check(P.v("glass", T0 + 1000)[1] == "-", "a factory reset left a pairing on the glass")
    st = P.v("wait", 1, bodj({"pair": pid}))[0]
    check(st == "410", "the poll after a factory reset answered %s, not 410" % st)
    check(P.v("dirty")[1] == "1", "a factory reset did not mark the list for rewriting")
    check(P.v("blob", "w")[2].startswith("0200"), "the blob after a reset is not an empty list")
    # A spent boot id: the next request says stale_boot with the new one.
    v = gate("GET", "/api/v1/paired", cid=MGR_ID, secret=MGR_SEC)
    check(v.status == 401 and v.code == "unpaired", "a reset orb still knows a caller: %r" % v)


# ------------------------------------------------- K2b §3: the factory reset card
RESET_ASK = {"confirm": "ALL"}
PHONE_ID = "1111111122222222"
KEY_ID = "aaaa0000bbbb1111"


def add_phone(slot=1):
    """One more person on the list, so a poll can be someone else's."""
    P.v("setc", slot, PHONE_ID, "Kitchen", "phone", 0, 31, hx(bytes([2] * 32)), EPOCH, 0)


def add_key(slot=2):
    """A signed key with every scope — and no rights at a door that is not a scope."""
    P.v("setc", slot, KEY_ID, "Kettle", "key", 1, 31, hx(bytes([3] * 32)), EPOCH, 0)


def card(ms=T0 + 10):
    """What §3.2's on-glass function reports: (state, the requester's name, its kind)."""
    st, nm, kd = P.v("rglass", ms)[1].split(";")
    return int(st), nm, int(kd)


def asked():
    """A fresh card for the manager, with the clock pinned back to the suite's zero."""
    clock()
    return json.loads(P.v("rreq", 0, 1, bodj(RESET_ASK))[1])["reset"]


def t_reset_card():
    """K2b §3.1: who may ask, what the answer looks like, and one card at a time."""
    clean_list()
    P.v("push", hx(bytes(range(1, 9))))
    st, s1 = P.v("rreq", 0, 1, bodj(RESET_ASK))[:2]
    j = json.loads(s1)
    check(st == "200", "a manager's reset request answered %s" % st)
    check(s1 == '{"state":"confirm","reset":"0102030405060708","expires":120}',
          "§3.1's answer, exactly: %s" % s1)
    check(set(j) == {"state", "reset", "expires"}, "the reset answer's keys: %r" % j)
    check(card() == (1, "Test-Cell", 1), "the card on the glass: %r" % (card(),))
    check(P.v("dirty")[1] == "0", "a reset card marked the paired list dirty")
    check(j["reset"] not in P.v("blob", "w")[2], "the reset id got into the saved blob")
    check(j["reset"] not in P.v("paired", 0)[1], "the reset id is on the paired list")
    # A second request is busy, whoever asks — and the first card is untouched by it.
    add_phone()
    st, s1 = P.v("rreq", 0, 1, bodj(RESET_ASK))[:2]
    check(st == "409" and json.loads(s1)["code"] == "card_busy",
          "the same caller asked twice: %s %s" % (st, s1))
    st, s1 = P.v("rreq", 1, 1, bodj(RESET_ASK))[:2]
    check(st == "409" and json.loads(s1)["code"] == "card_busy",
          "another caller while one waits: %s %s" % (st, s1))
    check(P.v("rwait", 0, 1, bodj({"reset": j["reset"]}))[0] == "200",
          "the first card did not survive a busy answer")
    # A pairing on the glass holds the card too, at either of its two states (§3.1).
    clean_list()
    P.v("begin", 1, bodj({"name": "Busy", "kind": "phone", "commit": o.commit(bytes(32))}))
    st, s1 = P.v("rreq", 0, 1, bodj(RESET_ASK))[:2]
    check(st == "409" and json.loads(s1)["code"] == "card_busy",
          "a reset over an unrevealed pairing: %s %s" % (st, s1))
    clean_list()
    pair()
    st = P.v("rreq", 0, 1, bodj(RESET_ASK))[0]
    check(st == "409", "a reset over a pairing on the glass: %s" % st)
    # And the way round: no pairing begins while the card is up, nor after the press.
    clean_list()
    rid = asked()
    st, s1 = P.v("begin", 1, bodj({"name": "Late", "kind": "phone",
                                  "commit": o.commit(bytes(32))}))[:2]
    check(st == "409" and json.loads(s1)["code"] == "card_busy",
          "a begin while a reset waits: %s %s" % (st, s1))
    P.v("ans", "no", T0 + 60000)                        # the pairing card goes away
    P.v("rans", "yes", T0 + 2000)
    st, s1 = P.v("begin", 1, bodj({"name": "Late", "kind": "phone",
                                  "commit": o.commit(bytes(32))}))[:2]
    check(st == "409" and json.loads(s1)["code"] == "card_busy",
          "a begin after the reset was confirmed: %s %s" % (st, s1))
    check(P.v("rwait", 0, 1, bodj({"reset": rid}))[1] == '{"state":"resetting"}',
          "the confirmed card does not answer resetting")
    # What is not a request, and who may not make one.
    clean_list(); add_phone(); add_key()
    for body in [b'{"confirm":"all"}', b'{"confirm":""}', b'{"confirm":"ALL","x":1}',
                 b'{"confirm":1}', b'{"confirm":["ALL"]}', b'{"c":"ALL"}', b'{}',
                 b'[{"confirm":"ALL"}]', b'{"confirm":"ALL"', b'{"confirm":{"a":"ALL"}}']:
        st, s1 = P.v("rreq", 0, 1, hx(body))[:2]
        check(st == "400" and json.loads(s1)["code"] == "bad_request",
              "a bad reset body was not 400 bad_request: %r -> %s %s" % (body, st, s1))
    st, s1 = P.v("rreq", 0, 0, bodj(RESET_ASK))[:2]
    check(st == "415" and json.loads(s1)["code"] == "json_only", "no Content-Type: %s %s" % (st, s1))
    st, s1 = P.v("rreq", 0, 1, hx(b"x" * 513))[:2]      # §3.1's edge case: one over the cap
    check(st == "413" and json.loads(s1)["code"] == "too_large", "a 513-byte reset: %s %s" % (st, s1))
    # A person is a person: a phone asks as well as a manager does (§1).
    check(P.v("rreq", 1, 1, bodj(RESET_ASK))[0] == "200", "a phone may not ask to be erased")
    # And a key is refused here although its scopes opened the class: the second wall (§3.1).
    st, s1 = P.v("rreq", 2, 1, bodj(RESET_ASK))[:2]
    check(st == "403" and json.loads(s1)["code"] == "forbidden", "a key asked for a reset: %s %s"
          % (st, s1))
    for who in (-1, 8, 9, 100):        # a caller that is not on the list at all
        st, s1 = P.v("rreq", who, 1, bodj(RESET_ASK))[:2]
        check(st == "403" and json.loads(s1)["code"] == "forbidden",
              "a reset request from caller %d: %s %s" % (who, st, s1))
    # Two resets in one boot are two different ids (§3.1: a fresh random id).
    clean_list()
    P.v("push", hx(bytes(range(1, 9))))
    a = json.loads(P.v("rreq", 0, 1, bodj(RESET_ASK))[1])["reset"]
    P.v("rcancel", 0, 1, bodj({"reset": a}))
    P.v("push", hx(bytes(range(9, 0, -1) )))
    b = json.loads(P.v("rreq", 0, 1, bodj(RESET_ASK))[1])["reset"]
    check(a != b, "two resets in one boot share an id: %s" % a)


def t_reset_knob():
    """§3.2: the arm delay, the ways WAITING dies, and what CONFIRMED settles."""
    clean_list()
    rid = asked()
    # A press inside the arm window is neither yes nor no: the card is still there.
    for ms in (T0, T0 + 1, T0 + 1499):
        st, told = P.v("rans", "yes", ms)[:2]
        check(st == "1" and told == "0",
              "a press at +%d ms: state %s, reported %s" % (ms - T0, st, told))
    check(P.v("rwait", 0, 1, bodj({"reset": rid}))[0] == "200", "an early press cancelled it")
    # A turn or a long press does cancel it, and says nothing was erased.
    st, told = P.v("rans", "no", T0 + 1000)[:2]
    check(st == "0" and told == "0", "a turn at +1 s: state %s, reported %s" % (st, told))
    check(card(T0 + 1001)[0] == 0, "a cancelled card is still on the glass")
    check(P.v("rwait", 0, 1, bodj({"reset": rid}))[0] == "410", "the poll after a cancel")
    # The press that counts reports the confirmation exactly one time.
    rid = asked()
    st, told = P.v("rans", "yes", T0 + 1500)[:2]
    check(st == "2" and told == "1", "the press at +1.5 s: state %s, reported %s" % (st, told))
    st, told = P.v("rans", "yes", T0 + 1600)[:2]
    check(st == "2" and told == "0", "a second press reported %s at state %s" % (told, st))
    st, told = P.v("rans", "no", T0 + 1700)[:2]
    check(st == "2" and told == "0", "a turn after the press took the card off")
    check(card(T0 + 1800)[0] == 2, "the erasing card came off the glass")
    # CONFIRMED is final for this boot: neither the TTL nor a cancel moves it.
    check(P.v("rwait", 0, 1, bodj({"reset": rid}))[1] == '{"state":"resetting"}',
          "a confirmed card does not answer resetting")
    st, s1 = P.v("rcancel", 0, 1, bodj({"reset": rid}))[:2]
    check(st == "409" and json.loads(s1)["code"] == "too_late",
          "a cancel after the press: %s %s" % (st, s1))
    check(card(T0 + 600000)[0] == 2, "the erasing card timed out")
    check(P.v("rreq", 0, 1, bodj(RESET_ASK))[0] == "409", "a reset over an erasing card")
    # The TTL: two minutes, on the monotonic clock.
    clean_list()
    rid = asked()
    check(card(T0 + 119000)[0] == 1, "a card gone before its 120 s")
    check(P.v("rwait", 0, 1, bodj({"reset": rid}))[0] == "200", "the poll inside the 120 s")
    check(card(T0 + 121001)[0] == 0, "a card that outlived §3.2's 120 s")
    st, s1 = P.v("rwait", 0, 1, bodj({"reset": rid}))[:2]
    check(st == "410" and json.loads(s1)["code"] == "no_reset",
          "the poll after the expiry: %s %s" % (st, s1))
    # The requester leaves the list, and the card goes with it; a factory reset takes it too.
    # A caller that is not on the list cannot poll for anything, card or no card (§3 step 6).
    clean_list()
    rid = asked()
    P.v("clr", 0)
    check(card(T0 + 10)[0] == 0, "a card outlived its caller leaving the list")
    check(P.v("rwait", 0, 1, bodj({"reset": rid}))[0] == "403", "the poll for a gone requester")
    clean_list()
    rid = asked()
    P.v("clear")
    check(card(T0 + 10)[0] == 0, "a factory reset left the card on the glass")
    check(P.v("rwait", 0, 1, bodj({"reset": rid}))[0] == "403", "the poll after a factory reset")
    # A factory reset drops the card even once it is CONFIRMED, which no TTL would ever do.
    clean_list()
    asked()
    P.v("rans", "yes", T0 + 1500)
    check(card(T0 + 1600)[0] == 2, "the press did not confirm the card")
    P.v("clear")
    check(card(T0 + 1700)[0] == 0, "a factory reset left the erasing card on the glass")
    clean_list()
    check(P.v("rreq", 0, 1, bodj(RESET_ASK))[0] == "200", "a reset card survived the factory reset")


def t_reset_polls():
    """§3.1's routes 2 and 3: the polls and the cancel belong to the caller who asked."""
    clean_list()
    add_phone()
    rid = asked()
    for verb in ("rwait", "rcancel"):
        st, s1 = P.v(verb, 1, 1, bodj({"reset": rid}))[:2]
        check(st == "410" and json.loads(s1)["code"] == "no_reset",
              "another caller's %s: %s %s" % (verb, st, s1))
        check(P.v("rwait", 0, 1, bodj({"reset": rid}))[0] == "200", "%s moved someone's card" % verb)
    for other in ("0" * 16, "ff" * 8, rid[:-1] + "0"):
        st, s1 = P.v("rwait", 0, 1, bodj({"reset": other}))[:2]
        check(st == "410" and json.loads(s1)["code"] == "no_reset",
              "an unknown id %r: %s %s" % (other, st, s1))
    for bad in [b'{"reset":"zz' + b"0" * 14 + b'"}', b'{"reset":"' + b"0" * 15 + b'"}',
                b'{"reset":"' + b"0" * 17 + b'"}', b'{"reset":123}',
                b'{"reset":"' + b"0" * 10 + b"ABCDEF" + b'"}',    # §3.1's id is lowercase hex
                b'{"pair":"' + b"0" * 16 + b'"}', b'{"reset":"' + b"0" * 16 + b'","x":1}', b'{}']:
        st, s1 = P.v("rwait", 0, 1, bad)[:2]
        check(st == "400" and json.loads(s1)["code"] == "bad_request",
              "a bad id %r: %s %s" % (bad, st, s1))
    st, s1 = P.v("rwait", 0, 0, bodj({"reset": rid}))[:2]
    check(st == "415" and json.loads(s1)["code"] == "json_only", "a wait with no Content-Type")
    st, s1 = P.v("rcancel", 0, 1, hx(b"x" * 513))[:2]
    check(st == "413" and json.loads(s1)["code"] == "too_large", "a 513-byte cancel: %s %s" % (st, s1))
    for who in (2, -1, 9):       # a key, and a caller that is nobody
        add_key()
        st, s1 = P.v("rwait", who, 1, bodj({"reset": rid}))[:2]
        check(st == "403" and json.loads(s1)["code"] == "forbidden",
              "a wait from caller %d: %s %s" % (who, st, s1))
    # The waiting card's word, and the one word a requester's cancel gets.
    st, s1 = P.v("rwait", 0, 1, bodj({"reset": rid}))[:2]
    check(st == "200" and s1 == '{"state":"confirm"}', "the waiting poll: %s %s" % (st, s1))
    st, s1 = P.v("rcancel", 0, 1, bodj({"reset": rid}))[:2]
    check(st == "200" and s1 == '{"state":"cancelled"}', "the requester's cancel: %s %s" % (st, s1))
    check(card(T0 + 10)[0] == 0, "a cancelled card is still on the glass")
    check(P.v("rwait", 0, 1, bodj({"reset": rid}))[0] == "410", "the poll after the cancel")
    # An ignored press changes nothing; the real press changes the words, not the state's owner.
    clean_list()
    rid = asked()
    P.v("rans", "yes", T0 + 100)
    check(P.v("rwait", 0, 1, bodj({"reset": rid}))[1] == '{"state":"confirm"}',
          "an ignored press changed what the poll says")
    P.v("rans", "yes", T0 + 1500)
    st, s1 = P.v("rwait", 0, 1, bodj({"reset": rid}))[:2]
    check(st == "200" and s1 == '{"state":"resetting"}', "the poll after the press: %s %s" % (st, s1))
    st, s1 = P.v("rcancel", 0, 1, bodj({"reset": rid}))[:2]
    check(st == "409" and json.loads(s1)["code"] == "too_late",
          "the cancel after the press: %s %s" % (st, s1))


# -------------------------------------------------- ki-1: one card across all three
def t_one_card():
    """Integration (ki-1): the confirm ask's input `ext_card` refuses a begin and a reset
    request as `card_busy`, and `orb_auth_card_held` answers the confirm ask's own question —
    the pairing card at either state, the reset card at either state, nothing once pruned."""
    beg = {"name": "Late", "kind": "phone", "commit": o.commit(bytes(32))}
    # ext_card set: a begin is card_busy, not pairing_busy, and no pairing starts.
    clean_list()
    check(P.v("ext", 1)[1] == "1", "the ext verb did not set the input")
    st, s1 = P.v("begin", 1, bodj(beg))[:2]
    check(st == "409" and json.loads(s1)["code"] == "card_busy",
          "a begin under the confirm card: %s %s" % (st, s1))
    check(P.v("glass", T0)[1] == "-", "the refused begin put a card on the glass")
    check(P.v("ans", "no", T0)[1] == "0", "the refused begin moved p_st off none")
    # Cleared, the same begin succeeds.
    P.v("ext", 0)
    st = P.v("begin", 1, bodj(beg))[0]
    check(st == "200", "the same begin after the confirm card went away: %s" % st)
    P.v("ans", "no", T0)
    # ext_card set: a person's reset request is card_busy with no card; a key is still
    # forbidden and a bad body still bad_request — the input joins the busy check, not the walls.
    clean_list(); add_phone(); add_key()
    P.v("ext", 1)
    st, s1 = P.v("rreq", 0, 1, bodj(RESET_ASK))[:2]
    check(st == "409" and json.loads(s1)["code"] == "card_busy",
          "a reset request under the confirm card: %s %s" % (st, s1))
    check(card()[0] == 0, "the refused request still raised a reset card")
    st, s1 = P.v("rreq", 2, 1, bodj(RESET_ASK))[:2]
    check(st == "403" and json.loads(s1)["code"] == "forbidden",
          "a key under the confirm card: %s %s" % (st, s1))
    st, s1 = P.v("rreq", 0, 1, hx(b'{"confirm":"all"}'))[:2]
    check(st == "400" and json.loads(s1)["code"] == "bad_request",
          "a bad body under the confirm card: %s %s" % (st, s1))
    # ext_card is checked BEFORE pairing_busy: an already-armed pairing gets card_busy and stays.
    P.v("ext", 0)
    clean_list()
    P.v("push", hx(bytes(range(1, 9))))
    pid, skc, pkc, begin, reveal = pair()
    g1 = P.v("glass", T0)[1]
    check(g1.split(";")[1] == "Phone-One", "the fixture pairing is not on the glass: %s" % g1)
    P.v("ext", 1)
    st, s1 = P.v("begin", 1, bodj(beg))[:2]
    check(st == "409" and json.loads(s1)["code"] == "card_busy",
          "a begin under both cards says %s, ext_card is checked first" %
          json.loads(s1)["code"])
    P.v("ext", 0)
    check(P.v("glass", T0)[1] == g1, "the refused begin disturbed the pairing on the glass")
    check(P.v("wait", 1, bodj({"pair": pid}))[0] == "200",
          "the existing pairing did not survive the refusal")
    # orb_auth_card_held, the question K1's ask asks: false on a fresh core, true for each of
    # the four holding states, false once the state is pruned or dropped.
    check(P.v("held", T0)[1] == "1", "a pairing on the glass at T0 does not hold the glass")
    clean_list()
    check(P.v("held", T0)[1] == "0", "a fresh core holds the glass")
    check(P.v("heldn")[1] == "0", "orb_auth_card_held(NULL) said held")
    skc2, pkc2 = o.keypair()
    P.v("begin", 1, bodj({"name": "A", "kind": "phone", "commit": o.commit(pkc2)}))
    check(P.v("held", T0)[1] == "1", "a begin before its reveal does not hold the glass")
    check(P.v("held", T0 + 31_000)[1] == "0",
          "the expired begin still holds the glass: card_held does not prune")
    pair()                                                 # P_CONFIRM on a fresh fixture
    check(P.v("held", T0)[1] == "1", "a revealed pairing does not hold the glass")
    P.v("ans", "no", T0 + 1000)                            # the turn ends it (§3 step 4)
    check(P.v("held", T0 + 2000)[1] == "0", "a pairing ended by a turn still holds the glass")
    clean_list()
    rid = asked()                                          # WAITING
    check(P.v("held", T0 + 1000)[1] == "1", "a waiting reset card does not hold the glass")
    P.v("rans", "no", T0 + 2000)                           # a turn kills WAITING (§3.2)
    check(P.v("held", T0 + 3000)[1] == "0", "a card turned down still holds the glass")
    asked()
    check(P.v("rans", "yes", T0 + 2000)[0] == "2", "the press did not confirm the card")
    check(P.v("held", T0 + 3000)[1] == "1",
          "a confirmed reset card does not hold the glass: WAITING-only check")
    clean_list()
    rid = asked()
    check(P.v("held", T0 + 121_000)[1] == "0", "the 120 s TTL left the reset card held")
    rid = asked()
    P.v("rcancel", 0, 1, bodj({"reset": rid}))
    check(P.v("held", T0 + 1000)[1] == "0", "the requester's cancel left the card held")
    # Pruned on the way in, at either pairing state: a revealed card past its 120 s answers
    # false even though the struct still carries the dead state.
    clean_list()
    pair()
    check(P.v("held", T0 + 121_000)[1] == "0", "the revealed pairing's TTL left the glass held")



# -------------------------------------------------- §8's vocabulary, in full
MSGS = {  # design §8's table, verbatim, and the one thing the page shows the user
    "wrong_host":       (421, "this orb answers only to its own address"),
    "unpaired":         (401, "pair with this orb first"),
    "stale_boot":       (401, "the orb restarted since this was signed"),
    "stale_time":       (401, "the request's time is more than five minutes from the orb's clock"),
    "bad_signature":    (401, "the request's signature did not check out"),
    "replayed":         (401, "this request was already used"),
    "forbidden":        (403, "this caller is not allowed to do that"),
    "card_busy":        (409, "another request is waiting on the orb's screen"),
    "no_reset":         (410, "that factory reset is not waiting any more"),
    "too_late":         (409, "the orb is already erasing itself"),
    "reset_on_glass":   (409, "a factory reset is waiting on the orb's screen"),
    "confirm_on_glass": (409, "a confirmation is waiting on the orb's screen"),
    "busy":             (429, "too many signed requests at once; try again in a minute"),
    "slow_down":        (429, "too many knob events; slow down"),
    "too_large":        (413, "the request body is too large"),
    "bad_request":      (400, "the request is not valid"),
    "json_only":        (415, "send this as application/json"),
    "full":             (409, "this orb already has 8 paired callers; remove one first"),
    "pairing_busy":     (409, "another pairing is waiting on the orb's screen"),
    "no_pairing":       (410, "that pairing is not waiting any more"),
    "bad_commit":       (400, "the key does not match its commitment"),
    "bad_key":          (400, "that key cannot be used"),
    "no_such_caller":   (404, "no paired caller with that id"),
    "no_such_app":      (404, "no installed app by that name"),
    "not_walkable":     (409, "that app can't be put on the display"),
    "pairing_on_glass": (409, "a pairing is waiting on the orb's screen"),
    "not_app_on_glass": (409, "knob input goes to an app; show one first"),
    "not_armed":        (409, "a turn goes to an app that owns the knob; press first"),
    "keys_off":         (403, "API keys are not available on this orb"),   # v1.9.8
    "no_invite":        (410, "that invite is not valid any more"),        # wm-1 §2.4
    "bad_proof":        (403, "the invite did not check out; ask for a new one"),  # wm-1 §2.4
}


def t_vocab():
    """§8's table: the core's words are the design's words, and its refusals always fit."""
    for code, (status, text) in MSGS.items():
        check(P.v("statusof", code)[1] == str(status), "status_of(%s) != %d" % (code, status))
        # v1.9.2 §9 (ruling 10): the connection posture follows the status, not the code — every
        # 401 (the caller is not one of ours, and no retry on the same socket changes that) asks
        # for Connection: close; every other refusal keeps today's keep-alive.
        check(P.v("closeof", code)[1] == ("1" if status == 401 else "0"),
              "refusal_close(%s) is not %s (§9)" % (code, "close" if status == 401 else "keep-alive"))
        got = P.v("sentence", code)[1]
        check(got == text, "sentence(%s) is %r, §8 says %r" % (code, got, text))
    for code in ["", "nope", "Wrong_Host", "wronghost", "wrong host"]:
        check(P.v("sentence", code)[1] == "", "an unknown code %r has a sentence" % code)
        check(P.v("statusof", code)[1] == "0", "an unknown code %r has a status" % code)
        check(P.v("closeof", code)[1] == "0", "an unknown code %r closes a connection" % code)
    # BF §12's owner-change row is a 401 too, and §9 closes it with the rest of them.
    check(P.v("closeof", "paired_before_owner_change")[1] == "1",
          "refusal_close(paired_before_owner_change) is not close (§9)")
    # Every refusal fits the header's promise, the longest sentence and all.
    clean_list()
    for code in MSGS:
        s1 = P.v("refusal", code, EPOCH)[1]
        check(s1 != "none" and len(s1) <= 192, "%s's refusal does not fit 192: %r" % (code, s1))
        j = json.loads(s1)
        check(j["error"] == MSGS[code][1] and j["code"] == code, "%s's refusal shape: %s" % (code, s1))
        check(sorted(j) == (["boot", "code", "epoch", "error"] if code in ("stale_boot", "stale_time") else ["code", "error"]),
              "%s's refusal shape: %s" % (code, s1))
    for code in ["stale_time", "stale_boot"]:
        j = json.loads(P.v("refusal", code, 1234567890)[1])
        check(sorted(j) == ["boot", "code", "epoch", "error"],
              "%s does not say the epoch and the boot: %r" % (code, j))
        check(j["epoch"] == 1234567890 and j["boot"] == BOOT, "%s's resync values: %r" % (code, j))
    # The state stays inside the promise the header makes (§2: one blob, no allocation).
    check(int(P.v("size")[1]) < 10240, "orb_auth_t is %s bytes, the header says under 10 KB"
          % P.v("size")[1])
    # K2b §3.2: the card's fields are appended, so everything K2 laid down keeps its offset.
    check(P.v("rfields")[1] == "1", "the reset fields are not at the end of orb_auth_t")


def t_may():
    """§6's rights at the door itself: a key's scopes are the whole of what it may do."""
    clean_list()
    P.v("setc", 1, ROWS["key"][0], "Half", "key", 1, 1 | 16, hx(ROWS["key"][1]), EPOCH, 0)
    for cls, want in [("read", 1), ("control", 1), ("settings", 0), ("themes", 0), ("apps", 0),
                      ("files", 0), ("wifi", 0), ("pairadmin", 0), ("firmware", 0),
                      ("debug", 0), ("never", 0), ("open", 0), ("captive", 0), ("reset", 0)]:
        check(P.v("may", 1, cls)[1] == str(want), "a read+control key on %s" % cls)
    P.v("setc", 1, ROWS["key"][0], "All", "key", 1, 31, hx(ROWS["key"][1]), EPOCH, 0)
    for cls in ["read", "settings", "themes", "apps", "control"]:
        check(P.v("may", 1, cls)[1] == "1", "an all-scopes key on %s" % cls)
    for cls in ["files", "wifi", "pairadmin", "firmware", "debug", "never", "wifi_setup",
                "reset"]:
        check(P.v("may", 1, cls)[1] == "0", "a key reached %s" % cls)
    P.v("setc", 1, ROWS["bearer"][0], "Bearer", "key", 2, 16, hx(ROWS["bearer"][1]), EPOCH, 0)
    for cls in CLASS_NAMES:
        want = 1 if cls == "control" else 0
        check(P.v("may", 1, cls)[1] == str(want), "a bearer key on %s" % cls)
    # K2b §1: a phone is a person. Its rights are the manager's on every class, one by one.
    P.v("setc", 1, ROWS["phone"][0], "Phone", "phone", 0, 31, hx(ROWS["phone"][1]), EPOCH, 0)
    P.v("setc", 2, ROWS["manager"][0], "Desk", "manager", 0, 31, hx(ROWS["manager"][1]), EPOCH, 0)
    for cls in CLASS_NAMES:
        p, m = P.v("may", 1, cls)[1], P.v("may", 2, cls)[1]
        check(p == m and p == ("0" if cls == "never" else "1"),
              "a phone on %s: %s, a manager on %s: %s (§1)" % (cls, p, cls, m))
    P.v("setc", 1, ROWS["sdk"][0], "Sdk", "sdk", 0, 31, hx(ROWS["sdk"][1]), EPOCH, 0)
    check(P.v("may", 1, "apps")[1] == "1", "an sdk caller cannot reach the app doors")
    check(P.v("may", 1, "files")[1] == "1", "§6 gives the sdk every class but never")
    check(P.v("may", 8, "read")[1] == "0", "orb_auth_may answered an empty slot")


def t_boot():
    """§4's boot id: one per boot, random, and the same string at both ends."""
    P.v("wipe")
    P.v("push", hx(bytes(range(16)) + bytes(16)))
    P.v("init")
    check(P.v("boothex")[1] == "000102030405060708090a0b0c0d0e0f", "the boot id is not the rng's")
    # A second boot draws new bytes and refuses the old boot's signatures.
    clean_list()
    v = gate("GET", "/api/v1/paired", cid=MGR_ID, secret=MGR_SEC, boot_hex="00" * 16)
    check(v.status == 401 and v.code == "stale_boot", "a foreign boot id: %r" % v)
    # An orb with no rng at all makes no promises: init leaves a zero boot id, and the
    # set-up routes are the only doors. (§4: the id is made once, from esp_fill_random.)
    P.v("wipe")
    P.v("init")
    check(P.v("boothex")[1] != "", "the driver's init is not wired to the rng")


# ------------------------------------------- page-auth-design §3, §5: the page sessions
PH_IP, DK_IP, EVIL_IP = "192.168.1.20", "192.168.1.30", "192.168.1.99"
IDLE_MS = 30 * 60 * 1000
MAX_MS = 12 * 3600 * 1000
CASES = os.path.join(ROOT, "tests", "fixtures", "page-auth-cases.json")
SRC_TEXT = [None]                      # the orb_auth.c under test: a mutant's, or the file's


def tk(i):
    """A known 16-byte page token, as the rng hands it to the core, and its hex."""
    return ("%02x" % (0xa0 + i)) * 16


def page_list():
    """The manager at slot 0, a phone at 1, an all-scopes signed key at 2, a bearer key at 3."""
    clean_list()
    P.v("setc", 1, ROWS["phone"][0], "Phone", "phone", 0, 31, hx(ROWS["phone"][1]), EPOCH, 0)
    P.v("setc", 2, ROWS["key"][0], "Key", "key", 1, 31, hx(ROWS["key"][1]), EPOCH, 0)
    P.v("setc", 3, ROWS["bearer"][0], "Bearer", "key", 2, 16, hx(ROWS["bearer"][1]), EPOCH, 0)
    P.v("save")


def popen(ci, slug, ip=PH_IP, tok=None, ok=True):
    """orb_auth_page_open at the suite's clock; `tok` is what the rng hands it."""
    if tok:
        P.v("push", tok)
    st, body = P.v("popen", ci, hx(slug) if slug else "", hx(peer16(ip)), 1 if ok else 0)[:2]
    return int(st), body


def prows():
    out = []
    for r in P.v("prows")[1].split():
        k, slug, tok, cid, peer, born, last = r.split(",")
        out.append({"row": int(k), "slug": slug, "tok": tok, "caller": cid, "peer": peer,
                    "born": int(born), "last": int(last)})
    return out


def pg(method, target, tok=None, ip=PH_IP, **kw):
    """An unsigned page request through the gate, from `ip`, X-Orb-Page `tok`."""
    path, _, query = target.partition("?")
    return gate(method, path, query=query, page_tok=tok, peer=ip, **kw)


def phone_open(slug="gallery", ip=PH_IP, **kw):
    return gate("POST", "/api/v1/pages/open", body=json.dumps({"slug": slug}).encode(),
                cid=ROWS["phone"][0], secret=ROWS["phone"][1], peer=ip, **kw)


def t_page_sessions():
    """page-auth-design §5 cases 1-4, 6-15, 17, 18, 20, 21, 24, 25 against the core."""
    page_list()
    clock(T0)
    # 1. the unsigned entry mints nothing: it passes as -1 for the page server's redirect.
    for tgt in ["/apps/gallery/", "/apps/gallery"]:
        v = pg("GET", tgt)
        check(v.status == 0 and v.page == -1 and v.cls == "page", "1: unsigned %s: %r" % (tgt, v))
    check(P.v("pcount", T0)[1] == "0", "1: the unsigned entry made a session row")
    # 2./3. an app route with no token, or a token never issued (v1.9.0's shape).
    for tok in [None, "", "0123456789abcdef0123456789abcdef", tk(0)]:
        v = pg("POST", "/api/v1/apps/gallery/delete-all", tok)
        check(v.status == 403 and v.code == "page_closed" and v.page == -1,
              "2/3: delete-all with X-Orb-Page %r: %r" % (tok, v))
    check(json.loads(pg("POST", "/api/v1/apps/gallery/delete-all").extra)["code"] == "page_closed",
          "2: page_closed's body")
    # 4. the open is signed: unsigned is unpaired, a GET is no route at all.
    v = gate("POST", "/api/v1/pages/open", body=b'{"slug":"gallery"}', peer=PH_IP)
    check(v.status == 401 and v.code == "unpaired" and v.cls == "pageopen", "4: unsigned open: %r" % v)
    v = gate("GET", "/api/v1/pages/open", cid=ROWS["phone"][0], secret=ROWS["phone"][1])
    check(v.status == 403 and v.code == "forbidden" and v.cls == "never", "4: GET open: %r" % v)
    v = phone_open()
    check(v.status == 0 and v.caller == 1 and v.cls == "pageopen" and v.page == -1 and v.armed,
          "5: the phone's signed open does not pass the gate: %r" % v)
    # 5. the open itself: the rng's token in the URL, and the row it made.
    st, body = popen(1, "gallery", tok=tk(0))
    check(st == 200 and json.loads(body) == {"url": "/apps/gallery/%s/" % tk(0), "idle_s": 1800,
                                             "max_s": 43200}, "5: the open's answer: %s %s" % (st, body))
    rows = prows()
    check(len(rows) == 1 and rows[0]["slug"] == "gallery" and rows[0]["tok"] == tk(0) and
          rows[0]["caller"] == ROWS["phone"][0] and rows[0]["peer"] == hx(peer16(PH_IP)) and
          rows[0]["born"] == T0 and rows[0]["last"] == T0, "5: the row: %r" % rows)
    for m, tgt, tok in [("GET", "/apps/gallery/%s/" % tk(0), None),
                        ("GET", "/apps/gallery/%s/orb-page.js" % tk(0), None),
                        ("GET", "/apps/gallery/%s/img/a.png?x=1" % tk(0), None),
                        ("GET", "/apps/gallery/%s?x=1" % tk(0), None),
                        ("GET", "/api/v1/apps/gallery/list", tk(0)),
                        ("POST", "/api/v1/apps/gallery/add", tk(0))]:
        v = pg(m, tgt, tok)
        check(v.status == 0 and v.page == 0 and v.caller == -1, "5: %s %s: %r" % (m, tgt, v))
    # 6. the token on another app, and under a slug it is a prefix of / that is a prefix of it.
    for m, tgt, tok, want in [("POST", "/api/v1/apps/pagefix/echo", tk(0), 403),
                              ("GET", "/api/v1/apps/gallery2/list", tk(0), 403),
                              ("GET", "/api/v1/apps/galler/list", tk(0), 403),
                              ("GET", "/apps/pagefix/%s/" % tk(0), None, 0),
                              ("GET", "/apps/gallery2/%s/" % tk(0), None, 0)]:
        v = pg(m, tgt, tok)
        check(v.status == want and v.page == -1, "6: %s %s: %r" % (m, tgt, v))
    # 7. the token is nothing on an OS route: unsigned is unpaired, as without it.
    for m, tgt in [("POST", "/api/v1/apps/install"), ("POST", "/api/v1/sd/rm"),
                   ("GET", "/api/v1/config"), ("POST", "/api/v1/pages/open")]:
        v = pg(m, tgt, tk(0))
        check(v.status == 401 and v.code == "unpaired", "7: X-Orb-Page on %s: %r" % (tgt, v))
    # 8. the session URL from another address: files fall to the redirect, routes are refused.
    v = pg("GET", "/apps/gallery/%s/" % tk(0), ip=EVIL_IP)
    check(v.status == 0 and v.page == -1, "8: the file from another address: %r" % v)
    v = pg("POST", "/api/v1/apps/gallery/list", tk(0), ip=EVIL_IP)
    check(v.status == 403 and v.code == "page_closed", "8: the route from another address: %r" % v)
    # 24. an unreadable peer: a page request fails closed, and so does the open.
    v = pg("GET", "/api/v1/apps/gallery/list", tk(0), peer_ok=False)
    check(v.status == 403 and v.code == "page_closed", "24: peer unreadable on a route: %r" % v)
    v = pg("GET", "/apps/gallery/%s/" % tk(0), peer_ok=False)
    check(v.status == 0 and v.page == -1, "24: peer unreadable on a file: %r" % v)
    st, body = popen(1, "gallery", ok=False)
    check(st == 503 and json.loads(body)["code"] == "no_address", "24: open, peer unreadable: %s %s"
          % (st, body))
    # 20. X-Orb-Page of every wrong length and case; no overflow anywhere.
    for nm, tok in [("33", tk(0) + "4"), ("31", tk(0)[:31]), ("upper", tk(0).upper()),
                    ("200", "4" * 200), ("not hex", "g" * 32), ("space", " " + tk(0)[1:]),
                    ("empty", "")]:
        v = pg("GET", "/api/v1/apps/gallery/list", tok)
        check(v.status == 403 and v.code == "page_closed", "20: X-Orb-Page %s: %r" % (nm, v))
    v = pg("GET", "/apps/gallery/%s/" % tk(0).upper())
    check(v.status == 0 and v.page == -1, "20: an upper-case path token admitted: %r" % v)
    for tgt in ["/apps/gallery/", "/apps/gallery/x/index.html"]:
        v = pg("GET", tgt, tk(0))
        check(v.status == 0 and v.page == -1, "X-Orb-Page admitted the page file %s: %r" % (tgt, v))
    # 21. a token in the query is never read.
    v = pg("POST", "/api/v1/apps/gallery/list?X-Orb-Page=" + tk(0))
    check(v.status == 403 and v.code == "page_closed", "21: ?X-Orb-Page=: %r" % v)
    v = pg("GET", "/apps/gallery/?t=" + tk(0))
    check(v.status == 0 and v.page == -1, "21: ?t=: %r" % v)
    v = pg("GET", "/apps/gallery/?" + tk(0) + "/")
    check(v.status == 0 and v.page == -1, "21: the token behind a ?: %r" % v)
    # 23 (the core's half): the preflight has no token and passes as -1.
    v = pg("OPTIONS", "/api/v1/apps/gallery/list")
    check(v.status == 0 and v.page == -1, "23: the preflight: %r" % v)
    # 18. a rebinding name: 421 before any session is looked at, on a page and on the open.
    v = pg("GET", "/apps/gallery/%s/" % tk(0), host="evil.example")
    check(v.status == 421 and v.code == "wrong_host", "18: a page under evil.example: %r" % v)
    v = pg("GET", "/api/v1/apps/gallery/list", tk(0), host="evil.example")
    check(v.status == 421 and v.code == "wrong_host", "18: a route under evil.example: %r" % v)
    v = phone_open(host="evil.example")
    check(v.status == 421 and v.code == "wrong_host", "18: the open under evil.example: %r" % v)
    # K2 headers on a page request are ignored: a refusal there spends no nonce.
    n = next_nonce()
    v = gate("GET", "/api/v1/apps/gallery/list", cid=MGR_ID, secret=MGR_SEC, nonce=n, peer=PH_IP)
    check(v.status == 403 and v.code == "page_closed", "a signed page request without a token: %r" % v)
    v = gate("GET", "/api/v1/config", cid=MGR_ID, secret=MGR_SEC, nonce=n)
    check(v.status == 0 and v.page == -1, "the page class spent a nonce, or an OS pass names a page "
          "row: %r" % v)
    # 17. keys never open a page: at the gate, and at the verb.
    v = gate("POST", "/api/v1/pages/open", body=b'{"slug":"gallery"}', cid=ROWS["key"][0],
             secret=ROWS["key"][1])
    check(v.status == 403 and v.code == "forbidden", "17: a signed all-scopes key opened: %r" % v)
    v = gate("POST", "/api/v1/pages/open", body=b'{"slug":"gallery"}',
             auth=o.bearer_header(ROWS["bearer"][0], ROWS["bearer"][1]))
    check(v.status == 403 and v.code == "forbidden", "17: a bearer key opened: %r" % v)
    for ci in [2, 3, 5, -1, 8]:
        st, body = popen(ci, "gallery", tok=tk(9))
        check(st == 403 and json.loads(body)["code"] == "forbidden", "17: open by slot %d: %s" % (ci, st))
    check(len(prows()) == 1, "17: a refused open left a row")
    # 15. the open's body, and a bad slug at the verb.
    for ct, body, want in [(1, '{"slug":"gallery"}', "gallery"), (1, '{"slug":"a_1"}', "a_1"),
                           (1, '{"slug":"%s"}' % ("a" * 23), "a" * 23),
                           (1, '{"slug":"%s"}' % ("a" * 24), "bad_request"),
                           (1, '{"slug":"Gallery"}', "bad_request"), (1, '{"slug":""}', "bad_request"),
                           (1, '{"slug":"gal/lery"}', "bad_request"), (1, '{"slug":5}', "bad_request"),
                           (1, '{"slug":"gallery","x":1}', "bad_request"), (1, '{}', "bad_request"),
                           (1, '[]', "bad_request"),
                           (1, '', "bad_request"), (0, '{"slug":"gallery"}', "json_only"),
                           (1, '{"slug":"gallery","pad":"%s"}' % ("p" * 600), "too_large")]:
        got = P.v("ppar", ct, hx(body) if body else "")[1]
        check(got == want, "15: open body %r: %s, wanted %s" % (body[:40], got, want))
    for slug in ["Gallery", "", "a" * 24, "x/y"]:
        st, body = popen(1, slug, tok=tk(9))
        check(st == 400 and json.loads(body)["code"] == "bad_request", "15: open of %r: %s" % (slug, st))
    # 14. the same caller, slug and address again: the same token, one row, the clock refreshed.
    clock(T0 + 5000)
    st, body = popen(1, "gallery", tok=tk(9))
    check(st == 200 and json.loads(body)["url"] == "/apps/gallery/%s/" % tk(0), "14: a re-open "
          "minted a new token: %s" % body)
    rows = prows()
    check(len(rows) == 1 and rows[0]["last"] == T0 + 5000 and rows[0]["born"] == T0,
          "14: the re-open's row: %r" % rows)
    # ... and each of the three changed is a row of its own.
    for ci, slug, ip, t in [(1, "notes", PH_IP, tk(1)), (1, "gallery", DK_IP, tk(2)),
                            (0, "gallery", PH_IP, tk(3))]:
        st, body = popen(ci, slug, ip, tok=t)
        check(st == 200 and json.loads(body)["url"] == "/apps/%s/%s/" % (slug, t),
              "14: (%d, %s, %s) shared a row: %s" % (ci, slug, ip, body))
    check(len(prows()) == 4, "14: four distinct opens are not four rows: %r" % prows())
    v = pg("GET", "/api/v1/apps/gallery/list", tk(3))
    check(v.status == 0 and v.page == 3, "14: the manager's tab from the phone's address: %r" % v)
    v = pg("GET", "/api/v1/apps/gallery/list", tk(2))
    check(v.status == 403, "14: the desk-address row from the phone's address: %r" % v)
    # 25. no session byte reaches the blob: the same list with its rows zeroed writes the same.
    with_rows = P.v("blob", "w")[2]
    check(P.v("pbytes")[1] != "0", "25: the rig has no sessions to leave out")
    P.v("pwipe")
    check(P.v("pbytes")[1] == "0", "25: the rig did not wipe the sessions")
    check(P.v("blob", "w")[2] == with_rows and len(with_rows) == 2 * 770,
          "25: the blob with four open pages differs from the blob with none")


def t_page_lifecycle():
    """page-auth-design §3.2's table: idle, max, LRU, the removal paths, the reset, the reboot."""
    page_list()
    clock(T0)
    popen(1, "gallery", tok=tk(0))
    # 12. idle: one ms short is admitted and refreshes; past the limit is dead and freed.
    clock(T0 + IDLE_MS - 1)
    v = pg("GET", "/api/v1/apps/gallery/list", tk(0))
    check(v.status == 0 and v.page == 0, "12: IDLE - 1 ms: %r" % v)
    check(prows()[0]["last"] == T0 + IDLE_MS - 1, "12: an admitted request did not refresh the row")
    clock(T0 + 2 * IDLE_MS - 1)
    v = pg("GET", "/apps/gallery/%s/x.js" % tk(0))
    check(v.status == 0 and v.page == 0, "12: the refreshed row died at its first idle: %r" % v)
    clock(T0 + 3 * IDLE_MS - 1)
    v = pg("GET", "/api/v1/apps/gallery/list", tk(0))
    check(v.status == 0 and v.page == 0, "12: idle exactly IDLE is still live: %r" % v)
    clock(T0 + 4 * IDLE_MS + 1)
    v = pg("GET", "/api/v1/apps/gallery/list", tk(0))
    check(v.status == 403 and v.code == "page_closed", "12: idle past IDLE: %r" % v)
    check(prows() == [], "12: a dead row was not freed at the look")
    # 12. max: refreshed every 20 minutes, it still dies at 12 h.
    t0 = T0 + 5 * IDLE_MS
    clock(t0)
    popen(1, "gallery", tok=tk(1))
    t = t0
    while t + 20 * 60 * 1000 <= t0 + MAX_MS:
        t += 20 * 60 * 1000
        clock(t)
        v = pg("GET", "/api/v1/apps/gallery/list", tk(1))
        if not check(v.status == 0, "12: refreshed at +%d ms: %r" % (t - t0, v)):
            break
    clock(t0 + MAX_MS)
    check(pg("GET", "/api/v1/apps/gallery/list", tk(1)).status == 0, "12: at exactly MAX")
    clock(t0 + MAX_MS + 1)
    v = pg("GET", "/api/v1/apps/gallery/list", tk(1))
    check(v.status == 403 and v.code == "page_closed", "12: born past MAX: %r" % v)
    st, body = popen(1, "gallery", tok=tk(2))
    check(st == 200 and tk(2) in body, "12: after MAX a re-open is a new token: %s" % body)
    # 13. seventeen opens: never more than 16 rows, and the least recently USED goes.
    page_list()
    for i in range(16):
        clock(T0 + i)
        popen(i % 2, "s%d" % (i // 2), PH_IP if i % 2 else DK_IP, tok=tk(i))
    check(len(prows()) == 16, "13: sixteen opens are not sixteen rows")
    clock(T0 + 100)
    check(pg("GET", "/api/v1/apps/s0/x", tk(0), ip=DK_IP).page == 0, "13: row 0 not admitted")
    clock(T0 + 101)
    st, body = popen(1, "s9", PH_IP, tok=tk(16))
    rows = prows()
    check(st == 200 and len(rows) == 16, "13: the 17th open: %s, %d rows" % (st, len(rows)))
    check(pg("GET", "/api/v1/apps/s0/x", tk(0), ip=DK_IP).page == 0,
          "13: the row used a moment ago was evicted (born-order, not use-order)")
    v = pg("GET", "/api/v1/apps/s0/x", tk(1))
    check(v.status == 403, "13: the least recently used row survived the 17th open: %r" % v)
    check(pg("GET", "/api/v1/apps/s9/x", tk(16)).page == 1, "13: the 17th did not take row 1")
    check(pg("GET", "/api/v1/apps/s7/x", tk(15)).page == 15, "13: the newest row was evicted")
    for i in range(17, 40):
        clock(T0 + 200 + i)
        popen(0, "t%d" % i, DK_IP, tok=tk(i))
    check(len(prows()) == 16 and P.v("pcount", T0 + 300)[1] == "16", "13: rows past 16")
    # 9. the phone's pairing removed, by each path: next request refused, rows freed.
    for how in ["rmidx", "prm", "clr"]:
        page_list()
        clock(T0)
        popen(1, "gallery", tok=tk(0))
        popen(1, "notes", tok=tk(1))
        popen(0, "gallery", tok=tk(2))
        if how == "rmidx":
            check(P.v("rmidx", 1)[1] == "1", "9: remove_index refused")
        elif how == "prm":
            st = P.v("prm", 1, hx(json.dumps({"id": ROWS["phone"][0]}).encode()))[0]
            check(st == "200", "9: paired/remove refused: %s" % st)
        else:
            P.v("clr", 1)                 # a removal path that forgets the hook
        if how != "clr":
            check([r["tok"] for r in prows()] == [tk(2)], "9 (%s): the phone's rows were not wiped "
                  "at once: %r" % (how, prows()))
        v = pg("GET", "/api/v1/apps/gallery/list", tk(0))
        check(v.status == 403 and v.code == "page_closed", "9 (%s): the removed phone's tab: %r"
              % (how, v))
        v = pg("GET", "/apps/notes/%s/" % tk(1))
        check(v.status == 0 and v.page == -1, "9 (%s): the removed phone's file: %r" % (how, v))
        check(pg("GET", "/api/v1/apps/gallery/list", tk(2)).page == 2,
              "9 (%s): the manager's tab went with the phone" % how)
        check(P.v("pcount", T0)[1] == "1", "9 (%s): the phone's rows outlived the look" % how)
    # 10. the factory reset: every row gone at once, and the old URL refused.
    page_list()
    clock(T0)
    popen(1, "gallery", tok=tk(0))
    P.v("clear")
    check(P.v("pbytes")[1] == "0", "10: a session byte survived the factory reset")
    P.v("setc", 1, ROWS["phone"][0], "Phone", "phone", 0, 31, hx(ROWS["phone"][1]), EPOCH, 0)
    v = pg("GET", "/api/v1/apps/gallery/list", tk(0))
    check(v.status == 403, "10: the old URL after a reset and a re-pair: %r" % v)
    # 11. a reboot: init empties the table and draws a new boot id; open again, a new token.
    page_list()
    popen(1, "gallery", tok=tk(0))
    old_boot = P.v("boothex")[1]
    P.v("push", hx(bytes(range(16))))
    P.v("init")
    check(P.v("boothex")[1] != old_boot and P.v("pbytes")[1] == "0", "11: a reboot kept a session")
    P.v("setc", 1, ROWS["phone"][0], "Phone", "phone", 0, 31, hx(ROWS["phone"][1]), EPOCH, 0)
    check(pg("GET", "/api/v1/apps/gallery/list", tk(0)).status == 403, "11: the old URL after a reboot")
    st, body = popen(1, "gallery", tok=tk(5))
    check(st == 200 and tk(5) in body and tk(0) not in body, "11: the re-open: %s" % body)


def t_page_target():
    """The core's own read of a page target (the half host_page_test pins against gal5's)."""
    for tgt, want in [("/apps/gallery/", "1;gallery;"), ("/apps/gallery", "1;gallery;"),
                      ("/apps/gallery/%s/" % tk(0), "1;gallery;" + tk(0)),
                      ("/apps/gallery/%s" % tk(0), "1;gallery;" + tk(0)),
                      ("/apps/gallery/%s/a/b.js?x" % tk(0), "1;gallery;" + tk(0)),
                      ("/apps/gallery/%s?x" % tk(0), "1;gallery;" + tk(0)),
                      ("/apps/gallery/%s4/" % tk(0), "1;gallery;"),
                      ("/apps/gallery/%s/" % tk(0).upper(), "1;gallery;"),
                      ("/apps/gallery/?%s/" % tk(0), "1;gallery;"),
                      ("/apps/Gallery/", "0;;"), ("/apps//x", "0;;"), ("/apps/", "0;;"),
                      ("/apps/%s/" % ("a" * 24), "0;;"), ("/apps/%s/" % ("a" * 23), "1;%s;" % ("a" * 23)),
                      ("/api/v1/apps/gallery/list", "2;gallery;"),
                      ("/api/v1/apps/gallery/list?X-Orb-Page=" + tk(0), "2;gallery;"),
                      ("/api/v1/apps/install", "0;;"), ("/api/v1/apps//x", "0;;"),
                      ("/api/v1/apps/gal%2flery/x", "0;;"), ("/api/v1/apps/gallery?/x", "0;;"),
                      ("/apps?/gallery/", "0;;"), ("/x/apps/gallery/", "0;;"), ("", "0;;")]:
        got = P.v("ptgt", hx(tgt) if tgt else "")[1]
        check(got == want, "page target %r: %s, wanted %s" % (tgt, got, want))


def t_page_cases():
    """tests/fixtures/page-auth-cases.json, the cases Go's orbauth.TestPageCases runs too."""
    fx = json.load(open(CASES))
    check(fx["idle_ms"] == IDLE_MS and fx["max_ms"] == MAX_MS and fx["rows"] == 16,
          "the fixture's limits are not the core's")
    check(len(fx["cases"]) >= 40, "the fixture lost its cases")
    slot = {c["name"]: i for i, c in enumerate(fx["callers"])}
    for case in fx["cases"]:
        boot_from_rng()
        for i, c in enumerate(fx["callers"]):
            P.v("setc", i, c["id"], c["name"], c["kind"], 0, 31, hx(bytes([i + 7] * 32)), EPOCH, 0)
        P.v("save")
        for op in case["opens"]:
            clock(op["at_ms"])
            st, body = popen(slot[op["caller"]], op["slug"], op["peer"], tok=op["tok"] or None)
            want_tok = op["tok"] or op["want_tok"]
            check(st == 200 and json.loads(body)["url"] == "/apps/%s/%s/" % (op["slug"], want_tok),
                  "%s: the open answered %s %s" % (case["name"], st, body[:80]))
        for who in case.get("remove", []):
            P.v("clr", slot[who])
        clock(case["clock_ms"])
        rq = case["request"]
        v = pg(rq["method"], rq["target"], rq["page_tok"], ip=rq["peer"],
               peer_ok=rq.get("peer_ok", True), host=rq.get("host", MDNS))
        w = case["want"]
        check((v.status, v.code, v.page) == (w["status"], w["code"], w["page"]),
              "%s: %r, the fixture says %r" % (case["name"], v, w))
        if "rows" in case:
            check(P.v("pcount", case["clock_ms"])[1] == str(case["rows"]),
                  "%s: %s rows" % (case["name"], P.v("pcount", case["clock_ms"])[1]))


def t_page_lint():
    """The token compare is orb_ct_eq and only orb_ct_eq, over every row (a timing harness is
    out of reach on the host; this is the mutant §6 asks for, as a lint)."""
    text = SRC_TEXT[0] if SRC_TEXT[0] is not None else open(SRC, encoding="utf-8").read()
    m = re.search(r"static int sess_find\(.*?\n}\n", text, re.S)
    check(m is not None, "sess_find is gone")
    if not m:
        return
    body = m.group(0)
    check(re.search(r"orb_ct_eq\(s->tok, t, sizeof t\)", body) is not None,
          "sess_find does not compare the token with orb_ct_eq")
    loop = body[body.find("for (k = 0;"):body.find("orb_wipe(t")]
    check("break" not in loop and "return" not in loop, "sess_find's loop exits early")
    check("&&" not in loop.split("orb_ct_eq")[0].split("{", 1)[-1],
          "the token compare is skipped for some rows")
    for line in text.splitlines():
        if re.search(r"(->|\.)tok\b", line) and re.search(r"memcmp|strcmp|strncmp|==", line):
            check(False, "a session token is compared outside orb_ct_eq: %s" % line.strip())


# --------------------------------------------------------------------- the run
MNC = "99887766554433221100ffeeddccbbaa"        # the suite's invite-mint nonce


def _person(slot=0, cid=MGR_ID, secret=MGR_SEC, name="Kitchen", scopes=31):
    """§2.1's mint belongs to a person, so one has to be on the list to mint. `clean_list` leaves
    the settings page's manager at slot 0 — a minter under §2.1 too, but the suite's invite tests
    pair as a phone, so this lays a phone row down under the same id and saves, the same way the
    wrap vector's test seeds its creator."""
    P.v("setc", slot, cid, name, "phone", 0, scopes, hx(secret), EPOCH, 0)
    P.v("save")


def _imint(invite=None, person=0, nonce=MNC, body=b"{}"):
    """One mint through the driver. A queued invite makes the minted id and the wrap knowable:
    the core draws the 8-byte id first, so the queue is the id then the whole 16 invite bytes."""
    if invite is not None:
        P.v("push", invite[:8].hex() + invite.hex())
    st, s1 = P.v("imin", person, 1, nonce, hx(body))[:2]
    return st, (json.loads(s1) if s1.startswith("{") else s1)


def _iwait(caller=0, invite_id="", ms=T0 + 5000, ct=1):
    st, s1 = P.v("iwait", caller, ct, ms, hx(('{"id":"%s"}' % invite_id).encode()))[:2]
    return st, s1


def _icancel(caller=0, invite_id="", ms=T0 + 5000, ct=1):
    st, s1 = P.v("icancel", caller, ct, ms, hx(('{"id":"%s"}' % invite_id).encode()))[:2]
    return st, s1


def _ipair(invite, pkc, name="Kitchen phone"):
    """begin plus a proof-carrying reveal, both over the suite's clock. (status, answer, begin)."""
    _, s1 = P.v("begin", 1, bodj({"name": name, "kind": "phone", "commit": o.commit(pkc)}))[:2]
    b = json.loads(s1)
    proof = o.invite_proof(invite, bytes.fromhex(b["pair"]), pkc,
                           bytes.fromhex(b["orb_pub"]), name)
    st, s2 = P.v("reveal", 1, bodj({"pair": b["pair"], "pub": hx(pkc), "proof": proof.hex()}))[:2]
    return st, (json.loads(s2) if s2.startswith("{") else s2), b


def t_invite_flow():
    """wm-1 §2: mint, prove, pair, receipt, note — the machine's one good day."""
    clean_list()
    _person()
    P.v("clock", T0 + 5000)
    iv = bytes(range(0x10, 0x20))
    st, j = _imint(iv)
    check(st == "200" and sorted(j) == ["expires", "id", "wrapped"] and j["expires"] == 120,
          "the mint answer's shape: %s %r" % (st, j))
    check(j["id"] == iv[:8].hex(), "the mint drew its id from anywhere but the queue: %r" % j)
    got = o.unwrap16(j["wrapped"], MGR_SEC, j["id"], MNC)
    check(got == iv, "the wrapped invite unwraps to %r, not the invite" % got)
    # §2.2: the invited reveal — a fresh pairing, the proof that same invite computes.
    skc, pkc = o.keypair()
    st, rev, b = _ipair(iv, pkc)
    check(st == "200" and rev.get("state") == "paired" and len(rev.get("id", "")) == 16,
          "the invited reveal answered %s %r" % (st, rev))
    rows = json.loads(P.v("paired", 1)[1])["callers"]
    check(any(r["name"] == "Kitchen phone" and r["kind"] == "phone" for r in rows),
          "the invited caller is not on the paired list: %r" % rows)
    # the invite says used, once, for as long as the paired list's promise keeps it.
    P.v("clock", T0 + 30000)
    st, s1 = _iwait(invite_id=j["id"], ms=T0 + 30000)
    check(st == "200" and json.loads(s1) == {"state": "used", "name": "Kitchen phone"},
          "the used receipt: %s %s" % (st, s1))
    st, s1 = _iwait(invite_id=j["id"], ms=T0 + 30000)
    check(st == "200" and json.loads(s1) == {"state": "used", "name": "Kitchen phone"},
          "the second poll says the same true thing: %s %s" % (st, s1))
    # a second reveal on the burned pairing: K2's own 410, ahead of the invite's.
    st, s1 = P.v("reveal", 1, bodj({"pair": b["pair"], "pub": hx(pkc)}))[:2]
    check(st == "410" and json.loads(s1)["code"] == "no_pairing",
          "a reveal after the fact: %s %s" % (st, s1))
    # pair/wait reads the same story the invite wrote.
    w = json.loads(P.v("wait", 1, bodj({"pair": b["pair"]}))[1])
    check(w.get("state") == "paired" and w.get("id") == rev["id"],
          "pair/wait after an invited pairing: %r" % w)
    # §3.2's note: once, then gone.
    check(P.v("inote")[1] == "TAKEN Kitchen phone", "the glass note did not come up")
    check(P.v("inote")[1] == "NONE", "the glass note stayed up after being taken")
    # and the blob never saw any of it: mint, save, read the bytes back.
    iv2 = bytes.fromhex("d1d2d3d4d5d6d7d8d9dadbdcdddedfe0")
    st, j2 = _imint(iv2)
    P.v("save")
    blob = P.v("blob", "w")[2]
    check(iv2[:8].hex() not in blob and iv2.hex() not in blob and st == "200",
          "the invite reached the blob after all")
    check(P.v("iwait", 0, 1, T0 + 31000,
              hx(('{"id":"%s"}' % j2["id"]).encode()))[0] == "200",
          "the live invite went missing after a save")
    # §2.1's owner rule from the other side: another caller's wait on this invite learns nothing.
    st, s1 = _iwait(caller=1, invite_id=j2["id"], ms=T0 + 31000)
    check(st == "410", "a caller waited on an invite that is not its own: %s %s" % (st, s1))
    # §2.1's cancel: this caller's live invite, said once, and dead from that moment.
    st, s1 = _icancel(invite_id=j2["id"], ms=T0 + 40000)
    check(st == "200" and json.loads(s1) == {"state": "cancelled"}, "the cancel: %s %s" % (st, s1))
    check(P.v("ist")[1] == "none", "the cancelled invite stayed up")
    st, s1 = _icancel(invite_id=j2["id"], ms=T0 + 40100)
    check(st == "410", "the cancel answered twice: %s %s" % (st, s1))
    st, s1 = _iwait(invite_id=j2["id"], ms=T0 + 40200)
    check(st == "410" and json.loads(s1)["code"] == "no_invite",
          "a cancelled invite is still waitable: %s %s" % (st, s1))
    # and its proof is dead with it: §2.2's order, no invite ahead of the pairing.
    st, rev, b = _ipair(iv2, o.keypair()[1])
    check(st == "410" and rev.get("code") == "no_invite",
          "a cancelled invite still paired: %s %r" % (st, rev))
    # Two invited pairings with nobody at the glass in between: the note that is up
    # afterwards is the second pairing's name, whole, with none of the first one's
    # left behind in it. (The clock first: the pairing that just finished is still
    # remembered for 30 s, and a begin inside that window is pairing_busy.)
    P.v("clock", T0 + 60000)
    ivA = bytes.fromhex("b1b1b1b1b1b1b1b1b2b2b2b2b2b2b2b2")
    _imint(ivA)
    sA, _jA, _bA = _ipair(ivA, o.keypair()[1])
    check(sA == "200", "the note's first invited pairing: %s" % sA)
    ivB = bytes.fromhex("c3c3c3c3c3c3c3c3c4c4c4c4c4c4c4c4")
    P.v("clock", T0 + 92000)                    # the first pairing is remembered for 30 s
    _imint(ivB)
    sB, _jB, _bB = _ipair(ivB, o.keypair()[1], "Ann")
    check(sB == "200", "the note's second invited pairing: %s" % sB)
    note = P.v("inote")[1]
    check(note == "TAKEN Ann", "the second note kept the first one's name: %r" % note)
    check(P.v("inote")[1] == "NONE", "two notes came up for two pairings")


def t_invite_refusals():
    """§2.2's ladder: no invite, wrong proof, misshapen proof, full list — and what each leaves
    standing. §2.1's rule that only a person mints."""
    clean_list()
    _person()
    P.v("clock", T0 + 4000)
    iv = bytes.fromhex("a5a5a5a55a5a5a5aa3a3a3a33a3a3a3a")
    skc, pkc = o.keypair()
    # (a) a proof with no invite out: 410, and the pairing is burned with the nothing.
    st, rev, b = _ipair(iv, pkc)
    check(st == "410" and rev.get("code") == "no_invite", "a proof with no invite: %s %r" % (st, rev))
    st, s1 = P.v("wait", 1, bodj({"pair": b["pair"]}))[:2]
    check(st == "410" and json.loads(s1)["code"] == "no_pairing",
          "the burned pairing still answers wait: %s %s" % (st, s1))
    # (b) wrong proof, one honest guess per invite: 403, both machines gone.
    st, j = _imint(iv)
    _, s1 = P.v("begin", 1, bodj({"name": "Desk", "kind": "phone", "commit": o.commit(pkc)}))[:2]
    b = json.loads(s1)
    st, s2 = P.v("reveal", 1, bodj({"pair": b["pair"], "pub": hx(pkc),
                                   "proof": bytes(32).hex()}))[:2]
    check(st == "403" and json.loads(s2)["code"] == "bad_proof",
          "an HMAC of the wrong key: %s %s" % (st, s2))
    check(P.v("wait", 1, bodj({"pair": b["pair"]}))[0] == "410",
          "the pairing survived a bad proof")
    st, s2 = _iwait(invite_id=j["id"], ms=T0 + 4000)
    check(st == "410" and json.loads(s2)["code"] == "no_invite",
          "a bad proof left the invite redeemable — one guess only, §2.2")
    # (c) a misshapen proof is this route's bad request, and nothing is burned: the same
    # pairing still takes the ordinary (proofless) reveal, and the invite is none the worse.
    _, s1 = P.v("begin", 1, bodj({"name": "Desk", "kind": "phone", "commit": o.commit(pkc)}))[:2]
    b = json.loads(s1)
    st, j = _imint(iv)
    st, s2 = P.v("reveal", 1, bodj({"pair": b["pair"], "pub": hx(pkc), "proof": "00112233"}))[:2]
    check(st == "400" and json.loads(s2)["code"] == "bad_request",
          "a short proof is not a bad request: %s %s" % (st, s2))
    st, s2 = P.v("reveal", 1, bodj({"pair": b["pair"], "pub": hx(pkc)}))[:2]
    check(st == "200" and json.loads(s2) == {"state": "confirm"},
          "the pairing did not survive a misshapen proof intact: %s %s" % (st, s2))
    check(_iwait(invite_id=j["id"], ms=T0 + 4000)[0] == "200",
          "a misshapen proof burned the invite")
    # (d) that proofless reveal under a live invite was still plain K2, and the pairing
    # finishes on the glass exactly as §3 of K2 has it.
    P.v("ans", "yes", T0 + 9000)
    w = json.loads(P.v("wait", 1, bodj({"pair": b["pair"]}))[1])
    check(w.get("state") == "paired", "the ordinary glass pairing broke: %r" % w)
    check(_iwait(invite_id=j["id"], ms=T0 + 10000)[0] == "200",
          "the glass's own answer dropped a route invite it does not own")
    # (e) a full list: K2's begin already says full, before any of the invite's business — and
    # the invite lives to pair the caller who gets a slot.
    P.v("clock", T0 + 40000)             # the paired answer ages out of the pairing's own state
    for i in range(1, 8):
        P.v("setc", i, "%016x" % (0xf0000 + i), "Fill-%d" % i, "key", 1, 16,
            hx(bytes([i + 0x20] * 32)), EPOCH, 0)
    _, s1 = P.v("begin", 1, bodj({"name": "Kitchen phone", "kind": "phone",
                                 "commit": o.commit(pkc)}))[:2]
    check(json.loads(s1).get("code") == "full", "begin did not stop an invited pairing on a full list: %s" % s1[:60])
    check(_iwait(invite_id=j["id"], ms=T0 + 40000)[0] == "200", "full burned the invite")
    check(P.v("rmidx", 7)[1] == "1", "the filler would not come off")
    st, rev, b = _ipair(iv, pkc)
    check(st == "200" and rev.get("state") == "paired",
          "the freed list would not take the invited caller: %s %r" % (st, rev))
    # (f) the same refusal at the reveal itself, for the list that filled up while the pairing was
    # already in flight: §2.2 has full before the proof, so even a wrong proof under a full list is
    # full, and the invite lives to be redeemed by whoever frees a slot.
    clean_list()
    _person()
    P.v("clock", T0 + 80000)
    st, j = _imint(iv)
    _, s1 = P.v("begin", 1, bodj({"name": "Kitchen phone", "kind": "phone",
                                 "commit": o.commit(pkc)}))[:2]
    b = json.loads(s1)
    for i in range(1, 8):
        P.v("setc", i, "%016x" % (0xe0000 + i), "FillB-%d" % i, "key", 1, 16,
            hx(bytes([i + 0x40] * 32)), EPOCH, 0)
    st, s2 = P.v("reveal", 1, bodj({"pair": b["pair"], "pub": hx(pkc),
                                   "proof": bytes(32).hex()}))[:2]
    check(st == "409" and json.loads(s2)["code"] == "full",
          "a wrong proof under a full list is not full first: %s %s" % (st, s2))
    check(P.v("ist")[1] == "route", "the full refusal burned the invite")
    check(P.v("rmidx", 7)[1] == "1", "the filler would not come off")
    st, rev, _b = _ipair(iv, pkc)
    check(st == "200" and rev.get("state") == "paired",
          "the freed list would not take the invited reveal: %s %r" % (st, rev))
    # §2.1: not every caller may mint — a rotating key may not, and a slot the list does not have
    # is nobody at all.
    P.v("rmidx", 6)
    P.v("setc", 6, ROWS["key"][0], "Kettle", "key", 1, 31, hx(ROWS["key"][1]), EPOCH, 0)
    check(_imint(None, person=6)[0] == "403", "a key minted an invite")
    P.v("rmidx", 5)
    check(_imint(None, person=5)[0] == "403", "a caller the list does not have minted an invite")
    # and the mint's own body rules: only the empty object, JSON only.
    check(_imint(None, person=0, body=b'{"name":"x"}')[0] == "400", "a body that is not {} minted")
    check(_imint(None, person=0, body=b"")[0] == "400", "a bodyless mint got through")
    check(_imint(None, person=0, nonce="z1887766554433221100ffeeddccbbaa")[0] == "400",
          "a nonce that is not hex minted anyway")
    check(P.v("ist")[1] == "used", "a refused mint changed what the last good mint left up")
    # §2.3's body: wait and cancel name the invite they mean, and a well-formed id that is not
    # this invite's does not touch it — from the right caller, in either direction.
    st, j2 = _imint(bytes.fromhex("b6b6b6b6b6b6b6b6b6b6b6b6b6b6b6b6"))
    check(st == "200" and P.v("ist")[1] == "route", "no invite out to test the id with")
    wrong = "%016x" % (int(j2["id"], 16) ^ 0xFFFF)
    check(_iwait(invite_id=wrong, ms=T0 + 81000)[0] == "410",
          "a wait naming another invite answered")
    check(_icancel(invite_id=wrong, ms=T0 + 81000)[0] == "410",
          "a cancel naming another invite answered")
    check(P.v("ist")[1] == "route", "an id that is not the invite's cancelled it")
    check(_iwait(invite_id=j2["id"], ms=T0 + 81000)[0] == "200",
          "the right id does not wait on the minted invite")
    check(_icancel(invite_id=j2["id"], ms=T0 + 81000)[0] == "200",
          "the right id does not cancel the minted invite")
    check(P.v("ist")[1] == "none", "the cancel did not cancel")
    # the class the routes were registered under, and who the door lets near them.
    check(P.v("rclass", "/api/v1/pair/invite", "POST")[1] == "pairadmin" and
          P.v("rclass", "/api/v1/pair/invite/wait", "POST")[1] == "pairadmin" and
          P.v("rclass", "/api/v1/pair/invite/cancel", "POST")[1] == "pairadmin",
          "the invite routes are not PAIRADMIN")
    v = gate("POST", "/api/v1/pair/invite", body=b"{}")
    check(v.status == 401 and v.code == "unpaired", "an unsigned invite mint: %r" % v)
    v = gate("POST", "/api/v1/pair/invite", body=b"{}", cid=ROWS["key"][0], secret=ROWS["key"][1])
    check(v.status == 403 and v.code == "forbidden", "a key reached the invite door: %r" % v)
    # §2.1's kind rule, at the core: every paired person may mint — the settings page's own
    # manager included, since Orb Manager's hosted page mints through the hub's pairing, which
    # is a manager — and a key may not. The door's own class rule (§6) is next, through the gate.
    P.v("setc", 5, ROWS["sdk"][0], "Page", "manager", 1, 31, hx(ROWS["sdk"][1]), EPOCH, 0)
    st, _ = _imint(None, person=5)
    check(st == "200", "the settings page's own manager could not mint an invite: %s" % st)
    check(P.v("rmidx", 5)[1] == "1" and P.v("ist")[1] == "none",
          "a manager's invite outlived the manager")
    # A person with the pair scope gets through the door, and the door arms the mint's body;
    # and that nonce may not come back: the replay rule is the door's, not the mint's.
    v = gate("POST", "/api/v1/pair/invite", body=b"{}", cid=MGR_ID,
             secret=MGR_SEC, nonce="aa11bb22cc33dd44ee55ff0011223344")
    check(v.status == 0 and v.armed, "the phone's mint through the door: %r" % v)
    v = gate("POST", "/api/v1/pair/invite", body=b"{}", cid=MGR_ID,
             secret=MGR_SEC, nonce="aa11bb22cc33dd44ee55ff0011223344")
    check(v.status == 401 and v.code == "replayed", "a replayed mint went through: %r" % v)


def t_invite_window():
    """§2.1's 120 s, §3 step 4's 30 s of used receipt, and the owner rule underneath both."""
    clean_list()
    _person()
    iv = bytes.fromhex("55555555666666667777777788888888")
    P.v("clock", T0 + 1000)
    st, j = _imint(iv)
    check(st == "200", "mint at the window's opening: %s" % st)
    P.v("clock", T0 + 120999)
    check(P.v("ist")[1] == "route" and _iwait(invite_id=j["id"], ms=T0 + 120999)[0] == "200",
          "the invite died a second inside its 120 s")
    st, rev, b = _ipair(iv, o.keypair()[1])
    check(st == "200" and rev.get("state") == "paired", "the last-second redeem: %s %r" % (st, rev))
    check(json.loads(_iwait(invite_id=j["id"], ms=T0 + 150999)[1]).get("state") == "used",
          "the used receipt did not last §3 step 4's 30 s")
    check(_iwait(invite_id=j["id"], ms=T0 + 151001)[0] == "410",
          "the used receipt outlasted its 30 s")
    # the other shape of it: a live invite that simply ages out.
    P.v("clock", T0 + 200000)
    iv2 = bytes.fromhex("9999aaaa555566667777888811112222")
    st, j2 = _imint(iv2)
    check(st == "200", "a mint after the last window: %s" % st)
    P.v("clock", T0 + 320001)                     # one second past the 120 s
    check(_iwait(invite_id=j2["id"], ms=T0 + 320001)[0] == "410" and P.v("ist")[1] == "none",
          "a 120 s-old invite is still alive")
    st, rev, b = _ipair(iv2, o.keypair()[1])
    check(st == "410" and rev.get("code") == "no_invite",
          "revealing the aged-out invite: %s %r" % (st, rev))
    # §2.1's owner rule: removing the minter removes what it minted.
    P.v("clock", T0 + 321000)
    iv3 = bytes.fromhex("deadbeefcafebabe0123456789abcdef")
    _imint(iv3)
    check(P.v("ist")[1] == "route", "the third mint did not come up live")
    check(P.v("rmidx", 0)[1] == "1", "the minter cannot be removed")
    check(P.v("ist")[1] == "none", "the removed caller's invite lived on")
    st, s1 = _iwait(invite_id=iv3[:8].hex(), ms=T0 + 321000)
    check(st == "403", "wait answered for a dead caller's invite: %s %s" % (st, s1))
    # an owner-change purge takes it too, and so does the factory reset.
    clean_list()
    _person()
    P.v("clock", T0 + 400000)
    _imint(bytes.fromhex("f0f1f2f3f4f5f6f7f8f9fafbfcfdfeff"))
    P.v("cepoch", 0, EPOCH + 1)
    P.v("purge")
    check(P.v("ist")[1] == "none", "the invite outlived the owner epoch")
    clean_list()
    _person()
    P.v("clock", T0 + 400001)
    _imint(bytes.fromhex("f0f1f2f3f4f5f6f7f8f9fafbfcfdfeff"))
    check(P.v("ist")[1] == "route", "no invite out to test the clear with")
    check(P.v("clear")[1] == "0", "the factory clear left callers behind")
    check(P.v("ist")[1] == "none", "the invite outlived a factory reset")


def t_invite_glass():
    """§2.3 and §3.2: the glass's own invite, one at a time everywhere, and the note."""
    clean_list()
    _person()
    P.v("clock", T0 + 2000)
    check(P.v("ist")[1] == "none" and P.v("igll")[1] == "0",
          "something is up with nothing minted")
    iv = bytes.fromhex("c0c0c0c0c0c0c0c0c1c1c1c1c1c1c1c1")
    P.v("push", iv[:8].hex() + iv.hex())
    check(P.v("igl", T0 + 2000)[1] == iv.hex(), "the glass drew an invite from anywhere but the queue")
    check(P.v("ist")[1] == "glass" and P.v("igll")[1] == "1", "a glass invite is not live")
    # the picture is the invite: the same bytes off the queue paint the same picture
    P.v("push", iv[:8].hex() + iv.hex())
    check(P.v("igl", T0 + 2100)[1] == iv.hex(), "the glass paints twice with two different paints")
    # §2.3: it is nobody's, so no route caller may wait or cancel it — and a refused cancel
    # leaves the picture up.
    st, s1 = _iwait(invite_id=iv[:8].hex(), ms=T0 + 2200)
    check(st == "410", "a route wait reached the glass's invite: %s %s" % (st, s1))
    st, s1 = _icancel(invite_id=iv[:8].hex(), ms=T0 + 2200)
    check(st == "410", "a route cancel reached the glass's invite: %s %s" % (st, s1))
    check(P.v("igll")[1] == "1", "a refused cancel took the glass's invite down")
    P.v("iglc")                                  # the settings page's own cancel
    check(P.v("ist")[1] == "none" and P.v("igll")[1] == "0", "the page cancel did not take it down")
    # a route invite replaces the glass's, and vice versa: one at a time, whoever minted.
    st, j = _imint(iv)
    check(st == "200" and P.v("ist")[1] == "route" and P.v("igll")[1] == "0",
          "the glass lost its route invite")
    P.v("iglc")                                  # the button's cancel, at a caller's invite
    check(P.v("ist")[1] == "route" and P.v("igll")[1] == "0",
          "the settings page's cancel took down a caller's invite")
    iv2 = bytes.fromhex("c2c2c2c2c2c2c2c2c3c3c3c3c3c3c3c3")
    P.v("push", iv2[:8].hex() + iv2.hex())
    check(P.v("igl", T0 + 2300)[1] == iv2.hex() and
          _iwait(invite_id=j["id"], ms=T0 + 2300)[0] == "410",
          "a glass mint left the route invite live")
    st, j2 = _imint(iv2)
    check(st == "200" and j2["id"] == iv2[:8].hex() and P.v("ist")[1] == "route",
          "the route came back after the glass")
    # The pairing's glass and the invite's glass are different paintings: a
    # pairing in flight neither eats the invite nor is eaten by it. A reveal
    # under a live invite still makes its own caller, under an id that is not
    # the invite's and not the pairing's.
    skc, pkc = o.keypair()
    st2, j2, b2 = _ipair(iv2, pkc, "Desk")
    check(P.v("ist")[1] == "used", "a pairing ate the invite off the glass")
    check(st2 == "200" and j2.get("state") == "paired",
          "a reveal with a route invite live: %s %s" % (st2, j2))
    check(j2.get("id") not in (iv2[:8].hex(), b2["pair"]),
          "the invite's id, the pairing's id and the new caller's id are not three ids")


# <<INVITE-TESTS>>
TESTS = [t_vectors, t_invite_flow, t_invite_refusals, t_invite_window, t_invite_glass, t_host, t_host, t_portal, t_sdwipe, t_rights, t_keys, t_time_and_nonce, t_replay_store, t_glass_gate, t_body, t_pair, t_pair_device,
         t_pair_refusals, t_paired, t_control, t_slow_down, t_cable, t_blob, t_owner_epoch,
         t_reset_card, t_reset_knob, t_reset_polls, t_factory_reset, t_one_card,
         t_vocab, t_may, t_boot, t_page_sessions, t_page_lifecycle, t_page_target, t_page_cases,
         t_page_lint]


def t_keys_off():
    """v1.9.8 (owner, 2026-11-28): built as the firmware ships it, no ORB_AUTH_KEYS define, the
    orb does not answer to API keys at all — no key is minted, and neither a signed key nor a
    bearer token opens anything, each with keys_off — while a person, a pairing and the paired
    list are as they were. The suite's own driver (keys on) covers today's behaviour above."""
    global P
    on = P
    P = Pipe(compile_cc(out="orb_auth_keys_off", keys=False))
    try:
        clean_list()
        for ty, sc in [("signed", ["read"]), ("bearer", ["control"])]:
            st, s1 = P.v("keys", 0, 1, hx(NONCE), bodj({"name": "K", "type": ty, "scopes": sc}))[:2]
            j = json.loads(s1) if s1.startswith("{") else {}
            check(st == "403" and j.get("code") == "keys_off" and
                  j.get("error") == "API keys are not available on this orb",
                  "keys off: a %s key was minted or refused otherwise: %s %s" % (ty, st, s1))
        # a key on the list (as a later switch-on would find it) opens nothing, signed or bearer
        P.v("setc", 2, KEY_ID, "Kettle", "key", 1, 31, hx(bytes([3] * 32)), EPOCH, 0)
        P.v("setc", 3, "7777777788888888", "Remote", "key", 2, 16, hx(bytes([4] * 32)), EPOCH, 0)
        v = gate("GET", "/api/v1/config", cid=KEY_ID, secret=bytes([3] * 32))
        check(v.status == 403 and v.code == "keys_off", "keys off: a signed key read: %r" % v)
        tok = o.bearer_header("7777777788888888", bytes([4] * 32))
        v = gate("POST", "/api/v1/control/knob", body=b'{"press":true}', auth=tok)
        check(v.status == 403 and v.code == "keys_off" and not v.bearer,
              "keys off: a bearer key reached control: %r" % v)
        v = gate("POST", "/api/v1/control/knob", body=b'{"press":true}',
                 auth="Bearer orbk_zzzzzzzzzzzzzzzz_" + "0" * 64)
        check(v.status == 403 and v.code == "keys_off", "keys off: a malformed bearer token: %r" % v)
        # people are unchanged: the manager signs, a phone pairs
        check(gate("GET", "/api/v1/config", cid=MGR_ID, secret=MGR_SEC).status == 0,
              "keys off: the manager could not read")
        _, _, _, begin, rev = pair("Phone-Off")
        check("pair" in begin and rev.get("state") == "confirm", "keys off: a phone could not pair: %r %r" % (begin, rev))
        check(P.v("statusof", "keys_off")[1] == "403", "keys_off is not a 403")
    finally:
        P.close()
        P = on


def run_all():
    global P
    exe = compile_cc()
    P = Pipe(exe)
    try:
        for t in TESTS:
            before = CHECKS[0]
            t()
            print("  %-16s %3d checks" % (t.__name__, CHECKS[0] - before), flush=True)
        before = CHECKS[0]
        t_keys_off()
        print("  %-16s %3d checks" % ("t_keys_off", CHECKS[0] - before), flush=True)
    finally:
        P.close()
        P = None


# ------------------------------------------------------------------ mutations
# Each weakens one security decision in orb_auth.c. Every one must be caught by
# the tests above: an anchor that no longer matches is itself a failure, so this
# table cannot rot quietly.
MUTATIONS = [
    # BF §12: the owner epoch
    ("BF12 a signed caller of another epoch passes",
     '    if (a->callers[i].epoch != a->epoch) return refuse(v, 401, "paired_before_owner_change");\n    /* 10.',
     '    /* 10.'),
    ("BF12 a bearer key of another epoch passes",
     '        if (a->callers[i].epoch != a->epoch) return refuse(v, 401, "paired_before_owner_change");\n        if (v->cls != ORB_AUTH_CONTROL)',
     '        if (v->cls != ORB_AUTH_CONTROL)'),
    ("BF12 the epoch checked before the signature (a stranger learns it)",
     '    sign_of(a->callers[i].secret, r->method_str',
     '    if (a->callers[i].epoch != a->epoch) return refuse(v, 401, "paired_before_owner_change");\n    sign_of(a->callers[i].secret, r->method_str'),
    ("BF12 an old owner's page session lives on",
     '    if (i < 0 || a->callers[i].epoch != a->epoch) return false;   /* BF §12: an old owner\'s page */',
     '    if (i < 0) return false;'),
    ("BF12 a new pairing is not of the current epoch",
     '    c->epoch = a->epoch;              /* BF §12: paired under the owner the orb has right now */\n', ''),
    ("BF12 the purge keeps the old owner's callers",
     '        if (!c->used || c->epoch == a->epoch) continue;', '        if (!c->used || c->epoch != a->epoch) continue;'),
    ("BF12 the purge leaves the pages open",
     '        sess_wipe_caller(a, c->id);                /* its open pages */\n', ''),
    ("BF12 the purge is never written",
     '    if (gone) {\n        a->ncallers = count_callers(a);\n        a->dirty = 1;\n    }',
     '    if (gone) {\n        a->ncallers = count_callers(a);\n    }'),
    ("BF12 the blob drops the epoch", '        put32(r + BLOB_EPOCH, c->epoch);\n', ''),
    ("BF12 the reader forgets the epoch", '        c->epoch = rec == BLOB_REC ? get32(r + BLOB_EPOCH) : 0;', '        c->epoch = 0;'),
    ("BF12 a v1.9.0 list no longer loads", "(in[0] != BLOB_VERSION && in[0] != 1)", "in[0] != BLOB_VERSION"),
    ("the set-up doors open outside a setup boot (sdw)",
     '(v->cls == ORB_AUTH_WIFI_SETUP && r->setup_boot)) { v->status = 0; return; }',
     '(v->cls == ORB_AUTH_WIFI_SETUP)) { v->status = 0; return; }'),
    ("the erase door leaves the route table (sdw)",
     '    { "/api/v1/setup/sdwipe",      ORB_AUTH_M_POST, ORB_AUTH_WIFI_SETUP },',
     '    { "/api/v1/setup/sdwipe",      ORB_AUTH_M_POST, ORB_AUTH_OPEN },'),
    ("the Host check is skipped",
     '    if (v->cls != ORB_AUTH_CAPTIVE &&\n'
     '        !orb_auth_host_ok(r->host, r->sta_ip, r->ap_ip, r->mdns_host, r->port))\n'
     '        return refuse(v, 421, "wrong_host");',
     '    if (0)\n        return refuse(v, 421, "wrong_host");'),
    ("the portal answers outside a setup boot",
     '    if (r->setup_boot && r->method == ORB_AUTH_M_GET &&',
     '    if (r->method == ORB_AUTH_M_GET &&'),
    ("the portal answers a POST",
     '    if (r->setup_boot && r->method == ORB_AUTH_M_GET &&',
     '    if (r->setup_boot &&'),
    ("the portal answers with no hotspot",
     '        r->ap_ip && r->ap_ip[0] && r->host && r->host[0] &&',
     '        r->host && r->host[0] &&'),
    ("the route table stops refusing the unknown",
     '    if (v->cls == ORB_AUTH_NEVER)\n'
     '        return refuse(v, 403, "forbidden");',
     '    if (v->cls == ORB_AUTH_NEVER && 0)\n'
     '        return refuse(v, 403, "forbidden");'),
    ("a bearer token is not looked up, only shaped",
     '        i = find_id(a, bid);\n'
     '        if (i < 0 || a->callers[i].kind != ORB_KIND_KEY || a->callers[i].type != ORB_KEY_BEARER ||\n'
     '            !orb_ct_eq(a->callers[i].secret, bsec, 32)) return refuse(v, 401, "unpaired");',
     '        i = find_id(a, bid);\n'
     '        if (i < 0 || a->callers[i].kind != ORB_KIND_KEY || a->callers[i].type != ORB_KEY_BEARER)\n'
     '            return refuse(v, 401, "unpaired");'),
    ("a bearer key may reach any class",
     '        if (v->cls != ORB_AUTH_CONTROL) return refuse(v, 403, "forbidden");',
     '        if (0) return refuse(v, 403, "forbidden");'),
    ("the boot id is not compared",
     '    if (!hex_field(r->boot, boot, 16) || !orb_ct_eq(boot, a->boot, 16))\n'
     '        return refuse(v, 401, "stale_boot");',
     '    if (!hex_field(r->boot, boot, 16))\n        return refuse(v, 401, "stale_boot");'),
    ("the time window is a hundred times too wide",
     '        if (d > (int64_t)ORB_AUTH_WINDOW_S) return refuse(v, 401, "stale_time");',
     '        if (d > (int64_t)ORB_AUTH_WINDOW_S * 100) return refuse(v, 401, "stale_time");'),
    ("the signature comparison always matches",
     '    if (!orb_ct_eq(got, sig, 32)) return refuse(v, 401, "bad_signature");',
     '    if (0) return refuse(v, 401, "bad_signature");'),
    ("the rights check is skipped",
     '    if (!orb_auth_may(&a->callers[i], v->cls)) return refuse(v, 403, "forbidden");',
     '    if (0) return refuse(v, 403, "forbidden");'),
    ("a replayed nonce gets through",
     '        if (nonce_live(rp, k, now) && memcmp(rp->e[k].n, nce, 16) == 0) return "replayed";',
     '        if (0 && memcmp(rp->e[k].n, nce, 16) == 0) return "replayed";'),
    ("a replay leaves the nonce store alone",
     '    rp->e[slot].t = t;', '    rp->e[slot].t = 0;'),
    ("F18: the OTA door stays open under a card",
     '    "/api/v1/ota",               /* firmware over Wi-Fi: refused before a byte is staged */',
     ''),
    ("F18: a read is closed by a card",
     '    if (!target || method != ORB_AUTH_M_POST) return false;',
     '    (void)method;\n    if (!target) return false;'),
    ("F18: the stem echoes any byte",
     "                      c == '-' || c == '_' || c == '.')) { k = 0; break; }",
     "                      c == '-' || c == '_' || c == '.' || c == '\"')) { k = 0; break; }"),
    ("F17: the floor is not checked, so an evicted nonce replays",
     '    if (t <= rp->floor) return "replayed";', '    if (0) return "replayed";'),
    ("F17: eviction does not raise the floor",
     '        rp->floor = rp->e[old].t;', '        (void)0;'),
    ("F17: a full store refuses instead of evicting (the 96-slot behaviour)",
     '        if (rp->e[old].t >= t) return "busy";', '        return "busy";'),
    ("F17: one store for the whole orb again",
     '    orb_replay_t *rp = &a->replay[i];', '    orb_replay_t *rp = &a->replay[0];'),
    ("F17: a reused caller slot keeps the old caller's floor",
     '    if (memcmp(rp->id, a->callers[i].id, 8) != 0) {     /* a new caller in this slot */',
     '    if (0) {'),
    ("the body guard never fails",
     '        if (!orb_ct_eq(got, b->want, 32)) b->bad = true;', '        (void) got;'),
    ("the eight-caller cap is not enforced at the doors",
     '    if (count_callers(a) >= ORB_AUTH_MAX_CALLERS) return deny(a, now, "full", out, cap);',
     '    if (0) return deny(a, now, "full", out, cap);'),
    ("the reveal does not check the key against the commitment",
     '    if (!orb_ct_eq(h, a->p_commit, sizeof h)) {           /* the key is not the one committed */',
     '    if (0) {                                              /* the key is not the one committed */'),
    ("a key may mint a scope its creator does not hold",
     '        if ((unsigned)(a->callers[creator].scopes & bit) != (unsigned)bit)',
     '        if (0)'),
    ("a bearer key may mint any scopes",
     '    if (type == ORB_KEY_BEARER && got != ORB_SCOPE_CONTROL)',
     '    if (0 && type == ORB_KEY_BEARER && got != ORB_SCOPE_CONTROL)'),
    ("the wrap does not mix in the creator's secret",
     '        orb_sha256_update(&c, a->callers[creator].secret, 32);',
     '        orb_sha256_update(&c, g_zero32, 32);'),
    ("the wrap does not mix in this request's nonce",
     '        orb_sha256_update(&c, (const uint8_t *)nonce_hex, 32);',
     '        orb_sha256_update(&c, g_zero32, 32);'),
    ("the saved table's hash is not checked",
     '    if (!orb_ct_eq(dig, in + n - 32, 32)) goto bad;', '    if (0) goto bad;'),
    ("a table with a bad record count is accepted",
     '    if (used != in[1]) goto bad;', '    if (0) goto bad;'),
    ("a key with scopes outside the five is accepted",
     '            if (scopes == 0 || (scopes & (uint8_t)~0x1Fu) != 0) goto bad;', '            if (0) goto bad;'),
    ("a control bucket that never runs dry",
     '    if (a->k_tok == 0) return false;', '    if (0) return false;'),
    ("the knob's turn range is unbounded",
     '        if (!(v >= -10.0 && v <= 10.0) || v == 0.0 || v != (double)(int32_t)v)',
     '        if (0)'),
    ("a non-JSON body is accepted on a body route",
     '    if (!json_ct) return "json_only";', '    if (!json_ct && 0) return "json_only";'),
    ("a body of any size is accepted",
     '    if (n > ORB_AUTH_BODY_MAX) return "too_large";', '    if (0) return "too_large";'),
    ("a pairing on the glass survives a factory reset",
     '    pair_drop(a);\n    reset_drop(a);                /* K2b §3.2: the card goes with the '
     'list */\n    a->dirty = 1;             /* the blob has to be rewritten empty, or it comes '
     'back */',
     '    reset_drop(a);                /* K2b §3.2: the card goes with the list */\n'
     '    a->dirty = 1;             /* the blob has to be rewritten empty, or it comes back */'),
    ("a reset card survives a factory reset",
     '    pair_drop(a);\n    reset_drop(a);                /* K2b §3.2: the card goes with the '
     'list */\n    a->dirty = 1;             /* the blob has to be rewritten empty, or it comes '
     'back */',
     '    pair_drop(a);\n    a->dirty = 1;             /* the blob has to be rewritten empty, '
     'or it comes back */'),
    ("a reset press ignores §3.2's arm delay",
     '    if (yes && now - a->r_begin < (int64_t)ORB_AUTH_RESET_ARM_MS)',
     '    if (0 && now - a->r_begin < (int64_t)ORB_AUTH_RESET_ARM_MS)'),
    ("a confirmed reset card expires like a waiting one",
     '    if (a->r_st != ORB_RESET_WAITING) return;', '    if (0) return;'),
    ("a card outlives the caller it belongs to",
     '    if (find_id(a, a->r_cid) < 0) reset_drop(a);', '    if (0) reset_drop(a);'),
    ("a pairing begins underneath a reset card",
     '    if (a->r_st != ORB_RESET_NONE) return deny(a, now, "card_busy", out, cap);',
     '    if (0) return deny(a, now, "card_busy", out, cap);'),
    ("a reset poll does not check whose card it is",
     '    if (a->r_st == ORB_RESET_NONE || memcmp(a->r_cid, a->callers[caller].id, 8) != 0 ||\n'
     '        !orb_ct_eq(a->r_id, id, 8)) return deny(a, now, "no_reset", out, cap);',
     '    if (a->r_st == ORB_RESET_NONE ||\n'
     '        !orb_ct_eq(a->r_id, id, 8)) return deny(a, now, "no_reset", out, cap);'),
    ("a reset poll answers for any id it is handed",
     '        !orb_ct_eq(a->r_id, id, 8)) return deny(a, now, "no_reset", out, cap);',
     '        orb_ct_eq(a->r_id, id, 8)) return deny(a, now, "no_reset", out, cap);'),
    ("a key may ask for a factory reset",
     '    if (c->kind == ORB_KIND_KEY) return deny(a, now, "forbidden", out, cap);',
     '    if (0) return deny(a, now, "forbidden", out, cap);'),
    ("a key may poll a factory reset",
     '    if (a->callers[caller].kind == ORB_KIND_KEY) return deny(a, now, "forbidden", out, cap);',
     '    if (0) return deny(a, now, "forbidden", out, cap);'),
    ("a phone is not a person any more",
     '    if (c->kind == ORB_KIND_MANAGER || c->kind == ORB_KIND_PHONE ||\n'
     '        c->kind == ORB_KIND_SDK)',
     '    if (c->kind == ORB_KIND_MANAGER ||   /* mutate: §1 left unwritten */\n'
     '        c->kind == ORB_KIND_SDK)'),
    ("the pairing secret does not mix in the caller's key",
     '    pair_secret(a->p_shared, a->p_pkc, a->p_pko, sec);',
     '    pair_secret(a->p_shared, a->p_pko, a->p_pko, sec);'),
    ("ki-1: a pairing begins underneath K1's confirm card",
     '    if (a->ext_card) return deny(a, now, "card_busy", out, cap);   /* ki-1: K1\'s confirm '
     'card */',
     '    if (0) return deny(a, now, "card_busy", out, cap);'),
    ("ki-1: a factory reset is requested underneath K1's confirm card",
     '    if (a->r_st != ORB_RESET_NONE || a->p_st == P_BEGIN || a->p_st == P_CONFIRM || '
     'a->ext_card)\n',
     '    if (a->r_st != ORB_RESET_NONE || a->p_st == P_BEGIN || a->p_st == P_CONFIRM)\n'),
    ("ki-1: the held question forgets an unrevealed pairing",
     '    return a->r_st != ORB_RESET_NONE || a->p_st == P_BEGIN || a->p_st == P_CONFIRM;',
     '    return a->r_st != ORB_RESET_NONE || a->p_st == P_CONFIRM;'),
    ("ki-1: the held question only sees a waiting reset card",
     '    return a->r_st != ORB_RESET_NONE || a->p_st == P_BEGIN || a->p_st == P_CONFIRM;',
     '    return a->r_st == ORB_RESET_WAITING || a->p_st == P_BEGIN || a->p_st == P_CONFIRM;'),
    ("ki-1: the held question does not prune before answering",
     '    pair_prune(a, now);                     /* the same pruning the two request functions '
     'do, */\n    reset_prune(a, now);                    /* so an expired card is not held by a '
     'stale clock */',
     '    (void)now;'),
    # page-auth-design §6: the page sessions' mutants.
    ("page: the peer is not compared",
     '        if (m && s->used && strcmp(s->slug, slug) == 0 && memcmp(s->peer, peer, 16) == 0)',
     '        (void)peer;\n        if (m && s->used && strcmp(s->slug, slug) == 0)'),
    ("page: the slug is not compared",
     '        if (m && s->used && strcmp(s->slug, slug) == 0 && memcmp(s->peer, peer, 16) == 0)',
     '        (void)slug;\n        if (m && s->used && memcmp(s->peer, peer, 16) == 0)'),
    ("page: find_id is skipped at check time",
     '    const int i = s->used ? find_id(a, s->caller) : -1;\n    if (i < 0 || a->callers[i].epoch != a->epoch) return false;   /* BF §12: an old owner\'s page */',
     '    (void)a;\n    if (!s->used) return false;'),
    ("page: the token compare exits early (memcmp)",
     '        const bool m = orb_ct_eq(s->tok, t, sizeof t);',
     '        const bool m = memcmp(s->tok, t, sizeof t) == 0;'),
    ("page: the token loop stops at the first match",
     '            hit = (int)k;\n    }\n    orb_wipe(t, sizeof t);',
     '            { hit = (int)k; break; }\n    }\n    orb_wipe(t, sizeof t);'),
    ("page: an unreadable peer is not refused at check",
     '    if (!tok || !peer_ok || !hex_field(tok, t, sizeof t)) return -1;',
     '    (void)peer_ok;\n    if (!tok || !hex_field(tok, t, sizeof t)) return -1;'),
    ("page: a session rides in the blob",
     '        memcpy(r + BLOB_NAME, c->name, sizeof c->name);',
     '        memcpy(r + BLOB_NAME, c->name, sizeof c->name);\n'
     '        r[BLOB_NAME + 34] = a->pages[i].tok[0];'),
    ("page: a session never idles out",
     '    return now - s->last_ms <= ORB_AUTH_PAGE_IDLE_MS && now - s->born_ms <= ORB_AUTH_PAGE_MAX_MS;',
     '    return now - s->born_ms <= ORB_AUTH_PAGE_MAX_MS;'),
    ("page: a session never reaches its 12 h cap",
     '    return now - s->last_ms <= ORB_AUTH_PAGE_IDLE_MS && now - s->born_ms <= ORB_AUTH_PAGE_MAX_MS;',
     '    return now - s->last_ms <= ORB_AUTH_PAGE_IDLE_MS;'),
    ("page: idle is measured off by one",
     '    return now - s->last_ms <= ORB_AUTH_PAGE_IDLE_MS && now - s->born_ms <= ORB_AUTH_PAGE_MAX_MS;',
     '    return now - s->last_ms < ORB_AUTH_PAGE_IDLE_MS && now - s->born_ms <= ORB_AUTH_PAGE_MAX_MS;'),
    ("page: an admitted request does not refresh the idle clock",
     '        a->pages[row].last_ms = now;\n        v->status = 0;\n        v->page = row;',
     '        v->status = 0;\n        v->page = row;'),
    ("page: the full table evicts the newest row",
     '                if (a->pages[k].last_ms < s->last_ms) s = &a->pages[k];',
     '                if (a->pages[k].last_ms > s->last_ms) s = &a->pages[k];'),
    ("page: the full table evicts by birth, not by use",
     '                if (a->pages[k].last_ms < s->last_ms) s = &a->pages[k];',
     '                if (a->pages[k].born_ms < s->born_ms) s = &a->pages[k];'),
    ("page: a token is read from the query",
     '    if (kind == 2 && api) row = sess_find(a, slug, r->page_tok, r->peer, r->peer_ok, now);',
     '    if (kind == 2 && api) row = sess_find(a, slug, r->page_tok ? r->page_tok : '
     '(strstr(target, "X-Orb-Page=") ? strstr(target, "X-Orb-Page=") + 11 : NULL), r->peer, '
     'r->peer_ok, now);'),
    ("page: the query is part of the path token",
     '    len = strcspn(target, "?");                       /* the query is never read (§3.3) */',
     '    len = strlen(target);'),
    ("page: an app route without a session passes",
     '    if (api) return refuse(v, 403, "page_closed");',
     '    if (0) return refuse(v, 403, "page_closed");'),
    ("page: every method on an app route is the preflight",
     '    if (api && r->method != ORB_AUTH_M_GET && r->method != ORB_AUTH_M_POST) {',
     '    if (api) {'),
    ("page: X-Orb-Page admits a page file",
     '    if (kind == 1 && !api) row = sess_find(a, slug, seg[0] ? seg : NULL, r->peer, r->peer_ok, now);',
     '    if (kind == 1 && !api) row = sess_find(a, slug, seg[0] ? seg : r->page_tok, r->peer, r->peer_ok, now);'),
    ("page: an OS pass names page row 0",
     '    v->caller = -1;\n    v->page = -1;\n    v->cls = orb_auth_route_class(target, plen, r->method);',
     '    v->caller = -1;\n    v->cls = orb_auth_route_class(target, plen, r->method);'),
    ("page: the open route is an open door",
     '    { "/api/v1/pages/open",        ORB_AUTH_M_POST, ORB_AUTH_PAGEOPEN },   /* page-auth §3.1 */',
     '    { "/api/v1/pages/open",        ORB_AUTH_M_POST, ORB_AUTH_OPEN },'),
    ("page: a key may open a page at the verb",
     '    if (c->kind == ORB_KIND_KEY)                      /* owner Q3: persons only */',
     '    if (0)'),
    ("page: the open ignores an unreadable peer",
     '    if (!peer || !peer_ok) return deny(a, now, "no_address", out, cap);       /* fail closed */',
     '    (void)peer_ok;\n    if (!peer) return deny(a, now, "no_address", out, cap);'),
    ("page: a re-open mints a new row",
     '            memcmp(x->peer, peer, 16) == 0) { s = x; break; }',
     '            memcmp(x->peer, peer, 16) == 0 && 0) { s = x; break; }'),
    ("page: a re-open from another address shares the row",
     '        if (x->used && strcmp(x->slug, slug) == 0 && memcmp(x->caller, c->id, 8) == 0 &&\n'
     '            memcmp(x->peer, peer, 16) == 0) { s = x; break; }',
     '        if (x->used && strcmp(x->slug, slug) == 0 && memcmp(x->caller, c->id, 8) == 0)'
     ' { s = x; break; }'),
    ("page: a re-open by another caller shares the row",
     '        if (x->used && strcmp(x->slug, slug) == 0 && memcmp(x->caller, c->id, 8) == 0 &&\n',
     '        if (x->used && strcmp(x->slug, slug) == 0 &&\n'),
    ("page: the open takes a bad slug",
     '    if (!page_slug_ok(slug ? slug : "", l)) return deny(a, now, "bad_request", out, cap);',
     '    if (!slug) return deny(a, now, "bad_request", out, cap);'),
    ("page: the body parser takes any slug",
     '    if (!page_slug_ok(f.s, l)) return "bad_request";\n    memcpy(slug, f.s, l + 1);',
     '    if (l >= cap) return "bad_request";\n    memcpy(slug, f.s, l + 1);'),
    ("page: remove_index leaves the caller's rows",
     '    sess_wipe_caller(a, a->callers[i].id);          /* page-auth §3.2: its pages go too */',
     ''),
    ("page: paired/remove leaves the caller's rows",
     '    sess_wipe_caller(a, id);                        /* page-auth §3.2: its pages go too */',
     ''),
    ("page: a factory reset leaves the rows",
     '    orb_wipe(a->pages, sizeof a->pages);   /* page-auth §3.2: every open page with the list */',
     ''),
    ("page: a dead row found at the look is not freed",
     '    if (!sess_live(a, &a->pages[hit], now)) { sess_drop(&a->pages[hit]); return -1; }',
     '    if (!sess_live(a, &a->pages[hit], now)) return -1;'),
    ("page: the target's slug rule takes upper case",
     "        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_')) return false;\n"
     "    }\n    return true;\n}\n\nstatic void sess_drop",
     "        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_')) return false;\n"
     "    }\n    return true;\n}\n\nstatic void sess_drop"),
    ("page: the target's path token takes upper case",
     "                          (target[k] >= 'a' && target[k] <= 'f'))) break;",
     "                          (target[k] >= 'a' && target[k] <= 'f') || (target[k] >= 'A' && target[k] <= 'F'))) break;"),
    # wm-1 §2: the one live invite and the proof that reveals it.
    ("wm-1 a wrong invite proof leaves the invite live",
     '        orb_wipe(want, sizeof want);\n        invite_drop(a);                 /* one guess per invite',
     '        orb_wipe(want, sizeof want);\n                                    /* one guess per invite'),
    ("wm-1 an invite proof is accepted when it does not match",
     '    if (!orb_ct_eq(want, proof, sizeof want)) {',
     '    if (orb_ct_eq(want, proof, sizeof want)) {'),
    ("wm-1 the invite proof is not checked over the name",
     '    orb_hmac_update(&hm, a->p_name, strlen(a->p_name));',
     '    orb_hmac_update(&hm, a->p_name, 0);'),
    ("wm-1 an invite never expires",
     'now - a->i_begin > (int64_t)ORB_AUTH_INVITE_TTL_S * 1000)',
     'now - a->i_begin > INT64_MAX)'),
    ("wm-1 a used invite never stops reading as used",
     'now - a->i_used_at > (int64_t)ORB_AUTH_PAIRED_KEEP_S * 1000)',
     'now - a->i_used_at > INT64_MAX)'),
    ("wm-1 a caller waits or cancels somebody else's invite",
     '    if (memcmp(a->i_owner, a->callers[caller].id, sizeof a->i_owner) != 0) return 0;',
     '    if (memcmp(a->i_owner, a->callers[caller].id, sizeof a->i_owner) == 0) return 0;'),
    ("wm-1 a rotating key mints an invite",
     '     * saying it here too is what makes the answer true whichever way it came. */\n'
     '    if (caller < 0 || caller >= ORB_AUTH_MAX_CALLERS || !a->callers[caller].used ||\n'
     '        a->callers[caller].kind == ORB_KIND_KEY) return deny(a, now, "forbidden", out, cap);',
     '     * saying it here too is what makes the answer true whichever way it came. */\n'
     '    if (caller < 0 || caller >= ORB_AUTH_MAX_CALLERS || !a->callers[caller].used ||\n'
     '        false) return deny(a, now, "forbidden", out, cap);'),
    ("wm-1 the settings page's own manager may not mint",
     '     * saying it here too is what makes the answer true whichever way it came. */\n'
     '    if (caller < 0 || caller >= ORB_AUTH_MAX_CALLERS || !a->callers[caller].used ||\n'
     '        a->callers[caller].kind == ORB_KIND_KEY) return deny(a, now, "forbidden", out, cap);',
     '     * saying it here too is what makes the answer true whichever way it came. */\n'
     '    if (caller < 0 || caller >= ORB_AUTH_MAX_CALLERS || !a->callers[caller].used ||\n'
     '        (a->callers[caller].kind != ORB_KIND_PHONE &&\n'
     '         a->callers[caller].kind != ORB_KIND_SDK)) return deny(a, now, "forbidden", out, cap);'),
    ("wm-1 the invite pairing's receipt names the invite instead of the caller",
     '    sb_str(&b, "{\\"state\\":\\"paired\\",\\"id\\":\\"");\n    sb_hex(&b, a->p_cid, 8);',
     '    sb_str(&b, "{\\"state\\":\\"paired\\",\\"id\\":\\"");\n    sb_hex(&b, a->i_id, 8);'),
    ("wm-1 a mint does not replace the invite that is live",
     '    invite_prune(a, now);\n    invite_drop(a);                             /* §2.1: one at a time'
     ', so what was live — the\n'
     '                                                 * glass\'s included — is dead from this moment */\n'
     '    a->rng(a->i_id, 8);\n    a->rng(inv, 16);\n    memcpy(a->i_key, inv, sizeof a->i_key);\n'
     '    memcpy(a->i_owner, a->callers[caller].id, sizeof a->i_owner);\n    a->i_glass = false;',
     '    invite_prune(a, now);\n    a->rng(a->i_id, 8);\n    a->rng(inv, 16);\n'
     '    memcpy(a->i_key, inv, sizeof a->i_key);\n'
     '    memcpy(a->i_owner, a->callers[caller].id, sizeof a->i_owner);'),
    ("wm-1 a factory reset leaves an invite live",
     '    invite_drop(a);               /* wm-design §2.3: and every invite with it, below the dirty line\n'
     '                                   * only because the two lines above it are mutation anchors. */\n',
     '                                  /* wm-design §2.3: the invite outlives the factory reset */\n'),
    ("wm-1 a full caller list is reported after the proof is checked",
     '    if (count_callers(a) >= ORB_AUTH_MAX_CALLERS) {       /* §8: the list is full, which is not the',
     '    if (0) {                                              /* §8: the list is full, which is not the'),
    ("wm-1 wait or cancel acts on an invite whose body names another id",
     '    if (memcmp(a->i_id, id, sizeof a->i_id) != 0) return 0;\n',
     '    (void) id;\n    if (0) return 0;\n'),
    ("wm-1 the note is raised with no name in it",
     '    memcpy(a->n_name, a->p_name, sizeof a->n_name);\n    a->n_up = true;',
     '    a->n_up = true;'),
    ("wm-1 a note nobody took is left behind in the next one's name",
     '    memcpy(a->n_name, a->p_name, sizeof a->n_name);',
     '    memcpy(a->n_name, a->p_name, strlen(a->p_name));'),
    ("wm-1 the wait's used answer has no name to give",
     '    memcpy(a->i_name, a->p_name, sizeof a->i_name);       /* wait gets the name it is waiting for */',
     '    (void)0;                                              /* wait gets the name it is waiting for */'),
    ("wm-1 a route invite reads to the button as a glass invite",
     '    return a->i_st == ORB_INVITE_LIVE && a->i_glass;',
     '    return a->i_st == ORB_INVITE_LIVE;'),
    ("wm-1 the mint takes a nonce of any shape at all",
     '    if (!hex_field(nonce_hex, nonce, sizeof nonce)) return deny(a, now, "bad_request", out, cap);\n'
     '    /* §2.1: any paired person',
     '    if (!a->rng && !hex_field(nonce_hex, nonce, sizeof nonce))\n'
     '        return deny(a, now, "bad_request", out, cap);\n'
     '    /* §2.1: any paired person'),
    ("wm-1 a mint whose body is not the empty object mints",
     '    if (!body_is_empty_obj(body, n)) return deny(a, now, "bad_request", out, cap);',
     '    if (body_is_empty_obj(body, n)) return deny(a, now, "bad_request", out, cap);'),
    ("wm-1 the minted reply carries the invite key itself",
     '    for (i = 0; i < 16; i++) out[i] = (uint8_t)(invite[i] ^ ks[i]);',
     '    for (i = 0; i < 16; i++) out[i] = invite[i];'),
    ("wm-1 the button's cancel takes a caller's invite too",
     "    if (a->i_glass) invite_drop(a);             /* a caller's invite is that caller's business */",
     '    invite_drop(a);                             /* a caller\'s invite is that caller\'s business */'),
    ("wm-1 removing the person who minted leaves the invite live",
     '        memcmp(a->i_owner, id, sizeof a->i_owner) == 0) invite_drop(a);',
     '        memcmp(a->i_owner, id, sizeof a->i_owner) != 0) invite_drop(a);'),
    ("wm-1 a pairing that came from an invite raises no note",
     '    a->n_up = true;',
     '    a->n_up = false;'),
]

G_ZERO = "static const uint8_t g_zero32[32];\n"
G_ZERO_AT = '#include "orb_json.h"\n'


_MUT_ORIG = ""      # orb_auth.c as it stands, read before the pool forks so workers inherit it


def _mutation_one(i):
    """One mutant, end to end, in a forked worker: build it, run the whole suite over it, and
    say whether anything noticed. The globals the suite moves (the driver's P, the failure list,
    the checks counter) are this worker's own copy of what run_all left behind — and each task
    still restores them after itself, because one worker may be handed several mutants and every
    one of them has to start level, exactly as it did in the serial loop."""
    global P
    desc, want, have = MUTATIONS[i]
    seen = _MUT_ORIG.count(want)
    if seen != 1:
        return (i, False, "stale anchor: %s (anchor seen %d times)" % (desc, seen))
    text = _MUT_ORIG.replace(want, have, 1)
    if "g_zero32" in text and "static const uint8_t g_zero32" not in text:
        # The declaration rides on this include. Without the check a moved include
        # would leave g_zero32 undeclared, the build would fail, and the except
        # below would count that as a catch for a mutant that never ran.
        if text.count(G_ZERO_AT) != 1:
            return (i, False, "stale anchor: %s (the include G_ZERO rides on is seen %d times)"
                    % (desc, text.count(G_ZERO_AT)))
        text = text.replace(G_ZERO_AT, G_ZERO_AT + G_ZERO, 1)
    try:
        exe = compile_cc(out="mut%d" % i, src=text)
    except SystemExit:
        return (i, True, "")                    # it does not even build: caught
    SRC_TEXT[0] = text                          # t_page_lint reads the mutant, not the file
    before = CHECKS[0], len(FAILURES)
    died = False
    try:
        P = Pipe(exe)
        for t in TESTS:
            t()
    except BaseException:
        died = True                             # it died mid-suite
    finally:
        if P:
            P.close()
        P = None
    SRC_TEXT[0] = None
    caught = died or len(FAILURES) > before[1]
    del FAILURES[before[1]:]
    CHECKS[0] = before[0]
    return (i, caught, "" if caught else desc)


def mutations():
    """Every named check weakened in turn — one mutant per worker, since mutants are independent
    by construction, and reported in the table's order whatever finished first. ORB_MUTATION_JOBS
    pins the width (0 leaves it to the machine, 1 means the serial loop); the knob moves no
    semantics: same table, same builds, same rule for what counts as caught."""
    global _MUT_ORIG
    with open(SRC, encoding="utf-8") as f:
        _MUT_ORIG = f.read()
    jobs = int(os.environ.get("ORB_MUTATION_JOBS") or "0") or min(8, max(1, (os.process_cpu_count() or 4) // 2))
    if jobs > 1:
        from multiprocessing import get_context
        with get_context("fork").Pool(jobs) as pool:
            results = pool.map(_mutation_one, range(len(MUTATIONS)), chunksize=1)
    else:
        results = [_mutation_one(i) for i in range(len(MUTATIONS))]
    caught, missed = 0, []
    for _i, got, note in sorted(results):
        if got:
            caught += 1
        else:
            missed.append(note)
    return caught, missed


def main():
    if "--mutations" in sys.argv:
        run_all()
        del FAILURES[:]
        caught, missed = mutations()
        for m in missed:
            print("  SURVIVED: %s" % m)
        print("mutations: %d/%d caught" % (caught, len(MUTATIONS)))
        return 1 if missed or caught < 12 else 0
    run_all()
    for f in FAILURES:
        print("FAIL: %s" % f)
    print("host_auth_test: %d/%d passed" % (CHECKS[0] - len(FAILURES), CHECKS[0]))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
