#!/usr/bin/env python3
"""host_page_test.py — gal5's page rules and bounded zip reader, compiled and pinned on the host.

main/page/orb_page_rules.c and main/page/orb_page_zip.c are the pure half of the page server
(gal5-design §3.2, §3.4, §3.5). Everything in them is a refusal that stands between a sandboxed
document written by somebody else and bytes of somebody else's card: which URI is whose page,
which path stays inside that page, which request may reach an app's routes, which offsets of a
zip may be named on the network. Nothing here is a matter of taste and no check is decorative:
the --mutations run is what shows each clause bites.

    python3 tools/host_page_test.py              # all checks, ends "0 failed"
    python3 tools/host_page_test.py --mutations  # every mutant must bite; rc 0 = all did

The two shipped .c files are compiled VERBATIM beside the driver below, which speaks a line
protocol over stdin: python holds the references — a model of the rules written from the
design's own words, the app manifest's own slug_ok lifted out of its file, and zip fixtures
built with `zipfile` and then damaged by byte surgery — and the C answers, and the two agree or
the run says so. The threat ids this suite pins are T-traversal, T-zip-lies and T-token-shape
(design §3.6); later steps add sections here: a section function plus its mutants, not a rewrite.
"""
import gzip
import io
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
import warnings
import zipfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = lambda *a: os.path.join(ROOT, *a)
RULES_C, RULES_H = P("main", "page", "orb_page_rules.c"), P("main", "page", "orb_page_rules.h")
ZIP_C, ZIP_H = P("main", "page", "orb_page_zip.c"), P("main", "page", "orb_page_zip.h")
MANIFEST_C, MANIFEST_H = P("main", "app", "orb_app_manifest.c"), P("main", "app", "orb_app_manifest.h")
CMAKE = P("main", "CMakeLists.txt")
for _p in (RULES_C, RULES_H, ZIP_C, ZIP_H, MANIFEST_C, MANIFEST_H, CMAKE):
    if not os.path.exists(_p):
        sys.exit("missing " + _p + " — the checks below have no fallback")

INC = [P("main", "page")]

SLUG_MAX = 24        # ORBAPP_SLUG_MAX / ORB_PAGE_SLUG_MAX, NUL included: 23 characters
TOKEN_LEN = 32
PATH_MAX = 90
MEMBER_MAX = 96
REST_MAX = 32
CD_MAX = 32768

fails = 0
checks = 0


def check(cond, what):
    global checks, fails
    checks += 1
    if not cond:
        fails += 1
        print("FAIL  " + what)
        if EXTRA.get("line"):
            print("      << " + EXTRA["line"][:400])


EXTRA = {}


# ---------------------------------------------------------------------------------------
# The driver: one line in, one line out. Every string crosses the pipe hex-encoded, so a
# fixture holding a space, a quote or a NUL cannot confuse either side.
# ---------------------------------------------------------------------------------------
DRIVER_A = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "orb_page_rules.h"
#include "orb_page_zip.h"

/* The design's numbers, pinned where a move stops the compile: §3.2's caps, §3.5's bounds, and
 * the two name caps agreeing across the headers that do not include each other. */
_Static_assert(ORB_PAGE_SLUG_MAX == 24u && ORB_PAGE_TOKEN_LEN == 32u &&
               ORB_PAGE_PATH_MAX == 90u && ORB_PAGE_MEMBER_MAX == 96u &&
               ORB_PAGE_REST_MAX == 32u, "design §3.2's caps");
_Static_assert(ORB_PZ_CD_MAX == 32768u && ORB_PZ_UNCOMP_MAX == (8u * 1024u * 1024u) &&
               ORB_PZ_GZ_HEAD == 10u && ORB_PZ_GZ_TAIL == 8u &&
               ORB_PZ_NAME_MAX == ORB_PAGE_MEMBER_MAX, "design §3.5's bounds, one name cap");
_Static_assert(sizeof(((orb_page_uri_t *)0)->slug) == ORB_PAGE_SLUG_MAX &&
               sizeof(((orb_page_uri_t *)0)->seg) == ORB_PAGE_TOKEN_LEN + 1 &&
               sizeof(((orb_page_uri_t *)0)->path) == ORB_PAGE_PATH_MAX + 1,
               "orb_page_uri_t's fields are the header's");
_Static_assert(sizeof(orb_pz_entry_t) == 16, "the entry is four numbers");

static int hexv(int c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

/* Hex to bytes, NUL terminated, and the length; "" and "-" both mean "no argument". */
static size_t unhex(const char *s, uint8_t *out, size_t cap)
{
    size_t n = 0;
    while (s[0] && s[1]) {
        const int a = hexv(s[0]), b = hexv(s[1]);
        if (a < 0 || b < 0) break;
        if (n + 1 < cap) out[n++] = (uint8_t)(a << 4 | b);
        s += 2;
    }
    out[n] = 0;
    return n;
}

static void outhex(const uint8_t *p, size_t n)
{
    for (size_t i = 0; i < n; i++) printf("%02x", p[i]);
}

static uint8_t a1[8192], a2[8192], a3[8192];

/* The next space-separated token. */
static char *cursor;
static char *nx(void)
{
    if (*cursor == '\0') return NULL;
    char *r = cursor;
    char *s = strchr(cursor, ' ');
    if (s) { *s = '\0'; cursor = s + 1; } else { cursor = r + strlen(r); }
    return r;
}

/* The argument a token names: "-" is the spelling of an absent header, an empty or missing
 * token the empty string, anything else hex-decoded into the caller's buffer. */
static const char *argh(char *t, uint8_t *b)
{
    if (t == NULL || t[0] == '\0') { b[0] = 0; return (const char *)b; }
    if (strcmp(t, "-") == 0) return NULL;
    unhex(t, b, 8192);
    return (const char *)b;
}

/* The zip's read callback: it counts, remembers the highest byte it ever gave, and refuses any
 * range that runs past the region — the proof that the reader never named an unchecked offset. */
#define REGION_MAX (600u * 1024u)
static uint8_t region[REGION_MAX];
static uint8_t scratch[ORB_PZ_CD_MAX];
typedef struct { uint32_t size, maxend, nreads, over; } Rd;
static Rd RD;

static int rd_cb(void *v, uint32_t off, uint8_t *dst, uint32_t n)
{
    Rd *r = (Rd *)v;
    r->nreads++;
    if ((uint64_t)off + (uint64_t)n > (uint64_t)r->size) { r->over = 1; return -1; }
    if (off + n > r->maxend) r->maxend = off + n;
    memcpy(dst, region + off, n);
    return 0;
}

/* A callback that fails on the first ask, to pin ORB_PZ_IO. */
static int rd_io(void *v, uint32_t off, uint8_t *dst, uint32_t n)
{
    (void)v; (void)off; (void)dst; (void)n;
    return -5;
}

static int load(const char *path)
{
    FILE *f = fopen(path, "rb");
    if (!f) return -1;
    const size_t n = fread(region, 1, REGION_MAX, f);
    fclose(f);
    RD.size = (uint32_t)n;
    RD.maxend = 0; RD.nreads = 0; RD.over = 0;
    return 0;
}
/*-- DRIVER-B --*/
static void put_res(orb_pz_res_t r, const orb_pz_entry_t *e, const char *why)
{
    printf("%d|%u|%u|%u|%u|%u|%u|%u|", (int)r, e->data_off, e->comp_size, e->uncomp_size,
           e->crc32, RD.nreads, RD.maxend, RD.over);
    outhex((const uint8_t *)why, strlen(why));
    putchar('\n');
}

/* path: the raw token, the file is written by python; member: hex, its name is bytes. */
static void do_zip(char *path, char *tm, orb_pz_read_fn fn, uint32_t ssz)
{
    const char *mem = argh(tm, a2);
    if (path == NULL || mem == NULL || load(path) != 0) { printf("ERR\n"); return; }
    orb_pz_entry_t e;
    const char *why = "";
    memset(scratch, 0x5A, sizeof scratch);
    const orb_pz_res_t r = orb_pz_find(fn, &RD, RD.size, scratch, ssz, mem, &e, &why);
    if (why == NULL) why = "\x01null";                    /* a refusal that named nothing */
    put_res(r, &e, why);
}

int main(void)
{
    char line[16384];
    orb_page_uri_t U;
    orb_pz_entry_t E;
    while (fgets(line, sizeof line, stdin)) {
        char *nl = strchr(line, '\n');
        if (nl) *nl = '\0';
        cursor = line;
        char *cmd = nx();
        if (cmd == NULL) continue;
        if (strcmp(cmd, "quit") == 0) break;
        if (strcmp(cmd, "slug") == 0) {
            printf("%d\n", orb_page_slug_ok(argh(nx(), a1)) ? 1 : 0);
        } else if (strcmp(cmd, "path") == 0) {
            printf("%d\n", orb_page_path_ok(argh(nx(), a1)) ? 1 : 0);
        } else if (strcmp(cmd, "rest") == 0) {
            printf("%d\n", orb_page_rest_ok(argh(nx(), a1)) ? 1 : 0);
        } else if (strcmp(cmd, "uri") == 0) {
            orb_page_parse_uri(argh(nx(), a1), &U);
            printf("%d|", (int)U.kind);
            outhex((uint8_t *)U.slug, strlen(U.slug));
            putchar('|');
            outhex((uint8_t *)U.seg, strlen(U.seg));
            putchar('|');
            outhex((uint8_t *)U.path, strlen(U.path));
            printf("|%d\n", U.path_ok ? 1 : 0);
        } else if (strcmp(cmd, "api") == 0) {
            char sl[ORB_PAGE_SLUG_MAX], rs[ORB_PAGE_REST_MAX + 1];
            const bool ok = orb_page_parse_api(argh(nx(), a1), sl, rs);
            printf("%d|", ok ? 1 : 0);
            outhex((uint8_t *)sl, strlen(sl));
            putchar('|');
            outhex((uint8_t *)rs, strlen(rs));
            putchar('\n');
        } else if (strcmp(cmd, "null") == 0) {
            printf("%d\n", orb_page_origin_is_null(argh(nx(), a1)) ? 1 : 0);
        } else if (strcmp(cmd, "gate") == 0) {
            char *t1 = nx(), *t2 = nx(), *t3 = nx();
            printf("%d\n", (int)orb_page_gate(argh(t1, a1), argh(t2, a2), argh(t3, a3)));
        } else if (strcmp(cmd, "pf") == 0) {
            char *t1 = nx(), *t2 = nx(), *t3 = nx();
            int m = -7;
            const orb_page_pf_t p = orb_page_preflight(argh(t1, a1), argh(t2, a2), argh(t3, a3),
                                                      &m);
            printf("%d %d\n", (int)p, m);
        } else if (strcmp(cmd, "tok") == 0) {
            char *t1 = nx(), *t2 = nx();
            printf("%d\n", orb_page_tok_eq(argh(t1, a1), argh(t2, a2)) ? 1 : 0);
        } else if (strcmp(cmd, "tokhex") == 0) {
            uint8_t raw[64];
            char out[ORB_PAGE_TOKEN_LEN + 1];
            char *t = nx();
            unhex(t ? t : "", raw, sizeof raw);
            orb_page_tok_hex(raw, out);
            printf("%s|%zu\n", out, strlen(out));
        } else if (strcmp(cmd, "mime") == 0) {
            const char *m = orb_page_mime(argh(nx(), a1));
            outhex((uint8_t *)m, strlen(m));
            putchar('\n');
        } else if (strcmp(cmd, "body") == 0) {
            const char *b = orb_page_gate_body((orb_page_gate_t)atoi(nx()));
            if (b == NULL) { printf("-\n"); } else { outhex((uint8_t *)b, strlen(b)); putchar('\n'); }
        } else if (strcmp(cmd, "js") == 0) {
            char *t1 = nx(), *t2 = nx(), *tcap = nx();
            const char *sl = argh(t1, a1), *tk = argh(t2, a2);
            static char out[4096];
            const size_t n = (sl == NULL || tk == NULL || tcap == NULL)
                                 ? 0 : orb_page_js(out, (size_t)atol(tcap), sl, tk);
            /* NULL here means "-" on the line: the header's own NULL case, answered 0. */
            printf("%zu|", n);
            if (n) outhex((uint8_t *)out, n);
            putchar('\n');
        } else if (strcmp(cmd, "head") == 0) {
            uint8_t h[ORB_PZ_GZ_HEAD];
            orb_pz_gzip_head(h);
            outhex(h, ORB_PZ_GZ_HEAD);
            putchar('\n');
        } else if (strcmp(cmd, "tail") == 0) {
            E.crc32 = (uint32_t)strtoul(nx(), NULL, 10);
            E.uncomp_size = (uint32_t)strtoul(nx(), NULL, 10);
            E.data_off = 0; E.comp_size = 0;
            uint8_t t2[ORB_PZ_GZ_TAIL];
            orb_pz_gzip_tail(&E, t2);
            outhex(t2, ORB_PZ_GZ_TAIL);
            putchar('\n');
        } else if (cmd[0] == 'z' && cmd[1] == 'i' && cmd[2] == 'p') {
            char *t1 = nx(), *t2 = nx();
            do_zip(t1, t2, rd_cb, ORB_PZ_CD_MAX);
        } else if (strcmp(cmd, "zsmall") == 0) {
            char *t1 = nx(), *t2 = nx();
            do_zip(t1, t2, rd_cb, ORB_PZ_CD_MAX - 1u);
        } else if (strcmp(cmd, "zbig") == 0) {
            char *t1 = nx(), *t2 = nx();
            do_zip(t1, t2, rd_cb, ORB_PZ_CD_MAX * 2u);
        } else if (strcmp(cmd, "zio") == 0) {
            char *t1 = nx(), *t2 = nx();
            do_zip(t1, t2, rd_io, ORB_PZ_CD_MAX);
        } else if (strcmp(cmd, "na") == 0) {
            const char *why = "";
            orb_pz_entry_t ent;
            memset(&ent, 1, sizeof ent);
            const int a = (int)orb_pz_find(NULL, &RD, 4096, scratch, ORB_PZ_CD_MAX, "p/i", &ent,
                                           &why);
            const int b = (int)orb_pz_find(rd_cb, &RD, 4096, NULL, ORB_PZ_CD_MAX, "p/i", &ent,
                                           &why);
            const int c = (int)orb_pz_find(rd_cb, &RD, 4096, scratch, ORB_PZ_CD_MAX, NULL, &ent,
                                           &why);
            const int d = (int)orb_pz_find(rd_cb, &RD, 4096, scratch, ORB_PZ_CD_MAX, "p/i", NULL,
                                           &why);
            const int f = (int)orb_pz_find(rd_cb, &RD, 4096, scratch, ORB_PZ_CD_MAX, "", &ent,
                                           &why);
            const int g = (int)orb_page_gate(NULL, NULL, NULL);
            printf("%d %d %d %d %d|%c|%d|%d\n", a, b, c, d, f, why[0], g,
                   (orb_page_parse_api(NULL, NULL, NULL) ? 1 : 0));
        } else {
            printf("? unknown command %s\n", cmd);
        }
        fflush(stdout);
    }
    return 0;
}
"""


# ---------------------------------------------------------------------------------------
# The corpora. Named cases first — every string the spec names — then generated ones from the
# allowed set and from all of 0x20-0x7e with slashes and dots sprinkled, each judged against the
# python model, so the rules are pinned by their clauses and not by a list of favourites.
# ---------------------------------------------------------------------------------------
def named_paths():
    return [b"", b"a.js", b"img/x.png", b"a-b_c.d.css", b"/a", b"a/", b"a//b", b"../a", b"a/../b",
            b"./a", b".env", b"a/.git/x", b"%2e%2e/a", b"a%2fb", b"a\\b", b"a b", b".", b"..",
            b"a.", b"a..b", b"A.Z", b"index.html", b"page/index.html", b"sub/dir/f.min.js",
            b"a.b.zzz", b"_", b"0", b"a=b", b"a|b", b"a;b", b"a\tb", b"a\nb", b"a\x00b",
            b"a\x7fb", b"~a", b"a~", b"a`b", b"a'b", b'a"b', b"a,b", b"a:b", b"a*b", b"a?b",
            b"a#b", b"a&b", b"a+b", b"a=b", b"a(b)", b"a[1]", b"a{1}", b"a|/b", b"//", b"///",
            b"/", b"//a", b"a//", b"a/b/", b".hidden/x", b"x/.hidden", b"x/./y", b"a. /b",
            b"\x01a", b"\x80a", b"\xff\xff", b"\x00ab", b"a\x00/b", b"a/\x00b", b"../\x00b",
     b"\x00"]


def gen_paths(rng, n, alphabet, lo, hi):
    out = []
    for _ in range(n):
        L = rng.randint(lo, hi)
        b = bytes(rng.choice(alphabet) for _ in range(L))
        if rng.random() < 0.55:                      # sprinkle slashes
            for _ in range(rng.randint(1, 3)):
                b = b[:rng.randint(0, len(b))] + b"/" + b[rng.randint(0, len(b)):]
        if rng.random() < 0.45:                      # and dots, at a start and inside
            b = b".." + b
        if rng.random() < 0.25:
            b = b + b"/."
        out.append(b[:PATH_MAX + 3])
    return out


def path_corpus():
    rng = random.Random(20261118)
    allowed = sorted(PATH_SET)
    printable = list(range(0x20, 0x7F))
    return (named_paths() + gen_paths(rng, 120, allowed, 1, 20)
            + gen_paths(rng, 90, printable, 1, 24)
            + [bytes([ord("a")] * 90), bytes([ord("a")] * 91), b"a" * 45 + b"/" + b"b" * 44])


def rest_corpus():
    rng = random.Random(4711)
    named = [b"", b"list", b"add", b"get_one", b"a-b", b"a/b", b"../a", b"a/../b", b"./a",
             b"LIST", b"a.b", b"a%2fb", b"a\\b", b"a b", b"/a", b"a/", b"a//b", b"~", b"a=b",
             b"echo", b"x" * 32, b"x" * 33, b"a" * 16 + b"/" + b"b" * 15, b"0", b"_", b"-"]
    allowed = sorted(REST_SET)
    out = named + gen_paths(rng, 70, allowed, 1, 14) + gen_paths(rng, 40, list(range(0x20, 0x7F)),
                                                                 1, 18)
    return out


def slug_corpus():
    rng = random.Random(1717)
    out = [b"", b"g", b"gallery", b"pagefix", b"a_b", b"A", b"a-b", b"a.b", b"a b", b"a%b",
           b"/", b"12345678901234567890123", b"123456789012345678901234", b"~", b"\x01",
           b"a\x00b", b"_", b"0_9azAZ", b"\x00", b"a\x00b" + b"c" * 30]
    for _ in range(30):
        L = rng.randint(1, 30)
        out.append(bytes(rng.choice(b"abcdefghijklmnopqrstuvwxyz0123456789_ABCDEFGHIJKL-.%")
                         for _ in range(L)))
    return out


def uri_corpus():
    rng = random.Random(99001)
    t = b"0123456789abcdef" * 2
    named = [b"", b"/", b"/apps", b"/apps/", b"/appsx/x", b"/APPS/gal/", b"/apps/Bad/",
             b"/apps//x", b"/apps/gal", b"/apps/gal/", b"/apps/gal/x", b"/apps/gal/x/",
             b"/apps/gallery/" + t, b"/apps/gallery/" + t + b"/",
             b"/apps/gallery/" + t + b"/index.html", b"/apps/gallery/" + t + b"/",
             b"/apps/gallery/" + t + b"/sub/page.css", b"/apps/gallery/" + t + b"/../x",
             b"/apps/gallery/" + t + b"/a/../b", b"/apps/gallery/" + t + b"/x?a=1",
             b"/apps/gallery/?x=1", b"/apps/gallery/" + t + b"/index.html?a=1&b=2",
             b"/apps/gallery/" + t[:16] + b"/x", b"/apps/gallery/ZZ" + t[:30] + b"/x",
             b"/apps/gallery/x/y/z", b"/apps/gallery/" + t + b"/" + b"a" * 90,
             b"/apps/gallery/" + t + b"/" + b"a" * 91,
             b"/apps/gallery/" + t + b"/" + b"a" * 100 + b"/b",
             b"/apps/" + b"a" * 23, b"/apps/" + b"a" * 24, b"/apps/" + b"a" * 24 + b"/x",
             b"/api/v1/apps/gallery/list", b"/settings", b"/api/v1/debug/x", b"/apps/gal/x#y",
             b"/apps/gal/ index.html", b"/apps/gallery/" + t + b"/ x"]
    for _ in range(45):
        pre = rng.choice([b"/apps/", b"/apps/", b"/api/v1/apps/", b"/", b"/ap", b"/apps"])
        seg = bytes(rng.choice(b"gallery/._%x?AZ0-") for _ in range(rng.randint(0, 18)))
        named.append(pre + t[:rng.choice([0, 32])] + seg)
    return named


# ---------------------------------------------------------------------------------------
# section_rules: the parsers, the gate, the preflight, the token, the types, the JS.
# ---------------------------------------------------------------------------------------
COUNT = {}


def section_rules(d):
    for b in path_corpus():
        want = "1" if ref_path(b) else "0"
        check(d.ask("path " + hx(b)) == want, "T-traversal: path_ok(%r) == %s" % (b, want))
    for b in rest_corpus():
        want = "1" if ref_rest(b) else "0"
        check(d.ask("rest " + hx(b)) == want, "rest_ok(%r) == %s" % (b, want))
    for b in slug_corpus():
        want = "1" if ref_slug(b) else "0"
        check(d.ask("slug " + hx(b)) == want, "slug_ok(%r) == %s" % (b, want))

    for u in uri_corpus():
        got = d.ask("uri " + hx(u)).split("|")
        k, sl, sg, pa, ok = ref_uri(u)
        want = "%d|%s|%s|%s|%d" % (k, hx(sl), hx(sg), hx(pa), 1 if ok else 0)
        check("|".join(got) == want, "parse_uri(%r) == %s" % (u, want))
    check(d.ask("uri -") == "0||||0", "parse_uri(NULL) is an empty NONE")
    check(d.ask("uri " + hx(b"/apps/" + b"a" * 40)) == "0||||0",
          "a slug over 23 bytes is NONE, not a truncation")

    for u in uri_corpus() + [b"/api/v1/apps/gallery/list", b"/api/v1/apps/gallery/list?x=1",
                             b"/api/v1/apps/gallery/", b"/api/v1/apps/gallery", b"/api/v1/apps/",
                             b"/api/v1/apps/editor", b"/api/v1/apps/settings",
                             b"/api/v1/apps/gallery/a/b/c", b"/api/v1/apps/gallery/../x",
                             b"/api/v1/apps/gallery/x/" + b"y" * 30,
                             b"/API/V1/APPS/gallery/list", b"/api/v1/apps/Bad/list",
                             b"/api/v1/apps/gallery/list#f"]:
        got = d.ask("api " + hx(u)).split("|")
        ok, sl, rs = ref_api(u)
        want = "%d|%s|%s" % (1 if ok else 0, hx(sl), hx(rs))
        check("|".join(got) == want, "parse_api(%r) == %s" % (u, want))
    check(d.ask("api -") == "0||", "parse_api(NULL) is false with both fields emptied")

    # --- Origin: the one header that tells an opaque-origin page from a real document ---
    for o in [None, b"", b"null", b"NULL", b"Null", b" null", b"\tnull\t", b"null ", b"null\t",
              b" null ", b"nul", b"nulll", b"n\bul", b"http://evil.example", b"http://192.168.1.5",
              b"https://orb.local", b"nullx", b"xnull", b"null;"] + \
             [b" " * k + b"null" for k in range(0, 4)] + [b"null" + b"\t" * k for k in range(0, 3)]:
        want = "1" if ref_null(o) else "0"
        check(d.ask("null " + hx(o)) == want, "origin_is_null(%r) == %s" % (o, want))

    COUNT["rules_names"] = checks
    # --- T-token-shape: the token's shape and the compare that must not leak it ---
    t0 = b"0123456789abcdef" * 2
    t1 = b"f" + t0[1:]
    t2 = t0[:-1] + b"e"
    cases = [(t0, t0, True), (t1, t0, False), (t2, t0, False), (t0, t1, False),
             (t0.upper(), t0, False), (t0, t0.upper(), False),
             (t0[:31], t0[:31], False), (t0 + b"0", t0 + b"0", False),
             (t0 + b"f", t0 + b"f", False), (b"g" * 32, b"g" * 32, False),
             (b"z" * 32, b"z" * 32, False), (b"\x00" * 32, b"\x00" * 32, False),
             (b"0123456789abcdef" * 2, b"0123456789abcdee" + t0[16:], False),
             (b"", b"", False), (None, t0, False), (t0, None, False), (None, None, False),
             (b"0" * 32, b"01" * 16, False), (t0, t0[:15] + b" " + t0[16:], False),
             (b"\xff" * 32, b"\xff" * 32, False)]
    for a, b, want in cases:
        got = d.ask("tok " + hx(a) + " " + hx(b))
        check(got == ("1" if want else "0"),
            "T-token-shape: tok_eq(%r, %r) == %s" % (a, b, want))
    for raw in [bytes(range(16)), b"\x00" * 16, b"\xff" * 16, b"\xa5\x5a" * 8,
                bytes([0x0f, 0xf0] * 8), bytes([0xde, 0xad, 0xbe, 0xef] * 4),
                bytes([0] * 15 + [1]), bytes([0x99] * 16)]:
        want = raw.hex()
        got = d.ask("tokhex " + raw.hex())
        check(got == want + "|32", "tok_hex(%s) is 32 lowercase digits" % want)

    # --- §3.4's gate table: every branch, and the order they stand in ---
    origins = [None, b"null", b"NULL", b"http://x", b"", b" null "]
    toks = [(t0, t0), (t0, t1), (t0, None), (None, t0), (None, None),
            (b"0123456789abcdef" * 2, b"0123456789abcdef" * 2), (t0.upper(), t0),
            (b"0" * 31, t0), (b"z" * 32, b"z" * 32), (t0 + b"0", t0)]
    for o in origins:
        for h, w in toks:
            want = str(ref_gate(o, h, w))
            got = d.ask("gate %s %s %s" % (hx(o), hx(h), hx(w)))
            check(got == want, "gate(%r, %r, %r) == %s" % (o, h, w, want))
    for g in (0, 1, 2, 3):
        got = d.ask("body %d" % g)
        want = GATE_BODIES.get(g)
        check(got == (hx(want) if want else "-"),
              "the gate body for %d is the design's sentence" % g)

    # --- §3.4's preflight table ---
    pf = [(b"null", b"GET", None), (b"null", b"POST", b""), (b"NULL", b"GET", b"x-orb-page"),
          (b" null ", b"POST", b"X-Orb-Page, Content-Type"), (b"null", b"GET", b"content-type"),
          (b"null", b"GET", b" x-orb-page "), (b"null", b"GET", b"\tX-Orb-Page\t"),
          (b"null", b"POST", b"content-type,x-orb-page"), (b"null", b"POST", b"X-ORb-PAGE,CONTENT-TYPE"),
          (b"null", b"GET", b"x-orb-page,authorization"), (b"null", b"GET", b"authorization"),
          (b"null", b"GET", b"x-orb-page,,content-type"), (b"null", b"GET", b","),
          (b"null", b"GET", b",x-orb-page"), (b"null", b"GET", b"x-orb-page,"),
          (b"null", b"GET", b"x-orb-page, "), (b"null", b"GET", b"x-orb-page, content-type ,"),
          (b"null", b"get", None), (b"null", b"post", None), (b"null", b"PUT", None),
          (b"null", b"DELETE", b"x-orb-page"), (b"null", None, None), (b"null", b"", None),
          (b"null", b"GET, POST", None), (b"http://x", b"GET", None), (None, b"GET", None),
          (b"", b"GET", None), (b"null", b"GET", None), (b"null", b"GET", b"x-orb-page \t"),
          (b"null", b"GET", b"origin"), (b"null", b"POST", b"x-orb-page, Content-Type")]
    for o, m, h in pf:
        want = ref_pf(o, m, h)
        got = d.ask("pf %s %s %s" % (hx(o), hx(m), hx(h))).split()
        check(len(got) == 2 and got[0] == str(want[0]) and got[1] == str(want[1]),
              "preflight(%r, %r, %r) == %s" % (o, m, h, want))

    COUNT["rules_token"] = checks
    # --- §3.3's types, and the generated file ---
    for p in [b"a.html", b"a.HTM", b"i.js", b"m.mjs", b"s.CSS", b"d.json", b"i.svg", b"p.png",
              b"p.jpg", b"p.JPEG", b"g.gif", b"w.webp", b"favicon.ico", b"f.woff2", b"t.txt",
              b"m.wasm", b"site.webmanifest", b"noext", b"a", b"", b"a.b.zzz", b"a.min.js",
              b"img/x.png", b".hidden", b"a.b.", b"dir.d/file.zzz", None, b"x.htmlx", b"index.htm"]:
        want = ref_mime(p)
        check(d.ask("mime " + hx(p)) == hx(want), "mime(%r) == %s" % (p, want.decode()))

    tok = b"ab" * 16
    n, text = ref_js(b"pagefix", tok, 4096)
    check(n > 200, "the generated file is a real line of JS (%d bytes)" % n)
    got = d.ask("js %s %s 4096" % (hx(b"pagefix"), hx(tok))).split("|")
    check(got[0] == str(n) and bytes.fromhex(got[1]) == text,
          "orb-page.js is the design's text, byte for byte, for pagefix")
    check(got[0] == str(n) and text.endswith(b"\n") and text.count(b"\n") == 1,
          "one line plus a trailing newline")
    check(b"pagefix" in text and text.count(b"/api/v1/apps/pagefix/") == 2,
          "the slug is in the api base and in fetch's prefix")
    check(b'X-Orb-Page","' + tok + b'")' in text, "the token rides the header, once")
    for bad in [b"Page", b"page-fix", b"a" * 24, b"page fix", b"-", b".", b"", None]:
        check(d.ask("js %s %s 4096" % (hx(bad), hx(tok))) == "0|",
              "a slug that fails the rule writes nothing (%r)" % bad)
    for bad in [tok.upper(), tok[:31], tok + b"0", b"g" * 32, b"", None]:
        check(d.ask("js %s %s 4096" % (hx(b"pagefix"), hx(bad))) == "0|",
              "a token that is not 32 lowercase hex writes nothing (%r)" % bad)
    for cap in (0, 1, n - 1, n, n + 1, n + 2, 90):
        want = ref_js(b"pagefix", tok, cap)
        got = d.ask("js %s %s %d" % (hx(b"pagefix"), hx(tok), cap))
        check(got == ("%d|%s" % (want[0], hx(want[1])) if want[0] else "0|"),
              "a cap of %d holds the file or nothing at all" % cap)
    check(d.ask("js - - 4096") == "0|", "orb_page_js(NULL, NULL) is 0")
    ck_slug_mirror(d)
    COUNT["rules_all"] = checks


SLUG_REF_MAIN = r"""
static int hexv(int c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

int main(void)
{
    char line[512];
    while (fgets(line, sizeof line, stdin)) {
        if (strncmp(line, "quit", 4) == 0) break;
        if (strncmp(line, "slug ", 5) != 0) continue;
        char *s = line + 5;
        unsigned char buf[256];
        size_t n = 0;
        while (s[0] && s[1] && s[0] != '\n' && n < sizeof buf - 1) {
            const int a = hexv(s[0]), b = hexv(s[1]);
            if (a < 0 || b < 0) break;
            buf[n++] = (unsigned char)(a << 4 | b);
            s += 2;
        }
        buf[n] = 0;
        printf("%d\n", slug_ok((const char *)buf) ? 1 : 0);
        fflush(stdout);
    }
    return 0;
}
"""


SLUG_REF = None


def ck_slug_mirror(d):
    """§3.2: the page's slug rule IS the installer's. The manifest's own `static bool slug_ok`
    is lifted out of its file by text, compiled beside a reader of the same lines, and both run
    over the same corpus — a text comparison alone would only show the two are written alike."""
    global SLUG_REF
    tmp = tempfile.mkdtemp(dir=d.tmp)
    m = re.search(r"static bool slug_ok\(const char \*s\)\n\{[\s\S]*?\n\}",
                  open(MANIFEST_C).read())
    check(m is not None, "the manifest's slug_ok is where the mirror looks")
    if not m:
        return
    cap = re.search(r"#define\s+ORBAPP_SLUG_MAX\s+(\d+)u?", open(MANIFEST_H).read())
    check(cap is not None and cap.group(1) == str(SLUG_MAX),
          "the manifest's cap is the page's: ORBAPP_SLUG_MAX == %d" % SLUG_MAX)
    if SLUG_REF is None:
        src = ("#include <stdbool.h>\n#include <stddef.h>\n#include <stdint.h>\n"
               "#include <stdio.h>\n#include <string.h>\n"
               "#define ORBAPP_SLUG_MAX " + (cap.group(1) if cap else "24") + "u\n"
               + m.group(0) + "\n" + SLUG_REF_MAIN)
        cpath = os.path.join(tmp, "slugref.c")
        with open(cpath, "w") as f:
            f.write(src)
        r = subprocess.run(["gcc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", cpath,
                            "-o", os.path.join(tmp, "slugref")], capture_output=True, text=True)
        check(r.returncode == 0, "the lifted rule compiles on the host: " + r.stderr[-400:])
        if r.returncode:
            return
        SLUG_REF = Driver(os.path.join(tmp, "slugref"), tmp)
    for b in slug_corpus():
        want = SLUG_REF.ask("slug " + hx(b))
        check(d.ask("slug " + hx(b)) == want,
              "the page's slug rule answers %r exactly as the installer's does" % b)

SLUG_SET = set(b"abcdefghijklmnopqrstuvwxyz0123456789_")
PATH_SET = set(b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-/")
REST_SET = set(b"abcdefghijklmnopqrstuvwxyz0123456789_-/")
HEX32 = re.compile(rb"[0-9a-f]{32}")


def cstr(b):
    """What a C string of these bytes is: nothing past the first NUL is ever seen, so a NUL
    cannot smuggle a second path past the rule — the suite pins the truncation, and a corpus
    case that the truncation leaves a refusal of."""
    if b is None:
        return None
    i = b.find(b"\x00")
    return b if i < 0 else b[:i]


def ref_slug(b):
    """^[a-z0-9_]{1,23}$ — the app manifest's rule, 23 characters inside the 24-byte field."""
    b = cstr(b)
    return b is not None and 1 <= len(b) <= SLUG_MAX - 1 and set(b) <= SLUG_SET


def ref_path(b):
    """design §3.2's path rule, in its own words."""
    b = cstr(b)
    if not b or len(b) > PATH_MAX:
        return False
    if set(b) - PATH_SET:
        return False
    if b[:1] == b"/" or b[-1:] == b"/" or b"//" in b:
        return False
    return all(seg[:1] != b"." for seg in b.split(b"/"))


def ref_rest(b):
    """§3.4's route-path rule: §3.2's slash rule, minus dots, minus upper case, 32 bytes."""
    b = cstr(b)
    if not b or len(b) > REST_MAX:
        return False
    if set(b) - REST_SET:
        return False
    return not (b[:1] == b"/" or b[-1:] == b"/" or b"//" in b)


def ref_uri(u):
    """§3.2's URL table. Returns (kind, slug, seg, path, path_ok) with kind 0..3."""
    u = cstr(u)
    q = u.find(b"?")
    if q >= 0:
        u = u[:q]
    if len(u) < 6 or u[:6] != b"/apps/":
        return (0, b"", b"", b"", False)
    i = 6
    while i < len(u) and u[i:i + 1] != b"/":
        i += 1
    slug = u[6:i]
    if not ref_slug(slug):
        return (0, b"", b"", b"", False)
    if i == len(u) or i + 1 == len(u):
        return (1, slug, b"", b"", False)
    i += 1
    js = i
    while i < len(u) and u[i:i + 1] != b"/":
        i += 1
    seg = u[js:i] if i - js <= TOKEN_LEN else b""
    if i == len(u):
        return (2, slug, seg, b"", False)
    path = u[i + 1:]
    if len(path) == 0:
        return (3, slug, seg, b"", True)
    if len(path) > PATH_MAX:
        return (3, slug, seg, b"", False)
    return (3, slug, seg, path, ref_path(path))


def ref_api(u):
    """§3.4's app-route namespace. Returns (True, slug, rest) or (False, b"", b"")."""
    u = cstr(u)
    q = u.find(b"?")
    if q >= 0:
        u = u[:q]
    pre = b"/api/v1/apps/"
    if len(u) < len(pre) or u[:len(pre)] != pre:
        return (False, b"", b"")
    i = len(pre)
    while i < len(u) and u[i:i + 1] != b"/":
        i += 1
    if i == len(u):
        return (False, b"", b"")        # /api/v1/apps/editor: the OS's own route
    slug = u[len(pre):i]
    if not ref_slug(slug):
        return (False, b"", b"")
    rest = u[i + 1:]
    return (True, slug, rest) if ref_rest(rest) else (False, b"", b"")


def ref_null(o):
    """"null" in any case, spaces and tabs trimmed; absent is not null."""
    return o is not None and cstr(o).strip(b" \t").lower() == b"null"


ALLOW, FOREIGN, NOTOK, BADTOK = 0, 1, 2, 3


def ref_tok_eq(a, b):
    """32 lowercase hex digits and equal; the loop's shape is the C's concern, the answer is here."""
    return (a is not None and b is not None and HEX32.fullmatch(a) is not None and a == b)


def ref_gate(o, h, w):
    """§3.4's gate table, in the order the design gives it."""
    if o is not None and not ref_null(o):
        return FOREIGN
    if w is None or h is None:
        return NOTOK
    if not ref_tok_eq(h, w):
        return BADTOK
    return ALLOW


def ref_pf(o, m, h):
    """§3.4's preflight. Returns (code, method) with method -1 unless the answer is OK."""
    if not ref_null(o):
        return (1, -1)
    if m not in (b"GET", b"POST"):
        return (2, -1)
    if h not in (None, b""):
        for item in h.split(b","):
            t = item.strip(b" \t")
            if t.lower() not in (b"x-orb-page", b"content-type"):
                return (3, -1)
    return (0, 0 if m == b"GET" else 1)


MIME_TYPES = {b"html": b"text/html; charset=utf-8", b"htm": b"text/html; charset=utf-8",
              b"js": b"text/javascript; charset=utf-8", b"mjs": b"text/javascript; charset=utf-8",
              b"css": b"text/css; charset=utf-8", b"json": b"application/json",
              b"svg": b"image/svg+xml", b"png": b"image/png", b"jpg": b"image/jpeg",
              b"jpeg": b"image/jpeg", b"gif": b"image/gif", b"webp": b"image/webp",
              b"ico": b"image/x-icon", b"woff2": b"font/woff2",
              b"txt": b"text/plain; charset=utf-8", b"wasm": b"application/wasm",
              b"webmanifest": b"application/manifest+json"}


def ref_mime(p):
    """§3.3's extension table; the last dot only; unknown or none is octet-stream."""
    if p is not None:
        p = cstr(p)
        i = p.rfind(b".")
        if i >= 0:
            t = MIME_TYPES.get(p[i + 1:].lower())
            if t is not None:
                return t
    return b"application/octet-stream"


GATE_BODIES = {
    FOREIGN: b'{"error":"an app\'s routes answer its own page only"}',
    NOTOK: b'{"error":"this route answers its app\'s page only: open the page from the orb\'s '
           b'settings"}',
    BADTOK: b'{"error":"this route answers its app\'s page only: open the page from the orb\'s '
            b'settings"}',
}

# design §3.4's generated file, verbatim, with the two holes as %s.
JS_REF = ('window.orbPage=Object.freeze({slug:"%s",api:"/api/v1/apps/%s/",fetch:function(p,o)'
          '{o=Object.assign({},o||{});var h=new Headers(o.headers||{});h.set("X-Orb-Page","%s")'
          ';o.headers=h;return fetch("/api/v1/apps/%s/"+String(p).replace(/^\\/+/,""),o);}});\n')


def ref_js(slug, tok, cap):
    """The text and its length, or 0 — for the same three reasons the header names."""
    if not ref_slug(slug) or HEX32.fullmatch(cstr(tok) or b"") is None:
        return (0, b"")
    t = (JS_REF % (slug.decode(), slug.decode(), tok.decode(), slug.decode())).encode()
    return (0, b"") if len(t) + 1 > cap else (len(t), t)


class Driver:
    """One child process, one request per line."""

    def __init__(self, binary, tmp):
        self.tmp = tmp
        self.p = subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  bufsize=0, text=True)

    def ask(self, line):
        EXTRA["line"] = line
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        r = self.p.stdout.readline()
        if not r:
            raise SystemExit("the driver died on: " + line[:80])
        if r.startswith("? "):
            raise SystemExit("unknown command: " + line[:60] + "  <<  " + r[:120])
        return r.rstrip("\n")

    def close(self):
        try:
            self.p.stdin.write("quit\n")
            self.p.stdin.flush()
        except (BrokenPipeError, ValueError):
            pass
        self.p.stdout.read()
        self.p.wait()


# ---------------------------------------------------------------------------------------
# The zip fixtures: real regions built with zipfile (ZIP_DEFLATED, level 9, the SDK's fixed
# date, the pattern of apps/sdk/orbsdk.py's editor_region) and then damaged by byte surgery, one
# fault per fixture — plus one region assembled by hand for the shape the surgery cannot reach.
# ---------------------------------------------------------------------------------------
ZIP_DATE = (1980, 1, 1, 0, 0, 0)
OK, NOT_FOUND, BAD, STORED, DUP, IO = 0, 1, 2, 3, 4, 5
WANT = b"page/index.html"


def raw_deflate(data, level=9):
    z = zlib.compressobj(level, zlib.DEFLATED, -15)
    return z.compress(data) + z.flush()


def hx(v):
    """A python value as a driver argument: None (absent) and bytes both have a spelling."""
    return "-" if v is None else v.hex()


def mkzip(members):
    """members: [(name, data, compress_type)]."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data, ct in members:
            ci = zipfile.ZipInfo(name.decode(), date_time=ZIP_DATE)
            ci.external_attr = 0o644 << 16
            zf.writestr(ci, data, compress_type=ct, compresslevel=9)
    return buf.getvalue()


def good_members():
    text = (b"the quick brown fox jumps over the lazy dog.\n" * 2400)          # ~104 KiB
    blob = bytes(random.Random(7).randrange(256) for _ in range(70 * 1024))   # incompressible
    return [(WANT, b"", zipfile.ZIP_DEFLATED),
            (b"page/one.txt", b"z", zipfile.ZIP_DEFLATED),
            (b"page/big.txt", text, zipfile.ZIP_DEFLATED),
            (b"page/blob.bin", blob, zipfile.ZIP_DEFLATED),
            (b"page/sub/deep.css", b"a{color:red}\n", zipfile.ZIP_DEFLATED),
            (b"editor.json", b'{"page":"page/index.html"}\n', zipfile.ZIP_DEFLATED)]


class Zones:
    """A region, with the addresses the surgery needs."""

    def __init__(self, b):
        self.b = bytearray(b)
        self.eocd = len(self.b) - 22
        self.count = self.u16(self.eocd + 8)
        self.total = self.u16(self.eocd + 10)
        self.cd_size = self.u32(self.eocd + 12)
        self.cd_off = self.u32(self.eocd + 16)
        self.rec = {}
        pos = self.cd_off
        for _ in range(self.total):
            assert bytes(self.b[pos:pos + 4]) == b"PK\x01\x02", "the fixture's own walk"
            nlen, xlen, clen = self.u16(pos + 28), self.u16(pos + 30), self.u16(pos + 32)
            name = bytes(self.b[pos + 46:pos + 46 + nlen])
            self.rec[name] = dict(off=pos, nlen=nlen, xlen=xlen, clen=clen,
                                  flag=pos + 8, method=pos + 10, crc=pos + 16, comp=pos + 20,
                                  uncomp=pos + 24, lho=pos + 42,
                                  flag_v=self.u16(pos + 8), method_v=self.u16(pos + 10),
                                  crc_v=self.u32(pos + 16), comp_v=self.u32(pos + 20),
                                  uncomp_v=self.u32(pos + 24), lho_v=self.u32(pos + 42))
            pos += 46 + nlen + xlen + clen
        self.walk_end = pos

    def u16(self, off):
        return struct.unpack_from("<H", self.b, off)[0]

    def u32(self, off):
        return struct.unpack_from("<I", self.b, off)[0]

    def p16(self, off, v):
        struct.pack_into("<H", self.b, off, v & 0xFFFF)

    def p32(self, off, v):
        struct.pack_into("<I", self.b, off, v & 0xFFFFFFFF)

    def local(self, name):
        """The local header's own addresses: its offset is the record's `lho` *value*."""
        l = self.rec[name]["lho_v"]
        return dict(off=l, flag=l + 6, method=l + 8, crc=l + 14, comp=l + 18, uncomp=l + 22,
                    nlen=l + 26, xlen=l + 28, name=l + 30)

    def bytes(self):
        return bytes(self.b)


def craft_local_near_cd():
    """One member whose local header sits 40 bytes before the directory: the header itself is
    inside, its name is not. Only a bound read before the read stops that."""
    name, data = WANT, b""
    comp = raw_deflate(data)
    crc = zlib.crc32(data) & 0xFFFFFFFF
    cd_off, cd_size = 64, 46 + len(name)
    lh = cd_off - 40
    area = bytearray(cd_off)
    loc = struct.pack("<IHHHHHIIIHH", 0x04034b50, 20, 0, 8, 0, 0, crc, len(comp), len(data),
                      len(name), 0)
    area[lh:lh + len(loc)] = loc[:40]                     # the name is cut off by the boundary
    cen = struct.pack("<IHHHHHHIIIHHHHHII", 0x02014b50, 20, 20, 0, 8, 0, 0, crc, len(comp),
                      len(data), len(name), 0, 0, 0, 0, 0, lh) + name
    end = struct.pack("<IHHHHIIH", 0x06054b50, 0, 0, 1, 1, cd_size, cd_off, 0)
    return bytes(area) + cen + end


def zfix(tmp, name, region):
    path = os.path.join(tmp, name)
    with open(path, "wb") as f:
        f.write(region)
    return path


def zask(d, tmp, name, region, member=WANT, cmd="zip"):
    """One ask, parsed: the result, the entry, what the callback saw, and the refusal's sentence."""
    r = d.ask("%s %s %s" % (cmd, zfix(tmp, name, region), member.hex())).split("|")
    return dict(res=int(r[0]), data_off=int(r[1]), comp=int(r[2]), uncomp=int(r[3]),
                crc=int(r[4]), nreads=int(r[5]), maxend=int(r[6]), over=int(r[7]),
                why=bytes.fromhex(r[8]).replace(b"\x01", b""))


def ck_zip_good(d, tmp):
    """The honest path: every good member found, framed, and read back by a real gunzip."""
    members = good_members()
    region = mkzip(members)
    head = bytes.fromhex(d.ask("head"))
    check(head == bytes([0x1f, 0x8b, 8, 0, 0, 0, 0, 0, 0, 0xff]),
          "T-zip-lies: the gzip header is 1f 8b 08 00 00 00 00 00 00 ff")
    for name, data, _ct in members:
        e = zask(d, tmp, "g.bin", region, name)
        check(e["res"] == OK, "%s is in the good region (%s)" % (name, e))
        check(e["why"] == b"", "a success names no failed proof (%s)" % name)
        check(e["nreads"] == 4 and e["over"] == 0 and e["maxend"] <= len(region),
              "%s costs four reads and nothing past the region" % name)
        tail = bytes.fromhex(d.ask("tail %d %d" % (e["crc"], e["uncomp"])))
        body = region[e["data_off"]:e["data_off"] + e["comp"]]
        try:
            back = gzip.decompress(head + body + tail)
        except Exception as ex:                                    # noqa: BLE001
            back = b"!" + str(ex).encode()[:60]
        check(back == data, "T-zip-lies: gzip of %s's framed bytes is the file itself (%d B)"
              % (name.decode(), len(data)))
        info = zipfile.ZipFile(io.BytesIO(region)).getinfo(name.decode())
        check(e["crc"] == info.CRC and e["comp"] == info.compress_size
              and e["uncomp"] == info.file_size,
              "the entry is the central record: %s crc=%#x comp=%u uncomp=%u"
              % (name.decode(), e["crc"], e["comp"], e["uncomp"]))
    z = Zones(region)
    check(z.walk_end == z.cd_off + z.cd_size, "the fixture's own walk lands on the end record")
    return region, members


def ck_zip_tail(d):
    """The trailer's byte order, on crcs and sizes whose bytes are all different."""
    for crc, unc in [(0x12345678, 0x9ABCDEF0), (0x00000001, 0x01000000), (0xDEADBEEF, 4096),
                     (0, 0), (0xFFFFFFFF, 8 * 1024 * 1024)]:
        want = struct.pack("<II", crc, unc).hex()
        got = d.ask("tail %d %d" % (crc, unc))
        check(got == want, "the tail is the crc then the size, both little endian (%#x/%d)"
              % (crc, unc))
# ---------------------------------------------------------------------------------------
# The damaged regions: one fault each, and the refusal design §3.5 names for it.
# ---------------------------------------------------------------------------------------
def ck_zip_damage(d, tmp, region):
    """One fault per fixture, and the answer the rules name for it (T-zip-lies)."""
    def Z():
        return Zones(region)

    out = []

    def add(label, b, res, kw, member=WANT, cmd="zip"):
        out.append((label, b, member, res, kw, cmd))

    # --- the end record ---
    add("the end record is not at the end (a comment was added)", region + b"howdy",
        BAD, b"no end record")
    z = Z(); z.p32(z.eocd, 0x06054b51); add("the end record's signature is wrong", z.bytes(),
                                           BAD, b"no end record")
    z = Z(); z.p16(z.eocd + 4, 1); add("the end record names another disk", z.bytes(),
                                      BAD, b"another disk")
    z = Z(); z.p16(z.eocd + 6, 2); add("the directory starts on another disk", z.bytes(),
                                      BAD, b"another disk")
    z = Z(); z.p16(z.eocd + 8, z.total - 1)
    add("the two entry counts disagree", z.bytes(), BAD, b"counts disagree")
    z = Z(); z.p16(z.eocd + 20, 4); add("the end record claims a comment", z.bytes(),
                                       BAD, b"comment")
    z = Z(); z.p32(z.eocd + 16, z.cd_off - 46)
    add("cd_off + cd_size is not the region's end", z.bytes(), BAD, b"does not end where")
    z = Z(); z.p32(z.eocd + 12, z.cd_size - 1)
    add("the directory is one byte short of the region's end", z.bytes(), BAD, b"does not end where")
    z = Z(); z.p32(z.eocd + 16, 0xFFFFFFFF)
    add("a zip64 end offset", z.bytes(), BAD, b"zip64")
    z = Z(); z.p16(z.eocd + 8, 0xFFFF); z.p16(z.eocd + 10, 0xFFFF)
    add("a zip64 entry count", z.bytes(), BAD, b"zip64")
    z = Z(); z.p16(z.eocd + 8, 3000); z.p16(z.eocd + 10, 3000)
    add("an entry count larger than the directory holds", z.bytes(), BAD, b"entry count")

    # --- the walk ---
    z = Z(); z.p16(z.rec[WANT]["off"] + 28, 400)
    add("a record's name length runs past the directory", z.bytes(), BAD, b"fields run past")
    z = Z(); last = max(z.rec, key=lambda k: z.rec[k]["off"])
    z.p16(z.rec[last]["off"] + 28, z.rec[last]["nlen"] - 4)
    add("the walk ends short of the directory's end", z.bytes(), BAD, b"walk ends")
    z = Z(); first = min(z.rec, key=lambda k: z.rec[k]["off"])
    z.p32(z.rec[first]["off"], 0x02014b53)
    add("a central record's signature is not PK 1 2", z.bytes(), BAD, b"signature is not PK 1 2")
    z = Z(); r = z.rec[b"page/one.txt"]; z.p16(r["off"] + 32, 400)
    add("a record's comment runs past the directory", z.bytes(), BAD, b"fields run past")
    z = Z(); r = z.rec[b"page/sub/deep.css"]; z.p16(r["off"] + 32, 40)
    add("the next record's fixed part hangs past the directory", z.bytes(), BAD,
        b"fixed part runs past")

    # --- the wanted record's bounds ---
    z = Z(); z.p16(z.rec[WANT]["flag"], 0x0001)
    add("flag bit 0: the member is encrypted", z.bytes(), BAD, b"encrypted")
    z = Z(); z.p16(z.rec[WANT]["flag"], 0x0008)
    add("flag bit 3: a data descriptor follows the data", z.bytes(), BAD, b"data descriptor")
    z = Z(); z.p16(z.rec[WANT]["method"], 0)
    add("the wanted member is stored", z.bytes(), STORED, b"stored")
    z = Z(); z.p16(z.rec[WANT]["method"], 9)
    add("the wanted member's method is neither stored nor deflate", z.bytes(), BAD,
        b"method is not deflate")
    z = Z(); z.p32(z.rec[WANT]["comp"], 0)
    add("a compressed size of zero", z.bytes(), BAD, b"under two bytes")
    z = Z(); z.p32(z.rec[WANT]["comp"], 1)
    add("a compressed size of one", z.bytes(), BAD, b"under two bytes")
    z = Z(); z.p32(z.rec[WANT]["uncomp"], 8 * 1024 * 1024 + 1)
    add("a member that expands past eight mebibytes", z.bytes(), BAD, b"eight mebibytes")
    z = Z(); z.p32(z.rec[WANT]["comp"], 0xFFFFFFFF)
    add("a zip64 compressed size on the record", z.bytes(), BAD, b"zip64")
    z = Z(); z.p32(z.rec[WANT]["uncomp"], 0xFFFFFFFF)
    add("a zip64 uncompressed size on the record", z.bytes(), BAD, b"zip64")
    z = Z(); z.p32(z.rec[WANT]["lho"], z.cd_off)
    add("a local header offset at the directory", z.bytes(), BAD, b"local header is not inside")
    z = Z(); z.p32(z.rec[WANT]["lho"], 0xFFFFFFF0)
    add("a local header offset that wraps 32 bits", z.bytes(), BAD, b"local header is not inside")

    # --- the local header, against the record ---
    z = Z(); l = z.local(WANT); z.p32(l["off"], 0x04034b51)
    add("the local signature is not PK 3 4", z.bytes(), BAD, b"signature is not PK 3 4")
    z = Z(); l = z.local(WANT); z.p16(l["method"], 0)
    add("the local method says stored, the record says deflate", z.bytes(), BAD, b"method differs")
    z = Z(); l = z.local(WANT); z.p32(l["crc"], z.rec[WANT]["crc_v"] ^ 1)
    add("the local CRC differs", z.bytes(), BAD, b"CRC differs")
    z = Z(); l = z.local(WANT); z.p32(l["comp"], z.rec[WANT]["comp_v"] + 1)
    add("the local data size differs", z.bytes(), BAD, b"data size differs")
    z = Z(); l = z.local(WANT); z.p32(l["uncomp"], z.rec[WANT]["uncomp_v"] + 1)
    add("the local plain size differs", z.bytes(), BAD, b"plain size differs")
    z = Z(); l = z.local(WANT); z.p16(l["nlen"], z.rec[WANT]["nlen"] - 1)
    add("the local name length differs", z.bytes(), BAD, b"name length differs")
    z = Z(); l = z.local(WANT); z.b[l["name"] + 3] ^= 1
    add("the local name differs by one byte", bytes(z.b), BAD, b"names a different member")
    z = Z(); l = z.local(WANT); z.p16(l["xlen"], 30000)
    add("a local extra so long the data starts past the directory", z.bytes(), BAD,
        b"data starts past")
    for delta, label in ((1, "a member's data running one byte past the directory"),
                         (2000, "a member's data running well past the directory")):
        z = Zones(region); l = z.local(WANT); r = z.rec[WANT]
        data_off = l["off"] + 30 + r["nlen"] + z.u16(l["xlen"])
        big = z.cd_off - data_off + delta
        z.p32(r["comp"], big); z.p32(l["comp"], big)
        add(label, z.bytes(), BAD, b"data runs past")
    z = Z(); l = z.local(WANT); r = z.rec[WANT]
    z.p32(r["comp"], 0xFFFFFFF0); z.p32(l["comp"], 0xFFFFFFF0)
    add("sizes that wrap 32 bits end to end", z.bytes(), BAD, b"data runs past")
    add("a region assembled so the local name crosses the directory's edge",
        craft_local_near_cd(), BAD, b"local name runs past")

    # --- the whole region, and the caller's buffer ---
    add("a region shorter than an end record", region[:21], BAD, b"smaller than an end")
    add("an empty region", b"", BAD, b"smaller than an end")
    add("the scratch buffer is one byte short", region, BAD, b"scratch", cmd="zsmall")
    add("the wanted member is not there", region, NOT_FOUND, b"no record names",
        member=b"page/none.html")
    add("a member name of 96 bytes cannot be a page path", region, BAD, b"wanted name",
        member=b"p/" + b"x" * 95)
    add("the callback fails", region, IO, b"could not be read", cmd="zio")
    return out

# ---------------------------------------------------------------------------------------
# The mutants.
# ---------------------------------------------------------------------------------------
# Every entry is (label, old text, new text, which .c). Each old text must appear exactly once
# in its file — section_lints checks that before anything is built, so a moved line is reported
# as MISSED rather than passing quietly. Each mutant is rebuilt and judged by the section that
# owns it: a check that does not bite is a hole in a security boundary.
SEG_PATH = '    bool seg = true;                    /* at the start of a segment: so also "no leading \'/\'" */'  # noqa: E501
SEG_REST = '    bool seg = true;                    /* the same slash rule, so also "no leading \'/\'" here */'  # noqa: E501
SLASH_PATH = ("            if (p[n + 1] == '\\0')\n"
              "                return false;                      /* no trailing '/' */\n"
              "            seg = true;")
SLASH_REST = ("            if (r[n + 1] == '\\0')\n"
              "                return false;                      /* no trailing '/' */\n"
              "            seg = true;")

MUTATIONS = [
    # ---- the path rule's clauses, one at a time (§3.2, T-traversal) ----
    ("a leading '/' is a page path", SEG_PATH, SEG_PATH.replace("= true", "= false"), "rules"),
    ("a '//' is a page path", SLASH_PATH, SLASH_PATH.replace("seg = true;", "seg = false;"),
     "rules"),
    ("a trailing '/' is a page path",
     SLASH_PATH, SLASH_PATH.replace("p[n + 1] == '\\0'", "p[n + 1] == '#'"), "rules"),
    ("a dot segment is a page path",
     "        if (seg && c == '.')\n            return false;",
     "        if (seg && c == '.' && n > 1)\n            return false;", "rules"),
    ("a dotfile is a page path once another segment came first",
     "        if (seg && c == '.')", "        if (n && c == '.')", "rules"),
    ("a percent-escape is a page path",
     "              || c == '.' || c == '_' || c == '-'))",
     "              || c == '.' || c == '_' || c == '-')) && 0 == 1", "rules"),
    ("a page path may run one byte past the cap",
     "        if (n >= ORB_PAGE_PATH_MAX)", "        if (n > ORB_PAGE_PATH_MAX)", "rules"),
    # ---- the route path's clauses (§3.4) ----
    ("a leading '/' is an app route path", SEG_REST, SEG_REST.replace("= true", "= false"),
     "rules"),
    ("a '//' is an app route path", SLASH_REST, SLASH_REST.replace("seg = true;", "seg = false;"),
     "rules"),
    ("an app route path may run past the cap",
     "        if (n >= ORB_PAGE_REST_MAX)", "        if (n > ORB_PAGE_REST_MAX)", "rules"),
    ("a dot is an app route path",
     "        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '-'))",
     "        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '-'"
     " || c == '.'))", "rules"),
    # ---- the slug rule, and the manifest's 23 characters ----
    ("a slug may be one character shorter than the field allows",
     "        if (n + 1 >= ORB_PAGE_SLUG_MAX)", "        if (n + 2 >= ORB_PAGE_SLUG_MAX)",
     "rules"),
    # ---- parse_uri and parse_api ----
    ("a query is part of the path",
     "    while (uri[len] && uri[len] != '?')\n        len++;"
     "                                     /* a query never matters (§3.2) */",
     "    while (uri[len])\n        len++;                                            "
     "                                 /* a query never matters (§3.2) */", "rules"),
    ("/apps/<slug>/ is a directory, not the entry",
     "    if (i == len || i + 1 == len) {", "    if (i == len) {", "rules"),
    ("a bare segment is a file request", "    const bool more = i < len;",
     "    const bool more = i <= len;", "rules"),
    ("a seg of 32 bytes is truncated to nothing", "    if (seg_len < sizeof out->seg) {",
     "    if (seg_len < sizeof out->seg - 1) {", "rules"),
    ("a 90-byte path is treated as too long", "    if (path_len > ORB_PAGE_PATH_MAX)",
     "    if (path_len >= ORB_PAGE_PATH_MAX)", "rules"),
    ("an empty path is not index.html",
     "        out->path_ok = true;                       /* \"\" is index.html */",
     "        out->path_ok = false;                      /* \"\" is index.html */", "rules"),
    ("the OS's own /api/v1/apps/<slug> is an app route",
     "    if (i == len)\n        return false;", "    if (i < len)\n        return false;",
     "rules"),
    ("an uppercase slug names an app",
     "    if (!orb_page_slug_ok(slug)) {\n        slug[0] = '\\0';",
     "    if (orb_page_slug_ok(slug) || slug_len == 0xFFFFu) {\n        slug[0] = '\\0';",
     "rules"),
    # ---- the gate: each branch, and the order they stand in (§3.4) ----
    ("a foreign Origin is called a missing token", "        return ORB_PG_FOREIGN_ORIGIN;",
     "        return ORB_PG_NO_TOKEN;", "rules"),
    ("a foreign Origin passes with a good token",
     "    if (origin != NULL && !orb_page_origin_is_null(origin))\n"
     "        return ORB_PG_FOREIGN_ORIGIN;\n"
     "    if (want_tok == NULL || hdr_tok == NULL)\n"
     "        return ORB_PG_NO_TOKEN;",
     "    if (want_tok == NULL || hdr_tok == NULL)\n"
     "        return ORB_PG_NO_TOKEN;\n"
     "    if (origin != NULL && !orb_page_origin_is_null(origin))\n"
     "        return ORB_PG_FOREIGN_ORIGIN;", "rules"),
    ("no token issued still asks for a header",
     "    if (want_tok == NULL || hdr_tok == NULL)", "    if (hdr_tok == NULL)", "rules"),
    ("a wrong token is the right one", "    if (!orb_page_tok_eq(hdr_tok, want_tok))",
     "    if (orb_page_tok_eq(hdr_tok, want_tok))", "rules"),
    # ---- the preflight: each clause of §3.4's table ----
    ("a preflight from a real Origin passes",
     "    if (!orb_page_origin_is_null(origin))\n        return ORB_PF_ORIGIN;",
     "    if (origin != NULL && !orb_page_origin_is_null(origin))\n        return ORB_PF_ORIGIN;",
     "rules"),
    ("a lowercase method name is a preflight",
     '    if (strcmp(req_method, "GET") == 0)',
     '    if (ci_eq(req_method, strlen(req_method), "GET"))', "rules"),
    ("an absent method header says GET",
     '    if (req_method == NULL)\n        return ORB_PF_METHOD;',
     '    if (req_method == NULL)\n        req_method = "GET";', "rules"),
    ("Authorization may be requested",
     '                            || ci_eq(req_headers + a, b - a, "content-type")))',
     '                            || ci_eq(req_headers + a, b - a, "content-type")\n'
     '                            || ci_eq(req_headers + a, b - a, "authorization")))', "rules"),
    ("a requested header's trailing space is kept",
     "            while (b > a && (req_headers[b - 1] == ' ' || req_headers[b - 1] == '\\t'))\n"
     "                b--;",
     "            while (b > a && req_headers[b - 1] == '\\t')\n                b--;", "rules"),
    ("an item's scan runs over the terminator",
     "            while (j < n && req_headers[j] != ',')",
     "            while (j <= n && req_headers[j] != ',')", "rules"),
    # ---- the token: its shape, its compare, its hex (T-token-shape) ----
    ("the token compare stops one digit early",
     "    for (unsigned i = 0; i < ORB_PAGE_TOKEN_LEN; i++) {\n        const int x",
     "    for (unsigned i = 0; i < ORB_PAGE_TOKEN_LEN - 1u; i++) {\n        const int x",
     "rules"),
    ("a token of 33 digits is 32 of them",
     "    if (a[ORB_PAGE_TOKEN_LEN] != '\\0' || b[ORB_PAGE_TOKEN_LEN] != '\\0')",
     "    if (a[ORB_PAGE_TOKEN_LEN] == '\\0' && b[ORB_PAGE_TOKEN_LEN] == '\\0')", "rules"),
    ("a non-hex byte is a digit on both sides",
     "        if (x < 0)\n            bad |= 1u;\n        if (y < 0)\n            bad |= 2u;",
     "        if (x < -1)\n            bad |= 1u;\n        if (y < -1)\n            bad |= 2u;",
     "rules"),
    ("an upper-case hex digit is a hex digit",
     "    if (c >= 'a' && c <= 'f')\n        return c - 'a' + 10;",
     "    if ((c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'))\n        return (c | 0x20) - 'a'"
     " + 10;", "rules"),
    ("the compare tests only the digit it is on", "        diff |= (unsigned)(x ^ y);",
     "        diff = (unsigned)(x ^ y);", "rules"),
    ("the hex's two nibbles swap places",
     '        out[2 * i] = "0123456789abcdef"[(raw[i] >> 4) & 0xF];',
     '        out[2 * i] = "0123456789abcdef"[raw[i] & 0xF];', "rules"),
    ("the token text is not terminated", "    out[ORB_PAGE_TOKEN_LEN] = '\\0';",
     "    out[ORB_PAGE_TOKEN_LEN - 1] = '\\0';", "rules"),
    ("the Origin's leading tab is not trimmed",
     "    while (a < b && (origin[a] == ' ' || origin[a] == '\\t'))\n        a++;",
     "    while (a < b && origin[a] == ' ')\n        a++;", "rules"),
    ("upper case is already folded",
     "        if (c >= 'A' && c <= 'Z')\n            c = (char)(c - 'A' + 'a');",
     "        if (c >= 'A' && c <= 'Z')\n            c = (char)(c - 'A' + 'A');", "rules"),
    # ---- the types and the generated file (§3.3, §3.4) ----
    ("a type is taken from the first dot",
     "        for (size_t i = n; i-- > 0;) {", "        for (size_t i = 0; i < n; i++) {",
     "rules"),
    ("an unknown type is text", '    return "application/octet-stream";',
     '    return "text/plain; charset=utf-8";', "rules"),
    ("a too-small cap reports the length it wanted", "    if (n < 0 || (size_t)n >= cap)",
     "    if (n < 0)", "rules"),
    ("an uppercase token is written into the file",
     "        if (hex_digit((unsigned char)tok[i]) < 0)", "        if (tok[i] < 0x20)", "rules"),
    ("any slug at all is written into the file",
     "    if (out == NULL || cap == 0 || !orb_page_slug_ok(slug) || tok == NULL)",
     "    if (out == NULL || cap == 0 || tok == NULL)", "rules"),
    ("the foreign-Origin refusal loses its sentence",
     '        return "{\\"error\\":\\"an app\'s routes answer its own page only\\"}";',
     '        return "{\\"error\\":\\"forbidden\\"}";', "rules"),
    ("the token refusal loses where to go",
     '        return "{\\"error\\":\\"this route answers its app\'s page only: open the page from the "',
     '        return "{\\"error\\":\\"forbidden\\"}{ "', "rules"),
    # ---- the zip reader's proofs, one clause at a time (§3.5, T-zip-lies) ----
    ("a region of 21 bytes has an end record", "    if (size < EOCD_BYTES)",
     "    if (size + 1u < EOCD_BYTES)", "zip"),
    ("the caller's buffer may be one byte short", "    if (scratch_size < ORB_PZ_CD_MAX)",
     "    if (scratch_size <= ORB_PZ_CD_MAX)", "zip"),
    ("a member name may be one byte longer than a page path",
     "    if (mlen == 0 || mlen > ORB_PZ_NAME_MAX)",
     "    if (mlen == 0 || mlen > ORB_PZ_NAME_MAX + 1u)", "zip"),
    ("any end record signature will do", "    if (ld32(eocd) != EOCD_SIG)",
     "    if (ld32(eocd) == 0u)", "zip"),
    ("the end record may claim a comment", "    if (ld16(eocd + 20) != 0u)",
     "    if (ld16(eocd + 20) != 4u)", "zip"),
    ("one disk number being zero is enough",
     "    if (ld16(eocd + 4) != 0u || ld16(eocd + 6) != 0u)",
     "    if (ld16(eocd + 4) != 0u && ld16(eocd + 6) != 0u)", "zip"),
    ("the two entry counts may be one apart", "    if (count != total)",
     "    if (count + 1u != total)", "zip"),
    ("a zip64 entry count is just a count",
     "    if (count == 0xFFFFu || cd_size == 0xFFFFFFFFu || cd_off == 0xFFFFFFFFu)",
     "    if (count == 0u || cd_size == 0xFFFFFFFFu || cd_off == 0xFFFFFFFFu)", "zip"),
    ("the directory may end short of the region",
     "    if ((uint64_t)cd_off + (uint64_t)cd_size != (uint64_t)size - EOCD_BYTES)",
     "    if ((uint64_t)cd_off + (uint64_t)cd_size > (uint64_t)size - EOCD_BYTES)", "zip"),
    ("two pieces of central directory will do", "    if (cd_size > ORB_PZ_CD_MAX)",
     "    if (cd_size > ORB_PZ_CD_MAX * 2u)", "zip"),
    ("the entry count need not fit the directory",
     "    if ((uint64_t)CEN_BYTES * (uint64_t)total > (uint64_t)cd_size)",
     "    if ((uint64_t)CEN_BYTES * (uint64_t)total > (uint64_t)cd_size * 1000u)", "zip"),
    ("a central record's signature is anyone's", "        if (ld32(r) != CEN_SIG)",
     "        if (ld32(r) == 0u)", "zip"),
    ("a record's fixed part may hang past the directory",
     "        if ((uint64_t)pos + CEN_BYTES > (uint64_t)cd_size)",
     "        if ((uint64_t)pos + CEN_BYTES > (uint64_t)cd_size + 46u)", "zip"),
    ("a record's fields may hang past the directory",
     "        if ((uint64_t)pos + rec_bytes > (uint64_t)cd_size)",
     "        if ((uint64_t)pos + rec_bytes > (uint64_t)cd_size + 400u)", "zip"),
    ("the walk may stop before the directory's end", "    if (pos != cd_size)",
     "    if (pos > cd_size)", "zip"),
    ("two records may name the member", "            if (rec != NULL)",
     "            if (rec == NULL)", "zip"),
    ("a stored member is served anyway", "            if (method == 0u)",
     "            if (method == 9u)", "zip"),
    ("an encrypted member is served anyway", "            if ((flag & 0x0001u) != 0u)",
     "            if ((flag & 0x0002u) != 0u)", "zip"),
    ("a data descriptor is served anyway", "            if ((flag & 0x0008u) != 0u)",
     "            if ((flag & 0x0010u) != 0u)", "zip"),
    ("a member of one compressed byte", "            if (ld32(r + 20) < 2u)",
     "            if (ld32(r + 20) < 1u)", "zip"),
    ("a member that expands to sixteen mebibytes",
     "            if ((uint64_t)ld32(r + 24) > (uint64_t)ORB_PZ_UNCOMP_MAX)",
     "            if ((uint64_t)ld32(r + 24) > (uint64_t)ORB_PZ_UNCOMP_MAX * 2u)", "zip"),
    ("a zip64 size in the record is a size",
     "            if (ld32(r + 20) == 0xFFFFFFFFu || ld32(r + 24) == 0xFFFFFFFFu ||",
     "            if (ld32(r + 20) == 0xFFFFFFFEu || ld32(r + 24) == 0xFFFFFFFFu ||", "zip"),
    ("a local header offset in 32 bits",
     "            if ((uint64_t)ld32(r + 42) + LOC_BYTES > (uint64_t)cd_off)",
     "            if (ld32(r + 42) + LOC_BYTES > cd_off)", "zip"),
    ("a local header's signature is anyone's", "    if (ld32(lh) != LOC_SIG)",
     "    if (ld32(lh) == 0u)", "zip"),
    ("the local CRC may disagree", "    if (ld32(lh + 14) != cd_crc)",
     "    if (ld32(lh + 14) == cd_crc)", "zip"),
    ("the local name may be four bytes shorter", "    if (lnlen != cd_nlen)",
     "    if (lnlen > cd_nlen + 4u)", "zip"),
    ("the local name may be any name", "    if (memcmp(nm, member, mlen) != 0)",
     "    if (memcmp(nm, member, mlen) == 0)", "zip"),
    ("the local name may cross the directory's edge",
     "    if ((uint64_t)lho + LOC_BYTES + (uint64_t)lnlen > (uint64_t)cd_off)",
     "    if ((uint64_t)lho + LOC_BYTES + (uint64_t)lnlen > (uint64_t)cd_off + (uint64_t)lnlen)",
     "zip"),
    ("the member's data may start past the directory", "    if (data > (uint64_t)cd_off)",
     "    if (data > (uint64_t)cd_off + 40000u)", "zip"),
    ("the member's end is added in 32 bits",
     "    if (data + (uint64_t)cd_comp > (uint64_t)cd_off)",
     "    if ((uint32_t)data + cd_comp > cd_off)", "zip"),
    ("the gzip header's method byte is zero", "    out[2] = 0x08u;", "    out[2] = 0x00u;",
     "zip"),
    ("the gzip header's OS byte is unix", "    out[9] = 0xffu;", "    out[9] = 0x03u;", "zip"),
    ("the trailer's first byte is the crc's second",
     "    out[0] = (uint8_t)(e->crc32 & 0xFFu);",
     "    out[0] = (uint8_t)((e->crc32 >> 8) & 0xFFu);", "zip"),
    ("the trailer starts with the size, not the crc",
     "    out[4] = (uint8_t)(e->uncomp_size & 0xFFu);",
     "    out[4] = (uint8_t)(e->crc32 & 0xFFu);", "zip"),
]



def lift(text, pattern, renames=()):
    """One function's text, lifted and normalised: the two copies must be the same code."""
    m = re.search(pattern, text, re.S)
    if not m:
        sys.exit("could not lift %r — did the code move? Dying here is the point: a lint that "
                 "silently found nothing would keep this suite green while checking a copy "
                 "that no longer ships." % pattern[:40])
    body = re.sub(r"/\*.*?\*/", " ", m.group(0), flags=re.S)
    body = re.sub(r"[ \t]+", " ", body)
    body = re.sub(r"\s+", " ", body).strip()
    for a, b in renames:
        body = body.replace(a, b)
    return body


def loop_of(body, needle):
    """The text of the first brace block that starts at `needle`, by counting braces."""
    i = body.find(needle)
    if i < 0:
        return ""
    k = body.find("{", i)
    if k < 0:
        return ""
    depth = 0
    started = False
    for j in range(k, len(body)):
        if body[j] == "{":
            depth += 1
        elif body[j] == "}":
            depth -= 1
            if depth == 0:
                return body[i:j + 1]
    return ""


def section_lints(rules, zips):
    """The two files stay pure, the slug rule stays the manifest's, the compare stays constant
    time, the build lists both — and every mutation anchor is still exactly one anchor."""
    for name, src in (("rules", rules), ("zip", zips)):
        code = re.sub(r"/\*[\s\S]*?\*/", " ", src)
        code = re.sub(r"//[^\n]*", " ", code)
        bad = sorted(set(re.findall(
            r"\b(esp_[a-z0-9_]+|ESP_LOG\w*|FreeRTOS\w*|xTask\w+|vTask\w+|heap_caps_\w+"
            r"|pvPortMalloc|malloc|calloc|realloc|fopen|open|read|write|recv|send|inflate"
            r"|zlib|assert)\s*\(", code)))
        check(not bad, "%s is pure: no IDF call, no allocator, no I/O, no inflate (%s)"
              % (name, bad))
        check('"esp_' not in src and '"freertos' not in src.lower() and '"sdkconfig' not in src,
              "%s includes no IDF header" % name)
        check(re.search(r"#include\s+\"orb_page_", src) is not None,
              "%s includes its own header by name" % name)
    hdr, zh = open(RULES_H).read(), open(ZIP_H).read()
    check(sorted(re.findall(r"#include\s+<([a-z_]+\.h)>", hdr)) ==
          ["stdbool.h", "stddef.h", "stdint.h"],
          "the rules header includes only stdbool, stddef, stdint")
    check(sorted(re.findall(r"#include\s+<([a-z_]+\.h)>", zh)) ==
          ["stdbool.h", "stddef.h", "stdint.h"],
          "the zip header includes only stdbool, stddef, stdint")
    check(re.search(r'#include\s+"orb_page_rules', zh) is None
          and 'include "orb_page_rules' not in zh,
          "the zip header stands alone: it does not lean on the rules header")
    check(re.search(r"#define\s+ORB_PZ_NAME_MAX\s+96u", zh) is not None
          and re.search(r"#define\s+ORB_PAGE_MEMBER_MAX\s+96u", hdr) is not None,
          "the two name caps are the same 96 bytes, spelled twice on purpose")
    lint_csp_header(hdr, open(DESIGN_MD).read())
    old = csp_breaches("sandbox allow-scripts allow-forms; frame-ancestors 'none'")
    check(len(old) >= 18 and any(b.startswith("connect-src is unlimited") for b in old),
          "T-csp-orb-only: the judge refuses the pre-v1.9.0 policy, which limited no request")
    check(re.search(r"#define\s+ORBAPP_SLUG_MAX\s+24u?\b", open(MANIFEST_H).read()) is not None,
          "the manifest's slug field is 24 bytes, NUL included")
    check("ORB_PZ_UNCOMP_MAX" in zips and "ORB_PZ_CD_MAX" in zips,
          "the reader enforces its own caps rather than trusting the caller's buffer")

    # the slug rule, byte for byte the manifest's (§3.2)
    ref = lift(open(MANIFEST_C).read(), r"static bool slug_ok\(const char \*s\)\n\{[\s\S]*?\n\}")
    mine = lift(rules, r"bool orb_page_slug_ok\(const char \*s\)\n\{[\s\S]*?\n\}",
                [("bool orb_page_slug_ok", "static bool slug_ok"),
                 ("ORB_PAGE_SLUG_MAX", "ORBAPP_SLUG_MAX")])
    check(ref == mine, "the slug rule is orb_app_manifest.c's slug_ok, character by character")

    # T-token-shape: the compare's loop has no exit and no test on the difference
    m = re.search(r"bool orb_page_tok_eq\(const char \*a, const char \*b\)\n\{([\s\S]*?)\n\}",
                  rules)
    check(m is not None, "orb_page_tok_eq is where the lint looks")
    body = m.group(1) if m else ""
    loop = loop_of(body, "for (unsigned i = 0")
    check(loop.count("for (") == 1 and "ORB_PAGE_TOKEN_LEN" in loop,
          "one loop over the token's whole length (the lint saw %r)" % loop[:44])
    check(not re.search(r"\breturn\b|\bbreak\b|\bcontinue\b|\bgoto\b", loop),
          "T-token-shape: the compare's loop holds no early exit")
    check(re.search(r"diff \|= \(unsigned\)\(x \^ y\);", body) is not None,
          "T-token-shape: the compare accumulates the difference instead of testing one")
    check(re.search(r"bad \|= 1u", body) is not None and re.search(r"bad \|= 2u", body) is not None,
          "T-token-shape: both sides' shape is folded into the same accumulator")

    # the build: both sources, and the directory on the include path
    cm = open(CMAKE).read()
    check('"page/orb_page_rules.c"' in cm, "main/CMakeLists.txt builds the rules")
    check('"page/orb_page_zip.c"' in cm, "main/CMakeLists.txt builds the zip reader")
    check(re.search(r'^\s*"page"\s*$', cm, re.M) is not None, '"page" is on the include path')

    # the mutation run's own ground: an anchor that moved must be reported, not skipped
    for label, old, new, where in MUTATIONS:
        base = rules if where == "rules" else zips
        check(base.count(old) == 1,
              "the mutant %r still finds exactly one anchor in %s.c" % (label, where))


def section_zip(d, tmp):
    """§3.5 in full: the honest path, then a region that lies in each of the ways §3.5 names."""
    region, members = ck_zip_good(d, tmp)
    ck_zip_tail(d)
    for label, b, member, res, kw, cmd in ck_zip_damage(d, tmp, region):
        e = zask(d, tmp, "f.bin", b, member, cmd)
        check(e["res"] == res and kw in e["why"],
              "T-zip-lies: %s -> %s %r (%r)" % (label, e["res"], kw, e["why"][:70]))
        check(e["over"] == 0 and e["maxend"] <= len(b),
              "T-zip-lies: %s asked for nothing past the region" % label)
        check(e["why"] != b"" or e["res"] == OK,
              "T-zip-lies: every refusal names its proof (%s)" % label)

    # the two ways a name can be present: once, and more than once
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")          # zipfile warns about the name it let us write
        dup = mkzip([(WANT, b"", zipfile.ZIP_DEFLATED),
                     (b"page/one.txt", b"z", zipfile.ZIP_DEFLATED),
                     (WANT, b"second", zipfile.ZIP_DEFLATED)])
    e = zask(d, tmp, "dup.bin", dup, WANT)
    check(e["res"] == DUP and b"two central records" in e["why"] and e["over"] == 0,
          "T-zip-lies: a duplicate name refuses the region, not the member (%r)" % e["why"])

    # a member outside page/ can never be the one served: the names the path rule refuses
    evil = mkzip([(WANT, b"<html>ok</html>", zipfile.ZIP_DEFLATED),
                  (b"../evil", b"E", zipfile.ZIP_DEFLATED),
                  (b"page/../evil", b"F", zipfile.ZIP_DEFLATED),
                  (b"/abs", b"G", zipfile.ZIP_DEFLATED),
                  (b"page\\x", b"H", zipfile.ZIP_DEFLATED)])
    e = zask(d, tmp, "evil.bin", evil, WANT)
    head = bytes.fromhex(d.ask("head"))
    tail = bytes.fromhex(d.ask("tail %d %d" % (e["crc"], e["uncomp"])))
    body = evil[e["data_off"]:e["data_off"] + e["comp"]]
    check(e["res"] == OK and gzip.decompress(head + body + tail) == b"<html>ok</html>",
          "T-traversal: the byte-for-byte name match serves page/index.html and no neighbour")
    for n in (b"../evil", b"page/../evil", b"/abs", b"page\\x"):
        g = zask(d, tmp, "evil.bin", evil, n)
        check(g["res"] == OK, "the reader matches %r by byte alone; §3.2's rule is the door (%r)"
              % (n, g["why"]))
    for n in (b"page/./index.html", b"page//index.html", b"PAGE/index.html", b"page/index.htmI"):
        g = zask(d, tmp, "evil.bin", evil, n)
        check(g["res"] == NOT_FOUND, "%r is not the record named %r" % (n, WANT))

    # an empty directory and a big one: the caps are the reader's, not the caller's
    empty = mkzip([])
    e = zask(d, tmp, "e.bin", empty, WANT)
    check(e["res"] == NOT_FOUND and e["nreads"] == 1 and e["over"] == 0,
          "a region with no records is not a page: %r" % e)
    big = mkzip([(b"f%04d.js" % i, b"a" * 24, zipfile.ZIP_DEFLATED) for i in range(800)])
    z = Zones(big)
    check(z.cd_size > CD_MAX, "the fixture's directory is over one piece (%u)" % z.cd_size)
    for cmd in ("zip", "zbig"):
        e = zask(d, tmp, "b.bin", big, WANT, cmd)
        check(e["res"] == BAD and b"larger than one piece" in e["why"] and e["over"] == 0,
              "T-zip-lies: a directory over 32 KiB is refused with %s, unread (%r)" % (cmd, e))

    # the null-argument battery, straight from the header's contract
    got = d.ask("na")
    check(got.startswith("2 2 2 2 2|"), "a null argument or an empty name is ORB_PZ_BAD: %s" % got)
    check("|t|2|0" in got, "the empty-name refusal names itself, the NULL gate sees no token, "
                           "and parse_api(NULL, NULL, NULL) is false: %s" % got)


# ---------------------------------------------------------------------------------------
# section_sdk (gal5-4): the region apps/sdk/orbsdk.py builds, read by the C reader above. No
# clang, no orb, no card: the SDK's builder and the device's reader are the two ends, and what
# matters is that they agree about every member the page server will be asked to serve.
# ---------------------------------------------------------------------------------------
SDK_PY = P("apps", "sdk", "orbsdk.py")
FIXTURE = P("tests", "fixtures", "pagefix")
for _p in (SDK_PY, FIXTURE):
    if not os.path.exists(_p):
        sys.exit("missing " + _p + " — T-sdk-region has no fallback")


def load_orbsdk():
    """The shipped SDK, not a copy of it: this section's whole point is the tool an app author
    runs. (tools/host_sdk_page_test.py is what breaks it and checks what still bites.)"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("orbsdk_real", SDK_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def section_sdk(d, tmp):
    """T-sdk-region: every page member the SDK packed is found, framed and inflated back
    byte-identical; the stamp is there but is not servable; and no member carries a name the
    path rule would refuse, so none is a member the page server cannot be asked for."""
    sdk = load_orbsdk()
    check(sdk.PAGE_PATH_MAX == PATH_MAX and sdk.PAGE_MEMBER_MAX == MEMBER_MAX
          and sdk.PAGE_CD_MAX == CD_MAX,
          "the SDK's caps are the device's: path %d member %d directory %d"
          % (sdk.PAGE_PATH_MAX, sdk.PAGE_MEMBER_MAX, sdk.PAGE_CD_MAX))
    m = sdk.manifest(FIXTURE)
    members = sdk.page_members(FIXTURE, m)
    reg = sdk.editor_region(FIXTURE, m, sdk.version(FIXTURE))
    z = Zones(reg)
    check(z.cd_size <= CD_MAX, "the SDK's directory fits the reader's one piece (%u B)" % z.cd_size)
    head = bytes.fromhex(d.ask("head"))
    for name, data in members:
        rel = name[len("page/"):]
        check(d.ask("path " + hx(rel.encode())) == "1",
              "T-sdk-region: %s is a path the page server may be asked for" % name)
        e = zask(d, tmp, "sdk.bin", reg, name.encode())
        check(e["res"] == OK and e["why"] == b"",
              "T-sdk-region: the reader finds %s in the region the SDK wrote (%s %r)"
              % (name, e["res"], e["why"]))
        check(e["nreads"] == 4 and e["over"] == 0 and e["maxend"] <= len(reg),
              "T-sdk-region: %s costs four reads and nothing past the region's end" % name)
        check(e["crc"] == zlib.crc32(data) & 0xFFFFFFFF and e["uncomp"] == len(data),
              "T-sdk-region: the record names %s's bytes (%#x/%u)" % (name, e["crc"], e["uncomp"]))
        tail = bytes.fromhex(d.ask("tail %d %d" % (e["crc"], e["uncomp"])))
        body = reg[e["data_off"]:e["data_off"] + e["comp"]]
        framed = head + body + tail
        try:
            back = gzip.decompress(framed)
        except Exception as ex:                                        # noqa: BLE001
            back = b"!" + str(ex).encode()[:60]
        check(back == data, "T-sdk-region: %s framed as the server frames it is the file again "
                            "(%d B of %d)" % (name, len(back), len(data)))
        src = os.path.join(FIXTURE, "page", rel.replace("/", os.sep))
        check(data == open(src, "rb").read(), "T-sdk-region: %s's member is the file on disk" % name)
        check(e["comp"] < len(data) or not data,
              "T-sdk-region: %s is smaller deflated than stored (%d B of %d)"
              % (name, e["comp"], len(data)))
    names = [n for n, _ in members]
    check(names == sorted(names) and len(names) >= 4,
          "T-sdk-region: the SDK's own list is sorted and nested (a member in a subdirectory "
          "rides: %s)" % names)
    check("page/index.html" in names, "T-sdk-region: page/index.html is the member the entry "
                                      "redirect needs, and it is there")
    e = zask(d, tmp, "sdk.bin", reg, b"editor.json")
    check(e["res"] == NOT_FOUND,
          "T-sdk-region: a page-only region carries no editor.json for anyone to read (%s)" % e["res"])
    e = zask(d, tmp, "sdk.bin", reg, b"orb-app.js")
    check(e["res"] == STORED and b"stored, not deflated" in e["why"],
          "T-sdk-region: the stamp is there and is not servable, which is the point (%s %r)"
          % (e["res"], e["why"]))
    e = zask(d, tmp, "sdk.bin", reg, b"page/nope.css")
    check(e["res"] == NOT_FOUND and e["over"] == 0,
          "T-sdk-region: a member the SDK never packed is a 404, not a guess (%s %r)"
          % (e["res"], e["why"]))
    return reg


# ---------------------------------------------------------------------------------------
# The build, the mutation runner, the one main().
# ---------------------------------------------------------------------------------------
# =========================================================================================
# The httpd half (gal5-2): orb_page.c on a fake httpd, its lints, and its own mutants.
# =========================================================================================

# =========================================================================================
# The httpd half (gal5-2): orb_page.c on a fake httpd.
# =========================================================================================
# orb_page.c is compiled VERBATIM (with the two gal5-1 .c files) against the shim headers below
# and one fake file that stands in for BOTH halves the device owns — orb_page_os.c's seven
# answers and the httpd API itself. The fake httpd records status, content type, every header,
# every chunk and every body byte; the fake os serves regions from files python wrote with
# `zipfile`, counts every pread and its largest n, can make the card NONE/BUSY, can make
# the card's build differ, and can fail the k-th pread. The driver routes requests the way
# gal5-3 will register them: /apps/... GET to the page handler; GET/POST /api/v1/apps/... to
# the dispatcher; OPTIONS to the preflight; anything else through orb_page_os_gate around a
# fake OS handler that records it ran. One line protocol over stdin, like DRIVER_A above.
HTTP_SHIM_ESP_ERR = r"""#pragma once
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL (-1)
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_INVALID_SIZE 0x104
#define ESP_ERR_NOT_FOUND 0x105
#define ESP_ERR_INVALID_VERSION 0x10A
"""
HTTP_SHIM_ESP_LOG = r"""#pragma once
#include <stdio.h>
/* The real macros put the tag first and end the line; so do these. */
#define ESP_LOGE(t, f, ...) fprintf(stderr, "E (%s) " f "\n", (t), ##__VA_ARGS__)
#define ESP_LOGW(t, f, ...) fprintf(stderr, "W (%s) " f "\n", (t), ##__VA_ARGS__)
#define ESP_LOGI(t, f, ...) fprintf(stderr, "I (%s) " f "\n", (t), ##__VA_ARGS__)
#define ESP_LOGD(t, f, ...) fprintf(stderr, "D (%s) " f "\n", (t), ##__VA_ARGS__)
"""
HTTP_SHIM_ATTR = """#pragma once
#define EXT_RAM_BSS_ATTR
"""
HTTP_SHIM_HEAP = """#pragma once
"""
HTTP_SHIM_SDK = """#pragma once
#define CONFIG_ORB_DEBUG_HTTP 1
"""
# The real httpd_method_t is `enum http_method` from IDF's http_parser.h; these are its values.
HTTP_SHIM_HTTPD = r"""#pragma once
#include <sys/types.h>
#include "esp_err.h"
typedef enum { HTTP_DELETE = 0, HTTP_GET = 1, HTTP_HEAD = 2, HTTP_POST = 3, HTTP_PUT = 4,
               HTTP_CONNECT = 5, HTTP_OPTIONS = 6, HTTP_TRACE = 7 } httpd_method_t;
#define ESP_ERR_HTTPD_BASE 0xb000
#define ESP_ERR_HTTPD_RESULT_TRUNC (ESP_ERR_HTTPD_BASE + 4)
typedef struct httpd_req {
    const char *uri;
    const char *query_str;
    httpd_method_t method;
    size_t content_len;
    void *user_ctx;
    void *sess;
} httpd_req_t;
typedef struct {
    const char *uri;
    httpd_method_t method;
    esp_err_t (*handler)(httpd_req_t *r);
    void *user_ctx;
} httpd_uri_t;
esp_err_t httpd_resp_set_status(httpd_req_t *r, const char *status);
esp_err_t httpd_resp_set_type(httpd_req_t *r, const char *type);
esp_err_t httpd_resp_set_hdr(httpd_req_t *r, const char *field, const char *value);
esp_err_t httpd_resp_send(httpd_req_t *r, const char *buf, ssize_t buf_len);
esp_err_t httpd_resp_sendstr(httpd_req_t *r, const char *buf);
esp_err_t httpd_resp_send_chunk(httpd_req_t *r, const char *buf, ssize_t buf_len);
esp_err_t httpd_req_get_hdr_value_str(httpd_req_t *r, const char *field, char *val, size_t len);
int httpd_req_recv(httpd_req_t *r, char *buf, size_t len);
int httpd_req_to_sockfd(httpd_req_t *r);
"""

PAGE_C, PAGE_H = P("main", "page", "orb_page.c"), P("main", "page", "orb_page.h")
OS_C, OS_H = P("main", "page", "orb_page_os.c"), P("main", "page", "orb_page_os.h")
INSTALL_C, INSTALL_H = P("main", "app", "orb_app_install.c"), P("main", "app", "orb_app_install.h")
DESIGN_MD = P("docs", "specs", "gal5-design.md")
NET_C = P("main", "net", "orb_net.c")                      # gal5-3: the wiring lives here
SETTINGS_HTML = P("main", "net", "settings.html")          # gal5-3: and the Open row here
for _p in (PAGE_C, PAGE_H, OS_C, OS_H, INSTALL_C, INSTALL_H, NET_C, SETTINGS_HTML):
    if not os.path.exists(_p):
        sys.exit("missing " + _p + " — gal5-2's half of the suite has no fallback")

# ---- the one fake file: orb_page_os.h's contract, the httpd API, and the driver ----
HTTP_FAKE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "esp_http_server.h"
#include "orb_auth.h"
#include "orb_page.h"
#include "orb_page_os.h"
#include "orb_page_rules.h"

/* ------------------------------------------------------------------ os fake --- */
#define MAXE 24
typedef struct { char slug[32]; uint32_t crc; long size; uint8_t *data; int mode; } regent_t;
static regent_t g_reg[MAXE]; static int g_nreg;
typedef struct { char slug[32]; uint32_t crc; uint32_t caps; char alias[32]; } appent_t;
static appent_t g_app[MAXE]; static int g_napp;
static appent_t *app_of(const char *slug)          /* the exact slug, then an alias: orb_app_find_slug */
{
    for (int i = 0; i < g_napp; i++) if (strcmp(g_app[i].slug, slug) == 0) return &g_app[i];
    for (int i = 0; i < g_napp; i++)
        if (g_app[i].alias[0] && strcmp(g_app[i].alias, slug) == 0) return &g_app[i];
    return NULL;
}
static int g_card, g_nomem;
static uint32_t g_seed = 1;
static long g_preads, g_maxpiece, g_aborts, g_activity, g_pf_k; static int g_pf_code;

bool orb_page_os_app(const char *slug, uint32_t *crc)
{
    if (!slug || !crc) return false;
    const appent_t *e = app_of(slug);
    if (e && e->crc != 0) { *crc = e->crc; return true; }
    return false;
}
bool orb_page_os_holds(const char *slug, unsigned cap, char row_slug[ORB_PAGE_SLUG_MAX])
{
    if (row_slug) row_slug[0] = '\0';
    if (!slug || !row_slug || cap >= 32) return false;
    const appent_t *e = app_of(slug);
    if (!e || (e->caps & (1u << cap)) == 0) return false;
    if (strlen(e->slug) >= ORB_PAGE_SLUG_MAX) return false;  /* refused, not cut, like the device */
    memcpy(row_slug, e->slug, strlen(e->slug) + 1);          /* the ROW's slug, never the alias */
    return true;
}
orb_page_card_t orb_page_os_card(void) { return (orb_page_card_t)g_card; }
esp_err_t orb_page_os_pread(const char *slug, uint32_t editor_crc, uint32_t off, void *dst,
                            uint32_t n, uint32_t *region_size)
{
    if (region_size) *region_size = 0;
    g_preads++;
    if ((long)n > g_maxpiece) g_maxpiece = (long)n;
    if (g_pf_k > 0 && g_preads == g_pf_k) { g_pf_k = 0; return (esp_err_t)g_pf_code; }
    regent_t *e = NULL;
    for (int i = 0; i < g_nreg; i++) if (strcmp(g_reg[i].slug, slug) == 0) { e = &g_reg[i]; break; }
    if (!e) return ESP_ERR_NOT_FOUND;
    switch (e->mode) {
    case 1: return ESP_ERR_NOT_FOUND;
    case 2: return ESP_ERR_INVALID_VERSION;
    case 3: return ESP_ERR_INVALID_STATE;
    case 4: return ESP_ERR_INVALID_SIZE;
    case 5: return ESP_FAIL;
    default: break;
    }
    if (editor_crc == 0 || editor_crc != e->crc) return ESP_ERR_INVALID_VERSION;
    if (region_size) *region_size = (uint32_t)e->size;
    if (n == 0) return ESP_OK;
    if ((uint64_t)off + (uint64_t)n > (uint64_t)e->size) return ESP_ERR_INVALID_SIZE;
    memcpy(dst, e->data + off, n);
    return ESP_OK;
}
/* page-auth §3.3/§3.4: the K2 core's verdict, as h_gate hands it over. `sess` adds a live
 * session (slug, token) and the driver reads each request the way the core does —
 * orb_auth_page_target over the URI, the token from the path's first segment or X-Orb-Page —
 * so the pass a handler sees is exactly the one the core would admit (peer and clocks are the
 * core's own suite's business, host_auth_test.py). `pass` forces the next request's pass. */
typedef struct { char slug[32]; char tok[40]; } fsess_t;
static fsess_t g_sess[32]; static int g_nsess;
static int g_force; static char g_fslug[64], g_ftok[64];
void *orb_page_os_alloc(size_t n) { if (g_nomem) return NULL; return malloc(n); }
void orb_page_os_free(void *p) { free(p); }
void orb_page_os_abort(httpd_req_t *req) { (void)req; g_aborts++; }
static int g_presence, g_presence_entry; static char g_presence_slug[32];
void orb_page_os_presence(const char *slug, bool entry) {   /* §68 */
    g_presence++; g_presence_entry += entry ? 1 : 0;
    snprintf(g_presence_slug, sizeof g_presence_slug, "%s", slug ? slug : ""); }
void orb_page_os_activity(void) { g_activity++; }  /* ruling 28 revised: the lease's one cheap
                                                   * call; counted per request and said on the
                                                   * line below, so the checks can watch it */

/* --------------------------------------------------------------- httpd fake --- */
#define MXH 24
typedef struct { const char *k; const char *v; } phdr_t;
static phdr_t g_pend[MXH]; static int g_np;
static char g_status[48], g_ctype[64];
typedef struct { char k[48]; char v[420]; } fhdr_t;
static fhdr_t g_hdr[MXH]; static int g_nh;
static unsigned char g_body[1u << 21]; static size_t g_blen;
static int g_flush, g_nch, g_closed, g_viol; static long g_mxch;
static const char *g_hk[MXH], *g_hv[MXH]; static int g_nih;
static const unsigned char *g_rb; static size_t g_rlen, g_rcur;
static int g_osran, g_appran; static char g_apuri[160];

static void hflush(void)
{
    if (g_flush) return;
    g_flush = 1;
    for (int i = 0; i < g_np && g_nh < MXH; i++) {
        snprintf(g_hdr[g_nh].k, sizeof g_hdr[g_nh].k, "%s", g_pend[i].k);
        snprintf(g_hdr[g_nh].v, sizeof g_hdr[g_nh].v, "%s", g_pend[i].v ? g_pend[i].v : "");
        g_nh++;
    }
    g_np = 0;
}
esp_err_t httpd_resp_set_status(httpd_req_t *r, const char *s)
{ (void)r; if (g_flush) g_viol |= 1; snprintf(g_status, sizeof g_status, "%s", s); return ESP_OK; }
esp_err_t httpd_resp_set_type(httpd_req_t *r, const char *s)
{ (void)r; if (g_flush) g_viol |= 2; snprintf(g_ctype, sizeof g_ctype, "%s", s); return ESP_OK; }
esp_err_t httpd_resp_set_hdr(httpd_req_t *r, const char *k, const char *v)
{
    (void)r;
    if (g_flush) { g_viol |= 4; return ESP_OK; }
    if (g_np < MXH) { g_pend[g_np].k = k; g_pend[g_np].v = v; g_np++; }
    return ESP_OK;
}
esp_err_t httpd_resp_send_chunk(httpd_req_t *r, const char *buf, ssize_t len)
{
    (void)r; hflush();
    if (buf == NULL || len == 0) { g_closed = 1; return ESP_OK; }
    size_t n = (len < 0) ? strlen(buf) : (size_t)len;
    if (g_blen + n > sizeof g_body) return ESP_ERR_NO_MEM;
    memcpy(g_body + g_blen, buf, n); g_blen += n; g_nch++;
    if ((long)n > g_mxch) g_mxch = (long)n;
    return ESP_OK;
}
esp_err_t httpd_resp_send(httpd_req_t *r, const char *buf, ssize_t len)
{
    (void)r; hflush();
    if (buf == NULL || len <= 0) return ESP_OK;
    size_t n = (len < 0) ? strlen(buf) : (size_t)len;
    if (g_blen + n > sizeof g_body) return ESP_ERR_NO_MEM;
    memcpy(g_body + g_blen, buf, n); g_blen += n;
    return ESP_OK;
}
esp_err_t httpd_resp_sendstr(httpd_req_t *r, const char *s)
{ return httpd_resp_send(r, s, s ? (ssize_t)strlen(s) : 0); }
esp_err_t httpd_req_get_hdr_value_str(httpd_req_t *r, const char *field, char *val, size_t len)
{
    (void)r;
    for (int i = 0; i < g_nih; i++)
        if (strcasecmp(g_hk[i], field) == 0) {
            const size_t n = strlen(g_hv[i]);
            if (n + 1 > len) return ESP_ERR_HTTPD_RESULT_TRUNC;
            memcpy(val, g_hv[i], n + 1);
            return ESP_OK;
        }
    return ESP_ERR_NOT_FOUND;
}
int httpd_req_recv(httpd_req_t *r, char *buf, size_t len)
{
    (void)r;
    const size_t left = g_rlen - g_rcur;
    if (left == 0) return 0;
    const size_t n = left < len ? left : len;
    memcpy(buf, g_rb + g_rcur, n); g_rcur += n;
    return (int)n;
}
int httpd_req_to_sockfd(httpd_req_t *r) { (void)r; return 42; }

/* ------------------------------------------------------------------ handlers -- */
static char g_os_rslug[32] = "-";                  /* what orb_page_route_slug() said inside h_os */
static esp_err_t h_os(httpd_req_t *r)
{
    g_osran = 1;
    snprintf(g_os_rslug, sizeof g_os_rslug, "%s", orb_page_route_slug() ? orb_page_route_slug() : "-");
    httpd_resp_set_type(r, "application/json");
    httpd_resp_set_status(r, "200 OK");
    httpd_resp_sendstr(r, "{\"ran\":\"os\"}");
    return ESP_OK;
}
static esp_err_t h_live(httpd_req_t *r)
{
    g_appran = 1;
    snprintf(g_apuri, sizeof g_apuri, "%s", r->uri);
    httpd_resp_set_type(r, "application/json");
    httpd_resp_set_status(r, "200 OK");
    httpd_resp_sendstr(r, "{\"ran\":\"app\"}");
    return ESP_OK;
}
/* §71: a cap route's handler answers the slug the page server hands it, nothing else. */
static esp_err_t h_slug(httpd_req_t *r)
{
    g_appran = 1;
    const char *s = orb_page_route_slug();
    char b[80];
    snprintf(b, sizeof b, "{\"slug\":\"%s\"}", s ? s : "-");
    httpd_resp_set_type(r, "application/json");
    httpd_resp_set_status(r, "200 OK");
    httpd_resp_sendstr(r, b);
    return ESP_OK;
}
static esp_err_t h_slug_fail(httpd_req_t *r)
{
    (void)h_slug(r);
    return ESP_FAIL;                                /* a failed handler still closes its window */
}
typedef struct { orb_page_route_t rt[8]; char path[8][64]; } capset_t;
static capset_t g_cs[4]; static int g_ncs;
static httpd_uri_t g_os_uri = { "/os", HTTP_POST, h_os, NULL };

/* -------------------------------------------------------------------- driver -- */
static int hexv(int c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}
static size_t unhex(const char *s, uint8_t *out, size_t cap)
{
    size_t n = 0;
    while (s[0] && s[1]) {
        const int a = hexv(s[0]), b = hexv(s[1]);
        if (a < 0 || b < 0) break;
        if (n + 1 < cap) out[n++] = (uint8_t)((a << 4) | b);
        s += 2;
    }
    out[n] = 0;                                       /* every caller of this gets a C string */
    return n;
}
static void outhex(const unsigned char *p, size_t n)
{
    for (size_t i = 0; i < n; i++) printf("%02x", p[i]);
}
typedef struct { orb_page_route_t rt[8]; char path[8][64]; char slug[32]; } rslot_t;
static rslot_t g_rs[16]; static int g_nrs;

static void req_reset(void)
{
    g_flush = 0; g_status[0] = 0; g_ctype[0] = 0; g_np = 0; g_nh = 0; g_blen = 0;
    g_nch = 0; g_mxch = 0; g_closed = 0; g_viol = 0; g_nih = 0;
    g_rb = NULL; g_rlen = 0; g_rcur = 0; g_osran = 0; g_appran = 0; g_apuri[0] = 0;
}
static void counters_reset(void) { g_preads = 0; g_maxpiece = 0; g_aborts = 0; g_activity = 0; }

static void say_req(int rc)
{
    /* Every value on this line can hold a space: the status phrase, the CSP. Hex keeps the
     * line's own separators meaningful, the same rule DRIVER_A follows for fixtures. */
    static char hb[8192];
    int hn = 0;
    hb[0] = 0;
    for (int i = 0; i < g_nh; i++)
        hn += snprintf(hb + hn, sizeof hb - (size_t)hn, i ? "~%s=%s" : "%s=%s",
                       g_hdr[i].k, g_hdr[i].v);
    printf("rc=%d st=", rc);
    outhex((const unsigned char *)g_status, strlen(g_status));
    printf(" ct=");
    outhex((const unsigned char *)g_ctype, strlen(g_ctype));
    printf(" hd=");
    if (g_nh == 0) printf("-"); else outhex((const unsigned char *)hb, strlen(hb));
    printf(" bd=");
    outhex(g_body, g_blen);
    printf(" nch=%d mxch=%ld cls=%d viol=%d osr=%d apr=%d apu=", g_nch, g_mxch, g_closed,
           g_viol, g_osran, g_appran);
    if (g_appran) outhex((const unsigned char *)g_apuri, strlen(g_apuri)); else printf("-");
    printf(" pn=%ld pmx=%ld ab=%ld act=%ld prs=%d pre=%d\n", g_preads, g_maxpiece, g_aborts,
           g_activity, g_presence, g_presence_entry);
    g_presence = g_presence_entry = 0;
    counters_reset();
    fflush(stdout);
}

static int load_region(const char *slug, const char *path, uint32_t crc, int mode)
{
    FILE *f = fopen(path, "rb");
    if (!f) return -1;
    fseek(f, 0, SEEK_END);
    const long sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *b = (uint8_t *)malloc((size_t)sz ? (size_t)sz : 1);
    if (!b || fread(b, 1, (size_t)sz, f) != (size_t)sz) { free(b); fclose(f); return -2; }
    fclose(f);
    regent_t *e = NULL;
    for (int i = 0; i < g_nreg; i++) if (strcmp(g_reg[i].slug, slug) == 0) { e = &g_reg[i]; break; }
    if (!e) {
        if (g_nreg >= MAXE) return -3;
        e = &g_reg[g_nreg++];
    }
    free(e->data);
    snprintf(e->slug, sizeof e->slug, "%s", slug);
    e->data = b; e->size = sz; e->crc = crc; e->mode = mode;
    return 0;
}

static int method_of(const char *c)
{
    switch (c[0]) {
    case 'g': return HTTP_GET;
    case 'p': return HTTP_POST;
    case 'u': return HTTP_PUT;
    case 'o': return HTTP_OPTIONS;
    case 'd': return HTTP_DELETE;
    default:  return (int)strtol(c, NULL, 10);
    }
}

int main(void)
{
    setvbuf(stdout, NULL, _IONBF, 0);          /* one line out per line in, always */
    static char line[1 << 19];
    static uint8_t argbuf[1 << 19];
    static char uribuf[512];
    static const char *hk[MXH], *hv[MXH];
    while (fgets(line, sizeof line, stdin)) {
        char *save = NULL;
        char *cmd = strtok_r(line, " \t\r\n", &save);
        if (!cmd) continue;
        char *a1 = strtok_r(NULL, " \t\r\n", &save);
        if (strcmp(cmd, "quit") == 0) break;
        if (strcmp(cmd, "seed") == 0) { g_seed = (uint32_t)strtoul(a1, NULL, 10); printf("OK\n"); }
        else if (strcmp(cmd, "card") == 0) { g_card = atoi(a1); printf("OK\n"); }
        else if (strcmp(cmd, "nomem") == 0) { g_nomem = atoi(a1); printf("OK\n"); }
        else if (strcmp(cmd, "pfail") == 0) {
            g_pf_k = strtol(a1, NULL, 10);
            g_pf_code = (int)strtol(strtok_r(NULL, " \t\r\n", &save), NULL, 0);
            printf("OK\n");
        }
        else if (strcmp(cmd, "app") == 0 && a1) {
            const char *crcs = strtok_r(NULL, " \t\r\n", &save);
            appent_t *e = NULL;
            for (int i = 0; i < g_napp; i++) if (strcmp(g_app[i].slug, a1) == 0) { e = &g_app[i]; break; }
            if (!e) { if (g_napp >= MAXE) { printf("ERR full\n"); continue; } e = &g_app[g_napp++]; }
            snprintf(e->slug, sizeof e->slug, "%s", a1);
            e->crc = (uint32_t)strtoul(crcs, NULL, 0);
            printf("OK\n");
        }
        else if (strcmp(cmd, "noapp") == 0 && a1) {
            for (int i = 0; i < g_napp; i++)
                if (strcmp(g_app[i].slug, a1) == 0) {
                    g_app[i] = g_app[--g_napp];
                    break;
                }
            printf("OK\n");
        }
        else if (strcmp(cmd, "region") == 0 && a1) {
            const char *fp = strtok_r(NULL, " \t\r\n", &save);
            const char *crcs = strtok_r(NULL, " \t\r\n", &save);
            const char *md = strtok_r(NULL, " \t\r\n", &save);
            if (strcmp(fp, "-") == 0) {                 /* drop the region for this slug */
                for (int i = 0; i < g_nreg; i++)
                    if (strcmp(g_reg[i].slug, a1) == 0) {
                        free(g_reg[i].data);
                        g_reg[i] = g_reg[--g_nreg];
                        break;
                    }
                printf("OK\n");
                continue;
            }
            const int r = load_region(a1, fp, (uint32_t)strtoul(crcs, NULL, 0), md ? atoi(md) : 0);
            printf(r == 0 ? "OK\n" : "ERR load %d\n", r);
        }
        else if (strcmp(cmd, "caps") == 0 && a1) {          /* caps <slug> <mask>: the app's grants */
            appent_t *e = app_of(a1);
            const char *ms = strtok_r(NULL, " \t\r\n", &save);
            if (!e || !ms) { printf("ERR caps\n"); continue; }
            e->caps = (uint32_t)strtoul(ms, NULL, 0);
            printf("OK\n");
        }
        else if (strcmp(cmd, "alias") == 0 && a1) {         /* alias <slug> <alias> */
            appent_t *e = app_of(a1);
            const char *al = strtok_r(NULL, " \t\r\n", &save);
            if (!e || !al) { printf("ERR alias\n"); continue; }
            snprintf(e->alias, sizeof e->alias, "%s", al);
            printf("OK\n");
        }
        else if (strcmp(cmd, "rslug") == 0) {               /* outside any handler, and inside h_os */
            const char *s = orb_page_route_slug();
            printf("RS now=%s os=%s\n", s ? s : "-", g_os_rslug);
        }
        else if (strcmp(cmd, "addcap") == 0 && a1) {        /* addcap <cap|-> path:method[:f|:h] ... */
            capset_t *cs = &g_cs[g_ncs < 4 ? g_ncs : 3];
            int n = 0;
            char *spec;
            while (n < 8 && (spec = strtok_r(NULL, " \t\r\n", &save)) != NULL) {
                char *colon = strchr(spec, ':');
                if (!colon) { n = -1; break; }
                *colon = 0;
                char *m = colon + 1, *fl = strchr(m, ':');
                if (fl) *fl++ = 0;
                snprintf(cs->path[n], sizeof cs->path[n], "%s", spec);
                cs->rt[n].path = cs->path[n];
                cs->rt[n].method = (httpd_method_t)method_of(m);
                cs->rt[n].handler = (fl && *fl == 'h') ? NULL : (fl && *fl == 'f') ? h_slug_fail : h_slug;
                n++;
            }
            if (n < 0) { printf("ERR spec\n"); continue; }
            const esp_err_t rc = strcmp(a1, "-") == 0
                ? orb_page_routes_add_cap(12, NULL, 0)
                : orb_page_routes_add_cap((unsigned)strtoul(a1, NULL, 0), cs->rt, (size_t)n);
            if (rc == ESP_OK && g_ncs < 4) g_ncs++;
            printf("ADD rc=%d\n", (int)rc);
        }
        else if (strcmp(cmd, "init") == 0) { orb_page_init(); printf("OK\n"); }
        else if (strcmp(cmd, "seal") == 0) { orb_page_seal(); printf("OK\n"); }
        else if (strcmp(cmd, "addnull") == 0 && a1) {
            printf("ADD rc=%d\n", (int)orb_page_routes_add(a1[0] == '-' ? NULL : a1, NULL, 0));
        }
        else if (strcmp(cmd, "add") == 0 && a1) {
            const int slot = g_nrs < 16 ? g_nrs : 15;
            rslot_t *rs = &g_rs[slot];
            int n = 0;
            char *spec;
            while (n < 8 && (spec = strtok_r(NULL, " \t\r\n", &save)) != NULL) {
                /* A "hex:" prefix names the path's own bytes, so the separator between the
                 * path and the method is the colon PAST the prefix, not the one inside it:
                 * splitting on the first colon made every hex path the literal "hex" and left
                 * the hex digits for the method, so no caller ever put a refused path — a dot,
                 * a double slash, a leading slash, the empty name — in front of the registry. */
                const int hexpath = strncmp(spec, "hex:", 4) == 0;
                char *colon = strchr(hexpath ? spec + 4 : spec, ':');
                if (!colon) { printf("ERR spec\n"); n = -1; break; }
                *colon = 0;
                char *m = colon + 1;
                char *nullh = strchr(m, ':');
                if (nullh) { *nullh = 0; }
                if (hexpath) {
                    const size_t k = unhex(spec + 4, argbuf, sizeof argbuf);
                    argbuf[k] = 0;
                    snprintf(rs->path[n], sizeof rs->path[n], "%.63s", (const char *)argbuf);
                } else {
                    snprintf(rs->path[n], sizeof rs->path[n], "%s", spec);
                }
                rs->rt[n].path = rs->path[n];
                rs->rt[n].method = (httpd_method_t)method_of(m);
                rs->rt[n].handler = (nullh && nullh[1] == 'h') ? NULL : h_live;
                n++;
            }
            if (n < 0) continue;
            if (a1[0] == '-') g_nrs++;                    /* NULL slug: no slot is kept */
            /* orb_page_routes_add keeps the pointers it is handed (§3.4), so the slug gets
             * copied into the row's own storage the way a firmware literal's is forever. */
            snprintf(rs->slug, sizeof rs->slug, "%.31s", a1);
            const esp_err_t rc = orb_page_routes_add(a1[0] == '-' ? NULL : rs->slug,
                                                     rs->rt, (size_t)n);
            if (rc == ESP_OK && a1[0] != '-') {
                g_nrs++;                                  /* the slot is the caller's now */
                for (int i = 0; i < n; i++)
                    if (rs->rt[i].handler == NULL) rs->rt[i].handler = h_live; /* keep add-live after nullh probes */
            }
            printf("ADD rc=%d\n", (int)rc);
        }
        else if (strcmp(cmd, "sess") == 0 && a1) {
            const char *tk = strtok_r(NULL, " \t\r\n", &save);
            if (g_nsess < 32 && tk) {
                snprintf(g_sess[g_nsess].slug, sizeof g_sess[g_nsess].slug, "%s", a1);
                snprintf(g_sess[g_nsess].tok, sizeof g_sess[g_nsess].tok, "%s", tk);
                g_nsess++;
            }
            printf("OK\n");
        }
        else if (strcmp(cmd, "unsess") == 0) { g_nsess = 0; printf("OK\n"); }
        else if (strcmp(cmd, "pass") == 0 && a1) {       /* pass <slug|-> <tok|->: the next req's */
            const char *tk = strtok_r(NULL, " \t\r\n", &save);
            g_force = 1;
            snprintf(g_fslug, sizeof g_fslug, "%s", a1);
            snprintf(g_ftok, sizeof g_ftok, "%s", tk ? tk : "-");
            printf("OK\n");
        }
        else if (strcmp(cmd, "agree") == 0 && a1) {      /* case 26: the core's read vs gal5's */
            static char au[600];
            const size_t k = unhex(a1, argbuf, sizeof argbuf);
            snprintf(au, sizeof au, "%.*s", (int)k, (const char *)argbuf);
            char cs[ORB_AUTH_PAGE_SLUG_MAX], ct[33], as[ORB_PAGE_SLUG_MAX], ar[ORB_PAGE_REST_MAX + 1];
            const int ck = orb_auth_page_target(au, cs, ct);
            orb_page_uri_t u;
            orb_page_parse_uri(au, &u);
            const bool api = orb_page_parse_api(au, as, ar);
            printf("AGREE ck=%d cs=%s ct=%s uk=%d us=%s useg=%s api=%d as=%s\n", ck,
                   cs[0] ? cs : "-", ct[0] ? ct : "-", (int)u.kind, u.slug[0] ? u.slug : "-",
                   u.seg[0] ? u.seg : "-", api ? 1 : 0, as[0] ? as : "-");
        }
        else if (strcmp(cmd, "has") == 0 && a1) {
            counters_reset();
            const int v = orb_page_has(a1);
            printf("HAS v=%d pn=%ld\n", v, g_preads);
            counters_reset();
        }
        else if (strcmp(cmd, "edhas") == 0 && a1) {          /* gal46: the editor question */
            counters_reset();
            const int v = orb_page_editor_has(a1);
            printf("ED v=%d pn=%ld\n", v, g_preads);
            counters_reset();
        }
        else if (strcmp(cmd, "req") == 0 && a1) {
            const int m = atoi(a1);
            char *uri = strtok_r(NULL, " \t\r\n", &save);
            char *oh = strtok_r(NULL, " \t\r\n", &save);
            char *xh = strtok_r(NULL, " \t\r\n", &save);
            char *mh = strtok_r(NULL, " \t\r\n", &save);
            char *ch = strtok_r(NULL, " \t\r\n", &save);
            char *lens = strtok_r(NULL, " \t\r\n", &save);
            char *bd = strtok_r(NULL, " \t\r\n", &save);
            req_reset(); counters_reset();
            int ni = 0;
            static const char *names[4] = { "Origin", "X-Orb-Page",
                                            "Access-Control-Request-Method",
                                            "Access-Control-Request-Headers" };
            static const char *vals[4];
            vals[0] = oh; vals[1] = xh; vals[2] = mh; vals[3] = ch;
            for (int i = 0; i < 4; i++) {
                if (!vals[i] || strcmp(vals[i], "-") == 0) continue;
                const size_t k = unhex(vals[i], argbuf, sizeof argbuf);
                argbuf[k] = 0;
                hk[ni] = names[i];
                hv[ni] = strdup((const char *)argbuf);
                ni++;
            }
            memcpy(g_hk, hk, sizeof hk);  /* keep the driver's arrays distinct from the fake's */
            for (int i = 0; i < ni; i++) { g_hk[i] = hk[i]; g_hv[i] = hv[i]; }
            g_nih = ni;
            const size_t blen = (bd && strcmp(bd, "-") != 0)
                              ? unhex(bd, (uint8_t *)g_body + (1 << 20), 1 << 18) : 0;
            /* the body lives at the top of the record buffer, out of the response's way */
            g_rb = g_body + (1 << 20); g_rlen = blen;
            unhex(uri, argbuf, sizeof argbuf); argbuf[sizeof argbuf - 1] = 0;
            snprintf(uribuf, sizeof uribuf, "%.511s", (const char *)argbuf);
            httpd_req_t req;
            memset(&req, 0, sizeof req);
            req.uri = uribuf;
            req.method = (httpd_method_t)m;
            req.content_len = (size_t)strtoull(lens, NULL, 10);
            esp_err_t rc;
            const int second_slash = (strncmp(uribuf, "/api/v1/apps/", 13) == 0)
                                   && strchr(uribuf + 13, '/') != NULL;
            {   /* the pass h_gate would hand over for this request */
                char ps[ORB_AUTH_PAGE_SLUG_MAX], pt[33];
                const char *want = NULL;
                const int pk = orb_auth_page_target(uribuf, ps, pt);
                if (pk == 1) want = pt[0] ? pt : NULL;
                if (pk == 2 && strncmp(uribuf, "/api/v1/apps/", 13) == 0 &&
                    (m == HTTP_GET || m == HTTP_POST))
                    for (int i = 0; i < ni; i++)
                        if (strcasecmp(hk[i], "X-Orb-Page") == 0) want = hv[i];
                int hit = -1;
                for (int i = 0; want && i < g_nsess; i++)
                    if (strcmp(g_sess[i].slug, ps) == 0 && strcmp(g_sess[i].tok, want) == 0) hit = i;
                if (g_force)
                    orb_page_set_pass(strcmp(g_fslug, "-") ? g_fslug : NULL,
                                      strcmp(g_ftok, "-") ? g_ftok : NULL);
                else if (hit >= 0) orb_page_set_pass(g_sess[hit].slug, g_sess[hit].tok);
                else orb_page_set_pass(NULL, NULL);
                g_force = 0;
            }
            if (strncmp(uribuf, "/apps/", 6) == 0 && m == HTTP_GET)
                rc = orb_page_h_page(&req);
            else if (m == HTTP_OPTIONS && strncmp(uribuf, "/api/v1/apps/", 13) == 0)
                rc = orb_page_h_preflight(&req);
            else if (second_slash && (m == HTTP_GET || m == HTTP_POST))
                rc = orb_page_h_api(&req);
            else {
                g_os_uri.method = (httpd_method_t)m;
                g_os_uri.uri = uribuf;
                req.user_ctx = &g_os_uri;
                orb_page_set_pass(NULL, NULL);       /* h_gate: no pass on an OS row */
                rc = orb_page_os_gate(&req);
            }
            orb_page_set_pass(NULL, NULL);           /* and h_gate clears it after every row */
            say_req((int)rc);
        }
        else printf("ERR cmd %s\n", cmd);
    }
    return 0;
}
"""

# ---- python side: build, drive, lint, check ----
HTTP_FILES = {
    "esp_err.h": HTTP_SHIM_ESP_ERR,
    "esp_log.h": HTTP_SHIM_ESP_LOG,
    "esp_attr.h": HTTP_SHIM_ATTR,
    "esp_heap_caps.h": HTTP_SHIM_HEAP,
    "sdkconfig.h": HTTP_SHIM_SDK,
    "esp_http_server.h": HTTP_SHIM_HTTPD,
}
E_OK, E_FAIL = 0, -1
E_NOMEM, E_ARG, E_STATE, E_SIZE, E_NF, E_VER = 0x101, 0x102, 0x103, 0x104, 0x105, 0x10A
GATE_FOREIGN = "{\"error\":\"an app's routes answer its own page only\"}"
GATE_TOKEN = ("{\"error\":\"this route answers its app's page only: open the page from the "
              "orb's settings\"}")
J_NOTALLOWED = "{\"error\":\"not allowed\"}"
J_OSGATE = "{\"error\":\"an app page may call only its own app's routes\"}"
J_NOROUTE = "{\"error\":\"no such route\"}"
# §3.3 rule 1, the design's own string. Typed here, not read out of the header: the scripted
# run proves the wire carries exactly this, lint_csp_header proves the header spells exactly
# this, and csp_breaches proves this string keeps a page talking to the orb alone.
CSP_VALUE = ("sandbox allow-scripts allow-forms; default-src 'self'; "
             "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
             "img-src 'self' data: blob:; media-src 'self' data: blob:; font-src 'self' data:; "
             "connect-src 'self'; worker-src 'self' blob:; frame-src 'none'; object-src 'none'; "
             "base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
PAGE_HDRS = {"Content-Security-Policy": CSP_VALUE, "X-Content-Type-Options": "nosniff",
             "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"}

# T-csp-orb-only: CSP3's fetch directives and the chain each falls back along when a policy
# leaves it out (default-src ends every chain; a directive with no chain left is unlimited).
# prefetch-src is gone from the spec, and Chromium judges <link rel=prefetch> by default-src,
# which its chain here says.
CSP_FETCH = {
    "connect-src": (), "img-src": (), "font-src": (), "media-src": (), "manifest-src": (),
    "object-src": (), "script-src": (), "style-src": (), "child-src": (), "prefetch-src": (),
    "script-src-elem": ("script-src",), "script-src-attr": ("script-src",),
    "style-src-elem": ("style-src",), "style-src-attr": ("style-src",),
    "frame-src": ("child-src",), "worker-src": ("child-src", "script-src"),
}
# The only sources a page may be granted: the orb itself, nothing, and the schemes that name
# bytes already in the browser. A host, a scheme (http:, ws:, https:), '*' or 'strict-dynamic'
# (which lets a loaded script load from anywhere) is a way out.
CSP_LOCAL = {"'self'", "'none'", "data:", "blob:", "'unsafe-inline'"}
# Navigation-ish directives that do NOT fall back to default-src: each must be spelled.
CSP_NAV = {"form-action": {"'self'", "'none'"}, "base-uri": {"'self'", "'none'"}}
# Every sandbox flag but these opens a door the policy cannot close: allow-same-origin gives the
# page the orb's own origin (every app's token readable), allow-popups and
# allow-top-navigation* navigate a context the page's CSP does not govern.
CSP_SANDBOX_OK = {"allow-scripts", "allow-forms"}


def csp_parse(policy):
    """{directive: [sources]} the way a browser reads one serialized policy: names
    case-insensitive, the FIRST occurrence of a name wins, empty items skipped."""
    out = {}
    for item in policy.split(";"):
        toks = item.split()
        if toks and toks[0].lower() not in out:
            out[toks[0].lower()] = toks[1:]
    return out


def csp_breaches(policy):
    """Every way the policy lets a page reach a host other than the one that served it."""
    bad = []
    if "," in policy:
        bad.append("more than one policy in one header")
    d = csp_parse(policy)
    if "sandbox" not in d:
        bad.append("no sandbox: the page runs with the orb's own origin")
    else:
        extra = sorted(set(d["sandbox"]) - CSP_SANDBOX_OK)
        if extra:
            bad.append("sandbox flags that let the page out: %s" % extra)
    if d.get("frame-ancestors") != ["'none'"]:
        bad.append("frame-ancestors is %r, not 'none'" % d.get("frame-ancestors"))
    for name in sorted(CSP_FETCH):
        chain = (name,) + CSP_FETCH[name] + ("default-src",)
        have = next((c for c in chain if c in d), None)
        if have is None:
            bad.append("%s is unlimited: neither it nor any fallback is set" % name)
            continue
        srcs = [s.lower() for s in d[have]]
        if not srcs:
            bad.append("%s (via %s) is an empty list, which a browser reads as 'none' only "
                       "where it is spelled; spell 'none'" % (name, have))
        out = sorted(set(srcs) - CSP_LOCAL)
        if out:
            bad.append("%s (via %s) reaches past the orb: %s" % (name, have, out))
    for name, ok in sorted(CSP_NAV.items()):
        srcs = [s.lower() for s in d.get(name, [])]
        if not srcs:
            bad.append("%s is not set, and it never falls back to default-src" % name)
        elif set(srcs) - ok:
            bad.append("%s reaches past the orb: %s" % (name, sorted(set(srcs) - ok)))
    for name in ("report-uri", "report-to"):
        if name in d:
            bad.append("%s: a violation report is a request to wherever it names" % name)
    return bad


def csp_header_value(text):
    """ORB_PAGE_CSP's value out of orb_page_rules.h: its adjacent string literals, joined the
    way the compiler joins them. None when the define is not there or not only literals."""
    m = re.search(r'#define[ \t]+ORB_PAGE_CSP[ \t]+((?:"(?:[^"\\\n]|\\.)*"[ \t]*(?:\\\n[ \t]*)?)+)'
                  r'[ \t]*(?:\n|$)', text)
    if m is None:
        return None
    return "".join(re.findall(r'"((?:[^"\\\n]|\\.)*)"', m.group(1)))


def lint_csp_header(text, design=None):
    """T-csp-orb-only on the header's text: the define is the design's string, and that
    string keeps a page talking to the orb alone."""
    v = csp_header_value(text)
    check(v is not None, "T-csp-orb-only: orb_page_rules.h defines ORB_PAGE_CSP as plain literals")
    check(v == CSP_VALUE, "T-csp-everywhere: ORB_PAGE_CSP is the design's string (got %r)" % v)
    for b in csp_breaches(v or ""):
        check(False, "T-csp-orb-only: ORB_PAGE_CSP: " + b)
    if design is not None:
        sec = design[design.index("### 3.3"):design.index("### 3.4")]
        check("`Content-Security-Policy: %s`" % CSP_VALUE in sec,
              "T-csp-everywhere: §3.3 rule 1 names the header's policy verbatim")


# Each one opens a way out (or loses a rule) in the header's text; lint_csp_header must refuse
# it, and csp_breaches alone must refuse every one marked True (the semantic judge on its own,
# not only the string compare).
CSP_MUT = [
    ("connect-src: any host", "connect-src 'self';", "connect-src *;", True),
    ("connect-src: a named host beside the orb", "connect-src 'self';",
     "connect-src 'self' http://example.com;", True),
    ("connect-src: every WebSocket", "connect-src 'self';", "connect-src 'self' ws: wss:;", True),
    ("default-src gone: connect, manifest and prefetch unlimited",
     "forms; default-src 'self'; ", "forms; ", True),
    ("default-src: https: everywhere it is the fallback", "default-src 'self';",
     "default-src 'self' https:;", True),
    ("img-src: an image from anywhere", "img-src 'self' data: blob:;", "img-src *;", True),
    ("script-src: 'strict-dynamic' lets a loaded script load from anywhere",
     "script-src 'self' 'unsafe-inline';", "script-src 'self' 'unsafe-inline' 'strict-dynamic';",
     True),
    ("style-src: a stylesheet from http:", "style-src 'self' 'unsafe-inline';",
     "style-src 'self' 'unsafe-inline' http:;", True),
    ("font-src: a font from a CDN", "font-src 'self' data:;",
     "font-src 'self' data: https://fonts.example;", True),
    ("media-src: audio from anywhere", "media-src 'self' data: blob:;", "media-src *;", True),
    ("worker-src: a worker script from anywhere", "worker-src 'self' blob:;",
     "worker-src 'self' blob: *;", True),
    ("frame-src: a frame from anywhere", "frame-src 'none';", "frame-src *;", True),
    ("object-src: a plugin from anywhere", "object-src 'none';", "object-src http:;", True),
    ("form-action gone: a form posts anywhere", "form-action 'self'; ", "", True),
    ("form-action: any host", "form-action 'self';", "form-action *;", True),
    ("base-uri gone", "base-uri 'self'; ", "", True),
    ("base-uri: any host", "base-uri 'self';", "base-uri *;", True),
    ("frame-ancestors: any document may frame a page", "frame-ancestors 'none'",
     "frame-ancestors *", True),
    ("frame-ancestors gone", "; frame-ancestors 'none'", "", True),
    ("sandbox: allow-same-origin hands the page the orb's origin", "sandbox allow-scripts",
     "sandbox allow-same-origin allow-scripts", True),
    ("sandbox: allow-popups opens a window the policy does not govern", "allow-forms;",
     "allow-forms allow-popups;", True),
    ("sandbox: allow-top-navigation", "allow-forms;", "allow-forms allow-top-navigation;", True),
    ("sandbox gone", "sandbox allow-scripts allow-forms; ", "", True),
    ("a report-uri: violations reported to a host", "frame-ancestors 'none'",
     "frame-ancestors 'none'; report-uri http://example.com/r", True),
    ("a second policy beside the first", "frame-ancestors 'none'",
     "frame-ancestors 'none', connect-src *", True),
    ("an earlier connect-src * shadows the later 'self'", "default-src 'self';",
     "connect-src *; default-src 'self';", True),
    ("the define is no longer the design's string (a harmless reorder)",
     "frame-src 'none'; object-src 'none';", "object-src 'none'; frame-src 'none';", False),
]


def csp_mutation_pass(hdr_src):
    """Every CSP_MUT mutant is refused by the header lint, and the ones that open a way out
    by csp_breaches alone."""
    global fails
    caught = 0
    for label, old, new, semantic in CSP_MUT:
        if hdr_src.count(old) != 1:
            print("MISSED  csp: %s (the anchor appears %d times)" % (label, hdr_src.count(old)))
            continue
        mut = hdr_src.replace(old, new)
        fails = 0
        lint_csp_header(mut)
        bit = fails > 0
        sem = bool(csp_breaches(csp_header_value(mut) or ""))
        if bit and (sem or not semantic):
            caught += 1
            print("BIT     csp: %-49s (%s)" % (label, "lint and semantics" if sem else "lint"))
        else:
            print("MISSED  csp: %s (lint %s, semantics %s)" % (label, bit, sem))
    fails = 0
    return caught
SENT_NOPAGE = b"no page for this app"
SENT_NOCARD = b"there is no card in the orb"
SENT_BUSY = b"the card is busy: reload in a moment"
SENT_VERSION = (b"the card holds a different build of this app than the one installed: "
                b"install it again")
SENT_DAMAGED = b"this app's page is damaged on the card: install the app again"
SENT_NOMEM = b"the orb is short of memory: reload in a moment"


def tok_from_seed(seed):
    return "".join("%02x" % ((seed + i) & 0xFF) for i in range(16))


def build_http(tmp, page_c=None):
    """The shipped orb_page.c (or a mutated copy) + gal5-1's two .c files + the fakes."""
    shim = os.path.join(tmp, "shim2")
    os.makedirs(shim, exist_ok=True)
    for name, text in HTTP_FILES.items():
        p = os.path.join(shim, name)
        if not os.path.exists(p):
            open(p, "w").write(text)
    fake_c = os.path.join(tmp, "httpfake.c")
    open(fake_c, "w").write(HTTP_FAKE_C)
    page_src = PAGE_C if page_c is None else page_c
    args = ["gcc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-fsanitize=address",
            "-I", shim, "-I", P("main", "page"), "-I", P("main", "net"), "-I", P("main", "app")]
    core = [P("main", "net", "orb_auth.c"), P("main", "net", "orb_crypto.c"),
            P("main", "app", "orb_json.c")]          # page-auth: the core's verdict and parse
    r = subprocess.run(args + [page_src, RULES_C, ZIP_C, fake_c] + core +
                       ["-o", os.path.join(tmp, "httpdrv")], capture_output=True, text=True)
    return r.stderr if r.returncode else ""


class Http:
    """The line-protocol driver over the fake httpd. One process, one boot."""

    def __init__(self, exe, errlog):
        self.err = errlog
        self.p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=open(errlog, "wb"), text=True, bufsize=1)

    def ask(self, line):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        out = self.p.stdout.readline()
        if not out:
            tail = ""
            try:
                tail = open(self.err, errors="replace").read()[-1500:]
            except OSError:
                pass
            raise SystemExit("the http driver died on: " + line[:80] + "\n" + tail)
        EXTRA["line"] = line[:300] + " -> " + out.strip()[:200]
        return out.strip()

    def close(self):
        try:
            self.p.stdin.write("quit\n")
            self.p.stdin.flush()
        except Exception:                                    # noqa: BLE001
            pass
        self.p.wait(timeout=30)


def hexarg(v):
    """A driver argument: bytes or str go hex, None is the absent spelling."""
    return v.encode().hex() if isinstance(v, str) else bytes(v).hex()


def parse_resp(line):
    out = {}
    for tok in line.split(" "):
        k, _, v = tok.partition("=")
        out[k] = v
    out["st"] = bytes.fromhex(out["st"]).decode()
    out["ct"] = bytes.fromhex(out["ct"]).decode()
    raw = out["hd"]
    hd = {}
    if raw not in ("-", ""):
        for pair in bytes.fromhex(raw).decode().split("~"):
            k, _, v = pair.partition("=")
            hd[k] = v
    out["hd"] = hd
    out["bd"] = bytes.fromhex(out["bd"])
    for k in ("rc", "nch", "cls", "viol", "osr", "apr", "pn", "pmx", "ab", "mxch", "act", "prs", "pre"):
        out[k] = int(out[k])
    out["apu"] = bytes.fromhex(out["apu"]).decode() if out["apu"] != "-" else ""
    return out

# ---- the lints gal5-2 adds (each one is a mutant target) ----
def _code_of(src):
    return re.sub(r"//[^\n]*", " ", re.sub(r"/\*[\s\S]*?\*/", " ", src))


def _fn_body(text, signature):
    i = text.find(signature)
    if i < 0:
        return None
    k = text.find("{", i)
    if k < 0:
        return None
    depth = 0
    for j in range(k, len(text)):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return text[i:j + 1]
    return None


def lint_page_text(text):
    """The rules orb_page.c must keep, judged on the text that was just compiled (the
     mutation run hands these functions the mutated source, so each one bites)."""
    bad = []
    code = _code_of(text)
    check(text.count("ORB_PAGE_CSP") == 1,
          "T-csp-everywhere: ORB_PAGE_CSP appears exactly once in orb_page.c (the helper)")
    check(code.count('"Content-Security-Policy"') == 1,
          "T-csp-everywhere: the header name is set in exactly one place")
    check("orb_grant_ok" not in code,
          "§71: orb_page.c never calls orb_grant_ok (it counts a call and logs a denial)")
    for word in ("malloc", "calloc", "free"):
        found = re.search(r"(^|[^_A-Za-z0-9])" + word + r"\s*\(", code)
        check(found is None, "ruling 13: no bare %s( in orb_page.c (%r)" % (word, code[max(
            0, found.start()):found.start() + 40] if found else ""))
        if found is not None:
            bad.append("bare " + word + "(")
    check("orb_sd_lock" not in code, "no card lock is taken in orb_page.c at all")
    # every file-scope array is const or EXT_RAM_BSS_ATTR
    depth = 0
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "//", "/*", "*")):
            continue
        opens, closes = stripped.count("{"), stripped.count("}")
        if depth == 0 and re.match(r"^[\w_ \t\*]*\bstatic\b[^;]*\[[^\]]+\]\s*(=|;)", stripped):
            ok = ("const" in stripped.split("[")[0]) or ("EXT_RAM_BSS_ATTR" in stripped)
            check(ok, "file-scope array at file scope must be const or EXT_RAM_BSS_ATTR: %r"
                       % stripped[:60])
        depth += opens - closes
    # no stack buffer over 160 B in any frame
    for m in re.finditer(r"\b(?:char|uint8_t|int8_t|unsigned char)\s+(\w+)\s*\[([^\]]+)\]", code):
        name, size = m.group(1), m.group(2).strip()
        if re.fullmatch(r"\d+", size):
            check(int(size) <= 160, "stack buffer %s[%s] is over the 160 B handler budget"
                  % (name, size))
        else:
            check("ORB_PAGE_MEMBER_MAX" in size or "ORB_PAGE_SLUG_MAX" in size
                  or "ORB_PAGE_REST_MAX" in size or "ORB_PAGE_TOKEN_LEN" in size
                  or "ORB_PZ_GZ_HEAD" in size,
                  "stack buffer %s[%s] names a known-small bound" % (name, size))
    # the owner seam is called where §3.6 says it is
    gate = _fn_body(text, "esp_err_t orb_page_os_gate(httpd_req_t *req)")
    api = _fn_body(text, "esp_err_t orb_page_h_api(httpd_req_t *req)")
    check(gate is not None and api is not None, "the gate and the dispatcher are where the lint looks")
    check(gate is not None and "orb_page_owner_ok" not in gate,
          "page-auth §3.4: orb_page_os_gate does not ask the page seam (K2 judged the OS route)")
    check(api is not None and "orb_page_owner_ok(slug)" in api,
          "the owner seam is called in orb_page_h_api, on the slug it parsed")
    # page-auth §3.4: the token table is gone and the page server mints nothing
    for word in ("tok_need", "tok_peek", "s_tok", "tokslot_t", "orb_page_os_random"):
        check(re.search(r"\b" + word + r"\b", code) is None,
              "page-auth §3.4: %s is gone from orb_page.c — the page server mints nothing" % word)
    check(re.search(r"EXT_RAM_BSS_ATTR static char s_pass_slug\[", text) is not None and
          re.search(r"EXT_RAM_BSS_ATTR static char s_pass_tok\[", text) is not None,
          "page-auth §3.4: the pass is two PSRAM statics")
    # the four page headers are set before every status: one helper, called first in h_page
    hp = _fn_body(text, "esp_err_t orb_page_h_page(httpd_req_t *req)")
    check(hp is not None and hp.find("page_hdrs(req)") < hp.find("page_send(")
          and hp.count("page_hdrs(req)") == 1,
          "page_hdrs runs first in h_page, before any status is set")
    return bad


def lint_os_text(text):
    """orb_page_os.c is the OS seam: it includes the OS, pins the two design numbers, and
     takes no card lock and sets no header itself."""
    bad = []
    code = _code_of(text)
    for inc in ('"orb_app.h"', '"orb_sd.h"', '"orb_jobs.h"', '"orb_app_install.h"',
                '"lwip/sockets.h"'):
        check(inc in text, "orb_page_os.c includes %s — the OS facts live here" % inc)
    check("orb_sd_lock" not in code, "orb_page_os.c takes no card lock either")
    check(re.search(r"_Static_assert\s*\(\s*ORB_PAGE_APPS_MAX\s*>=\s*ORB_APP_CAP", code) is not None,
          "orb_page_os.c asserts ORB_PAGE_APPS_MAX >= ORB_APP_CAP")
    check(re.search(r"_Static_assert\s*\(\s*ORB_PAGE_PIECE\s*==\s*ORB_APP_REGION_PIECE"
                    r"\s*&&\s*ORB_PAGE_PIECE\s*==\s*ORB_PZ_CD_MAX", code) is not None,
          "orb_page_os.c pins the piece to the region door and to the zip reader")
    fn = _fn_body(text, "void orb_page_os_free(void *p)")
    check(fn is not None and "heap_caps_free" in fn, "the free wrapper wraps heap_caps_free")
    fn = _fn_body(text, "void *orb_page_os_alloc(size_t n)")
    check(fn is not None and "MALLOC_CAP_SPIRAM" in fn and "MALLOC_CAP_8BIT" in fn,
          "the alloc wrapper asks for PSRAM, 8-bit addressable (ruling 13)")
    return bad


def lint_install_pread(text):
    """orb_app_region_pread: the bounds and the order §3.3/§3.4 give it, and the two
     things it must never do (touch httpd, hold the lock across anything)."""
    bad = []
    fn = _fn_body(text, "esp_err_t orb_app_region_pread(")
    check(fn is not None, "orb_app_region_pread exists in orb_app_install.c")
    if fn is None:
        return ["no orb_app_region_pread"]
    code = _code_of(fn)
    check(re.search(r"n > ORB_APP_REGION_PIECE \|\|", code) is not None,
          "region_pread refuses n > ORB_APP_REGION_PIECE before it reads")
    checks = [code.find(x) for x in ("orb_app_upload_busy()",
                                     "orb_sd_ensure_mounted()", "orb_sd_lock()")]
    check(all(c >= 0 for c in checks) and checks == sorted(checks)
          and all(0 <= c < checks[2] for c in checks[:2]),
          "upload and mount are both checked before the lock, in that order (there is no "
          "USB gate: the shared-card answer died with the live handover)")
    check("httpd_" not in code, "orb_app_region_pread never touches httpd — no send hides in a lock")
    check("close(fd)" in code and code.count("orb_sd_unlock()") >= 8,
          "every one of the eight exits closes the fd and drops the lock")
    return bad


def http_lints(page=None, osc=None, inst=None, cm=None):
    """The disk-level versions: the CSP is one string in one place, no other file of
     main/ names the header, the purity of the seam holds, and the build ships the files.
     The four texts can be handed in mutated — the lint mutants ride the same checks."""
    page = open(PAGE_C).read() if page is None else page
    osc = open(OS_C).read() if osc is None else osc
    inst = open(INSTALL_C).read() if inst is None else inst
    cm = open(CMAKE).read() if cm is None else cm
    http_lints.bad = []
    http_lints.bad += lint_page_text(page)
    # ruling 28 (owner 2026-11-19): every app page file and every app route marks the page in use,
    # first thing, so the gallery stands still while it is served
    for fn in ("orb_page_h_page", "orb_page_h_api"):
        mm = re.search(r"esp_err_t " + fn + r"\(httpd_req_t \*req\)\s*\{\s*orb_page_os_activity\(\);", page)
        check(mm is not None, "%s calls orb_page_os_activity() first (ruling 28)" % fn)
    http_lints.bad += lint_os_text(osc)
    http_lints.bad += lint_install_pread(inst)
    # no Content-Security-Policy literal anywhere else in main/'s sources
    subs = {PAGE_C: page, OS_C: osc, INSTALL_C: inst}
    hits = []
    for dirpath, _dirs, files in os.walk(P("main")):
        for f in files:
            if f.endswith((".c", ".h")):
                p = os.path.join(dirpath, f)
                src = subs.get(p)
                if src is None:
                    src = open(p, errors="replace").read()
                if '"Content-Security-Policy"' in src:
                    hits.append(p)
    check(hits == [PAGE_C], "the CSP literal exists once in main/, in orb_page.c: %s" % hits)
    # main/page purity: the OS headers belong to orb_page_os.c alone
    for f in ("orb_page.c", "orb_page_rules.c", "orb_page_zip.c"):
        src = subs.get(P("main", "page", f))
        if src is None:
            src = open(P("main", "page", f)).read()
        for inc in ('"orb_app.h"', '"orb_sd.h"', '"orb_jobs.h"', '"orb_app_install.h"',
                    '"esp_random.h"', '"lwip', "sockets.h"):
            check(inc not in src, "%s includes no OS header (%s)" % (f, inc))
        check("orb_sd_lock" not in _code_of(src), "no card lock in main/page/%s" % f)
    check('"page/orb_page.c"' in cm, "main/CMakeLists.txt builds the page server")
    check('"page/orb_page_os.c"' in cm, "main/CMakeLists.txt builds the OS seam")
    door = open(INSTALL_H).read()
    check("esp_err_t orb_app_region_pread(" in door,
          "orb_app_install.h declares the region door the page server rides on, in full")
    check("uint32_t editor_crc" in door and "uint32_t *region_size" in door,
          "the door's declaration reports the region's size and takes the build it re-checks")
    # §3.3's sentences are the design's words, not a paraphrase: same text, both sides.
    doc = open(DESIGN_MD).read()
    sec = doc[doc.index("### 3.3"):doc.index("### 3.4")]
    for s in (SENT_NOPAGE, b"not found", SENT_NOCARD, SENT_BUSY,
              SENT_VERSION, SENT_DAMAGED):
        check(s.decode() in sec,
              "§3.3's sentence %r really is the design's own sentence" % s[:34].decode())
        check('"%s"' % s.decode() in page,
              "orb_page.c speaks %r verbatim, as a plain body" % s[:34].decode())

# ---- the checks: one scripted run over the fake httpd ----
GM, PM, OM = 1, 3, 6          # HTTP_GET, HTTP_POST, HTTP_OPTIONS — http_parser's values


def http_req(h, method, uri, o=None, x=None, m=None, hh=None, ln=0, body=b""):
    def e(v):
        return "-" if v is None else hexarg(v)
    return parse_resp(h.ask("req %d %s %s %s %s %s %d %s"
                            % (method, hexarg(uri), e(o), e(x), e(m), e(hh), ln,
                               e(body) if body else "-")))


SEEN = {"csp": 0, "redir": 0}


def note_page(what, r, uri):
    """Every /apps/ response, whatever its status, carries the four headers (§3.3 step 1)."""
    if not uri.startswith("/apps/"):
        return
    SEEN["csp"] += 1
    for k, v in PAGE_HDRS.items():
        check(r["hd"].get(k) == v, "T-csp-everywhere: %s carries %s=%s (got %r)"
              % (what, k, v, r["hd"].get(k)))
    check(r["viol"] == 0, "T-csp-everywhere: %s sets nothing after the bytes start" % what)


def note_redir(what, r, uri):
    if r["st"] == "302 Found":
        SEEN["redir"] += 1
        check(not any(k.lower().startswith("access-control") for k in r["hd"]),
              "T-redirect-opaque: %s: a 302 never carries CORS (%s)" % (what, r["hd"]))


def parse_kv(line):
    """`HAS v=1 pn=0` -> (1, 0)."""
    d = {}
    for tok in line.split(" ")[1:]:
        k, _, v = tok.partition("=")
        d[k] = int(v)
    return d["v"], d["pn"]


def http_checks(h, reg):
    """The twenty ids of §3.6, request by request. `reg` maps a fixture tag to the file
    path of the region bytes; every region rides with an editor_crc the fake agrees to."""
    def region(slug, tag, crc, mode=0):
        check(h.ask("region %s %s %d %d" % (slug, reg[tag], crc, mode)) == "OK",
              "the fake serves region %s for %s" % (tag, slug))

    h.ask("seed 1000")
    h.ask("card 0")
    h.ask("app pagea 43521")                       # 0xAA01
    region("pagea", "a", 43521)
    h.ask("app pageb 48129")                       # 0xBB01
    region("pageb", "b", 48129)
    h.ask("app pagec 52225")                       # 0xCC01: installed, region, no index
    region("pagec", "nx", 52225)
    h.ask("app paged 56833")                       # 0xDD01: for the -1/READY cache turn
    region("paged", "b", 56833)
    h.ask("app pagefix 61441")                     # 0xF001
    region("pagefix", "fix", 61441)

    # --------------------------------------------------------------- T-registry --
    def add(spec):
        return int(h.ask("add " + spec).split("=")[1])
    check(add("pagea ping:g echo:p") == E_OK, "the registry takes pagea's two routes")
    check(add("pageb ping:g") == E_OK, "the registry takes pageb's one route")
    check(h.ask("init").startswith("OK"), "orb_page_init runs")
    check(h.ask("add pagefix ping:g").endswith(str(E_ARG)),
          "T-registry: orb_page_init's fixture slug reads as registered (its echo works below)")
    check(add("addnothing") == E_ARG and add("- ping:g") == E_ARG,
          "T-registry: a NULL slug or no routes is INVALID_ARG (addnull: %d)"
          % int(h.ask("addnull pagea").split("=")[1]))
    check(add("UPPER ping:g") == E_ARG and add("bad-slug ping:g") == E_ARG,
          "T-registry: a bad slug is refused")
    check(add("pagea more:g") == E_ARG, "T-registry: a second registration of a slug is refused")
    check(add("pg1 hex:%s:g" % hexarg("a.b")) == E_ARG and add("pg1 x:u") == E_ARG
          and add("pg1 x:o") == E_ARG, "T-registry: a bad path, PUT and OPTIONS are refused")
    check(add("pg1 x:g:h") == E_ARG, "T-registry: a NULL handler is refused")
    check(add("pg1 x:g x:g") == E_ARG, "T-registry: a duplicate within the call is refused")
    check(add("pg1 x:p x:g") == E_OK, "T-registry: the same path with two methods is one legal row pair")
    check(add("pg2") == E_ARG, "T-registry: no routes is no registration")
    # §3.4's vetting reaches the PATH a registrant names, not only the shape of a URI: every
    # form orb_page_rest_ok refuses is refused before a slot is kept, whatever the caller's
    # method or handler. The first four names are the ones the loop below registers anyway, so
    # that loop doubles as this rule's other half — a refusal keeps no slot, and the same slug
    # takes its clean row a line later. The pgb* names belong to nothing else in the run.
    for s, bad, why in (("pg3", "a.b", "a dot belongs to a member name, not a route"),
                        ("pg4", "a//b", "an empty segment"),
                        ("pg5", "/abs", "a leading slash"),
                        ("pg8", "x" * 33, "over the 32-byte route cap"),
                        ("pgb1", "../x", "a walk out of the app"),
                        ("pgb2", "%2e", "a percent, however it is spelled"),
                        ("pgb3", "", "no path at all"),
                        ("pgb4", "UP", "upper case"),
                        ("pgb5", "trail/", "a trailing slash")):
        rc = add("%s hex:%s:g" % (s, hexarg(bad)))
        check(rc == E_ARG, "T-registry: %s's route path %r is refused with INVALID_ARG (%s) — "
                           "orb_page_routes_add vets what the caller names, as the URI door does "
                           "(add answered %d)" % (s, bad, why, rc))
        r = http_req(h, OM, "/api/v1/apps/%s/%s" % (s, bad), o=b"null", m=b"GET")
        check(r["st"] == "404 Not Found" and r["bd"].decode() == J_NOROUTE and r["hd"] == {}
              and r["apr"] == 0,
              "T-registry: and the refused path %r is no door either — an OPTIONS for it answers "
              "the 404 sentence with no CORS header and runs nothing (st=%r bd=%r hd=%r)"
              % (bad, r["st"], r["bd"][:40], r["hd"]))
    # The loop fills the table to the header's 8; every refusal above kept nothing, so each of
    # these four slugs still takes its one clean row (the mutant that skips the path veto has
    # already spent the slot by now, and answers INVALID_ARG here instead).
    for s in ("pg3", "pg4", "pg5", "pg8"):         # the table now holds 8 slugs
        check(add("%s ping:g" % s) == E_OK, "the registry takes %s" % s)
    # What one of those rows actually holds: the clean route, and nothing else. pg3's row is
    # registered, so its preflight passes once the slug is installed — the refused "a.b" is not
    # in the table, and a call for it stays the 404 it was. A preflight reads no card, so the
    # app row alone is enough to stand at this door.
    h.ask("app pg3 43522")
    r = http_req(h, OM, "/api/v1/apps/pg3/ping", o=b"null", m=b"GET",
                 hh=b"x-orb-page, content-type")
    check(r["st"] == "204 No Content" and r["bd"] == b"" and r["pn"] == 0
          and r["hd"].get("Access-Control-Allow-Origin") == "null",
          "T-registry: pg3's refused path registered nothing: the one row it does hold answers "
          "its preflight (st=%r acao=%r)" % (r["st"], r["hd"].get("Access-Control-Allow-Origin")))
    r = http_req(h, OM, "/api/v1/apps/pg3/a.b", o=b"null", m=b"GET")
    check(r["st"] == "404 Not Found" and r["bd"].decode() == J_NOROUTE and r["hd"] == {},
          "T-registry: and pg3/a.b is still the 404 it was refused as, with no CORS header "
          "(st=%r hd=%r)" % (r["st"], r["hd"]))
    h.ask("noapp pg3")
    check(add("pg6 ping:g") == E_NOMEM, "T-registry: the ninth slug is NO_MEM")
    r = http_req(h, OM, "/api/v1/apps/pg6/ghost", o=b"null", m=b"GET")
    check(r["rc"] == E_OK and r["st"] == "404 Not Found" and r["bd"].decode() == J_NOROUTE
          and not any(k.lower().startswith("access-control") for k in r["hd"]),
          "T-registry: a refused call kept nothing (preflight of pg6 is a 404)")
    r = http_req(h, OM, "/api/v1/apps/pagea/ping", o=b"null", m=b"GET")
    check(r["st"] == "204 No Content", "T-registry: pagea's routes survived every refusal")
    check(h.ask("seal").startswith("OK"), "orb_page_seal runs")
    check(add("pg7 ping:g") == E_STATE, "T-registry: after the seal everything is INVALID_STATE")
    check(h.ask("addnull pagea").endswith(str(E_STATE)),
          "DECISION: the seal answers before the argument vetting")

    # ------------------------------------------------------------ T-token-shape --
    # page-auth-design §3.4: the page server mints nothing. The entry is a 302 to the orb's own
    # page, /#open=<slug>, whatever sessions are live; the tokens below are the K2 core's (its
    # signed open made them), handed to the page server as h_gate hands them: `sess`.
    TOK_A, TOK_B, TOK_F = tok_from_seed(34), tok_from_seed(100), tok_from_seed(200)
    for slug, tok in (("pagea", TOK_A), ("pageb", TOK_B), ("pagefix", TOK_F)):
        check(h.ask("sess %s %s" % (slug, tok)) == "OK", "the core holds a session for " + slug)
    for uri in ("/apps/pagea/", "/apps/pagea"):
        r = http_req(h, GM, uri)
        check(r["st"] == "302 Found" and r["hd"].get("Location") == "/#open=pagea"
              and r["bd"] == b"",
              "T-token-shape: %s 302s to /#open=pagea and carries no token (got %r)"
              % (uri, r["hd"].get("Location")))
        check(r["prs"] == 0 and r["pre"] == 0,
              "§68: the entry opens nothing now — the signed open reports the page (prs=%d)"
              % r["prs"])
        note_page("entry 302", r, "/apps/pagea/")
        note_redir("entry", r, "/apps/pagea/")
    h.ask("pass pagea " + TOK_A)
    r = http_req(h, GM, "/apps/pagea/")
    check(r["st"] == "302 Found" and r["hd"].get("Location") == "/#open=pagea",
          "T-token-shape: even with the core's pass for pagea the entry mints nothing")
    r = http_req(h, GM, "/apps/pagefix/")
    check(r["st"] == "302 Found" and r["hd"].get("Location") == "/#open=pagefix",
          "T-echo: the fixture page's entry is the same 302 (init registered it)")
    r = http_req(h, GM, "/apps/pagec/")
    check(r["st"] == "404 Not Found" and r["bd"] == SENT_NOPAGE,
          "T-not-installed: the entry of an app with no page is still its 404, not a 302")
    check(re.fullmatch(r"[0-9a-f]{32}", TOK_A) is not None, "T-token-shape: 32 lowercase hex")
    check(len({TOK_A, TOK_B, TOK_F}) == 3, "T-token-shape: three slugs, three different tokens")

    # ----------------------------------------------------------- T-stale-token ---
    for seg, what in (("notatoken", "a non-hex seg"), (TOK_B, "pageb's token under pagea"),
                      ("0" * 32, "a wrong well-formed token"), ("0" * 31, "31 hex digits"),
                      ("zz" * 32, "a 64-char seg over the cap")):
        r = http_req(h, GM, "/apps/pagea/%s/index.html" % seg)
        check(r["st"] == "302 Found" and r["hd"].get("Location") == "/apps/pagea/"
              and r["bd"] == b"" and r["viol"] == 0,
              "T-stale-token: %s redirects to the untokened entry (st=%r loc=%r)"
              % (what, r["st"], r["hd"].get("Location")))
        note_page("stale 302", r, "/apps/pagea/")
        note_redir("stale", r, "/apps/pagea/")
    r = http_req(h, GM, "/apps/pagea/%s" % TOK_B)
    check(r["st"] == "302 Found" and r["hd"].get("Location") == "/apps/pagea/",
          "T-stale-token: a DIR seg that is another page's token returns the entry")
    r = http_req(h, GM, "/apps/pagea/%s" % TOK_A)
    check(r["st"] == "302 Found" and r["hd"].get("Location") == "/apps/pagea/" + TOK_A + "/",
          "§3.2: /apps/<slug>/<token> (no slash) 302s to the tokened directory")
    # page-auth §3.4: a pass for another slug, or with another token, is no pass for this file.
    for ps, pt, what in (("pageb", TOK_A, "a pass for pageb carrying pagea's token"),
                         ("pagea", TOK_B, "pagea's pass with another token"),
                         ("-", "-", "no pass at all")):
        h.ask("pass %s %s" % (ps, pt))
        r = http_req(h, GM, "/apps/pagea/%s/index.html" % TOK_A)
        check(r["st"] == "302 Found" and r["hd"].get("Location") == "/apps/pagea/" and r["pn"] == 0,
              "T-stale-token: %s: the file redirects to the entry and reads no card (st=%r loc=%r)"
              % (what, r["st"], r["hd"].get("Location")))
        h.ask("pass %s %s" % (ps, pt))
        r = http_req(h, GM, "/apps/pagea/%s" % TOK_A)
        check(r["st"] == "302 Found" and r["hd"].get("Location") == "/apps/pagea/",
              "T-stale-token: %s: the directory falls back to the entry" % what)
    h.ask("pass pagea " + TOK_A)
    r = http_req(h, GM, "/apps/pagea/%s/orb-page.js" % TOK_B)
    check(r["st"] == "302 Found" and r["hd"].get("Location") == "/apps/pagea/",
          "T-stale-token: the pass's token must be the path's: a pass alone opens no file")
    # ------------------------------------------------------- T-gzip and the 200s --
    def member(path):
        return http_req(h, GM, "/apps/pagea/%s/%s" % (TOK_A, path))

    r = member("")
    check(r["rc"] == E_OK and r["st"] == "200 OK" and r["ct"] == "text/html; charset=utf-8"
          and r["hd"].get("Content-Encoding") == "gzip" and r["cls"] == 1,
          "T-gzip: page/index.html rides as 200 gzip (st=%r ct=%r ce=%r)"
          % (r["st"], r["ct"], r["hd"].get("Content-Encoding")))
    check(gzip.decompress(r["bd"]) == SRC_A, "T-gzip: the index inflates to its source")
    check(r["viol"] == 0 and r["nch"] >= 1, "the 200 went out in chunks, one status line")
    note_page("200 index", r, "/apps/pagea/")
    r = http_req(h, GM, "/apps/pagea/%s/" % TOK_A, o=b"null")
    check(r["hd"].get("Access-Control-Allow-Origin") == "null"
          and r["hd"].get("Vary") == "Origin",
          "§3.3 step 5: a null-Origin 200 adds ACAO null and Vary: Origin (%s)" % r["hd"])
    r = http_req(h, GM, "/apps/pagea/%s/" % TOK_A, o=b"http://orb.lan")
    check(r["st"] == "200 OK" and "Access-Control-Allow-Origin" not in r["hd"],
          "§3.3 step 5: a real Origin reads the file (it is same-origin to nothing) but gets no CORS")
    r = member("app.css")
    check(r["st"] == "200 OK" and r["ct"] == "text/css; charset=utf-8"
          and gzip.decompress(r["bd"]) == SRC_CSS, "T-gzip: css inflates to its source")
    r = member("logo.png")
    check(r["st"] == "200 OK" and r["ct"] == "image/png"
          and gzip.decompress(r["bd"]) == SRC_PNG, "T-gzip: png inflates to its source")
    r = member("sub/deep.css")
    check(r["st"] == "200 OK" and r["ct"] == "text/css; charset=utf-8",
          "the path may hold slashes: page/sub/deep.css is a member like any other")
    r = member("orb-page.js")
    want_js = ref_js(b"pagea", TOK_A.encode(), 4096)
    check(r["st"] == "200 OK" and r["ct"] == "text/javascript; charset=utf-8"
          and "Content-Encoding" not in r["hd"] and r["bd"] == want_js[1] and r["rc"] == E_OK,
          "T-gzip: orb-page.js is generated text with no Content-Encoding (bd=%r)" % r["bd"][:60])
    check(r["pn"] == 0, "the generated file reads no card at all")
    h.ask("pass pagea " + TOK_A)
    r = member("orb-page.js")
    check(r["bd"] == want_js[1], "page-auth §3.4: orb-page.js is generated with the pass's token")
    note_page("200 js", r, "/apps/pagea/")
    r = http_req(h, GM, "/apps/pagea/%s/orb-page.js" % TOK_A, o=b"null")
    check(r["hd"].get("Access-Control-Allow-Origin") == "null",
          "a module script may read its own loader cross-origin (Origin: null)")

    # ---------------------------------------------------------- T-traversal ------
    EVIL_PATHS = ["../x", "a/../b", "%2e%2e/x", "a%2fb", "a\\b", "a//b", ".secret", "/abs",
                  "x" * 91]
    for pth in EVIL_PATHS:
        r = member(pth)
        check(r["st"] == "404 Not Found" and r["pn"] == 0 and r["nch"] == 0,
              "T-traversal: %r is refused with a 404 and no card read (st=%r pn=%d)"
              % (pth, r["st"], r["pn"]))
        note_page("traversal 404", r, "/apps/pagea/")
    r = member("editor.json")                       # path_ok — and not under page/
    check(r["st"] == "404 Not Found" and r["bd"] == b"not found" and r["nch"] == 0,
          "T-traversal: editor.json exists at the region's top and is never the member served")
    note_page("member 404", r, "/apps/pagea/")
    r = member("nope.txt")
    check(r["st"] == "404 Not Found" and r["bd"] == b"not found",
          "a member that is simply not there is the same 404 sentence")
    r = http_req(h, GM, "/apps/pagea/%s/../evil" % TOK_A)
    check(r["st"] == "404 Not Found" and r["pn"] == 0,
          "T-traversal: page/../evil in the zip is unreachable — the request path says so first")
    r = http_req(h, GM, "/apps/pageb/%s/only-b.txt" % TOK_B)
    check(r["st"] == "200 OK" and gzip.decompress(r["bd"]) == SRC_ONLYB,
          "pageb serves its own member (so T-other-app below refuses the same name)")

    # ----------------------------------------------------------- T-other-app ------
    r = member("only-b.txt")
    check(r["st"] == "404 Not Found" and r["bd"] == b"not found" and r["bd"] != SRC_ONLYB[:9],
          "T-other-app: pageb's member asked under pagea's name is only a 404")
    r = http_req(h, GM, "/apps/pageb/%s/../../pagea/x" % TOK_B)
    check(r["st"] == "404 Not Found" and r["pn"] == 0,
          "T-other-app: climbing out of page/ with .. is refused before any read")

    # ------------------------------------------------------------- T-zip-lies -----
    region("pagea", "lie", 43521)
    r = member("")
    check(r["st"] == "422 Unprocessable Entity" and r["bd"] == SENT_DAMAGED and r["nch"] == 0,
          "T-zip-lies: a region whose end record lies answers 422 and streams nothing (st=%r)" % r["st"])
    note_page("422", r, "/apps/pagea/")
    region("pagea", "a", 43521)
    r = member("x.js")                              # present, but stored
    check(r["st"] == "422 Unprocessable Entity" and r["bd"] == SENT_DAMAGED and r["nch"] == 0,
          "T-zip-lies: a stored page member is damage, not a fallback (st=%r)" % r["st"])
    note_page("422 stored", r, "/apps/pagea/")

    # ----------------------------------------------------------- T-not-installed --
    r = http_req(h, GM, "/apps/pagez/")
    check(r["st"] == "404 Not Found" and r["bd"] == SENT_NOPAGE and r["pn"] == 0,
          "T-not-installed: no app, no card read, one sentence")
    note_page("404 no app", r, "/apps/pagez/")
    h.ask("app pagey 4660")
    r = http_req(h, GM, "/apps/pagey/")
    check(r["st"] == "404 Not Found" and r["bd"] == SENT_NOPAGE,
          "T-not-installed: an installed app with no region on the card is the same 404")
    h.ask("noapp pagey")
    r = http_req(h, GM, "/apps/pagec/")
    check(r["st"] == "404 Not Found" and r["bd"] == SENT_NOPAGE,
          "T-not-installed: a region without page/index.html has no page")
    check(r["act"] == 1,
          "ruling 28 revised: the door stamps the lease before it reads the URI: a refused "
          "page still says the card was the page's a moment ago (got act=%d)" % r["act"])
    region("pagea", "a", 47000, mode=2)             # the card file is a different build
    r = member("")
    check(r["st"] == "409 Conflict" and r["bd"] == SENT_VERSION,
          "T-not-installed: the card's build differing from the row answers 409 (st=%r)" % r["st"])
    note_page("409", r, "/apps/pagea/")
    region("pagea", "a", 43521)
    r = member("")
    check(r["st"] == "200 OK", "and it recovers the moment the card matches again")
    check(r["act"] == 2,
          "T-pieces: one member is two stamps: the door and the one piece. The count rides "
          "the pieces, not the bytes of the body (got act=%d)" % r["act"])
    # -------------------------------------------------------------- T-pieces ------
    comp = reg["bigc"]
    npieces = (comp + 32767) // 32768
    r = member("big.bin")
    check(r["st"] == "200 OK" and r["pn"] == 5 + npieces and r["pmx"] <= 32768,
          "T-pieces: %d preads (size, end record, directory, local header, name, %d pieces), "
          "none over 32768 (got pn=%d pmx=%d)" % (5 + npieces, npieces, r["pn"], r["pmx"]))
    check(r["pmx"] == 32768, "T-pieces: a full piece really went over the card")
    check(r["mxch"] <= 1460 and r["nch"] >= 1 + npieces,
          "T-pieces: no chunk over 1460 B (mxch=%d, nch=%d)" % (r["mxch"], r["nch"]))
    check(gzip.decompress(r["bd"]) == SRC_BIG,
          "T-pieces: the assembled stream inflates to the source")
    check(r["cls"] == 1, "T-pieces: the body ended with the closing empty chunk")
    check(r["act"] == 1 + npieces,
          "T-pieces: the door stamps the page's card lease once and every piece stamps it "
          "again (ruling 28 revised; got act=%d for %d pieces)" % (r["act"], npieces))
    h.ask("pfail 8 -1")                             # the third piece (6,7,8 = pieces 1..3)
    r = member("big.bin")
    check(r["rc"] == E_FAIL and r["ab"] == 1 and len(r["bd"]) == 10 + 2 * 32768,
          "T-pieces: a pread failing mid-stream aborts the socket with the body short "
          "(rc=%d ab=%d len=%d)" % (r["rc"], r["ab"], len(r["bd"])))
    check(r["st"] == "200 OK" and r["viol"] == 0,
          "T-pieces: the 200 was already spent — no status was rewritten after a byte")
    h.ask("pfail 3 -1")                             # the central directory read
    r = member("big.bin")
    check(r["st"] == "422 Unprocessable Entity" and r["bd"] == SENT_DAMAGED and r["nch"] == 0
          and r["ab"] == 0,
          "T-pieces: a pread failing on the central directory is a clean 422 with nothing sent")
    h.ask("pfail 1 %d" % E_STATE)                   # the size call: the card went busy mid-request
    r = member("big.bin")
    check(r["st"] == "503 Service Unavailable" and r["bd"] == SENT_BUSY
          and r["hd"].get("Retry-After") == "5",
          "§3.3: a card that changed hands between the check and the read answers its status")
    h.ask("pfail 1 %d" % E_VER)
    r = member("big.bin")
    check(r["st"] == "409 Conflict" and r["bd"] == SENT_VERSION,
          "T-not-installed: a build swapped between the check and the read answers 409")
    h.ask("pfail 1 %d" % E_NF)
    r = member("big.bin")
    check(r["st"] == "404 Not Found" and r["bd"] == SENT_NOPAGE,
          "a region that vanished mid-request answers the plain 404")

    # ------------------------------------------------------------- T-card-503 -----
    for card, sentence, what in ((1, SENT_NOCARD, "NONE"),
                                 (2, SENT_BUSY, "BUSY")):
        h.ask("card %d" % card)
        r = http_req(h, GM, "/apps/pagea/")
        check(r["st"] == "503 Service Unavailable" and r["bd"] == sentence
              and r["hd"].get("Retry-After") == "5" and r["pn"] == 0,
              "T-card-503: card %s answers 503 with its sentence, Retry-After 5 and zero "
              "preads (pn=%d)" % (what, r["pn"]))
        note_page("503 " + what, r, "/apps/pagea/")
        r = http_req(h, OM, "/api/v1/apps/pagea/ping", o=b"null", m=b"GET")
        check(r["st"] == "204 No Content",
              "T-card-503: a preflight does not touch the card and still answers 204")
        v, pn = parse_kv(h.ask("has paged"))
        check(v == -1 and pn == 0,
              "T-card-503: orb_page_has answers -1 while the card is %s and caches nothing (%r)"
              % (what, (v, pn)))
    h.ask("card 0")
    v, pn = parse_kv(h.ask("has paged"))
    check(v == 1 and pn > 0, "T-card-503: the -1 was not cached — READY probes again")
    v, pn2 = parse_kv(h.ask("has paged"))
    check(v == 1 and pn2 == 0, "T-has: and that answer is cached — no pread on the second call")
    h.ask("app pagea 47000")                        # the row changed build: the cache key moved
    region("pagea", "a", 43521)                     # the card file is the other build
    v, pn3 = parse_kv(h.ask("has pagea"))
    check(v == 0 and pn3 > 0,
          "T-has: the wrong build on the card says no, and caches nothing (v=%d pn=%d)" % (v, pn3))
    v, pn4 = parse_kv(h.ask("has pagea"))
    check(v == 0 and pn4 > 0, "T-has: that no really was not cached — it re-probes")
    h.ask("app pagea 43521")
    v, pn5 = parse_kv(h.ask("has pagea"))
    check(v == 1, "T-has: back to the installed build, and pagea has a page")
    v, pn6 = parse_kv(h.ask("has pagez"))
    check(v == 0 and pn6 == 0, "T-has: an uninstalled slug is a no with no card read at all")
    h.ask("app pagee 4660")                         # a fresh app whose region has no index
    region("pagee", "nx", 4660)
    v, pn7 = parse_kv(h.ask("has pagee"))
    check(v == 0 and pn7 > 0, "T-has: a region without an index says no (probed once)")
    v, pn8 = parse_kv(h.ask("has pagee"))
    check(v == 0 and pn8 == 0, "T-has: and caches that no")
    v, pn9 = parse_kv(h.ask("has bad-slug"))
    check(v == 0 and pn9 == 0, "T-has: a name that is not a slug is a no with no reads")

    # ------------------------------------------- gal46: the editor question -------
    # The same region, asked the other question: does it hold something to EDIT? Pagea's
    # region is a page that carries a manifest, pageb's is a page with nothing else, and the
    # two shapes below are the pair that came apart when G5 moved a web page into D37's
    # region: a root index.html with no manifest is an editor the hub can open, and page/…
    # members with no manifest are not. Each is asked under a crc nothing has answered about,
    # so the first ask really reads the card and the second really does not.
    def ed(slug):
        return parse_kv(h.ask("edhas " + slug))

    for tag, base, slug, want, wp, what in (
            ("a", 43521, "pagea", 1, 1, "a region that ships editor.json"),
            ("edroot", 70000, "pageed", 1, 0, "a region whose root index.html has no manifest"),
            ("b", 48129, "pageb", 0, 1, "a region that ships only page/… members"),
            ("nx", 52225, "pagec", 0, 0, "a region with no index at all"),
            ("edman", 70001, "pageboth", 1, 1, "an app that ships an editor and a page together"),
            ("edclock", 70010, "pageclk", 1, 0, "the shipped clock's region, every member stored"),
            ("edstored", 70020, "pagestr", 1, 0, "a stored root index.html with no manifest")):
        h.ask("app %s %d" % (slug, base + 1))
        region(slug, tag, base + 1)
        v, pn = ed(slug)
        check(v == want and pn > 0,
              "T-has: orb_page_editor_has(%s) = %d after a read, want %d — %s, and nothing about "
              "this build was cached yet (%r)" % (slug, v, want, what, (v, pn)))
        v2, pn2 = ed(slug)
        check(v2 == want and pn2 == 0,
              "T-has: %s's editor answer is cached — the second ask read no card (%r)"
              % (what, (v2, pn2)))
        vh, pnh = parse_kv(h.ask("has " + slug))
        check(pnh == 0,
              "T-has: one card read filled both of %s's answers — the page question cost nothing "
              "after the editor question was asked (pn=%d)" % (slug, pnh))
        check(vh == wp,
              "T-has: %s's page answer, filled by the same read, is %d and not %d — the two "
              "questions are about one region and not one another" % (slug, vh, wp))
    # A stored page/index.html is there, but the page server sends only deflated members:
    # it is no page (the editor question is the one that admits a stored record).
    h.ask("app pagepst 70031")
    region("pagepst", "pgstored", 70031)
    vh, _ = parse_kv(h.ask("has pagepst"))
    ve, _ = parse_kv(h.ask("edhas pagepst"))
    check(vh != 1 and ve == 0,
          "T-has: a stored page/index.html is no page the server can send, and no editor "
          "(page=%d editor=%d)" % (vh, ve))
    h.ask("app pagea 43521"); region("pagea", "a", 43521)
    h.ask("app pageb 48129"); region("pageb", "b", 48129)
    h.ask("app pagec 52225"); region("pagec", "nx", 52225)
    # A new build is a new region, and the answers are the region's. The crc the cache holds
    # pageb's pair under is the loop's 48130; 48131 has never been answered, and the region
    # installed under it says the opposite about the editor word.
    h.ask("app pageb 48131")
    region("pageb", "edman", 48131)
    v, pn = ed("pageb")
    check(v == 1 and pn > 0,
          "T-has: the build moved and the editor answer moved with it (v=%d pn=%d, want 1 and a "
          "fresh read): a cache that ignored the crc would still say 0" % (v, pn))
    h.ask("app pageb 48129")
    region("pageb", "b", 48129)
    # A card that cannot answer says so — and the -1 is not an answer, so it is not kept.
    h.ask("app pagebusy 70003")
    region("pagebusy", "edman", 70003)
    for card, what in ((1, "NONE"), (2, "BUSY")):
        h.ask("card %d" % card)
        v, pn = ed("pagebusy")
        check(v == -1 and pn == 0,
              "T-card-503: orb_page_editor_has answers -1 while the card is %s, and reads nothing "
              "it could not answer for (%r)" % (what, (v, pn)))
    h.ask("card 0")
    v, pn = ed("pagebusy")
    check(v == 1 and pn > 0, "T-card-503: the -1 was no answer — READY probes, and pagebusy says yes")
    v, pn = ed("pagebusy")
    check(v == 1 and pn == 0, "T-card-503: and that yes is cached like any other answer")
    # An app with no row has no editor, and the card is not touched for the question.
    h.ask("noapp pagebusy")
    v, pn = ed("pagebusy")
    check(v == 0 and pn == 0, "T-has: an uninstalled slug has no editor and reads no card")
    v, pn = ed("bad-slug")
    check(v == 0 and pn == 0, "T-has: a name that is not a slug is refused before the card")

    # ----------------------------------------------------------- 503 no memory ----
    h.ask("nomem 1")
    r = member("")
    check(r["st"] == "503 Service Unavailable" and r["bd"] == SENT_NOMEM
          and r["hd"].get("Retry-After") == "5" and r["pn"] == 0,
          "T-csp-everywhere: an allocation that fails answers the memory 503 before any read")
    note_page("503 memory", r, "/apps/pagea/")
    r = member("orb-page.js")
    check(r["st"] == "503 Service Unavailable" and r["bd"] == SENT_NOMEM,
          "even the generated file needs one PSRAM buffer")
    h.ask("nomem 0")

    # ----------------------------------------------------- T-os-null-origin -------
    OS_ROUTES = [("/api/v1/ota", PM), ("/api/v1/factory", PM), ("/api/v1/sd/rm", PM),
                 ("/api/v1/apps/cfg", PM), ("/api/v1/apps/editor", PM), ("/api/v1/reboot", PM),
                 ("/api/v1/status", GM)]
    for o in (b"null", b"NULL", b" null ", b"  \tnull\t "):
        for uri, m in OS_ROUTES:
            r = http_req(h, m, uri, o=o)
            check(r["st"] == "403 Forbidden" and r["bd"].decode() == J_OSGATE and r["osr"] == 0
                  and "Content-Security-Policy" not in r["hd"],
                  "T-os-null-origin: Origin %r on %s is refused with the gate's own body and "
                  "the OS handler never ran" % (o, uri))
    r = http_req(h, PM, "/api/v1/ota", o=b"x" * 100)
    check(r["st"] == "403 Forbidden" and r["osr"] == 0,
          "T-os-null-origin: an Origin too long to read cannot be shown to be anything — refused")
    r = http_req(h, PM, "/api/v1/ota", o=b"null", ln=600, body=b"z" * 600)
    check(r["st"] == "403 Forbidden" and r["rc"] == E_FAIL and r["ab"] == 1,
          "T-os-null-origin: a refused form POST is answered and then RST, not drained")

    # ------------------------------------------------------- T-os-unchanged -------
    for o, what in ((None, "no Origin"), (b"http://orb.lan", "the settings page's own Origin"),
                    (b"https://elsewhere.test", "a foreign Origin")):
        r = http_req(h, PM, "/api/v1/ota", o=o)
        check(r["osr"] == 1 and r["st"] == "200 OK" and r["rc"] == E_OK and r["hd"] == {},
              "T-os-unchanged: %s reaches the OS handler and the gate added no header at all (%r)"
              % (what, r["hd"]))
        check(r["ct"] == "application/json", "the OS handler's own Content-Type survived")
    # §3.6's seam stands on this door too, before the dispatch: what an OS route answers while
    # it says yes is the handler's own 200 with nothing added, and what it must never answer is
    # the seam's refusal — 403, the dispatcher's JSON, and the OS handler silent. The seam reads
    # no request today (orb_page_owner_ok is `(void)req; return true;`), so the fake has no input
    # it can turn to make it say no, and a host-only hook in that function is a change to
    # main/page/. The mutant that stands in for the removal — which cannot change behaviour while
    # the seam is a constant — inverts what this door does with the answer, and these are the
    # assertions it fails on. lint_page_text holds the call itself in place on both doors.
    for uri, m, nm in (("/api/v1/ota", PM, "POST /api/v1/ota"),
                       ("/api/v1/status", GM, "GET /api/v1/status")):
        r = http_req(h, m, uri)
        check(r["st"] == "200 OK" and r["osr"] == 1 and r["bd"] == b'{"ran":"os"}'
              and r["hd"] == {} and r["rc"] == E_OK,
              "T-os-unchanged: %s is the seam saying yes — the OS handler ran, the gate added "
              "nothing, and the seam's refusal (403 %s) did not answer it (st=%r bd=%r osr=%d "
              "hd=%r)" % (nm, J_NOTALLOWED, r["st"], r["bd"][:40], r["osr"], r["hd"]))
        refused = (r["st"] == "403 Forbidden" and r["bd"].decode() == J_NOTALLOWED
                   and r["osr"] == 0)
        check(not refused,
              "T-os-unchanged: %s is not the shape of the seam's refusal: a gate that answers for "
              "the seam says 403 %s and never runs the handler (st=%r bd=%r osr=%d)"
              % (nm, J_NOTALLOWED, r["st"], r["bd"][:40], r["osr"]))

    # ----------------------------------------------------- T-preflight-scope ------
    P5 = {"Access-Control-Allow-Origin": "null", "Access-Control-Allow-Methods": "GET, POST",
          "Access-Control-Allow-Headers": "X-Orb-Page, Content-Type",
          "Access-Control-Max-Age": "600", "Vary": "Origin"}
    r = http_req(h, OM, "/api/v1/apps/editor", o=b"null", m=b"GET")
    check(r["st"] == "404 Not Found" and r["bd"].decode() == J_NOROUTE and r["hd"] == {},
          "T-preflight-scope: a preflight on the OS's own /api/v1/apps/editor is a 404 with no CORS")
    r = http_req(h, OM, "/api/v1/apps/pagea/ping", o=b"null", m=b"GET",
                 hh=b"x-orb-page, content-type")
    check(r["st"] == "204 No Content" and r["hd"] == P5 and r["bd"] == b"" and r["nch"] == 0,
          "T-preflight-scope: the pass carries exactly §3.4's five headers and no body (got %r)"
          % r["hd"])
    for o, m, hh, why, body in ((None, b"GET", None, "absent Origin", GATE_FOREIGN),
                                (b"http://evil.lan", b"GET", None, "foreign Origin", GATE_FOREIGN),
                                (b"null", b"PUT", None, "ACRM PUT", J_NOTALLOWED),
                                (b"null", None, None, "absent ACRM", J_NOTALLOWED),
                                (b"null", b"get", None, "lowercase get", J_NOTALLOWED),
                                (b"null", b"GET", b"authorization", "ACRH authorization",
                                 J_NOTALLOWED),
                                (b"null", b"GET", b"x-orb-page,cookie", "ACRH cookie",
                                 J_NOTALLOWED),
                                (b"null", b"GET", b"x" * 130, "ACRH too long to read",
                                 J_NOTALLOWED)):
        r = http_req(h, OM, "/api/v1/apps/pagea/ping", o=o, m=m, hh=hh)
        check(r["st"] == "403 Forbidden" and r["hd"] == {} and r["bd"].decode() == body,
              "T-preflight-scope: %s is a 403 with no CORS header and the gate's JSON (%r)"
              % (why, r["bd"]))
    # The registry lookup is OPTIONS' whole scope, and the method the preflight names is the
    # method the call after it will use: a pair the app never registered is the same 404 with
    # no CORS header that very call gets, so the requested list is nothing near advice. The
    # pairs a registrant did name answer §3.4's five headers in that direction and no other.
    for slug, rest, meth, why in (("pagea", "ping", b"POST", "pagea's ping is a GET route"),
                                  ("pageb", "ping", b"POST", "pageb registered one GET route"),
                                  ("pagea", "ghost", b"GET", "pagea never named a ghost route"),
                                  ("pageb", "echo", b"POST", "the fixture's echo is not pageb's"),
                                  ("pagefix", "ping", b"GET", "pagea's ping is not the fixture's")):
        r = http_req(h, OM, "/api/v1/apps/%s/%s" % (slug, rest), o=b"null", m=meth,
                     hh=b"x-orb-page, content-type")
        check(r["st"] == "404 Not Found" and r["bd"].decode() == J_NOROUTE and r["hd"] == {}
              and r["apr"] == 0,
              "T-preflight-scope: an OPTIONS for %s %s/%s answers a 404 with no CORS header — %s "
              "(st=%r hd=%r)" % (meth.decode(), slug, rest, why, r["st"], r["hd"]))
    for slug, rest, meth in (("pagea", "ping", b"GET"), ("pageb", "ping", b"GET"),
                             ("pagea", "echo", b"POST"), ("pagefix", "echo", b"POST")):
        r = http_req(h, OM, "/api/v1/apps/%s/%s" % (slug, rest), o=b"null", m=meth,
                     hh=b"x-orb-page, content-type")
        check(r["st"] == "204 No Content" and r["hd"] == P5 and r["bd"] == b"" and r["nch"] == 0,
              "T-preflight-scope: the registered pair %s %s still carries exactly §3.4's five "
              "headers and no body, in this direction too (st=%r hd=%r)"
              % (meth.decode(), rest, r["st"], r["hd"]))

    # -------------------------------------------------------- T-b-calls-a --------
    for meth, nm in ((GM, "GET"), (PM, "POST")):
        r = http_req(h, meth, "/api/v1/apps/pagea/ping", o=b"null", x=TOK_B.encode())
        check(r["st"] == "403 Forbidden" and r["bd"].decode() == J_NOTALLOWED and r["apr"] == 0
              and not any(k.lower().startswith("access-control") for k in r["hd"]),
              "T-b-calls-a: pageb's token on pagea's %s route admits no session for pagea: the "
              "owner seam's 403 with no CORS, and the handler never ran (st=%r hd=%r)"
              % (nm, r["st"], r["hd"]))
        h.ask("pass pageb " + TOK_B)
        r = http_req(h, meth, "/api/v1/apps/pagea/ping", o=b"null", x=TOK_B.encode())
        check(r["st"] == "403 Forbidden" and r["bd"].decode() == J_NOTALLOWED and r["apr"] == 0,
              "T-b-calls-a: a pass for pageb is refused by pagea's seam even if it reached it")
        h.ask("pass pagea " + TOK_A)
        r = http_req(h, meth, "/api/v1/apps/pagea/ping", o=b"null", x=TOK_B.encode())
        check(r["st"] == "403 Forbidden" and r["bd"].decode() == GATE_TOKEN and r["apr"] == 0
              and not any(k.lower().startswith("access-control") for k in r["hd"]),
              "T-b-calls-a: pageb's token on pagea's %s route is the gate's 403 with no CORS, "
              "and the handler never ran (st=%r hd=%r)" % (nm, r["st"], r["hd"]))
        check(r["pn"] == 0, "T-b-calls-a: the refusal reads no card — the gate is tables only")
    r = http_req(h, GM, "/api/v1/apps/pageb/ping", o=b"null", x=TOK_A.encode())
    check(r["st"] == "403 Forbidden" and r["bd"].decode() == J_NOTALLOWED and r["apr"] == 0,
          "T-b-calls-a: pagea's token on pageb's route is the same 403, in the other direction")
    check(r["prs"] == 0, "§68: a refused call is no presence: a stranger cannot hold the rotation off")
    check(r["act"] == 1,
          "ruling 28 revised: the app-route door stamps the lease once, and one stamp is all "
          "a route that reads no file piece owes (got act=%d)" % r["act"])
    r = http_req(h, GM, "/api/v1/apps/pageb/echo", o=b"null", x=TOK_B.encode())
    check(r["st"] == "404 Not Found" and r["bd"].decode() == J_NOROUTE and r["apr"] == 0,
          "T-b-calls-a: a token that fits the slug cannot buy a path that slug never registered")
    r = http_req(h, GM, "/api/v1/apps/pagea/echo", o=b"null", x=TOK_A.encode())
    check(r["st"] == "404 Not Found" and r["bd"].decode() == J_NOROUTE and r["apr"] == 0,
          "T-echo: the method is part of the registration — GET cannot call a POST route")
    r = http_req(h, GM, "/api/v1/apps/pageb/ping", o=b"null", x=TOK_B.encode())
    check(r["st"] == "200 OK" and r["apr"] == 1,
          "and the same call with its own app's token does run (the refusal above is the token)")
    check(r["prs"] == 1 and r["pre"] == 0,
          "§68: a passed route call reports the page in use (presence, not an entry)")
    # A token buys an app's routes only while that app is really before the card: §3.3 step 2's
    # row comes last in the dispatcher, and a registered slug whose row is gone — uninstalled,
    # or a compiled row with no region to read — is refused the 404 sentence before the table is
    # looked at. The fake's own counters say whether a handler ran; the fixture's echo body says
    # it louder, because only that handler speaks that body.
    h.ask("app pageb 0")                              # installed, and a compiled row: no region
    r = http_req(h, GM, "/api/v1/apps/pageb/ping", o=b"null", x=TOK_B.encode())
    check(r["st"] == "404 Not Found" and r["bd"].decode() == J_NOROUTE and r["apr"] == 0
          and r["pn"] == 0 and not any(k.lower().startswith("access-control") for k in r["hd"]),
          "T-b-calls-a: pageb's registered route is refused while its row is a compiled one — "
          "404, no CORS, and the handler ran not at all (st=%r apr=%d)" % (r["st"], r["apr"]))
    h.ask("noapp pageb")                              # uninstalled: the table still names it
    r = http_req(h, GM, "/api/v1/apps/pageb/ping", o=b"null", x=TOK_B.encode())
    check(r["st"] == "404 Not Found" and r["bd"].decode() == J_NOROUTE and r["apr"] == 0
          and r["pn"] == 0,
          "T-b-calls-a: a slug that is registered and not installed answers the same 404 and "
          "runs nothing (st=%r apr=%d)" % (r["st"], r["apr"]))
    h.ask("app pageb 48129")
    h.ask("noapp pagefix")                            # the boot fixture's echo, without its row
    r = http_req(h, GM, "/api/v1/apps/pagefix/echo", o=b"null", x=TOK_F.encode())
    check(r["st"] == "404 Not Found" and r["bd"].decode() == J_NOROUTE and r["apr"] == 0
          and b'"ok"' not in r["bd"],
          "T-b-calls-a: the fixture's route answers the dispatcher's 404, not the echo body that "
          "would prove its handler woke up (st=%r bd=%r)" % (r["st"], r["bd"][:48]))
    r = http_req(h, PM, "/api/v1/apps/pagefix/echo", o=b"null", x=TOK_F.encode())
    check(r["st"] == "404 Not Found" and r["bd"].decode() == J_NOROUTE and r["apr"] == 0
          and b'"ok"' not in r["bd"],
          "T-b-calls-a: the POST half of the fixture's registration is refused the same way "
          "(st=%r bd=%r)" % (r["st"], r["bd"][:48]))
    h.ask("app pagefix 61441")                        # the row was the whole refusal: ...
    r = http_req(h, PM, "/api/v1/apps/pagefix/echo", o=b"null", x=TOK_F.encode(),
                 ln=5, body=b"k=v&j")
    check(r["st"] == "200 OK" and r["apr"] == 0
          and r["bd"].decode() == '{"ok":true,"slug":"pagefix","method":"POST","bytes":5}',
          "T-b-calls-a: ...and the echo answers again the moment the row is installed, so the "
          "404s above were the row and nothing stuck (st=%r bd=%r)" % (r["st"], r["bd"][:48]))

    # ----------------------------------------------------------- T-no-token ------
    for x, why in ((None, "no X-Orb-Page at all"), (b"0" * 31, "a token too short to be one"),
                   (b"z" * 32, "32 characters that are not hex"), (b"0" * 33, "33 hex digits"),
                   (b"x" * 64, "a header too long to read")):
        r = http_req(h, GM, "/api/v1/apps/pagea/ping", o=b"null", x=x)
        check(r["st"] == "403 Forbidden" and r["bd"].decode() == J_NOTALLOWED and r["apr"] == 0
              and not any(k.lower().startswith("access-control") for k in r["hd"]),
              "T-no-token: %s admits no session: the seam's 403, with no CORS and no handler (%r)"
              % (why, r["st"]))
        check(r["pn"] == 0, "T-no-token: %s reads no card" % why)
        # Defence in depth (page-auth §3.4): even handed the core's pass for pagea, the page
        # server's own compare refuses a header that is not the pass's token.
        h.ask("pass pagea " + TOK_A)
        r = http_req(h, GM, "/api/v1/apps/pagea/ping", o=b"null", x=x)
        check(r["st"] == "403 Forbidden" and r["bd"].decode() == GATE_TOKEN and r["apr"] == 0,
              "T-no-token: %s under pagea's pass is the token gate's own 403 (%r)" % (why, r["bd"]))
    r = http_req(h, GM, "/api/v1/apps/pg9/ping", o=b"null", x=b"0" * 32)
    check(r["st"] == "403 Forbidden" and r["bd"].decode() == J_NOTALLOWED,
          "T-no-token: a slug no page ever opened has no session to match, and says so first")
    h.ask("pass pagea zz")
    r = http_req(h, GM, "/api/v1/apps/pagea/ping", o=b"null", x=b"zz")
    check(r["st"] == "403 Forbidden" and r["bd"].decode() == J_NOTALLOWED,
          "T-no-token: a pass that is not a token is no pass (orb_page_set_pass refuses it)")
    h.ask("pass Pagea " + TOK_A)
    r = http_req(h, GM, "/api/v1/apps/pagea/ping", o=b"null", x=TOK_A.encode())
    check(r["st"] == "403 Forbidden" and r["bd"].decode() == J_NOTALLOWED,
          "T-no-token: a pass whose slug is not a slug is no pass")
    h.ask("pass pagea " + "Z" * 32)
    r = http_req(h, GM, "/api/v1/apps/pagea/ping", o=b"null", x=b"Z" * 32)
    check(r["st"] == "403 Forbidden" and r["bd"].decode() == J_NOTALLOWED,
          "T-no-token: a pass whose token is not lower-case hex is no pass")
    # A pass one byte too long must not be cut down to something that looks right.
    long_slug = "a" * 23
    h.ask("app %s 43521" % long_slug)
    check(h.ask("region %s %s 43521 0" % (long_slug, reg["a"])) == "OK", "a 23-byte slug's region")
    h.ask("pass %s %s" % (long_slug + "a", TOK_A))
    r = http_req(h, GM, "/apps/%s/%s/" % (long_slug, TOK_A))
    check(r["st"] == "302 Found" and r["pn"] == 0,
          "T-stale-token: a pass for a 24-byte slug is no pass for its 23-byte prefix (st=%r)" % r["st"])
    h.ask("pass pagea " + TOK_A + "a")
    r = http_req(h, GM, "/apps/pagea/%s/" % TOK_A)
    check(r["st"] == "302 Found" and r["pn"] == 0,
          "T-stale-token: a 33-character pass is no pass for its first 32 (st=%r)" % r["st"])
    h.ask("pass %s %s" % (long_slug, TOK_A))
    r = http_req(h, GM, "/apps/%s/%s/" % (long_slug, TOK_A))
    check(r["st"] == "200 OK", "and the 23-byte slug's own pass serves its page (st=%r)" % r["st"])
    h.ask("noapp " + long_slug)

    # ----------------------------------------------------- T-foreign-origin ------
    for o in (b"http://orb.lan", b"https://elsewhere.test", b"nullx", b"NULLX", b"http://null",
              b"null.evil.test", b"nullify", b"nul"):
        r = http_req(h, GM, "/api/v1/apps/pagea/ping", o=o, x=TOK_A.encode())
        check(r["st"] == "403 Forbidden" and r["bd"].decode() == GATE_FOREIGN and r["apr"] == 0
              and not any(k.lower().startswith("access-control") for k in r["hd"]),
              "T-foreign-origin: Origin %r on an app route is refused before the token is even "
              "looked at, and no CORS rides a refusal (hd=%r)" % (o, r["hd"]))
        check(r["pn"] == 0, "T-foreign-origin: %r reads no card" % o)
    r = http_req(h, GM, "/api/v1/apps/pagea/ping", o=b"y" * 70, x=TOK_A.encode())
    check(r["st"] == "403 Forbidden" and r["bd"].decode() == GATE_FOREIGN,
          "T-foreign-origin: an Origin too long to read cannot be shown to be null — 403")

    # ------------------------------------------------------------- T-echo --------
    r = http_req(h, PM, "/api/v1/apps/pagea/echo", o=b"null", x=TOK_A.encode(),
                 ln=7, body=b"hello=1")
    check(r["st"] == "200 OK" and r["apr"] == 1 and r["apu"] == "/api/v1/apps/pagea/echo"
          and r["bd"].decode() == '{"ran":"app"}'
          and r["hd"] == {"Access-Control-Allow-Origin": "null", "Vary": "Origin"},
          "T-echo: the app's own route ran behind the gate, saw its own URI, and carried exactly "
          "the two headers a null Origin earns (hd=%r bd=%r)" % (r["hd"], r["bd"][:40]))
    r = http_req(h, PM, "/api/v1/apps/pagea/echo", x=TOK_A.encode())
    check(r["st"] == "200 OK" and r["apr"] == 1 and r["hd"] == {},
          "T-echo: a call with no Origin at all passes the gate and earns no CORS header")
    r = http_req(h, PM, "/api/v1/apps/pagefix/echo", o=b"null", x=TOK_F.encode(),
                 ln=5, body=b"k=v&j")
    check(r["st"] == "200 OK" and r["apr"] == 0
          and r["bd"].decode() == '{"ok":true,"slug":"pagefix","method":"POST","bytes":5}',
          "T-echo: the CONFIG_ORB_DEBUG_HTTP fixture route answers its own token, and only its "
          "own body (%r)" % r["bd"])

    # ------------------- page-auth case 26: the core's read of a target is gal5's --
    t32 = b"0123456789abcdef" * 2
    corpus = [u for u in uri_corpus() if u] + [
        b"/api/v1/apps/gallery/" + r for r in rest_corpus() if r] + [
        b"/api/v1/apps/gallery", b"/api/v1/apps/gallery/", b"/api/v1/apps//list",
        b"/api/v1/apps/Gallery/list", b"/api/v1/apps/" + b"a" * 23 + b"/x",
        b"/api/v1/apps/" + b"a" * 24 + b"/x", b"/api/v1/apps/gallery/list?X-Orb-Page=" + t32,
        b"/api/v1/apps/gallery?/list", b"/apps/gallery/" + t32.upper() + b"/",
        b"/apps/gallery/" + t32 + b"0/", b"/apps/gallery/" + t32 + b"?q", b"/apps/gallery?/" + t32]
    n_agree = 0
    for u in corpus:
        line = h.ask("agree " + hexarg(u))
        kv = dict(tok.partition("=")[::2] for tok in line.split(" ")[1:])
        ck, uk, api = int(kv["ck"]), int(kv["uk"]), kv["api"] == "1"
        if uk != 0:
            want_t = kv["useg"] if re.fullmatch(r"[0-9a-f]{32}", kv["useg"]) else "-"
            ok = ck == 1 and kv["cs"] == kv["us"] and kv["ct"] == want_t
        else:
            ok = ck != 1
        if api:
            ok = ok and ck == 2 and kv["cs"] == kv["as"]
        elif ck == 2:
            ok = ok and u.startswith(b"/api/v1/apps/")   # looser on rest only: the page 404s
        check(ok, "page-auth case 26: the core and gal5 read %r alike (%s)" % (u[:60], line))
        n_agree += 1
    check(n_agree >= 150, "page-auth case 26: the agreement ran over the whole corpus (%d)" % n_agree)

    # --------------------------------- page-auth §3.4: no token table to fill --
    for k in range(1, 7):
        h.ask("app sl%d 43521" % k)
        check(h.ask("region sl%d %s 43521 0" % (k, reg["a"])) == "OK", "sl%d rides pagea's region" % k)
    for k in range(1, 7):
        r = http_req(h, GM, "/apps/sl%d/" % k)
        check(r["st"] == "302 Found" and r["hd"].get("Location") == "/#open=sl%d" % k,
              "T-registry: the entry to sl%d is the open's 302 however many pages are open "
              "(st=%r)" % (k, r["st"]))
    r = member("")
    check(r["st"] == "200 OK" and gzip.decompress(r["bd"]) == SRC_A,
          "T-registry: every page already open still works")

    # ------------------------------------------------------------ T-big-body -----
    r = member("big.bin")
    check(r["st"] == "200 OK" and r["rc"] == E_OK and r["cls"] == 1,
          "T-big-body: the 70 KiB member streams whole, closing chunk and all (rc=%d)" % r["rc"])
    check(len(r["bd"]) == 10 + reg["bigc"] + 8,
          "T-big-body: the body is the gzip framing plus the region's stored bytes, nothing else "
          "(%d vs %d)" % (len(r["bd"]), 10 + reg["bigc"] + 8))
    check(gzip.decompress(r["bd"]) == SRC_BIG, "T-big-body: and it inflates back to the source")
    check(r["mxch"] <= 1460,
          "T-big-body: every chunk fits one MSS, so the socket never blocks on a fat write "
          "(mxch=%d)" % r["mxch"])
    r = member("story.txt")
    check(r["st"] == "200 OK" and gzip.decompress(r["bd"]) == SRC_STORY,
          "T-big-body: a member that deflates small rides one piece (%d bytes)" % r["pn"])

# ---- the regions the scripted run rides on ------------------------------------------------
SRC_A = (b"<!doctype html>\n<meta charset=utf-8>\n<title>Page A</title>\n"
         b"<h1>page a</h1>\n<script type=module src=orb-page.js></script>\n")
SRC_CSS = b".page { display: grid; gap: 4px }\n"
SRC_PNG = b"\x89PNG\r\n\x1a\n" + bytes((i * 37 + 11) & 0xFF for i in range(900))
SRC_ONLYB = b"only pageb has this member, byte for byte\n"
SRC_STORY = (b"the same line again, and again.\n" * 4000)
_RNG = random.Random(11)
SRC_BIG = bytes(_RNG.randrange(256) for _ in range(70000))            # incompressible


def http_fixtures(tmp):
    """Every region this run rides on, written with zipfile the way a card holds it."""
    def gz(name, data, ct=zipfile.ZIP_DEFLATED):
        return (name, data, ct)                                    # mkzip wants bytes names

    a = mkzip([gz(b"page/index.html", SRC_A), gz(b"page/app.css", SRC_CSS),
               gz(b"page/logo.png", SRC_PNG), gz(b"page/sub/deep.css", b"a{color:red}\n"),
               gz(b"page/story.txt", SRC_STORY), gz(b"page/big.bin", SRC_BIG),
               gz(b"page/x.js", b"console.log(1)\n", zipfile.ZIP_STORED),
               gz(b"editor.json", b'{"page":"page/index.html"}\n')])
    b = mkzip([gz(b"page/index.html", b"<h1>page b</h1>\n"), gz(b"page/only-b.txt", SRC_ONLYB)])
    nx = mkzip([gz(b"page/one.txt", b"no index here\n")])
    fx = mkzip([gz(b"page/index.html", b"<h1>fixture</h1>\n")])
    # gal46: the three shapes the editor question turns on. A root index.html with no
    # manifest is an editor the hub can open; page/… members with no manifest are a page;
    # and a region can carry both, which is the clock's or a future gallery's answer.
    edroot = mkzip([gz(b"index.html", b"<!doctype html>\n<h1>root editor</h1>\n"),
                    gz(b"ui.js", b"export const dial = 1\n")])
    edman = mkzip([gz(b"editor.json", b'{"entry":"ed.html"}\n'),
                   gz(b"ed.html", b"<h1>the editor</h1>\n"),
                   gz(b"page/index.html", b"<h1>and a page too</h1>\n")])
    # The shipped editors pack every member STORED (make_factory_apps' zip, method 0): the
    # clock's real region, byte names and methods as shipped, and a stored root index.html.
    # A probe that only admits deflated members answers no for every editor on the shelf.
    seed = os.path.join(ROOT, "tools", "orb-manager", "apps", "clock.orbapp")
    with open(seed, "rb") as f:
        cb = f.read()
    with zipfile.ZipFile(io.BytesIO(cb[cb.find(b"PK\x03\x04"):])) as zc:
        edclock = mkzip([gz(i.filename.encode(), zc.read(i), i.compress_type)
                         for i in zc.infolist()])
    edstored = mkzip([gz(b"index.html", b"<h1>stored root editor</h1>\n", zipfile.ZIP_STORED)])
    pgstored = mkzip([gz(b"page/index.html", b"<h1>stored page</h1>\n", zipfile.ZIP_STORED)])
    lie = bytearray(mkzip([gz(b"page/index.html", SRC_A)]))
    struct.pack_into("<I", lie, len(lie) - 22 + 16, 999999)      # the directory is not where it says
    out = {}
    for tag, blob in (("a", a), ("b", b), ("nx", nx), ("fix", fx), ("lie", bytes(lie)),
                      ("edroot", edroot), ("edman", edman), ("edclock", edclock),
                      ("edstored", edstored), ("pgstored", pgstored)):
        p = os.path.join(tmp, "region-%s.bin" % tag)
        with open(p, "wb") as f:
            f.write(blob)
        out[tag] = p
    with zipfile.ZipFile(io.BytesIO(a)) as zf:
        out["bigc"] = zf.getinfo("page/big.bin").compress_size
    check(65536 < out["bigc"] <= 98304,
          "the fixture's big.bin deflates to 3 pieces' worth (%d bytes)" % out["bigc"])
    return out


IDS20 = ("T-b-calls-a", "T-no-token", "T-foreign-origin", "T-token-shape", "T-os-null-origin",
         "T-os-unchanged", "T-preflight-scope", "T-csp-everywhere", "T-redirect-opaque",
         "T-traversal", "T-other-app", "T-zip-lies", "T-card-503", "T-not-installed",
         "T-stale-token", "T-big-body", "T-pieces", "T-gzip", "T-registry", "T-echo")

BLURBS = {
    "T-b-calls-a": "one page's token buys only its own app's routes",
    "T-no-token": "no header, a wrong shape, or none minted yet is the same 403",
    "T-foreign-origin": "an Origin that is present and not null is refused before the token",
    "T-token-shape": "32 lowercase hex, stable for the boot, different per app",
    "T-os-null-origin": "the OS's own routes refuse a sandboxed page and run nothing",
    "T-os-unchanged": "every other OS call passes the gate untouched, headers and all",
    "T-preflight-scope": "OPTIONS answers only a registered app route, and only 204",
    "T-csp-everywhere": "the four headers ride every /apps/ response, every status",
    "T-redirect-opaque": "a 302 carries no CORS: the entry leaks nothing cross-origin",
    "T-traversal": "a request path stays inside page/, byte for byte",
    "T-other-app": "no route, no path and no member crosses from one app to another",
    "T-zip-lies": "a region whose records lie is a 422 or a 404, never a partial stream",
    "T-card-503": "a card that is absent or busy answers its own 503 sentence",
    "T-not-installed": "one 404 sentence for every way an app can have no page",
    "T-stale-token": "a wrong or spent token returns the entry, never another app's page",
    "T-big-body": "a body over one piece streams whole, in MSS-sized chunks",
    "T-pieces": "the read ladder, the piece cap, and what a torn stream does",
    "T-gzip": "every member rides as gzip; only the generated loader does not",
    "T-registry": "the route table is boot-only, bounded, and refuses what it cannot hold",
    "T-echo": "the app's own route ran, saw its URI, and earned exactly its CORS headers",
}


def http_says():
    """One line per §3.6 id, with how many assertions in this file carry that label."""
    src = open(os.path.abspath(__file__)).read()
    for i in IDS20:
        n = len(re.findall(re.escape(i) + r"[: ]", src))
        check(n >= 1, "%s is labelled on at least one assertion" % i)
        say("%s: %d assertions — %s", i, n, BLURBS[i])
    say("T-csp-everywhere: %d /apps/ responses all wore the four headers; T-redirect-opaque: "
        "%d 302s never wore a CORS header", SEEN["csp"], SEEN["redir"])
    check(SEEN["csp"] >= 25 and SEEN["redir"] >= 6,
          "the run really provoked the statuses it reports (csp=%d redir=%d)"
          % (SEEN["csp"], SEEN["redir"]))


# ---- gal5-2's mutants: one clause at a time ------------------------------------------------
# Each label names the §3.6 id whose checks bite; `where` names the judge (see
# page_mutation_pass). A mutant whose anchor moved is reported, never skipped.

PMUT = [
    ('§71: the cap routes answer every app (the permission test skipped)',
     '        if (!orb_page_os_holds(slug, s_capreg[c].cap, row)) continue;   /* no permission: no route */',
     '        (void)orb_page_os_holds(slug, s_capreg[c].cap, row);', "page"),
    ('§71: the permission test inverted',
     '        if (!orb_page_os_holds(slug, s_capreg[c].cap, row)) continue;   /* no permission: no route */',
     '        if (orb_page_os_holds(slug, s_capreg[c].cap, row)) continue;', "page"),
    ("§71: the handler is told the URI's slug, not the row's",
     '        strlcpy(who, row, ORB_PAGE_SLUG_MAX);',
     '        strlcpy(who, slug, ORB_PAGE_SLUG_MAX);', "page"),
    ('§71: the route slug outlives its handler',
     '    s_in_route = false;                         /* whatever the handler answered */',
     '    ;', "page"),
    ('§71: a preflight answers a cap route without the permission',
     '    if (reg_find(slug, rest, method ? HTTP_POST : HTTP_GET, who) == NULL)',
     '    if (reg_find(slug, rest, method ? HTTP_POST : HTTP_GET, who) == NULL && 0)', "page"),
    ("§71: the cap sets answer before the slug's own routes",
     '    for (unsigned i = 0; i < ORB_PAGE_APPS_MAX; i++) {\n        if (s_reg[i].slug == NULL || strcmp(s_reg[i].slug, slug) != 0) continue;\n        const orb_page_route_t *r = route_in(s_reg[i].routes, s_reg[i].n, rest, method);\n        if (r != NULL) {\n            strlcpy(who, s_reg[i].slug, ORB_PAGE_SLUG_MAX);\n            return r;\n        }\n        break;                                  /* the slug is registered; this route is not */\n    }\n    for (size_t c = 0; c < s_capreg_n; c++) {\n        const orb_page_route_t *r = route_in(s_capreg[c].routes, s_capreg[c].n, rest, method);\n        if (r == NULL) continue;\n        char row[ORB_PAGE_SLUG_MAX];\n        if (!orb_page_os_holds(slug, s_capreg[c].cap, row)) continue;   /* no permission: no route */\n        strlcpy(who, row, ORB_PAGE_SLUG_MAX);\n        return r;\n    }\n',
     '    for (size_t c = 0; c < s_capreg_n; c++) {\n        const orb_page_route_t *r = route_in(s_capreg[c].routes, s_capreg[c].n, rest, method);\n        if (r == NULL) continue;\n        char row[ORB_PAGE_SLUG_MAX];\n        if (!orb_page_os_holds(slug, s_capreg[c].cap, row)) continue;   /* no permission: no route */\n        strlcpy(who, row, ORB_PAGE_SLUG_MAX);\n        return r;\n    }\n    for (unsigned i = 0; i < ORB_PAGE_APPS_MAX; i++) {\n        if (s_reg[i].slug == NULL || strcmp(s_reg[i].slug, slug) != 0) continue;\n        const orb_page_route_t *r = route_in(s_reg[i].routes, s_reg[i].n, rest, method);\n        if (r != NULL) {\n            strlcpy(who, s_reg[i].slug, ORB_PAGE_SLUG_MAX);\n            return r;\n        }\n        break;                                  /* the slug is registered; this route is not */\n    }\n', "page"),
    ('§71: one permission may register two sets',
     '        if (s_capreg[c].cap == cap) return ESP_ERR_INVALID_ARG;   /* a permission registers once */',
     '        ;', "page"),
    ('§71: a cap set registers after the seal',
     '    if (s_sealed) return ESP_ERR_INVALID_STATE;        /* the fence: boot-only, as below */',
     '    ;', "page"),
    ('§71: the counting grant call in the page server (lint)',
     '    orb_page_os_activity();                     /* ruling 28 */\n    char slug[ORB_PAGE_SLUG_MAX], rest[ORB_PAGE_REST_MAX + 1];',
     '    orb_page_os_activity();                     /* ruling 28 */\n    (void)orb_grant_ok;\n    char slug[ORB_PAGE_SLUG_MAX], rest[ORB_PAGE_REST_MAX + 1];', "lints"),
    ("page-auth §3.4: the entry reports the page opened again (the signed open does now)",
     "        return page_redirect_open(req, u.slug);",
     "        orb_page_os_presence(u.slug, true);\n        return page_redirect_open(req, u.slug);",
     "page"),
    ("page-auth §3.4: the entry goes back to the tokened directory",
     "        return page_redirect_open(req, u.slug);",
     "        return page_redirect(req, u.slug, \"00000000000000000000000000000000\");", "page"),
    ("page-auth §3.4: the entry's Location is not the orb's open hash",
     '    snprintf(loc, sizeof loc, "/#open=%s", slug);',
     '    snprintf(loc, sizeof loc, "/#%s", slug);', "page"),
    ("page-auth §3.4: the pass takes any slug",
     "    if (slug == NULL || tok == NULL || !orb_page_slug_ok(slug) || strlen(tok) != ORB_PAGE_TOKEN_LEN)",
     "    if (slug == NULL || tok == NULL || strlen(tok) != ORB_PAGE_TOKEN_LEN)", "page"),
    ("page-auth §3.4: the pass takes a token of any shape",
     "    if (slug == NULL || tok == NULL || !orb_page_slug_ok(slug) || strlen(tok) != ORB_PAGE_TOKEN_LEN)",
     "    if (slug == NULL || tok == NULL || !orb_page_slug_ok(slug))", "page"),
    ("page-auth §3.4: the pass is any slug's",
     "    if (s_pass_slug[0] == '\\0' || slug == NULL || strcmp(s_pass_slug, slug) != 0) return NULL;",
     "    if (s_pass_slug[0] == '\\0' || slug == NULL) return NULL;", "page"),
    ("page-auth §3.4: the seam admits any pass",
     "    return slug != NULL && s_pass_slug[0] != '\\0' && strcmp(s_pass_slug, slug) == 0;",
     "    return slug != NULL && s_pass_slug[0] != '\\0';", "page"),
    ("page-auth §3.4: the seam admits no pass at all",
     "    return slug != NULL && s_pass_slug[0] != '\\0' && strcmp(s_pass_slug, slug) == 0;",
     "    return slug != NULL;", "page"),
    ("§68: a route call stops reporting the page in use",
     "    orb_page_os_presence(slug, false);          /* §68: the page is in use */", "    ;", "page"),
    ("§68: presence is reported before the token gate, so a stranger holds the rotation off",
     "    if (!orb_page_owner_ok(slug))               /* the seam (§3.6): the core admitted this slug */",
     "    orb_page_os_presence(slug, false);\n    if (!orb_page_owner_ok(slug))               /* the seam (§3.6): the core admitted this slug */", "page"),
    ("ruling 28: the page files stop marking the page in use",
     "esp_err_t orb_page_h_page(httpd_req_t *req)\n{\n    orb_page_os_activity();",
     "esp_err_t orb_page_h_page(httpd_req_t *req)\n{\n    ;", "lints"),
    ("ruling 28: the app routes stop marking the page in use",
     "esp_err_t orb_page_h_api(httpd_req_t *req)\n{\n    orb_page_os_activity();",
     "esp_err_t orb_page_h_api(httpd_req_t *req)\n{\n    ;", "lints"),
    ("ruling 28 revised: the page's piece loop stops renewing between its pieces",
     "        orb_page_os_activity();\n        /* The build re-check rides",
     "        /* The build re-check rides", "page"),
    # ---- T-other-app / T-redirect-opaque / T-big-body: the frame, the table, the MSS ----
    ("T-other-app: the route table is looked up without asking which app it is",
     '        if (s_reg[i].slug == NULL || strcmp(s_reg[i].slug, slug) != 0) continue;',
     '        if (s_reg[i].slug == NULL) continue;     /* mutant: any registered row will do */',
     "page"),
    ("T-redirect-opaque: the entry's own URL loses its trailing slash",
     '    else             snprintf(loc, sizeof loc, "/apps/%s/", slug);',
     '    else             snprintf(loc, sizeof loc, "/apps/%s", slug);', "page"),
    ("T-big-body: one MSS is not the chunk's ceiling",
     '#define PAGE_SEND_CHUNK 1460', '#define PAGE_SEND_CHUNK 4096', "page"),
    # ---- T-csp-everywhere: the response frame (§3.3 step 1) ----
    ("T-csp-everywhere: the CSP is one of four headers, not four",
     '    (void)httpd_resp_set_hdr(req, "Content-Security-Policy", ORB_PAGE_CSP);\n', "",
     "page"),
    ("T-csp-everywhere: a refusal may not arrive after its own bytes",
     '    httpd_resp_set_status(req, status);\n    return httpd_resp_sendstr(req, body);\n}',
     '    (void)httpd_resp_sendstr(req, body);\n    httpd_resp_set_status(req, status);\n'
     '    return ESP_OK;\n}', "page"),
    ("T-csp-everywhere: every 503 says reload in five seconds",
     '    if (retry != NULL) (void)httpd_resp_set_hdr(req, "Retry-After", retry);',
     '    if (retry == NULL) (void)httpd_resp_set_hdr(req, "Retry-After", retry);', "page"),
    # ---- T-redirect-opaque / T-token-shape: the entry's 302 ----
    ("T-redirect-opaque: a 302 tells the whole world where the page lives",
     '    (void)httpd_resp_set_hdr(req, "Location", loc);\n    httpd_resp_set_status(req, "302 Found");',
     '    (void)httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");\n'
     '    (void)httpd_resp_set_hdr(req, "Location", loc);\n'
     '    httpd_resp_set_status(req, "302 Found");', "page"),
    ("T-token-shape: the tokened directory is /apps/<slug>/<tok>",
     '    if (tok != NULL) snprintf(loc, sizeof loc, "/apps/%s/%s/", slug, tok);',
     '    if (tok != NULL) snprintf(loc, sizeof loc, "/apps/%s/%s", slug, tok);', "page"),
    ("T-stale-token: a wrong token is answered by the entry, not the file",
     '    if (!seg_is_tok)                            /* a stale, wrong or borrowed token: the */\n'
     '        return page_redirect(req, u.slug, NULL);/* untokened URL re-issues everything    */',
     '    if (!seg_is_tok && u.kind == ORB_PU_NONE)\n'
     '        return page_redirect(req, u.slug, NULL);', "page"),
    ("T-stale-token: any 32 hex digits are this app's token",
     '    const bool seg_is_tok = (want != NULL && u.seg[0] != \'\\0\' && orb_page_tok_eq(u.seg, want));',
     '    const bool seg_is_tok = (want != NULL && u.seg[0] != \'\\0\');', "page"),
    # ---- T-traversal / T-other-app: the path rule is the door ----
    ("T-traversal: the path rule's verdict is only advice",
     '    if (!u.path_ok)                             /* §3.2\'s rule: the path never leaves page/ */',
     '    if (u.path_ok == 2)                          /* mutant: the rule never refuses */',
     "page"),
    ("T-traversal: a member is whatever the request says it is",
     "    if (u->path[0] != '\\0') snprintf(member, sizeof member, \"page/%s\", u->path);",
     "    if (u->path[0] != '\\0') snprintf(member, sizeof member, \"%s\", u->path);", "page"),
    ("T-other-app: the entry member is index.html by another name",
     "    else                    snprintf(member, sizeof member, \"%s\", \"page/index.html\");",
     '    else                    snprintf(member, sizeof member, "%s", "page/index.htm");',
     "page"),
    ("T-gzip: the generated loader is a zip member like any other",
     '    if (strcmp(u.path, "orb-page.js") == 0)',
     '    if (strcmp(u.path, "orb-page.js") == 0 && u.kind == ORB_PU_NONE)', "page"),
    ("T-gzip: a member's content type is whatever the request's suffix claims",
     '    httpd_resp_set_type(req, orb_page_mime(member));',
     '    httpd_resp_set_type(req, "application/octet-stream");', "page"),
    ("T-gzip: the loader is text/javascript, not whatever the zip says",
     '    httpd_resp_set_type(req, "text/javascript; charset=utf-8");',
     '    httpd_resp_set_type(req, "text/plain; charset=utf-8");', "page"),

    # ---- T-pieces / T-big-body / T-zip-lies / T-card-503 / T-not-installed: the stream ----
    ("T-big-body: a chunk may be as large as the piece it came from",
     '        const size_t k = n > PAGE_SEND_CHUNK ? PAGE_SEND_CHUNK : n;',
     '        const size_t k = n;', "page"),
    ("T-pieces: a chunk the card refused is still streamed, with the stale buffer",
     '        if (orb_page_os_pread(u->slug, crc, off, buf, want, &sz) != ESP_OK) {',
     '        if (orb_page_os_pread(u->slug, crc, off, buf, want, &sz) == 0x7FFFFFFF) {',
     "page"),
    ("T-pieces: a torn stream just stops, without saying so",
     '            orb_page_os_abort(req);             /* the 200 is spent: RST, never a short body */',
     '            (void)0;                            /* mutant: the 200 is spent and the body is short */',
     "page"),
    ("T-pieces: a chunked body needs no closing chunk",
     '    return httpd_resp_send_chunk(req, NULL, 0); /* the closing chunk, as every chunked body ends */',
     '    return ESP_OK;                              /* mutant: no closing chunk */', "page"),
    ("T-pieces: the piece buffer is half a piece",
     '    uint8_t *buf = (uint8_t *)orb_page_os_alloc(ORB_PAGE_PIECE);\n'
     '    if (buf == NULL) return page_send(req, "503 Service Unavailable", S_NOMEM, S_RETRY5);',
     '    uint8_t *buf = (uint8_t *)orb_page_os_alloc(ORB_PAGE_PIECE / 2);\n'
     '    if (buf == NULL) return page_send(req, "503 Service Unavailable", S_NOMEM, S_RETRY5);',
     "page"),
    ("T-pieces: the last byte of a region is off limits",
     '    if (n == 0u || n > ORB_PAGE_PIECE || (uint64_t)off + (uint64_t)n > (uint64_t)k->size)',
     '    if (n == 0u || n > ORB_PAGE_PIECE || (uint64_t)off + (uint64_t)n >= (uint64_t)k->size)',
     "page"),
    ("T-card-503: a card that changed hands is a damaged page",
     '    case ESP_ERR_INVALID_STATE:   return page_send(req, "503 Service Unavailable", S_BUSY, S_RETRY5);',
     '    case ESP_ERR_INVALID_STATE:   return page_send(req, "503 Service Unavailable", S_DAMAGED, S_RETRY5);',
     "page"),
    ("T-not-installed: a swapped build is the generic 422",
     '    case ESP_ERR_INVALID_VERSION: return page_send(req, "409 Conflict", S_VERSION, NULL);',
     '    case ESP_ERR_INVALID_VERSION: return page_send(req, "422 Unprocessable Entity", S_DAMAGED, NULL);',
     "page"),
    ("T-not-installed: a region that vanished is damage too",
     '    case ESP_ERR_NOT_FOUND:       return page_send(req, "404 Not Found", S_NOPAGE, NULL);',
     '    case ESP_ERR_NOT_FOUND:       return page_send(req, "422 Unprocessable Entity", S_DAMAGED, NULL);',
     "page"),
    ("T-zip-lies: a region that does not parse gets the missing-member sentence",
     '        return page_send(req, "422 Unprocessable Entity", S_DAMAGED, NULL);\n    }\n\n'
     '    httpd_resp_set_type(req, orb_page_mime(member));',
     '        return page_send(req, "404 Not Found", S_NOTFOUND, NULL);\n    }\n\n'
     '    httpd_resp_set_type(req, orb_page_mime(member));', "page"),
    ("T-zip-lies: damage is a fallback to index.html, not a refusal",
     '        if (r == ORB_PZ_NOT_FOUND)\n'
     '            return page_send(req, "404 Not Found", S_NOTFOUND, NULL);',
     '        if (r == ORB_PZ_NOT_FOUND)\n'
     '            return page_js(req, u->slug, "", anon);', "page"),
    ("T-not-installed: an app with no page in its region still has an entry",
     '        if (orb_page_has(u.slug) != 1)\n'
     '            return page_send(req, "404 Not Found", S_NOPAGE, NULL);',
     '        if (orb_page_has(u.slug) < -1)\n'
     '            return page_send(req, "404 Not Found", S_NOPAGE, NULL);', "page"),
    ("T-card-503: a card that is not READY still has no page, and says so forever",
     '    if (orb_page_os_card() != ORB_PAGE_CARD_READY) { *busy = true; return PRES_CANT; }',
     '    if (orb_page_os_card() != ORB_PAGE_CARD_READY) { *busy = false; return PRES_CANT; }',
     "page"),
    ("T-card-503: a not-found is a fact, not a shrug",
     '    if (r == ORB_PZ_NOT_FOUND) { return PRES_NO;  }',
     '    if (r == ORB_PZ_NOT_FOUND) { return PRES_YES; }', "page"),
    ("T-not-installed: the cache does not care which build it answered for",
     '        if (s_has[i].slug[0] && strcmp(s_has[i].slug, slug) == 0 && s_has[i].crc == crc)',
     '        if (s_has[i].slug[0] && strcmp(s_has[i].slug, slug) == 0 && crc != (crc ^ 1u))', "page"),
    ("T-has: the rule that page/index.html is a page and not an editor",
     '    return pz_member(buf, k, "index.html", true);',
     '    if (pz_member(buf, k, "page/index.html", true) == PRES_YES) return PRES_YES;\n'
     '    return pz_member(buf, k, "index.html", true);', "page"),
    ("T-has: the editor probe admits only deflated members (every shipped editor is stored)",
     '    if (r == ORB_PZ_STORED && any_method) { return PRES_YES; }',
     '    if (r == ORB_PZ_STORED && any_method && 0) { return PRES_YES; }', "page"),
    ("T-has: a stored page/index.html counts as a page the server cannot send",
     'pz_member(buf, &k, "page/index.html", false)',
     'pz_member(buf, &k, "page/index.html", true)', "page"),
    ("T-has: the page word is not a passenger on the editor's read",
     '        if (*page != PRES_CANT) got |= PRES_PAGE;',
     '        if (*page != PRES_CANT && 0) got |= PRES_PAGE;', "page"),
    ("W-editor-key: the installed row stops answering the editor question",
     r'\"editor\":%s,\"version\"',
     r'\"version\"', "lint-net"),
    ("W-editor-key: a silent card takes the pane away anyway",
     r'(ed_has < 0 && a->editor_crc != 0)',
     r'(ed_has < 0)', "lint-net"),
    ("T-csp-everywhere: out of memory is an empty 200",
     '    if (js == NULL) return page_send(req, "503 Service Unavailable", S_NOMEM, S_RETRY5);',
     '    if (js == NULL) return ESP_ERR_NO_MEM;', "page"),

    # ---- T-b-calls-a / T-no-token / T-foreign-origin / T-echo: the app-route gate ----
    ("T-no-token: the token header is not read at all",
     '    const int x = hdr_opt(req, "X-Orb-Page", tok, sizeof tok);',
     '    const int x = 0; (void)tok;', "page"),
    ("T-no-token: the token gate compares the header with itself, not with the pass",
     '                                            pass_tok(slug));',
     '                                            x == 1 ? tok : NULL);', "page"),
    ("page-auth §3.4: the pass takes a token that is not lower-case hex",
     "        if (!((tok[i] >= '0' && tok[i] <= '9') || (tok[i] >= 'a' && tok[i] <= 'f'))) return;",
     "        ;", "page"),
    ("page-auth §3.4: the open's 302 tells the whole world where the page lives",
     '    httpd_resp_set_status(req, "302 Found");\n    (void)httpd_resp_set_hdr(req, "Location", loc);',
     '    httpd_resp_set_status(req, "302 Found");\n'
     '    (void)httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");\n'
     '    (void)httpd_resp_set_hdr(req, "Location", loc);', "page"),
    ("T-b-calls-a: the gate's answer is not the end of the story",
     '    if (g != ORB_PG_ALLOW)\n        return refuse_json(req, "403 Forbidden", orb_page_gate_body(g));',
     '    if (g == ORB_PG_ALLOW) { }\n    else if (0)\n        return refuse_json(req, "403 Forbidden",'
     ' orb_page_gate_body(g));', "page"),
    ("T-foreign-origin: any Origin that is not exactly the string null passes row 2",
     '    if (o != 0 && (o == 2 || !orb_page_origin_is_null(org)))     /* §3.4 row 2, before all else */',
     '    if (o == 2)                                                  /* mutant: only truncation */',
     "page"),
    ("T-foreign-origin: a truncated Origin is a real Origin, which is fine",
     '    if (o != 0 && (o == 2 || !orb_page_origin_is_null(org)))     /* §3.4 row 2, before all else */\n'
     '        return refuse_json(req, "403 Forbidden", orb_page_gate_body(ORB_PG_FOREIGN_ORIGIN));',
     '    if (o == 1 && !orb_page_origin_is_null(org))\n'
     '        return refuse_json(req, "403 Forbidden", orb_page_gate_body(ORB_PG_FOREIGN_ORIGIN));',
     "page"),
    ("T-b-calls-a: a registered slug answers every path it was never asked for",
     '        break;                                  /* the slug is registered; this route is not */',
     '        { strlcpy(who, s_reg[i].slug, ORB_PAGE_SLUG_MAX); return &s_reg[i].routes[0]; }', "page"),
    ("T-echo: the method is part of a registration, not decoration",
     '        if (routes[k].method == method && strcmp(routes[k].path, rest) == 0) return &routes[k];',
     '        if (strcmp(routes[k].path, rest) == 0) return &routes[k];', "page"),
    ("T-echo: a cross-origin pass answers without saying who may read it",
     '    if (o == 1) {                               /* a null-Origin pass: the page may read the answer back */\n'
     '        (void)httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "null");',
     '    if (o == 2 && o != 1) {\n'
     '        (void)httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "null");', "page"),
    # The row the dispatcher asks for last: what bites it is the run of T-b-calls-a assertions
    # that refuse a registered slug with no installed card row — pageb's row a compiled one,
    # pageb and the fixture uninstalled — and then read the handler's own silence, apr=0 and the
    # fixture's echo body absent, as the proof it never woke up.
    ("T-b-calls-a: an unregistered slug is allowed to call, and finds nothing",
     '    if (!orb_page_os_app(slug, &crc))           /* the table\'s last row: installed and registered */\n'
     '        return refuse_json(req, "404 Not Found", J_NOROUTE);',
     '    if (crc == 0xFFFFu) /* mutant: the row is not consulted */\n'
     '        return refuse_json(req, "404 Not Found", J_NOROUTE);', "page"),
    ("T-echo: the owner decides who may call an app's routes",
     '    if (!orb_page_owner_ok(slug))               /* the seam (§3.6): the core admitted this slug */',
     '    if (orb_page_owner_ok(slug))                /* mutant: inverted seam */', "page"),
    # ---- T-preflight-scope: OPTIONS ----
    ("T-preflight-scope: the Origin is not the door",
     '    const orb_page_pf_t pf = orb_page_preflight(o == 0 ? NULL : (o == 2 ? "--" : org),',
     '    const orb_page_pf_t pf = orb_page_preflight(NULL,', "page"),
    # Bit by the T-preflight-scope pair that follows: a (method, path) the app never registered
    # is the 404 with no CORS header that the same call would get, in both directions, and the
    # pairs it did register still answer §3.4's five headers.
    ("T-preflight-scope: the requested method list is advisory",
     '    if (reg_find(slug, rest, method ? HTTP_POST : HTTP_GET, who) == NULL)\n'
     '        return refuse_json(req, "404 Not Found", J_NOROUTE);',
     '    if (0)\n        return refuse_json(req, "404 Not Found", J_NOROUTE);', "page"),
    ("T-preflight-scope: a preflight may carry the answer's body",
     '    return httpd_resp_send(req, NULL, 0);       /* a preflight answers with headers alone */',
     '    return httpd_resp_sendstr(req, "{}");        /* mutant: a 204 with a body */', "page"),
    ("T-preflight-scope: the cache may outlive the boot",
     '    (void)httpd_resp_set_hdr(req, "Access-Control-Max-Age", "600");',
     '    (void)httpd_resp_set_hdr(req, "Access-Control-Max-Age", "31536000");', "page"),
    ("T-preflight-scope: a refusal may still advertise what it would have allowed",
     '    if (pf != ORB_PF_OK)\n        return refuse_json(req, "403 Forbidden",',
     '    (void)httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "null");\n'
     '    if (pf != ORB_PF_OK)\n        return refuse_json(req, "403 Forbidden",', "page"),
    # ---- T-os-null-origin / T-os-unchanged: the OS gate ----
    ("T-os-null-origin: a sandboxed page may call the OS's own routes",
     '    if (o != 0 && (o == 2 || orb_page_origin_is_null(org)))\n'
     '        return refuse_json(req, "403 Forbidden", J_OSGATE);',
     '    if (o == 2 && 0 == 1)\n        return refuse_json(req, "403 Forbidden", J_OSGATE);',
     "page"),
    ("T-os-null-origin: a refused call is answered and the body is drained anyway",
     '    if (req->content_len > 0) {\n        orb_page_os_abort(req);\n        return ESP_FAIL;\n    }',
     '    if (0) {\n        orb_page_os_abort(req);\n        return ESP_FAIL;\n    }', "page"),
    ("T-os-unchanged: the OS gate stamps its own headers on every answer",
     '    return inner->handler(req);                 /* a pass adds no header of this gate\'s own */',
     '    page_hdrs(req);\n    return inner->handler(req);', "page"),
    # The seam answers from no input at all — orb_page_owner_ok is `(void)req; return true;` —
    # so a mutant that only skips the call is provably equivalent to the shipped code, and the
    # hook that could steer it lives in main/page/, which the host build may not compile. The
    # removal mutant that stood here for gal5-2 therefore never bit. What does bite is this door
    # mishandling the answer it is handed, the same shape as the app door's seam mutant above:
    # every OS route then answers the seam's refusal and its handler goes unsaid, and the pair of
    # T-os-unchanged assertions that names that refusal is what fails. lint_page_text still holds
    # the call present in both doors, so the seam cannot be dropped from either one quietly.
    ("T-os-unchanged: the OS gate asks the page seam, so a signed OS call with no page is refused",
     '    const httpd_uri_t *inner = (const httpd_uri_t *)req->user_ctx;',
     '    if (!orb_page_owner_ok("os"))\n        return refuse_json(req, "403 Forbidden", J_NOTALLOWED);\n'
     '    const httpd_uri_t *inner = (const httpd_uri_t *)req->user_ctx;', "page"),
    ("T-echo: the fixture answers without its own token",
     '#if CONFIG_ORB_DEBUG_HTTP\n\nstatic esp_err_t h_fixture_echo(httpd_req_t *req)',
     '#if !CONFIG_ORB_DEBUG_HTTP\n\nstatic esp_err_t h_fixture_echo(httpd_req_t *req)',
     "page"),

    # ---- lint: purity (lint_page_text on the text that was just judged) ----
    ("lint: purity — the CSP string appears in the helper, once",
     '    (void)httpd_resp_set_hdr(req, "X-Content-Type-Options", "nosniff");',
     '    (void)httpd_resp_set_hdr(req, "Content-Security-Policy", ORB_PAGE_CSP);\n'
     '    (void)httpd_resp_set_hdr(req, "X-Content-Type-Options", "nosniff");', "lints"),
    ("lint: purity — ruling 13 says no bare allocator in a handler",
     'static esp_err_t page_redirect(httpd_req_t *req, const char *slug, const char *tok)\n'
     '{\n    char loc[66];',
     'static esp_err_t page_redirect(httpd_req_t *req, const char *slug, const char *tok)\n'
     '{\n    char *loc = (char *)malloc(66);',
     "lints"),
    ("lint: purity — the card lock belongs to the OS seam, not to a handler",
     'static void page_hdrs(httpd_req_t *req)\n{\n',
     'static void page_hdrs(httpd_req_t *req)\n{\n    orb_sd_lock();\n', "lints"),
    ("lint: purity — a file-scope table lives in PSRAM, and says so",
     'EXT_RAM_BSS_ATTR static char s_pass_tok[ORB_PAGE_TOKEN_LEN + 1];',
     'static char s_pass_tok[ORB_PAGE_TOKEN_LEN + 1];', "lints"),
    ("lint: purity — a handler's frame is 160 bytes of stack, no more",
     '    char loc[66];                               /* "/apps/" + 23 + "/" + 32 + "/" + NUL */',
     '    char loc[512];', "lints"),
    ("lint: purity — the owner seam is called by the dispatcher that answers for an app",
     '    if (!orb_page_owner_ok(slug))               /* the seam (§3.6): the core admitted this slug */\n'
     '        return refuse_json(req, "403 Forbidden", J_NOTALLOWED);',
     '    /* mutant: no seam call on this path at all */', "lints"),
    ("lint: purity — the four headers are set before any status, in one place",
     '    page_hdrs(req);                             /* §3.3 step 1: before the status, everything */',
     '    /* mutant: the frame is not set here at all */', "lints"),
    # ---- lint: the OS seam (lint_os_text) ----
    ("lint: orb_page_os.c — the wrapper asks for PSRAM, 8-bit addressable",
     'MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT', 'MALLOC_CAP_SPIRAM', "lint-os"),
    ("lint: orb_page_os.c — the lock stays in orb_sd.c",
     'void orb_page_os_abort(httpd_req_t *req)',
     'void orb_page_os_abort_fake(httpd_req_t *req)\n{\n    orb_sd_lock();\n}\n\n'
     'void orb_page_os_abort(httpd_req_t *req)', "lint-os"),
    ("lint: orb_page_os.c — the piece size is one number, pinned twice",
     '_Static_assert(ORB_PAGE_PIECE == ORB_APP_REGION_PIECE && ORB_PAGE_PIECE == ORB_PZ_CD_MAX',
     '// mutant: the pin is gone\n_Static_assert(1 == 1', "lint-os"),
    # ---- lint: the region door (lint_install_pread) ----
    ("lint: region door — a read is capped at one piece before anything else",
     'editor_crc == 0 || n > ORB_APP_REGION_PIECE ||',
     'editor_crc == 0 || n > ORB_APP_REGION_PIECE * 2u ||', "lint-install"),
    ("lint: region door — the mount check takes the same mutex the open needs",
     '    if (orb_app_upload_busy()) {\n        if (why) *why = "an upload holds the card";',
     '    orb_sd_lock();\n    if (orb_app_upload_busy()) {\n'
     '        if (why) *why = "an upload holds the card";', "lint-install"),
    ("lint: region door — no httpd call hides in a lock",
     '    size_t pos = (size_t)h.editor_off + (size_t)off;',
     '    size_t pos = (size_t)h.editor_off + (size_t)off;\n'
     '    (void)httpd_resp_set_status(NULL, "200 OK");', "lint-install"),
    ("lint: region door — a size report still drops the lock it took",
     '    if (n == 0) {\n        close(fd);\n        orb_sd_unlock();\n'
     '        return ESP_OK;                             /* a size report, and nothing else */',
     '    if (n == 0) {\n        close(fd);\n        return ESP_OK;', "lint-install"),
    # ---- lint: the build and the header pins ----
    ("lint: the build ships the page server",
     '        "page/orb_page.c"', '        # mutant: not built', "lint-cmake"),
    ("lint: the build ships the OS seam",
     '        "page/orb_page_os.c"', '        # mutant: not built', "lint-cmake"),
    ("lint: the header — the tables are the header's 8",
     '#define ORB_PAGE_APPS_MAX 8u', '#define ORB_PAGE_APPS_MAX 12u', "lint-header"),
    ("lint: the header — one piece, one number, both ways",
     '#define ORB_PAGE_PIECE 32768u', '#define ORB_PAGE_PIECE 65536u', "lint-header"),
    # ---- T-registry: the boot-only table, its vetting and its bound ----
    ("T-registry: the seal fence is the first word",
     '    if (s_sealed) return ESP_ERR_INVALID_STATE;        /* the fence: boot-only (§3.4) */',
     '    if (s_sealed && 0 == 1) return ESP_ERR_INVALID_STATE;', "page"),
    ("T-registry: a rejection leaves no hole — the ninth slot really is the ninth",
     '        if (s_reg[i].slug == NULL && at == ORB_PAGE_APPS_MAX) at = i;',
     '        if (s_reg[i].slug == NULL && 0 == 1) at = i;', "page"),
    ("T-registry: the table is bounded by the header's 8, not by a caller's count",
     '    if (at == ORB_PAGE_APPS_MAX) return ESP_ERR_NO_MEM;',
     '    if (at == ORB_PAGE_APPS_MAX + 8u) return ESP_ERR_NO_MEM;', "page"),
    # It never bit before gal59 for a driver reason, not a code reason: `add` split its spec on
    # the first colon, so "hex:612e62:g" reached the registry as the path "hex" and the method
    # 612, and the suite's only bad-path assertion was really refusing an unknown method. With the
    # split taken past the prefix (HTTP_FAKE_C), this is nine refused paths and nine 404s at the
    # OPTIONS door — and the fill loop below them in http_checks, which is how a refusal that
    # keeps no slot shows: the same slug goes on to take its one clean row.
    ("T-registry: the path a registrant names is not vetted",
     '        if (r->path == NULL || r->handler == NULL || !orb_page_rest_ok(r->path))\n'
     '            return ESP_ERR_INVALID_ARG;',
     '        if (r->path == NULL || r->handler == NULL)\n            return ESP_ERR_INVALID_ARG;',
     "page"),
    # ---- the rest of the lint rules, each with its own mutant ----
    ("lint: the CSP header name belongs to orb_page.c alone",
     '#include "orb_page_os.h"\n\n#include <errno.h>',
     '#include "orb_page_os.h"\n\nstatic const char *mut_csp = "Content-Security-Policy";\n'
     '\n#include <errno.h>', "lint-os-file"),
    ("lint: orb_page_os.c — the seam includes every OS header it needs",
     '#include "orb_sd.h"            /* orb_sd_ensure_mounted */',
     '/* mutant: orb_sd.h is not included */', "lint-os"),
    ("lint: orb_page_os.c — the page tables are at least the app cap",
     '_Static_assert(ORB_PAGE_APPS_MAX >= ORB_APP_CAP', '// mutant\n_Static_assert(1 == 1',
     "lint-os"),
    ("lint: orb_page_os.c — the free wrapper wraps heap_caps_free",
     'void orb_page_os_free(void *p)\n{\n    heap_caps_free(p);',
     'void orb_page_os_free(void *p)\n{\n    (void)p;', "lint-os"),
    ("lint: main/page purity — the server itself includes no OS header",
     '#include "orb_page_os.h"', '#include "orb_page_os.h"\n#include "orb_app.h"', "lints"),
    ("lint: the header — the owner seam is declared where §3.6 names it",
     'bool orb_page_owner_ok(const char *slug);', '/* mutant: the seam is not declared */',
     "lint-header"),
    ("lint: the header — the pass is declared beside the seam",
     'void orb_page_set_pass(const char *slug, const char *tok);', '/* mutant: no pass */',
     "lint-header"),
    ("lint: the region door is declared in orb_app_install.h",
     'esp_err_t orb_app_region_pread(const char *slug,', '/* mutant: the door is not declared */',
     "lint-door"),
    ("lint: the region door reports the region's size in its own declaration",
     'uint32_t n, uint32_t *region_size, const char **why);',
     'uint32_t n, uint32_t *out_size, const char **why);', "lint-door"),
    ("lint: §3.3's 409 sentence is the design's words, not a paraphrase",
     'static const char S_VERSION[]  = "the card holds a different build of this app than the '
     'one installed: install it again";',
     'static const char S_VERSION[]  = "the card holds another build: reinstall";', "lints"),
    ("lint: §3.3's no-card sentence is the design's words, not a paraphrase",
     'static const char S_NOCARD[]   = "there is no card in the orb";',
     'static const char S_NOCARD[]   = "no card";', "lints"),
    # ---- gal5-3: the wiring. One swapped text at a time, each judged by its W- lint alone
    # (the net and html mutants never reach gcc: registration is a boot-time fact). ----
    ("W-matcher: httpd matches without the wildcard hook",
     'cfg.uri_match_fn       = httpd_uri_match_wildcard;',
     'cfg.uri_match_fn       = NULL;   /* mutant: back to exact matching: the four routes '
     'register and answer nothing */', "lint-net"),
    ("W-last-four: the page entry is a POST route",
     '{ .uri = "/apps/*",        .method = HTTP_GET,     .handler = orb_page_h_page },',
     '{ .uri = "/apps/*",        .method = HTTP_POST,    .handler = orb_page_h_page },',
     "lint-net"),
    ("W-last-four: an OS route grows a wildcard of its own",
     '{ .uri = "/api/v1/apps/settings", .method = HTTP_GET, .handler = h_app_settings },',
     '{ .uri = "/api/v1/apps/settings*", .method = HTTP_GET, .handler = h_app_settings },',
     "lint-net"),
    ("W-gate-all: an OS route is dispatched bare, past the Origin gate",
     'e = page_row ? entry->handler(req) : orb_page_os_gate(req);',
     'e = entry->handler(req);   /* mutant: Origin null reaches every OS route */',
     "lint-net"),
    ("W-gate-all: the Origin gate gets another row than the entry",
     '    req->user_ctx = (void *)entry;\n    e = page_row',
     '    req->user_ctx = NULL;\n    e = page_row', "lint-net"),
    ("W-gate-all: the page entry itself gets wrapped",
     'const bool page_row = entry->handler == orb_page_h_page || entry->handler == orb_page_h_api ||',
     'const bool page_row = entry->handler == orb_page_h_api ||', "lint-net"),
    ("W-gate-all: the loop registers the table entry instead of its gated copy",
     'httpd_register_uri_handler(s_server, &gated)',
     'httpd_register_uri_handler(s_server, &uris[i])', "lint-net"),
    ("W-init-seal: the page tables never boot",
     '    orb_page_init();\n',
     '', "lint-net"),
    ("W-init-seal: the registry stays open after the server is up",
     '    orb_page_seal();',
     '    (void)0;                   /* mutant: no seal: routes could appear at runtime */',
     "lint-net"),
    ("W-ceiling: the ceiling stays at the old number",
     'cfg.max_uri_handlers  = 112;',
     'cfg.max_uri_handlers  = 84;', "lint-net"),
    ("W-no-cors-in-net: a CORS header reaches orb_net.c",
     '#include "orb_page.h"       /* gal5: the page server\'s handlers, its gate on every '
     'other route */',
     '#include "orb_page.h"       /* gal5: and Access-Control-Allow-Origin on every route '
     '*/', "lint-net"),
    ("W-page-key: the key is spelled href",
     'snprintf(pg, sizeof pg, ",\\"page\\":\\"/apps/%s/\\"", e_slug);',
     'snprintf(pg, sizeof pg, ",\\"href\\":\\"/apps/%s/\\"", e_slug);', "lint-net"),
    ("W-page-key: the key rides -1 too — an unread card claims a page",
     'if (orb_page_has(a->slug) == 1)',
     'if (orb_page_has(a->slug) >= 0)', "lint-net"),
    ("W-page-key: the key lands after dist, not after title",
     '"{\\"slug\\":\\"%s\\",\\"title\\":\\"%s\\"%s,\\"dist\\":\\"%s\\",\\"settings\\":",',
     '"{\\"slug\\":\\"%s\\",\\"title\\":\\"%s\\",\\"dist\\":\\"%s\\"%s,\\"settings\\":",',
     "lint-net"),
    ("W-open-button: the new window keeps its opener",
     '    if (w) w.opener = null;\n', '', "lint-html"),
    ("W-open-button: the window opens on the page's old entry URL, unsigned",
     '    var w = window.open("", "_blank");', '    var w = window.open(url, "_blank");', "lint-html"),
    ("W-open-button: the button navigates without the signed open",
     '    pageOpen(p.slug).then(function (u) {\n      if (w) w.location.replace(withLook(u));',
     '    Promise.resolve(url).then(function (u) {\n      if (w) w.location.replace(withLook(u));',
     "lint-html"),
    ("W-open-button: any answer's page is taken, /apps/ or not",
     'typeof d.page === "string" && d.page.slice(0, 6) === "/apps/" ? d.page : ""',
     'd.page !== undefined ? String(d.page) : ""', "lint-html"),
    ("W-open-button: a box is drawn with no page",
     'if (url) pageBox(p, url)',
     'pageBox(p, url)', "lint-html"),
]


def http_section(tmp):
    """The gal5-2 half: orb_page.c verbatim on a fake httpd, every id of §3.6 in order."""
    err = build_http(tmp)
    if err:
        sys.exit("httpd half will not compile:\n" + err[-6000:])
    run_http_section(tmp, os.path.join(tmp, "httpdrv"))
    http_says()


def cap_checks(h, reg):
    """§71 rulings 1, 3, 4: a route set for every installed app holding a permission, under that
    app's own slug; absent for an app without it; the handler told the ROW's slug, never the
    URI's. Its own boot of the fake: cap sets register before the seal."""
    def addcap(spec):
        return int(h.ask("addcap " + spec).split("=")[1])
    h.ask("seed 3000")
    h.ask("card 0")
    for slug, crc in (("aa", 0xA101), ("bb", 0xB101), ("cc", 0xC101)):
        h.ask("app %s %d" % (slug, crc))
        check(h.ask("region %s %s %d 0" % (slug, reg["a"], crc)) == "OK",
              "§71: the fake serves %s a page region" % slug)
    check(h.ask("region oldcc %s %d 0" % (reg["a"], 0xC101)) == "OK",
          "§71: the alias's page reads the row's region")
    h.ask("caps aa 0x1000")                         # CAP_PHOTOS = 12
    h.ask("caps cc 0x1000")
    h.ask("alias cc oldcc")
    check(h.ask("rslug") == "RS now=- os=-", "§71: the route slug is NULL before any request")
    check(addcap("12 list:g add:p fail:g:f") == 0, "§71: a cap set registers")
    check(addcap("12 x:g") == E_ARG, "§71: a permission registers one set, once")
    check(addcap("32 x:g") == E_ARG, "§71: a cap past 31 is refused")
    check(addcap("13 x:g x:g") == E_ARG, "§71: a duplicate (path, method) inside a set is refused")
    check(addcap("13 x:g:h") == E_ARG, "§71: a NULL handler is refused")
    check(addcap("-") == E_ARG, "§71: NULL routes / n 0 are refused")
    check(addcap("13 y:g") == 0, "§71: a second permission gets its own set")
    check(addcap("14 z:g") == E_NOMEM, "§71: past ORB_PAGE_CAP_SETS sets is NO_MEM")
    check(int(h.ask("add aa list:g").split("=")[1]) == 0,
          "§71: a per-slug route of the same path registers beside the cap set")
    h.ask("seal")
    check(addcap("15 w:g") == E_STATE, "§71: after the seal a cap set is INVALID_STATE")

    # page-auth §3.4: the page server mints no token; each page's session is the K2 core's
    # (its signed open), handed over as h_gate hands it (`sess`), as in T-token-shape
    tok = {}
    for seed, slug in ((3001, "aa"), (3101, "bb"), (3201, "cc"), (3301, "oldcc")):
        tok[slug] = tok_from_seed(seed)
        check(h.ask("sess %s %s" % (slug, tok[slug])) == "OK", "§71: the core holds %s's page session" % slug)

    r = http_req(h, GM, "/api/v1/apps/aa/list", o=b"null", x=tok["aa"].encode())
    check(r["st"] == "200 OK" and r["bd"].decode() == '{"ran":"app"}',
          "§71: the slug's own per-slug route answers before the cap set (got %r)" % r["bd"])
    r = http_req(h, PM, "/api/v1/apps/aa/add", o=b"null", x=tok["aa"].encode())
    check(r["st"] == "200 OK" and r["bd"].decode() == '{"slug":"aa"}',
          "§71: an app holding the permission gets the cap route, told its own slug (got %r)" % r["bd"])
    r = http_req(h, GM, "/api/v1/apps/bb/list", o=b"null", x=tok["bb"].encode())
    check(r["st"] == "404 Not Found" and r["bd"].decode() == J_NOROUTE and r["apr"] == 0,
          "§71: an app without the permission has no such route — the unknown-route 404")
    r = http_req(h, PM, "/api/v1/apps/aa/add", o=b"null", x=tok["bb"].encode())
    check(r["st"] == "403 Forbidden" and r["apr"] == 0,
          "§71: another app's token never reaches a cap route (got %s)" % r["st"])
    r = http_req(h, PM, "/api/v1/apps/oldcc/add", o=b"null", x=tok["oldcc"].encode())
    check(r["st"] == "200 OK" and r["bd"].decode() == '{"slug":"cc"}',
          "§71: an alias in the URI serves the ROW's slug, never the alias (got %r)" % r["bd"])
    check(h.ask("rslug").startswith("RS now=- "), "§71: the route slug is NULL after a handler")
    r = http_req(h, GM, "/api/v1/apps/aa/fail", o=b"null", x=tok["aa"].encode())
    check(r["rc"] == -1 and h.ask("rslug").startswith("RS now=- "),
          "§71: a handler that fails still leaves the route slug NULL afterwards")
    r = http_req(h, PM, "/os", o=b"http://orb")
    check(r["osr"] == 1 and h.ask("rslug") == "RS now=- os=-",
          "§71: an OS route never sees a route slug")
    r = http_req(h, OM, "/api/v1/apps/aa/add", o=b"null", m=b"POST")
    check(r["st"] == "204 No Content", "§71: a cap route's preflight answers for a holder (got %s)" % r["st"])
    r = http_req(h, OM, "/api/v1/apps/bb/add", o=b"null", m=b"POST")
    check(r["st"] == "404 Not Found", "§71: and 404s for an app without the permission")
    h.ask("caps aa 0")
    r = http_req(h, PM, "/api/v1/apps/aa/add", o=b"null", x=tok["aa"].encode())
    check(r["st"] == "404 Not Found" and r["apr"] == 0,
          "§71: a permission closed between two requests takes the route away")


def run_http_section(tmp, exe, lints=True):
    """One boot of the fake, the lints on the shipped texts, then the scripted run."""
    h = Http(exe, os.path.join(tmp, "httpdrv.err"))
    try:
        if lints:
            http_lints()
        http_checks(h, http_fixtures(tmp))
    finally:
        h.close()
    h = Http(exe, os.path.join(tmp, "httpdrv_cap.err"))
    try:
        cap_checks(h, http_fixtures(tmp))
    finally:
        h.close()


def run_page_mutant(tmp, src):
    """A mutated orb_page.c: the lints judge its text, the scripted run its behaviour."""
    http_lints(page=src)
    mut = os.path.join(tmp, "orb_page_mutant.c")      # build_http takes a PATH: handing it the
    with open(mut, "w") as f:                         # text made gcc fail on every mutant, and a
        f.write(src)                                  # build failure counts as caught
    err = build_http(tmp, mut)
    if err:
        raise RuntimeError(err)
    run_http_section(tmp, os.path.join(tmp, "httpdrv"), lints=False)


def run_lint_mutant(where, src):
    """A mutant the lints alone judge: the text never reaches gcc."""
    if where == "lint-os-file":
        http_lints(osc=src)                       # the disk-level scan over main/'s texts
    elif where == "lint-door":
        check("esp_err_t orb_app_region_pread(" in src,
              "orb_app_install.h declares the region door the page server rides on")
        check("uint32_t *region_size" in src and "uint32_t editor_crc" in src,
              "the door's declaration reports the region's size and takes the build it re-checks")
    if where == "lints":
        http_lints(page=src)
    elif where == "lint-os":
        lint_os_text(src)
    elif where == "lint-install":
        lint_install_pread(src)
    elif where == "lint-cmake":
        http_lints(cm=src)
    elif where == "lint-header":
        lint_header_text(src)
    elif where == "lint-net":
        lint_net_wiring(src)
    elif where == "lint-html":
        lint_html_wiring(src)


def lint_header_text(text):
    """orb_page.h: the two numbers the slice is sized by, and one home for the CSP."""
    check(re.search(r"#define\s+ORB_PAGE_APPS_MAX\s+8u\b", text) is not None,
          "the header pins the tables at 8 (ORB_PAGE_APPS_MAX)")
    check(re.search(r"#define\s+ORB_PAGE_PIECE\s+32768u\b", text) is not None,
          "the header pins the piece at 32768 (ORB_PAGE_PIECE)")
    check(re.search(r"#define\s+ORB_PAGE_CSP\b", text) is None,
          "T-csp-everywhere: orb_page.h does not re-spell the CSP: the rules header owns it")
    check(re.search(r"bool orb_page_owner_ok\(const char \*slug\);", text) is not None,
          "the owner seam is declared for the one place §3.6 names")
    check(re.search(r"void orb_page_set_pass\(const char \*slug, const char \*tok\);", text)
          is not None, "page-auth §3.4: the pass h_gate hands over is declared")


# =======================================================================================
# gal5-3: the wiring. orb_net.c registers the page server's four routes last, wraps every
# other entry in orb_page_os_gate, and answers the settings page with the page key; the
# settings page draws the Open row. None of that is behaviour this suite can execute — it
# is httpd's own registration and a browser — so it is pinned on the texts, exactly as
# http_lints pins orb_page.c's shape. Each lint below answers to a W- id and each id has
# at least one lint mutant (PMUT, judges "lint-net" and "lint-html").
# =======================================================================================

W_IDS = ("W-matcher", "W-last-four", "W-gate-all", "W-init-seal", "W-ceiling",
         "W-no-cors-in-net", "W-page-key", "W-editor-key", "W-open-button")
W_BLURBS = {
    "W-matcher": "httpd matches by wildcard, and only the four page templates carry one",
    "W-last-four": "the table's last four entries are the page routes, in order",
    "W-gate-all": "h_gate sends every non-page row through the OS gate with the row as ctx",
    "W-init-seal": "orb_page_init precedes the registration loop and orb_page_seal follows it",
    "W-ceiling": "max_uri_handlers is 112 and the textual count fits under it",
    "W-no-cors-in-net": "orb_net.c never names a CORS header: main/page/ owns CORS alone",
    "W-page-key": "h_app_settings asks orb_page_has and answers the page key after the title",
    "W-editor-key": "the card row says editor after editor_crc, and a silent card keeps the old word",
    "W-open-button": "the Open row exists only under d.page and opens noopener",
}

PAGE_HANDLERS = ("orb_page_h_page", "orb_page_h_api", "orb_page_h_preflight")


def lint_net_wiring(text):
    """The checks gal5-3 holds orb_net.c to, judged on its text."""
    n0 = checks
    # The signature ends in the brace: the file's first "net_start_httpd(void)" is the
    # forward declaration, and _fn_body starts looking for { where the signature left off.
    netfn = _fn_body(text, "static esp_err_t net_start_httpd(void)\n{")
    check(netfn is not None, "W-matcher: net_start_httpd is where the wiring lint looks")
    # ---- W-matcher: the wildcard matcher is set, inside the start function, with its reason.
    check(re.search(r"cfg\.uri_match_fn\s*=\s*httpd_uri_match_wildcard\s*;", netfn or "") is not None,
          "W-matcher: cfg.uri_match_fn = httpd_uri_match_wildcard is set in net_start_httpd")
    check("first" in (netfn or "").lower(),
          "W-matcher: the comment names the reason the wildcards go last — httpd takes the first match")
    n1 = checks
    # ---- W-last-four: the table ends with the four page routes, in order, and no other
    # template carries a wildcard character.
    tbl = None
    if "static const httpd_uri_t uris[]" in text:
        tbl = text.split("static const httpd_uri_t uris[]", 1)[1].split("\n    };", 1)[0]
    check(tbl is not None, "W-last-four: the route table is where the lint looks")
    ent = re.findall(r'\{ \.uri = "([^"]+)",\s*\.method = (HTTP_\w+),\s*\.handler = (\w+)\s*\}',
                     tbl or "")
    check(tbl is not None and len(ent) == (tbl or "").count('{ .uri = "'),
          "W-last-four: every table entry parses for the lint (%d of %d)"
          % (len(ent), (tbl or "").count('{ .uri = "')))
    want4 = [("/apps/*", "HTTP_GET", "orb_page_h_page"),
             ("/api/v1/apps/*", "HTTP_GET", "orb_page_h_api"),
             ("/api/v1/apps/*", "HTTP_POST", "orb_page_h_api"),
             ("/api/v1/apps/*", "HTTP_OPTIONS", "orb_page_h_preflight")]
    check(ent[-4:] == want4, "W-last-four: the final four entries are the page routes, in order")
    check(not [u for u, _m, h in ent[:-4] if "*" in u or u.endswith("?")],
          "W-last-four: no other table entry is a wildcard template")
    n2 = checks
    # ---- W-gate-all: the loop registers a copy of every entry, gated, and leaves only the
    # page server's own three handlers unwrapped.
    loop = None
    li = (netfn or "").find("for (size_t i = 0;")
    if li >= 0:
        k = (netfn or "").find("{", li)
        depth = 0
        for j in range(k, len(netfn)):
            if netfn[j] == "{":
                depth += 1
            elif netfn[j] == "}":
                depth -= 1
                if depth == 0:
                    loop = netfn[k:j + 1]
                    break
    check(loop is not None, "W-gate-all: the registration loop is where the lint looks")
    lc = _code_of(loop or "")
    # Since the integration-9 merge the loop registers K2's h_gate for every row (one door, one
    # guard: host_auth_gate_test pins that), and h_gate is where the OS gate is applied: it
    # dispatches every row but the page server's three through orb_page_os_gate, with the row
    # itself in req->user_ctx, the gate's way back to the real handler.
    gfn = _fn_body(text, "static esp_err_t h_gate(httpd_req_t *req)\n{")
    gc = _code_of(gfn or "")
    check(gfn is not None, "W-gate-all: h_gate is where the lint looks")
    check("e = page_row ? entry->handler(req) : orb_page_os_gate(req);" in gc,
          "W-gate-all: h_gate dispatches a non-page row through orb_page_os_gate")
    check(re.search(r"req->user_ctx = \(void \*\)entry;\s*e = page_row", gc) is not None,
          "W-gate-all: the row itself is req->user_ctx when the OS gate runs — its way back to the real handler")
    guard = re.findall(r"entry->handler == (orb_page_h_\w+)", gc)
    check(sorted(guard) == sorted(PAGE_HANDLERS),
          "W-gate-all: the only handlers left unwrapped are the page server's three (%s)"
          % ",".join(sorted(guard)))
    check("httpd_register_uri_handler(s_server, &gated)" in lc
          and "httpd_register_uri_handler(s_server, &uris[i])" not in lc,
          "W-gate-all: the loop registers the copy, never the table entry itself")
    check("raise max_uri_handlers" in lc,
          "W-gate-all: the failed-registration log stays, so a full table still says so")
    n3 = checks
    # ---- W-init-seal: the page tables boot before the loop and seal after it.
    fi = (netfn or "").find("orb_page_init();")
    fj = (netfn or "").find("for (size_t i = 0;")
    fs = (netfn or "").find("orb_page_seal();")
    check(0 <= fi < fj, "W-init-seal: orb_page_init() precedes the registration loop")
    check(fj < fs, "W-init-seal: orb_page_seal() follows the registration loop")
    n4 = checks
    # ---- W-ceiling: 84, and the textual count fits.
    mcap = re.search(r"max_uri_handlers\s*=\s*(\d+)", text)
    cap = int(mcap.group(1)) if mcap else -1
    nroutes = text.count('{ .uri = "')
    # 112 since v1.9.16: the studio and apps/perms pairs (the dial's STUDIO MODE and Permissions
    # pages, moved to the phone page) brought the textual count past 104.
    check(cap == 112, "W-ceiling: cfg.max_uri_handlers is 112 (it is %d)" % cap)
    check(0 < nroutes <= cap,
          "W-ceiling: the textual count of routes (%d) fits the ceiling (%d)" % (nroutes, cap))
    n5 = checks
    # ---- W-no-cors-in-net: CORS lives in main/page/ alone.
    check("Access-Control-" not in text,
          "W-no-cors-in-net: orb_net.c names no CORS header anywhere (gal5-design §3.4)")
    n6 = checks
    # ---- W-page-key: h_app_settings answers the key only for a slug that has a page.
    fn = _fn_body(text, "static esp_err_t h_app_settings(httpd_req_t *req)")
    check(fn is not None, "W-page-key: h_app_settings is where the lint looks")
    check("orb_page_has(a->slug) == 1" in (fn or ""),
          "W-page-key: the key rides exactly orb_page_has's 1, never its 0 or -1")
    check('\\"page\\":\\"/apps/' in (fn or ""),
          "W-page-key: the opening object carries the page key with the /apps/ path")
    check('"title\\":\\"%s\\"%s' in (fn or ""),
          "W-page-key: the key slots in right after the title, before dist")
    n7 = checks
    # ---- W-editor-key: gal46. The card tier's row says what its region holds, not merely
    # that it holds something, and the answer comes from the same cache the Open button
    # reads. A compiled row was never a container, so it says nothing: the first of the
    # function's two format strings must stay as it is.
    fn = _fn_body(text, "static void apps_send_installed(httpd_req_t *req, char *row, size_t rowsz)")
    check(fn is not None, "W-editor-key: apps_send_installed is where the lint looks")
    body = fn or ""
    pieces = body.split("const int w = snprintf(row, rowsz,")
    check(len(pieces) == 3,
          "W-editor-key: the installed tier still formats two rows — the built-in's and the card's (%d)"
          % (len(pieces) - 1))
    check(len(pieces) == 3 and '\\"editor\\":' not in pieces[1],
          "W-editor-key: the compiled row carries no editor word: a built-in was never a region")
    card = pieces[2] if len(pieces) == 3 else ""
    check('\\"editor_crc\\":%" PRIu32 ",\\"editor\\":%s,\\"version\\"' in card,
          "W-editor-key: the card row answers editor where editor_crc stops and version starts")
    check("orb_page_editor_has(a->slug)" in body,
          "W-editor-key: the word comes from the dial's own editor answer, not from a table")
    check(re.search(r"ed_has\s*==\s*1\s*\|\|\s*\(ed_has\s*<\s*0\s*&&\s*a->editor_crc\s*!=\s*0\)",
                    body) is not None,
          "W-editor-key: a card that cannot say now keeps the old answer (true iff editor_crc != 0)")
    return [n1 - n0, n2 - n1, n3 - n2, n4 - n3, n5 - n4, n6 - n5, n7 - n6, checks - n7]


def settings_built():
    """The settings page as the build sends it (its words filled in by tools/orb_page_words.py)."""
    sys.path.insert(0, P("tools"))
    import orb_page_words
    return orb_page_words.built("settings")


def lint_html_wiring(text):
    """The app's page button (moved 2026-11-21 from the app's settings to its pane in the theme
    carousel, owner): the URL only from d.page and only an /apps/ one, no page no box, opened
    an opener-less window sent to the signed open's session (page-auth §3.5); the settings fold
    opens nothing."""
    n0 = checks
    po = _fn_body(text, 'function pageOf(slug) {') or ""
    pb = _fn_body(text, 'function pageBox(p, url) {') or ""
    oa = _fn_body(text, 'function openApp(app, body) {') or ""
    check(po != "" and pb != "" and oa != "", "W-open-button: pageOf, pageBox and openApp are where the lint looks")
    check('typeof d.page === "string"' in po and '"/apps/"' in po,
          "W-open-button: the URL is taken under a d.page test, and only an /apps/ one")
    # page-auth §3.5: the window opens on the click (empty, no opener) and is sent to the session
    # the signed open answers; the entry URL d.page names is never navigated to.
    check('var w = window.open("", "_blank");' in pb and "if (w) w.opener = null;" in pb and
          pb.find('window.open("", "_blank")') < pb.find("pageOpen(p.slug)") and
          "w.location.replace(withLook(u))" in pb and "w.close()" in pb and "window.open(url" not in pb,
          'W-open-button: the button opens an empty window with no opener, then the signed open\'s URL')
    check("if (url) pageBox(p, url)" in text, "W-open-button: no page, no box")
    check("window.open" not in oa and 'el("div", "row sub", W("No settings to change here."))' in oa,
          "W-open-button: the settings fold opens nothing, and says so when it has nothing")
    return [checks - n0]


def section_wiring():
    """gal5-3's half of the suite: the wiring lints, then the claim that every id bites."""
    src = open(os.path.abspath(__file__)).read()
    check(len(MUTATIONS) + len(PMUT) >= 174,
          "the suite ships %d mutants: gal5-2's 166 plus gal5-3's wiring, at least 8"
          % (len(MUTATIONS) + len(PMUT)))
    net = lint_net_wiring(open(NET_C, encoding="utf-8", errors="replace").read())
    html = lint_html_wiring(settings_built())
    for i, n in zip(W_IDS, net + html):
        check(n >= 1, "%s carries at least one assertion" % i)
        check(len(re.findall(re.escape(i) + r"[: ]", src)) >= 1,
              "%s is labelled on at least one assertion" % i)
        check(any(m[0].startswith(i) and m[3] in ("lint-net", "lint-html") for m in PMUT),
              "%s has a lint mutant of its own" % i)
        say("%s: %d assertions — %s", i, n, W_BLURBS[i])


def page_mutation_pass(tmp, page_src, os_src, inst_src, hdr_src, cmake_src, door_src,
                       net_src, html_src):
    """The page-server mutants: one flipped clause at a time, each judged by the same run."""
    global fails
    bases = {"page": page_src, "lints": page_src, "lint-os": os_src,
             "lint-install": inst_src, "lint-cmake": cmake_src, "lint-header": hdr_src,
             "lint-door": door_src, "lint-os-file": os_src,
             "lint-net": net_src, "lint-html": html_src}
    check(len(MUTATIONS) + len(PMUT) >= 174,
          "the suite ships %d mutants: gal5-2's 166 plus gal5-3's wiring, at least 8"
          % (len(MUTATIONS) + len(PMUT)))
    for i in IDS20:
        check(any(m[0].startswith(i) for m in PMUT), "%s has a mutant of its own" % i)
    for w in ("page", "lints", "lint-os", "lint-os-file", "lint-install", "lint-cmake",
              "lint-header", "lint-door", "lint-net", "lint-html"):
        check(sum(1 for m in PMUT if m[3] == w) >= (1 if w != "page" else 40),
              "the %s judge carries its share of the mutants (%d)"
              % (w, sum(1 for m in PMUT if m[3] == w)))
    for lr in ("the CSP", "allocator", "card lock", "PSRAM", "160 bytes", "owner seam",
               "before any status", "includes", "piece", "httpd call", "the lock", "build ships"):
        check(any(lr in m[0] for m in PMUT if m[3] != "page"),
              "a mutant judges the lint rule that mentions %r" % lr)
    caught = 0
    for label, old, new, where in PMUT:
        base = bases[where]
        if base.count(old) != 1:
            print("MISSED  %s (the anchor appears %d times: the code moved)"
                  % (label, base.count(old)))
            continue
        src = base.replace(old, new)
        fails = 0
        try:
            if where == "page":
                run_page_mutant(tmp, src)
            else:
                run_lint_mutant(where, src)
            bit, how = fails > 0, "%d checks failed" % fails
        except RuntimeError as ex:
            bit, how = True, "will not compile: %s" % str(ex).splitlines()[-1][:70]
        except SystemExit:
            bit, how = True, "the driver died under it"
        except Exception as ex:                                       # noqa: BLE001
            bit, how = True, "the checks could not read the mutant (%s)" % type(ex).__name__
        if bit:
            caught += 1
            print("BIT     %-54s (%s)" % (label, how))
        else:
            print("MISSED  " + label)
    fails = 0
    return caught


def build(tmp, out, rules_c, zip_c):
    """The two shipped .c files verbatim and the driver: one gcc call, the build's own flags."""
    drv = os.path.join(tmp, "drv.c")
    with open(drv, "w") as f:
        f.write(DRIVER_A)
    args = ["gcc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-D_GNU_SOURCE",
            "-fsanitize=address"]
    for i in INC:
        args += ["-I", i]
    r = subprocess.run(args + [drv, rules_c, zip_c, "-lm", "-o", out],
                       capture_output=True, text=True)
    return r.stderr if r.returncode else ""


def run_section(d, tmp, where):
    """The checks that judge a mutation in one file."""
    if where == "zip":
        section_zip(d, tmp)
    else:
        section_rules(d)


SILENT = False


def say(fmt, *a):
    if not SILENT:
        print(fmt % a)


def main():
    global fails, checks, SILENT
    mode_mut = "--mutations" in sys.argv[1:]
    rules_src, zip_src = open(RULES_C).read(), open(ZIP_C).read()
    page_src, os_src = open(PAGE_C).read(), open(OS_C).read()
    inst_src, hdr_src = open(INSTALL_C).read(), open(PAGE_H).read()
    cmake_src = open(CMAKE).read()
    net_src = open(NET_C, encoding="utf-8", errors="replace").read()
    html_src = settings_built()
    with tempfile.TemporaryDirectory(prefix="hostpage") as tmp:
        section_lints(rules_src, zip_src)
        if mode_mut:
            caught = 0
            SILENT = True
            for label, old, new, where in MUTATIONS:
                base = rules_src if where == "rules" else zip_src
                if base.count(old) != 1:
                    print("MISSED  %s (the anchor appears %d times: the code moved)"
                          % (label, base.count(old)))
                    continue
                src = os.path.join(tmp, "mut.c")
                with open(src, "w") as f:
                    f.write(base.replace(old, new))
                exe = os.path.join(tmp, "mutbin")
                err = build(tmp, exe, src if where == "rules" else RULES_C,
                            src if where == "zip" else ZIP_C)
                if err:
                    print("BIT     %-54s (will not compile: a guard the compiler holds)" % label)
                    caught += 1
                    continue
                fails = 0
                d = Driver(exe, tmp)
                try:
                    run_section(d, tmp, where)
                    bit, how = fails > 0, "%d checks failed" % fails
                except SystemExit:
                    bit, how = True, "the driver died under it: a bound the mutant let through"
                except Exception as ex:                                   # noqa: BLE001
                    bit, how = True, "the checks could not read the mutant (%s)" % type(ex).__name__
                finally:
                    d.close()
                if bit:
                    caught += 1
                    print("BIT     %-54s (%s)" % (label, how))
                else:
                    print("MISSED  " + label)
            fails = 0
            caught += page_mutation_pass(tmp, page_src, os_src, inst_src, hdr_src, cmake_src,
                                         open(INSTALL_H).read(), net_src, html_src)
            caught += csp_mutation_pass(open(RULES_H).read())
            total = len(MUTATIONS) + len(PMUT) + len(CSP_MUT)
            print("mutants caught %d/%d" % (caught, total))
            return 0 if caught == total else 1

        exe = os.path.join(tmp, "drv")
        err = build(tmp, exe, RULES_C, ZIP_C)
        if err:
            sys.exit("COMPILE failed:\n" + err[-4000:])
        d = Driver(exe, tmp)
        try:
            section_rules(d)
            n1 = checks
            section_zip(d, tmp)
            n2 = checks
            section_sdk(d, tmp)
            n2b = checks
        finally:
            d.close()
        http_section(tmp)
        n3 = checks
        section_wiring()
        n4 = checks
        say("gal5-3: %d assertions about the wiring itself — the matcher, the last four, the "
            "gate on all the rest, the boot order, the ceiling, the page key and the Open row",
            n4 - n3)
        say("T-sdk-region: %d assertions that the region apps/sdk/orbsdk.py packs is the "
            "region orb_pz_find reads — every member found, framed and inflated back, the "
            "stamp present and unservable, and no name the path rule would refuse",
            n2b - n2)
        say("T-traversal: %d name and URI cases (paths, route paths, slugs, URIs) plus the zip's "
            "own names: a request stays inside its app's page", COUNT["rules_names"])
        say("T-token-shape: %d Origin, token, gate and preflight cases: 2^128, and a compare "
            "that runs its full length", COUNT["rules_token"] - COUNT["rules_names"])
        say("T-zip-lies: %d honest and damaged regions, none read past its end", n2 - n1)
        say("gal5-2: %d assertions about the handlers themselves — the four headers, the token, "
            "the gate, the preflight, the piece ladder and what each refusal says", n3 - n2)
    print("page: %d passed, %d failed" % (checks - fails, fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())




