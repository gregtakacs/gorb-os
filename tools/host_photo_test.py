#!/usr/bin/env python3
"""host_photo_test.py — the gallery's formats and decisions, compiled and pinned on the host.

main/gallery/orb_photo_fmt.c is the pure half of gal1's worker (gal1-design §4, §5): every
number that lands on the card and every choice the conversion takes without one. It parses
bytes a USB host wrote, and it decides what a 466 px plate of somebody's holiday looks like,
so nothing here is a matter of taste — the key's form, the EXIF bounds, the classification,
the slide-instead-of-shrink clamp, the width the encoder may open at, the header's offsets,
index.bin's every bound, the merge's tie-break, the band's arithmetic and the disc cut's
in-place claim are all pinned, and every one of them is a check that a mutant must bite.

    python3 tools/host_photo_test.py              # all checks, ends "0 failed"
    python3 tools/host_photo_test.py --mutations  # every mutant must bite; rc 0 = all did

The shipped .c is compiled VERBATIM beside main/app/orb_json.c (the crops finder reads
through that tokenizer, not a copy of it) and the driver below, which speaks a line protocol
over stdin: python holds the references, the C answers, and the two must agree. The two big
byte dumps (a band's plane, a cut disc) go to files rather than down the pipe.

The band's reference is the plan's own arithmetic, the strip's a python ramp, the disc's a
from-scratch pack over orb_disc.h's rule read out of the shipped header, and the photo name
rule (ruling 20) is judged byte by byte against a python model and linted against the file
manager's FAT set in orb_sd.c, so a photo the gallery names is one the file manager can delete.
"""
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
import urllib.parse
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FX_SLUG = "album_app"   # §71: the fixture's one photo app (the driver's FX_SLUG)
P = lambda *a: os.path.join(ROOT, *a)
FMT_C, FMT_H = P("main", "gallery", "orb_photo_fmt.c"), P("main", "gallery", "orb_photo_fmt.h")
JSON_C, SD_C = P("main", "app", "orb_json.c"), P("main", "sd", "orb_sd.c")
for _p in (FMT_C, FMT_H, JSON_C, SD_C):
    if not os.path.exists(_p):
        sys.exit("missing " + _p + " — the checks below have no fallback")

INC = [P("main", "gallery"), P("main", "art"), P("main", "app"), P("main", "sd")]
# §71 ruling 2: orb_photo.c asks orb_photo_tree.h which directory entries are the engine's own, so
# the engine build carries the builder and the slug rule it judges with. main/page is on the path
# for that header alone.
PAGE_INC, TREE_C, RULES_C = P("main", "page"), P("main", "gallery", "orb_photo_tree.c"), \
    P("main", "page", "orb_page_rules.c")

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
# The driver: one line in, one line out. Big byte answers go to the named file.
# ---------------------------------------------------------------------------------------
DRIVER_A = r"""
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "orb_photo_fmt.h"
#include "orb_disc.h"

/* The Contract of design §4 and §5.2, pinned where a renumber cannot pass unnoticed: this
 * driver stops compiling the moment one of the header's numbers moves. */
_Static_assert(GAL_PENDING == 0 && GAL_READY == 1 && GAL_UNSUP == 2 && GAL_FAILED == 3 &&
               GAL_PARKED == 4, "index.bin's status column is design §4's");
_Static_assert(GAL_R_NONE == 0 && GAL_R_NOT_JPEG == 1 && GAL_R_PROGRESSIVE == 2 &&
               GAL_R_UNSUPPORTED_JPEG == 3 && GAL_R_TOO_SMALL == 4 && GAL_R_READ == 5 &&
               GAL_R_TRUNC == 6 && GAL_R_WRITE == 7, "design §4's reasons");
_Static_assert(GAL_M_BASELINE == 1u && GAL_M_PROGRESSIVE == 2u && GAL_M_UNSUPPORTED == 4u &&
               GAL_M_SOS == 8u, "design §5.2's flags");
_Static_assert(ORB_GAL_KEY_HEX == 12 && ORB_GAL_MAX_FILES == 2048 && ORB_GAL_NAME_MAX == 56 &&
               ORB_GAL_REC_BYTES == 80 && ORB_GAL_HDR_BYTES == 48 && ORB_GAL_SIDE == 466 &&
               ORB_GAL_PAYLOAD == 343736u && ORB_GAL_PREV_MAX == 1024 &&
               ORB_GAL_BAND_ROWS == 24, "design §4's limits");
_Static_assert(sizeof(gal_row_t) <= ORB_GAL_REC_BYTES &&
               sizeof(gal_walk_entry_t) <= ORB_GAL_REC_BYTES, "a row fits its record");

static uint16_t plane[ORB_GAL_SIDE * ORB_GAL_SIDE];
static uint16_t acc[ORB_GAL_BAND_ROWS * ORB_GAL_SIDE * 4];
static uint8_t src[1024 * 16 * 3];
static uint8_t dst[1024 * 16 * 3];
static uint8_t blob[4 + 32 + 2048 * 80 + ORB_GAL_ALBUM_TABLE_BYTES];   /* gal7-2: a full v2
                                                                          file is records plus
                                                                          a full name table */
static gal_row_t rows[2100];
static gal_walk_entry_t witems[2100];
static gal_album_t albs[ORB_GAL_ALBUM_MAX];
static gal_album_t walbs[ORB_GAL_ALBUM_MAX];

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
        if (n < cap) out[n++] = (uint8_t)(a << 4 | b);
        s += 2;
    }
    return n;
}

static void outhex(const uint8_t *p, size_t n)
{
    for (size_t i = 0; i < n; i++) printf("%02x", p[i]);
}

static uint32_t fbits(float f) { uint32_t u; memcpy(&u, &f, 4); return u; }
static float frombits(uint32_t u) { float f; memcpy(&f, &u, 4); return f; }

/* the ramp the strip and the band both feed: an absolute pixel of a decoded frame */
static void ramp(int x, int y, uint8_t *rgb)
{
    rgb[0] = (uint8_t)((x * 5 + y) & 0xFF);
    rgb[1] = (uint8_t)((x + y * 3) & 0xFF);
    rgb[2] = (uint8_t)((x * y + x) & 0xFF);
}

static uint32_t lcg(uint32_t *s) { *s = *s * 1103515245u + 12345u; return (*s >> 8) & 0xFFFF; }

/* A name crosses the protocol percent-encoded (ruling 20's names carry spaces and commas,
 * the protocol's own separators): decoded in place on the way in, encoded on the way out. */
static char *pct(char *s)
{
    char *o = s;
    for (const char *i = s; *i; i++) {
        if (*i == '%' && hexv(i[1]) >= 0 && hexv(i[2]) >= 0) {
            *o++ = (char)(hexv(i[1]) * 16 + hexv(i[2]));
            i += 2;
        } else {
            *o++ = *i;
        }
    }
    *o = 0;
    return s;
}
static void print_name(const char *n)
{
    for (const unsigned char *p = (const unsigned char *)n; *p; p++) {
        if ((*p >= 'A' && *p <= 'Z') || (*p >= 'a' && *p <= 'z') || (*p >= '0' && *p <= '9') ||
            *p == '.' || *p == '_' || *p == '-') putchar(*p);
        else printf("%%%02X", *p);
    }
}

/* The album table crosses as slot 1 up, ';' joined and percent-encoded like a row
 * name; "-" or empty is the bare root album. parse returns filled slots (1 at the
 * root) or -1 for a spec that does not fit the format; print writes "none" when
 * there is nothing but the root, so the test can read the whole line with a split. */
static int parse_albs(char *s, gal_album_t *out)
{
    if (!s || !*s || !strcmp(s, "-")) {
        memset(&out[0], 0, sizeof out[0]);
        return 1;
    }
    memset(&out[0], 0, sizeof out[0]);
    int n = 1;
    char *save = NULL;
    for (char *tok = strtok_r(s, ";", &save); tok; tok = strtok_r(NULL, ";", &save)) {
        if ((uint32_t)n >= ORB_GAL_ALBUM_MAX) return -1;
        const char *nm = pct(tok);
        if (!*nm || strlen(nm) >= ORB_GAL_NAME_MAX) return -1;
        strncpy(out[n].name, nm, ORB_GAL_NAME_MAX - 1);
        n++;
    }
    return n;
}

static void print_albs(const gal_album_t *a, uint32_t n)
{
    if (n <= 1) {
        printf("none");
        return;
    }
    for (uint32_t i = 1; i < n; i++) {
        printf("%s", i > 1 ? ";" : "");
        print_name(a[i].name);
    }
}

/* rows and walk entries, as the protocol spells them: name,size,key,status,reason,fails
 * [,album] — gal7-2's seventh field rides through when the caller names one, and a walk
 * entry adds its own fourth: name,size,key[,album]. */
static uint32_t parse_rows(char *s, gal_row_t *out, uint32_t cap)
{
    uint32_t n = 0;
    if (!s || !*s) return 0;
    char *save = NULL;
    for (char *tok = strtok_r(s, ";", &save); tok && n < cap; tok = strtok_r(NULL, ";", &save)) {
        char *f[7] = { 0 };
        int nf = 0;
        char *p = tok;
        for (f[nf++] = p; nf < 7 && *p; p++)
            if (*p == ',') { *p = 0; f[nf++] = p + 1; }
        if (nf < 6) break;
        memset(&out[n], 0, sizeof out[n]);
        strncpy(out[n].name, pct(f[0]), ORB_GAL_NAME_MAX - 1);
        out[n].size = (uint32_t)strtoul(f[1], NULL, 10);
        strncpy(out[n].key, f[2], ORB_GAL_KEY_HEX);
        out[n].status = (uint8_t)atoi(f[3]);
        out[n].reason = (uint8_t)atoi(f[4]);
        out[n].fails = (uint8_t)atoi(f[5]);
        if (nf >= 7) out[n].album = (uint8_t)atoi(f[6]);
        n++;
    }
    return n;
}

static void print_rows(const gal_row_t *r, uint32_t n)
{
    if (!n) {
        printf("-");
        return;
    }
    for (uint32_t i = 0; i < n; i++) {
        printf("%s", i ? ";" : "");
        print_name(r[i].name);
        printf(",%u,%.12s,%u,%u,%u", r[i].size, r[i].key, r[i].status, r[i].reason, r[i].fails);
        if (r[i].album) printf(",%u", (unsigned)r[i].album);   /* gal7-2: only when it moved */
    }
}

static uint32_t parse_walk(char *s, gal_walk_entry_t *out, uint32_t cap)
{
    uint32_t n = 0;
    if (!s || !*s) return 0;
    char *save = NULL;
    for (char *tok = strtok_r(s, ";", &save); tok && n < cap; tok = strtok_r(NULL, ";", &save)) {
        char *f[4] = { 0 };
        int nf = 0;
        char *p = tok;
        for (f[nf++] = p; nf < 4 && *p; p++)
            if (*p == ',') { *p = 0; f[nf++] = p + 1; }
        if (nf < 3) break;
        memset(&out[n], 0, sizeof out[n]);
        strncpy(out[n].name, pct(f[0]), ORB_GAL_NAME_MAX - 1);
        out[n].size = (uint32_t)strtoul(f[1], NULL, 10);
        strncpy(out[n].key, f[2], ORB_GAL_KEY_HEX);
        if (nf >= 4) out[n].album = (uint8_t)atoi(f[3]);
        n++;
    }
    return n;
}
"""

DRIVER_B = r"""
static void wr_file(const char *path, const uint8_t *p, size_t n)
{
    if (!path || !*path || path[0] != '/') return;      /* never write into the repo */
    FILE *f = fopen(path, "wb");
    if (!f) return;
    fwrite(p, 1, n, f);
    fclose(f);
}

/* ---- crops.json format 2 (design §3): the table, its text, and one row's change ------
 * A table crosses the pipe as a file of lines "name,size,cx,cy,zoom,rot,auto" with the name
 * hex and the floats as bit patterns, so a round trip is compared bit for bit rather than
 * against a decimal guess, and a 2048-row document never has to fit on a line. */
#define CROPS_ENT_MAX (ORB_GAL_MAX_FILES + 8)
static gal_crop_ent_t cents[CROPS_ENT_MAX];
static char cbuf[1 << 19];                     /* a document, or a table file's text */
static char tbuf[1 << 19];

static size_t rd_file(const char *path, char *out, size_t cap)
{
    FILE *fp = fopen(path, "rb");
    if (!fp) return 0;
    const size_t n = fread(out, 1, cap, fp);
    fclose(fp);
    return n;
}

static int tab_load(const char *path, gal_crop_ent_t *t, int cap)
{
    const size_t n = rd_file(path, tbuf, sizeof tbuf - 1);
    if (n == 0) return -1;
    tbuf[n] = 0;
    int rows = 0;
    char *save = NULL;
    for (char *ln = strtok_r(tbuf, "\n", &save); ln != NULL; ln = strtok_r(NULL, "\n", &save)) {
        char *f[7] = { 0 };
        int nf = 0;
        char *q = ln;
        for (f[nf++] = q; nf < 7 && *q; q++)
            if (*q == ',') { *q = 0; f[nf++] = q + 1; }
        if (nf < 7 || rows >= cap) return -2;                /* a short line or a heaped table */
        const size_t l = unhex(f[0], (uint8_t *)t[rows].name, ORB_GAL_NAME_MAX - 1);
        memset(t[rows].name + l, 0, ORB_GAL_NAME_MAX - l);
        t[rows].crop.size = (uint32_t)strtoul(f[1], NULL, 10);
        t[rows].crop.cx = frombits((uint32_t)strtoul(f[2], NULL, 10));
        t[rows].crop.cy = frombits((uint32_t)strtoul(f[3], NULL, 10));
        t[rows].crop.zoom = frombits((uint32_t)strtoul(f[4], NULL, 10));
        t[rows].crop.rot = atoi(f[5]);
        t[rows].crop.auto_crop = atoi(f[6]) != 0;
        rows++;
    }
    return rows;
}

static bool tab_wr(const char *path, const gal_crop_ent_t *t, int n)
{
    if (!path || !*path || path[0] != '/') return false;     /* never write into the repo */
    FILE *fp = fopen(path, "wb");
    if (fp == NULL) return false;
    for (int i = 0; i < n; i++) {
        for (const unsigned char *p = (const unsigned char *)t[i].name; *p; p++) fprintf(fp, "%02x", *p);
        fprintf(fp, ",%u,%u,%u,%u,%d,%d\n", t[i].crop.size,
                (unsigned)fbits(t[i].crop.cx), (unsigned)fbits(t[i].crop.cy),
                (unsigned)fbits(t[i].crop.zoom), t[i].crop.rot, (int)t[i].crop.auto_crop);
    }
    fclose(fp);
    return true;
}

int main(void)
{
    setvbuf(stdout, NULL, _IONBF, 0);            /* one answer per request, no buffering */
    static char line[1 << 21];   /* a 2048-row index is a long line */
    while (fgets(line, sizeof line, stdin)) {
        if (!strchr(line, '\n') && strlen(line) == sizeof line - 1) {
            int c2;                                          /* a request too long to read: */
            while ((c2 = getchar()) != '\n' && c2 != EOF) {}  /* drain it, do not desync */
            continue;
        }
        char *p = line;
        while (*p == ' ') p++;
        char *cmd = strsep(&p, " \n");
        if (!cmd || !*cmd) continue;

        if (!strcmp(cmd, "fnv")) {
            const size_t n = unhex(strsep(&p, " \n"), blob, sizeof blob);
            const uint64_t h = gal_fnv1a64(blob, n, 0);
            printf("fnv %016llx\n", (unsigned long long)h);
        } else if (!strcmp(cmd, "key")) {
            char *nm = strsep(&p, " \n");
            char *sz = strsep(&p, " \n");
            char key[16];
            gal_key(nm ? nm : "", (uint32_t)strtoul(sz ? sz : "0", NULL, 10), key);
            printf("key %s\n", key);
        } else if (!strcmp(cmd, "pname")) {                 /* the photo name rule, hex in */
            const size_t n = unhex(strsep(&p, " \n"), blob, sizeof blob - 1);
            blob[n] = 0;
            printf("pname %d\n", gal_photo_name_ok((const char *)blob));
        } else if (!strcmp(cmd, "ppath")) {                 /* gal8-3: the display path, hex in */
            const size_t n = unhex(strsep(&p, " \n"), blob, sizeof blob - 1);
            blob[n] = 0;
            printf("ppath %d\n", gal_photo_path_ok((const char *)blob));
        } else if (!strcmp(cmd, "pjoin")) {                 /* album|- name -> ok path */
            char *al = strsep(&p, " \n"), *nm = strsep(&p, " \n");
            char out[ORB_GAL_NAME_MAX];
            memset(out, 0x55, sizeof out);
            const bool ok = gal_photo_path(strcmp(al, "-") ? pct(al) : "", pct(nm), out);
            printf("pjoin %d ", ok);
            if (strnlen(out, sizeof out) == sizeof out) printf("!");
            else if (!out[0]) printf("-");
            else print_name(out);
            printf("\n");
        } else if (!strcmp(cmd, "srec")) {                  /* gal8: hex of 16 header bytes */
            uint8_t hb[ORB_GAL_SHEET_HDR];
            const size_t hn = unhex(strsep(&p, " \n"), hb, sizeof hb);
            char sk[ORB_GAL_KEY_HEX + 1] = "";
            uint16_t sl = 0;
            const bool ok = hn == sizeof hb && gal_sheet_rec_parse(hb, sk, &sl);
            printf("srec %d %s %u\n", ok ? 1 : 0, ok ? sk : "-", (unsigned)sl);
        } else if (!strcmp(cmd, "pfit")) {                  /* album|- name n -> ok leaf */
            char *al = strsep(&p, " \n"), *nm = strsep(&p, " \n");
            const int k = atoi(strsep(&p, " \n"));
            char out[ORB_GAL_NAME_MAX];
            memset(out, 0x55, sizeof out);
            const bool ok = gal_fit_leaf(strcmp(al, "-") ? pct(al) : "", pct(nm), k, out);
            printf("pfit %d ", ok);
            if (strnlen(out, sizeof out) == sizeof out) printf("!");
            else if (!out[0]) printf("-");
            else print_name(out);
            printf("\n");
        } else if (!strcmp(cmd, "iedit")) {      /* rows albs op a|- b|- cap: gal8-3's edits */
            char *rs = strsep(&p, " \n"), *as = strsep(&p, " \n");
            const int op = atoi(strsep(&p, " \n"));
            char *ea = strsep(&p, " \n"), *eb = strsep(&p, " \n");
            const uint32_t cap = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            gal_index_t ix;
            memset(&ix, 0, sizeof ix);
            memset(albs, 0, sizeof(gal_album_t) * ORB_GAL_ALBUM_MAX);
            ix.rows = rows;
            ix.cap = cap;
            ix.count = strcmp(rs, "-") ? parse_rows(rs, rows, 2100) : 0;
            ix.albums = albs;
            ix.album_n = (uint32_t)parse_albs(as, albs);
            ix.generation = 5;
            uint8_t map[ORB_GAL_ALBUM_MAX];
            memset(map, 0x77, sizeof map);
            const int rc = gal_index_edit(&ix, op, strcmp(ea, "-") ? pct(ea) : NULL,
                                          strcmp(eb, "-") ? pct(eb) : NULL, map);
            printf("iedit %d %u %u ", rc, ix.generation, ix.count);
            print_rows(ix.rows, ix.count);
            printf(" ");
            print_albs(ix.albums, ix.album_n);
            printf(" ");
            for (uint32_t i = 0; i < ORB_GAL_ALBUM_MAX; i++) printf("%s%u", i ? "," : "", map[i]);
            printf("\n");
        } else if (!strcmp(cmd, "palb")) {       /* albs path: gal8's album slot of a new row */
            char *as = strsep(&p, " \n");
            char *pa = pct(strsep(&p, " \n"));
            gal_index_t ix;
            memset(&ix, 0, sizeof ix);
            memset(albs, 0, sizeof(gal_album_t) * ORB_GAL_ALBUM_MAX);
            ix.albums = albs;
            ix.album_n = (uint32_t)parse_albs(as, albs);
            printf("palb %u\n", (unsigned)gal_path_album_slot(&ix, pa));
        } else if (!strcmp(cmd, "ccarry")) {     /* tab op a b cap out: gal8-3's crops carry */
            char *tab = strsep(&p, " \n");
            const int op = atoi(strsep(&p, " \n"));
            char *ea = pct(strsep(&p, " \n")), *eb = pct(strsep(&p, " \n"));
            const int cap = atoi(strsep(&p, " \n"));
            char *out = strsep(&p, " \n");
            const int n = tab_load(tab, cents, CROPS_ENT_MAX);
            if (n < 0) { printf("ccarry load %d\n", n); continue; }
            int moved = -7;
            const int got = gal_crops_carry(cents, n, cap, op, ea, eb, &moved);
            printf("ccarry %d %d %d\n", got, moved, got >= 0 && tab_wr(out, cents, got) ? 1 : 0);
        } else if (!strcmp(cmd, "exif")) {
            const size_t n = unhex(strsep(&p, " \n"), blob, sizeof blob);
            printf("exif %d\n", gal_exif_orient(blob, n));
        } else if (!strcmp(cmd, "mark")) {
            const size_t n = unhex(strsep(&p, " \n"), blob, sizeof blob);
            unsigned f = 0;
            const int done = gal_jpeg_markers(blob, n, &f);
            printf("mark %d %u\n", done, f);
        } else if (!strcmp(cmd, "cls")) {
            const int rc = atoi(strsep(&p, " \n"));
            const size_t n = unhex(strsep(&p, " \n"), blob, sizeof blob);
            printf("cls %d\n", (int)gal_classify(rc, blob, n));
        } else if (!strcmp(cmd, "crop")) {
            const uint32_t cb = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            const uint32_t yb = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            const uint32_t zb = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            const int rot = atoi(strsep(&p, " \n"));
            const uint32_t w = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            const uint32_t h = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            const char *otok = p ? strsep(&p, " \n") : NULL;
            const int orient = otok && *otok ? atoi(otok) : 1;     /* optional: EXIF 1..8 */
            gal_crop_t c;
            memset(&c, 0, sizeof c);
            c.cx = frombits(cb);
            c.cy = frombits(yb);
            c.zoom = frombits(zb);
            c.rot = rot;
            gal_rect_t r;
            memset(&r, 0, sizeof r);
            const bool ok = gal_crop_rect(&c, orient, w, h, &r);
            printf("crop %d %d %d %d %d\n", ok, ok ? r.x : -1, ok ? r.y : -1,
                   ok ? r.w : -1, ok ? r.h : -1);
        } else if (!strcmp(cmd, "scale")) {
            const uint32_t rw = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            const uint32_t rh = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            printf("scale %d\n", gal_scale_for(rw, rh));
        } else if (!strcmp(cmd, "prev")) {
            const uint32_t fw = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            const uint32_t fh = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            gal_prev_t g;
            memset(&g, 0, sizeof g);
            const bool ok = gal_preview_geom(fw, fh, &g);
            printf("prev %d %d %d %d\n", ok, ok ? g.width : -1, ok ? g.height : -1,
                   ok ? g.strip_bytes : -1);
        } else if (!strcmp(cmd, "strip")) {
            const int sw = atoi(strsep(&p, " \n"));
            const int rows_n = atoi(strsep(&p, " \n"));
            const int dw = atoi(strsep(&p, " \n"));
            const int dh = atoi(strsep(&p, " \n"));
            char *out = strsep(&p, " \n");
            for (int y = 0; y < rows_n; y++)
                for (int x = 0; x < sw; x++) ramp(x, y, src + ((size_t)y * sw + x) * 3);
            memset(dst, 0xEE, sizeof dst);
            gal_prev_strip_fit(src, sw, rows_n, dst, dw, dh);
            wr_file(out, dst, (size_t)dw * dh * 3);
            printf("strip %d\n", dw * dh * 3);
        } else if (!strcmp(cmd, "hdrpack")) {
            gal_hdr_fields f;
            memset(&f, 0, sizeof f);
            f.scale = (uint8_t)atoi(strsep(&p, " \n"));
            f.size = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            f.sw = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            f.sh = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            f.crop.cx = frombits((uint32_t)strtoul(strsep(&p, " \n"), NULL, 10));
            f.crop.cy = frombits((uint32_t)strtoul(strsep(&p, " \n"), NULL, 10));
            f.crop.zoom = frombits((uint32_t)strtoul(strsep(&p, " \n"), NULL, 10));
            f.crop.rot = atoi(strsep(&p, " \n"));
            f.orient = (int8_t)atoi(strsep(&p, " \n"));
            f.flags = (uint8_t)atoi(strsep(&p, " \n"));   /* side and payload left at 0: the
                                                            pack writes the disc's own numbers */
            uint8_t h[48];
            gal_disc_hdr_pack(h, &f);
            printf("hdrpack ");
            outhex(h, 48);
            printf("\n");
        } else if (!strcmp(cmd, "hdrparse")) {
            uint8_t h[48];
            unhex(strsep(&p, " \n"), h, 48);
            gal_hdr_fields f;
            memset(&f, 0xEE, sizeof f);
            const bool ok = gal_disc_hdr_parse(h, &f);
            printf("hdrparse %d %u %u %u %u %u %u %u %d %d %u\n", ok,
                   ok ? (unsigned)f.scale : 99, ok ? (unsigned)f.side : 99,
                   ok ? f.payload : 0, ok ? f.size : 0, ok ? f.sw : 0, ok ? f.sh : 0,
                   ok ? (unsigned)fbits(f.crop.cx) : 0, ok ? f.crop.rot : -9,
                   ok ? (int)f.orient : -9, ok ? (unsigned)f.flags : 99);
        } else if (!strcmp(cmd, "stale")) {
            uint8_t h[48];
            unhex(strsep(&p, " \n"), h, 48);
            const uint32_t size = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            gal_crop_t c;
            memset(&c, 0, sizeof c);
            c.cx = frombits((uint32_t)strtoul(strsep(&p, " \n"), NULL, 10));
            c.cy = frombits((uint32_t)strtoul(strsep(&p, " \n"), NULL, 10));
            c.zoom = frombits((uint32_t)strtoul(strsep(&p, " \n"), NULL, 10));
            c.rot = atoi(strsep(&p, " \n"));
            c.auto_crop = atoi(strsep(&p, " \n")) != 0;
            printf("stale %d\n", gal_disc_stale(h, size, &c));
        } else if (!strcmp(cmd, "idxpack")) {
            const uint32_t gen = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            const uint32_t wcap = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            char *rs = strsep(&p, " \n");
            char *out = strsep(&p, " \n");
            char *as = strsep(&p, " \n");               /* gal7-2: the album table, optional */
            gal_index_t ix;
            memset(&ix, 0, sizeof ix);
            ix.rows = rows;
            ix.cap = 2100;
            ix.count = parse_rows(rs, rows, 2100);
            ix.generation = gen;
            ix.walk_cap = wcap;
            ix.albums = albs;
            ix.album_n = (uint32_t)(as ? parse_albs(as, albs) : 1);
            if ((int)ix.album_n < 0) { printf("idxpack albspec\n"); continue; }
            const size_t n = gal_index_pack(&ix, blob, sizeof blob);
            wr_file(out, blob, n);
            printf("idxpack %zu %zu\n", n, gal_index_size(&ix));
        } else if (!strcmp(cmd, "idxload")) {
            char *path = strsep(&p, " \n");
            const uint32_t cap = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            FILE *fp = fopen(path, "rb");
            if (!fp) { printf("idxload fopen\n"); continue; }
            const size_t n = fread(blob, 1, sizeof blob, fp);
            fclose(fp);
            gal_index_t ix;
            memset(&ix, 0, sizeof ix);
            memset(rows, 0x5A, sizeof rows);              /* the untouched check's fingerprint */
            memset(albs, 0x5A, sizeof albs);              /* ... and the table's */
            ix.rows = rows;
            ix.albums = albs;
            ix.cap = cap;
            ix.generation = 7;
            ix.count = 3;
            const bool ok = gal_index_unpack(blob, n, &ix, cap);
            unsigned char touched = 0;
            for (unsigned i = 0; i < sizeof rows; i++)
                if (((unsigned char *)rows)[i] != 0x5A) touched = 1;
            for (unsigned i = 0; i < sizeof albs; i++)
                if (((unsigned char *)albs)[i] != 0x5A) touched = 1;
            printf("idxload %d %u %u %u %u an=%u albs=", ok, ix.count, ix.generation,
                   ix.walk_cap, touched, ok ? ix.album_n : 0);
            if (ok) print_albs(ix.albums, ix.album_n); else printf("-");
            printf(" fmt=%d ", ok ? (int)ix.format : 0);
            if (ok) print_rows(rows, ix.count); else printf("-");
            printf("\n");
        } else if (!strcmp(cmd, "idxloadv1")) {          /* gal7 §2.2: the migration's reader */
            char *path = strsep(&p, " \n");
            const uint32_t cap = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            FILE *fp = fopen(path, "rb");
            if (!fp) { printf("idxloadv1 fopen\n"); continue; }
            const size_t n = fread(blob, 1, sizeof blob, fp);
            fclose(fp);
            gal_index_t ix;
            memset(&ix, 0, sizeof ix);
            memset(rows, 0x5A, sizeof rows);
            memset(albs, 0x5A, sizeof albs);
            ix.rows = rows;
            ix.albums = albs;
            ix.cap = cap;
            const bool ok = gal_index_unpack_v1(blob, n, &ix, cap);
            unsigned char touched = 0;
            for (unsigned i = 0; i < sizeof rows; i++)
                if (((unsigned char *)rows)[i] != 0x5A) touched = 1;
            printf("idxloadv1 %d %u %u %u %u ", ok, ix.count, ix.generation, ix.walk_cap, touched);
            if (ok) print_rows(rows, ix.count);
            printf(" an=%u fmt=%d\n", ok ? ix.album_n : 0, ok ? (int)ix.format : 0);
        } else if (!strcmp(cmd, "idxfmt")) {             /* the version probe, gal7 §2.2 */
            char *path = strsep(&p, " \n");
            FILE *fp = fopen(path, "rb");
            if (!fp) { printf("idxfmt fopen\n"); continue; }
            const size_t n = fread(blob, 1, sizeof blob, fp);
            fclose(fp);
            printf("idxfmt %d\n", gal_index_fmt_of(blob, n));
        } else if (!strcmp(cmd, "cropjson")) {
            char *path = strsep(&p, " \n");
            char *name = pct(strsep(&p, " \n"));
            const uint32_t want = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            const size_t n = rd_file(path, cbuf, sizeof cbuf);
            gal_crop_t c;
            memset(&c, 0x5A, sizeof c);
            c.size = want;                               /* the identity the caller carries in */
            unsigned char seed[sizeof c];
            memcpy(seed, &c, sizeof c);                  /* what a refusal must leave behind */
            const bool ok = gal_crop_json_find(cbuf, n, name, &c);
            unsigned char touched = 0;
            for (unsigned i = 0; i < sizeof c; i++)
                if (((unsigned char *)&c)[i] != seed[i]) touched = 1;
            if (!ok && touched) touched = 2;             /* wrote into a refused verdict */
            printf("cropjson %d %u %u %u %u %u %d %d %u\n", ok, touched, c.size,
                   (unsigned)fbits(c.cx), (unsigned)fbits(c.cy), (unsigned)fbits(c.zoom),
                   c.rot, c.auto_crop, (unsigned)fbits((float)0.5));
        } else if (!strcmp(cmd, "cropcount")) {
            char *path = strsep(&p, " \n");
            const size_t n = rd_file(path, cbuf, sizeof cbuf);
            printf("cropcount %d\n", gal_crops_count(cbuf, n));
        } else if (!strcmp(cmd, "cropparse")) {
            char *path = strsep(&p, " \n");
            const int cap = atoi(strsep(&p, " \n"));
            char *out = strsep(&p, " \n");
            const size_t n = rd_file(path, cbuf, sizeof cbuf);
            const int got = gal_crops_parse(cbuf, n, cents, cap);
            printf("cropparse %d %d\n", got, got > 0 && tab_wr(out, cents, got) ? 1 : 0);
        } else if (!strcmp(cmd, "cropemit")) {
            char *tab = strsep(&p, " \n");
            const long cap = strtol(strsep(&p, " \n"), NULL, 10);
            char *out = strsep(&p, " \n");
            const int n = tab_load(tab, cents, CROPS_ENT_MAX);
            if (n < 0) { printf("cropemit load %d\n", n); continue; }
            const size_t l = gal_crops_emit(cents, n, cbuf,
                                            cap > (long)sizeof cbuf ? sizeof cbuf : (size_t)cap);
            if (l > 0) wr_file(out, (const uint8_t *)cbuf, l);
            printf("cropemit %d %zu\n", n, l);
        } else if (!strcmp(cmd, "cropput")) {
            char *tab = strsep(&p, " \n");
            char *hex = strsep(&p, " \n");
            const int mode = atoi(strsep(&p, " \n"));      /* 0 remove, 1 put */
            const int cap = atoi(strsep(&p, " \n"));
            char *crop = strsep(&p, " \n");                /* size,cx,cy,zoom,rot,auto or - */
            char *out = strsep(&p, " \n");
            char nm[ORB_GAL_NAME_MAX];
            const size_t l = unhex(hex, (uint8_t *)nm, sizeof nm - 1);
            nm[l] = 0;
            gal_crop_t c;
            memset(&c, 0, sizeof c);
            if (mode != 0) {
                char *f[6] = { 0 };
                int nf = 0;
                char *q = crop;
                for (f[nf++] = q; nf < 6 && *q; q++)
                    if (*q == ',') { *q = 0; f[nf++] = q + 1; }
                if (nf < 6) { printf("cropput crop\n"); continue; }
                c.size = (uint32_t)strtoul(f[0], NULL, 10);
                c.cx = frombits((uint32_t)strtoul(f[1], NULL, 10));
                c.cy = frombits((uint32_t)strtoul(f[2], NULL, 10));
                c.zoom = frombits((uint32_t)strtoul(f[3], NULL, 10));
                c.rot = atoi(f[4]);
                c.auto_crop = atoi(f[5]) != 0;
            }
            const int n = tab_load(tab, cents, CROPS_ENT_MAX);
            if (n < 0) { printf("cropput load %d\n", n); continue; }
            const int got = gal_crops_put(cents, n, cap, nm, mode != 0 ? &c : NULL);
            printf("cropput %d %d\n", got, got > 0 && tab_wr(out, cents, got) ? 1 : 0);
        } else if (!strcmp(cmd, "cropok")) {
            gal_crop_t c;
            memset(&c, 0, sizeof c);
            c.size = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            c.cx = frombits((uint32_t)strtoul(strsep(&p, " \n"), NULL, 10));
            c.cy = frombits((uint32_t)strtoul(strsep(&p, " \n"), NULL, 10));
            c.zoom = frombits((uint32_t)strtoul(strsep(&p, " \n"), NULL, 10));
            c.rot = atoi(strsep(&p, " \n"));
            c.auto_crop = atoi(strsep(&p, " \n")) != 0;
            printf("cropok %d\n", gal_crop_ok(&c));
        } else if (!strcmp(cmd, "merge")) {
            char *rs = strsep(&p, " \n");
            char *ws = strsep(&p, " \n");
            const uint32_t cap = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            const uint32_t gen = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            char *ias = strsep(&p, " \n");              /* gal7-2: the index's table, optional */
            char *was = strsep(&p, " \n");              /* ... and the walk's, in slot order   */
            gal_index_t ix;
            memset(&ix, 0, sizeof ix);
            ix.rows = rows;
            ix.cap = cap;
            ix.count = parse_rows(rs, rows, 2100);
            ix.albums = albs;
            ix.album_n = (uint32_t)(ias ? parse_albs(ias, albs) : 1);
            if ((int)ix.album_n < 0) { printf("merge ialts\n"); continue; }
            ix.generation = gen;
            gal_walk_t wk;
            memset(&wk, 0, sizeof wk);
            wk.items = witems;
            wk.cap = 2100;
            wk.count = parse_walk(ws, witems, 2100);
            if (was && *was && strcmp(was, "-") != 0) {
                wk.albums = walbs;
                int an = parse_albs(was, walbs);
                if (an < 0) { printf("merge walts\n"); continue; }
                wk.album_n = (uint32_t)an;
            }
            static char pk[2100][13];
            gal_prune_t pr;
            memset(&pr, 0, sizeof pr);
            pr.keys = pk;
            pr.cap = cap;
            const bool moved = gal_merge(&ix, wk.count ? &wk : NULL, &pr);
            printf("merge %d %u %u %u %u ", moved, ix.count, ix.generation, pr.count, pr.requeue);
            print_rows(ix.rows, ix.count);
            printf(" ");
            if (!pr.count) printf("-");
            for (uint32_t i = 0; i < pr.count; i++) printf("%s%.12s", i ? ";" : "", pr.keys[i]);
            printf(" an=%u albs=", ix.album_n);
            print_albs(ix.albums, ix.album_n);
            printf("\n");
        } else if (!strcmp(cmd, "band")) {
            char *out = strsep(&p, " \n");
            const int zero = atoi(strsep(&p, " \n"));              /* 1: canary, not black */
            const int orient = atoi(strsep(&p, " \n"));
            const int rot = atoi(strsep(&p, " \n"));
            gal_rect_t r;
            r.x = atoi(strsep(&p, " \n"));
            r.y = atoi(strsep(&p, " \n"));
            r.w = atoi(strsep(&p, " \n"));
            r.h = atoi(strsep(&p, " \n"));
            const int scale = atoi(strsep(&p, " \n"));
            const int fw = atoi(strsep(&p, " \n"));            /* the frame at this scale */
            const int fh = atoi(strsep(&p, " \n"));
            const int tile = atoi(strsep(&p, " \n"));
            const int edge = atoi(strsep(&p, " \n"));          /* feed blocks off the left edge */
            memset(plane, zero ? 0x5A : 0, sizeof plane);
            memset(acc, 0, sizeof acc);
            gal_band b;
            memset(&b, 0, sizeof b);
            b.acc = (uint16_t(*)[4])acc;
            gal_band_init(&b, orient, rot, &r, scale, plane);
            for (int by = -edge; by < fh; by += tile) {
                const int y1 = by + tile - 1 < fh ? by + tile - 1 : fh - 1;
                for (int bx = -edge; bx < fw; bx += tile) {
                    const int x1 = bx + tile - 1 < fw ? bx + tile - 1 : fw - 1;
                    for (int y = by; y <= y1; y++)
                        for (int x = bx; x <= x1; x++)
                            ramp(x, y, src + ((size_t)(y - by) * (size_t)(x1 - bx + 1)
                                              + (size_t)(x - bx)) * 3);
                    gal_band_put(&b, src, bx, by, x1, y1);
                }
            }
            gal_band_flush(&b, 1 << 30);
            unsigned long canary = 0;                  /* pixels the band never reached */
            for (unsigned i = 0; i < ORB_GAL_SIDE * ORB_GAL_SIDE; i++)
                if (plane[i] == 0x5A5A) canary++;
            wr_file(out, (const uint8_t *)plane, sizeof plane);
            printf("band %d %lu\n", b.next_row, canary);
        } else if (!strcmp(cmd, "cut")) {
            char *out = strsep(&p, " \n");
            const uint32_t seed = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            uint32_t s = seed;
            for (unsigned i = 0; i < ORB_GAL_SIDE * ORB_GAL_SIDE; i++) plane[i] = (uint16_t)lcg(&s);
            const size_t n = gal_disc_cut(plane);
            wr_file(out, (const uint8_t *)plane, n);
            printf("cut %zu\n", n);
        } else if (!strcmp(cmd, "fits")) {                 /* gal2 §4.3: the one boundary */
            printf("fits %d\n", gal_disc_fits(strtoull(strsep(&p, " \n"), NULL, 10)));
        } else if (!strcmp(cmd, "peekbox")) {              /* gal6 §2: the box, capped by `out` */
            char *out = strsep(&p, " \n");
            const uint32_t seed = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            const uint32_t cap = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            uint32_t s = seed;
            for (unsigned i = 0; i < ORB_GAL_SIDE * ORB_GAL_SIDE; i++) plane[i] = (uint16_t)lcg(&s);
            static uint16_t pkbuf[GAL_PEEK_SQUARE];
            const bool okf = gal_peek_box_down(plane, pkbuf, cap);
            if (okf && strcmp(out, "-") && strcmp(out, ""))
                wr_file(out, (const uint8_t *)pkbuf, GAL_PEEK_SQUARE * 2u);
            printf("peekbox %d\n", okf);
        } else if (!strcmp(cmd, "peekcut")) {              /* the box, then the disc, in place */
            char *out = strsep(&p, " \n");
            const uint32_t seed = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            uint32_t s = seed;
            for (unsigned i = 0; i < ORB_GAL_SIDE * ORB_GAL_SIDE; i++) plane[i] = (uint16_t)lcg(&s);
            static uint16_t pkbuf[GAL_PEEK_SQUARE];
            const size_t n = gal_peek_box_down(plane, pkbuf, GAL_PEEK_SQUARE)
                             ? gal_peek_cut(pkbuf) : 0;
            if (n && strcmp(out, "-") && strcmp(out, "")) wr_file(out, (const uint8_t *)pkbuf, n);
            printf("peekcut %zu\n", n);
        } else if (!strcmp(cmd, "peekround")) {            /* a quick serve's end state, end to end */
            char *out = strsep(&p, " \n");
            const uint32_t seed = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            uint32_t s = seed;
            for (unsigned i = 0; i < ORB_GAL_SIDE * ORB_GAL_SIDE; i++) plane[i] = (uint16_t)lcg(&s);
            static uint16_t pkbuf[GAL_PEEK_SQUARE];
            const size_t n = gal_peek_box_down(plane, pkbuf, GAL_PEEK_SQUARE)
                             ? gal_peek_cut(pkbuf) : 0;
            memmove(plane, pkbuf, n);
            orb_disc_expand_inplace((uint8_t *)plane, GAL_PEEK_SIDE);   /* the serve's three moves, */
            gal_peek_double(plane, GAL_PEEK_SIDE);                      /* in the serve's own order */
            if (strcmp(out, "-") && strcmp(out, "")) wr_file(out, (const uint8_t *)plane, sizeof plane);
            printf("peekround %zu %zu\n", n, sizeof plane);
        } else if (!strcmp(cmd, "peekhdr")) {              /* the .peek's own 48 bytes */
            gal_hdr_fields f;
            memset(&f, 0, sizeof f);
            f.scale = (uint8_t)atoi(strsep(&p, " \n"));
            f.size = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            f.sw = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            f.sh = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            f.crop.cx = frombits((uint32_t)strtoul(strsep(&p, " \n"), NULL, 10));
            f.crop.cy = frombits((uint32_t)strtoul(strsep(&p, " \n"), NULL, 10));
            f.crop.zoom = frombits((uint32_t)strtoul(strsep(&p, " \n"), NULL, 10));
            f.crop.rot = atoi(strsep(&p, " \n"));
            f.orient = (int8_t)atoi(strsep(&p, " \n"));
            f.flags = (uint8_t)atoi(strsep(&p, " \n"));
            uint8_t h[48];
            gal_peek_hdr_pack(h, &f);
            printf("peekhdr ");
            outhex(h, 48);
            printf("\n");
        } else if (!strcmp(cmd, "peekparse")) {            /* and its parse, both ways of refusal */
            uint8_t h[48];
            unhex(strsep(&p, " \n"), h, 48);
            gal_hdr_fields f;
            memset(&f, 0xEE, sizeof f);
            const bool ok = gal_peek_hdr_parse(h, &f);
            gal_hdr_fields g;
            memset(&g, 0, sizeof g);
            const bool cross = gal_disc_hdr_parse(h, &g);   /* the same bytes for the plate: no */
            printf("peekparse %d %u %u %u %u %u %u %u %d %d %u %d\n", ok,
                   ok ? (unsigned)f.scale : 99, ok ? (unsigned)f.side : 99,
                   ok ? f.payload : 0, ok ? f.size : 0, ok ? f.sw : 0, ok ? f.sh : 0,
                   ok ? (unsigned)fbits(f.crop.cx) : 0, ok ? f.crop.rot : -9,
                   ok ? (int)f.orient : -9, ok ? (unsigned)f.flags : 99, cross);
        } else if (!strcmp(cmd, "peekfits")) {             /* the one boundary, the peek's size */
            printf("peekfits %d\n", gal_peek_fits(strtoull(strsep(&p, " \n"), NULL, 10)));
        } else if (!strcmp(cmd, "rnth")) {  /* gal2 §4, gal7-2: rowspec i [notot] [album] [altspec] */
            char *rs = strsep(&p, " \n"), *it = strsep(&p, " \n"), *mo = strsep(&p, " \n");
            char *ab = strsep(&p, " \n"), *as = strsep(&p, " \n");
            const uint32_t n = parse_rows(rs, rows, 2100);
            int32_t tot = -7;
            int32_t album = -1;                            /* gal7-2: -1 counts every album */
            if (ab && *ab && strcmp(ab, "-") != 0) album = (int32_t)strtol(ab, NULL, 10);
            gal_album_t *tab = albs;
            int an = as && *as && strcmp(as, "-") != 0 ? parse_albs(as, albs) : 1;
            if (an < 0) { printf("rnth albspec\n"); continue; }
            const int32_t at = gal_ready_nth(rows, n, atoi(it), album, tab, (uint32_t)an,
                                             mo && !strcmp(mo, "notot") ? NULL : &tot);
            printf("rnth %d %d\n", at, tot);
        } else if (!strcmp(cmd, "map")) {
            const int orient = atoi(strsep(&p, " \n"));
            const int rot = atoi(strsep(&p, " \n"));
            const int m = atoi(strsep(&p, " \n"));
            const int dx = atoi(strsep(&p, " \n"));
            const int dy = atoi(strsep(&p, " \n"));
            int x = -7, y = -7;
            const bool ok = gal_orient_map(orient, rot, m, dx, dy, &x, &y);
            printf("map %d %d %d\n", ok, ok ? x : -7, ok ? y : -7);
        } else if (!strcmp(cmd, "nulls")) {
            /* Every entry point refuses a NULL or an empty frame, and none of them crashes. */
            unsigned m = 0;
            gal_crop_t c;
            gal_rect_t r;
            gal_prev_t gp;
            gal_index_t ix;
            gal_hdr_fields f;
            static uint8_t h[48];
            static uint16_t pl[2];   /* a plane the band must never reach */
            memset(&c, 0, sizeof c);
            memset(&r, 0, sizeof r);
            memset(rows, 0xAA, sizeof rows);           /* what a refused pack must not touch */
            memset(h, 0xAA, sizeof h);                 /* and the same for a refused header */
            memset(&ix, 0, sizeof ix);
            ix.cap = 8;
            ix.rows = rows;
            ix.count = 1;
            ix.albums = albs;                              /* gal7-2: a root-only table, so the */
            ix.album_n = 1;                                /* refusal below is the row's name   */
            if (!gal_crop_rect(NULL, 1, 100, 100, &r)) m |= 1u;
            if (!gal_crop_rect(&c, 1, 0, 100, &r)) m |= 2u;
            if (!gal_crop_rect(&c, 1, 100, 100, NULL)) m |= 4u;
            if (!gal_preview_geom(0, 0, &gp)) m |= 8u;
            if (!gal_preview_geom(100, 100, NULL)) m |= 16u;
            if (gal_index_size(NULL) == 0) m |= 32u;
            if (gal_index_pack(&ix, blob, sizeof blob) == 0) m |= 64u;   /* rows have no name */
            if (!gal_index_unpack(NULL, 32, &ix, 8)) m |= 128u;
            if (!gal_index_unpack(blob, 8, &ix, 8)) m |= 256u;            /* a file of 8 bytes */
            if (!gal_crop_json_find(NULL, 10, "a.jpg", &c)) m |= 512u;
            if (!gal_crop_json_find("{}", 2, NULL, &c)) m |= 1024u;
            if (!gal_disc_hdr_parse(h, NULL)) m |= 2048u;
            if (gal_disc_stale(h, 1, &c)) m |= 4096u;                    /* zeros are stale */
            if (gal_disc_cut(NULL) == 0) m |= 8192u;
            if (!gal_orient_map(1, 0, 0, 0, 0, &r.x, &r.y)) m |= 16384u;
            if (gal_band_put(NULL, (const uint8_t *)pl, 0, 0, 0, 0) == 0) m |= 32768u;
            gal_prev_strip_fit((const uint8_t *)pl, 4, 1, (uint8_t *)rows, 0, 1);          /* dw 0: writes nothing */
            gal_band_flush(NULL, 1);
            gal_band_init(NULL, 1, 0, &r, 0, plane);
            gal_key(NULL, 0, (char *)blob);
            gal_disc_hdr_pack(h, NULL);
            (void)f;
            printf("nulls %u %u %u\n", m, (unsigned) (unsigned char) rows[0].name[0], (unsigned) h[0]);
        } else if (!strcmp(cmd, "quit")) {
        return 0;
        } else {
            printf("? %s\n", cmd);
        }
    }
    return 0;
}
"""


class Driver:
    """One child process, one request per line; big answers land in files under tmp."""

    def __init__(self, binary, tmp):
        self.tmp = tmp
        self.p = subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  bufsize=0, text=True)
        self.n = 0

    def ask(self, line):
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


D = 466                     # the panel's side, the same figure orb_disc.h and §4 use
ROWS = 24                   # §2.2 step 4's band
PAYLOAD = 343736            # §4: 171,868 RGB565 pixels
ORB_GAL_NAME_MAX = 56       # the name field, the album names' field alike (gal7-2)
ORB_GAL_ALBUM_MAX = 16      # table slots, root included (gal7-2)

# ---------------------------------------------------------------------------------------
# The references, in python. Where the C answers, this decides.
# ---------------------------------------------------------------------------------------
MASK = (1 << 64) - 1


def fnv(data, h=None):
    h = MASK & 14695981039346656037 if h is None else h
    for c in data:
        h = ((h ^ c) * 1099511628211) & MASK
    return h


def key_of(name, size):
    # design §4: the low 48 bits over name, a NUL, and the size in decimal
    return "%012x" % (fnv(name.encode() + b"\x00" + str(size).encode()) & 0xFFFFFFFFFFFF)


def t16(v):
    return (v & 0xFFFF).to_bytes(2, "little")


def t32(v):
    return (v & 0xFFFFFFFF).to_bytes(4, "little")


def b16(v):
    return (v & 0xFFFF).to_bytes(2, "big")


def b32(v):
    return (v & 0xFFFFFFFF).to_bytes(4, "big")


def exif_tiff(orient, le=True, ifd=8, cnt=1, before=0, tag=0x0112, tail=True, body=0):
    """One IFD0 in TIFF bytes: `before` rows, the orientation row, then filler rows."""
    u16 = (lambda v: t16(v)) if le else (lambda v: b16(v))
    u32 = (lambda v: t32(v)) if le else (lambda v: b32(v))

    def row(t, typ, count, val):
        # a SHORT's value lives in the field's first two bytes, in the block's own order
        v = u16(val) + b"\x00\x00" if typ == 3 else u32(val)
        return u16(t) + u16(typ) + u32(count) + v

    e = b"".join(row(0x0100 + 2 * i, 3, 1, 7) for i in range(before))
    if orient is not None:
        e += row(tag, 3, 1, orient)
    rest = cnt - before - (1 if orient is not None else 0)
    e += b"".join(row(0x8769, 4, 1, 128 + 12 * i) for i in range(max(0, rest)))
    body = bytearray(max(8, min(ifd + 2 + len(e), body) if body else ifd + 2 + len(e)))
    body[0:2] = b"II" if le else b"MM"
    body[2:4] = u16(0x2A)
    body[4:8] = u32(ifd)
    body[ifd:ifd + 2] = u16(cnt)
    body[ifd + 2:ifd + 2 + len(e)] = e[:max(0, len(body) - ifd - 2)]
    return bytes(body)


def jpeg(segs, tail=b"", soi=b"\xff\xd8"):
    out = soi
    for m, payload in segs:
        out += bytes([0xFF, m]) + b16(len(payload) + 2) + payload
    return out + tail


def app1(tiff, header=b"Exif\x00\x00"):
    return (0xE1, header + tiff)


def f32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


GAL_E = {1: (0, 0, 0), 2: (0, 1, 0), 3: (0, 1, 1), 4: (0, 0, 1),
         5: (1, 1, 1), 6: (1, 1, 0), 7: (1, 0, 0), 8: (1, 0, 1)}
GAL_R = [(0, 0, 0), (1, 1, 0), (0, 1, 1), (1, 0, 1)]


def sym_undo(t, x, y):
    """One symmetry undone on a point in fractions: the flips, then the transpose."""
    vx = f32(1.0 - x) if t[1] else x
    vy = f32(1.0 - y) if t[2] else y
    return (vy, vx) if t[0] else (vx, vy)


def crop_ref(cx, cy, zoom, rot, w, h, orient=1):
    """Design §5.3 + plan §2.5: the square slid inside the stored frame, its centre read on the
    photo as the editor shows it (EXIF, then rot) and undone back to stored pixels."""
    if w == 0 or h == 0:
        return None
    if not 1 <= orient <= 8:
        orient = 1
    z = zoom if zoom == zoom else 1.0                     # NaN reads as the auto zoom
    z = max(1.0, min(16.0, z))
    short = min(w, h)
    side = max(1, min(short, int(f32(f32(short / z) + 0.5))))     # the C's float steps
    if not (0.0 <= cx <= 1.0):
        cx = 0.5
    if not (0.0 <= cy <= 1.0):
        cy = 0.5
    cx, cy = f32(cx), f32(cy)
    cx, cy = sym_undo(GAL_R[rot % 4], cx, cy)
    cx, cy = sym_undo(GAL_E[orient], cx, cy)
    x = max(0, min(w - side, int(f32(f32(cx * w) + 0.5)) - side // 2))
    y = max(0, min(h - side, int(f32(f32(cy * h) + 0.5)) - side // 2))
    return (x, y, side, side)


def scale_ref(rw, rh):
    for s in (3, 2, 1, 0):
        if (rw >> s) >= D and (rh >> s) >= D:
            return s
    return -1


def prev_ref(fw, fh):
    """Design §5.5: fit the long side into 1024, floor the width to 16, and the height to 16 too
    (2026-11-19: a height off 16 came out of the block encoder with garbage chroma)."""
    if fw == 0 or fh == 0:
        return None
    long_side = max(fw, fh)
    if long_side <= 1024:
        w, h = fw, fh
    else:
        w = fw * 1024 // long_side
        h = -(-fh * 1024 // long_side)
    w &= ~15
    h &= ~15
    if w < 16 or h < 16:
        return None
    return (w, h, w * 16 * 3)


def ramp(x, y):
    """The pixel the driver feeds, by its absolute decoded coordinate."""
    return ((x * 5 + y) & 255, (x + y * 3) & 255, (x * y + x) & 255)


def strip_ref(sw, rows, dw, dh):
    dh = min(dh, rows)
    out = bytearray(dw * dh * 3)
    for y in range(dh):
        ys = y * rows // dh
        ye = min(max(ys + 1, (y + 1) * rows // dh), rows)
        for x in range(dw):
            xs = x * sw // dw
            xe = min(max(xs + 1, (x + 1) * sw // dw), sw)
            r = g = b = n = 0
            for sy in range(ys, ye):
                for sx in range(xs, xe):
                    pr, pg, pb = ramp(sx, sy)
                    r += pr
                    g += pg
                    b += pb
                    n += 1
            o = (y * dw + x) * 3
            out[o:o + 3] = bytes((r // n, g // n, b // n))
    return bytes(out)


EXIF_SYM = {1: (0, 0, 0), 2: (0, 1, 0), 3: (0, 1, 1), 4: (0, 0, 1),
            5: (1, 1, 1), 6: (1, 1, 0), 7: (1, 0, 0), 8: (1, 0, 1)}
ROT_SYM = {0: (0, 0, 0), 1: (1, 1, 0), 2: (0, 1, 1), 3: (1, 0, 1)}


def sym(t, m, px, py):
    swap, fx, fy = t
    vx, vy = (py, px) if swap else (px, py)
    return (m - 1 - vx) if fx else vx, (m - 1 - vy) if fy else vy


def map_ref(orient, rot, m, dx, dy):
    """Design §5.4(ii): the EXIF symmetry, and the editor's quarter-turn on top of it."""
    if not (1 <= orient <= 8) or m <= 0 or not (0 <= dx < m and 0 <= dy < m):
        return None
    ux, uy = sym(EXIF_SYM[orient], m, dx, dy)
    return sym(ROT_SYM[rot % 4], m, ux, uy)

def map_eng(d, orient, rot, m, dx, dy):
    """The engine's composition order — gal_orient_map applies the EXIF symmetry first and the
    editor's quarter-turn on top — asked of the fmt driver, the C ground truth."""
    r = d.ask("map %d %d %d %d %d" % (orient, rot, m, dx, dy)).split(" ")
    if r[1] != "1":
        return None
    return int(r[2]), int(r[3])


def band_map_ref(d, orient, rot, m):
    """The (o2, r2) whose shipped map_ref equals the engine's gal_orient_map(orient, rot):
    asked of the C map verb, the ground truth, never derived in python. Three probe points
    separate all thirty-two maps."""
    key = (orient, rot, m)
    if key in _BAND_MAP:
        return _BAND_MAP[key]
    probe = [(2 * m // 5 + 1, m // 3 + 2), (m - 2, 1), (1, m - 3)]
    pts = [map_eng(d, orient, rot, m, x, y) for x, y in probe]
    for o2 in range(1, 9):
        for r2 in range(4):
            if all(map_ref(o2, r2 * 90, m, x, y) == p
                   for p, (x, y) in zip(pts, probe)):
                _BAND_MAP[key] = (o2, r2 * 90)
                return _BAND_MAP[key]
    raise AssertionError("no map_ref equals the engine map %d+%d" % (orient, rot))


_BAND_MAP = {}


def band_ref(orient, rot, rect, scale, fw, fh, tile=16, edge=0, canary=False, mp=None):
    """The band, the flush and the map: plan §2.2 step 4, design §5.4, written out in python."""
    sx0, sy0, side = rect[0] >> scale, rect[1] >> scale, max(1, rect[2] >> scale)
    plane = [(0x5A5A if canary else 0) for _ in range(D * D)]
    acc = [[[0, 0, 0, 0] for _ in range(D)] for _ in range(ROWS)]
    nxt = [0]
    mapf = mp or (lambda dx, dy: map_ref(orient, rot, D, dx, dy))

    def flush(upto):
        while nxt[0] < D:
            dr = nxt[0]
            if -(-(dr + 1) * side // D) > upto:      # the same ceil the bench's flush used
                break
            a = acc[dr % ROWS]
            for x in range(D):
                c = a[x][3] or 1
                r, g, bl = a[x][0] // c, a[x][1] // c, a[x][2] // c
                m = mapf(x, dr)
                plane[m[1] * D + m[0]] = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (bl >> 3)
                a[x] = [0, 0, 0, 0]
            nxt[0] += 1

    by = -edge
    while by < fh:
        y1 = min(by + tile - 1, fh - 1)
        bx = -edge
        while bx < fw:
            x1 = min(bx + tile - 1, fw - 1)
            flush(by - sy0)
            for y in range(by, y1 + 1):
                sy = y - sy0
                if not (0 <= sy < side):
                    continue
                dy = sy * D // side
                if dy - nxt[0] >= ROWS:
                    continue
                a = acc[dy % ROWS]
                for x in range(bx, x1 + 1):
                    sx = x - sx0
                    if not (0 <= sx < side):
                        continue
                    q = a[sx * D // side]
                    if q[3] >= 1023:
                        continue
                    pr, pg, pb = ramp(x, y)
                    q[0] += pr
                    q[1] += pg
                    q[2] += pb
                    q[3] += 1
            bx += tile
        by += tile
    flush(1 << 30)
    return plane, sum(1 for v in plane if v == 0x5A5A), nxt[0]


def disc_span(y, side=D):
    """orb_disc.h's rule, in python: a pixel is kept when its centre is within side/2 + 1."""
    r = side // 2 + 1
    x = 0
    while x < side // 2:
        dx = 2 * x + 1 - side
        dy = 2 * y + 1 - side
        if dx * dx + dy * dy <= 4 * r * r:
            break
        x += 1
    return x, side - 1 - x


def lcg_run(seed, n):
    s = seed & 0xFFFFFFFF
    out = []
    for _ in range(n):
        s = (s * 1103515245 + 12345) & 0xFFFFFFFF
        out.append((s >> 8) & 0xFFFF)
    return out


def cut_ref(seed):
    """The seeded square packed to the disc from scratch: what gal_disc_cut must equal."""
    sq = lcg_run(seed, D * D)
    out = bytearray()
    for y in range(D):
        x0, x1 = disc_span(y)
        for x in range(x0, x1 + 1):
            out += struct.pack("<H", sq[y * D + x])
    return bytes(out)


def idx_bytes(rlist, gen=1, wcap=2048, recbytes=80, count=None, crc=None, fmt=None, flags=0,
              magic=b"GALI", pad=80, rev=None, albums=None, reserved28=None):
    """index.bin by hand, so the C pack is measured against a second pair of hands.
    gal7-2: fmt defaults to the shipped format. Rows may carry a seventh field,
    the album byte; `albums` is the name table from slot 1 up, in sort order."""
    if fmt is None:
        fmt = 2
    n = len(rlist) if count is None else count
    names = list(albums or [])
    table = b""
    if fmt >= 2:
        for a in names:
            ab = bytearray(ORB_GAL_NAME_MAX)
            nb = a.encode()
            ab[0:len(nb)] = nb
            table += bytes(ab)
    buf = bytearray(32 + len(rlist) * pad + len(table))
    buf[0:4] = magic
    buf[4:8] = t32(n)
    buf[8:12] = t32(gen)
    buf[12:16] = t32(recbytes)
    buf[20:24] = t32(wcap)
    buf[24] = fmt
    buf[25] = flags
    if fmt >= 2:
        buf[26:28] = struct.pack("<H", 1 + len(names))
        if reserved28 is not None:
            buf[28:30] = struct.pack("<H", reserved28)
    for i, r in enumerate(rlist):
        name, size, key, status, reason, fails = r[:6]
        album = r[6] if len(r) > 6 else 0
        o = 32 + i * pad
        nb = name.encode()
        buf[o:o + len(nb)] = nb
        buf[o + 56:o + 60] = t32(size)
        buf[o + 60:o + 72] = key.encode()
        buf[o + 73] = status
        buf[o + 74] = reason
        buf[o + 75] = fails
        if fmt >= 2:
            buf[o + 76] = album
    if fmt >= 2:
        buf[32 + len(rlist) * pad:] = table
    c = zlib.crc32(bytes(buf[32:])) & 0xFFFFFFFF if crc is None else crc
    buf[16:20] = t32(c)
    for pos, byte in (rev or []):
        buf[pos] = byte
    return bytes(buf)


def qn(name):
    """A name as the driver's protocol carries it: percent-encoded (spaces and commas are its
    separators, and ruling 20's names hold both)."""
    return urllib.parse.quote(name, safe="")


def rows_spec(rlist):
    """A row crosses as name,size,key,status,reason,fails[,album]: the seventh
    field rides only when the caller's row carries one (gal7-2)."""
    if not rlist:
        return "-"
    out = []
    for r in rlist:
        s = "%s,%d,%s,%d,%d,%d" % (qn(r[0]), r[1], r[2], r[3], r[4], r[5])
        if len(r) > 6:
            s += ",%d" % r[6]
        out.append(s)
    return ";".join(out)


def walk_spec(wlist):
    """A walk entry: name,size,key[,album]."""
    if not wlist:
        return "-"
    out = []
    for w in wlist:
        s = "%s,%d,%s" % (qn(w[0]), w[1], w[2])
        if len(w) > 3:
            s += ",%d" % w[3]
        out.append(s)
    return ";".join(out)


def albs_spec(names):
    """An album table crosses as ';' joined percent-encoded names, slot 1 first
    in sort order; the empty list is '-': the root album alone (gal7-2)."""
    return ";".join(qn(n) for n in names) if names else "-"


def parse_rows(tok):
    """Always a 7-tuple: the album rides as the seventh field whether or not the
    driver printed it (print_rows keeps a zero album back, gal7-2)."""
    out = []
    if tok == "-" or not tok:
        return out
    for r in tok.split(";"):
        f = r.split(",")
        out.append((urllib.parse.unquote(f[0]), int(f[1]), f[2], int(f[3]), int(f[4]),
                    int(f[5]), int(f[6]) if len(f) > 6 else 0))
    return out

def hexs(b):
    return b.hex()


def f1ulp(f):
    """The very next float above f: one bit of the header's echo is a different crop."""
    return struct.unpack("<f", struct.pack("<I", rbits(f) + 1))[0]


def rbits(f):
    """A float as the C reads it: the bits the driver is handed, not the value."""
    return struct.unpack("<I", struct.pack("<f", f))[0]


# ---------------------------------------------------------------------------------------
# The checks.
# ---------------------------------------------------------------------------------------
def ck_key(d):
    """Design §4's key: 12 lowercase hex of the low 48 bits, name+size, stable, case-sensitive."""
    for nm, size in (("IMG_2041.jpg", 4183552), ("a.jpg", 0), ("x", 1),
                     ("IMG_2041.jpg", 4183553), ("img_2041.jpg", 4183552),
                     ("a" * 55, 3876543210), ("IMG_2041.jpg", 4294967295),
                     ("3072x4080-PORTRAIT.jpg", 5801234),
                     ("P1.jpg", 4294967294)):
        got = d.ask("key %s %d" % (nm, size)).split(" ")
        want = key_of(nm, size)
        check(got[0] == "key" and got[1] == want,
              "key(%s,%d) -> %s, want %s" % (nm, size, got[1:2], want))
    one = d.ask("key IMG_2041.jpg 4183552").split(" ")[1]
    check(re.fullmatch(r"[0-9a-f]{12}", one), "the key is 12 lowercase hex: %s" % one)
    check(one != d.ask("key IMG_2041.jpg 4183553").split(" ")[1], "a resize moves the key")
    check(one != d.ask("key img_2041.jpg 4183552").split(" ")[1],
          "the same name in the other case is another key: the listing is case-sensitive")
    check(one == d.ask("key IMG_2041.jpg 4183552").split(" ")[1], "and it is the same next time")
    check(d.ask("fnv " + hexs(b"a")).split(" ")[1] == "%016x" % fnv(b"a"), "FNV-1a 64 of \"a\"")
    check(d.ask("fnv " + hexs(b"")).split(" ")[1] == "%016x" % (MASK & 14695981039346656037),
          "the empty fold is the basis")
    blob = bytes(range(256)) * 4
    check(d.ask("fnv " + hexs(blob)).split(" ")[1] == "%016x" % fnv(blob),
          "FNV over 1 KiB of every byte value")


def ck_exif(d):
    """The bench's parser, generalised: every refusal is a bounds answer, never a read."""
    def ask(head):
        return int(d.ask("exif " + hexs(head)).split(" ")[1])

    sof = b"\x08\x01\x00\x01\x00\x03\x01\x11\x00"
    sos = b"\x00\x0c\x01\x01\x00\x00\x3f\x00"
    check(ask(jpeg([app1(exif_tiff(6))])) == 6, "orientation 6 off a little-endian IFD0")
    check(ask(jpeg([app1(exif_tiff(8, le=False))])) == 8, "and off a big-endian one")
    check(ask(jpeg([app1(exif_tiff(3, before=4, cnt=6))])) == 3,
          "all of IFD0 is walked: the orientation after four other tags")
    check(ask(jpeg([(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\x00\x00"),
                    app1(exif_tiff(5))])) == 5, "an APP0 before the APP1 does not hide it")
    check(ask(jpeg([app1(exif_tiff(None, cnt=0))])) == 1, "no orientation tag says 1")
    check(ask(jpeg([(0xE1, b"Adobe\x00" + exif_tiff(6)), app1(exif_tiff(4))])) == 4,
          "an APP1 that is not Exif is walked past, not parsed")
    check(ask(jpeg([app1(exif_tiff(6)), (0xDA, sos)])) == 6, "orientation before the SOS answers")
    check(ask(jpeg([(0xDA, sos), app1(exif_tiff(6))])) == 1,
          "the walk stops at the SOS: an APP1 behind it stays unseen")
    check(ask(jpeg([app1(exif_tiff(0))])) == 1, "orientation 0 is out of range: 1")
    check(ask(jpeg([app1(exif_tiff(9))])) == 1, "orientation 9 is out of range: 1")
    check(ask(b"") == 1 and ask(b"\xff") == 1 and ask(b"GIF89a") == 1, "a head that is not a JPEG")
    check(ask(jpeg([app1(exif_tiff(6))], soi=b"MM\x00\x2a")) == 1, "no SOI at byte 0 refuses")
    check(ask(jpeg([app1(exif_tiff(6, ifd=1 << 20, body=24))])) == 1,
          "an IFD0 offset pointing past the block")
    check(ask(jpeg([app1(exif_tiff(6, cnt=4095, tail=False))])) == 6,
          "an inflated entry count with a whole first row still answers it")
    check(ask(jpeg([app1(exif_tiff(6, before=1, cnt=4095, tail=False, body=24))])) == 1,
          "an entry count whose rows run past the block stops at the boundary")
    good = jpeg([app1(exif_tiff(6, before=2, cnt=4))])
    offs = [c for c in range(0, len(good)) if not 1 <= ask(good[:c]) <= 8]
    check(not offs, "truncated at every boundary the answer stays an orientation, not %s" % offs[:4])
    torn = jpeg([app1(exif_tiff(6, before=1, cnt=3, tail=False))])
    check(1 <= ask(torn[:len(torn) - 6]) <= 8, "a tag row overlapping the tail is bounded")
    check(ask(jpeg([app1(bytes(24))])) == 1, "an Exif header with no TIFF in it")
    tiff = exif_tiff(6)
    check(ask(jpeg([app1(tiff[:2] + b"\x00\x00" + tiff[4:])])) == 1, "a magic that is not 0x2A")
    check(ask(jpeg([(0xE1, b"Exif\x00\x00NN\x2a\x00\x00\x00\x00\x08")])) == 1,
          "byte order that is neither II nor MM")
    check(ask(jpeg([(0xFE, b"\x00\x04com"), app1(exif_tiff(2))])) == 2,
          "a standalone comment marker does not stop the walk")
    check(ask(jpeg([app1(exif_tiff(7))], soi=b"\xff\xd8\xff\xd0")) == 7,
          "an RST restart marker, which carries no length, does not stop it either")


def ck_markers(d):
    """Design §5.2's flags, off one walk: what it saw, and nothing that it did not reach."""
    def ask(head):
        f = d.ask("mark " + hexs(head)).split(" ")
        return int(f[1]), int(f[2])

    sof = b"\x08\x01\x00\x01\x00\x03\x01\x11\x00"
    sos = b"\x00\x0c\x01\x01\x00\x00\x3f\x00"
    check(ask(jpeg([(0xC0, sof)])) == (0, 0x1), "a baseline SOF0 with no SOS: the flag alone")
    check(ask(jpeg([(0xC1, sof)]))[1] & 1, "SOF1 is extended baseline, still readable")
    check(ask(jpeg([(0xC2, sof)]))[1] & 2, "SOF2 sets the progressive flag")
    for m in (0xC9, 0xCA, 0xCB):
        check(ask(jpeg([(m, sof)]))[1] & 4, "SOF%d sets the unsupported flag" % m)
    check(ask(jpeg([(0xC4, b"\x00\x1f\x00\x01\x02")]))[1] == 0, "a DHT is not a frame")
    check(ask(jpeg([(0xDA, sos)])) == (1, 8), "SOS ends the walk and says so")
    check(ask(jpeg([(0xC2, sof), (0xDA, sos)])) == (1, 0xA), "progressive before it still counts")
    check(ask(jpeg([(0xDA, sos), (0xC2, sof)])) == (1, 0x8),
          "past the SOS nothing is read as a segment: the SOF2 there stays clear")
    check(ask(jpeg([(0xD9, b"")]))[0] == 1, "EOI is a whole head")
    check(ask(b"\xff\xd8\xff\xe0\x00\x10\xff\xe1\x00") == (0, 0),
          "a scan that runs off the buffer answers what it saw")
    check(ask(b"MZ\x90\x00") == (0, 0) and ask(b"") == (0, 0), "a head that is not a JPEG")
    check(ask(jpeg([(0xFE, b"\x00\x04com"), (0xC2, sof)]))[1] & 2, "COM then SOF2")


def ck_classify(d):
    """Design §5.2's table, entry by entry: the head first, tjpgd's code for the rest."""
    def ask(rc, head):
        return int(d.ask("cls %d %s" % (rc, hexs(head))).split(" ")[1])

    sof = b"\x08\x01\x00\x01\x00\x03\x01\x11\x00"
    sos = b"\x00\x0c\x01\x01\x00\x00\x3f\x00"
    base = jpeg([(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"), (0xC0, sof), (0xDA, sos)])
    check(ask(0, base) == 0, "baseline and JDR_OK is no failure")
    check(ask(0, jpeg([(0xC2, sof)])) == 2, "SOF2 is PROGRESSIVE whatever tjpgd said")
    check(ask(0, jpeg([(0xC9, sof)])) == 3, "SOF9, arithmetic: UNSUPPORTED_JPEG")
    check(ask(0, jpeg([(0xCA, sof)])) == 3, "SOF10, hierarchical: likewise")
    check(ask(0, jpeg([(0xCB, sof)])) == 3, "SOF11: likewise")
    check(ask(7, base) == 3, "JDR_FMT2: right format, not supported")
    check(ask(8, base) == 3, "JDR_FMT3: not a supported standard")
    check(ask(2, base) == 6, "JDR_INP reads as a file that ended wrong")
    check(ask(6, base) == 6, "JDR_FMT1 likewise")
    for rc, why in ((1, "JDR_INTR"), (3, "JDR_MEM1"), (4, "JDR_MEM2"), (5, "JDR_PAR")):
        check(ask(rc, base) == 5, "%s is a read failure, which is retryable" % why)
    check(ask(99, base) == 5, "an unknown code is a read failure, never a verdict")
    check(ask(0, b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR") == 1, "a PNG is NOT_JPEG")
    check(ask(0, b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00") == 1, "HEIC is NOT_JPEG")
    check(ask(0, b"\x00\x00\x00\x18ftyphevc\x00\x00\x00\x00") == 1, "and its brands")
    check(ask(0, b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00") == 1, "and M4A")
    check(ask(0, b"GIF89a\x01\x00\x01\x00") == 1, "a GIF is NOT_JPEG")
    check(ask(0, b"BM\x36\x00") == 1, "a BMP is NOT_JPEG")
    check(ask(0, b"") == 1, "an empty head is NOT_JPEG before it is anything else")
    check(ask(2, jpeg([(0xD9, b"")])) == 6, "an empty JPEG body is TRUNC, not NOT_JPEG")


def ck_crop(d):
    """Design §5.3: short side over zoom, centred, slid inside, answered in source pixels."""
    def ask(cx, cy, zoom, rot, w, h, orient=None):
        tail = "" if orient is None else " %d" % orient
        f = d.ask("crop %d %d %d %d %d %d%s"
                  % (rbits(cx), rbits(cy), rbits(zoom), rot, w, h, tail)).split(" ")
        return None if f[1] == "0" else (int(f[2]), int(f[3]), int(f[4]), int(f[5]))

    cases = [
        (0.5, 0.5, 1.0, 0, 4000, 3000),         # plan §2.2's auto crop
        (0.5, 0.5, 1.0, 0, 3000, 4000),
        (0.5, 0.5, 1.0, 0, 4032, 3024),
        (0.5, 0.5, 1.0, 0, 640, 480),
        (0.62, 0.41, 2.3, 0, 4000, 3000),       # plan §2.5's verbatim saved row
        (0.0, 0.0, 1.0, 0, 4000, 3000),
        (1.0, 1.0, 1.0, 0, 4000, 3000),
        (0.0, 1.0, 4.0, 0, 1234, 5678),
        (0.25, 0.75, 2.0, 1, 4000, 3000),       # a quarter-turn swaps the axes
        (0.25, 0.75, 2.0, 3, 4000, 3000),
        (0.5, 0.5, 3.0, 0, 4000, 3000),         # §2.5's 3x crop
        (0.5, 0.5, 16.0, 0, 4000, 3000),
        (1.7, -0.3, 1.0, 0, 4000, 3000),        # fractions out of range
        (float("nan"), 0.5, float("nan"), 0, 4000, 3000),
        (0.5, 0.5, 0.2, 0, 4000, 3000),         # a hand-edited zoom under 1
        (0.5, 0.5, 1.0, 0, 466, 466),
        (0.5, 0.5, 1.0, 2, 4000, 3000),         # half a turn: the same square
    ]
    for cx, cy, zoom, rot, w, h in cases:
        got, want = ask(cx, cy, zoom, rot, w, h), crop_ref(cx, cy, zoom, rot, w, h)
        check(got == want, "crop(%.3f,%.3f,%.2f,rot %d) of %dx%d -> %s, want %s"
                           % (cx, cy, zoom, rot, w, h, got, want))
    # Plan §2.5: the fractions sit on the photo as the editor shows it. Every orientation and
    # every turn, off-centre, against the model; then three worked by hand.
    for orient in range(0, 10):
        for rot in range(4):
            for cx, cy, zoom, w, h in ((0.2, 0.1, 2.0, 4000, 3000), (0.9, 0.7, 3.0, 3000, 4000),
                                       (0.0, 1.0, 1.5, 1234, 5678), (0.5, 0.5, 1.0, 640, 480)):
                got, want = ask(cx, cy, zoom, rot, w, h, orient), \
                    crop_ref(cx, cy, zoom, rot, w, h, orient)
                check(got == want, "crop(%.2f,%.2f,%.1f,rot %d, EXIF %d) of %dx%d -> %s, want %s"
                      % (cx, cy, zoom, rot, orient, w, h, got, want))
    # EXIF 6 stores the photo turned: the shown top edge is the stored left edge, and the shown
    # horizontal centre is the stored vertical centre.
    check(ask(0.5, 0.0, 2.0, 0, 4000, 3000, 6) == (0, 750, 1500, 1500),
          "EXIF 6: a crop at the shown top sits at the stored left: %s"
          % (ask(0.5, 0.0, 2.0, 0, 4000, 3000, 6),))
    check(ask(0.5, 0.0, 2.0, 1, 4000, 3000) == (0, 750, 1500, 1500),
          "the editor's quarter-turn reads the same way as EXIF 6")
    check(ask(0.0, 0.0, 2.0, 2, 4000, 3000) == (2500, 1500, 1500, 1500),
          "half a turn: the shown top-left corner is the stored bottom-right")
    check(ask(0.0, 0.0, 2.0, 0, 4000, 3000, 3) == (2500, 1500, 1500, 1500),
          "and EXIF 3 is the same half turn")
    a = ask(0.5, 0.5, 1.0, 0, 4000, 3000)
    check(a == (500, 0, 3000, 3000), "plan §2.2's auto crop of a 4000x3000: %s" % (a,))
    check(d.ask("scale %d %d" % a[2:]) == "scale 2", "and that is the 1/4 decode step 3 names")
    z3 = ask(0.5, 0.5, 3.0, 0, 4000, 3000)
    check(z3 == (1500, 1000, 1000, 1000), "plan §2.5's 3x crop of the same photo: %s" % (z3,))
    check(d.ask("scale %d %d" % z3[2:]) == "scale 1", "which decodes at 1/2, not 1/4")
    small = ask(0.5, 0.5, 16.0, 0, 4000, 3000)
    check(d.ask("scale %d %d" % small[2:]) == "scale -1",
          "a crop under 466 at every scale answers the -1 that means TOO_SMALL")
    check(ask(0.5, 0.5, 1.0, 0, 0, 3000) is None and ask(0.5, 0.5, 1.0, 0, 3000, 0) is None,
          "a frame with no side refuses")
    check(ask(0.0, 0.0, 1.0, 0, 4000, 3000) == (0, 0, 3000, 3000),
          "the centre in a corner slides the square there and keeps its size")
    check(ask(1.0, 1.0, 1.0, 0, 4000, 3000) == (1000, 0, 3000, 3000),
          "and to the other corner: the square never shrinks, so the zoom never lies")


def ck_scale(d):
    """Design §5.3's shift: the most decimation that still spans the disc on both axes."""
    for rw, rh, want in ((466, 466, 0), (931, 931, 0), (932, 932, 1), (465, 9999, -1),
                         (3000, 3000, 2), (4000, 3000, 2), (7000, 7000, 3), (1000, 1000, 1),
                         (3727, 3727, 2), (3728, 3728, 3), (1024, 1024, 1), (2048, 466, 0), (467, 467, 0)):
        got = d.ask("scale %d %d" % (rw, rh))
        check(got == "scale %d" % want, "scale_for(%d,%d) -> %s, want %d" % (rw, rh, got, want))
    check(d.ask("scale 0 0") == "scale -1", "an empty rect misses")
    rnd = random.Random(7)
    rects = [(rnd.randrange(0, 9000), rnd.randrange(0, 9000)) for _ in range(120)]
    rects += [(s0, s0) for s0 in range(460, 476)] + [(s0, 3 * s0) for s0 in range(460, 476)]
    bad = [(rw, rh, d.ask("scale %d %d" % (rw, rh)), scale_ref(rw, rh))
           for rw, rh in rects if int(d.ask("scale %d %d" % (rw, rh)).split()[1]) != scale_ref(rw, rh)]
    check(not bad, "and a sweep of %d rects agrees with the shift: %s" % (len(rects), bad[:3]))


def ck_prev(d):
    """Design §5.5 and §4 item 6: capped at 1024 on the long side, floored to 16 in the width."""
    def ask(fw, fh):
        f = d.ask("prev %d %d" % (fw, fh)).split(" ")
        return None if f[1] == "0" else (int(f[2]), int(f[3]), int(f[4]))

    pins = [(1008, 672), (931, 1397), (4032, 3024), (3024, 4032), (1863, 2795), (768, 1020),
            (1020, 768), (4096, 1024), (31, 31), (15, 4000), (16, 16), (2048, 1536),
            (1024, 1024), (1025, 1025), (931, 600), (1, 1),
            (3000, 2000), (2500, 1001), (4095, 2731),      # a height that is not a whole number
            (3000, 1920)]       # 655.36 rows: rounded up it lands on 656 (16's), down it floors to 640
    for fw, fh in pins:
        got, want = ask(fw, fh), prev_ref(fw, fh)
        check(got == want, "preview of %dx%d -> %s, want %s" % (fw, fh, got, want))
    check(ask(1008, 672) == (1008, 672, 1008 * 48),
          "a 4032-wide original at 1/4 is already a multiple of 16 inside the cap")
    check(ask(931, 1397) == (672, 1024, 672 * 48),
          "the frame that made the 409 KB preview fits to 672x1024")
    check(ask(3000, 2000) == (1024, 672, 1024 * 48),
          "the height floors to 16 like the width: 682.67 rows is 672 (an off-16 height came out of "
          "the block encoder with garbage chroma, every landscape preview on Gold 2026-11-19)")
    check(all(g is None or g[1] % 16 == 0 for g in (ask(fw, fh) for fw, fh in pins)),
          "every preview height is a multiple of 16")
    check(ask(15, 4000) is None,
          "a sliver whose width floors away to nothing refuses (c): it cannot hold a 466 crop")
    check(ask(31, 31) == (16, 16, 16 * 48), "31 floors to the encoder's 16, both ways")
    check(ask(0, 0) is None, "a frame with no size refuses")
    for fw, fh in pins:
        g = ask(fw, fh)
        check(g is None or (g[0] % 16 == 0 and max(g[0], g[1]) <= 1024 and g[2] == g[0] * 48),
              "(c)'s own rules hold for %dx%d: %s" % (fw, fh, g))


def ck_strip(d, tmp):
    """Design §5.5's strip feed: the box average down, and the bench's copy when it already fits."""
    def ask(sw, rows, dw, dh):
        path = os.path.join(tmp, "strip.bin")
        if os.path.exists(path):
            os.unlink(path)
        d.ask("strip %d %d %d %d %s" % (sw, rows, dw, dh, path))
        with open(path, "rb") as f:
            return f.read()

    for sw, rows, dw, dh in ((1008, 16, 1008, 16), (1020, 16, 1008, 16), (931, 16, 672, 12),
                             (1024, 16, 16, 1), (100, 16, 100, 8), (64, 16, 63, 15),
                             (672, 16, 672, 16)):
        got, want = ask(sw, rows, dw, dh), strip_ref(sw, rows, dw, dh)
        check(got == want, "strip of %dx%d into %dx%d %s"
                          % (sw, rows, dw, dh, "" if got == want else "disagrees"))
    check(ask(1008, 16, 1008, 16) == strip_ref(1008, 16, 1008, 16),
          "an equal width and height is the bench's plain copy")


def hdr_ref(scale, size, sw, sh, cx, cy, zoom, rot, orient, flags, side=D, payload=PAYLOAD,
            ver=1, crc=None, res39=0, res44=0, magic=b"GAL1"):
    """(b)'s 48 header bytes, design §4's table, packed by hand."""
    h = bytearray(48)
    h[0:4] = magic
    h[4] = ver
    h[5] = scale
    h[6:8] = t16(side)
    h[8:12] = t32(payload)
    h[12:16] = t32(size)
    h[16:20] = t32(sw)
    h[20:24] = t32(sh)
    h[24:28] = struct.pack("<f", cx)
    h[28:32] = struct.pack("<f", cy)
    h[32:36] = struct.pack("<f", zoom)
    h[36] = rot & 3
    h[37] = orient
    h[38] = flags & 1
    h[39] = res39
    h[40:44] = t32(zlib.crc32(bytes(h[:40])) & 0xFFFFFFFF if crc is None else crc)
    h[44:48] = t32(res44)
    return bytes(h)


def ck_hdr(d):
    """Design §4's (b) header: pack, parse, and the staleness verdict the dial's read costs."""
    def pack(scale, size, sw, sh, cx, cy, zoom, rot, orient, flags):
        return bytes.fromhex(d.ask("hdrpack %d %d %d %d %d %d %d %d %d %d"
                                   % (scale, size, sw, sh, rbits(cx), rbits(cy), rbits(zoom),
                                      rot, orient, flags)).split(" ")[1])

    def parse(h):
        return d.ask("hdrparse " + hexs(h)).split(" ")

    auto = pack(2, 4183552, 4000, 3000, 0.5, 0.5, 1.0, 0, 1, 1)
    check(auto == hdr_ref(2, 4183552, 4000, 3000, 0.5, 0.5, 1.0, 0, 1, 1),
          "the auto render's header is design §4's table, byte for byte")
    saved = pack(1, 4183552, 4000, 3000, 0.62, 0.41, 2.3, 1, 6, 0)
    check(saved == hdr_ref(1, 4183552, 4000, 3000, 0.62, 0.41, 2.3, 1, 6, 0),
          "and a saved crop's with its own numbers")
    check(len(auto) == 48 and auto[:4] == b"GAL1" and auto[4] == 1, "magic, and version 1")
    check(auto[6:8] == t16(D) and auto[8:12] == t32(PAYLOAD), "side 466, payload 343736")
    check(auto[40:44] == t32(zlib.crc32(auto[:40]) & 0xFFFFFFFF),
          "the crc is zlib's, over the header alone")
    f = parse(auto)
    check(f[1] == "1" and int(f[2]) == 2 and int(f[3]) == D and int(f[4]) == PAYLOAD
          and int(f[5]) == 4183552 and int(f[6]) == 4000 and int(f[7]) == 3000
          and int(f[8]) == rbits(0.5) and int(f[9]) == 0 and int(f[10]) == 1 and int(f[11]) == 1,
          "the parse gives back what the pack put in: %s" % f[:12])
    g = parse(saved)
    check(int(g[8]) == rbits(0.62) and int(g[9]) == 1 and int(g[10]) == 6 and int(g[11]) == 0,
          "the crop echo keeps its float bits, its rot, its orientation and its flags")
    check(parse(b"\x00" * 48)[1] == "0", "a zeroed header is nothing")
    for pos in (0, 3, 5, 6, 12, 37, 39):
        bit = bytearray(auto)
        bit[pos] ^= 0x20
        check(parse(bytes(bit))[1] == "0", "one bit flipped at %d refuses" % pos)
    check(parse(hdr_ref(2, 1, 1, 1, 0.5, 0.5, 1.0, 0, 1, 1, ver=2))[1] == "0",
          "a format the reader is not refuses, it does not guess")
    check(parse(hdr_ref(2, 1, 1, 1, 0.5, 0.5, 1.0, 0, 1, 1, side=464))[1] == "0",
          "a side that is not the panel's")
    check(parse(hdr_ref(2, 1, 1, 1, 0.5, 0.5, 1.0, 0, 1, 1, payload=PAYLOAD - 2))[1] == "0",
          "a payload count that is not the disc's: the torn file a rename cannot prevent")
    check(parse(hdr_ref(2, 1, 1, 1, 0.5, 0.5, 1.0, 0, 0, 1))[1] == "0", "orientation 0")
    check(parse(hdr_ref(2, 1, 1, 1, 0.5, 0.5, 1.0, 0, 9, 1))[1] == "0", "orientation 9")
    check(parse(hdr_ref(2, 1, 1, 1, 0.5, 0.5, 1.0, 0, 1, 1, res44=7))[1] == "0",
          "and the reserved bytes staying 0 is part of the contract")

    def stale(h, size, cx, cy, zoom, rot, is_auto):
        return int(d.ask("stale %s %d %d %d %d %d %d"
                         % (hexs(h), size, rbits(cx), rbits(cy), rbits(zoom), rot,
                            1 if is_auto else 0)).split(" ")[1])

    check(stale(auto, 4183552, 0.5, 0.5, 1.0, 0, True) == 0,
          "a render that round-trips identically costs no re-render (ruling 11)")
    check(stale(auto, 4183553, 0.5, 0.5, 1.0, 0, True) == 1, "the size moved: stale")
    check(stale(saved, 4183552, 0.62, 0.41, f1ulp(2.3), 1, False) == 1,
          "one bit of the zoom's float is a different crop: stale")
    check(stale(auto, 4183552, 0.125, 0.875, 3.0, 2, True) == 0,
          "an auto render is never stale because of the numbers the caller passed with it: "
          "the flag decides, and the auto crop is always the centre square")
    check(stale(saved, 4183552, 0.62, 0.41, 2.3, 1, False) == 0, "the saved row as written is fresh")
    check(stale(saved, 4183552, 0.62, 0.41, 2.3, 3, False) == 1, "a rot the editor turned: stale")
    check(stale(auto, 4183552, 0.5, 0.5, 1.0, 0, False) == 1,
          "a saved crop over an auto render is stale")
    check(stale(saved, 4183552, 0.5, 0.5, 1.0, 0, True) == 1,
          "and the other way round: the echo's own flag decides")
    check(stale(bytes(48), 1, 0.5, 0.5, 1.0, 0, True) == 1, "a header that will not parse is stale")
    check(stale(auto, 4183552, 0.5, 0.5, 1.0, 4, True) == 0, "rot mod 4 of the auto's own zero")


def ck_index(d, tmp):
    """Design §4's index.bin: one codec, and every bound on the load path."""
    r1 = ("IMG_2041.jpg", 4183552, key_of("IMG_2041.jpg", 4183552), 1, 0, 0)
    r2 = ("beach.jpg", 3000000, key_of("beach.jpg", 3000000), 0, 5, 2)
    r3 = ("night.heic", 20000, key_of("night.heic", 20000), 2, 1, 0)
    rows = [r1, r2, r3]
    path = os.path.join(tmp, "index.bin")

    def pack(rlist, gen=1, wcap=2048, albs=None):
        if os.path.exists(path):
            os.unlink(path)
        spec = "" if albs is None else " " + albs_spec(albs)
        out = d.ask("idxpack %d %d %s %s%s"
                    % (gen, wcap, rows_spec(rlist), path, spec)).split(" ")
        blob = b""
        if int(out[1]) and os.path.exists(path):
            with open(path, "rb") as f:
                blob = f.read()
        return int(out[1]), int(out[2]), blob

    def load(blob, cap=2048, name="l.bin"):
        p = os.path.join(tmp, name)
        with open(p, "wb") as f:
            f.write(blob)
        return d.ask("idxload %s %d" % (p, cap)).split(" ")

    def got_rows(f):
        # rows ride after the fmt= field: idxload prints ok count gen cap touched
        # an=N albs=... fmt=F rows...
        return parse_rows(" ".join(f[9:]))

    def got_albs(f):
        return [] if f[7] == "albs=none" else f[7].split("=", 1)[1].split(";")

    n, size, blob = pack(rows)
    check(n == 32 + 3 * 80 and size == n, "three rows pack to 272 bytes: %d" % n)
    check(blob == idx_bytes(rows), "and the file is design §4's layout, byte for byte")
    f = load(blob)
    check(f[1] == "1" and int(f[2]) == 3 and int(f[3]) == 1, "the round trip loads")
    check(got_rows(f) == [tuple(r) + (0,) for r in rows], "row for row")
    check(f[6] == "an=1" and f[7] == "albs=none" and f[8] == "fmt=2",
          "and a table-less file is still a format-2 one: %s %s %s" % (f[6], f[7], f[8]))
    rs = [("IMG_1234 (1), copy.jpg", 5, key_of("IMG_1234 (1), copy.jpg", 5), 1, 0, 0)]
    n, _, b5 = pack(rs)
    check(n == 32 + 80 and b5 == idx_bytes(rs) and
          got_rows(load(b5)) == [tuple(r) + (0,) for r in rs],
          "ruling 20: a name with spaces, brackets and a comma packs and loads byte for byte")
    check(pack([("a.jpg.", 5, key_of("a.jpg.", 5), 1, 0, 0)])[0] == 0,
          "and the packer refuses a name the photo rule refuses")
    check(load(blob + b"\x00")[1] == "0", "a file with one byte of tail is not ours")
    check(load(blob[:-1])[1] == "0", "a truncated file refuses")
    check(load(bytes(32 + 80 * 3), cap=2048)[1] == "0", "an all-0xFF file refuses")
    check(load(b"\xff" * (32 + 80 * 3))[1] == "0", "as does an all-0xEE one")
    check(load(blob[:4] + b"X" + blob[5:])[1] == "0", "a crc bite refuses")
    b2 = bytearray(blob)
    b2[33:36] = b"a/b"
    check(load(bytes(b2))[1] == "0", "a name that fails the photo rule refuses the whole load")
    b2[33:36] = b"a b"
    b2[16:20] = t32(zlib.crc32(bytes(b2[32:])) & 0xFFFFFFFF)
    got = load(bytes(b2))
    n0 = bytes(b2[32:32 + 56]).split(b"\0")[0].decode()
    check(got[1] == "1" and " " in n0 and got_rows(got)[0][0] == n0,
          "ruling 20: a stored name with a space loads (crc re-sealed): %r %s" % (n0, got[:2]))
    b2[33:36] = b"a*b"
    b2[16:20] = t32(zlib.crc32(bytes(b2[32:])) & 0xFFFFFFFF)
    check(load(bytes(b2))[1] == "0", "and one with a '*' refuses, crc or no crc")
    b3 = bytearray(blob)
    b3[60:62] = b"AB"
    check(load(bytes(b3))[1] == "0", "a key that is not 12 lowercase hex refuses")
    b4 = bytearray(blob)
    b4[73] = 5
    check(load(bytes(b4))[1] == "0", "a status the enum does not have refuses")
    b5 = bytearray(blob)
    b5[74] = 8
    check(load(bytes(b5))[1] == "0", "and a reason past WRITE")
    b6 = bytearray(blob)
    b6[28] = 1
    check(load(bytes(b6))[1] == "0", "a format-2 file with reserved bytes at 28 that are not 0")
    b6 = bytearray(blob)
    b6[32 + 77] = 1
    b6[16:20] = t32(zlib.crc32(bytes(b6[32:])) & 0xFFFFFFFF)
    check(load(bytes(b6))[1] == "0", "and a reserved tail byte that is not 0")
    b7 = bytearray(blob)
    b7[24] = 3
    check(load(bytes(b7))[1] == "0", "a format the reader is not")
    b7b = bytearray(blob)
    b7b[24] = 1
    check(load(bytes(b7b))[1] == "0", "and a v1 file: that is the migration's door, not ours")
    b8 = bytearray(blob)
    b8[4:8] = t32(4)
    check(load(bytes(b8))[1] == "0", "a count past the records is a refusal, not a read")
    f = load(blob, cap=2)
    check(f[1] == "0", "a count past the caller's cap refuses: %s" % f[1])
    check(f[2] == "3" and int(f[3]) == 7 and int(f[5]) == 0,
          "and a refusal leaves the caller's struct alone: %s %s touched=%s" % (f[2], f[3], f[5]))
    check(pack([("a/b/c.jpg", 1, "0" * 12, 0, 0, 0)])[0] == 0,
          "the pack refuses a name two folders deep")
    check(pack([("../b.jpg", 1, "0" * 12, 0, 0, 0)])[0] == 0
          and pack([("/b.jpg", 1, "0" * 12, 0, 0, 0)])[0] == 0
          and pack([("a/", 1, "0" * 12, 0, 0, 0)])[0] == 0,
          "and one whose folder half is a dot-dot, empty, or whose file half is")
    _n, _sz, _bl = pack([("a/b.jpg", 1, "0" * 12, 0, 0, 0)])
    check(_n > 0, "gal8-3: a folder photo's display path (one level) is a row name")
    _f = load(_bl, name="dp.bin")
    check(_f[1] == "1" and got_rows(_f)[0][0] == "a/b.jpg",
          "…and index.bin gives it back: the loader takes a display path too")
    check(pack([(".hidden", 1, "0" * 12, 0, 0, 0)])[0] == 0, "and one with a leading dot")
    check(pack([("a.jpg", 1, "0" * 11, 0, 0, 0)])[0] == 0, "and a key that is not a key")
    empty = pack([])
    check(empty[0] == 32 and empty[2] == idx_bytes([]), "an empty index is the header alone")
    check(load(empty[2])[1] == "1" and load(empty[2])[2] == "0", "and it loads as zero rows")
    big = [("P%d.jpg" % i, i * 7919, key_of("P%d.jpg" % i, i * 7919), 1, 0, 0)
           for i in range(2048)]
    check(pack(big)[2] == idx_bytes(big), "2048 rows, the cap's own edge, pack as designed")
    f = load(idx_bytes(big), cap=2048, name="big.bin")
    check(f[1] == "1" and int(f[2]) == 2048, "and load back whole")
    f = load(idx_bytes(big), cap=2047, name="big2.bin")
    check(f[1] == "0", "the cap is the caller's: 2047 rows of room refuses 2048")
    lies = bytearray(idx_bytes(big[:4]))
    lies[12:16] = t32(79)
    f = load(bytes(lies), cap=2048, name="lie.bin")
    check(f[1] == "0", "a 2048-record file whose header says 79 record bytes refuses")

    # ---- gal7-2 §2.2: the version probe, the migration's reader, the name table ----
    def probe(bl, name="p.bin"):
        p = os.path.join(tmp, name)
        with open(p, "wb") as fp:
            fp.write(bl)
        return d.ask("idxfmt %s" % p).split(" ")[1]

    def loadv1(bl, cap=2048, name="v1.bin"):
        p = os.path.join(tmp, name)
        with open(p, "wb") as fp:
            fp.write(bl)
        return d.ask("idxloadv1 %s %d" % (p, cap))

    def reseal(bl):
        c = bytearray(bl)
        c[16:20] = t32(zlib.crc32(bytes(c[32:])) & 0xFFFFFFFF)
        return bytes(c)

    v1 = idx_bytes(rows, fmt=1)
    check(len(v1) == 32 + 3 * 80, "a v1 file is the header and the records alone")
    check(probe(v1) == "1", "the probe calls a v1 cache a one")
    check(probe(blob) == "2", "and ours a two")
    check(probe(bytes(16)) == "0", "one too short to read probes as none of ours")
    check(probe(b"XXXX" + blob[4:]) == "0", "and so does one under another magic")
    check(load(v1)[1] == "0", "the format-2 reader refuses a format-1 file: that is the "
                              "migration's door, not a re-walk")
    out = loadv1(v1)
    fv = out.split(" ")
    check(fv[1] == "1" and int(fv[2]) == 3 and int(fv[3]) == 1,
          "the migration's reader takes the v1 file whole: %s" % out[:40])
    check(out.endswith(" an=1 fmt=1"), "and hands back the root album alone: %s" % out[-12:])
    check(parse_rows(fv[6].rsplit(" an=", 1)[0]) == [tuple(r) + (0,) for r in rows],
          "every row lands in the root album")
    check(loadv1(blob).split(" ")[1] == "0", "and the v1 reader refuses a format-2 file")
    check(loadv1(reseal(v1[:len(v1) - 1])).split(" ")[1] == "0", "as it refuses a short one")

    # the name table, and the album byte inside the record
    AR = ("Beach.jpg", 100, key_of("Beach.jpg", 100), 1, 0, 0, 1)
    HR = ("House.jpg", 200, key_of("House.jpg", 200), 0, 0, 0, 2)
    LR = ("loose.jpg", 300, key_of("loose.jpg", 300), 1, 0, 0, 0)
    two = [AR, HR, LR]
    n, size, tb = pack(two, albs=["Beach", "House"])
    check(n == 32 + 3 * 80 + 2 * 56 and size == n,
          "two albums ride behind three rows: %d" % n)
    check(tb == idx_bytes(two, albums=["Beach", "House"]),
          "byte for byte: album byte at 76, names NUL-padded to 56 behind the records")
    f = load(tb)
    check(f[1] == "1" and f[6] == "an=3" and got_albs(f) == ["Beach", "House"],
          "the round trip names the table: %s %s" % (f[6], f[7]))
    check(got_rows(f) == [AR, HR, LR], "row for row, album for album")
    c = bytearray(tb)
    c[-4] ^= 0xFF
    check(load(bytes(c))[1] == "0", "the crc covers the name table: a flip there is a refusal")
    mod = bytearray(tb)
    mod[32 + 240] = ord("f")                               # Beach -> feach: legal, sorted, clean
    check(load(reseal(bytes(mod)))[1] == "0",
          "a swapped-in name with the crc re-sealed over the records alone is still not our file")
    check(load(reseal(bytes(c)))[1] == "0",
          "re-sealed, the flipped byte is padding that is not NUL: still a refusal")
    c = bytearray(tb)
    c[32 + 240 + 56:32 + 240 + 112] = b"Aaron" + bytes(51)     # slot 2, before slot 1
    check(load(reseal(bytes(c)))[1] == "0", "a name table that breaks the sort refuses")
    c = bytearray(tb)
    c[32 + 240 + 56:32 + 240 + 112] = b"Beach" + bytes(51)      # slot 2 := slot 1's twin
    check(load(reseal(bytes(c)))[1] == "0", "as does a duplicate")
    c = bytearray(tb)
    c[32 + 240 + 56:32 + 240 + 112] = b"Bad Name*" + bytes(47)
    check(load(reseal(bytes(c)))[1] == "0", "as does a name the photo rule refuses")
    c = bytearray(tb)
    c[32 + 240:32 + 240 + 56] = bytes(56)                     # slot 1 stored empty
    check(load(reseal(bytes(c)))[1] == "0", "and a stored slot with no name in it")
    c = bytearray(tb)
    c[26:28] = struct.pack("<H", 0)
    check(load(bytes(c))[1] == "0", "an album count of zero refuses: the root album always exists")
    c = bytearray(tb)
    c[26:28] = struct.pack("<H", 17)
    check(load(bytes(c))[1] == "0", "and one past the sixteenth refuses: the table is bounded")
    c = bytearray(tb)
    c[32 + 2 * 80 + 76] = 3
    check(load(reseal(bytes(c)))[1] == "0",
          "a row whose album byte names a slot the table lacks refuses the load")
    check(pack([("a.jpg", 1, key_of("a.jpg", 1), 1, 0, 0, 2)])[0] == 0,
          "the packer refuses a row past its own table")
    check(pack(two, albs=["Beach", "Beach"])[0] == 0, "and a table holding a duplicate")
    check(pack(two, albs=["House", "Beach"])[0] == 0, "and a table that is not in name order")
    check(pack(two, albs=["Bad*Name"])[0] == 0, "and a name the photo rule refuses")
    check("albspec" in d.ask("idxpack 1 2048 %s %s %s" % (rows_spec(rows), path, "a" * 60)),
          "the driver itself refuses a name too long to be a slot")
    erows = [("E%02d.jpg" % i, i + 1, key_of("E%02d.jpg" % i, i + 1), 1, 0, 0,
              i % 16 if i % 16 else 15) for i in range(64)]
    enames = ["a%02d" % i for i in range(1, 16)]           # 15 names: slots 1..15, root is 0
    n, _, eb = pack(erows, albs=enames)
    check(n == 32 + 64 * 80 + 15 * 56, "the sixteenth album slot packs: %d" % n)
    check(eb == idx_bytes(erows, albums=enames),
          "and the whole sixteen-slot file is the layout, byte for byte")
    f = load(eb, name="edge.bin")
    check(f[1] == "1" and f[6] == "an=16" and len(got_albs(f)) == 15, "and loads back whole")
    check(got_rows(f) == [tuple(r) for r in erows], "row for row, album for album, at the edge")



def row_bits(f):
    return struct.unpack("<I", struct.pack("<f", f))[0]


def row_line(name, size=1, cx=0.5, cy=0.5, zoom=1.0, rot=0, auto=0):
    """One line of the driver's table file: hex name, size, the three floats as bit patterns."""
    return "%s,%d,%d,%d,%d,%d,%d" % (name.encode().hex(), size, row_bits(cx), row_bits(cy),
                                     row_bits(zoom), rot, auto)


def parse_tab(text):
    out = []
    for ln in text.split("\n"):
        if not ln:
            continue
        f = ln.split(",")
        out.append((bytes.fromhex(f[0]), int(f[1]), int(f[2]), int(f[3]), int(f[4]),
                    int(f[5]), int(f[6])))
    return out


def g9(f):
    """C's %.9g of a float widened to double, which is what the emitter prints."""
    return "%.9g" % struct.unpack("<f", struct.pack("<f", f))[0]


def canon(rows):
    """Design §3's canonical document for a list of (name, size, cx, cy, zoom, rot) rows."""
    body = ',\n'.join('{"name":"%s","size":%d,"cx":%s,"cy":%s,"zoom":%s,"rot":%d}'
                      % (n, sz, g9(cx), g9(cy), g9(z), r) for n, sz, cx, cy, z, r in rows)
    return '{"v":2,"crops":[\n' + (body + "\n" if rows else "") + "]}\n"


def ck_crops(d, tmp):
    """Format 2 (design §3): the reader, the clamps, the canonical text, and a row's change.
    Every fixture is judged twice — once by the table, once by the finder — because the routes
    and the worker read the same file through the two doors and must never disagree."""
    path = os.path.join(tmp, "crops.json")
    tab = os.path.join(tmp, "tab.txt")
    out = os.path.join(tmp, "out.txt")

    def w(which, b):
        with open(which, "wb") as f:
            f.write(b if isinstance(b, bytes) else b.encode())

    def wipe():
        for which in (tab, out):
            if os.path.exists(which):
                os.remove(which)

    def find(doc, name, size=0):
        w(path, doc)
        tok = d.ask("cropjson %s %s %d" % (path, qn(name), size)).split(" ")
        ok, touched = tok[1], int(tok[2])
        if ok == "0":
            return None, touched
        return (int(tok[3]), struct.unpack("<f", t32(int(tok[4])))[0],
                struct.unpack("<f", t32(int(tok[5])))[0],
                struct.unpack("<f", t32(int(tok[6])))[0], int(tok[7]), tok[8] == "1"), touched

    def count(doc):
        w(path, doc)
        return int(d.ask("cropcount %s" % path).split(" ")[1])

    def parse(doc, cap=2048):
        wipe()
        w(path, doc)
        tok = d.ask("cropparse %s %d %s" % (path, cap, tab)).split(" ")
        rc = int(tok[1])
        rows = parse_tab(open(tab).read()) if rc > 0 and os.path.exists(tab) else []
        return rc, rows

    def emit(lines, cap=1 << 18):
        wipe()
        w(tab, ("\n".join(lines) + "\n") if lines else "\n")
        tok = d.ask("cropemit %s %d %s" % (tab, cap, out)).split(" ")
        body = open(out, "rb").read() if os.path.exists(out) else b""
        if not tok[1].lstrip("-").isdigit():
            return -999, -999, b""                   # the driver refused the request
        return int(tok[1]), int(tok[2]), body 

    def put(lines, name, crop=None, cap=2048):
        """One change to the table the file holds: answers (result, the table after it)."""
        wipe()
        w(tab, ("\n".join(lines) + "\n") if lines else "\n")
        mode = 0 if crop is None else 1
        cs = "-" if crop is None else "%d,%d,%d,%d,%d,%d" % crop
        tok = d.ask("cropput %s %s %d %d %s %s"
                    % (tab, name.encode().hex() or "-", mode, cap, cs, out)).split(" ")
        got = int(tok[1])
        return got, parse_tab(open(out).read()) if got > 0 and os.path.exists(out) else []

    def ok(size, cx, cy, zoom, rot, auto=0):
        return d.ask("cropok %d %d %d %d %d %d"
                     % (size, row_bits(cx), row_bits(cy), row_bits(zoom), rot, auto)
                     ).split(" ")[1] == "1"

    # ---- design §3's example, the case format 1 could not find --------------------------
    ex = [("IMG 1.jpg", 4183552, 0.62, 0.41, 2.3, 0),
          ("PXL_20261117_142233123.PORTRAIT.jpg", 5800000, 0.5, 0.5, 1.0, 3)]
    exdoc = canon(ex)
    check(count(exdoc) == 2, "design §3's example document counts two rows")
    rc, rows = parse(exdoc)
    check(rc == 2 and len(rows) == 2, "and parses two rows: rc=%d" % rc)
    check(rows and rows[0][0] == b"IMG 1.jpg" and len(rows[1][0]) == 35,
          "sorted, so the 35-byte PORTRAIT name is a row like any other")
    check(rows and rows[1][1] == 5800000 and rows[1][5] == 3, "the second row is its own")
    got, touched = find(exdoc, "PXL_20261117_142233123.PORTRAIT.jpg", 5800000)
    check(got is not None and got[0] == 5800000 and got[4] == 3 and touched == 1,
          "the name over 31 bytes is FOUND, which is what G1 could not do: %s t=%d" % (got, touched))
    check(canon(ex) == ('{"v":2,"crops":[\n'
                        '{"name":"IMG 1.jpg","size":4183552,"cx":0.620000005,"cy":0.409999996,'
                        '"zoom":2.29999995,"rot":0},\n'
                        '{"name":"PXL_20261117_142233123.PORTRAIT.jpg","size":5800000,"cx":0.5,'
                        '"cy":0.5,"zoom":1,"rot":3}\n]}\n'),
          "the reference's canon() writes design §3's document byte for byte")

    # ---- the writer's half, byte for byte ----------------------------------------------
    _, _, body = emit([row_line(n, sz, cx, cy, z, r) for n, sz, cx, cy, z, r in ex])
    check(body == exdoc.encode(), "emit(parse(doc)) is the canonical document, byte for byte")
    rng = random.Random(20261118)
    legal = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ._()-,;%~!#$@'+"
    big = []
    for i in range(300):
        n = ""
        while not pname_ref(n.encode()):
            n = "".join(rng.choice(legal) for _ in range(rng.randint(1, 55)))
        sz = rng.getrandbits(32)
        cx = struct.unpack("<f", struct.pack("<f", rng.random()))[0]
        cy = struct.unpack("<f", struct.pack("<f", rng.random()))[0]
        z = struct.unpack("<f", struct.pack("<f", 1.0 + 15.0 * rng.random()))[0]
        big.append((n, sz, cx, cy, z, rng.randrange(4)))
    big.sort(key=lambda r: r[0].encode())
    doc = canon(big)
    rc, rows = parse(doc)
    check(rc == 300, "a table of 300 random rows parses whole: rc=%d" % rc)
    _, _, body = emit([row_line(*r) for r in big])
    check(body == doc.encode(), "emit of the 300 rows is byte-identical to the canonical form")
    rc2, rows2 = parse(body)
    check(rc2 == 300 and rows2 == rows,
          "parse(emit(t)) == t, every float bit-identical: rc=%d same=%s" % (rc2, rows2 == rows))

    # ---- the row's own bound, at its worst --------------------------------------------
    worst_n = "w" * 42 + "987654321.jpg"            # 55 bytes, the field's own width
    worst = (worst_n, 4294967295, 1.4012984643e-45, 1.1754943508222875e-38,
             12.3456781, 3)
    line = '{"name":"%s","size":%d,"cx":%s,"cy":%s,"zoom":%s,"rot":%d}' % (
        worst[0], worst[1], g9(worst[2]), g9(worst[3]), g9(worst[4]), worst[5])
    check(len(worst[0]) == 55 and worst[1] == 4294967295 and len(g9(worst[4])) == 10,
          "the worst row really is the worst: a 55-byte name, the biggest size, a 10-digit zoom")
    check(len(line.encode()) + 2 <= 168,
          "the worst row and its `,\\n' are %d bytes, inside ORB_GAL_CROP_ROW_MAX"
          % (len(line.encode()) + 2))
    rc, rows = parse(canon([worst]))
    check(rc == 1 and rows[0][1] == 4294967295 and len(rows[0][0]) == 55,
          "and the reader keeps it as one row: rc=%d" % rc)
    _, l, body = emit([row_line(*worst)], 1 << 18)
    check(l == len(body) and body == canon([worst]).encode(),
          "and the emitter wrote it byte for byte: %d bytes" % l)
    whole = [(("%04d" % i) + "a" * 47 + ".jpg", 4294967295, worst[2], worst[3], worst[4],
              worst[5]) for i in range(2048)]
    _, l, body = emit([row_line(*r) for r in whole], 1 << 19)
    check(l == len(body) and l <= 64 + 2048 * 168,
          "a full table of 2048 worst rows is %d bytes, inside ORB_GAL_CROPS_MAX" % l)
    check(body == canon(whole).encode(), "and it is the canonical document, to the byte")
    over = whole + [(("2049" + "a" * 47 + ".jpg"), ) + worst[1:]]
    check(count(canon(over)) == 2048,
          "a document of %d rows still counts as one full table: the count is bounded by the "
          "cap the allocation must fit" % len(over))
    # The escaping's own bound, at the line's edge. A name that needs escaping cannot come from
    # the reader — gal_photo_name_ok refuses both characters — but a hand-built table can hold
    # one, the writer escapes it anyway, and the row still has to fit ORB_GAL_CROP_ROW_MAX.
    _, l, body = emit([row_line("\\" * 35, *worst[1:])], 1 << 18)
    check(l == 186 and l == len(body),
          "a name that doubles under the escaping is the longest row the line still holds: a "
          "165-byte row in %d bytes of document" % l)
    check(('{"name":"' + '\\\\' * 35 + '","size"').encode() in body,
          "and the row carries it escaped, backslash by backslash")
    _, l, body = emit([row_line("\\" * 36, *worst[1:])], 1 << 18)
    check(l == 0 and body == b"", "one backslash further is a row over its own line: emit answers "
                                 "%d and writes nothing" % l)
    _, l, _ = emit([row_line("\\" * 55, *worst[1:])], 1 << 18)
    check(l == 0, "and a whole name of them, a 205-byte row, is refused the same way: %d" % l)

    # ---- what the reader refuses whole, what it skips, and what it clamps --------------
    # One fixture, three doors: the count, the table and the finder must all three say the same
    # thing about the same bytes (Contract 4), so every fixture below is judged by all three.
    def fix(doc, want, why, n_want=None):
        """want: the rows a parse keeps, in sorted order, or None for a refused document.
        n_want: what the count answers when it is not the rows kept — see the count's note."""
        rc, rows = parse(doc)
        n = count(doc)
        if want is None:
            check(rc == -1 and n == -1 and rows == [],
                  "%s: refused whole (rc=%d count=%d)" % (why, rc, n))
            got, touched = find(doc, "a.jpg", 1)
            check(got is None and touched == 0,
                  "%s: and the finder says auto, writing nothing" % why)
            return
        check(rc == len(want) and n == (len(want) if n_want is None else n_want),
              "%s: %d rows kept (rc=%d count=%d)" % (why, len(want), rc, n))
        check(rc == len(want) and all(
                  rows[i][0] == w[0].encode() and rows[i][1] == w[1] and
                  rows[i][2] == row_bits(w[2]) and rows[i][3] == row_bits(w[3]) and
                  rows[i][4] == row_bits(w[4]) and rows[i][5] == w[5] and rows[i][6] == 0
                  for i, w in enumerate(want)),
              "%s: those rows exactly, clamped and sorted: %s" % (why, rows[:3]))
        for w in want:
            got, touched = find(doc, w[0], w[1])
            check(got is not None and got[0] == w[1] and row_bits(got[1]) == row_bits(w[2]) and
                  row_bits(got[2]) == row_bits(w[3]) and row_bits(got[3]) == row_bits(w[4]) and
                  got[4] == w[5] and not got[5] and touched == 1,
                  "%s: the finder agrees, row for row (%s)" % (why, w[0]))
        for probe in ("a.jpg", "b.jpg", "z.jpg", "IMG 1.jpg"):
            if probe in [w[0] for w in want]:
                continue
            got, touched = find(doc, probe, 0)
            check(got is None and touched == 0, "%s: and no crop for %s" % (why, probe))

    def row_of(nm, sz, cx, cy, z=1, r=0, extra=""):
        return ('{"name":"%s","size":%s,"cx":%s,"cy":%s,"zoom":%s,"rot":%s%s}'
                % (nm, sz, cx, cy, z, r, extra))

    def doc_of(*rows_):
        return '{"v":2,"crops":[%s]}' % (",".join(rows_) if rows_ else "")

    fix('{"v":2,"crops":[]}', [], "the empty document, with no whitespace at all")
    fix('{"crops":[],"v":2}', [], "the two members in the other order")
    fix('  \n\t{"v":2,"crops":[]}  ', [], "whitespace around the root")
    fix('{"v":2.0,"crops":[]}', [], "a version written 2.0 is 2")
    fix('{"v":2,"crops":[],"theme":{"v":1}}', [], "a member it does not know, holding a container")
    fix('{"v":2,"crops":[],"a_member_whose_key_runs_past_the_thirty_one_bytes_orb_json_keeps":1}',
        [], "an unknown member under a key the tokenizer cuts")
    fix('{"v":2,"crops":[],"a_member_whose_key_runs_past_the_thirty_one_bytes_orb_json_keeps":'
        '{"v":9,"crops":[]}}',
        [], "a cut key over a container of its own, skipped whole: its v is not our v")
    fix('{"v":2,"crops":[{"name":"a.jpg","size":1,"cx":0.5,"cy":0.5,"a_row_member_whose_key_run'
        's_past_the_thirty_one_bytes_orb_json_keeps":9}]}',
        [("a.jpg", 1, 0.5, 0.5, 1.0, 0)], "and a cut key inside a row is a member the row ignores")
    fix('{"v":2,"crops":[]} trailing', [], "bytes after the closed root, which are none of ours")
    fix('{"IMG.jpg": {"size": 1, "cx": 0.5, "cy": 0.5}}', None, "format 1, which is not format 2")
    fix('{"v":1,"crops":[]}', None, "a document that says it is format 1")
    fix('{"v":"2","crops":[]}', None, "a version that is not a number")
    fix('{"v":3,"crops":[]}', None, "a version from the future")
    fix('{"v":2}', None, "no crops member at all")
    fix('{"v":2,"crops":{}}', None, "crops that is an object")
    fix('{"v":2,"crops":"a.jpg"}', None, "crops that is a string")
    fix('{"v":2,"crops":[{', None, "a document cut where the first row begins")
    fix('[{"name":"a.jpg","size":1,"cx":0.5,"cy":0.5}]', None, "an array for a root")
    fix('7', None, "a number for a document")
    fix(b"\x00\x01\x02\xff\xfe".decode("latin-1"), None, "raw bytes")
    fix("", None, "an empty file")
    fix(doc_of(row_of("a.jpg", 1, 0.5, 0.5, 1, 0)), [("a.jpg", 1, 0.5, 0.5, 1.0, 0)],
        "one plain row")
    fix(doc_of(row_of("z.jpg", 1, 0.5, 0.5), row_of("a.jpg", 2, 0.5, 0.5),
               row_of("m.jpg", 3, 0.5, 0.5)),
        [("a.jpg", 2, 0.5, 0.5, 1.0, 0), ("m.jpg", 3, 0.5, 0.5, 1.0, 0),
         ("z.jpg", 1, 0.5, 0.5, 1.0, 0)], "an unsorted file sorts, and rows keep their own size")
    fix(doc_of(row_of("a.jpg", 1, 0.25, 0.5, 1, 0), row_of("a.jpg", 2, 0.75, 0.5, 1, 0),
               row_of("b.jpg", 3, 0.5, 0.5, 1, 0)),
        [("a.jpg", 1, 0.25, 0.5, 1.0, 0), ("b.jpg", 3, 0.5, 0.5, 1.0, 0)],
        "the first row for a name wins, and the second is gone", n_want=3)
    fix(doc_of(row_of("a.jpg", -5, 0.5, 0.5, 1, 0)), [("a.jpg", 0, 0.5, 0.5, 1.0, 0)],
        "a size below zero reads 0")
    fix(doc_of(row_of("a.jpg", 18446744073709551615, 0.5, 0.5, 1, 0)),
        [("a.jpg", 0, 0.5, 0.5, 1.0, 0)], "a size over 2^32-1 reads 0, not wrapped")
    fix(doc_of(row_of("a.jpg", 7, -1, 4, 0, 5)), [("a.jpg", 7, 0.0, 1.0, 1.0, 1)],
        "the G1 clamps: cx -1 to 0, cy 4 to 1, zoom 0 to 1, rot 5 to 1")
    fix(doc_of(row_of("a.jpg", 7, 0.5, 0.5, 99, -1)), [("a.jpg", 7, 0.5, 0.5, 16.0, 3)],
        "zoom clamps at 16, and rot of a negative comes back mod 4")
    fix(doc_of(row_of("a.jpg", 7, "1e999", 0.5, "1e999", "1e999")),
        [("a.jpg", 7, 1.0, 0.5, 16.0, 0)], "a number strtod reads as inf is clamped, not kept")
    fix(doc_of(row_of("a.jpg", 7, 0.5, 0.5, "1e-999", 0)), [("a.jpg", 7, 0.5, 0.5, 1.0, 0)],
        "a number that underflows to 0 is below the zoom's floor: 1")
    fix(doc_of(row_of("a.jpg", 7, 0.5, 0.5)), [("a.jpg", 7, 0.5, 0.5, 1.0, 0)],
        "no zoom and no rot is the centre square at 1")
    fix(doc_of(row_of("a.jpg", 7, 0.5, 0.5, 1, 0, extra=',"x":1')),
        [("a.jpg", 7, 0.5, 0.5, 1.0, 0)], "a member of a row it does not know")
    fix(doc_of(row_of("a.jpg", 7, 0.5, 0.5, 1, 0, extra=',"x":{"y":[1,2]}')),
        [("a.jpg", 7, 0.5, 0.5, 1.0, 0)], "a nested container inside a row, skipped whole")
    fix(doc_of(row_of("a.jpg", 7, 0.5, 0.5, 1, 0, extra=',"auto_crop":true')),
        [("a.jpg", 7, 0.5, 0.5, 1.0, 0)], "an auto_crop flag is not a member of a row: §3")
    fix(doc_of('{"name":7,"size":1,"cx":0.5,"cy":0.5}'), [], "a name that is not a string")
    fix(doc_of('{"name":{"a":1},"size":1,"cx":0.5,"cy":0.5}'), [], "a name that is a container")
    fix(doc_of('{"size":1,"cx":0.5,"cy":0.5}'), [], "a row with no name")
    fix(doc_of('{"name":"a.jpg","cx":0.5,"cy":0.5}'), [], "a row with no size")
    fix(doc_of('{"name":"a.jpg","size":1,"cy":0.5}'), [], "a row with no cx")
    fix(doc_of('{"name":"a.jpg","size":"1","cx":0.5,"cy":0.5}'), [], "a size that is a string")
    fix(doc_of('{"name":"a.jpg","size":1,"cx":"0.5","cy":0.5}'), [], "a cx that is a string")
    fix(doc_of('{"name":"a.jpg ","size":1,"cx":0.5,"cy":0.5}'), [],
        "a name with the trailing space FatFs would snip")
    fix(doc_of('{"name":"a/b/c.jpg","size":1,"cx":0.5,"cy":0.5}'), [], "a name two folders deep")
    fix(doc_of('{"name":"T/b.jpg","size":1,"cx":0.5,"cy":0.5}'), [("T/b.jpg", 1, 0.5, 0.5, 1.0, 0)],
        "gal8-3: a folder photo's crops row, by display path")
    fix(doc_of('{"name":"../b.jpg","size":1,"cx":0.5,"cy":0.5}'), [], "a dot-dot folder")
    fix(doc_of('{"name":".hidden.jpg","size":1,"cx":0.5,"cy":0.5}'), [], "a hidden name")
    fix(doc_of('{"name":"%s","size":1,"cx":0.5,"cy":0.5}' % ("a" * 52 + ".jpg")), [],
        "a name of 56 bytes, one past the field")
    fix(doc_of('{"name":"%s","size":1,"cx":0.5,"cy":0.5}' % ("a" * 120 + ".jpg")), [],
        "a name so long the tokenizer cuts it: str_trunc")
    fix(doc_of('"a.jpg"', "7", "null", "[]", "{}", row_of("a.jpg", 1, 0.5, 0.5, 1, 0)),
        [("a.jpg", 1, 0.5, 0.5, 1.0, 0)], "junk elements, and one row among them")
    fix(doc_of(row_of("IMG_1234 (1).jpg", 7, 0.25, 0.5, 1, 0)),
        [("IMG_1234 (1).jpg", 7, 0.25, 0.5, 1.0, 0)], "ruling 20: spaces and brackets in a name")
    fix(doc_of(row_of("a.jpg", 1, 0.5, 0.5, 1, 0), row_of("a.jpg", 1, 0.5, 0.5, 1, 0)),
        [("a.jpg", 1, 0.5, 0.5, 1.0, 0)], "the same row twice is still one row", n_want=2)
    check(count(doc_of(row_of("a.jpg", 1, 0.25, 0.5, 1, 0), row_of("a.jpg", 2, 0.75, 0.5, 1, 0))) == 2
          and parse(doc_of(row_of("a.jpg", 1, 0.25, 0.5, 1, 0),
                           row_of("a.jpg", 2, 0.75, 0.5, 1, 0)))[0] == 1,
          "the count is the one number allowed to be an over-count: it never under-counts")

    # ---- the identity the caller carries in -------------------------------------------
    two = doc_of(row_of("a.jpg", 1, 0.25, 0.5, 2, 1), row_of("b.jpg", 2, 0.5, 0.5, 1, 0))
    got, touched = find(two, "a.jpg", 2)
    check(got is None and touched == 0,
          "a different size under the same name is no crop, and writes nothing: t=%d" % touched)
    rc, rows = parse(two)
    check(rc == 2 and rows[0][1] == 1, "and the row itself stands: it is the caller that refuses it")
    got, touched = find(two, "a.jpg", 0)
    check(got is not None and got[0] == 1 and row_bits(got[1]) == row_bits(0.25) and got[4] == 1,
          "with no identity carried in, any size is the file's own")
    got, touched = find(two, "nope.jpg", 0)
    check(got is None and touched == 0, "a name the file says nothing about is auto")
    check(parse(two, 1)[0] == 1, "a cap of one row keeps one row, and says so")
    check(parse(two, 0)[0] == 0, "a cap of nothing keeps nothing")
    check(count("x" * 4000) == -1, "four thousand bytes of junk are refused, not read as empty")

    # ---- truncation is never a half-table ---------------------------------------------
    three = canon([("a.jpg", 1, 0.5, 0.5, 1, 0), ("b.jpg", 2, 0.5, 0.5, 1, 0),
                   ("c.jpg", 3, 0.5, 0.5, 1, 0)])[:-1]      # every cut of a whole document
    cuts = [c for c in range(1, len(three)) if count(three[:c]) != -1]
    check(not cuts, "cut at every byte length short of its end, the document is refused: %s"
          % cuts[:4])
    cuts = [c for c in range(1, len(three)) if find(three[:c], "c.jpg", 3)[0] is not None]
    check(not cuts, "and the finder answers auto at every one of those lengths: %s" % cuts[:4])
    check(count(three) == 3 and count(three + "\n") == 3,
          "the same document whole is three rows, with its final newline or without")

    # ---- the strict domain, which is what a route may save ----------------------------
    check(ok(1, 0.5, 0.5, 1.0, 0) and ok(4183552, 0.0, 1.0, 16.0, 3),
          "the domain's corners are in it: size 1, cx 0 and 1, zoom 1 and 16, rot 0 and 3")
    for bad, why in (((0, 0.5, 0.5, 1.0, 0, 0), "size 0, which is no file"),
                     ((1, -0.0001, 0.5, 1.0, 0, 0), "cx just below 0"),
                     ((1, 1.0001, 0.5, 1.0, 0, 0), "cx just above 1"),
                     ((1, 0.5, -0.0001, 1.0, 0, 0), "cy just below 0"),
                     ((1, 0.5, 1.0001, 1.0, 0, 0), "cy just above 1"),
                     ((1, 0.5, 0.5, 0.9999, 0, 0), "a zoom just below 1"),
                     ((1, 0.5, 0.5, 16.0001, 0, 0), "a zoom just above 16"),
                     ((1, 0.5, 0.5, 1.0, 4, 0), "a fifth quarter-turn"),
                     ((1, 0.5, 0.5, 1.0, -1, 0), "a turn the other way past 0"),
                     ((1, float("nan"), 0.5, 1.0, 0, 0), "a NaN centre"),
                     ((1, float("inf"), 0.5, 1.0, 0, 0), "an infinite centre"),
                     ((1, float("-inf"), 0.5, 1.0, 0, 0), "a negatively infinite centre"),
                     ((1, 0.5, 0.5, float("inf"), 0, 0), "an infinite zoom"),
                     ((1, 0.5, 0.5, 1.0, 0, 1), "an auto crop, which has no row")):
        check(not ok(*bad), "gal_crop_ok refuses %s" % why)

    # ---- put: one row's change, the table still sorted ---------------------------------
    base = [row_line("b.jpg", 2, 0.5, 0.5, 1.0, 0), row_line("m.jpg", 3, 0.5, 0.5, 1.0, 0),
            row_line("z.jpg", 4, 0.5, 0.5, 1.0, 0)]
    C = (9, row_bits(0.25), row_bits(0.75), row_bits(4.0), 2, 0)
    got, rows = put(base, "m.jpg", C)
    check(got == 3 and [r[0] for r in rows] == [b"b.jpg", b"m.jpg", b"z.jpg"] and
          rows[1][1] == 9 and rows[1][2] == C[1] and rows[1][5] == 2,
          "replace keeps the count and the place: %d %s" % (got, [r[0] for r in rows]))
    got, rows = put(base, "a.jpg", C)
    check(got == 4 and rows[0][0] == b"a.jpg", "an insert at the front lands at the front")
    got, rows = put(base, "m2.jpg", C)
    check(got == 4 and rows[2][0] == b"m2.jpg", "an insert in the middle lands in the middle")
    got, rows = put(base, "zz.jpg", C)
    check(got == 4 and rows[3][0] == b"zz.jpg", "an insert at the end lands at the end")
    got, rows = put(base, "b.jpg", None)
    check(got == 2 and [r[0] for r in rows] == [b"m.jpg", b"z.jpg"],
          "remove takes the row and the count down")
    got, rows = put(base, "nope.jpg", None)
    check(got == 3 and [r[0] for r in rows] == [b"b.jpg", b"m.jpg", b"z.jpg"],
          "removing a name with no row answers the count unchanged, table as it was")
    for bad, why in (("a.jpg ", "a trailing space"), ("a/b/c.jpg", "two slashes"),
                     ("../b.jpg", "a dot-dot folder"), ("/b.jpg", "an empty folder"),
                     ("", "no name at all"), (".hidden.jpg", "a hidden name")):
        check(put(base, bad, C)[0] == -1, "put refuses %s (%s)" % (why, bad))
        check(put(base, bad, None)[0] == -1, "and the same for a removal")
    got, rows = put(base, "T/x.jpg", C)
    check(got == 4 and rows[0][0] == b"T/x.jpg", "gal8-3: put takes a display path, sorted in")
    for bad, why in (((0, C[1], C[2], C[3], 2, 0), "size 0"),
                     ((1, row_bits(-0.0001), C[2], C[3], 2, 0), "a cx below 0"),
                     ((1, C[1], C[2], row_bits(16.0001), 2, 0), "a zoom above 16"),
                     ((1, C[1], C[2], C[3], 4, 0), "a rot of 4"),
                     ((1, C[1], C[2], C[3], -1, 0), "a rot of -1"),
                     ((1, C[1], C[2], C[3], 2, 1), "an auto crop")):
        check(put(base, "q.jpg", bad)[0] == -1, "put refuses a crop out of the domain (%s)" % why)
    check(put(base, "q.jpg", C, cap=3)[0] == -1, "an insert into a full table is refused")
    check(put(base, "m.jpg", C, cap=3)[0] == 3, "a replace at the cap is not an insert: it stands")
    got, rows = put([], "a.jpg", C, cap=3)
    check(got == 1 and rows == [(b"a.jpg", 9, C[1], C[2], C[3], 2, 0)],
          "a name into an empty table is its first row")

    # ---- emit's cap, to the byte ------------------------------------------------------
    _, l, _ = emit(base)
    check(l > 0, "the base table emits: %d bytes" % l)
    check(emit(base, l - 1)[1] == 0, "one byte short of the length, emit answers 0")
    check(emit(base, l)[1] == l, "exactly the length, emit answers the length")
    check(emit(base, 0)[1] == 0, "a cap of nothing answers 0")
    check(emit([], 1 << 12)[2] == b'{"v":2,"crops":[\n]}\n',
          "and the empty table is the empty document, 20 bytes")



def ck_merge(d):
    """Design §4's five transitions, in walk order, deterministic."""
    def ask(rlist, wlist, cap=2048, gen=1, ialbs=None, walbs=None):
        cmd = "merge %s %s %d %d" % (rows_spec(rlist), walk_spec(wlist), cap, gen)
        if ialbs is not None or walbs is not None:
            cmd += " " + albs_spec(ialbs or []) + " " + albs_spec(walbs or [])
        out = d.ask(cmd).split(" ")
        return dict(moved=out[1], count=int(out[2]), gen=int(out[3]), requeue=int(out[5]),
                    rows=[r[:6] for r in parse_rows(out[6])],
                    frows=parse_rows(out[6]),
                    prune=[] if out[7] == "-" else out[7].split(";"),
                    an=int(out[8].split("=")[1]) if len(out) > 8 else 1,
                    albs=[] if len(out) < 10 or out[9] == "albs=none"
                         else out[9].split("=", 1)[1].split(";"))

    k = lambda n, s: key_of(n, s)
    A = ("a.jpg", 1000, k("a.jpg", 1000))
    B = ("b.jpg", 2000, k("b.jpg", 2000))
    a2 = ("a.jpg", 1001, k("a.jpg", 1001))
    f = ask([], [A, B])
    check(f["moved"] == "1" and f["count"] == 2 and f["prune"] == [] and f["requeue"] == 0,
          "two new names become two PENDING rows and prune nothing: %s" % f)
    check(all(r[3] == 0 and r[4] == 0 and r[5] == 0 for r in f["rows"]), "PENDING, no reason")
    check(f["rows"][0][0] == "a.jpg" and f["rows"][1][0] == "b.jpg", "in walk order")
    check(f["gen"] == 2, "and the generation moved with it")
    f = ask([(A[0], A[1], A[2], 1, 0, 0)], [A])
    check(f["moved"] == "0" and f["gen"] == 1 and f["count"] == 1 and f["rows"][0][3] == 1,
          "a READY row the walk names with the same key stands untouched: %s" % f)
    for st, rs, fl in ((0, 0, 0), (3, 5, 2), (2, 1, 0), (4, 6, 3)):
        f = ask([("a.jpg", 1000, A[2], st, rs, fl)], [A])
        check(f["moved"] == "0" and f["rows"] == [("a.jpg", 1000, A[2], st, rs, fl)],
              "status %d persists across the merge, with its reason and its fails" % st)
    f = ask([("a.jpg", 1000, "0" * 12, 1, 0, 0)], [A])
    check(f["count"] == 1 and f["rows"][0][3] == 0 and f["prune"] == ["0" * 12],
          "a same-size replacement is caught by the key alone: %s" % f)
    f = ask([("a.jpg", 1000, A[2], 1, 0, 0)], [a2])
    check(f["count"] == 1 and f["rows"][0][3] == 0 and f["rows"][0][1] == 1001
          and f["prune"] == [A[2]],
          "a replaced file resets to PENDING and its old key is pruned: %s" % f)
    f = ask([("a.jpg", 1000, A[2], 1, 0, 0), ("gone.jpg", 5, k("gone.jpg", 5), 1, 0, 0)], [A])
    check(f["count"] == 1 and f["prune"] == [k("gone.jpg", 5)] and f["moved"] == "1",
          "a name the walk did not list dies, and its key with it: %s" % f)
    f = ask([("a.jpg", 1000, A[2], 1, 0, 0)], [A, B])
    check(f["count"] == 2 and f["prune"] == [], "a new name joins, and nothing is pruned")
    f = ask([("a.jpg", 1000, A[2], 1, 0, 0)], [])
    check(f["count"] == 0 and f["prune"] == [A[2]], "an empty walk prunes every key the index knew")
    same = "0123456789ab"
    f = ask([("a.jpg", 1000, same, 1, 0, 0)], [("a.jpg", 1000, same), ("b.jpg", 1000, same)])
    check(f["count"] == 2 and f["rows"] == [("a.jpg", 1000, same, 0, 0, 0),
                                            ("b.jpg", 1000, same, 0, 0, 0)] and
          f["requeue"] == 1 and f["prune"] == [],
          "two live names, one key: both rows stay, the walked-first one loses its READY and the "
          "survivor is queued: %s" % f)
    f = ask([("a.jpg", 1000, same, 1, 0, 0), ("b.jpg", 1000, same, 1, 0, 0)],
            [("b.jpg", 1000, same), ("a.jpg", 1000, same)])
    check(f["count"] == 2 and f["rows"] == [("a.jpg", 1000, same, 0, 0, 0),
                                            ("b.jpg", 1000, same, 0, 0, 0)] and f["requeue"] == 1,
          "the same collision the other way round: the tie-break is the walk's own order, not the "
          "index's")
    f = ask([("a.jpg", 1000, same, 3, 5, 2), ("b.jpg", 1000, same, 3, 5, 2)],
            [("a.jpg", 1000, same), ("b.jpg", 1000, same)])
    check(f["count"] == 2 and all(r[3] == 3 and r[5] == 2 for r in f["rows"]) and
          f["moved"] == "0" and f["gen"] == 1 and f["requeue"] == 0,
          "a FAILED pair under one key keeps its reason, its fails and its status: the pass parks "
          "it, the merge does not re-open it: %s" % f)
    check(f["prune"] == [], "the loser's key is NOT pruned: it is the survivor's own file")
    f = ask([("a.jpg", 1000, A[2], 1, 0, 0), ("A.jpg", 1000, k("A.jpg", 1000), 1, 0, 0)],
            [("a.jpg", 1000, A[2]), ("A.jpg", 1000, k("A.jpg", 1000))])
    check(f["count"] == 2 and f["moved"] == "0",
          "two names differing in case are two rows and both stay: %s" % f)
    f = ask([("a.jpg", 1000, A[2], 1, 0, 0)], [A], cap=1)
    check(f["count"] == 1, "the index's cap bounds the rows")
    f = ask([], [A, B], cap=1)
    check(f["count"] == 1, "and a one-row index takes the first name of the walk")
    f = ask([("a.jpg", 1000, A[2], 1, 0, 0), ("b.jpg", 2000, B[2], 1, 0, 0)], [], cap=2048)
    check(sorted(f["prune"]) == sorted([A[2], B[2]]) and f["count"] == 0,
          "an empty walk and a full index prunes every key")
    f = ask([("a.jpg", 1000, A[2], 1, 0, 0), ("b.jpg", 2000, B[2], 1, 0, 0)],
            [("b.jpg", 2000, B[2])], cap=2048)
    check(f["prune"] == [A[2]] and f["count"] == 1, "the order of the survivors is index order")
    f = ask([("a/b/c.jpg", 1000, A[2], 1, 0, 0)], [])
    check(f["count"] == 0, "a stored name the validator refuses goes with the rest")
    f = ask([], [("IMG_1234 (1).jpg", 1000, A[2]), ("IMG 1, copy.jpg", 2000, B[2])])
    check(f["count"] == 2 and [r[0] for r in f["rows"]] == ["IMG_1234 (1).jpg", "IMG 1, copy.jpg"],
          "ruling 20: names with spaces, brackets and a comma become rows: %s" % f)
    f = ask([], [("a.jpg ", 1000, A[2]), ("b?.jpg", 2000, B[2])])
    check(f["count"] == 0, "names the photo rule refuses join nothing: %s" % f)
    f = ask([], [("T/b.jpg", 7, k("T/b.jpg", 7))])
    check(f["count"] == 1 and f["rows"][0][0] == "T/b.jpg",
          "gal8-3: a walk entry carrying a display path joins as a row: %s" % f)
    f = ask([("a.jpg", 1000, A[2], 1, 0, 0)], [("a/b/c.jpg", 1, "0" * 12)])
    check(f["count"] == 0 and f["prune"] == [A[2]] and f["moved"] == "1",
          "an entry the walk's own rule refuses joins nothing, so the row it stands for dies: %s" % f)
    # gal7-2 §2: the walk's table is the truth, rows follow their folder, and an
    # album the walk's table does not hold is a listing this merge refuses to carry.
    W1 = ("a.jpg", 1000, A[2], 1)                       # a.jpg under folder slot 1
    f = ask([], [W1], walbs=["Beach"])
    check(f["count"] == 1 and f["frows"][0][6] == 1 and f["an"] == 2 and f["albs"] == ["Beach"],
          "a new name walked out of a folder is born in that folder, table adopted: %s" % f)
    f = ask([("a.jpg", 1000, A[2], 1, 0, 0)], [W1], walbs=["Beach"])
    check(f["moved"] == "1" and f["frows"] == [("a.jpg", 1000, A[2], 1, 0, 0, 1)],
          "a READY row the walk found in a folder picks the folder up: %s" % f)
    f = ask([("a.jpg", 1000, A[2], 1, 0, 0, 1)], [W1], ialbs=["Beach"], walbs=["Beach"])
    check(f["moved"] == "0" and f["gen"] == 1 and f["frows"][0][6] == 1,
          "same folder, same key: the row stands and the file is not re-rendered")
    f = ask([("a.jpg", 1000, A[2], 1, 0, 0, 2)], [W1], ialbs=["Beach", "House"],
            walbs=["Beach"])
    check(f["moved"] == "1" and f["frows"][0][6] == 1,
          "the file left House and came back under Beach: the row follows, the render stands: %s"
          % f)
    f = ask([("a.jpg", 1000, A[2], 1, 0, 0)], [("a.jpg", 1000, A[2], 5)], walbs=["Beach"])
    check(f["count"] == 0 and f["prune"] == [A[2]] and f["an"] == 2,
          "an entry naming an album the walk's table lacks joins nothing: the row dies: %s" % f)
    f = ask([], [W1], walbs=["Bad*Name"])
    check(f["an"] == 1 and f["count"] == 0,
          "a table that breaks its own rule is not adopted at all, entry and all")
    f = ask([("a.jpg", 1000, A[2], 1, 0, 0, 1)], [("a.jpg", 1000, A[2], 2)],
            ialbs=["Beach", "House"], walbs=["Beach", "House"])
    check(f["an"] == 3 and f["albs"] == ["Beach", "House"] and f["frows"][0][6] == 2,
          "the walk's table rides over verbatim and the row follows its slot: %s" % f["albs"])
    f = ask([], [("a.jpg", 1000, A[2], 1), ("b.jpg", 1000, B[2], 2)], walbs=["Beach", "House"])
    check(f["count"] == 2 and [r[6] for r in f["frows"]] == [1, 2] and f["an"] == 3,
          "two folders, two births, the slots the walk named")
    f = ask([("a.jpg", 1000, A[2], 1, 0, 0, 1)], [("a.jpg", 1000, A[2], 0)],
            ialbs=["Beach"], walbs=["Beach"])
    check(f["moved"] == "1" and f["frows"][0][6] == 0,
          "a file moved out of its folder back to the root: the album byte follows it home")


def ck_band(d, tmp):
    """Plan §2.2 step 4, design §5.4: the band, the map and the flush, against python."""
    def ask(zero, orient, rot, rect, scale, fw, fh, tile=16, edge=0):
        path = os.path.join(tmp, "plane.bin")
        if os.path.exists(path):
            os.unlink(path)
        out = d.ask("band %s %d %d %d %d %d %d %d %d %d %d %d %d"
                    % (path, zero, orient, rot, rect[0], rect[1], rect[2], rect[3], scale,
                       fw, fh, tile, edge)).split(" ")
        with open(path, "rb") as f:
            blob = f.read()
        return blob, int(out[1]), int(out[2])

    def expect(name, orient, rot, rect, scale, fw, fh, tile=16, edge=0, canary=False):
        blob, nxt, left = ask(1 if canary else 0, orient, rot, rect, scale, fw, fh, tile, edge)
        plane, ref_left, ref_next = band_ref(orient, rot, rect, scale, fw, fh, tile, edge, canary)
        want = b"".join(struct.pack("<H", v) for v in plane)
        check(len(blob) == D * D * 2, "%s: the plane is 434,344 bytes, got %d" % (name, len(blob)))
        check(blob == want, "%s: the plane disagrees (%d pixels differ)"
              % (name, sum(1 for i in range(0, min(len(blob), len(want)), 2)
                           if blob[i:i + 2] != want[i:i + 2])))
        check(nxt == ref_next == D, "%s: every dest row flushed: %d" % (name, nxt))
        check(left == ref_left, "%s: the plane's untouched pixels: %d want %d"
              % (name, left, ref_left))

    expect("centre square, 1/1", 1, 0, (0, 0, 96, 96), 0, 96, 96)
    expect("a 2x crop off-centre", 1, 0, (20, 10, 64, 64), 0, 96, 96)
    expect("the rect at 1/2", 1, 0, (40, 20, 128, 128), 1, 64, 64)
    expect("a block that straddles the crop's edge", 1, 0, (56, 48, 72, 72), 0, 128, 128)
    expect("orientation 6", 6, 0, (0, 0, 96, 96), 0, 96, 96)
    expect("orientation 8 and a rot", 8, 2, (0, 0, 96, 96), 0, 96, 96)
    expect("orientation 5, a transpose", 5, 0, (0, 0, 96, 96), 0, 96, 96)
    expect("orientation 2, a mirror", 2, 1, (0, 0, 96, 96), 0, 96, 96)
    expect("a band fed nothing but blocks off the left", 1, 0, (400, 400, 96, 96), 0, 96, 96,
           edge=64, canary=False)
    blob, nxt, left = ask(1, 1, 0, (5000, 5000, 96, 96), 0, 96, 96)
    check(left == 0 and nxt == D,
          "a crop the blocks never reach flushes black rows, not canaries: %d left" % left)
    check(set(blob) <= {0}, "and the plane is all zeros: nothing accumulated")
    blob, nxt, left = ask(1, 6, 3, (5000, 5000, 96, 96), 0, 96, 96, edge=48)
    check(left == 0, "the same out-of-range rect through a quarter-turn: %d canaries" % left)
    blob, _, _ = ask(0, 1, 0, (0, 0, 466, 466), 0, 466, 466)
    want = b"".join(struct.pack("<H", v)
                    for v in band_ref(1, 0, (0, 0, 466, 466), 0, 466, 466)[0])
    check(blob == want, "a 466 crop at 1/1 is the decode's own pixels, boxed 1:1")
    mid = struct.unpack("<H", blob[(233 * D + 233) * 2:][:2])[0]
    r, g, b = ramp(233, 233)
    check(mid == (((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)),
          "and the centre pixel is that pixel's own RGB565")
    blob, _, _ = ask(0, 1, 0, (0, 0, 932, 932), 0, 932, 932, tile=16)
    check(blob == b"".join(struct.pack("<H", v)
                           for v in band_ref(1, 0, (0, 0, 932, 932), 0, 932, 932)[0]),
          "a 2:1 box over the whole disc: the bench's own case")


def ck_map(d):
    """Design §5.4(ii): all 32 pairs, and the refusals."""
    for orient in range(1, 9):
        for rot in range(4):
            pts = [(0, 0), (1, 0), (0, 1), (4, 2), (7, 7), (3, 0), (0, 7)]
            for dx, dy in pts:
                out = d.ask("map %d %d 8 %d %d" % (orient, rot, dx, dy)).split(" ")
                want = map_ref(orient, rot, 8, dx, dy)
                check(out[1] == "1" and (int(out[2]), int(out[3])) == want,
                      "map(orient %d, rot %d) of (%d,%d): %s %s want %s"
                      % (orient, rot, dx, dy, out[1:4], "", want))
    for bad in ((0, 0), (9, 0), (-1, 1)):
        out = d.ask("map %d %d 8 1 1" % bad).split(" ")
        check(out[1] == "0", "an orientation off the 1..8 set refuses: %d" % bad[0])
    out = d.ask("map 1 0 8 8 0").split(" ")
    check(out[1] == "0", "a dest pixel outside the square refuses")
    out = d.ask("map 1 0 0 0 0").split(" ")
    check(out[1] == "0", "and a square with no side does")
    for orient, rot in ((1, 0), (3, 2), (6, 1), (8, 3), (2, 2), (4, 0)):
        ident = d.ask("map %d %d 8 2 5" % (orient, rot)).split(" ")
        want = map_ref(orient, rot, 8, 2, 5)
        check((int(ident[2]), int(ident[3])) == want, "the composed map at (2,5)")
    rot4 = [d.ask("map 5 %d 8 3 4" % r).split(" ")[2:] for r in (0, 4, 8)]
    check(rot4[0] == rot4[1] == rot4[2], "rot mod 4 is rot mod 4")


def ck_nulls(d):
    """Every entry point refuses a NULL or an empty frame: no crash, and no partial write."""
    out = d.ask("nulls").split(" ")
    m, row0, hdr0 = int(out[1]), int(out[2]), int(out[3])
    check(m == 0xFFFF, "all %d refusals answered refusal, mask %04x" % (16, m))
    check(row0 == 0xAA and hdr0 == 0xAA,
          "a pack or a header that refused wrote nothing into the caller's buffers: %02x %02x"
          % (row0, hdr0))


def ck_cut(d, tmp):
    """Design §5.4(iii): the cut in place, byte for byte against a from-scratch pack."""
    def ask(seed):
        path = os.path.join(tmp, "cut.bin")
        if os.path.exists(path):
            os.unlink(path)
        n = int(d.ask("cut %s %d" % (path, seed)).split(" ")[1])
        with open(path, "rb") as f:
            return n, f.read()

    for seed in (1, 12345, 0xDEADBEEF):
        n, blob = ask(seed)
        want = cut_ref(seed)
        check(n == PAYLOAD, "gal_disc_cut answers %d bytes, want %d" % (n, PAYLOAD))
        check(blob == want, "cut(seed %d): the in-place compaction is the pack, byte for byte" % seed)
    n, blob = ask(7)
    check(len(blob) == 171868 * 2 and n == PAYLOAD, "171,868 pixels: the two suites agree")
    check(n == sum(x1 - x0 + 1 for x0, x1 in map(disc_span, range(D))) * 2,
          "and the spans sum to it: no padding, no gap")


# ---------------------------------------------------------------------------------------
# The name rule's source-lint.
# ---------------------------------------------------------------------------------------
def norm_fn(text, pattern, renames=()):
    """One function's text, lifted and normalised: the two copies must be the same code."""
    m = re.search(pattern, text, re.S)
    if not m:
        sys.exit("could not lift %r — did the code move? Dying here is the point: a lint "
                 "that silently found nothing would keep this suite green while checking "
                 "a copy that no longer ships." % pattern[:40])
    body = m.group(0)
    body = re.sub(r"/\*.*?\*/", " ", body, flags=re.S)
    body = re.sub(r"[ \t]+", " ", body)
    body = re.sub(r"\s+", " ", body).strip()
    for a, b in renames:
        body = body.replace(a, b)
    return body


def ck_name_lint():
    """Ruling 20: the photo rule refuses every character the file manager's FAT rule refuses
    (orb_sd.c fm_seg_ok_read, D39), so any photo row is a name the manager can also delete."""
    sd = open(SD_C).read()
    m = re.search(r"static bool fm_seg_ok_read\(const char \*seg[\s\S]*?\n\}", sd)
    check(m is not None, "the file manager's segment rule is where the lint looks")
    fm = set(re.findall(r"c == '(\\\\|[^'])'", m.group(0))) if m else set()
    fm = {"\\" if c == "\\\\" else c for c in fm}
    check(fm == set('\\:*?"<>|'), "the FAT set read out of orb_sd.c: %s" % sorted(fm))
    fmt = open(FMT_C).read()
    m2 = re.search(r"bool gal_photo_name_ok\(const char \*name\)\n\{[\s\S]*?\n\}", fmt)
    check(m2 is not None, "the photo rule is where the lint looks")
    mine = set(re.findall(r"c == '(\\\\|[^'])'", m2.group(0))) if m2 else set()
    mine = {"\\" if c == "\\\\" else c for c in mine}
    check(fm <= mine and "/" in mine, "the photo rule refuses the FAT set and '/': %s"
          % sorted(mine))
    hd = open(P("main", "sd", "orb_sd.h")).read()
    m = re.search(r"#define\s+ORB_SD_NAME_MAX\s+(\d+)", hd)
    check(m and int(m.group(1)) + 1 == 56,
          "the index's 56-byte name field is the store's 55-byte name plus its NUL")
    check(re.search(r"#define GAL_NAME_MAX 55\b", fmt) is not None,
          "the photo rule's cap is the same 55 bytes")


def pname_ref(b):
    """Ruling 20's photo rule, from its own words."""
    if not b or b[0] == 0x2E or len(b) > 55:
        return False
    if any(c < 0x20 or c > 0x7E or chr(c) in '/\\:*?"<>|' for c in b):
        return False
    return b[-1] not in (0x20, 0x2E)


def ck_album_edit(d, tmp):
    """gal8-3: the display path (gal7-design §11.3), the index edits the album routes leave
    behind (the walk's own end state), and the crops rows they carry."""
    # ---- the display path's rule: one folder, each half the name rule, 55 bytes whole
    def pp(b):
        b = b if isinstance(b, bytes) else b.encode("latin-1")
        return d.ask("ppath %s" % (b.hex() or "-")).split(" ")[1] == "1"
    for nm in ("a.jpg", "Trips/a.jpg", "2019 Road Trip/IMG 1 (1).jpg", "a" * 30 + "/" + "b" * 24):
        check(pp(nm), "a display path the rule takes: %r" % nm)
    for nm, why in (("a/b/c.jpg", "two levels"), ("/a.jpg", "an empty folder"), ("a/", "an empty file"),
                    ("../a.jpg", "a dot-dot folder"), ("a/..", "a dot-dot file"),
                    (".t/a.jpg", "a hidden folder"), ("t/.a.jpg", "a hidden file"),
                    ("t /a.jpg", "a folder FatFs would snip"), ("t./a.jpg", "and its trailing dot"),
                    ("a\\b/c.jpg", "a backslash"), ("a" * 30 + "/" + "b" * 25, "56 bytes"),
                    ("", "nothing"), ("t/a:b.jpg", "a colon in the file half")):
        check(not pp(nm), "a display path the rule refuses (%s): %r" % (why, nm))
    check(not pp(b"t/" + b"a" * 60), "a long tail is refused, not read past")

    def join(album, name):
        r = d.ask("pjoin %s %s" % (qn(album) if album else "-", qn(name))).split(" ")
        return r[1] == "1", (None if r[2] == "-" else "!" if r[2] == "!" else urllib.parse.unquote(r[2]))
    check(join("", "a.jpg") == (True, "a.jpg"), "a root photo's path is its bare name")
    check(join("Trips", "a.jpg") == (True, "Trips/a.jpg"), "a folder photo's is folder/name")
    check(join("T" * 50, "abcde.jpg") == (False, None), "a path past 55 is refused, out left empty")
    check(join("T" * 45, "abcde.jpg") == (True, "T" * 45 + "/abcde.jpg"), "and 55 exactly fits")
    check(join("T" * 46, "abcde.jpg") == (False, None), "and 56 is one over, never cut to fit")
    check(join("..", "a.jpg") == (False, None) and join("T", "a/b") == (False, None)
          and join("T", "") == (False, None), "a half the name rule refuses joins nothing")

    # ---- gal8: a name fitted to stand in an album (a 53-byte name would not move into Timi)
    def fit(album, name, n=1):
        r = d.ask("pfit %s %s %d" % (qn(album) if album else "-", qn(name), n)).split(" ")
        return r[1] == "1", (None if r[2] == "-" else "!" if r[2] == "!" else urllib.parse.unquote(r[2]))
    LONG = "5ef3af51-f88c-4b16-b188-b4a7e644c42b-1_all_226354.jpg"
    check(fit("", LONG) == (True, LONG) and fit("T", "a.jpg") == (True, "a.jpg"),
          "a name that fits stands unchanged")
    ok, got = fit("Timi", LONG)
    check(ok and got == LONG[:46] + ".jpg" and len("Timi/" + got) == 55, "a 53-byte name in Timi/: cut to 55 whole, .jpg kept: %r" % got)
    ok, got = fit("Timi", LONG, 2)
    check(ok and got == LONG[:42] + " (2).jpg" and len("Timi/" + got) == 55, "with (2) before the extension, still 55: %r" % got)
    ok, got = fit("Timi", "IMG 1 (1).jpeg", 3)
    check(ok and got == "IMG 1 (1) (3).jpeg", "a short name takes (n) without a cut: %r" % got)
    ok, got = fit("A" * 40, "abcdefghij  .   x.jpg")
    check(ok and got == "abcdefghi.jpg"[:0] + got and not got[:-4].endswith((" ", ".")) and len("A" * 40 + "/" + got) <= 55,
          "a cut stem sheds the trailing spaces and dots the name rule forbids: %r" % got)
    check(fit("A" * 50, "abc.jpg") == (False, None), "no room for one byte of stem: refused, out empty")
    check(fit("T", "../a.jpg") == (False, None) and fit("T", "a/b.jpg") == (False, None)
          and fit("..", "a.jpg") == (False, None), "a name or album the rule refuses fits nothing")

    # ---- gal8: a thumbnail sheet record's header
    def srec(b):
        return d.ask("srec " + b.hex()).split()[1:]
    good = b"TH" + b"0123456789ab" + bytes([0x4c, 0x0b])
    check(srec(good) == ["1", "0123456789ab", "2892"], "a sheet header parses: key and length")
    for bad, why in ((b"TX" + good[2:], "the magic"), (b"TH" + b"0123456789aB" + good[14:], "an upper-case hex digit"),
                     (b"TH" + b"0123456789az" + good[14:], "a non-hex key"), (good[:14] + b"\x00\x00", "a zero length"),
                     (good[:14] + bytes([0x01, 0x20]), "a length past 8192")):
        check(srec(bad)[0] == "0", "a sheet header with %s is refused" % why)

    # ---- gal8: the album a row made outside the walk belongs to (an upload's request, filed
    # straight into an album, before the pass that walks it)
    def palb(albs, path):
        return int(d.ask("palb %s %s" % (albs_spec(albs), qn(path))).split(" ")[1])
    check(palb(["M", "T"], "a.jpg") == 0, "a root photo's new row is the root album's")
    check(palb(["M", "T"], "T/a.jpg") == 2 and palb(["M", "T"], "M/a.jpg") == 1,
          "a folder photo's new row takes its folder's slot")
    check(palb(["M", "T"], "Q/a.jpg") == 3,
          "a folder the table does not hold yet is no album (album_n): counted nowhere till the walk")
    check(palb(["M", "T"], "t/a.jpg") == 3, "the folder is matched in the card's spelling, exactly")

    # ---- gal_index_edit
    ADD, REN, DROP, MOVE, COPY, BARE = 1, 2, 3, 4, 5, 6
    OK, BAD, FULL, MISSING, EXISTS, LONG = 0, -1, -2, -3, -4, -5
    k = key_of

    def ie(rlist, albs, op, a, b, cap=64):
        r = d.ask("iedit %s %s %d %s %s %d" % (rows_spec(rlist), albs_spec(albs), op,
                                              qn(a) if a is not None else "-",
                                              qn(b) if b is not None else "-", cap)).split(" ")
        return dict(rc=int(r[1]), gen=int(r[2]), count=int(r[3]), rows=parse_rows(r[4]),
                    albs=[] if r[5] == "none" else [urllib.parse.unquote(x) for x in r[5].split(";")],
                    map=[int(x) for x in r[6].split(",")])

    R = lambda n, s, st=1, al=0, rs=0, fl=0: (n, s, k(n, s), st, rs, fl, al)
    base = [R("r.jpg", 10), R("M/a.jpg", 20, 1, 1), R("T/b.jpg", 30, 3, 2, 5, 2), R("T/c.jpg", 40, 0, 2)]
    albs = ["M", "T"]
    # add: sorted in, every later slot shifts, the rows follow their folder
    e = ie(base, albs, ADD, "N", None)
    check(e["rc"] == OK and e["albs"] == ["M", "N", "T"] and e["gen"] == 6,
          "add: the album sorts into the table and the generation moves: %s" % e)
    check([r[6] for r in e["rows"]] == [0, 1, 3, 3] and e["map"][:3] == [0, 1, 3],
          "add: the rows of a folder after it follow it to its new slot, and map says so: %s" % e)
    check([r[:6] for r in e["rows"]] == [r[:6] for r in base],
          "add: no row's name, key, status, reason or fails moves")
    e = ie(base, albs, ADD, "A", None)
    check(e["albs"] == ["A", "M", "T"] and [r[6] for r in e["rows"]] == [0, 2, 3, 3],
          "add before the first folder: every folder slides")
    e = ie(base, albs, ADD, "Z", None)
    check(e["albs"] == ["M", "T", "Z"] and [r[6] for r in e["rows"]] == [0, 1, 2, 2],
          "add after the last: nothing slides")
    for a, rc, why in (("T", EXISTS, "a folder already in the table"), ("", BAD, "the root"),
                       ("a/b", BAD, "a slash"), ("..", BAD, "a dot-dot")):
        e = ie(base, albs, ADD, a, None)
        check(e["rc"] == rc and e["gen"] == 5 and e["albs"] == albs and e["rows"] == base,
              "add refuses %s and changes nothing: %s" % (why, e))
    full = ["A%02d" % i for i in range(15)]
    e = ie([], full, ADD, "Z", None)
    check(e["rc"] == FULL and len(e["albs"]) == 15, "add into a 16-slot table is FULL")
    e = ie([], full[:14], ADD, "Z", None)
    check(e["rc"] == OK and len(e["albs"]) == 15, "the 16th slot takes one")
    # rename: re-pathed, re-keyed, re-sorted, statuses kept
    e = ie(base, albs, REN, "T", "A")
    check(e["rc"] == OK and e["albs"] == ["A", "M"] and e["gen"] == 6,
          "rename: the album takes its new name and its new place: %s" % e)
    check(e["rows"][2] == ("A/b.jpg", 30, k("A/b.jpg", 30), 3, 5, 2, 1)
          and e["rows"][3] == ("A/c.jpg", 40, k("A/c.jpg", 40), 0, 0, 0, 1),
          "rename: each photo's path and key are the new folder's, status/reason/fails kept: %s"
          % e["rows"])
    check(e["rows"][1] == ("M/a.jpg", 20, k("M/a.jpg", 20), 1, 0, 0, 2) and e["rows"][0] == base[0],
          "rename: the folder it passed slides, the root's row stands")
    check(e["map"][:3] == [0, 2, 1], "rename: map sends the renamed slot to its new place: %s" % e["map"])
    for a, b, rc, why in (("T", "M", EXISTS, "onto another album"), ("X", "Y", MISSING, "an album not there"),
                          ("T", "", BAD, "to the root"), ("", "T", BAD, "from the root"),
                          ("T", "a/b", BAD, "to a path"), ("T", "L" * 50, LONG, "a name its photos' paths will not fit")):
        e = ie(base, albs, REN, a, b)
        check(e["rc"] == rc and e["gen"] == 5 and e["rows"] == base and e["albs"] == albs,
              "rename refuses %s and changes nothing: %s" % (why, e["rc"]))
    # drop
    e = ie(base, albs, DROP, "M", None)
    check(e["rc"] == OK and e["albs"] == ["T"] and e["count"] == 3
          and [r[0] for r in e["rows"]] == ["r.jpg", "T/b.jpg", "T/c.jpg"]
          and [r[6] for r in e["rows"]] == [0, 1, 1] and e["map"][:3] == [0, 255, 1],
          "drop: the slot goes, its rows with it, later slots slide, map names the gone one: %s" % e)
    e = ie(base, albs, DROP, "X", None)
    check(e["rc"] == MISSING and e["rows"] == base, "drop of an album not there is MISSING")
    e = ie(base, albs, DROP, "", None)
    check(e["rc"] == BAD and e["albs"] == albs, "the root is never dropped")
    # move
    e = ie(base, albs, MOVE, "r.jpg", "T/r.jpg")
    check(e["rc"] == OK and e["rows"][0] == ("T/r.jpg", 10, k("T/r.jpg", 10), 1, 0, 0, 2)
          and e["count"] == 4 and e["gen"] == 6,
          "move: the row in place, its path, key and album the target's, READY kept: %r" % (e["rows"][0],))
    e = ie(base, albs, MOVE, "T/b.jpg", "b.jpg")
    check(e["rows"][2] == ("b.jpg", 30, k("b.jpg", 30), 3, 5, 2, 0),
          "move to the root: the bare key, album 0, the verdict kept")
    for a, b, rc, why in (("x.jpg", "T/x.jpg", MISSING, "a row that is not there"),
                          ("r.jpg", "X/r.jpg", MISSING, "an album that is not there"),
                          ("r.jpg", "T/b.jpg", EXISTS, "onto a row that stands"),
                          ("r.jpg", "a/b/c", BAD, "a path two deep")):
        e = ie(base, albs, MOVE, a, b)
        check(e["rc"] == rc and e["rows"] == base and e["gen"] == 5,
              "move refuses %s and changes nothing" % why)
    # copy
    e = ie(base, albs, COPY, "T/b.jpg", "M/b.jpg")
    check(e["rc"] == OK and e["count"] == 5 and e["rows"][:4] == base
          and e["rows"][4] == ("M/b.jpg", 30, k("M/b.jpg", 30), 3, 5, 2, 1),
          "copy: the source stands, the copy is appended with its verdict (its cache came): %s"
          % e["rows"][4:])
    e = ie(base, albs, BARE, "T/b.jpg", "M/b.jpg")
    check(e["rows"][4] == ("M/b.jpg", 30, k("M/b.jpg", 30), 0, 0, 0, 1),
          "a bare copy goes in PENDING with no reason and no fails: the pass converts it")
    e = ie(base, albs, COPY, "T/b.jpg", "M/b.jpg", cap=4)
    check(e["rc"] == FULL and e["count"] == 4, "copy into a full index is FULL")
    e = ie(base, albs, COPY, "T/b.jpg", "T/c.jpg")
    check(e["rc"] == EXISTS and e["count"] == 4, "copy onto a row that stands is EXISTS")

    # ---- gal_crops_carry
    tab, out = os.path.join(tmp, "ct.tab"), os.path.join(tmp, "ct.out")

    def cc(lines, op, a, b, cap=2048):
        for pth in (tab, out):
            if os.path.exists(pth):
                os.unlink(pth)
        with open(tab, "w") as fh:
            fh.write(("\n".join(lines) + "\n") if lines else "\n")
        r = d.ask("ccarry %s %d %s %s %d %s" % (tab, op, qn(a), qn(b), cap, out)).split(" ")
        rows = parse_tab(open(out).read()) if r[3] == "1" and os.path.exists(out) else []
        return int(r[1]), int(r[2]), [x[0].decode() for x in rows], rows
    T = [row_line("M/a.jpg", 20, 0.5, 0.5, 1.0, 0), row_line("T/b.jpg", 30, 0.25, 0.5, 2.0, 1),
         row_line("T/c.jpg", 40, 0.5, 0.75, 1.0, 3), row_line("TX/d.jpg", 50, 0.5, 0.5, 1.0, 0),
         row_line("r.jpg", 10, 0.5, 0.5, 1.0, 0)]
    got, mv, names, rows = cc(T, MOVE, "T/b.jpg", "M/b.jpg")
    check(got == 5 and mv == 1 and names == ["M/a.jpg", "M/b.jpg", "T/c.jpg", "TX/d.jpg", "r.jpg"]
          and rows[1][1:] == parse_tab(T[1] + "\n")[0][1:],
          "move: the row goes under the new path with its crop, sorted, the old one gone: %s" % names)
    got, mv, names, rows = cc(T, COPY, "T/b.jpg", "b.jpg")
    check(got == 6 and mv == 1 and "T/b.jpg" in names and "b.jpg" in names,
          "copy: the row is cloned, the source keeps its own")
    got, mv, names, rows = cc(T, MOVE, "nope.jpg", "T/nope.jpg")
    check(got == 5 and mv == 0 and names == ["M/a.jpg", "T/b.jpg", "T/c.jpg", "TX/d.jpg", "r.jpg"],
          "a photo with no crops row carries nothing (moved 0, table unchanged)")
    got, mv, names, rows = cc(T, REN, "T", "A")
    check(got == 5 and mv == 2 and names == ["A/b.jpg", "A/c.jpg", "M/a.jpg", "TX/d.jpg", "r.jpg"],
          "album rename: every T/ row goes under A/, and TX/ (a longer name) is not T's: %s" % names)
    check([r[1:] for r in rows[:2]] == [x[1:] for x in parse_tab("\n".join(T[1:3]) + "\n")],
          "…each with its crop, bit for bit")
    got, mv, names, rows = cc(T, REN, "T", "L" * 50)
    check(got == 3 and mv == 2 and not any(n.startswith("T/") for n in names),
          "a row the new name cannot hold is dropped, never cut: %s" % names)
    got, mv, names, rows = cc(T, MOVE, "a/b/c.jpg", "x.jpg")
    check(got == -1, "a carry from a path the rule refuses is -1")
    got, mv, names, rows = cc(T, COPY, "T/b.jpg", "b.jpg", cap=5)
    check(got == -1, "a copy into a full table is -1")


def lint_album_engine(text):
    """gal8-3's device half, off the text: the walk keys a folder's photo by its display path and
    counts one whose path will not fit; the row-naming doors take a display path; the index edit
    reloads index.bin first, carries the selection and saves through the worker's writer."""
    bad = []
    if ("if (!gal_photo_path(fold, apend[i], dpath)) { (*bad_io)++; continue; }" not in text
            or "gal_key(dpath, ents[*n].size, ents[*n].key);" not in text
            or 'snprintf(ents[*n].name, sizeof ents[*n].name, "%s", dpath);' not in text):
        bad.append("the walk no longer names and keys a folder's photo by its display path")
    for door in ("    if (!gal_photo_path_ok(row->name) ||",
                 "    if (name == NULL || !gal_photo_path_ok(name)) return ESP_ERR_INVALID_ARG;",
                 "    if (name != NULL && !gal_photo_path_ok(name)) return ESP_ERR_INVALID_ARG;"):
        if door not in text:
            bad.append("a door that names a row judges a bare name again: " + door.strip()[:50])
    fn = re.search(r"esp_err_t orb_photo_index_edit\(int op[^\n]*\n\{[\s\S]*?\n\}", text)
    if fn is None:
        return bad + ["orb_photo_index_edit is where this lint looks"]
    body = fn.group(0)
    lo, ed = body.find("if (!gal_index_load(NULL, e0))"), body.find("gal_index_edit(&gal_ix")
    if lo < 0 or ed < 0 or lo > ed:
        bad.append("the edit is made before index.bin is reloaded: an unwalked boot saves nothing")
    if "gal_sel_album = (int8_t)(sel == 0xFF ? 0 : sel);" not in body:
        bad.append("the selection does not follow its album through the re-sort")
    if "return gal_index_save() ? ESP_OK : ESP_FAIL;" not in body:
        bad.append("the edit is not saved through the worker's writer")
    lk = body.find("ix_lock();")
    if lk < 0 or lk > ed or body.find("ix_unlock();") < ed:
        bad.append("the edit runs outside the index lock")
    return bad


def ck_album_lints():
    bad = lint_album_engine(open(PHOTO_C).read())
    check(not bad, "gal8-3's engine half: " + "; ".join(bad[:3]))
    h = open(PHOTO_H).read()
    check("esp_err_t orb_photo_index_edit(int op, const char *a, const char *b);" in h
          and "esp_err_t orb_photo_crops_carry(int op, const char *from, const char *to, uint32_t wait_ms);" in h
          and "#define ORB_GAL_FREE_MIN (8ull * 1024 * 1024)" in h
          and "#define GAL_FREE_MIN      (8ull * 1024 * 1024)" in open(PHOTO_C).read(),
          "the routes' two seams and the one floor are in the header, the floor the pass's own")


def ck_pname(d):
    """Ruling 20: what a camera or a Windows copy names a photo is a photo."""
    def ok(b):
        b = b if isinstance(b, bytes) else b.encode("latin-1")
        return d.ask("pname %s" % (b.hex() or "-")).split(" ")[1] == "1"

    for nm in ("IMG 1.jpg", "IMG_1234 (1).jpg", "WhatsApp Image 2026-11-18 at 10.23.45 (1).jpeg",
               "Photo, the beach; #3 & mum's 50% [a] {b} ~!$+=@^`.jpg",
               " leading space.jpg", "a" * 51 + ".jpg", "IMG~1.JPG", "x"):
        check(ok(nm), "a photo name the rule must take: %r" % nm)
    for nm, why in (("", "empty"), (".hidden.jpg", "hidden"), ("._IMG_1.jpg", "AppleDouble"),
                    ("..", "the escape"), ("a/b.jpg", "a slash"), ("a\\b.jpg", "a backslash"),
                    ("a.jpg ", "a trailing space FatFs would snip"),
                    ("a.jpg.", "a trailing dot FatFs would snip"), ("a" * 52 + ".jpg", "56 bytes"),
                    ("caf\xe9.jpg", "a CP437/latin-1 high byte"), ("caf\xc3\xa9.jpg", "UTF-8"),
                    ("a\tb.jpg", "a tab"), ("a\x7fb.jpg", "DEL")):
        check(not ok(nm), "a name the rule must refuse (%s): %r" % (why, nm))
    for c in '\\:*?"<>|/':
        check(not ok("a%sb.jpg" % c), "FAT's forbidden %r is refused" % c)
    wrong = [c for c in range(1, 256) if ok(bytes([0x61, c, 0x61])) != pname_ref(bytes([0x61, c, 0x61]))]
    check(not wrong, "every byte inside a name agrees with the model: %s" % wrong[:6])
    wrong = [c for c in range(1, 256) if ok(bytes([c])) != pname_ref(bytes([c]))]
    check(not wrong, "every one-byte name agrees with the model: %s" % wrong[:6])
    wrong = [c for c in range(1, 256) if ok(bytes([0x61, c])) != pname_ref(bytes([0x61, c]))]
    check(not wrong, "every last byte agrees with the model: %s" % wrong[:6])


# ---------------------------------------------------------------------------------------
# The engine's source lints (gal1-3 Contract 6, design §10): cheap text checks over the
# shipped files, no compile. Where the fmt half pins the seam numerically, these pin it
# structurally: the door's purity, the lock's discipline, the tile's single lawful home.
# ---------------------------------------------------------------------------------------
PHOTO_C = P("main", "gallery", "orb_photo.c")
NET_C = P("main", "net", "orb_net.c")
NET_DIR = P("main", "net")
SHARED = "/* ---- shared world"


def shared_body(text):
    """Everything from the shared-world banner on: both worlds' code, past the fixture."""
    return text[text.index(SHARED):]


def func_ranges(text):
    """(start, end, name) per column-0 function definition, brace-matched, lines from 0."""
    lines = text.split("\n")
    out, name, start, depth = [], "?", 0, 0
    for i, l in enumerate(lines):
        if depth == 0 and name == "?" and re.match(r"^[A-Za-z_][\w \t\*]*\b(\w+)\s*\(", l) \
                and not l.startswith("#") and not l.startswith("typedef"):
            name, start = re.match(r"[\w \t\*]*?\b(\w+)\s*\(", l).group(1), i
        depth += l.count("{") - l.count("}")
        if depth < 0:
            depth = 0
        if depth == 0 and name != "?" and l.rstrip().endswith("}"):
            out.append((start, i, name))
            name = "?"
    return out


def lint_net_purity(net_c_text=None):
    """Contract 6: no JPEG-library token survives anywhere under main/net/."""
    bad = []
    for root, _, files in os.walk(NET_DIR):
        for f in sorted(files):
            if not f.endswith((".c", ".h")):
                continue
            path = os.path.join(root, f)
            text = net_c_text if f == "orb_net.c" and net_c_text is not None \
                else open(path).read()
            for i, ln in enumerate(text.split("\n"), 1):
                if re.search(r"tjpgd|esp_jpeg_enc|jpeg_enc_", ln):
                    bad.append("%s:%d" % (f, i))
    return bad


LOCK_CALL = re.compile(r"\b(?:orb_sd_lock\(\s*\)\s*;|card_hold\s*\(\s*\))")
UNLOCK_CALL = re.compile(r"\b(?:orb_sd_unlock\(\s*\)\s*;|card_release\s*\(\s*\))")
CARD_CALL = re.compile(r"\b(open|close|read|write|stat|unlink|rename|mkdir)\s*\(")
# The worker wraps the card in these two names (design §3's amendment is easier to hold to
# when the hold has a name). Their definitions are scanned as neither bracket nor card call.
CARD_WRAP = re.compile(r"^\s*(?:static\s+)?(?:bool|void)\s+card_(hold|release)\s*\(")
# Contract 6's other half, new with the worker: nothing that decodes or encodes a JPEG may sit
# between a hold and its release. A conversion is minutes of work; the card is one mutex.
CONV_CALL = re.compile(r"\borb_photo_convert\s*\(|\bjpeg_enc\b|\bjd_[a-z_]+\s*\(")
# gal2 §4's other half of the piece rhythm: a hold is held and given back, and the tick
# comes after the give-back — a yield between a lock and its unlock is the bug class the
# engine already refuses, and the plane branch may not import.
WAIT_CALL = re.compile(r"\bfx_yield\s*\(|\bvTaskDelay\s*\(|\bPB_YIELD\s*\(|\bgal_yield_page\s*\(")


def lint_locks(text):
    """Contract 6: every orb_sd_lock( has its orb_sd_unlock( within 20 lines and no loop
    header opens between them — the writer's piece loop excepted, whose body's first
    statement is the very write the hold covers (or which re-holds per piece); every card
    call sits inside one hold; no unlock stands unowned."""
    body = shared_body(text)
    base = text[:text.index(SHARED)].count("\n")
    lines = body.split("\n")
    ranges = func_ranges(body)

    def fn_of(i):
        return next((n for a, b, n in ranges if a <= i <= b), "?")

    locks, bad = [], []
    i = 0
    while i < len(lines):
        if CARD_WRAP.search(lines[i]):
            i += 1
            continue
        if LOCK_CALL.search(lines[i]):
            end, twice = None, False
            for j in range(i, min(i + 21, len(lines))):
                if UNLOCK_CALL.search(lines[j]):
                    end = j
                    break
                if j != i and LOCK_CALL.search(lines[j]):
                    twice = True
                    break
            if end is None:
                bad.append("line %d: a hold with no unlock within 20 lines%s"
                           % (base + i + 1, ", or a second lock before it" if twice else ""))
                i += 1
                continue
            locks.append((i, end))
            if CONV_CALL.search("\n".join(lines[i:end + 1])):
                bad.append("line %d: a conversion reached inside a hold" % (base + i + 1))
            if WAIT_CALL.search("\n".join(lines[i:end + 1])):
                bad.append("line %d: a yield sits between a hold and its release (ruling 15)"
                           % (base + i + 1))
            if end != i:
                for k in range(i + 1, end):
                    g = lines[k]
                    if re.match(r"\s*(for|while)\s*\(", g) or re.search(r"\bdo\b", g):
                        if "ORB_GAL_WALK_BATCH" in g:
                            continue      # §3's amendment: a walk batch, bounded by its name
                        if fn_of(i) == "pb_write":
                            inner = any(LOCK_CALL.search(x) for x in lines[k + 1:end])
                            first = next((x for x in lines[k + 1:end]
                                          if x.strip() and x.strip() not in ("{",)), "")
                            if inner or re.search(r"\b(write|read)\s*\(", first):
                                continue
                        bad.append("line %d: a loop opens inside a hold (%s)"
                                   % (base + k + 1, fn_of(i)))
            i = end + 1
            continue
        if UNLOCK_CALL.search(lines[i]) and not any(a <= i <= b for a, b in locks):
            bad.append("line %d: an orb_sd_unlock no hold owns" % (base + i + 1))
        if CARD_WRAP.search(lines[i]):
            i += 1
            continue
        i += 1
    for i, g in enumerate(lines):
        if CARD_WRAP.search(g):
            continue
        if CARD_CALL.search(g) and not LOCK_CALL.search(g) \
                and not any(a <= i <= b for a, b in locks):
            bad.append("line %d: a card call outside its hold" % (base + i + 1))
    return bad


def worker_holds(text):
    """(start, end) line numbers, in the shared body's numbering, for each of the worker's
    card_hold()..card_release() brackets."""
    lines = shared_body(text).split("\n")
    out, i = [], 0
    while i < len(lines):
        if re.search(r"\bcard_hold\s*\(\s*\)", lines[i]):
            j = i
            while j < len(lines) and not re.search(r"\bcard_release\s*\(\s*\)", lines[j]):
                j += 1
            out.append((i, min(j, len(lines) - 1)))
            i = j + 1
        else:
            i += 1
    return out


def lint_walk_holds(text):
    """Design §3's amendment, at the one place the line-based lint cannot see it: a hold that
    reads the directory is a batch bounded by ORB_GAL_WALK_BATCH, it does nothing else while it
    holds the card, and it reaches no second lock. The DIR stream keeps its place between the
    holds — that is readdir's own contract, and the reason a batch is a name filter and nothing
    else. That a conversion never reaches a hold is Contract 6, and lint_locks says that too.
    The last rule runs the other way: nothing that touches the FATFS directory or stats a file
    does it outside a hold, because the DIR stream is not thread-safe."""
    bad = []
    base = text[:text.index(SHARED)].count("\n")
    lines = shared_body(text).split("\n")
    for s, e in worker_holds(text):
        seg = lines[s:e + 1]
        if not any("readdir" in g for g in seg):
            continue
        where = base + s + 1
        joined = "\n".join(seg)
        if not any("ORB_GAL_WALK_BATCH" in g for g in seg):
            bad.append("line %d: a hold that reads the directory names no batch bound" % where)
        if re.search(r"\b(?:fopen|stat|lseek|unlink|mkdir|write)\s*\(", joined):
            bad.append("line %d: file I/O inside a walk hold" % where)
        if re.search(r"\b(?:orb_photo_convert|jpeg_enc|jd_[a-z_]+|pb_[a-z_]+)\s*\(", joined):
            bad.append("line %d: a conversion or the engine inside a walk hold" % where)
        if re.search(r"\b(?:xQueueSend|sem_wait|xTaskNotifyWait)\s*\(", joined):
            bad.append("line %d: a second wait inside a walk hold" % where)
        if sum(g.count("readdir") for g in seg) > 2:
            bad.append("line %d: one hold reads the directory from more than one place" % where)
    brackets = worker_holds(text)
    wstart = 0
    for i, g in enumerate(lines):
        if g.startswith("#ifndef ORB_PHOTO_HOST_TEST"):
            wstart = i
            break
    for i, g in enumerate(lines):
        if i < wstart:
            continue                       # the engine's own stat sits before any hold, by §5
        if re.search(r"\b(?:opendir|readdir|closedir|stat)\s*\(", g) \
                and not any(a <= i <= b for a, b in brackets):
            bad.append("line %d: a directory call or a stat outside every card hold"
                       % (base + i + 1))
    return bad


def lint_walk_albums(text):
    """gal7-2 ruling 25 as text: every entry the walk hands the merge carries the id of
    the album that owns it — the root's path stamps 0, the descent's stamps its
    folder's slot — and the descent is one level deep, a loop: neither walk function
    ever calls itself."""
    bad = []
    if text.count("ents[n].album = 0;") != 1:
        bad.append("the walk's root entries have lost their zero stamp")
    if text.count("ents[*n].album = (uint8_t)id;") != 1:
        bad.append("the descent's entries have lost their folder's stamp")
    for fn, want in (("gal_walk_photos", 2), ("gal_walk_one_folder", 2)):
        if len(re.findall(re.escape(fn) + r"\s*\(", text)) != want:
            bad.append(fn + " is not one definition and one call: the descent grew recursion")
    return bad


def lint_tile(text):
    """Ruling 15 as text: the tile is lent only inside the reader's refill, every lend is
    returned within the same hold's lines, and neither call ever appears in the writer."""
    body = shared_body(text)
    base = text[:text.index(SHARED)].count("\n")
    lines = body.split("\n")
    ranges = func_ranges(body)
    bad = []
    for i, g in enumerate(lines):
        if "display_tile_lend(" in g:
            fn = next((n for a, b, n in ranges if a <= i <= b), "?")
            if fn != "pb_in":
                bad.append("line %d: display_tile_lend lives in %s, not the reader"
                           % (base + i + 1, fn))
            if not any("display_tile_return(" in x for x in lines[i + 1:i + 9]):
                bad.append("line %d: a lent tile with no return in sight" % (base + i + 1))
    return bad


def lint_pieces(text):
    """Ruling 15, read off the worker's own reader: a piece is at most 32 KB, one hold covers
    one piece and nothing else, the open and the close are holds of their own, and the reader
    yields between pieces. A hold that spans two pieces is lint_locks' business: it is a loop
    opened inside a hold, which is the same rule wearing a different hat."""
    bad = []
    m = re.search(r"#define\s+GAL_READ_PIECE\s+(\d+)", text)
    if m is None:
        return ["the worker's reader names no piece bound"]
    n = int(m.group(1))
    if n > 32768 or n & (n - 1):
        bad.append("a read piece of %d bytes is past ruling 15's one 32 KB piece" % n)
    fn = re.search(r"static uint8_t \*gal_read_file\(const char \*leaf[\s\S]*?\n\}", text)
    if fn is None:
        return ["gal_read_file is where this lint looks"]
    body = fn.group(0)
    if "GAL_READ_PIECE" not in body:
        bad.append("the reader's ask does not name its bound")
    if body.count("card_hold()") != 3 or body.count("card_release()") != 3:
        bad.append("the reader holds %d times: open, one piece, close is three"
                   % body.count("card_hold()"))
    if "taskYIELD" not in body:
        bad.append("a reader of more than one piece never yields between them")
    if "fstat" not in body:
        bad.append("the size a piece read plans around is the one fstat answered")
    if re.search(r"\bstat\s*\(", body):
        bad.append("the reader stats by name, which is a second file the card may have moved")
    if "r != ask" not in body or "got != want" not in body:
        bad.append("a short read, or a size that moved, is not the refusal it must be")
    return bad


def lint_worker_crops(text):
    """Design §3's other half, over the shipped text: the crops.json document is parsed once a
    pass into a table, not once a row, and the table is PSRAM, freed where the pass keeps it.
    Step 2 adds the lock the pass takes around that read, and the routes read the same document
    through the same one reader."""
    bad = []
    wstart = text.index("#ifndef ORB_PHOTO_HOST_TEST")
    body = text[wstart:]
    half = re.search(r"static gal_crop_ent_t \*gal_crops_read\(int \*n_out, int room\)"
                     r"\n\{[\s\S]*?\n\}", body)
    if half is None:
        return ["gal_crops_read is where this lint looks"]
    if "gal_crop_json_find" in body:
        bad.append("the worker reads crops.json with the finder again: once a row is minutes")
    if "gal_crops_parse" not in half.group(0) or body.count("gal_crops_parse") != 1:
        bad.append("the document is not parsed in one place")
    if re.search(r"const int want = gal_crops_count\(\(const char \*\)raw, n\);", half.group(0)) is None:
        bad.append("the table is not sized by the count first: the allocation is a guess")
    if "ORB_GAL_CROPS_MAX" not in body:
        bad.append("the crops.json cap is not the format's own ORB_GAL_CROPS_MAX")
    if "gal_crops_lookup" not in body:
        bad.append("a row is not looked up in the table")
    load = re.search(r"static void gal_crops_load\(void\)\n\{[\s\S]*?\n\}", body)
    if load is None:
        return bad + ["gal_crops_load is where this lint looks"]
    if "gal_crops_take(GAL_CROPS_FOREVER)" not in load.group(0):
        bad.append("the pass loads the table with no crops lock on it: a save can land mid-read")
    if load.group(0).count("gal_crops_give()") != 1:
        bad.append("the pass's crops lock is not given back exactly once")
    if "gal_crops_read" not in load.group(0):
        bad.append("the pass reads the document somewhere other than where everybody does")
    echo = re.search(r"static bool gal_crop_echo\(const char \*name[\s\S]*?\n\}", body)
    if echo is None:
        return bad + ["gal_crop_echo is where this lint looks"]
    if "gal_crops_tried" not in echo.group(0):
        bad.append("the load is not kept to once a pass: the table is being re-read per row")
    if "gal_crops_load" not in echo.group(0):
        bad.append("the finder's answer does not come from the table")
    if "gal_crops_logged_gen != gal_served_gen" not in half.group(0):
        bad.append("the refusal is not kept to one a mount: a junk crops.json would be said "
                   "every pass")
    if body.count("gal_crops_free()") < 4:
        bad.append("the table is freed in fewer than four places: pass start, mount, "
                   "orb_photo_free, and the owner switch (§71)")
    sw = re.search(r"static void gal_tree_ram_free\(void\)\n\{[\s\S]*?\n\}", body)
    if sw is None or "gal_crops_free()" not in sw.group(0):
        bad.append("an owner switch keeps the old tree's crops table (§71)")
    return bad


def lint_worker_ram(text):
    """Ruling 13 over the worker's own half: no new static buffer in internal RAM. A file-scope
    static array whose own bounds reach 256 bytes is a buffer; the pending-state flags are not."""
    bad = []
    wstart = text.index("#ifndef ORB_PHOTO_HOST_TEST")
    body = text[wstart:]
    base = text[:wstart].count("\n")
    defines = dict((m.group(1), int(m.group(2), 0))
                   for m in re.finditer(r"#define\s+(\w+)\s+\(?(?:(\d+)u?)\)?[\s/]", text))
    for i, g in enumerate(body.split("\n")):
        m = re.match(r"\s*static\s+(?!const)[\w \t\*]+\s+(\w+)\s*\[([^\]]+)\]", g)
        if m is None or "EXT_RAM_BSS_ATTR" in g:
            continue
        n = 1
        for tok in re.split(r"\]\s*\[", m.group(2)):
            tok = tok.strip()
            if tok.isdigit():
                n *= int(tok)
            elif re.fullmatch(r"\w+", tok) and tok in defines:
                n *= defines[tok]
            else:
                n = 0
                break
        if n >= 256:
            bad.append("line %d: a %d-byte static array in the worker's half, and no PSRAM on it"
                       % (base + i + 1, n * 8))
    return bad


# ---- the hush, the crops lock and the request slot (gal3 design §4): four more lints over the
# same shipped text. The state a route and the worker argue over has one home, the two locks
# have one order, the writer has one piece size, and a job's slot is free before the pass that
# may take a minute. Each rule below is a mutant at the bottom of this file.

HUSH_FN = ("orb_photo_quiesce", "orb_photo_resume", "gal_conv_begin", "gal_conv_end",
           "gal_pass", "gal_hush_all_live")


def code_lines(text):
    """(line, code) for every line of the shipped .c with its comments stripped: the block
    comments' own voice names these flags, so a naive lint would lint the prose. Continuation
    lines, definitions and #defines are dropped with them."""
    out = []
    for i, g in enumerate(text.split("\n"), 1):
        s = g.strip()
        if s.startswith("*") or s.startswith("/*"):
            continue                                  # a comment's own line
        code = re.sub(r"/\*.*?\*/", "", s)
        code = re.sub(r"//.*$", "", code).strip()
        if not code or re.search(r"\bstatic\b", code) or code.startswith("#define"):
            continue                                  # the state itself, not a use of it
        out.append((i, code))
    return out


def cfunc(text, name):
    """(first_line, body_text) for the C function `name` in the shipped .c — signature line, then
    the brace on its own line, which is how this file is written — or (None, None). Comments and
    other functions' bodies never match: the signature has to start the line."""
    lines = text.split("\n")
    sig = re.compile(r"^(?:static\s+|inline\s+)*[A-Za-z_][\w \t\*]*\b%s\s*\([^;{]*\)\s*\{?\s*$"
                     % re.escape(name))
    for i, s in enumerate(lines):
        if s[:1] in (" ", "\t", "/", "*", "#"):
            continue
        if not sig.match(s):
            continue
        j = i + 1
        while j < len(lines) and lines[j].strip() == "":
            j += 1
        opened = s.rstrip().endswith("{")
        if not opened and (j >= len(lines) or lines[j].strip() != "{"):
            continue
        depth, k = 0, i
        while k < len(lines):
            depth += lines[k].count("{") - lines[k].count("}")
            if depth <= 0 and k > i and "}" in lines[k]:
                break
            k += 1
        return i + 1, "\n".join(lines[i:k + 1])
    return None, None


def lint_hush_locks(text):
    """Design §4's rule about the mutex, in the four shapes a card sitting in a drawer cannot
    disprove. (a) Every wait inside the hush functions happens with the mutex already back: held
    across a delay it starves the worker out of its own file, because the worker's last write is
    the ix_unlock() a quiesce waits for, and that is a deadlock no timeout unwinds — the quiesce's
    own take is timed, so it expires and the name never clears. (b) The conversion path tests both
    halves of a hush, the card-wide word and this row's name; a check that is gone is a conversion
    that runs on through the route that asked to be alone. (c) The one flag the reader loads with
    no mutex is written only inside a lock section. (d) A hush read comes with its deadline, since
    held with no lapse is held for ever."""
    bad = []
    for fnm in HUSH_FN:
        at, body = cfunc(text, fnm)
        if body is None:
            bad.append("no %s() in this file" % fnm)
            continue
        if not any(re.search(r"\b(ix|gal_ix)_\w+\s*\(", code) for _, code in code_lines(body)):
            bad.append("%s(): takes no mutex at all, so nothing about it is atomic" % fnm)
            continue
        held = False
        for no, code in code_lines(body):
            tk = re.search(r"\bix_lock\s*\(|\bgal_ix_lock\s*\(", code)
            rl = re.search(r"\bix_unlock\s*\(", code)
            if tk and rl:                       # taken and given back in one if-condition
                continue
            if rl and code.lstrip().startswith("if") \
                    and not re.search(r"if\s*\(\s*!\s*(?:gal_)?ix_lock", code):
                continue                        # guarded unlock: the path past it still holds
            if tk:
                held = True
            elif rl:
                held = False
            elif held and (re.search(r"\bvTaskDelay\s*\(", code) or "card_hold" in code
                           or re.search(r"\borb_sd_(lock|unlock)\s*\(", code)):
                bad.append("%s(): line %d waits with the mutex still held — starve the worker, "
                           "deadlock the hush" % (fnm, at + no - 1))
        if held:
            bad.append("%s(): returns with the mutex still held" % fnm)

    for fnm, calls in (("gal_pass_run", ("gal_hush_all_live(", "gal_conv_begin(")),
                       ("gal_pass_one", ("gal_conv_begin(",))):
        _, body = cfunc(text, fnm)
        if body is None:
            bad.append("no %s() in this file" % fnm)
            continue
        for call in calls:
            why = ("whether the whole card is hushed" if "hush_all" in call
                   else "whether this row is the name held")
            if call not in body:
                bad.append("%s() never asks %s: a conversion that runs straight through the "
                           "hush (%s)" % (fnm, call, why))

    held = False
    for i, code in code_lines(text):
        if re.search(r"\b(?:gal_)?ix_lock\s*\(", code) and ";" in code:
            held = True                                  # timed or bare, it was taken
        if re.search(r"\bix_unlock\s*\(", code) and ";" in code:
            held = False
        if re.search(r"\bgal_conv_abort\s*=[^=]", code) and not held:
            bad.append("line %d: gal_conv_abort written outside a lock section, and the reader "
                       "loads it with nothing to stand behind" % i)
        if re.search(r"\bgal_hush_on\b", code) and not re.search(r"\bgal_hush_on\s*=", code) \
                and "gal_hush_until_us" not in code and "static" not in code:
            bad.append("line %d: a hush read with no lapse beside it: held with no deadline is "
                       "held for ever" % i)
    return bad


def lint_hush_ram(text):
    """Ruling 13 at the one place it is easiest to break by accident: the two held names are
    PSRAM. A plain char[56] at file scope is nothing the 256-byte array lint would see, and two
    of them in internal RAM is two more blocks the dial's DMA cannot have. The rest of the state
    stays what §4 says it is: scalars."""
    bad = []
    lines = text.split("\n")
    for nm in ("gal_hush_name", "gal_conv_name"):
        first = next((g for g in lines if re.search(r"\b%s\s*\[" % nm, g)), None)
        if first is None or "EXT_RAM_BSS_ATTR" not in first:
            bad.append("%s is not declared EXT_RAM_BSS_ATTR" % nm)
    for nm in ("gal_hush_on", "gal_hush_all", "gal_hush_until_us", "gal_in_pass",
               "gal_crops_busy", "gal_conv_abort"):
        if next((g for g in lines if re.search(r"\bstatic\b[^\n;]*\b%s\s*\[" % nm, g)),
                None) is not None:
            bad.append("%s is an array, and §4's whole claim is that it is a scalar" % nm)
    return bad


def lint_lock_order(text):
    """Design §4's one rule about the two locks: crops first, card pieces inside. A take of the
    crops lock between a card hold and its release is the other order, and it is a deadlock
    waiting for two tasks that each already hold half of it."""
    bad = []
    held, held_at = False, 0
    for i, raw in enumerate(text.split("\n"), 1):
        s = raw.strip()
        if s.startswith("*") or s.startswith("/*") or CARD_WRAP.search(raw) \
                or re.search(r"\bstatic\b", s):
            continue                                  # prose, and the hold's own definitions
        code = re.sub(r"/\*.*?\*/", "", s)
        if re.search(r"\bgal_crops_(take|give)\s*\(", code) and held:
            bad.append("line %d: the crops lock reached for from inside a card hold (opened at "
                       "%d)" % (i, held_at))
        if LOCK_CALL.search(code):
            held, held_at = True, i
        if UNLOCK_CALL.search(code):
            held = False
    return bad


def lint_crop_writer(text):
    """Design §4's writer, read off the text: the crops lock on both sides of it, the document
    through the reader that knows its pieces, one GAL_WRITE_PIECE per hold with the write noted
    before each, the temp in the routes' own directory, the unlink and the rename in one final
    hold, and the allocations given back. 32 KB is ruling 15's number; the hold that lands a
    file is the one that removed the file it replaces, because FAT's rename does not replace."""
    bad = []
    fn = re.search(r"static esp_err_t gal_crops_change\([^)]*\)\s*\{[\s\S]*?\n\}", text)
    if fn is None:
        return ["gal_crops_change (orb_photo_crop_save's body since gal8-3) is where this lint looks"]
    if ("    return gal_crops_change(name, crop, 0, NULL, wait_ms);" not in text
            or "    return gal_crops_change(from, NULL, op, to, wait_ms);" not in text):
        bad.append("the save and the carry are no longer the one writer's two doors")
    body = fn.group(0)
    m = re.search(r"#define\s+GAL_WRITE_PIECE\s+(\d+)", text)
    if m is None:
        bad.append("the writer names no piece bound")
    else:
        n = int(m.group(1))
        if n > 32768 or n & (n - 1):
            bad.append("a write piece of %d bytes is past ruling 15's one 32 KB piece" % n)
        if "GAL_WRITE_PIECE" not in body:
            bad.append("the writer's ask does not name its bound")
    if "gal_crops_take(" not in body:
        bad.append("crops.json is written with no crops lock: the worker reads it mid-pass")
    if body.count("gal_crops_give()") < 1:
        bad.append("the crops lock is never given back: every caller after this one times out")
    if "gal_crops_read(" not in body:
        bad.append("the document is not read by the reader that knows its pieces")
    for want, why in (("gal_crops_put(", "one row is changed in the table"),
                      ("gal_crops_emit(", "the table comes back out as the canonical document"),
                      ("gal_dir_up", "the temp rides in the owner's own staging folder"),
                      ("gal_crops_lookup(", "clearing a name with no row asks before it writes")):
        if want not in body:
            bad.append("the writer does not " + why)
    bl = body.split("\n")
    wpos = [j for j, l in enumerate(bl) if re.search(r"\bwrite\s*\(", l)]
    npos = [j for j, l in enumerate(bl) if "orb_sd_note_write()" in l]
    if not npos or (wpos and min(npos) > min(wpos)):
        bad.append("the note comes after the write, and the pass's gate opened for nothing")
    if "orb_sd_lock();" not in body or re.search(r"unlink\(target\)[,;]\s*.*?rename\(tmp, target\)",
                                                 body) is None:
        bad.append("the close, the unlink and the rename are not one hold")
    if body.count("heap_caps_free(") < 2:
        bad.append("the writer keeps an allocation: the table and the document both go back")
    return bad


def lint_owner_epoch(text):
    """§71.5: a pass started under one owner publishes nothing into another's index — the
    epoch is re-read before the index load's unpack, before the merge, and before the save."""
    bad = []
    fn = re.search(r"static bool gal_pass_run\(const char \*only\)\n\{[\s\S]*?\n\}", text)
    if fn is None:
        return ["gal_pass_run is where this lint looks"]
    body = fn.group(0)
    e0 = body.find("const uint32_t e0 = gal_epoch_now();")
    load = body.find("gal_index_load(&migrated, e0)")
    guard = body.find("if (gal_epoch != e0) {")
    merge = body.find("moved = gal_merge(&gal_ix, &w, &pr) != 0;")
    save_g = body.find("if (gal_epoch_now() != e0) return true;              /* §71: never save")
    save = body.find("if (moved && !gal_index_save()) moved = false;")
    if e0 < 0 or load < e0:
        bad.append("the pass does not capture the epoch before it loads the index")
    if guard < 0 or merge < 0 or not guard < merge:
        bad.append("the merge publishes rows without re-reading the epoch under the lock")
    if save_g < 0 or save < 0 or not save_g < save:
        bad.append("the save can write a switched index over the old tree's file")
    ld = re.search(r"static bool gal_index_load\(bool \*upgraded_out, uint32_t epoch\)[\s\S]*?\n\}", text)
    if ld is None or "if (gal_epoch != epoch) {" not in ld.group(0) or \
            ld.group(0).find("if (gal_epoch != epoch) {") > ld.group(0).find("gal_index_unpack(raw, n, &gal_ix"):
        bad.append("the index load unpacks a tree's file over a switched index")
    tal = body.find("const bool same = gal_epoch == e0;")
    tal_w = body.find("        if (same) {\n            gal_walk_folders = wfld;")
    if tal < 0 or tal_w < 0 or not tal < tal_w:
        bad.append("the walk's tallies are published without re-reading the epoch")
    ie = re.search(r"esp_err_t orb_photo_index_edit\(int op[^\n]*\n\{[\s\S]*?\n\}", text)
    if ie is None or "if (gal_epoch_now() != e0) return ESP_ERR_INVALID_STATE;" not in ie.group(0) \
            or ie.group(0).find("if (gal_epoch_now() != e0) return ESP_ERR_INVALID_STATE;") > \
            ie.group(0).find("return gal_index_save() ? ESP_OK : ESP_FAIL;"):
        bad.append("the album edit saves an index a switch emptied under it")
    ps = re.search(r"static void gal_plane_serve\(uint8_t slot, uint32_t seq\)\n\{[\s\S]*?\n\}", text)
    if ps is None:
        bad.append("gal_plane_serve is where the plane half of this lint looks")
    else:
        pb = ps.group(0)
        rd = pb.find("fail = gal_plane_read(slot, seq, false, plane")
        rc = pb.find("if (gal_epoch_now() != ep_ask) {")
        fl = pb.find("if (stale && !gone) {")
        if rd < 0 or rc < 0 or fl < 0 or not rd < rc < fl:
            bad.append("a plane read the owner moved under is answered, or flips the new tree's row")
    tm = re.search(r"static void gal_timer_cb\(void \*arg\)\n\{[\s\S]*?\n\}", text)
    if tm is None or "if (owned) gal_job(GAL_JOB_ALL, 0);" not in tm.group(0):
        bad.append("the re-walk timer posts a pass with no owner")
    for lit in ('"/Photos', "apps/gallery", '"gallery"'):
        if lit in text:
            bad.append("the engine still names %s (§71.8: no migration, no fixed tree)" % lit)
    return bad


def lint_slot_order(text):
    """Design §4's slot rule, in the two text orders it comes down to: the worker gives a ONE
    job's slot back BEFORE it calls gal_pass(), so a re-crop asked for while a conversion is
    running is a new job rather than a collapse into the one in flight; and the pass wrapper
    marks itself running before its body and clears the mark only after, so a quiesce can never
    read an idle worker out of a pass that is running."""
    bad = []
    w = re.search(r"static void gal_worker\(void \*arg\)\n\{[\s\S]*?\n\}", text)
    if w is None:
        return bad + ["gal_worker is where the first half of this lint looks"]
    body = w.group(0)
    free = re.search(r"gal_pending_state\[[^\]]*\]\s*=\s*0\s*;", body)
    call = body.find("gal_pass(")
    if call < 0:
        bad.append("the worker never runs a pass")
    elif free is None:
        bad.append("the worker never frees a pending slot: every ask is a duplicate for ever")
    elif free.start() > call:
        bad.append("the slot is freed after gal_pass(): a re-crop during a conversion is lost")
    p = re.search(r"static bool gal_pass\(const char \*only\)\n\{[\s\S]*?\n\}", text)
    if p is None:
        return bad + ["the pass wrapper is where the second half looks"]
    pbody = p.group(0)
    on = re.search(r"gal_in_pass\s*=\s*true\s*;", pbody)
    off = re.search(r"gal_in_pass\s*=\s*false\s*;", pbody)
    run = pbody.find("gal_pass_run(")
    if not on or not off or run < 0:
        bad.append("the pass does not mark itself running around its own body")
    elif not (on.start() < run < off.start()):
        bad.append("gal_in_pass is cleared before the pass body: a quiesce reads an idle worker")
    return bad


def ck_worker_lints():
    """The worker's shape, pinned the way this repo pins shape: regex over the shipped text.
    What the runtime shows — a task, a queue, a pass that takes a minute over two hundred photos
    — has its hardware half in the design's §11; what the text can prove is that the walk is
    batched, that the task is static, that the source is registered as §6 promises, and that
    §6's surface is the one the design names."""
    src = open(PHOTO_C).read()
    hdr = open(P("main", "gallery", "orb_photo.h")).read()
    for b in lint_walk_holds(src):
        check(False, "walk lint: " + b)
    for b in lint_pieces(src):
        check(False, "piece lint: " + b)
    for b in lint_worker_crops(src):
        check(False, "crops lint: " + b)
    for b in lint_worker_ram(src):
        check(False, "ram lint: " + b)
    # gal8: a row made outside the walk (an upload's request) files itself under its path's
    # album — the record it reuses kept the last album it held, so it must be written
    rn = re.search(r"static gal_row_t \*gal_row_new\([^)]*\)\s*\{(.*?)\n\}", src, re.S)
    check(rn is not None and re.search(r"r->album\s*=\s*gal_path_album_slot\(\s*ix\s*,\s*name\s*\)",
                                       rn.group(1)) is not None,
          "gal_row_new files a new row under its path's album (gal_path_album_slot)")
    for b in lint_hush_locks(src):
        check(False, "hush lint: " + b)
    for b in lint_hush_ram(src):
        check(False, "hush ram lint: " + b)
    for b in lint_lock_order(src):
        check(False, "lock order lint: " + b)
    for b in lint_crop_writer(src):
        check(False, "crop writer lint: " + b)
    for b in lint_slot_order(src):
        check(False, "slot order lint: " + b)
    for b in lint_owner_epoch(src):
        check(False, "owner epoch lint: " + b)
    check(re.search(r"#define\s+GAL_READ_PIECE\s+32768\b", src) is not None,
          "worker: the reader's piece is ruling 15's 32 KB, by name")
    check(re.search(r"gal_crops_lookup\(gal_crops, gal_crops_n", src) is not None,
          "worker: a row's crop is a binary search, not a scan (design §3)")
    check(re.search(r"\breaddir\s*\(", src) is not None and src.count("card_hold()") >= 6,
          "worker: the walk is written in bounded card holds")
    check(re.search(r"#define\s+ORB_GAL_WALK_BATCH\s+64", hdr) is not None,
          "worker: the batch is the pinned 64 entries (design §3's amendment)")
    check(re.search(r"StackType_t\s*\*\s*stack\s*=\s*heap_caps_malloc\s*\(\s*"
                    r"GAL_TASK_STACK,\s*MALLOC_CAP_SPIRAM", src) is not None,
          "worker: the task's stack names MALLOC_CAP_SPIRAM at its allocation (§3, binding)")
    check(re.search(r"xTaskCreateStatic", src) is not None,
          "worker: the task is created from static memory, not the heap")
    check(len(re.findall(r"\borb_sd_note_write\s*\(\s*\)\s*;", src)) >= 2,
          "worker: every card move of a pass is noted to orb_sd (contract 5)")
    check(re.search(r"esp_timer_create", src) is not None,
          "worker: an esp_timer keeps the rescan period (§3's wake (v))")
    check(re.search(r"orb_sd_mount_gen\s*\(", src) is not None,
          "worker: a remount is seen as a new generation (§3's wake (ii))")
    check(re.search(r"orb_sd_write_idle_ms\s*\(", src) is not None,
          "worker: the pass gate reads the settle window from orb_sd (§3, contract 3)")
    check(re.search(r"orb_sd_ensure_store_dirs\s*\(", src) is not None,
          "worker: a pass makes the store's directories before it reads them (§4.1)")
    # §71: the engine registers no orb_files source by an app's name, and its folders come only
    # from the per-app tree builder; no fixed originals or staging folder is spelled anywhere.
    check(re.search(r'orb_files_register\s*\(', src) is None,
          "worker: no orb_files source is registered by app name (§71.1)")
    check(re.search(r'#define\s+GAL_PHOTOS\b|#define\s+GAL_UP\b', src) is None,
          "worker: no fixed originals or staging folder macro survives (§71.2)")
    check(re.search(r'static bool gal_dirs_set\(const char \*slug\)[\s\S]{0,900}?'
                    r'orb_photo_tree_dir\(gal_dir_orig[\s\S]{0,200}?ORB_PHOTO_TREE_ORIGINALS[\s\S]{0,300}?'
                    r'ORB_PHOTO_TREE_CACHED[\s\S]{0,300}?ORB_PHOTO_TREE_STAGING', src) is not None,
          "worker: the three folders come from the owner's slug through the tree builder (§71.2)")
    for sig in (r"esp_err_t\s+orb_photo_start\s*\(\s*void\s*\)",
                r"esp_err_t\s+orb_photo_request\s*\(\s*const char\s*\*name\s*\)",
                r"void\s+orb_photo_invalidate\s*\(\s*void\s*\)",
                r"uint32_t\s+orb_photo_gen\s*\(\s*void\s*\)",
                r"int\s+orb_photo_rows\s*\(\s*orb_photo_row_t\s+\*out,\s*int\s+cap\s*\)",
                r"bool\s+orb_photo_row_by_name\s*\(\s*const char\s+\*name\s*,",
                r"bool\s+orb_photo_canon_name\s*\(\s*const char\s+\*name,\s*char\s+out\s*"
                r"\[\s*ORB_GAL_NAME_MAX\s*\]\s*\)",
                r"bool\s+orb_photo_cache_path\s*\(\s*const char\s*\*slug,\s*const char\s+key\[",
                r"bool\s+orb_photo_use\s*\(\s*const char\s*\*slug\s*\)",
                r"void\s+orb_photo_forget\s*\(\s*const char\s*\*slug\s*\)",
                r"esp_err_t\s+orb_photo_claim\s*\(\s*const char\s*\*slug\s*\)",
                r"void\s+orb_photo_unclaim\s*\(\s*void\s*\)",
                r"esp_err_t\s+orb_photo_crop_save\s*\(\s*const char\s*\*name,\s*const gal_crop_t"
                r"\s*\*crop,\s*uint32_t\s+wait_ms\s*\)",
                r"int\s+orb_photo_crops_load\s*\(\s*gal_crop_ent_t\s+\*\*out,\s*uint32_t"
                r"\s+wait_ms\s*\)",
                r"esp_err_t\s+orb_photo_quiesce\s*\(\s*const char\s*\*name,\s*uint32_t"
                r"\s+wait_ms\s*\)",
                r"void\s+orb_photo_resume\s*\(\s*void\s*\)"):
        check(re.search(sig, hdr) is not None, "api: design §4 declares %s" % sig[:40])
    check(re.search(r"#define\s+ORB_GAL_HUSH_MS\s+15000\b", hdr) is not None,
          "api: the hold's lapse is the design's 15 s, by name")
    check(re.search(r"const char\s*\*\s*orb_photo_(photos|up|cache)_dir\s*\(", hdr) is None,
          "api: no fixed-folder getter survives (§71.3: a route builds from its own slug)")
    check(re.search(r"void orb_photo_ensure_dirs\(const char \*slug\)[\s\S]{0,700}?"
                    r"ORB_PHOTO_TREE_STAGING[\s\S]{0,300}?mkdir\(up, 0777\);", src) is not None,
          "worker: ensure_dirs makes the app's staging folder too (a route may run first)")


def ck_worker_boot():
    """The ladder's rung (design §3's first paragraph): the gallery starts with the rest of the
    SD stack, behind the same switch, and a start that is refused leaves a log line rather than a
    dial that silently never has a thumbnail."""
    src = open(P("main", "main.c")).read()
    CALL = "= orb_photo_start();"
    check(src.count(CALL) == 1, "boot: exactly one start call")
    i = src.index(CALL)
    check("orb_app_scan_init" in src[:i],
          "boot: the worker starts after the orb_files stack it registers with")
    guard = src.rfind("#if", 0, i)
    check(guard != -1 and "#endif" not in src[guard:i]
          and "CONFIG_ORB_SD_ENABLE" in src[guard:guard + 40],
          "boot: and only where the SD stack is built at all")
    near = src[max(0, i - 200):i + 500]
    check("!= ESP_OK" in near and "ESP_LOG" in near,
          "boot: a refused start is checked and logged, not swallowed")
    check(re.search(r'#include\s+"orb_photo\.h"', src) is not None,
          "boot: main.c includes the worker's header")
    line = src[:i].count("\n") + 1
    scan_line = src[:src.index("orb_app_scan_init(")].count("\n") + 1
    boot_line = src[:src.index("if (files_boot && orb_usb_ms")].count("\n") + 1
    check(scan_line < line < boot_line,
          "boot: the start sits in app_main's SD block, after the file stack it registers "
          "with and before the USB boot modes (plan's ladder), got line %d" % line)


def ck_worker_gates(d, ed):
    """Design §3's pass gate, §7's per-file gate, §6's generation and §4.4's protection of the
    index against a walk that could not see: the worker's four yes-or-no decisions, out of the
    task and where a mutation can reach them. The task's own half — the queue, the walk, the
    timer, the park — is the hardware story of the design's §11."""
    def ask(cmd):
        return ed.ask(cmd).split(" ")

    def gate(m, u, s, idle):
        return ask("fxgate %d %d %d %d" % (m, u, s, idle))[1]

    check(gate(1, 0, 0, 1000) == "1",
          "gate: mounted, nobody else's, a second since the last write: the pass runs")
    check(gate(0, 0, 0, 60000) == "0", "gate: no card, no pass (design §3's first condition)")
    check(gate(1, 1, 0, 60000) == "0", "gate: MSC owns the card: the pass stands aside (§3)")
    check(gate(1, 0, 1, 60000) == "0", "gate: a share has the directory open: it stands aside (§3)")
    check(gate(1, 0, 0, 999) == "0", "gate: 999 ms is still the tail of an upload's writes (§3)")
    check(gate(1, 0, 0, 1000) == "1", "gate: 1000 ms is the settle window's edge, inclusive")
    check(gate(1, 0, 0, 0) == "0" and gate(1, 1, 1, 0) == "0",
          "gate: the four conditions AND: nothing mounted and nothing idle passes nothing")
    check(gate(0, 1, 0, 5000) == "0", "gate: an idle unmounted card is not a pass either")

    def ps(l, n, k):
        return ask("fxpsram %d %d %d" % (l, n, k))[1]

    check(ps(1000000, 900000, 100000) == "1",
          "psram: a block the size of the need plus the slack serves the file (§7)")
    check(ps(999999, 900000, 100000) == "0",
          "psram: one byte inside the slack is a refusal, not a smaller render (§7)")
    check(ps(200000, 900000, 100000) == "0", "psram: no block, no file: the row keeps its state")
    check(ps(100000, 100000, 0) == "1", "psram: with no slack asked the need alone is enough")

    def gen(before, mv):
        return ask("fxgen %d %d" % (before, mv))[1]

    check(gen(41, 0) == "41", "gen: a pass that moved nothing leaves the number alone (§6)")
    check(gen(41, 1) == "42", "gen: a pass that moved anything bumps it exactly once (§6)")
    check(gen(4294967295, 1) == "0", "gen: and the counter wraps rather than sticking")

    def exp(io, tr, cnt, kept):
        return ask("fxexpire %d %d %d %d" % (io, tr, cnt, kept))[1]

    def walk(name, is_dir=0):
        return ask("fxwalk %s %d" % (name.encode("latin-1").hex() or "-", is_dir))[1]

    check(walk("IMG 1.jpg") == "1" and walk("IMG_1234 (1).jpg") == "1",
          "walk: ruling 20's names are photos")
    check(walk("caf\xe9.jpg") == "-1" and walk("a?.jpg") == "-1" and walk("a.jpg ") == "-1",
          "walk: a visible file the rule refuses is counted, not dropped in silence")
    check(walk("._IMG_1.jpg") == "0" and walk(".Trashes") == "0",
          "walk: hidden entries are not counted (macOS leaves ._ twins of every photo)")
    check(walk("Old? photos", 1) == "0", "walk: a folder is not a photo, whatever its name")
    check(walk("IMG_1.jpg.tmp") == "0", "walk: an interrupted write is neither kept nor counted")
    check(exp(0, 0, 6, 6) == "1", "expire: a whole walk of six photos lets six rows stand (§4.4)")
    check(exp(1, 0, 6, 6) == "0",
          "expire: a walk that took an I/O error deletes nothing (§4.4's first bar)")
    check(exp(0, 1, 6, 6) == "0",
          "expire: a walk that stopped at the cap deletes nothing (§4.4's second bar)")
    check(exp(0, 0, 6, 0) == "0",
          "expire: six names counted and none of them ours is a card we misread, not an empty "
          "gallery (§4.4's third bar)")
    check(exp(0, 0, 0, 0) == "1",
          "expire: and a directory the walk saw empty really is empty: the index may clear (§4.4)")
    check(exp(0, 0, 1, 1) == "1",
          "expire: one photo, kept: the index is allowed to speak for it (§4.4)")
    check(exp(0, 0, 9, 4) == "1",
          "expire: four of nine names being ours is a gallery with four photos, not a misread")


def ck_worker_policy(d, ed):
    """Contract 2's ladder and Contract 4's staleness — the two rules the worker decides file
    by file, pinned where the suite can bite them. The row's own bits are the whole state, so
    the ladder is a small table and the table is what the amendment pins."""
    def ask(cmd):
        return ed.ask(cmd).split(" ")

    def due(st, rs, fl, stale=0):
        f = ask("fxdue %d %d %d %d" % (st, rs, fl, stale))
        return f[1], int(f[2])

    PEN, RDY, UNS, FAI, PRK = 0, 1, 2, 3, 4
    RNONE, RJPEG, RPROG, RUPS, RSMALL, RREAD, RTRUNC, RWRITE = range(8)

    check(due(PEN, RNONE, 0) == ("1", 75), "due: a new photo is converted at q75 (§4's status table)")
    check(due(RDY, RNONE, 0) == ("0", 75), "due: a READY row with nothing stale is left alone")
    check(due(RDY, RNONE, 0, 1) == ("1", 75),
          "due: a READY row whose render went stale (contract 4) is re-run at q75")
    check(due(UNS, RJPEG, 4) == ("0", 0), "due: an UNSUP row is retried by nothing (§2.2)")
    check(due(PRK, RREAD, 3) == ("0", 0), "due: a parked row waits for its size to change (§8)")
    for rs in (RJPEG, RPROG, RUPS, RSMALL, RTRUNC):
        check(due(FAI, rs, 1) == ("0", 0),
              "due: a FAILED row with the file's own reason %d is not retried every pass" % rs)
    for fl in (0, 1, 2, 7):
        check(due(FAI, RREAD, fl) == ("1", 75),
              "due: a card-read failure is retried at q75 whatever the count says (§8)")
    check(due(FAI, RWRITE, 0) == ("1", 75),
          "due: a write that was refused before (b) landed is retried full quality (contract 2)")
    check(due(RDY, RWRITE, 1) == ("1", 60),
          "due: the (c) overflow at q75 asks for its one retry at q60 (the amendment's ladder)")
    check(due(RDY, RWRITE, 2) == ("0", 75),
          "due: a second overflow is the recorded no-(c): never retried again (contract 2)")
    check(due(RDY, RWRITE, 2, 1) == ("1", 75),
          "due: but a no-(c) photo whose crop changed is still re-rendered")
    check(due(RDY, RWRITE, 9) == ("0", 75), "due: and no rung above two climbs back on")
    check(due(FAI, RWRITE, 2) == ("0", 0), "due: an old FAILED/WRITE/2 row stays given up")
    check(due(FAI, RWRITE, 1) == ("1", 60),
          "due: and an old index's FAILED/WRITE/1 overflow row still gets its q60 retry")

    def owed(st, rs, fl, have_c):
        return ask("fxowed %d %d %d %d" % (st, rs, fl, have_c))[1] == "1"

    check(owed(RDY, RNONE, 0, 0), "owed: a READY photo with no (c) on the card gets one next pass")
    check(not owed(RDY, RNONE, 0, 1), "owed: and one that has its (c) owes nothing")
    check(owed(RDY, RWRITE, 1, 0), "owed: an overflow's first rung still owes it")
    check(not owed(RDY, RWRITE, 2, 0) and not owed(RDY, RWRITE, 7, 0),
          "owed: the given-up no-(c) never comes due for a missing preview")
    check(not owed(PEN, RNONE, 0, 0) and not owed(FAI, RREAD, 1, 0),
          "owed: only a READY row is judged here; the rest are due by their own rules")

    def verdict(st, rs, fl, ok=0, ov=0, cc=0, why=0):
        f = ask("fxverdict %d %d %d %d %d %d %d" % (st, rs, fl, ok, ov, cc, why))
        return {"moved": f[1], "status": int(f[2]), "reason": int(f[3]), "fails": int(f[4]),
                "due": f[5], "q": int(f[6])}

    v = verdict(PEN, RNONE, 0, ok=1)
    check(v["moved"] == "1" and (v["status"], v["reason"], v["fails"]) == (RDY, RNONE, 0),
          "verdict: a conversion that lands makes the row READY with nothing owed")
    v = verdict(RDY, RNONE, 0, ok=1)
    check(v["moved"] == "0", "verdict: landing a row that already was READY moves nothing (§6's gen)")
    v = verdict(RDY, RWRITE, 1, ok=1)
    check((v["status"], v["reason"], v["fails"]) == (RDY, RNONE, 0) and v["moved"] == "1",
          "verdict: the q60 retry landing clears the ladder, not just the status")
    v = verdict(PEN, RNONE, 0, ov=1)
    check((v["status"], v["reason"], v["fails"]) == (RDY, RWRITE, 1) and v["due"] == "1"
          and v["q"] == 60,
          "verdict: a (c) overflow at q75 leaves the photo READY (its (b) landed) and hands it "
          "its one retry at q60 (§5)")
    v = verdict(RDY, RWRITE, 1, ov=1)
    check(v["status"] == RDY and v["fails"] == 2 and v["due"] == "0",
          "verdict: the second overflow is the final no-(c): still READY, fails 2, never due")
    v = verdict(PEN, RNONE, 0, cc=1, why=RJPEG)
    check((v["status"], v["reason"], v["fails"]) == (FAI, RJPEG, 1),
          "verdict: a file that is not a JPEG is its own reason, at once (ruling 16)")
    v = verdict(PEN, RNONE, 2, cc=1, why=RTRUNC)
    check((v["status"], v["reason"], v["fails"]) == (PRK, RTRUNC, 3),
          "verdict: a third failure parks the row, on the reason it died of (ruling 16)")
    v = verdict(PEN, RNONE, 2, cc=0, why=0)
    check((v["status"], v["reason"], v["fails"]) == (PRK, RREAD, 3),
          "verdict: a third card refusal parks it on the card's own reason, at three (ruling 16)")
    v = verdict(FAI, RREAD, 2, cc=0, why=0)
    check(v["status"] == PRK, "verdict: the third refusal of any card kind parks it, at three")
    v = verdict(PRK, RREAD, 5, cc=1, why=RTRUNC)
    check(v["status"] == PRK and v["moved"] == "0",
          "verdict: a parked row stays parked until its size moves (§8)")

    def stale(size, hdr, cx=-1, cy=0.5, zoom=1.0, rot=0, auto=0):
        """The four bytes the worker reads off the card for one row: the index's size, the
        .disc's header (or its absence), and crops.json's line (or the lack of one). The
        geometry rides over as decimal text because the driver reads it with strtod."""
        h = hdr if isinstance(hdr, str) else hexs(hdr)
        return ask("fxstale %d %s %.7g %.7g %.7g %d %d" % (
            size, h, cx, cy, zoom, rot, auto))[1]

    def hdr_of(size, cx=0.5, cy=0.5, zoom=1.0, rot=0, flags=1):
        return hdr_ref(2, size, 4000, 3000, cx, cy, zoom, rot, 1, flags)

    good = hdr_of(4183552)
    check(stale(4183552, good) == "0",
          "stale: a READY row whose .disc echo matches its size and has no crops line is fresh (§4)")
    check(stale(4183552, "-") == "1",
          "stale: the .disc gone is a rebuild — the cache prune or a reformat (contract 4)")
    check(stale(4183553, good) == "1",
          "stale: a size the header does not echo is a rebuild: the file was rewritten (contract 4)")
    bit = bytearray(good)
    bit[42] ^= 0x20
    check(stale(4183552, bytes(bit)) == "1",
          "stale: a header whose crc fails is a rebuild, not a serve (contract 4)")
    check(stale(4183552, good, cx=0.62, cy=0.41, zoom=2.3, rot=1) == "1",
          "stale: a crops.json line the header does not echo is a rebuild: G3 saved a crop (§4)")
    echo = hdr_of(4183552, 0.62, 0.41, 2.3, 1, flags=0)
    check(stale(4183552, echo, cx=0.62, cy=0.41, zoom=2.3, rot=1) == "0",
          "stale: and the same line the header already echoes is not a rebuild")
    check(stale(4183552, hdr_of(4183552, flags=1), auto=1) == "0",
          "stale: an auto line under an auto render agrees with it (§4's flags bit)")
    check(stale(4183552, hdr_of(4183552, flags=1), cx=0.5, cy=0.5, zoom=1.0, auto=0) == "1",
          "stale: the auto bit is part of the echo: an explicit square over an auto render "
          "is the row the pass owes a fresh (b) (contract 4)")

    def serve(st, size, hdr):
        f = ask("fxserve %d %d %s" % (st, size, hdr if isinstance(hdr, str) else hexs(hdr)))
        return int(f[1]), int(f[2])

    check(serve(RDY, 4183552, good) == (0, 4183552),
          "serve: a READY row vouches for its header and hands out its size (§6)")
    check(serve(PEN, 4183552, good)[0] == -1, "serve: a row that is not READY never did")
    check(serve(RDY, 4183553, good)[0] == -1,
          "serve: a header whose size is not the row's vouches for nothing (contract 4)")
    check(serve(RDY, 4183552, "-") == (-1, 61166),
          "serve: no bytes at all is refused, and the size is left where it was")

    def cpath(key, ext):
        f = ask("fxpath %s %s %s" % (FX_SLUG, key, ext))
        return f[1], f[2] if len(f) > 2 else ""

    ok, got = cpath("0123456789ab", ".disc")
    check(ok == "1" and got.endswith("images|" + FX_SLUG + "|.cache|0123456789ab.disc"),
          "path: a row's key and .disc make the cache's own file (§6): %s" % got)
    for ext in (".th", ".jpg"):
        ok, got = cpath("aabbccddeeff", ext)
        check(ok == "1" and got.endswith("images|" + FX_SLUG + "|.cache|aabbccddeeff" + ext),
              "path: %s too, and nothing else (§6's set): %s" % (ext, got))
    for key in ("zz", "0123456789a", "0123456789ABCDEF", "0123456789a/"):
        check(cpath(key, ".disc") == ("0", ""),
              "path: a key that is not twelve lowercase hex writes nothing: %r" % key)
    for ext in (".exe", "", ".disc.jpg", "-"):
        check(cpath("0123456789ab", ext) == ("0", ""),
              "path: an extension outside the four is refused: %r" % ext)


def hx(s):
    return s.encode("utf-8").hex()


def ck_canon(ed, tmp):
    """The route door's name rule (ruling 20 and the owner's ruling of 2026-11-18): a name of
    an EXISTING photo is the index's own spelling, ASCII fold and nothing else. The answer comes
    from the served index alone — never the card, never a wait — so a fold that reached past
    A-Z/a-z would hand a route a spelling no row holds and a key of a photo nobody has."""
    def ask(driver, cmd):
        return driver.ask(cmd).split(" ")

    def one(nm, size=1000, key=None):
        return "%s,%d,%s,1,0,0" % (nm, size, key or key_of(nm, size))

    # Before a worker stands there is no row to trust. planestart is the fixture's only start
    # and nothing clears it, so these two answers come from a driver of their own — the process
    # of a boot that has not reached the gallery yet.
    fresh = EngineD(ed.p.args[0], tmp, os.path.join(tmp, "fxcanon"))
    try:
        f1 = ask(fresh, "canon " + hx("IMG_1.jpg"))
        check(f1[1] == "0" and bytes.fromhex(f1[2]).decode() == "IMG_1.jpg",
              "canon: no worker is not an error — false with the name as handed")
        f2 = ask(fresh, "canon -")
        check(f2[1] == "0" and f2[2] == "", "canon: a NULL name writes nothing, false")
    finally:
        fresh.close()

    def canon(name, spec):
        """false + the caller's bytes, or true + the row's: every ask re-seeds the index."""
        t = canon_ask(spec, hx(name))
        return ("true" if t[1] == "1" else "false",
                bytes.fromhex(t[2]).decode("utf-8") if len(t) > 2 and t[2] else "")

    def canon_ask(spec, hexname):
        ask(ed, "planestart")
        ask(ed, "ixset 7 " + spec)
        return ask(ed, "canon " + hexname)

    ROW = one("img_1.jpg")
    check(canon("img_1.jpg", ROW) == ("true", "img_1.jpg"),
          "canon: the card's own spelling is the row's, and the answer is true")
    raw = canon_ask(ROW, hx("IMG_1.JPG"))
    check(raw[3] == "lk=0" and raw[4] == "bk=0",
          "canon: no card hold and no wait across the door — the two counters ck_plane proves move "
          "stand still, which is the route's promise to the connection it is holding")
    check(canon("IMG_1.JPG", ROW) == ("true", "img_1.jpg"),
          "canon: ASCII folds — IMG_1.JPG resolves to the row's img_1.jpg (ruling 20's case rule)")
    check(canon("iMg_1.JpG", ROW) == ("true", "img_1.jpg"),
          "canon: every letter folds, in either direction; digits and '_' ride along unharmed")
    check(canon("img_1.jp", ROW) == ("false", "img_1.jp"),
          "canon: a prefix of a row is not that row: false, and the caller's own bytes")
    check(canon("img_1.jpgx", ROW) == ("false", "img_1.jpgx"),
          "canon: nor is a row with one byte added — that is another file on the card")
    check(canon("IMG_12~1.JPG", ROW) == ("false", "IMG_12~1.JPG"),
          "canon: an 8.3 alias has no row, so it proceeds as given (FatFs opens the file anyway)")
    check(canon("IMG_1.jpg", "") == ("false", "IMG_1.jpg"),
          "canon: an index with no rows at all hands the name back — the route uses it as spoke")
    # the limit, on purpose: FatFs would open one file for these two, this fold does not
    check(canon("Été.jpg", ROW) == ("false", "Été.jpg"),
          "canon: a name nothing folds onto keeps its own spelling")
    check(canon("Été.jpg", one("été.jpg")) == ("false", "Été.jpg"),
          "canon: É and é are NOT folded — the documented limit: bytes outside A-Z/a-z compare "
          "exactly, so such a request reaches the file under its given spelling, as today")
    check(canon("été.jpg", one("été.jpg")) == ("true", "été.jpg"),
          "canon: and the row's own non-ASCII spelling still matches itself, byte for byte")
    # the exact row first, whatever the index's order: the fold never moves an exact name onto a
    # twin, and the function does not lean on FAT holding at most one row per name
    twins = one("IMG_9.jpg", key="a" * 12) + ";" + one("img_9.jpg", key="b" * 12)
    check(canon("IMG_9.jpg", twins) == ("true", "IMG_9.jpg"),
          "canon: an exact row wins over a folded one, met first")
    check(canon("IMG_9.jpg", ";".join(reversed(twins.split(";")))) == ("true", "IMG_9.jpg"),
          "canon: and it wins met second — the exact scan runs before the fold")
    check(canon("iMg_9.JPG", twins) == ("true", "IMG_9.jpg"),
          "canon: with no exact row, the fold answers the first row index order puts it to")
    check(canon("iMg_9.JPG", ";".join(reversed(twins.split(";")))) == ("true", "img_9.jpg"),
          "canon: and that first row is the index's, not the caller's: reversed, the other one wins")
    # several rows: the row's bytes are copied whole into the caller's buffer
    three = ";".join([one("a.jpg"), one("beach photo.jpg", 22), one("IMG_1.jpg", 5)])
    check(canon("BEACH PHOTO.JPG", three) == ("true", "beach photo.jpg"),
          "canon: ruling 20's name with its spaces survives the fold and the copy whole")
    check(canon("img_1.jpg", three) == ("true", "IMG_1.jpg"),
          "canon: a fold that stopped at the first row would answer false here: it walks on")
    long = "x" * 50 + ".jpg"                      # 55 bytes: the cap's own edge
    check(canon(long, one(long.upper())) == ("true", long.upper()),
          "canon: a name at ORB_GAL_NAME_MAX's edge is copied whole, not truncated")


# =============================================================================
# gal8-1, ruling 28 revised: the page card lease. A page's card piece renews
# the lease; the worker waits between its own pieces while the lease is live;
# every wait is capped and ends the moment the page lets go. The fixture drives
# the same code the device runs: the fake clock is the lease's clock, one fake
# step is one 20 ms wait, and `pagewit` is the one witness line every check
# below reads. `pagefree <us>` moves that clock without renewing anything: the
# suite's way of watching a lease lapse on its own.
# =============================================================================
PHOTO_H = P("main", "gallery", "orb_photo.h")
PHOTOS_C = P("main", "gallery", "orb_photos.c")
HTTP_C = P("main", "gallery", "orb_photo_http.c")
PAGE_C = P("main", "page", "orb_page.c")
OS_C = P("main", "page", "orb_page_os.c")
LEASE_SZ = 40000                      # the row's source size, as ck_plane names it
LEASE_PIECES = 11                     # ceil(ORB_GAL_PAYLOAD / 32 KB): ruling 15
LEASE_READ_WAITS = LEASE_PIECES + 1   # the boundary lap, and one wait per piece
LEASE_LOCKS = LEASE_PIECES + 3        # probe, seek, the pieces, the close
LEASE_CAP = 100                       # one capped wait: 2000 ms over 20 ms steps
LEASE_LAPSE = 20                      # one lease window: 400 ms over 20 ms steps
LEASE_HEAL_WAITS = 15                 # the door, eleven plate pieces, three written ones


def lease_disc(tmp, name="a.jpg", size=LEASE_SZ):
    """the .disc plate ck_plane writes, so the read has something to read"""
    cache = os.path.join(tmp, "fx", "sd", "images", FX_SLUG, ".cache")
    key = key_of(name, size)
    px = lcg_run(7, PAYLOAD // 2)
    blob = hdr_ref(0, size, 800, 600, 0.5, 0.5, 1.0, 0, 1, 1) \
        + struct.pack("<%dH" % len(px), *px)
    os.makedirs(cache, exist_ok=True)
    for ext in (".disc", ".peek"):
        try:
            os.remove(os.path.join(cache, key + ext))
        except OSError:
            pass
    with open(os.path.join(cache, key + ".disc"), "wb") as f:
        f.write(blob)
    return key


def lease_boot(ed):
    """a worker at rest on a mounted card, booted with no page on it"""
    ed.ask("reset")
    ed.ask("planestart")
    ed.ask("fxmount 1")
    ed.ask("fxusb 0")
    ed.ask("pagezero 1000000")


def ck_lease(ed, tmp):
    """the lease at the door, the wait between pieces, and the cap on the wait."""
    def spec(nm, size, status=1):
        return "%s,%d,%s,%d,0,0" % (nm, size, key_of(nm, size), status)

    def wit():
        return ed.kv(ed.ask("pagewit"))

    def planereq_read():
        """the same plain sharp read ck_plane pins, queue and all"""
        lease_boot(ed)
        lease_disc(tmp)
        ed.ask("ixset 7 " + spec("a.jpg", LEASE_SZ))
        ed.ask("planereq 0 0")
        s = ed.kv(ed.ask("planeserve"))
        return s, wit()

    # -- the door: the renewal is the card piece, and it stands one window ----
    lease_boot(ed)
    check(ed.kv(ed.ask("pagefree 1000000"))["live"] == "0",
          "a boot with no page on it holds no lease: the worker waits for nothing")
    check(ed.kv(ed.ask("pagecard 1000000"))["live"] == "1",
          "one card piece at the door: the page holds the lease")
    lease_boot(ed)
    ed.ask("pagecard 1000000")
    check(ed.kv(ed.ask("pagefree 1399999"))["live"] == "1",
          "one microsecond short of a window and the lease still stands")
    lease_boot(ed)
    ed.ask("pagecard 1000000")
    check(ed.kv(ed.ask("pagefree 1400000"))["live"] == "0",
          "a full window of silence and it is gone: 400 ms, to the microsecond")

    # -- no page, no wait: the rule costs a plain read nothing at all ---------
    s, w = planereq_read()
    check(s["slot"] == "0" and s["locks"] == str(LEASE_LOCKS) and s["viol"] == "0",
          "a read with no page on it is the read ck_plane pins: %s holds, none of them waited"
          % s["locks"])
    check(w["yield_ms"] == "0" and w["yields"] == "0" and w["waits"] == "0"
          and w["locklive"] == "0",
          "and it never once waited, in the readout or out: %s" % EXTRA["line"])

    # -- one renewal, then silence: one window waited out, once --------------
    lease_boot(ed)
    lease_disc(tmp)
    ed.ask("ixset 7 " + spec("a.jpg", LEASE_SZ))
    ed.ask("planereq 0 0")
    ed.ask("pagecard 1000000")
    s = ed.kv(ed.ask("planeserve"))
    w = wit()
    check(s["slot"] == "0",
          "a page that streamed one chunk and stopped costs the read its time, not its result")
    check(w["yields"] == "1" and w["waits"] == str(LEASE_LAPSE)
          and w["yield_ms"] == str(LEASE_LAPSE * 20),
          "one wait, exactly one lease window long, and the read was on its way: %s" % EXTRA["line"])
    check(w["locklive"] == "0",
          "and the piece it took next, it took with the lease gone: %s" % EXTRA["line"])

    # -- a page that keeps its card: the read waits, once per piece -----------
    lease_boot(ed)
    lease_disc(tmp)
    ed.ask("ixset 7 " + spec("a.jpg", LEASE_SZ))
    ed.ask("planereq 0 0")
    ed.ask("pagekeep 1")                    # the page renews as fast as we wait
    s = ed.kv(ed.ask("planeserve"))
    w = wit()
    check(s["slot"] == "0" and s["viol"] == "0",
          "a stuck page costs the read its time and never the read: slot %s" % s["slot"])
    check(w["yields"] == str(LEASE_READ_WAITS),
          "one wait per piece, the boundary lap's own too: %s vs %d"
          % (w["yields"], LEASE_READ_WAITS))
    check(w["waits"] == str(LEASE_READ_WAITS * LEASE_CAP),
          "and every one of them the full two seconds: %s waits" % w["waits"])
    check(w["yield_ms"] == str(LEASE_READ_WAITS * 2000),
          "the readout spells the same arithmetic in ms: %s" % EXTRA["line"])
    check(w["locklive"] == str(LEASE_LOCKS),
          "and every piece it took, it took after waiting, not while holding: %s" % EXTRA["line"])
    ed.ask("pagekeep 0")

    # -- the page lets go mid-wait: one wait ends early, the read proceeds ----
    lease_boot(ed)
    lease_disc(tmp)
    ed.ask("ixset 7 " + spec("a.jpg", LEASE_SZ))
    ed.ask("planereq 0 0")
    ed.ask("pagekeep 1")
    ed.ask("pagestop 2")                    # the body's last chunk, two steps in
    s = ed.kv(ed.ask("planeserve"))
    w = wit()
    check(s["slot"] == "0", "a page that lets go mid-wait costs the row nothing: slot %s" % s["slot"])
    check(w["yields"] == "1" and w["waits"] == str(2 + LEASE_LAPSE)
          and w["yield_ms"] == str((2 + LEASE_LAPSE) * 20),
          "the wait ends when the last chunk lands, and the rest of the read waits nothing: %s"
          % EXTRA["line"])
    ed.ask("pagestop 0")
    ed.ask("pagekeep 0")

    # -- and the cap rides first: two seconds at a piece, never three ---------
    lease_boot(ed)
    lease_disc(tmp)
    ed.ask("ixset 7 " + spec("a.jpg", LEASE_SZ))
    ed.ask("planereq 0 0")
    ed.ask("pagekeep 1")
    ed.ask("pagestop 150")                  # long past one wait's cap of a hundred steps
    s = ed.kv(ed.ask("planeserve"))
    w = wit()
    check(s["slot"] == "0", "the queue moves past a page two full waits deep: slot %s" % s["slot"])
    check(w["yields"] == "2" and w["waits"] == "170" and w["yield_ms"] == "3400",
          "two seconds, then the piece; then the page lets go and the next one is free: %s"
          % EXTRA["line"])
    ed.ask("pagestop 0")
    ed.ask("pagekeep 0")

    # -- the quick look's heal is the worker too: it pays the same waits ------
    lease_boot(ed)
    k = lease_disc(tmp, name="layer.jpg")
    ed.ask("ixset 7 " + spec("layer.jpg", LEASE_SZ))
    ed.ask("pagekeep 1")
    ln = ed.ask("heal " + k + " " + str(LEASE_SZ))
    w = wit()
    check(ln == "heal 1" and ed.ask("cache %s .peek" % k) == "cache 86002",
          "a quick look rebuilt under a live lease is rebuilt whole: %s" % EXTRA["line"])
    check(w["yields"] == str(LEASE_HEAL_WAITS) and w["waits"] == str(LEASE_HEAL_WAITS * LEASE_CAP),
          "one wait at its door, one per plate piece, one per written piece: %s" % EXTRA["line"])
    ed.ask("pagekeep 0")

    # -- a conversion reads and writes its pieces with the page in use --------
    lease_boot(ed)
    ed.ask("pagekeep 1")
    r = ed.ask("src holiday.jpg 800 600 40000 ffd8").split(" ")
    f = ed.kv(ed.ask("conv " + r[1]))
    w = wit()
    check(f["err"] == "0" and f["disc"] == str(48 + PAYLOAD),
          "the page's card costs a conversion its time and never its result: %s" % f["msg"])
    check(int(w["waits"]) == int(w["yields"]) * LEASE_CAP and int(w["yields"]) >= 10,
          "the reader and the writer each paid once per piece, capped: %s" % EXTRA["line"])
    check(int(w["locklive"]) >= 10,
          "and the pieces it did take were taken with the page in place: %s" % EXTRA["line"])
    ed.ask("pagekeep 0")

    # -- abandonment outranks the wait, at the door and in the middle --------
    lease_boot(ed)
    lease_disc(tmp)
    ed.ask("ixset 7 " + spec("a.jpg", LEASE_SZ))
    ed.ask("planereq 0 0")
    ed.ask("pagekeep 1")
    ed.ask("planeabandon 0")
    s = ed.kv(ed.ask("planeserve"))
    w = wit()
    check(s["locks"] == "0" and s["unlocks"] == "0",
          "an ABANDON job dequeued never reaches the card, page or no page")
    check(w["waits"] == "0" and w["yields"] == "0",
          "and it waited for nothing either: the check stays ahead of the wait: %s" % EXTRA["line"])
    ed.ask("pagekeep 0")

    lease_boot(ed)
    lease_disc(tmp)
    ed.ask("ixset 7 " + spec("a.jpg", LEASE_SZ))
    ed.ask("planereq 0 0")
    ed.ask("pagekeep 1")
    ed.ask("fxabandon 0 3")                 # the caller walks away at the third release
    ed.kv(ed.ask("planeserve"))
    w = wit()
    check(int(w["yields"]) < LEASE_READ_WAITS and int(w["waits"]) < LEASE_READ_WAITS * LEASE_CAP,
          "abandoned mid-read, the walk stops paying the page its waits: %s" % EXTRA["line"])
    ed.ask("pagekeep 0")
    lease_boot(ed)


def lint_page_terms(text):
    """Ruling 28's revision, at the two doors that must not speak of the page at all: the
    viewer's own door, and the settings document's route. Neither holds the card, so neither
    renews the lease and neither can be held by one."""
    return ["a page term stands where the card is not the page's"] if "orb_photo_page" in text else []


def lint_page_renewals(text):
    """The route's half of the lease: every loop that takes the card piece by piece renews
    the lease at the top of the piece, immediately before the hold and never inside it."""
    bad = []
    # the stream loop, the body loop, and gal8-3's four: a cache file moved, one moved back,
    # a copy's piece, and the photo's own rename
    if text.count("orb_photo_page_card();") != 6:
        bad.append("the stream loop, the body loop and the album routes' four pieces are the "
                   "page's six renewals, one each")
    if len(re.findall(r"orb_photo_page_card\(\);\s*\n\s*orb_sd_lock\(\);", text)) != 6:
        bad.append("a renewal stands somewhere other than immediately before its hold")
    return bad


def lint_page_fileloop(text):
    """The page's own file loop: one renewal per piece, before the read that takes the card."""
    bad = []
    if text.count("orb_page_os_activity();") != 3:
        bad.append("the page renews its card in its file loop and at both of its doors")
    if not re.search(r"while \(left != 0\) \{[^}]*?orb_page_os_activity\(\);[^}]*?orb_page_os_pread",
                     text, re.S):
        bad.append("the page's piece loop no longer renews for the read it is about to take")
    return bad


def lint_page_seam(text):
    """orb_page_os_activity is the seam between the page's loop and the photo service's
    lease. One call and nothing else: the loop may not grow a second way to say the same."""
    if "void orb_page_os_activity(void) { orb_photo_page_card(); }" in text:
        return []
    return ["orb_page_os_activity is no longer the lease's one cheap call"]


def lint_page_lease(text):
    """gal8-1's shape in the shipped text: the worker waits before every piece it takes,
    the wait is capped, the pass's gate never consults the page, and the readout spells both
    new fields ahead of the anchored plane state."""
    bad = []
    if "gal_yield_page();               /* ruling 28 revised: between pieces, never inside one */" \
            not in text:
        bad.append("the plane read's payload loop no longer waits before it holds")
    if "gal_page_us = page_now();" not in text:
        bad.append("the card's door no longer stamps the lease with its own clock")
    if "ORB_PHOTO_PAGE_WAIT_MS * 1000" not in text:
        bad.append("the wait is not bounded by ORB_PHOTO_PAGE_WAIT_MS")
    gate = re.search(r"static bool gal_gate_open\(void\)\n\{(.*?)\n\}", text, re.S)
    if not gate:
        bad.append("gal_gate_open is not a plain function of this file any more")
    elif "orb_photo_page" in gate.group(1):
        bad.append("the pass's gate consults the page: ruling 28's revision is the gate's silence")
    for key in ("yield_ms", "yields_page"):
        if '\\"%s\\":%%u' % key not in text:
            bad.append("the debug line lost %s" % key)
    if text.index('\\"yield_ms\\"') > text.index('\\"plane_st\\"'):
        bad.append("the page fields sit behind the anchored plane_st")
    return bad


def ck_lease_lints():
    """the lease's contract, read out of the shipped text rather than the running engine"""
    photo = open(PHOTO_C).read()
    bad = lint_page_lease(photo)
    check(not bad, "the worker yields between its pieces and the gate stays blind: "
          + "; ".join(bad[:3]))
    check("ORB_PHOTO_PAGE_WAIT_STEP_MS 20" in photo
          and "ORB_PHOTO_PAGE_WAIT_MS      2000" in photo,
          "one wait is 20 ms and the cap is 2 s, spelled where a check can see them")
    check("#define ORB_PHOTO_PAGE_LEASE_MS 400u" in open(PHOTO_H).read(),
          "the lease stands the 400 ms window we settled on")
    check("void orb_photo_page_card(void);" in open(PHOTO_H).read()
          and "bool orb_photo_page_live(void);" in open(PHOTO_H).read(),
          "the door and the question are both in the header, as one cheap entry point")
    check("void orb_photo_page_stat(uint32_t *yield_ms, uint32_t *yields);" in open(PHOTO_H).read(),
          "and the readout's one call is declared beside them")
    for path, what in ((PHOTOS_C, "the viewer's door holds no page term: show and glance read "
                                  "after a tap, page or not"),
                       (NET_C, "h_index renews nothing: a background job is not a page "
                               "holding the card")):
        bad = lint_page_terms(open(path).read())
        check(not bad, what + (": " + bad[0] if bad else ""))
    bad = lint_page_renewals(open(HTTP_C).read())
    check(not bad, "the two route loops renew the lease at the top of every piece, outside "
          "the hold" + (": " + bad[0] if bad else ""))
    bad = lint_page_fileloop(open(PAGE_C).read())
    check(not bad, "the page renews its own card once per piece" + (": " + bad[0] if bad else ""))
    bad = lint_page_seam(open(OS_C).read())
    check(not bad, "the page's seam is the photo service's lease, one cheap call"
          + (": " + bad[0] if bad else ""))
    for gone in ("orb_photo_page_hit", "orb_photo_page_quiet", "ORB_PHOTO_PAGE_WINDOW_MS"):
        check(all(gone not in open(p).read() for p in
                  (PHOTO_C, PHOTO_H, PHOTOS_C, HTTP_C, PAGE_C, OS_C, NET_C)),
              "the old page window's name is gone everywhere: " + gone)


def ck_plane_lints():
    """gal2 §4.4's own shape, read out of the shipped text: the plane read's file handle
    closes under the card, the probe never leaves one open, and the piece buffer is freed."""
    bad = lint_plane_close(open(PHOTO_C).read())
    check(not bad, "the plane read's handle and buffer come back the way §4 says: "
          + "; ".join(bad[:3]))


def ck_engine_lints():
    """The three lints over the shipped text, plus the door's call site."""
    check(not lint_net_purity(),
          "main/net/ names no JPEG library: the seam holds (tjpgd/esp_jpeg_enc/jpeg_enc_)")
    photo = open(PHOTO_C).read()
    bad = lint_locks(photo)
    check(not bad, "orb_photo.c holds the card exactly per piece: " + "; ".join(bad[:3]))
    bad = lint_tile(photo)
    check(not bad, "the display tile is lent only in the reader, never in the writer: "
          + "; ".join(bad[:3]))
    bad = lint_walk_albums(photo)
    check(not bad, "gal7-2's descent is one level, both paths stamped: " + "; ".join(bad[:3]))
    ck_plane_lints()
    bad = ck_peek_lints()
    check(not bad, "gal6 §4's shapes hold in the shipped text: " + "; ".join(bad[:3]))
    ck_worker_lints()
    ck_worker_boot()
    net = open(NET_C).read()
    check(re.search(r"orb_photo_bench\(&o, out", net) is not None,
          "the card_bench op=jpeg door drives the module through orb_photo_bench")
    check("jpeg_bench" in net and '"jpeg"' in net,
          "the door keeps its op arm and its jpeg_bench log line")


# ---------------------------------------------------------------------------------------
# The engine, compiled and run on the host: the module's own fixture world (defined in
# orb_photo.c under ORB_PHOTO_HOST_TEST) fakes the card, the clock, the yield, both JPEG
# libraries and the heap; this driver speaks the line protocol below over stdin. The
# decoder answers from the source file's "FX <w> <h>" line, in the driver's ramp, so
# python's band_ref, pack_disc and box_ref are the exact references of what the engine
# must put on the card.
# ---------------------------------------------------------------------------------------
ESP_FIX = """/* the host's stand-in for the IDF error enum, only enough for orb_sd.h/orb_files.h */
#pragma once
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_TIMEOUT 0x107
"""


def pack_disc(plane):
    """The seeded square packed to the disc from scratch — cut_ref over an arbitrary plane."""
    out = bytearray()
    for y in range(D):
        x0, x1 = disc_span(y)
        for x in range(x0, x1 + 1):
            out += struct.pack("<H", plane[y * D + x])
    return bytes(out)


def box_ref(plane, side=D, th=96):
    """pb_thumb in python: the (b) 96x96 box average off the square plane."""
    out = bytearray()
    for y in range(th):
        for x in range(th):
            xa, xb = x * side // th, (x + 1) * side // th
            ya, yb = y * side // th, (y + 1) * side // th
            r = g = b = c = 0
            for yy in range(ya, yb):
                for xx in range(xa, xb):
                    px = plane[yy * side + xx]
                    r += px >> 11
                    g += (px >> 5) & 63
                    b += px & 31
                    c += 1
            out += struct.pack("<H", (r // c << 11) | (g // c << 5) | (b // c))
    return bytes(out)


DRIVER_E = r"""
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#include "orb_photo.h"

extern int orb_fx_locked, orb_fx_locks, orb_fx_unlocks, orb_fx_locked_in_decode;
extern unsigned long long orb_fx_clock_us;
extern int orb_fx_yields, orb_fx_blocks, orb_fx_blocks_since_yield, orb_fx_yield_viol;
extern int orb_fx_dec_calls, orb_fx_enc_opens, orb_fx_enc_blocks, orb_fx_enc_bs_seen;
extern int fx_enc_err_forced, fx_last_w, fx_last_h, fx_last_q;
extern unsigned fx_enc_fill;
extern long orb_fx_enc_size;
extern int orb_fx_mem_limit;
extern long orb_fx_mem_now;
extern int orb_fx_fail_prepare, orb_fx_fail_code, orb_fx_fail_block, orb_fx_seen_block;
extern int orb_fx_overflow_left, orb_fx_tile_lends, orb_fx_tile_returns, orb_fx_tile_on;
extern int orb_fx_hush, orb_fx_hush_at;
extern int orb_fx_page_keep, orb_fx_lock_live;
extern unsigned long long orb_fx_page_us, orb_fx_page_waits, orb_fx_page_stop;
void orb_fx_page_zero(unsigned long long now_us);
void orb_fx_page_witness(char *out, size_t n);
extern bool s_jpeg_internal;
extern int orb_fx_sx0, orb_fx_sy0, orb_fx_side, orb_fx_nrow;

#define FX_SLUG "album_app"                 /* §71: the fixture's one photo app */
void orb_fx_owner_force(const char *slug);
void orb_fx_owner_state(char *out, size_t n);
void orb_fx_apply_owner(void);
extern int orb_fx_glass_photo;
static char fxroot[512];
static orb_photo_src_t O;
static gal_crop_t CROP;
static int have_crop;
static int src_w, src_h;
static uint8_t *sinkbuf;
static size_t sinkn;
static char sinkout[600];
#define SINKCAP (512u * 1024u)

static int esink(const void *p, size_t n, void *arg)
{
    (void)arg;
    if (sinkn + n > SINKCAP) return 0;
    memcpy(sinkbuf + sinkn, p, n);
    sinkn += n;
    return 1;
}

static void mkdirs(const char *path)
{
    char tmp[600];
    snprintf(tmp, sizeof tmp, "%s", path);
    for (char *c = tmp + 1; *c; c++)
        if (*c == '/') { *c = 0; mkdir(tmp, 0777); *c = '/'; }
    mkdir(tmp, 0777);
}

static void opt_tokens(char *toks)
{
    for (char *t = strtok(toks, " "); t; t = strtok(NULL, " ")) {
        t[strcspn(t, "\r\n")] = 0;
        if (!strcmp(t, "w0")) O.write_cache = 0;
        else if (!strcmp(t, "p0")) O.want_prev = false;
        else if (!strcmp(t, "tile")) O.tile = 1;
        else if (!strcmp(t, "mirror")) O.mirror = 1;
        else if (!strcmp(t, "wsint")) O.ws_int = 1;
        else if (!strcmp(t, "encint")) O.enc_int = 1;
        else if (!strncmp(t, "scale=", 6)) O.scale = atoi(t + 6);
        else if (!strncmp(t, "q=", 2)) O.quality = atoi(t + 2);
        else if (!strncmp(t, "chunk=", 6)) O.chunk_kb = atoi(t + 6);
        else if (!strncmp(t, "send=", 5)) O.send = atoi(t + 5);
        else if (!strncmp(t, "sinkout=", 8)) snprintf(sinkout, sizeof sinkout, "%s", t + 8);
    }
}

/* gal8: the thumbnail sheet's driver half — the live set a compaction is told */
#include <stdbool.h>
extern int orb_photo_sheet_heal(const char *key);
extern int orb_photo_sheet_compact(bool (*live)(const char *key));
extern void orb_photo_sheet_forget(const char *key);
extern void orb_fx_sheet_reset(void);
static char fx_live_keys[2048];
static bool fx_key_live(const char *key)
{
    const char *p = fx_live_keys;
    while (*p) {
        if (strncmp(p, key, 12) == 0) return true;
        const char *c = strchr(p, ',');
        if (!c) break;
        p = c + 1;
    }
    return false;
}

int main(void)
{
    const char *r = getenv("FX_ROOT");
    snprintf(fxroot, sizeof fxroot, "%s", r ? r : ".");
    sinkbuf = malloc(SINKCAP);
    setvbuf(stdout, NULL, _IOLBF, 0);
    /* The worker's policy seams (Contract 2/3/4, design §3's two gates, §4's staleness).
     * The worker's body is the FreeRTOS task, the card and the dirent walk, so it stays
     * device-only; every decision the body makes about what to do with them lives in
     * these seams, and the suite drives and mutates each one of them from here. */
    extern int orb_fx_gate(int mounted, int usb_owned, int share_held, uint32_t idle_ms);
    extern int orb_fx_psram_gate(size_t largest, size_t need, size_t slack);
    extern int orb_fx_row_due(const gal_row_t *row, int stale, uint8_t *quality);
    extern int orb_fx_prev_owed(const gal_row_t *row, int have_c);
    extern int orb_fx_convert_verdict(gal_row_t *row, int ok, int overflow, int corrupt,
                      int why);
    extern uint32_t orb_fx_gen_next(uint32_t before, int moved);
    extern int orb_fx_serve_row(const gal_row_t *row, const uint8_t *hdr, uint32_t *size);
    extern int orb_fx_expire_ok(int io_error, int truncated, uint32_t counted,
                    uint32_t kept);
    extern int orb_fx_walk_name(const char *name, int is_dir);
    extern int orb_fx_stale(const gal_row_t *row, const uint8_t *hdr, int have_hdr,
                const gal_crop_t *crop);
    extern void orb_fx_plane_start(void);
    extern int orb_fx_cold(void);
    extern int orb_fx_ix_set(int gen, const char *spec);
    extern void orb_fx_ix_row(int i, char *out, size_t n);
    extern int orb_fx_ix_albums_set(const char *spec);          /* gal7-2 */
    extern void orb_fx_ix_album(int id, char *out, size_t n);   /* gal7-2 */
    extern int orb_fx_ix_amerge(const char *name);              /* gal7-2 */
    extern void orb_fx_ix_migrate(int fmt);                     /* gal7-2 */
    extern void orb_fx_ix_state(char *out, size_t n);           /* gal7-2 */
    extern int orb_fx_walk_dir_kind(const char *name);          /* gal7-2 */
    extern int orb_fx_migration_verdict(int fmt_ver, int folders_seen);   /* gal7-2 */
    extern int orb_fx_planereq(int slot, int rowi, int mode);
    extern void orb_fx_plane_info(int slot, char *out, size_t n);
    extern void orb_fx_plane_timing(unsigned long long *h, unsigned long long *r,
                                    unsigned long long *c, unsigned long long *x);
    extern void orb_fx_plane_seed(unsigned v);
    extern void orb_fx_plane_row0(const char *path);
    extern int orb_fx_plane_serve_next(unsigned *seq_out);
    extern int orb_fx_job_take(int *kind, int *slot, unsigned *seq);
    extern int orb_fx_qfull, orb_fx_mounted, orb_fx_usb;
    extern int orb_fx_pl_ab_slot, orb_fx_pl_ab_after;

    char line[1400];
    while (fgets(line, sizeof line, stdin)) {
        char *p = line;


        char *cmd = strsep(&p, " \n");
        if (p) p[strcspn(p, "\r\n")] = 0;          /* never hand opt_tokens a linefeed */
        if (!cmd || !*cmd) continue;
        if (!strcmp(cmd, "quit")) break;
        if (!strcmp(cmd, "reset")) {
            memset(&O, 0, sizeof O);
            O.write_cache = 1; O.want_prev = true; O.scale = -1;
            have_crop = 0; sinkn = 0;
            orb_fx_locks = orb_fx_unlocks = orb_fx_locked_in_decode = 0;
            orb_fx_yields = orb_fx_blocks = orb_fx_blocks_since_yield = orb_fx_yield_viol = 0;
            orb_fx_dec_calls = orb_fx_enc_opens = orb_fx_enc_blocks = orb_fx_enc_bs_seen = 0;
            fx_enc_err_forced = 0; fx_last_w = fx_last_h = fx_last_q = 0;
            orb_fx_enc_size = -1; orb_fx_mem_limit = -1; orb_fx_mem_now = 0;
            orb_fx_fail_prepare = orb_fx_fail_code = orb_fx_fail_block = orb_fx_seen_block = 0;
            orb_fx_overflow_left = 0; orb_fx_tile_lends = orb_fx_tile_returns = 0;
            orb_fx_tile_on = 1; orb_fx_clock_us = 0; fx_enc_fill = 0x5A; s_jpeg_internal = false;
            orb_fx_hush = orb_fx_hush_at = 0;      /* the hush is the suite's to set, never keep */
            char dir[600];
            snprintf(dir, sizeof dir, "%s/sd/images/" FX_SLUG "/.cache", fxroot);
            mkdirs(dir);
            orb_fx_owner_force(FX_SLUG);           /* §71: the fixture's photo app owns the engine */
            printf("ok\n");
        } else if (!strcmp(cmd, "src")) {
            char name[80]; int w = 0, h = 0, pad = 0; char head[600] = "ffd8";
            sscanf(p, "%79s %d %d %d %599s", name, &w, &h, &pad, head);
            src_w = w; src_h = h;
            char path[700];
            snprintf(path, sizeof path, "%s/src/%s", fxroot, name);
            char dir[700];
            snprintf(dir, sizeof dir, "%s/src", fxroot);
            mkdirs(dir);
            size_t hn = strlen(head) / 2, n = hn + pad + 16;
            uint8_t *bytes = calloc(n, 1);
            for (size_t i = 0; i < hn; i++) { unsigned v; sscanf(head + 2 * i, "%02x", &v); bytes[i] = (uint8_t)v; }
            int fxn = snprintf((char *)bytes + hn, 32, "FX %d %d\n", w, h);
            for (int i = 0; i < pad; i++) bytes[hn + fxn + i] = (uint8_t)(i * 31 + 7);
            FILE *fp = fopen(path, "wb");
            if (!fp) { printf("src ?errno%d\n", errno); continue; }
            fwrite(bytes, 1, hn + fxn + (size_t)pad, fp);
            fclose(fp);
            printf("src %s %lu\n", path, (unsigned long)(hn + fxn + (size_t)pad));
            free(bytes);
        } else if (!strcmp(cmd, "crop")) {
            uint32_t cb, yb, zb; int rot;
            int sz;
            sscanf(p, "%u %u %u %d %d", &cb, &yb, &zb, &rot, &sz);
            memset(&CROP, 0, sizeof CROP);
            memcpy(&CROP.cx, &cb, 4); memcpy(&CROP.cy, &yb, 4); memcpy(&CROP.zoom, &zb, 4);
            CROP.rot = rot;
            CROP.size = sz > 0 ? (uint32_t)sz : (src_w > src_h ? (uint32_t)src_w * 31 : 40013u);
            have_crop = 1;
            printf("ok rot=%d size=%u\n", CROP.rot, CROP.size);
        } else if (!strcmp(cmd, "conv")) {
            char path[700] = "";
            char *arg = strsep(&p, " \n");
            snprintf(path, sizeof path, "%s", arg ? arg : "");
            sinkn = 0;
            O.send = 0;
            opt_tokens(p ? p : "");            /* may set send/sinkout: never clear them after */
            O.path = path;
            O.sink = O.send ? esink : NULL;
            sinkn = 0;
            orb_fx_blocks_since_yield = 0;
            orb_photo_res_t res;
            int e = orb_photo_convert(&O, have_crop ? &CROP : NULL, &res);
            have_crop = 0;          /* one probe, one crop: next conv starts clean */
            char why[64];
            snprintf(why, sizeof why, "%s", res.prev.why ? res.prev.why : "-");
            for (char *c = why; *c; c++) if (*c == ' ') *c = '~';
            char msg[64];
            snprintf(msg, sizeof msg, "%s", res.msg ? res.msg : "-");
            for (char *c = msg; *c; c++) if (*c == ' ') *c = '~';
            if (sinkout[0]) {                    /* the echo lands in the file BEFORE the reply:
                                                  * the reader sees a whole file with the line */
                FILE *fp = fopen(sinkout, "wb");
                fwrite(sinkbuf, 1, sinkn, fp);
                fclose(fp);
                sinkout[0] = 0;                  /* consumed: the next conv writes nowhere */
            }
            printf("conv err=%d rc=%d key=%s exif=%d deco=%d scale=%d rect=%d,%d,%d,%d "
                   "disc=%u peek=%u th=%u jpg=%u ov=%d pvopen=%d pvw=%d pvh=%d why=%s msg=%s "
                   "yields=%d pieces=%d locks=%d unlocks=%d lockin=%d locked=%d viol=%d decb=%d "
                   "encb=%d bs=%d enqw=%d enqh=%d enqq=%d lends=%d rets=%d mem=%d sx0=%d sy0=%d bside=%d nrow=%d sinkn=%zu snd=%d snk=%d\n",
                   e, res.rc, res.key, res.orient, res.dec_orient, res.scale,
                   res.crop_x, res.crop_y, res.crop_w, res.crop_h,
                   res.disc_bytes, res.peek_bytes, res.th_bytes, res.jpg_bytes, res.jpg_overflow,
                   res.prev.open, res.prev.w, res.prev.h, why, msg,
                   orb_fx_yields, res.pieces, orb_fx_locks, orb_fx_unlocks,
                   orb_fx_locked_in_decode, orb_fx_locked, orb_fx_yield_viol, orb_fx_seen_block,
                   res.enc_blocks, orb_fx_enc_bs_seen, fx_last_w, fx_last_h, fx_last_q,
                   orb_fx_tile_lends, orb_fx_tile_returns, (int)orb_fx_mem_now,
                   orb_fx_sx0, orb_fx_sy0, orb_fx_side, orb_fx_nrow, sinkn,
                   O.send, O.sink != NULL);
        } else if (!strcmp(cmd, "bench")) {
            char path[700] = "";
            char *arg = strsep(&p, " \n");
            snprintf(path, sizeof path, "%s", arg ? arg : "");
            char toks[700];
            snprintf(toks, sizeof toks, "%s", p ? p : "");
            opt_tokens(toks);
            O.path = path;
            orb_photo_bench_opts_t bo = { .path = path, .scale = O.scale,
                .chunk_kb = O.chunk_kb, .tile = O.tile, .write = O.write_cache,
                .prev = O.want_prev, .quality = O.quality, .ws_int = O.ws_int,
                .enc_int = O.enc_int };
            static char out[4096];
            int e = orb_photo_bench(&bo, out, sizeof out);
            printf("bench %d %s\n", e, out);
        } else if (!strcmp(cmd, "cache")) {
            char key[24], ext[8]; sscanf(p, "%23s %7s", key, ext);
            char path[700];
            snprintf(path, sizeof path, "%s/sd/images/" FX_SLUG "/.cache/%s%s", fxroot, key, ext);
            struct stat st;
            printf("cache %ld\n", stat(path, &st) == 0 ? (long)st.st_size : -1L);
        } else if (!strcmp(cmd, "cat")) {
            char key[24], ext[8], outp[500]; sscanf(p, "%23s %7s %499s", key, ext, outp);
            char path[700];
            snprintf(path, sizeof path, "%s/sd/images/" FX_SLUG "/.cache/%s%s", fxroot, key, ext);
            FILE *in = fopen(path, "rb");
            if (!in) { printf("cat -1\n"); continue; }
            static uint8_t blob[400000];
            size_t n = fread(blob, 1, sizeof blob, in);
            fclose(in);
            FILE *fp = fopen(outp, "wb");
            fwrite(blob, 1, n, fp);
            fclose(fp);
            printf("cat %zu\n", n);
        } else if (!strcmp(cmd, "cacherm")) {
            char key[24], ext[8]; sscanf(p, "%23s %7s", key, ext);
            char path[700];
            snprintf(path, sizeof path, "%s/sd/images/" FX_SLUG "/.cache/%s%s", fxroot, key, ext);
            printf("cacherm %d\n", unlink(path));
        } else if (!strcmp(cmd, "failprep")) {
            sscanf(p, "%d", &orb_fx_fail_prepare); printf("ok\n");
        } else if (!strcmp(cmd, "failblock")) {
            sscanf(p, "%d %d", &orb_fx_fail_block, &orb_fx_fail_code); printf("ok\n");
        } else if (!strcmp(cmd, "encsize")) {
            sscanf(p, "%ld", &orb_fx_enc_size); printf("ok\n");
        } else if (!strcmp(cmd, "overflow")) {
            int n; sscanf(p, "%d", &n);
            orb_fx_enc_size = 300000; orb_fx_overflow_left = n; printf("ok\n");
        } else if (!strcmp(cmd, "memlimit")) {
            sscanf(p, "%d", &orb_fx_mem_limit); printf("ok\n");
        } else if (!strcmp(cmd, "fill")) {
            unsigned v; sscanf(p, "%u", &v); fx_enc_fill = v; printf("ok\n");
        } else if (!strcmp(cmd, "hush")) {                        /* now [after N card holds] */
            int hv = 0, ha = 0;
            sscanf(p, "%d %d", &hv, &ha);
            orb_fx_hush = hv; orb_fx_hush_at = ha;
            printf("hush %d after %d\n", orb_fx_hush, orb_fx_hush_at);
        } else if (!strcmp(cmd, "tile")) {
            sscanf(p, "%d", &orb_fx_tile_on); printf("ok\n");
    /* ---- the worker's seams, one line each: see ck_worker_policy ---- */
        } else if (!strcmp(cmd, "fxgate")) {                                  /* m u s idle */
            int m = atoi(strsep(&p, " \n")), u = atoi(strsep(&p, " \n"));
            int s = atoi(strsep(&p, " \n"));
            uint32_t idle = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            printf("fxgate %d\n", orb_fx_gate(m, u, s, idle));
        } else if (!strcmp(cmd, "fxpsram")) {                  /* largest need slack */
            unsigned long long a = strtoull(strsep(&p, " \n"), NULL, 10);
            unsigned long long b = strtoull(strsep(&p, " \n"), NULL, 10);
            unsigned long long c = strtoull(strsep(&p, " \n"), NULL, 10);
            printf("fxpsram %d\n", orb_fx_psram_gate((size_t)a, (size_t)b, (size_t)c));
        } else if (!strcmp(cmd, "fxowed")) {                         /* st rs fl have_c */
            gal_row_t r;
            memset(&r, 0, sizeof r);
            r.status = (uint8_t)atoi(strsep(&p, " \n"));
            r.reason = (uint8_t)atoi(strsep(&p, " \n"));
            r.fails = (uint8_t)atoi(strsep(&p, " \n"));
            const int have_c = atoi(strsep(&p, " \n"));
            printf("fxowed %d\n", orb_fx_prev_owed(&r, have_c));
        } else if (!strcmp(cmd, "fxdue")) {                          /* st rs fl stale */
            gal_row_t r;
            memset(&r, 0, sizeof r);
            r.status = (uint8_t)atoi(strsep(&p, " \n"));
            r.reason = (uint8_t)atoi(strsep(&p, " \n"));
            r.fails = (uint8_t)atoi(strsep(&p, " \n"));
            int stale = atoi(strsep(&p, " \n"));
            uint8_t q = 99;
            const int due = orb_fx_row_due(&r, stale, &q);
            printf("fxdue %d %u\n", due, (unsigned)q);
        } else if (!strcmp(cmd, "fxverdict")) {                /* st rs fl ok ov cc why */
            gal_row_t r;
            memset(&r, 0, sizeof r);
            r.status = (uint8_t)atoi(strsep(&p, " \n"));
            r.reason = (uint8_t)atoi(strsep(&p, " \n"));
            r.fails = (uint8_t)atoi(strsep(&p, " \n"));
            int ok = atoi(strsep(&p, " \n")), ov = atoi(strsep(&p, " \n"));
            int cc = atoi(strsep(&p, " \n")), why = atoi(strsep(&p, " \n"));
            int moved = orb_fx_convert_verdict(&r, ok, ov, cc, why);
            uint8_t q = 99;
            int due = orb_fx_row_due(&r, 0, &q);        /* what the next pass would owe */
            printf("fxverdict %d %u %u %u %d %u\n", moved, r.status, r.reason, r.fails,
                   due, (unsigned)q);
        } else if (!strcmp(cmd, "fxgen")) {                                  /* mv before */
            uint32_t b4 = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            printf("fxgen %u\n", orb_fx_gen_next(b4, atoi(strsep(&p, " \n"))));
        } else if (!strcmp(cmd, "fxwalk")) {                             /* hexname is_dir */
            static uint8_t nm[128];
            const char *hx = strsep(&p, " \n");
            size_t k = 0;
            for (; hx && hx[0] && hx[1] && k < sizeof nm - 1; hx += 2) {
                unsigned v; sscanf(hx, "%2x", &v); nm[k++] = (uint8_t)v;
            }
            nm[k] = 0;
            printf("fxwalk %d\n", orb_fx_walk_name((const char *)nm, atoi(strsep(&p, " \n"))));
        } else if (!strcmp(cmd, "fxexpire")) {                   /* io trunc counted kept */
            int io = atoi(strsep(&p, " \n")), tr = atoi(strsep(&p, " \n"));
            uint32_t cnt = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            uint32_t kept = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            printf("fxexpire %d\n", orb_fx_expire_ok(io, tr, cnt, kept));
        } else if (!strcmp(cmd, "fxstale")) {            /* rsize hdr|- cx cy zoom rot auto */
            gal_row_t r;
            memset(&r, 0, sizeof r);
            r.size = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            char *hh = strsep(&p, " \n");
            uint8_t h[48];
            memset(h, 0, sizeof h);
            int have = strcmp(hh, "-") != 0;
            for (int i = 0; have && i < 48 && hh[2 * i]; i++) {
                sscanf(hh + 2 * i, "%2hhx", &h[i]);
            }
            gal_crop_t c;
            memset(&c, 0, sizeof c);
            const double cx = strtod(strsep(&p, " \n"), NULL);
            c.cy = (float)strtod(strsep(&p, " \n"), NULL);
            c.zoom = (float)strtod(strsep(&p, " \n"), NULL);
            c.rot = atoi(strsep(&p, " \n"));
            c.auto_crop = atoi(strsep(&p, " \n")) != 0;
            c.cx = (float)cx;
            printf("fxstale %d\n", orb_fx_stale(&r, have ? h : NULL, have,
                                                cx < -0.5 ? NULL : &c));
        } else if (!strcmp(cmd, "fxserve")) {                          /* st size hdr|- */
            gal_row_t r;
            memset(&r, 0, sizeof r);
            r.status = (uint8_t)atoi(strsep(&p, " \n"));
            r.size = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            char *hh = strsep(&p, " \n");
            uint8_t h[48];
            memset(h, 0, sizeof h);
            int have = strcmp(hh, "-") != 0;
            for (int i = 0; have && i < 48 && hh[2 * i]; i++) {
                sscanf(hh + 2 * i, "%2hhx", &h[i]);
            }
            uint32_t sz = 0xEEEE;
            const int rc = orb_fx_serve_row(&r, have ? h : NULL, &sz);
            printf("fxserve %d %u\n", rc, sz);
        } else if (!strcmp(cmd, "fxpath")) {                      /* slug|- key|- ext|- */
            char out[300];
            memset(out, 0, sizeof out);
            char *sl = strsep(&p, " \n"), *k = strsep(&p, " \n"), *e = strsep(&p, " \n");
            const bool ok = orb_photo_cache_path(sl[0] == '-' ? NULL : sl,
                                                 k[0] == '-' ? (char *)"zz" : k,
                                                 e[0] == '-' ? (char *)".zz" : e,
                                                 out, sizeof out);
            for (char *c = out; *c; c++) {
                if (*c == '/') *c = '|';
            }
            printf("fxpath %d %s\n", ok, out);
    /* ---- the plane seam (gal2 §4): the recorder's queue, the fixture index, the fake
     * card's gates, and the abandon hook — one line each, see ck_plane ---- */
        } else if (!strcmp(cmd, "oforce")) {                        /* §71: slug|- */
            char *sl = strsep(&p, " \n");
            orb_fx_owner_force(sl[0] == '-' ? "" : sl);
            printf("ok\n");
        } else if (!strcmp(cmd, "ouse")) {
            char *sl = strsep(&p, " \n");
            printf("ouse %d\n", orb_photo_use(sl[0] == '-' ? NULL : sl));
        } else if (!strcmp(cmd, "oforget")) {
            char *sl = strsep(&p, " \n");
            orb_photo_forget(sl[0] == '-' ? NULL : sl);
            printf("ok\n");
        } else if (!strcmp(cmd, "oapply")) {
            orb_fx_apply_owner();
            printf("ok\n");
        } else if (!strcmp(cmd, "oclaim")) {
            char *sl = strsep(&p, " \n");
            printf("oclaim %d\n", (int)orb_photo_claim(sl[0] == '-' ? NULL : sl));
        } else if (!strcmp(cmd, "ounclaim")) {
            orb_photo_unclaim();
            printf("ok\n");
        } else if (!strcmp(cmd, "oglass")) {
            orb_fx_glass_photo = atoi(strsep(&p, " \n"));
            printf("ok\n");
        } else if (!strcmp(cmd, "oisown")) {
            char *sl = strsep(&p, " \n");
            char o[ORB_PHOTO_SLUG_MAX];
            const bool has = orb_photo_owner(o);
            printf("oisown %d %d %s\n", orb_photo_owner_is(sl[0] == '-' ? NULL : sl), has,
                   o[0] ? o : "-");
        } else if (!strcmp(cmd, "ocold")) {
            printf("ocold %d\n", orb_fx_cold());
        } else if (!strcmp(cmd, "ostate")) {
            char o[600];
            orb_fx_owner_state(o, sizeof o);
            printf("ostate %s\n", o);
        } else if (!strcmp(cmd, "planestart")) {
            orb_fx_plane_start();
            char dir[600];
            snprintf(dir, sizeof dir, "%s/sd/images/" FX_SLUG "/.cache", fxroot);
            mkdirs(dir);
            orb_fx_owner_force(FX_SLUG);           /* §71: the fixture's photo app owns the engine */
            printf("ok\n");
        } else if (!strcmp(cmd, "ixset")) {
            char *g = strsep(&p, " \n");
            printf("ixset %d\n", orb_fx_ix_set(atoi(g), p ? p : ""));
        } else if (!strcmp(cmd, "ixrow")) {
            char rb[160];
            orb_fx_ix_row(atoi(strsep(&p, " \n")), rb, sizeof rb);
            printf("ixrow %s\n", rb);
        } else if (!strcmp(cmd, "ixgen")) {
            printf("ixgen %u\n", orb_photo_gen());
        } else if (!strcmp(cmd, "ixalbs")) {                   /* gal7-2: set the fixture table */
            printf("ixalbs %d\n", orb_fx_ix_albums_set(p ? p : "-"));
        } else if (!strcmp(cmd, "ixalb")) {                          /* gal7-2: read album id */
            char ab[ORB_GAL_NAME_MAX + 8];
            orb_fx_ix_album(atoi(strsep(&p, " \n")), ab, sizeof ab);
            printf("ixalb %s\n", ab);
        } else if (!strcmp(cmd, "selcount")) {                          /* gal7-2 §2.3 */
            printf("selcount %d\n", (int)orb_photo_album_count());
        } else if (!strcmp(cmd, "selname")) {                    /* id [cap] — name and its rc */
            const int id = atoi(strsep(&p, " \n"));
            const int cap = p && *p ? atoi(strsep(&p, " \n")) : 80;
            char nb[ORB_GAL_NAME_MAX];
            memset(nb, 0xAA, sizeof nb);
            const int32_t rc = orb_photo_album_name(id, nb, cap);
            printf("selname rc=%d name=%s\n", rc, rc >= 0 ? nb : "-");
        } else if (!strcmp(cmd, "selphotos")) {                            /* album i */
            printf("selphotos %d\n", (int)orb_photo_album_photos(atoi(strsep(&p, " \n"))));
        } else if (!strcmp(cmd, "sel")) {                        /* i — select, then rcount/gen */
            const int32_t rc = orb_photo_album_select(atoi(strsep(&p, " \n")));
            printf("sel rc=%d rcount=%d gen=%u\n", (int)rc, orb_photo_ready_count(),
                   orb_photo_gen());
        } else if (!strcmp(cmd, "migverdict")) {         /* gal7 §2.2: fmt folders -> branch */
            printf("migverdict %d\n", orb_fx_migration_verdict(atoi(strsep(&p, " \n")),
                                                                atoi(strsep(&p, " \n"))));
        } else if (!strcmp(cmd, "dirkind")) {           /* gal7-2: plain name -> kind */
            char *nm = strsep(&p, " \n");
            printf("dirkind %d\n", orb_fx_walk_dir_kind(nm && *nm && strcmp(nm, "-")
                                                        ? nm : NULL));
        } else if (!strcmp(cmd, "amerge")) {            /* gal7-2: NAME into the live table */
            char *nm = strsep(&p, " \n");
            printf("amerge %d\n", orb_fx_ix_amerge(nm && *nm && strcmp(nm, "-") ? nm : NULL));
        } else if (!strcmp(cmd, "fxmigapply")) {   /* gal7 §2.2: re-key the fixture index */
            char sb[96];
            orb_fx_ix_migrate(atoi(strsep(&p, " \n")));
            orb_fx_ix_state(sb, sizeof sb);
            printf("fxmigapply %s\n", sb);
        } else if (!strcmp(cmd, "ixstate")) {                        /* gal7-2: witness line */
            char sb[96];
            orb_fx_ix_state(sb, sizeof sb);
            printf("ixstate %s\n", sb);
        } else if (!strcmp(cmd, "planereq")) {
            char *s = strsep(&p, " \n"), *r = strsep(&p, " \n"), *m = strsep(&p, " \n");
            char ib[300];
            const int slot = atoi(s);
            const int rc = orb_fx_planereq(slot, atoi(r),
                                           m && !strcmp(m, "nullrow") ? 1
                                           : m && !strcmp(m, "nullplane") ? 2
                                           : m && !strcmp(m, "quick") ? 3 : 0);
            orb_fx_plane_info(slot, ib, sizeof ib);
            printf("planereq rc=%d %s\n", rc, rc == 0 ? ib : "");
        } else if (!strcmp(cmd, "planeinfo")) {
            char ib[300];
            orb_fx_plane_info(atoi(strsep(&p, " \n")), ib, sizeof ib);
            printf("planeinfo %s\n", ib);
        } else if (!strcmp(cmd, "planepoll")) {
            int why = 777;
            const int st = orb_photo_plane_poll(atoi(strsep(&p, " \n")), &why);
            printf("planepoll state=%d why=%d\n", st, why);
        } else if (!strcmp(cmd, "planeabandon")) {
            orb_photo_plane_abandon(atoi(strsep(&p, " \n")));
            printf("ok\n");
        } else if (!strcmp(cmd, "planeserve")) {
            unsigned sq = 0;
            const int s = orb_fx_plane_serve_next(&sq);
            unsigned long long th, tr, tc, tx;
            orb_fx_plane_timing(&th, &tr, &tc, &tx);
            printf("planeserve slot=%d seq=%u locks=%d unlocks=%d yields=%d viol=%d "
                   "hold=%llu read=%llu copy=%llu expand=%llu\n",
                   s, sq, orb_fx_locks, orb_fx_unlocks, orb_fx_yields, orb_fx_yield_viol,
                   th, tr, tc, tx);
        } else if (!strcmp(cmd, "sheetheal")) {           /* gal8: the thumbnail sheet */
            printf("sheetheal %d\n", orb_photo_sheet_heal(strsep(&p, " \n")));
        } else if (!strcmp(cmd, "sheetforget")) {
            orb_photo_sheet_forget(strsep(&p, " \n"));
            printf("sheetforget\n");
        } else if (!strcmp(cmd, "sheetreset")) {
            orb_fx_sheet_reset();
            printf("sheetreset\n");
        } else if (!strcmp(cmd, "sheetcompact")) {        /* live keys, comma separated, or - */
            snprintf(fx_live_keys, sizeof fx_live_keys, "%s", strsep(&p, " \n"));
            printf("sheetcompact %d\n", orb_photo_sheet_compact(fx_key_live));
        } else if (!strcmp(cmd, "heal")) {
            char *k = strsep(&p, " \n"), *z = strsep(&p, " \n");
            printf("heal %d\n", orb_photo_peek_heal(k, (uint32_t)strtoul(z, NULL, 10)));
        /* ---- the page's card lease (gal8-1, ruling 28 revised). `pagezero` is a boot: the
         * clock reads what it is told, nothing was ever renewed, nothing was ever waited.
         * `pagecard` is one card piece of the page; `pagekeep` says the page renews as fast as
         * the worker waits; `pagefree` is the page going away mid-read; `pagewit` is the
         * witness line the checks read. */
        } else if (!strcmp(cmd, "pagezero")) {
            char wb[200], *z = strsep(&p, " \n");
            orb_fx_page_zero((z && *z) ? strtoull(z, NULL, 10) : 1000000ull);
            orb_fx_page_witness(wb, sizeof wb);
            printf("pagezero %s\n", wb);
        } else if (!strcmp(cmd, "pagecard")) {
            char wb[200], *z = strsep(&p, " \n");
            if (z && *z && strcmp(z, "-") != 0) orb_fx_page_us = strtoull(z, NULL, 10);
            orb_photo_page_card();
            orb_fx_page_witness(wb, sizeof wb);
            printf("pagecard live=%d %s\n", orb_photo_page_live() ? 1 : 0, wb);
        } else if (!strcmp(cmd, "pagekeep")) {
            orb_fx_page_keep = atoi(strsep(&p, " \n"));
            printf("pagekeep %d\n", orb_fx_page_keep);
        } else if (!strcmp(cmd, "pagestop")) {   /* the page's last chunk, N steps from now */
            orb_fx_page_stop = strtoull(strsep(&p, " \n"), NULL, 10);
            printf("pagestop %llu\n", orb_fx_page_stop);
        } else if (!strcmp(cmd, "pagefree")) {          /* the page stops: no more renewals */
            char wb[200], *z = strsep(&p, " \n");
            orb_fx_page_keep = 0;
            if (z && *z) orb_fx_page_us = strtoull(z, NULL, 10);
            orb_fx_page_witness(wb, sizeof wb);
            printf("pagefree live=%d %s\n", orb_photo_page_live() ? 1 : 0, wb);
        } else if (!strcmp(cmd, "pagewit")) {
            char wb[200];
            orb_fx_page_witness(wb, sizeof wb);
            printf("pagewit %s\n", wb);
        } else if (!strcmp(cmd, "planeseed")) {
            orb_fx_plane_seed((unsigned)strtoul(strsep(&p, " \n"), NULL, 10));
            printf("ok\n");
        } else if (!strcmp(cmd, "plane0")) {
            orb_fx_plane_row0(p);
            printf("ok\n");
        } else if (!strcmp(cmd, "fxmount")) {
            orb_fx_mounted = atoi(strsep(&p, " \n"));
            printf("ok\n");
        } else if (!strcmp(cmd, "fxusb")) {
            orb_fx_usb = atoi(strsep(&p, " \n"));
            printf("ok\n");
        } else if (!strcmp(cmd, "fxqfull")) {
            orb_fx_qfull = atoi(strsep(&p, " \n"));
            printf("ok\n");
        } else if (!strcmp(cmd, "fxabandon")) {
            char *a = strsep(&p, " \n"), *b = strsep(&p, " \n");
            orb_fx_pl_ab_slot = atoi(a);
            orb_fx_pl_ab_after = atoi(b);
            printf("ok\n");
        } else if (!strcmp(cmd, "jobtake")) {
            int k = -9, s2 = -9;
            unsigned q = 0;
            if (orb_fx_job_take(&k, &s2, &q))
                printf("jobtake kind=%d slot=%d seq=%u\n", k, s2, q);
            else
                printf("jobtake -\n");
        } else if (!strcmp(cmd, "rcount")) {
            printf("rcount %d\n", orb_photo_ready_count());
        } else if (!strcmp(cmd, "rrow")) {
            orb_photo_row_t r;
            memset(&r, 0, sizeof r);
            const bool ok = orb_photo_ready_row(atoi(strsep(&p, " \n")), &r);
            printf("rrow %s,%u,%u\n", ok ? r.name : "-", (unsigned)r.size,
                   ok ? (unsigned)r.status : 9u);
        } else if (!strcmp(cmd, "canon")) {                /* hexname — the route's door */
            static char nm[ORB_GAL_NAME_MAX], out[ORB_GAL_NAME_MAX];
            const char *hx = strsep(&p, " \n");
            size_t k = 0;
            for (; hx && hx[0] && hx[1] && k < sizeof nm - 1; hx += 2) {
                unsigned v; sscanf(hx, "%2x", &v); nm[k++] = (uint8_t)v;
            }
            nm[k] = 0;
            out[0] = (char)0xA5;                            /* a byte no answer may leave behind */
            const int l0 = orb_fx_locks, b0 = orb_fx_blocks;    /* the door is card-free, never waits */
            const bool ok = orb_photo_canon_name(k ? nm : NULL, out);
            printf("canon %d ", ok);
            for (const char *c = out; *c; c++) printf("%02x", (unsigned char)*c);
            printf(" lk=%d bk=%d\n", orb_fx_locks - l0, orb_fx_blocks - b0);
        } else {
            printf("? %s\n", cmd);
        }
    }
    free(sinkbuf);
    return 0;
}
"""


class EngineD(Driver):
    """The one difference from the fmt driver: the fixture's FX_ROOT, per process."""

    def __init__(self, binary, tmp, fxroot):
        self.tmp = tmp
        self.p = subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  bufsize=0, text=True, env=dict(os.environ, FX_ROOT=fxroot))
        self.n = 0

    def kv(self, line):
        EXTRA["line"] = line
        return {t.split("=", 1)[0]: t.split("=", 1)[1] for t in line.split()[1:]}


def ck_engine(d, ed, tmp):
    """The engine, run end to end against python's references, on the card the fixture keeps."""
    fx = os.path.join(tmp, "fx")
    def new_src(name="holiday.jpg", w=800, h=600, pad=40000, head="ffd8"):
        ed.ask("reset")
        r = ed.ask("src %s %d %d %d %s" % (name, w, h, pad, head)).split(" ")
        return r[1], int(r[2])

    # -- the auto conversion: 800x600 through every step, measured against the references --
    path, size = new_src()
    f = ed.kv(ed.ask("conv " + path))
    key = d.ask("key holiday.jpg %d" % size).split(" ")[1]
    check(f["err"] == "0", "the engine converts a plain 800x600 take (msg %s)" % f["msg"])
    check(f["key"] == key, "the engine derives the key the formats' half says: %s" % f["key"])
    check(f["rect"] == "100,0,600,600", "the auto crop of 800x600 is the centre square, in source pixels")
    check(f["scale"] == "0" and f["exif"] == "1" and f["deco"] == "1",
          "scale 0, no EXIF, the identity map")
    check(f["disc"] == str(48 + PAYLOAD) and f["th"] == "18432",
          "(b) is header + payload exactly, the thumbnail its fixed size")
    check(f["jpg"] == "59966" and f["pvopen"] == "1" and f["ov"] == "0",
          "(c) encodes at the width rule, inside the buffer")
    check((f["enqw"], f["enqh"], f["enqq"]) == ("800", "592", "75"),
          "the encoder opened at 800x592 (the height floored to 16), at quality 75 (the amendment)")
    check(f["bs"] == str(800 * 16 * 3), "the block the engine fed is the encoder's own width x 16 x 3")
    check(f["viol"] == "0" and f["lockin"] == "0", "no yield skipped a block, no decode held the card")
    check(f["locks"] == f["unlocks"] and int(f["pieces"]) >= 2,
          "the reads hold once per piece, to the empty read at the file's end that tjpgd's "
          "read-ahead makes, the writer per piece: always balanced, never nested (%s pieces)"
          % f["pieces"])
    check(f["err"] == "0" and f["encb"] == str(592 // 16),
          "the end of the file is not a card failure, and (c) took all 37 blocks: every one "
          "but the last answered its size, which is the encoder's success, not an error")
    check(70 <= int(f["yields"]) <= 110,
          "the decode yields on the 20 ms budget: %s yields over %s blocks"
          % (f["yields"], f["decb"]))
    check(f["mem"] == "0", "the conversion left no allocation behind")
    check(ed.ask("cache %s .disc" % key).split(" ")[1] == str(48 + PAYLOAD),
          "the .disc landed at the key's name, its exact size")
    check(ed.ask("cache %s .th" % key).split(" ")[1] == "18432"
          and ed.ask("cache %s .jpg" % key).split(" ")[1] == "59966",
          ".th and .jpg too: what the door's write=1 lands is what the dial reads")
    discp = os.path.join(tmp, "disc.bin")
    ed.ask("cat %s .disc %s" % (key, discp))
    blob = open(discp, "rb").read()
    hp = d.ask("hdrparse " + hexs(blob[:48])).split(" ")
    check(hp[1] == "1", "(b)'s header parses: the crc and every bound hold")
    check(hp[2] == "0" and hp[4] == str(PAYLOAD) and hp[5] == str(size),
          "header: the scale used, the payload count, the original's size for staleness")
    check(hp[6] == "800" and hp[7] == "600" and hp[9] == "0" and hp[10] == "1" and hp[11] == "1",
          "header: EXIF-rotated dimensions, rot 0, orient 1, flag bit0 the auto crop")
    plane, _can, _nxt = band_ref(1, 0, (100, 0, 600, 600), 0, 800, 600)
    check(blob[48:] == pack_disc(plane), "(b)'s payload is the band's plane cut to the disc, byte for byte")
    thp = os.path.join(tmp, "th.bin")
    ed.ask("cat %s .th %s" % (key, thp))
    check(open(thp, "rb").read() == box_ref(plane), "(b) off the plane before the cut, boxed at 96: the thumb reference")
    jpgp = os.path.join(tmp, "prev.bin")
    ed.ask("cat %s .jpg %s" % (key, jpgp))
    jb = open(jpgp, "rb").read()
    check(jb == bytes((0x5A + i) & 255 for i in range(len(jb))),
          "(c) is the encoder's own bytes, whole: the fake's blob, length and all")

    # -- the forced scale: one decimation down, everything downstream follows --
    path, size = new_src("scale1.jpg")
    f = ed.kv(ed.ask("conv " + path + " scale=1"))
    check(f["err"] == "0" and f["scale"] == "1" and f["rect"] == "100,0,600,600",
          "scale 1 keeps the rect at 1/1: the band does the decimation itself")
    plane, _c, _n = band_ref(1, 0, (100, 0, 600, 600), 1, 400, 300, tile=8)
    ed.ask("cat %s .disc %s" % (f["key"], discp))
    check(open(discp, "rb").read()[48:] == pack_disc(plane), "the scale-1 plane: the band ref at 1/2, to the disc")
    check((f["enqw"], f["enqh"]) == ("400", "288") and f["bs"] == str(400 * 16 * 3),
          "(c) is encoded off the decoded frame, not the original: the §4 width rule at scale")

    # -- a frame taller than (c): a panorama decodes at 1/1 (its short side is the crop), so
    # the frame is 2400x600 and (c) is 1024x256. The encoder was opened for 256 rows and must
    # be fed exactly 16 blocks; feeding the 600 decoded rows as they came made 38 --
    path, size = new_src("pano.jpg", w=2400, h=600)
    f = ed.kv(ed.ask("conv " + path))
    check(f["err"] == "0" and f["scale"] == "0" and (f["enqw"], f["enqh"]) == ("1024", "256"),
          "a 2400x600 panorama's (c) is fitted to 1024x256: %s" % ((f["scale"], f["enqw"], f["enqh"]),))
    check(f["encb"] == "16" and f["bs"] == str(1024 * 16 * 3),
          "and the encoder gets ceil(256/16) = 16 blocks of the fitted width, not %s" % f["encb"])
    path, size = new_src("tall.jpg", w=600, h=2100)
    f = ed.kv(ed.ask("conv " + path))
    check((f["enqw"], f["enqh"]) == ("288", "1024") and f["encb"] == "64",
          "a 600x2100 frame boxes down both ways to 288x1024, 64 blocks: %s"
          % ((f["enqw"], f["enqh"], f["encb"]),))

    # -- the read path: chunk size is piece size, and the lock counts them --
    path, size = new_src("chunk.jpg")
    f = ed.kv(ed.ask("conv " + path + " chunk=4"))
    check(f["err"] == "0" and int(f["pieces"]) >= 2 and f["locks"] == f["unlocks"],
          "a 4 KB chunk streams the full take in %s small pieces, every hold paired "
          "(the driver dies on any piece over 4 KB)" % f["pieces"])
    check(f["lends"] == "0", "reads lend nothing unless asked")
    f = ed.kv(ed.ask("conv " + path + " chunk=4 tile"))
    check(f["rets"] == f["lends"] and int(f["lends"]) >= 2,
          "with the tile on, every lend comes back: %s lends, %s returns"
          % (f["lends"], f["rets"]))

    # -- a saved crop, with its quarter-turn --
    path, size = new_src("cropped.jpg")
    ed.ask("crop %d %d %d 1 800 600" % (rbits(0.5), rbits(0.5), rbits(1.0)))
    ref = d.ask("crop %d %d %d 1 800 600" % (rbits(0.5), rbits(0.5), rbits(1.0))).split(" ")
    f = ed.kv(ed.ask("conv " + path))
    want = (int(ref[2]), int(ref[3]), int(ref[4]), int(ref[5]))
    check(f["rect"] == ",".join(str(v) for v in want),
          "the engine converts the crop's own rect (want %s)" % ",".join(str(v) for v in want))
    check(f["deco"] == "6", "the composed map: rot 90 on orient 1 is DEVID 6")
    o2, r2 = band_map_ref(d, 1, 1, D)            # the engine's order, read off the C map verb
    plane, _c, _n = band_ref(1, 0, want, int(f["scale"]), 800, 600,
                             mp=lambda dx, dy: map_ref(o2, r2, D, dx, dy))
    ed.ask("cat %s .disc %s" % (f["key"], discp))
    check(open(discp, "rb").read()[48:] == pack_disc(plane), "the rot-90 band, cut: the map generalisation pinned")
    blob = open(discp, "rb").read()
    hp = d.ask("hdrparse " + hexs(blob[:48])).split(" ")
    check(hp[9] == "1" and hp[11] == "0", "the header echoes the rot and the not-auto flag")

    # -- EXIF orientation, read off the first piece before tjpgd sees the bytes --
    tiff = exif_tiff(6)
    path, size = new_src("exif6.jpg", head=hexs(jpeg([app1(tiff)])))
    f = ed.kv(ed.ask("conv " + path))
    check(f["exif"] == "6" and f["deco"] == "6", "the peek read the orientation off the first piece")
    plane, _c, _n = band_ref(6, 0, (100, 0, 600, 600), 0, 800, 600)
    ed.ask("cat %s .disc %s" % (f["key"], discp))
    check(open(discp, "rb").read()[48:] == pack_disc(plane),
          "an orient-6 take lands turned: the band's map, not a rotation after the fact")
    hp = d.ask("hdrparse " + hexs(open(discp, "rb").read()[:48])).split(" ")
    check(hp[6] == "600" and hp[7] == "800" and hp[10] == "6" and hp[11] == "1",
          "the header says what the pixels are: EXIF-rotated dims, orient 6, still an auto render")

    plane_p = os.path.join(tmp, "plane.bin")
    ed.ask("reset")
    path, size = new_src("send1.jpg")
    f = ed.kv(ed.ask("conv " + path + " send=1 sinkout=" + plane_p))
    plane_e = struct.unpack("<%dH" % (D * D), open(plane_p, "rb").read())
    check(list(plane_e) == band_ref(1, 0, (100, 0, 600, 600), 0, 800, 600)[0],
          "send=1 echoes the whole square plane, before the cut: G0's send=1 arm, chunked")
    jpg_p = os.path.join(tmp, "echo.jpg")
    ed.ask("conv " + path + " send=2 sinkout=" + jpg_p)
    check(open(jpg_p, "rb").read() == bytes((0x5A + i) & 255 for i in range(59966)),
          "send=2 echoes (c): the crop page's fallback fetch, on the same sink")

    # -- the failures: classify, refuse, and leave the card as it was --
    path, size = new_src("png.jpg", head="89504e470d0a1a0a")
    f = ed.kv(ed.ask("conv " + path))
    check(f["err"] == "1" and f["disc"] == "0", "a PNG by the name of jpg: NOT_JPEG, and no file touched")
    path, size = new_src("failprep.jpg")
    ed.ask("failprep 6")                      # after the src: reset clears the failure arms
    f = ed.kv(ed.ask("conv " + path))
    want_cls = d.ask("cls 6 ffd8 2").split(" ")[1]
    check(f["err"] == want_cls and f["rc"] == "6",
          "a prepare that refuses is classified, not swallowed: reason %s" % f["err"])
    ed.ask("reset")
    path, size = new_src()
    f0 = ed.kv(ed.ask("conv " + path))
    ed.ask("failblock 500 2")
    f = ed.kv(ed.ask("conv " + path))
    check(f["err"] == d.ask("cls 2 ffd8 2").split(" ")[1] and f["rc"] == "2",
          "a card pulled mid-decode: JDR_INP classifies through gal_classify")
    check(ed.ask("cache %s .disc" % f0["key"]).split(" ")[1] == str(48 + PAYLOAD),
          "and the previous copy still stands: a failed run renames nothing")
    f = ed.kv(ed.ask("conv " + os.path.join(tmp, "nothing-here.jpg")))
    check(f["err"] == "5", "no such file is READ, at that")

    # -- write=0 and prev=0: the knobs that make a measure honest --
    ed.ask("cacherm %s .disc" % key)          # the card starts clean: the auto run wrote one
    path, size = new_src("w0.jpg")
    f = ed.kv(ed.ask("conv " + path + " w0"))
    check(f["err"] == "0" and f["disc"] == "0" and f["encb"] != "0" and f["why"] == "encoding",
          "write=0 decodes, encodes and measures, and hands the card nothing: (c) lived in RAM")
    check(ed.ask("cache %s .disc" % f["key"]).split(" ")[1] == "-1", "write=0 really wrote nothing")
    path, size = new_src()
    f = ed.kv(ed.ask("conv " + path + " p0"))
    check(f["jpg"] == "0" and f["encb"] == "0" and f["pvopen"] == "0" and f["why"] == "not~tried",
          "want_prev=0 gates the encoder, the strips and the buffer: the caller answers first")

    # -- (c) overflow: its own result, and the bench's one retry at 60 --
    ed.ask("reset")
    path, size = new_src()
    ed.ask("overflow 1")
    f = ed.kv(ed.ask("conv " + path))
    check(f["ov"] == "1" and f["pvopen"] == "0" and f["why"] == "jpg~overflow",
          "the overflow is its own result, and (c) closed with the reason")
    check(f["err"] == "0" and f["disc"] == str(48 + PAYLOAD),
          "the run itself succeeded: (b) landed, only (c) refused")
    ed.ask("reset")
    path, size = new_src()
    ed.ask("overflow 1")
    body = ed.ask("bench " + path + " q=85")
    check('"retry_q":60' in body and '"orig_q":85' in body,
          "the bench retries the overflow once at quality 60, as G0 did")
    check('"why":"open"' in body, "and the retry's (c) is open")
    ed.ask("reset")
    path, size = new_src()
    ed.ask("overflow 2")
    body = ed.ask("bench " + path)
    check('"why":"jpg overflow"' in body and '"retry_q"' not in body,
          "a second overflow is final: the (c) skips, the row stands, no further retries")

    # -- the bench's answer: every field G0's door answered with --
    ed.ask("reset")
    path, size = new_src()
    body = ed.ask("bench " + path)
    bodyj = body.split(" ", 2)[2]
    for fld in ('"rc":0', '"bytes":', '"w":800', '"h":600', '"orient":1', '"scale":0',
                '"side":600', '"prep_ms":', '"decode_ms":', '"read_in_decode_ms":',
                '"yield_ms":', '"yields":', '"box_ms":', '"thumb_ms":', '"write_ms":',
                '"wrote":true', '"total_ms":', '"read_kb_s":', '"pieces":', '"tiled":',
                '"chunk_kb":32', '"ws":"psram"', '"psram_free_before":', '"psram_used":',
                '"psram_largest_now":', '"fps":', '"prev":{"open":1', '"err":0', '"q":75',
                '"blocks":', '"enc_ms":', '"internal_before":', '"internal_after_open":',
                '"largest_before":', '"largest_after_open":', '"internal_min":'):
        check(fld in bodyj, "the bench's answer carries %s" % fld)
    check(bodyj.count("{") == bodyj.count("}"), "and the JSON is balanced")
    body = ed.ask("bench " + path + " w0")
    check('"wrote":false' in body, "write=0 keeps its meaning in the door's line")

    # -- the allocations, capped: the engine fails clean, it does not fall over --
    ed.ask("reset")
    path, size = new_src()
    ed.ask("memlimit 4096")
    f = ed.kv(ed.ask("conv " + path))
    check(f["err"] == "7" and f["msg"] == "no~memory" and f["mem"] == "0",
          "no PSRAM is a refusal with a name, and every got byte is given back")
    ed.ask("reset")
    path, size = new_src()
    ed.ask("memlimit 579000")
    f = ed.kv(ed.ask("conv " + path))
    check(f["err"] == "7" and f["msg"] == "no~memory" and f["mem"] == "0",
          "one byte shy of the §7 working set is a refusal with a name, and it gives it all back")
    ed.ask("reset")
    path, size = new_src()
    ed.ask("memlimit 600000")
    f = ed.kv(ed.ask("conv " + path))
    check(f["err"] == "0" and f["why"] == "no~memory" and f["pvopen"] == "0",
          "(c)'s buffers missing is (c) closed, not a failed run: (b) still lands")
    ed.ask("reset")
    path, size = new_src()
    ed.ask("memlimit 900000")
    f = ed.kv(ed.ask("conv " + path))
    check(f["err"] == "0", "one notch of headroom and it runs: the budget is a door, not a wall")


    ed.ask("reset")
    path, size = new_src()
    f = ed.kv(ed.ask("conv " + path + " q=200"))
    check(f["enqq"] == "95", "quality is a parameter, clamped to the encoder's own range")

    # -- the hush (gal3 design §4): a route holds this photo, so the conversion gives up at its
    # next piece as a card read error. Nothing lands, nothing leaks, no lock is held. --
    def cache_ls():
        root = os.path.join(tmp, "fx", "sd", "images", FX_SLUG, ".cache")
        return sorted(os.listdir(root)) if os.path.isdir(root) else []

    ed.ask("reset")
    path, size = new_src()
    was = cache_ls()                      # the cache as earlier runs left it
    ed.ask("hush 1 0")
    f = ed.kv(ed.ask("conv " + path))
    check(f["err"] == "5",
          "a held photo's conversion comes back as the card being busy, not the file's fault: %s"
          % f["err"])
    check(f["disc"] == "0" and f["th"] == "0" and f["jpg"] == "0",
          "a hushed conversion writes nothing: disc %s th %s jpg %s"
          % (f["disc"], f["th"], f["jpg"]))
    check(f["mem"] == "0", "and the hush gives every byte of the working set back")
    check(f["locked"] == "0" and f["locks"] == f["unlocks"],
          "the reader gives up holding nothing: %s locks, %s unlocks, locked %s"
          % (f["locks"], f["unlocks"], f["locked"]))
    check(cache_ls() == was and not [x for x in cache_ls() if x.endswith(".tmp")],
          "and the hushed run opened none of the three files it would have written, and left "
          "no .tmp behind: %s against %s" % (cache_ls(), was))

    # -- and it stops within one piece of the word, not when the decode finishes on its own --
    ed.ask("reset")
    path, size = new_src("hushmid.jpg")
    f0 = ed.kv(ed.ask("conv " + path + " chunk=4 w0"))
    n0 = int(f0["pieces"])
    check(f0["err"] == "0" and n0 >= 8,
          "the same take unhushed runs to the end in %d pieces: the mid-run hush has room to bite"
          % n0)
    for kp in (4, 8):
        ed.ask("reset")
        new_src("hushmid.jpg")
        ed.ask("hush 0 %d" % kp)
        f = ed.kv(ed.ask("conv " + path + " chunk=4 w0"))
        check(f["err"] == "5",
              "a hush raised at piece %d stops the decode: err %s" % (kp, f["err"]))
        check(kp - 2 <= int(f["pieces"]) <= kp and int(f["pieces"]) < n0,
              "the stop comes within one piece of the word, not at the end of the file: %d of %d"
              % (int(f["pieces"]), n0))
        check(f["disc"] == "0" and f["th"] == "0" and f["locked"] == "0"
              and f["locks"] == f["unlocks"] and f["mem"] == "0",
              "and the mid-run stop is as clean as the first piece's: locks %s unlocks %s mem %s"
              % (f["locks"], f["unlocks"], f["mem"]))
    ed.ask("reset")


# ---------------------------------------------------------------------------------------
# gal2 §4's fmt seam: the size boundary and the READY walk, pure, on the fmt driver.
# ---------------------------------------------------------------------------------------
def ck_ready_fmt(d):
    """gal_disc_fits is the ONE spelling of 343,784; gal_ready_nth is the numbering the
    imports speak: bounds, the READY filter, and walk order, with the total alongside."""
    def fits(sz):
        return d.ask("fits %d" % sz).split(" ")[1] == "1"
    for sz, want in ((343784, True), (343783, False), (343785, False), (343736, False),
                     (48, False), (0, False), (2 ** 64 - 1, False), (343784 + 2 ** 32, False),
                     (171868, False), (343782, False)):
        check(fits(sz) == want, "gal_disc_fits(%d) is %d: the header plus the payload exactly"
              % (sz, int(want)))

    def nth(spec, i, notot=False, album="-", alts=None):
        t = d.ask("rnth %s %d %s %s %s"
                  % (spec, i, "notot" if notot else "-", album,
                     albs_spec(alts) if alts is not None else "-"))
        return [int(x) for x in t.split(" ")[1:]]

    def row(nm, sz, st):
        return "%s,%d,000000000000,%d,0,0" % (nm, sz, st)

    def rowal(nm, sz, st, al):
        return "%s,%d,000000000000,%d,0,0,%d" % (nm, sz, st, al)

    pend = ";".join(row("p%d" % k, 100, 0) for k in range(4))
    check(nth(pend, 0) == [-1, 0], "an all-PENDING index has no row to show")
    check(nth(pend, 3) == [-1, 0], "and the total is 0 however far past the READY rows i sits")
    one = ";".join([row("a", 1, 0), row("b", 1, 0), row("c", 1, 1)])
    check(nth(one, 0) == [2, 1], "the only READY row is answered by its index, not its order-name")
    mixed = ";".join([row("r%d" % k, 10, s) for k, s in
                      enumerate([0, 1, 2, 3, 1, 4, 1])])
    check(nth(mixed, 0) == [1, 3] and nth(mixed, 1) == [4, 3] and nth(mixed, 2) == [6, 3],
          "mixed statuses: the READY rows 1, 4, 6 are the app's 0, 1, 2")
    check(nth(mixed, 3) == [-1, 3], "one past the READY rows answers -1 with the honest total")
    check(nth(mixed, -1) == [-1, 3] and nth(mixed, -9) == [-1, 3],
          "a negative i answers the total alone — that is ready_count's call")
    check(nth(mixed, 1, notot=True) == [4, -7],
          "no total asked for, none written: the -7 sentinel stands")
    moved = ";".join([row("r%d" % k, 10, s) for k, s in
                      enumerate([1, 0, 0, 1, 4, 1, 2])])
    check(nth(moved, 0) == [0, 3] and nth(moved, 2) == [5, 3],
          "the same statuses in another order answer different indices: walk order rules")
    # gal7-2 §2.3: the same numbering with an album filter on top of the READY one.
    albmix = ";".join(rowal("x%d" % k, 10, s, a) for k, (s, a) in enumerate(
        [(1, 0), (1, 1), (0, 1), (1, 1), (1, 2), (2, 0), (1, 0)]))
    tab = ["Beach", "House"]
    check(nth(albmix, 0, alts=tab) == [0, 5] and nth(albmix, 4, alts=tab) == [6, 5],
          "no filter, all five READY rows: the whole gallery is album -1")
    check(nth(albmix, 0, album=1, alts=tab) == [1, 2]
          and nth(albmix, 1, album=1, alts=tab) == [3, 2],
          "album 1's own numbering: x1 and x3 are its 0 and 1")
    check(nth(albmix, 0, album=0, alts=tab) == [0, 2]
          and nth(albmix, 1, album=0, alts=tab) == [6, 2],
          "the root album counts the loose files by themselves")
    check(nth(albmix, 0, album=2, alts=tab) == [4, 1] and nth(albmix, 1, album=2, alts=tab) == [-1, 1],
          "a one-photo album answers 0 and nothing past it")
    check(nth(albmix, 0, album=5, alts=tab) == [-1, 0],
          "a filter naming a slot the table lacks counts none: the app gets an empty album, not a crash")
    check(nth(albmix, 0, album=2, alts=["Beach"]) == [-1, 0],
          "and a filter the caller's own table cannot name counts none too")


def ck_albums_os(ed):
    """gal7-2's engine half, on the fixture card: the descent's kind rule, the walk's
    table merge, the migration's verdict and apply, and the selection the four new
    imports drive — count, name, photos, select — with the served gen's second term."""
    def kv(cmd):
        return ed.kv(ed.ask(cmd))

    # ---- the descent's one rule (dirkind): ALBUM 1, SKIP 2, OTHER 3 -------------------
    # §71 ruling 2: the tree's own two dot folders are the engine's, so they join "."
    # and ".." in silence rather than landing in folders_bad.
    for nm, want in ((".", 2), ("..", 2), (".cache", 2), (".up", 2), ("Beach", 1),
                     ("IMG 1.jpg", 1), ("._Beach", 3), ("Bad*Name", 3), ("..x", 3),
                     ("a.jpg.tmp", 1)):
        got = ed.ask("dirkind %s" % nm).split(" ")[1]
        check(int(got) == want, "dirkind %s is %d: %s" % (nm, want,
              "a folder the descent opens" if want == 1 else
              "walked past in silence" if want == 2 else "not an album, and it is said so"))
    check(ed.ask("dirkind -").split(" ")[1] == "3", "a null name is OTHER, never a crash")

    # ---- the walk's table merge (amerge): sort, share, and the two refusals -----------
    ed.ask("planestart")
    ids = [int(ed.ask("amerge %s" % n).split(" ")[1]) for n in ("Beach", "Apple")]
    check(ids == [1, 1], "Beach opens slot 1 and Apple sorts ahead of it into slot 1: %s" % ids)
    check(ed.ask("ixalb 1").split(" ", 1)[1].strip() == "Apple"
          and ed.ask("ixalb 2").split(" ", 1)[1].strip() == "Beach",
          "and Beach slid up, the table still sorted")
    check(int(ed.ask("amerge Apple").split(" ")[1]) == 1,
          "the second sighting of a folder shares its slot: one folder, one id")
    check(int(ed.ask("amerge Bad*Name").split(" ")[1]) == -1,
          "a name the photo rule refuses answers -1 and enters nothing")
    check(int(ed.ask("amerge -").split(" ")[1]) == -1, "as does no name at all")
    full = ["f%02d" % i for i in range(12)]
    ids = [int(ed.ask("amerge %s" % n).split(" ")[1]) for n in full]
    check(min(ids) == 3 and max(ids) == 14 and ed.ask("ixstate").split("an=")[1]
          .split()[0] == "15",
          "twelve more fill the table to fourteen names and the root: ids %s..%s"
          % (min(ids), max(ids)))
    check(int(ed.ask("amerge zz").split(" ")[1]) == 15,
          "the fifteenth folder still finds a slot: the root's own is not counted")
    check(int(ed.ask("amerge last").split(" ")[1]) == -2,
          "the sixteenth name is -2: folders_more tallies it, the card never sees it")
    check(int(ed.ask("amerge Apple").split(" ")[1]) == 1,
          "a full table still shares a name it already holds: one folder, one id, no eviction")
    check(ed.ask("ixalb 1").split(" ", 1)[1].strip() == "Apple"
          and ed.ask("ixalb 2").split(" ", 1)[1].strip() == "Beach"
          and ed.ask("ixalb 15").split(" ", 1)[1].strip() == "zz",
          "and the fifteen names stand where the sort put them")

    # ---- the fixture table set (ixalbs) and the migration verdict ---------------------
    check(ed.ask("ixalbs Beach;House").split(" ")[1] == "3", "a two-name set is three slots")
    check(ed.ask("ixalbs Beach;Beach").split(" ")[1] == "-1"
          or ed.ask("ixalbs Beach;Beach").split(" ")[1] == "2",
          "a spec of one name twice answers the shared slot or refuses, never two slots")
    check(ed.ask("ixalbs Bad*Name").split(" ")[1] == "-1", "and a refused name refuses the set")
    check(ed.ask("ixalbs " + ";".join("a%d" % i for i in range(16))).split(" ")[1] == "-2",
          "sixteen names do not fit beside the root: the set is refused whole")
    for fmt, seen, want in ((1, 0, 0), (1, 1, 1), (0, 0, 1), (3, 0, 1), (2, 0, 1)):
        got = ed.ask("migverdict %d %d" % (fmt, seen)).split(" ")[1]
        check(int(got) == want,
              "verdict(fmt=%d, folders=%d) is %s: %s" % (fmt, seen, got,
              "upgrade in place" if want == 0 else "re-walk"))

    # ---- the apply half: a v1 index re-keys without moving anything else --------------
    ed.ask("planestart")
    ed.ask("ixset 7 a.jpg,10,000000000000,1,0,0,3;b.jpg,10,000000000001,0,0,0,1")
    ed.ask("ixalbs Beach;House")
    f = kv("fxmigapply 1")
    check(f["fmt"] == "2" and f["an"] == "1" and f["count"] == "2" and f["r0al"] == "0",
          "the upgrade re-keys to two rows at album zero under a root-only table: %s" % f)
    check(ed.ask("ixalb 1").split(" ", 1)[1].strip() == "-",
          "and the adopted table is gone: slot 1 does not exist to name")
    check(ed.ask("ixgen").split(" ")[1] == "7",
          "the served gen did not move: an upgrade re-keys the cache, it did not change the gallery")

    # ---- the selection: count, name, photos, select, and the gen's second term --------
    ed.ask("planestart")
    ed.ask("ixset 7 a.jpg,10,000000000000,1,0,0,0;b.jpg,10,000000000001,1,0,0,1;"
           "c.jpg,10,000000000002,1,0,0,1;d.jpg,10,000000000003,0,0,0,1;e.jpg,10,"
           "000000000004,1,0,0,0")
    ed.ask("ixalbs Beach")
    check(ed.ask("selcount").split(" ")[1] == "2", "two albums: the root and Beach")
    f = kv("selname 0")
    check(f["rc"] == "0" and f["name"] == "",
          "the root's name is the empty string the app spells Gallery: %s" % f)
    f = kv("selname 1 80")
    check(f["rc"] == "5" and f["name"] == "Beach", "Beach answers its five bytes verbatim: %s" % f)
    f = kv("selname 1 5")
    check(f["rc"] == "-1002",
          "a cap that cannot hold the name and its NUL is refused whole, not cut short: %s" % f)
    f = kv("selname 1 6")
    check(f["rc"] == "5" and f["name"] == "Beach", "the exact fit — five bytes and a NUL — writes")
    f = kv("selname 2")
    check(f["rc"] == "-1001", "slot 2 of a two-slot table is NO_ALBUM, not a crash")
    check(ed.ask("selphotos 1").split(" ")[1] == "2",
          "Beach holds two READY photos: b and c, the PENDING one not counted")
    check(ed.ask("selphotos 0").split(" ")[1] == "2", "the root holds a and e")
    check(ed.ask("selphotos 5").split(" ")[1] == "-1001", "and a slot the table lacks counts none")
    f = kv("sel 1")
    check(f["rc"] == "0" and f["rcount"] == "2", "selecting Beach shows its two: %s" % f)
    g1 = f["gen"]
    check(int(g1) == 8, "and the served gen moved once, the selection's term: %s" % f["gen"])
    f = kv("sel 1")
    check(f["rc"] == "0" and f["gen"] == g1,
          "selecting the album already selected answers OK and moves nothing at all: %s" % f)
    f = kv("sel 0")
    check(f["rc"] == "0" and int(f["gen"]) == int(g1) + 1 and f["rcount"] == "2",
          "back to the root: the gen moves again, the root has its own two: %s" % f)
    f = kv("sel 9")
    check(f["rc"] == "-1001" and f["gen"] != g1 and int(f["gen"]) == int(g1) + 1,
          "a select of an album that is not there is NO_ALBUM and moves nothing: %s" % f)
    f = kv("sel -2")
    check(f["rc"] == "-1001", "and a negative id is the same refusal, not an underflow")


def ck_owner_cold(exe, tmp):
    """§71, Gold 2026-11-22: every owner door a photo app can reach before the engine stands up
    (its start calls album_count) answers without the engine's lock — on the device that lock is
    a mutex not yet made, and the boot asserted. A fresh driver is an engine never started."""
    cold = EngineD(exe, tmp, os.path.join(tmp, "fx"))
    try:
        got = [cold.ask("oisown album_app"), cold.ask("ouse album_app"), cold.ask("oforget album_app"),
               cold.ask("ounclaim"), cold.ask("oclaim album_app")]
        n = cold.ask("ocold")
    finally:
        cold.close()
    check(got[0] == "oisown 0 0 -" and got[1] == "ouse 0" and got[4] == "oclaim %d" % 0x101,
          "§71: before the engine starts, nobody owns it, a use is refused and a claim is NO_MEM (%s)" % got)
    check(n == "ocold 0",
          "§71: and not one of the owner doors took the engine's lock before it existed (%s)" % n)


def ck_owner(ed, tmp):
    """§71.5: one photo app's tree at a time — use, forget, claim, the switch, and a plane read
    asked of one owner's tree refused after the switch."""
    def st():
        return ed.kv(ed.ask("ostate"))

    def spec(nm, size, status=1):
        return "%s,%d,%s,%d,0,0" % (nm, size, key_of(nm, size), status)

    lease_boot(ed)
    fp = ed.ask("fxpath other_app 0123456789ab .disc").split()
    check(len(fp) > 2 and fp[1] == "1" and fp[2].endswith("images|other_app|.cache|0123456789ab.disc"),
          "§71.3: a cache path is the asking app's tree, never the owner's (%s)" % fp)
    check(ed.ask("fxpath ..|x 0123456789ab .disc").split()[1] == "0",
          "§71.3: a cache path for a slug that is not one is refused")
    s0 = st()
    check(s0["owner"] == FX_SLUG and s0["applied"] == FX_SLUG
          and s0["dir"] == "/sd/images/" + FX_SLUG,
          "§71: the fixture's app owns the engine, its originals at /sd/images/<slug> (%s)" % s0)
    check(ed.ask("ouse " + FX_SLUG) == "ouse 1" and st()["epoch"] == s0["epoch"]
          and st()["jobs"] == s0["jobs"], "§71: the same owner again is true and changes nothing")
    for bad in ("../x", "A", "a/b", "-"):
        check(ed.ask("ouse " + bad) == "ouse 0" and st() == s0,
              "§71: use refuses a slug that is not one (%r) and changes nothing" % bad)

    ed.ask("ixset 7 " + spec("a.jpg", 1000) + " " + spec("b.jpg", 2000))
    s1 = st()
    check(s1["count"] == "2", "the fixture index holds two rows before the switch (%s)" % s1)
    check(ed.ask("ouse other_app") == "ouse 1", "§71: use of another photo app is true")
    s2 = st()
    check(s2["owner"] == "other_app" and s2["applied"] == FX_SLUG,
          "§71: the owner moves at once; the worker applies it between jobs (%s)" % s2)
    check(s2["count"] == "0" and s2["albums"] == "1" and s2["sel"] == "0",
          "§71: the served index is emptied at the switch: no rows, the root album, selection 0")
    check(int(s2["epoch"]) == int(s1["epoch"]) + 1 and s2["gen"] != s1["gen"],
          "§71: the switch moves the epoch and the generation")
    check(s2["prev"] == "3" and s2["last"] == "0",
          "§71: the switch is sent to the worker, then a full pass of the new tree (%s)" % s2)
    check(s2["convstop"] == "1" and int(s2["resets"]) == int(s1["resets"]) + 1,
          "§71: a running conversion is told to stop and the walk's tallies reset")
    ed.ask("oapply")
    s3 = st()
    check(s3["applied"] == "other_app" and s3["dir"] == "/sd/images/other_app"
          and s3["convstop"] == "0" and int(s3["frees"]) == int(s2["frees"]) + 1,
          "§71: applied, the folders are the new app's and the old tree's RAM is freed (%s)" % s3)

    ed.ask("oforget " + FX_SLUG)
    check(st() == s3, "§71: forgetting an app that is not the owner changes nothing")
    ed.ask("oforget other_app")
    s4 = st()
    check(s4["owner"] == "-" and s4["count"] == "0" and int(s4["epoch"]) == int(s3["epoch"]) + 1
          and s4["last"] == "3", "§71: forgetting the owner leaves no owner and sends the switch (%s)" % s4)
    ed.ask("oapply")
    s5 = st()
    check(s5["applied"] == "-" and s5["dir"] == "-",
          "§71: with no owner the engine has no tree at all (%s)" % s5)
    check(ed.ask("oisown other_app") == "oisown 0 0 -", "§71: no owner is nobody's")

    ed.ask("oforce " + FX_SLUG)
    ed.ask("oglass 1")
    s6 = st()
    check(ed.ask("oclaim zz_app") == "oclaim %d" % 0x103 and st() == s6,
          "§71: a claim while another photo app is on the glass is INVALID_STATE, nothing moves")
    ed.ask("oglass 0")
    check(ed.ask("oclaim " + FX_SLUG) == "oclaim 0" and st()["claimed"] == FX_SLUG,
          "§71: the owner's own claim is granted at once")
    check(ed.ask("ouse b_app") == "ouse 0" and st()["deferred"] == "b_app"
          and st()["owner"] == FX_SLUG, "§71: a use under another app's claim waits")
    ed.ask("ouse c_app")
    check(st()["deferred"] == "c_app", "§71: the latest waiting use wins")
    ed.ask("ounclaim")
    s7 = st()
    check(s7["claimed"] == "-" and s7["deferred"] == "-" and s7["owner"] == "c_app",
          "§71: the unclaim applies the waiting use (%s)" % s7)
    ed.ask("oforce " + FX_SLUG)
    check(ed.ask("oclaim " + FX_SLUG) == "oclaim 0", "§71: the owner claims its own window")
    ed.ask("oforget " + FX_SLUG)
    f1 = st()
    check(f1["owner"] == "-" and f1["applied"] == FX_SLUG and f1["last"] == "3",
          "§71: a forget of the claimed app moves the owner and sends the switch (%s)" % f1)
    ed.ask("oapply")
    f2 = st()
    check(f2["applied"] == FX_SLUG and f2["dir"] == "/sd/images/" + FX_SLUG,
          "§71: the worker never applies a switch inside another app's window (%s)" % f2)
    ed.ask("ounclaim")
    f3 = st()
    check(f3["claimed"] == "-" and f3["last"] == "3" and int(f3["jobs"]) == int(f2["jobs"]) + 1,
          "§71: the unclaim sends the switch the window held off (%s)" % f3)
    ed.ask("oapply")
    check(st()["applied"] == "-", "§71: after the window the forget lands: no tree")
    check(ed.ask("oclaim ../x") == "oclaim %d" % 0x102, "§71: a claim of a bad slug is INVALID_ARG")
    ed.ask("oforce " + FX_SLUG)
    check(ed.ask("oclaim d_app") == "oclaim %d" % 0x107 and st()["claimed"] == "-",
          "§71: a claim the worker never applied times out and gives the window back")

    # a plane read asked of one owner's tree is refused once the owner moved
    lease_boot(ed)
    lease_disc(tmp)
    ed.ask("ixset 7 " + spec("a.jpg", LEASE_SZ))
    ed.ask("planereq 0 0")
    ed.ask("ouse other_app")
    ed.ask("planeserve")
    pl = ed.kv(ed.ask("planepoll 0"))
    check(pl.get("state") == "4" and pl.get("why") == "3",
          "§71: a plane asked before the switch is FAIL/STALE, nothing read (%s)" % pl)
    lease_boot(ed)


def ck_plane(ed, tmp):
    """The PLANE job end to end on the fake card: the cycle, every refusal, the
    abandonment and the READY seam. Design §4's steps 1-6, told against python."""
    fx = os.path.join(tmp, "fx")
    cache = os.path.join(fx, "sd", "images", FX_SLUG, ".cache")
    SZ = 40000
    PIECES = 11                       # ceil(343736 / 32768) — ruling 15 (restored 2026-11-19)
    LOCKS = PIECES + 3               # the boundary hold, the seek, and the close: each one
                                     # lap of its own, each with its tick after the release

    def disc(name, size, seed=7, hdr_size=None, magic=b"GAL1", crc=None,
             extra=b"", trunc=0):
        key = key_of(name, size)
        h = hdr_ref(0, hdr_size if hdr_size is not None else size, 800, 600,
                    0.5, 0.5, 1.0, 0, 1, 1, crc=crc, magic=magic)
        px = lcg_run(seed, PAYLOAD // 2)                # the disc's kept pixels, row spans first
        pay = struct.pack("<%dH" % len(px), *px)
        blob = h + pay + extra
        if trunc:
            blob = blob[:-trunc]
        os.makedirs(cache, exist_ok=True)
        with open(os.path.join(cache, key + ".disc"), "wb") as f:
            f.write(blob)
        return key, pay

    def spec(nm, size, status=1):
        return "%s,%d,%s,%d,0,0" % (nm, size, key_of(nm, size), status)

    def clean(mounted=1, usb=0):
        ed.ask("reset")
        ed.ask("planestart")
        ed.ask("fxmount %d" % mounted)
        ed.ask("fxusb %d" % usb)

    # -- before any worker stands: the seam answers states, and only states --
    ed.ask("reset")
    check(ed.ask("rcount").split(" ")[1] == "0",
          "orb_photo_ready_count with no worker answers 0, never a card error")
    check("rc=257" in ed.ask("planereq 0 0"),
          "plane_request before the start is ESP_ERR_NO_MEM, like its siblings")
    check(ed.ask("planepoll 0") == "planepoll state=0 why=0",
          "poll on a table nobody started answers FREE with no why")

    # -- bounded arguments, and the snapshot the entry keeps --
    clean()
    ed.ask("ixset 7 " + spec("a.jpg", SZ))
    for line, what in (("planereq -1 0", "a slot below zero"),
                       ("planereq 8 0", "a slot past ORB_APP_CAP"),
                       ("planereq 0 0 nullrow", "a NULL row"),
                       ("planereq 0 0 nullplane", "a NULL plane"),
                       ("planereq 0 5", "a row whose key the cache could not name")):
        check("rc=258" in ed.ask(line), "%s is ESP_ERR_INVALID_ARG, answered at once" % what)
    check(ed.ask("planeserve") == ("planeserve slot=-1 seq=0 locks=0 unlocks=0 yields=0 viol=0 "
                  "hold=0 read=0 copy=0 expand=0"),
          "no job recorded, no serve: the queue is the only way in")

    # -- the happy read: the seeded pattern lands at row 0, one-shot OK, corners cleared --
    key, pay = disc("a.jpg", SZ)
    ed.ask("planeseed 165")
    f = ed.kv(ed.ask("planereq 0 0"))
    check(f["rc"] == "0" and f["state"] == "1" and f["seq"] == "1" and f["mine"] == "1",
          "the entry stands BUSY with the caller's plane, key and size snapshotted (%s)" % f)
    check(f["key"] == key and f["name"] == "a.jpg" and f["size"] == str(SZ),
          "the snapshot is the row's own triple, not a pointer to it")
    s = ed.kv(ed.ask("planeserve"))
    check(s["slot"] == "0" and s["seq"] == "1", "the PLANE job is served with the stamped seq")
    check(s["locks"] == str(LOCKS) and s["unlocks"] == str(LOCKS) and s["yields"] == str(LOCKS),
          "one hold per piece, the release and a tick each, no lap forgotten "
          "(locks %s yields %s)" % (s["locks"], s["yields"]))
    check(s["viol"] == "0", "the piece loop's cadence stays the engine's own")
    i = ed.kv(ed.ask("planeinfo 0"))
    check(i["state"] == "3" and i["why"] == "0", "the standing state after a clean read is OK")
    p = ed.kv(ed.ask("planepoll 0"))
    check(p["state"] == "3" and p["why"] == "0", "poll answers OK once, with no why")
    check(ed.kv(ed.ask("planeinfo 0"))["state"] == "0",
          "adopting the OK flipped the entry to FREE: the result leaves exactly once")
    check(ed.kv(ed.ask("planepoll 0"))["state"] == "0", "the second poll sees only FREE")
    check(ed.ask("ixgen").split(" ")[1] == "7", "a served-ready read moves nothing in the index")
    x0, x1 = disc_span(0)
    out = os.path.join(tmp, "plane_row0.bin")
    ed.ask("plane0 %s" % out)
    got = open(out, "rb").read()
    want = bytes(x0 * 2) + pay[:(x1 - x0 + 1) * 2] + bytes((D - 1 - x1) * 2)
    check(got == want, "row 0 of the expanded square is the disc's own row 0 at its span, "
                       "corners back to black: the payload landed at the plane's head")

    # -- the boundary: one byte either way is a USB host's edit, not our render --
    for extra, trunc, what in ((b"\x00", 0, "one byte long"), (b"", 1, "one byte short")):
        clean()
        ed.ask("ixset 7 " + spec("a.jpg", SZ))
        disc("a.jpg", SZ, extra=extra, trunc=trunc)
        ed.ask("planereq 0 0")
        s = ed.kv(ed.ask("planeserve"))
        check(s["slot"] == "0" and s["locks"] == "1" and s["unlocks"] == "1" and s["yields"] == "1",
              "the %s refusal costs the boundary hold alone: §4.3 before any payload (%s)"
              % (what, s))
        p = ed.kv(ed.ask("planepoll 0"))
        check(p["state"] == "4" and p["why"] == "2",
              "a stat %s is FAIL/READ: the size is the boundary, host-pinned" % what)
        check(ed.kv(ed.ask("planeinfo 0"))["state"] == "0",
              "and the FAIL is one-shot too: poll dropped it, the entry is FREE")
        check(ed.ask("ixrow 0").split(" ", 1)[1] == "a.jpg,%d,1,0,0" % SZ,
              "a FAIL/READ leaves the row READY: the file is there, the read was not")
        check(ed.ask("jobtake").endswith("-"),
              "and posts nothing: a truncation is retried by the next show, not by a re-render")

    for magic, crc, what in ((b"GAL2", None, "a header magic that is not GAL1"),
                             (b"GAL1", 0xDEADBEEF, "a header whose crc does not close")):
        clean()
        ed.ask("ixset 7 " + spec("a.jpg", SZ))
        disc("a.jpg", SZ, magic=magic, crc=crc)
        ed.ask("planereq 0 0")
        ed.ask("planeserve")
        p = ed.kv(ed.ask("planepoll 0"))
        check(p["state"] == "4" and p["why"] == "2",
              "%s is FAIL/READ before the payload: G1's parse owns the verdict" % what)
        check(ed.ask("jobtake").endswith("-"), "a header refused leaves nothing re-queued")

    # -- the STALE flip: the row heals, the gen moves, the ONE job rides --
    clean()
    ed.ask("ixset 7 a.jpg,%d,%s,1,7,2" % (SZ, key_of("a.jpg", SZ)))   # READY, WRITE, fails 2:
                                                  # the ladder gave up on its (c): a real row's shape
    disc("a.jpg", SZ, hdr_size=SZ + 1)
    ed.ask("planereq 0 0")
    ed.ask("planeserve")
    p = ed.kv(ed.ask("planepoll 0"))
    check(p["state"] == "4" and p["why"] == "3",
          "a header naming another original is FAIL/STALE, and nothing read into the plane")
    r = ed.ask("ixrow 0").split(" ", 1)[1]
    check(r == "a.jpg,%d,0,0,0" % SZ,
          "the served row went PENDING with its whole debt cleared - fails 2, the WRITE reason - "
          "and its size kept: %s" % r)
    check(ed.ask("ixgen").split(" ")[1] == "8",
          "the flip moved the generation where orb_photo_gen() reads it")
    j = ed.ask("jobtake").split(" ")
    check(j[1] == "kind=1" and j[2] == "slot=0",
          "a GAL_JOB_ONE for the name rode the pending-name machinery")
    check(ed.ask("jobtake").endswith("-"), "and exactly one job, not a re-walk request")
    check(ed.kv(ed.ask("planeinfo 0"))["state"] == "0", "the entry rests at FREE after the drop")

    # -- ruling 16: the card the worker may not touch answers NOCARD, not a spin --
    for flag, what in (("fxmount 0", "unmounted"), ("fxusb 1", "the MSC window")):
        clean()
        ed.ask("ixset 7 " + spec("a.jpg", SZ))
        disc("a.jpg", SZ)
        ed.ask("planereq 0 0")
        ed.ask(flag)
        s = ed.kv(ed.ask("planeserve"))
        check(s["locks"] == "0" and s["unlocks"] == "0", "%s: the refusal takes no card lap at all" % what)
        p = ed.kv(ed.ask("planepoll 0"))
        check(p["state"] == "4" and p["why"] == "1", "%s answers FAIL/NOCARD and parks" % what)

    # -- abandoned between the pieces: done at the next look, nothing adopted --
    clean()
    ed.ask("ixset 7 " + spec("a.jpg", SZ))
    disc("a.jpg", SZ)
    ed.ask("planeseed 119")
    ed.ask("planereq 0 0")
    ed.ask("fxabandon 0 3")          # the third release: the first payload piece's own
    s = ed.kv(ed.ask("planeserve"))
    check(s["slot"] == "0" and s["locks"] == "4" and s["unlocks"] == "4" and s["yields"] == "4",
          "the caller walked after one piece: the read stopped at the look between pieces, and "
          "the file was still closed under its own hold (%s)" % s)
    p = ed.kv(ed.ask("planepoll 0"))
    check(p["state"] == "0" and p["why"] == "0",
          "an abandoned read ends at FREE with nothing to adopt — the orphan contract")
    check(ed.ask("jobtake").endswith("-"),
          "a walk the caller asked for re-queues nothing: the row is not the broken thing")
    check(os.path.exists(os.path.join(cache, key_of("a.jpg", SZ) + ".disc")),
          "and the sidecar stands: an abandoned read is a caller leaving, not a file going bad")

    # -- abandoned before the dequeue: the job costs the card nothing at all --
    clean()
    ed.ask("ixset 7 " + spec("a.jpg", SZ))
    disc("a.jpg", SZ)
    ed.ask("planereq 0 0")
    ed.ask("planeabandon 0")
    check(ed.kv(ed.ask("planeinfo 0"))["state"] == "2", "BUSY answered ABANDON: marked, not read")
    s = ed.kv(ed.ask("planeserve"))
    check(s["locks"] == "0" and s["unlocks"] == "0", "an ABANDON job dequeued never reaches the card")
    check(ed.kv(ed.ask("planeinfo 0"))["state"] == "0",
          "and it completes to FREE at the dequeue, the plane its caller's again")
    check(ed.ask("planeabandon 0") == "ok" and
          ed.kv(ed.ask("planeinfo 0"))["state"] == "0", "abandon of a FREE entry is a no-op")

    # -- re-arm over BUSY: newest wins, the older job turned away without a card touch --
    clean()
    ed.ask("ixset 7 " + spec("a.jpg", SZ))
    disc("a.jpg", SZ)
    ed.ask("planeseed 204")
    ed.ask("planereq 0 0")
    f = ed.kv(ed.ask("planereq 0 0"))
    check(f["state"] == "1" and f["seq"] == "2", "a BUSY entry re-arms in place, seq bumped")
    s1 = ed.kv(ed.ask("planeserve"))
    check(s1["seq"] == "1" and s1["locks"] == "0",
          "the superseded job is turned away at the re-check: no card, no state written")
    check(ed.kv(ed.ask("planeinfo 0"))["state"] == "1", "the newer ask still owns the entry")
    s2 = ed.kv(ed.ask("planeserve"))
    check(s2["seq"] == "2" and s2["locks"] == str(LOCKS), "the newest job serves whole")
    check(ed.kv(ed.ask("planepoll 0"))["state"] == "3", "and its result is the one on offer")
    check(ed.kv(ed.ask("planeinfo 0"))["mine"] == "1", "the re-armed entry kept the caller's plane")

    # -- a full queue: the item drops as elsewhere and the entry sits BUSY, not wedged --
    clean()
    ed.ask("ixset 7 " + spec("a.jpg", SZ))
    disc("a.jpg", SZ)
    ed.ask("fxqfull 1")
    f = ed.kv(ed.ask("planereq 0 0"))
    check(f["rc"] == "0",
          "the call answers OK: a full queue is the worker's news, not the caller's error")
    check(ed.ask("jobtake").endswith("-"), "the dropped item is dropped, as the debug line says")
    check(ed.kv(ed.ask("planeserve"))["slot"] == "-1", "nothing parked, nothing served")
    p = ed.kv(ed.ask("planepoll 0"))
    check(p["state"] == "0" and p["why"] == "0",
          "the entry went back to FREE rather than standing BUSY with no job behind it: that is "
          "how the caller is told to ask again")
    check(ed.ask("ixrow 0").split(" ", 1)[1] == "a.jpg,%d,1,0,0" % SZ,
          "and the row kept its READY: §4.1's full queue leaves the index exactly as it found it")
    ed.ask("fxqfull 0")
    f = ed.kv(ed.ask("planereq 0 0"))
    check(f["seq"] == "2", "the next ask re-posts, the fresh one owning the seq counter")
    s = ed.kv(ed.ask("planeserve"))
    check(s["locks"] == str(LOCKS) and ed.kv(ed.ask("planepoll 0"))["state"] == "3",
          "and the read completes whole once the queue could take it")

    # -- two slots ask: the recorder serves them one at a time, each to its own file --
    clean()
    ed.ask("ixset 7 %s;%s" % (spec("a.jpg", SZ), spec("b.jpg", 50000)))
    disc("a.jpg", SZ)
    disc("b.jpg", 50000)
    f0 = ed.kv(ed.ask("planereq 0 0"))
    f3 = ed.kv(ed.ask("planereq 3 1"))
    check(f0["seq"] == "1" and f3["seq"] == "2" and f3["slot"] == "3",
          "one seq counter stamps both asks, each to its own slot")
    s0 = ed.kv(ed.ask("planeserve"))
    s1 = ed.kv(ed.ask("planeserve"))
    check(s0["slot"] == "0" and s1["slot"] == "3", "the queue's order serves both, one at a time")
    check(s1["locks"] == str(2 * LOCKS), "each read takes its own laps, nothing shared")
    check(ed.kv(ed.ask("planepoll 3"))["state"] == "3" and
          ed.kv(ed.ask("planepoll 0"))["state"] == "3", "both planes stand OK, per slot")

    # -- the READY seam at the API: count, order, bounds, and out left alone --
    clean()
    ed.ask("ixset 9 %s;%s;%s" % (spec("a.jpg", SZ, 0), spec("b.jpg", SZ, 1), spec("c.jpg", SZ, 1)))
    check(ed.ask("rcount").split(" ")[1] == "2", "ready_count answers the READY rows under the lock")
    rr = ed.ask("rrow 0").split(" ", 1)[1].split(",")
    check(rr[0] == "b.jpg" and rr[2] == "1", "ready_row 0 is the first READY row in walk order")
    rr = ed.ask("rrow 1").split(" ", 1)[1].split(",")
    check(rr[0] == "c.jpg", "the second ready_row walks the filter, not the index")
    rr = ed.ask("rrow 2").split(" ", 1)[1].split(",")
    check(rr[0] == "-" and rr[2] == "9", "one past the answer is false with out untouched")
    check(ed.ask("rrow -1").split(" ", 1)[1].split(",")[0] == "-", "a negative index is outside too")
    check(ed.ask("ixgen").split(" ")[1] == "9", "the READY seam reads the index and moves nothing")
    ed.ask("cacherm %s .disc" % key_of("a.jpg", SZ))
    ed.ask("planereq 0 0")           # no .disc stands for this row: gone is a read error, not a spin
    s = ed.kv(ed.ask("planeserve"))
    check(s["slot"] == "0" and s["locks"] == "1" and s["yields"] == "1",
          "a missing .disc costs the boundary hold alone: §4.3 answers before it reaches for a job")
    p = ed.kv(ed.ask("planepoll 0"))
    check(p["state"] == "4" and p["why"] == "2", "gone is FAIL/READ too, one-shot like the rest")
    check(ed.ask("jobtake").endswith("-"),
          "and a row that is not READY is left exactly as the pass had it")



# When true, ck_peek stops after its fmt-binary half: the mutation runner reuses
# that half on a mutated orb_photo_fmt.c, where the engine half is meaningless.
FMT_ONLY_RUN = [False]

def ck_sheet(ed, tmp):
    """gal8 (owner, 2026-11-20): the thumbnail sheet, cache/thumbs.bin, on the fixture's card.
    A heal writes one well-formed record (the .th encoded at 96 px, quality 70); a key it holds,
    a short .th or a missing one writes nothing; forget then heal appends and the last record
    wins; a reload reads what the file holds; a cut tail is written over; a compaction keeps
    exactly the live keys' last records, only once the dead are the larger part."""
    fx = os.path.join(tmp, "fx")
    cache = os.path.join(fx, "sd", "images", FX_SLUG, ".cache")
    sheet = os.path.join(cache, "thumbs.bin")
    TH = 96 * 96 * 2
    JPG = 96 * 96 // 8 + 70 * 10 + 16               # the fixture encoder's size for 96 px, q 70

    def clean():
        ed.ask("reset")
        ed.ask("planestart")
        ed.ask("fxmount 1")
        ed.ask("fxusb 0")
        os.makedirs(cache, exist_ok=True)
        if os.path.exists(sheet):
            os.remove(sheet)
        ed.ask("sheetreset")

    def th(key, n=TH):
        with open(os.path.join(cache, key + ".th"), "wb") as f:
            f.write(bytes((i * 7) & 0xFF for i in range(n)))

    def records():
        out, b = [], open(sheet, "rb").read() if os.path.exists(sheet) else b""
        at = 0
        while at + 16 <= len(b) and b[at:at + 2] == b"TH":
            n = b[at + 14] | b[at + 15] << 8
            if at + 16 + n > len(b):
                break
            out.append((b[at + 2:at + 14].decode(), n))
            at += 16 + n
        return out, len(b)

    heal = lambda k: int(ed.ask("sheetheal " + k).split()[1])
    k1, k2, k3, k4 = "a1a1a1a1a1a1", "b2b2b2b2b2b2", "c3c3c3c3c3c3", "d4d4d4d4d4d4"
    clean()
    th(k1)
    check(heal(k1) == 1 and records() == ([(k1, JPG)], 16 + JPG),
          "a heal appends one record: TH, the key, the JPEG's length, the JPEG (%r)" % (records(),))
    raw = open(sheet, "rb").read()
    check(raw[:2] == b"TH" and raw[2:14] == k1.encode() and raw[14] | raw[15] << 8 == JPG,
          "the header is the format's own sixteen bytes")
    check(heal(k1) == 0 and records()[1] == 16 + JPG, "a key the sheet holds is not appended again")
    th(k2, TH - 2)
    check(heal(k2) == 0 and heal(k3) == 0 and records()[1] == 16 + JPG,
          "a short .th, or none at all, writes nothing (the photo waits for its render)")
    th(k2)
    check(heal(k2) == 1 and [r[0] for r in records()[0]] == [k1, k2], "a second photo appends after")
    ed.ask("sheetforget " + k1)
    check(heal(k1) == 1 and [r[0] for r in records()[0]] == [k1, k2, k1],
          "forget (a new crop) then heal appends the key again: the last record is its thumbnail")
    ed.ask("sheetreset")
    check(heal(k1) == 0 and heal(k2) == 0, "after a reboot the directory read back from the file holds both")
    good = records()[1]                                  # the good part, before the cut tail
    with open(sheet, "ab") as f:
        f.write(b"TH" + b"zz" * 6 + b"\x10\x00" + b"garbage")      # a header that does not parse
    ed.ask("sheetreset")
    th(k4)
    check(heal(k4) == 1 and [r[0] for r in records()[0]] == [k1, k2, k1, k4]
          and os.path.getsize(sheet) == good + 16 + JPG,
          "a cut tail ends the good part, and the next append writes over it")
    check(int(ed.ask("sheetcompact " + ",".join((k2, k4))).split()[1]) == 0
          and len(records()[0]) == 4, "a few dead bytes are not worth a rewrite")
    for _ in range(80):                                  # crops edited eighty times over
        ed.ask("sheetforget " + k1)
        heal(k1)
    before = len(records()[0])
    check(int(ed.ask("sheetcompact " + ",".join((k2, k4))).split()[1]) == 1,
          "with the dead the larger part (%d records), the sheet is rewritten" % before)
    recs, size = records()
    check(sorted(r[0] for r in recs) == sorted([k2, k4]) and size == 2 * (16 + JPG)
          and not os.path.exists(os.path.join(cache, "thumbs.tmp")),
          "only the live keys' records stand, whole, and no temp file is left (%r)" % (recs,))
    check(heal(k2) == 0 and heal(k4) == 0 and heal(k1) == 1,
          "the rewrite's directory is read again: the live are held, a dropped key heals anew")


def ck_peek(ed, tmp, d):
    """gal6 §2/§3/§6: the quick look's own file. The pure geometry against python,
    the header as its own signature, the serve that reads it (and the plate it falls
    back to), and the heal that rebuilds it from a plate on hand."""
    fx = os.path.join(tmp, "fx")
    cache = os.path.join(fx, "sd", "images", FX_SLUG, ".cache")
    PEEK = 233
    PEEK_SQ = PEEK * PEEK
    PEEK_PAY = 85954
    SZ = 40000

    def clean():
        ed.ask("reset")
        ed.ask("planestart")
        ed.ask("fxmount 1")
        ed.ask("fxusb 0")

    def mkrand(n, seed):
        s = seed & 0xFFFFFFFF
        out = bytearray()
        for _ in range(n):
            s = (s * 1103515245 + 12345) & 0xFFFFFFFF
            out += struct.pack("<H", (s >> 8) & 0xFFFF)
        return bytes(out)

    def peek_hdr(size):
        return hdr_ref(0, size, 800, 600, 0.5, 0.5, 1.0, 0, 1, 1,
                       side=PEEK, payload=PEEK_PAY)

    def disc_blob(size, seed=7, hdr_size=None):
        return (hdr_ref(0, hdr_size if hdr_size is not None else size, 800, 600,
                        0.5, 0.5, 1.0, 0, 1, 1) + mkrand(PAYLOAD // 2, seed))

    def put(name, size, blob, ext=".peek"):
        os.makedirs(cache, exist_ok=True)
        k = key_of(name, size)
        with open(os.path.join(cache, k + ext), "wb") as f:
            f.write(blob)
        return k

    def spec(nm, size, status=1):
        return "%s,%d,%s,%d,0,0" % (nm, size, key_of(nm, size), status)

    def boxdown(sq):
        out = []
        for y in range(PEEK):
            for x in range(PEEK):
                px = [sq[(2 * y) * D + 2 * x], sq[(2 * y) * D + 2 * x + 1],
                      sq[(2 * y + 1) * D + 2 * x], sq[(2 * y + 1) * D + 2 * x + 1]]
                r = sum((v >> 11) & 31 for v in px)
                g = sum((v >> 5) & 63 for v in px)
                b = sum(v & 31 for v in px)
                out.append((((r + 2) >> 2) << 11) | (((g + 2) >> 2) << 5) | ((b + 2) >> 2))
        return out

    def peek_pay(seed=7):
        """the .peek payload of the plate: expand the disc, box down, cut at 233"""
        pay = mkrand(PAYLOAD // 2, seed)
        sq = [0] * (D * D)
        at = 0
        for y in range(D):
            x0, x1 = disc_span(y, D)
            for x in range(x0, x1 + 1):
                sq[y * D + x] = struct.unpack_from("<H", pay, at)[0]
                at += 2
        pk = boxdown(sq)
        out = bytearray()
        for y in range(PEEK):
            x0, x1 = disc_span(y, PEEK)
            for x in range(x0, x1 + 1):
                out += struct.pack("<H", pk[y * PEEK + x])
        return bytes(out)

    def serve_row0(pay):
        """row 0 of the plane after expand(233) and the doubling, from the file's payload"""
        x0, x1 = disc_span(0, PEEK)
        n = x1 - x0 + 1
        r233 = [0] * PEEK
        for i in range(n):
            r233[x0 + i] = struct.unpack_from("<H", pay, 2 * i)[0]
        return struct.pack("<466H", *[r233[x // 2] for x in range(D)])

    # ---- the pure geometry, against a second pair of hands ------------------
    out = os.path.join(tmp, "pk233.bin")
    ln = d.ask("peekbox %s 71 %d" % (out, PEEK_SQ)).split()
    check(ln == ["peekbox", "1"], "box-down of a 466 square into room for 233^2 succeeds")
    want = struct.pack("<%dH" % PEEK_SQ, *boxdown(lcg_run(71, D * D)))
    check(open(out, "rb").read() == want,
          "the 233 square is per-channel 2x2 averages with the +2 rounding, to the byte")
    ln = d.ask("peekbox %s 71 %d" % (out, PEEK_SQ - 1)).split()
    check(ln == ["peekbox", "0"],
          "a buffer one pixel short of the peek's square is refused before a byte is written")
    out2 = os.path.join(tmp, "pkpay.bin")
    ln = d.ask("peekcut %s 71" % out2).split()
    check(ln == ["peekcut", str(PEEK_PAY)],
          "the peek's cut answers its payload's byte count: %s" % " ".join(ln))
    sqp = boxdown(lcg_run(71, D * D))
    pay = bytearray()
    for y in range(PEEK):
        x0, x1 = disc_span(y, PEEK)
        for x in range(x0, x1 + 1):
            pay += struct.pack("<H", sqp[y * PEEK + x])
    check(open(out2, "rb").read() == bytes(pay),
          "the .peek file's byte order is the disc rule at 233, rows first, exactly")
    out3 = os.path.join(tmp, "pk466.bin")
    ln = d.ask("peekround %s 71" % out3).split()
    check(ln == ["peekround", str(PEEK_PAY), str(D * D * 2)],
          "the quick serve's three moves answer the payload they started from and a full plane")
    dbl = [0] * (D * D)
    for y in range(PEEK):
        sx0, sx1 = disc_span(y, PEEK)
        for x in range(PEEK):
            v = sqp[y * PEEK + x] if sx0 <= x <= sx1 else 0
            dbl[(2 * y) * D + 2 * x] = v
            dbl[(2 * y) * D + 2 * x + 1] = v
            dbl[(2 * y + 1) * D + 2 * x] = v
            dbl[(2 * y + 1) * D + 2 * x + 1] = v
    check(open(out3, "rb").read() == struct.pack("<%dH" % (D * D), *dbl),
          "expand, double, and the glass's own strided square: the quick end state to the byte")


    # ---- the header: its own signature, refusing to be read as the plate's --
    def fbb(v):
        return struct.unpack("<I", struct.pack("<f", v))[0]

    h = d.ask("peekhdr 0 %d 800 600 %d %d %d 0 1 1" % (SZ, fbb(0.5), fbb(0.5), fbb(1.0))).split()[1]
    ln = d.ask("peekparse %s" % h).split()
    check(ln[1] == "1" and ln[3] == "233" and ln[4] == str(PEEK_PAY) and ln[5] == str(SZ),
          "the .peek header carries the peek's side and payload and the row's own size: %s" % " ".join(ln))
    check(ln[-1] == "0", "and the same 48 bytes are refused by the DISC parse: two signatures, one table")
    dhx = d.ask("hdrpack 0 %d 800 600 %d %d %d 0 1 1" % (SZ, fbb(0.5), fbb(0.5), fbb(1.0))).split()[1]
    ln = d.ask("peekparse %s" % dhx).split()
    check(ln[1] == "0", "a .disc header sitting under the .peek name does not parse as a peek")
    for n_, v_ in ((86002, "1"), (86001, "0"), (86003, "0"), (343784, "0")):
        check(d.ask("peekfits %d" % n_).split()[1] == v_,
              "peek fits says %s for %d bytes: the boundary is an equality at the peek's size"
              % (v_, n_))
    if FMT_ONLY_RUN[0]:
        return
    k0 = key_of("a.jpg", SZ)
    ln = ed.ask("fxpath %s %s .peek" % (FX_SLUG, k0)).split()
    check(ln[1] == "1" and ln[2].endswith("|" + k0 + ".peek"),
          "the cache seam names the .peek file and nothing stranger")
    check(ed.ask("fxpath %s %s .peekx" % (FX_SLUG, k0)).split()[1] == "0",
          "and the whitelist still closes on a lookalike extension")

    # ---- the quick serve: three pieces, the peek's own timing, plate pixels ------
    clean()
    ed.ask("ixset 7 " + spec("a.jpg", SZ))
    pay_a = peek_pay()
    put("a.jpg", SZ, disc_blob(SZ), ext=".disc")
    put("a.jpg", SZ, peek_hdr(SZ) + pay_a, ext=".peek")
    check("rc=0" in ed.ask("planereq 0 0 quick"), "the quick ask is accepted by the started worker")
    info = ed.ask("planeinfo 0")
    check("quick=1" in info and "state=1" in info,
          "the entry remembers it is a peek: %s" % info)
    tt = lambda parts: {kv.split("=")[0]: int(kv.split("=")[1]) for kv in parts
                        if "=" in kv and kv.split("=")[1].isdigit()}
    t = tt(ed.ask("planeserve").split())
    poll = ed.ask("planepoll 0").split()
    check(poll[1] == "state=3" and poll[2] == "why=0",
          "a whole .peek reads OK: %s" % " ".join(poll))
    q0 = os.path.join(tmp, "row0.bin")
    ed.ask("plane0 %s" % q0)
    check(open(q0, "rb").read() == serve_row0(pay_a),
          "the plane holds the expanded, doubled peek: row 0 is the file's row 0 blown 2x")
    check(t["hold"] > 0 and t["read"] > 0 and t["copy"] > 0 and t["expand"] > 0,
          "the four instruments all moved: hold=%d read=%d copy=%d expand=%d"
          % (t["hold"], t["read"], t["copy"], t["expand"]))
    ed.ask("planereq 0 0")
    t2 = tt(ed.ask("planeserve").split())
    check(3 * t2["hold"] == 11 * t["hold"],
          "the plate asks for eleven timed card laps to the peek's three: %d us against %d us"
          % (t2["hold"], t["hold"]))
    check(3 * t2["read"] == 11 * t["read"] and 3 * t2["copy"] == 11 * t["copy"],
          "the plate reads and copies eleven pieces where the peek needed three")
    check(t["expand"] == t2["expand"],
          "one window, three moves or one: the expand instrument reads the same minute either way")

    # ---- the fallback: no quick look is not a failed glance -------------------
    def fallback(peek_bytes, disc_bytes=None, disk_ok=True):
        clean()
        ed.ask("ixset 7 " + spec("a.jpg", SZ))
        pd = os.path.join(cache, k0 + ".disc")
        os.makedirs(cache, exist_ok=True)
        if disk_ok:
            with open(pd, "wb") as f:
                f.write(disc_bytes if disc_bytes is not None else disc_blob(SZ))
        else:
            try:
                os.remove(pd)
            except OSError:
                pass
        if peek_bytes is not None:
            put("a.jpg", SZ, peek_bytes, ext=".peek")
        else:
            try:
                os.remove(os.path.join(cache, k0 + ".peek"))
            except OSError:
                pass
        ed.ask("planereq 0 0 quick")
        return tt(ed.ask("planeserve").split())

    r = fallback(None)
    poll = ed.ask("planepoll 0").split()
    check(poll[1] == "state=3" and 3 * r["hold"] == 11 * t["hold"],
          "a peek that is simply gone serves the whole plate instead: %s" % " ".join(poll))
    r = fallback(peek_hdr(SZ) + bytes(PEEK_PAY))
    check(ed.ask("planepoll 0").split()[1] == "state=3" and r["hold"] == t["hold"],
          "the signature is the boundary, not the pixels: a black peek is a black plate, served quick")
    r = fallback(b"GAL1" + bytes(70000))
    check(ed.ask("planepoll 0").split()[1] == "state=3",
          "a file under the peek name that is no header at all is still answered with the plate")
    r = fallback(peek_hdr(SZ + 1) + pay_a)
    check(ed.ask("planepoll 0").split()[1] == "state=3",
          "a peek signed for another photo is refused and the plate served anyway")
    _ix = ed.ask("ixrow 0")
    check(_ix.split(" ", 1)[1].split(",")[2] == "0" and _ix.split(" ", 1)[1].split(",")[4] == "0",
          "the wrong signature flipped the row PENDING with fails cleared, once per job: %s" % _ix)
    r = fallback(peek_hdr(SZ) + bytes(40000), disk_ok=False)
    poll = ed.ask("planepoll 0").split()
    check(poll[1] == "state=4" and poll[2] == "why=2",
          "no peek and no plate is the FAIL READ the old read would have answered: %s"
          % " ".join(poll))
    check(r["hold"] == 0, "and a job that opened no file timed no card at all")

    # ---- the heal: derived data, rebuilt from the plate -----------------------
    clean()
    put("a.jpg", SZ, disc_blob(SZ), ext=".disc")
    ln = ed.ask("heal %s %d" % (k0, SZ)).split()
    check(ln == ["heal", "1"], "the pass heals a missing quick look from the plate on hand")
    got = open(os.path.join(cache, k0 + ".peek"), "rb").read()
    check(len(got) == 48 + PEEK_PAY and got[:48] == peek_hdr(SZ),
          "and what it writes is the peek's own 86,002 bytes under the peek's own header")
    check(got[48:] == pay_a,
          "the healed quick look is byte-identical to the conversion's: one rule, two doors")
    ln = ed.ask("heal %s %d" % (k0, SZ)).split()
    check(ln == ["heal", "0"], "a whole quick look already on the card is left alone: a header's worth of work")
    marker = bytearray(got)
    marker[6000] ^= 0xFF
    put("a.jpg", SZ, bytes(marker), ext=".peek")
    ln = ed.ask("heal %s %d" % (k0, SZ)).split()
    check(ln == ["heal", "0"]
          and open(os.path.join(cache, k0 + ".peek"), "rb").read() == bytes(marker),
          "the fits rule guards the file, not the wish: a flipped pixel inside a whole .peek stays")
    put("a.jpg", SZ, peek_hdr(SZ) + b"\x00" * 80000, ext=".peek")
    ln = ed.ask("heal %s %d" % (k0, SZ)).split()
    check(ln == ["heal", "1"] and open(os.path.join(cache, k0 + ".peek"), "rb").read()[48:] == pay_a,
          "a truncated peek is rewritten whole")
    put("a.jpg", SZ, hdr_ref(0, SZ, 800, 600, 0.5, 0.5, 1.0, 0, 1, 1,
                             side=466, payload=PEEK_PAY) + bytes(PEEK_PAY), ext=".peek")
    ln = ed.ask("heal %s %d" % (k0, SZ)).split()
    check(ln == ["heal", "1"],
          "a whole-sized file with the wrong signature is not a quick look and is rewritten")
    try:
        os.remove(os.path.join(cache, k0 + ".disc"))
    except OSError:
        pass
    peek_bad = peek_hdr(SZ) + bytes(PEEK_PAY - 1)
    put("a.jpg", SZ, peek_bad, ext=".peek")
    ln = ed.ask("heal %s %d" % (k0, SZ)).split()
    check(ln == ["heal", "0"] and ed.ask("cache %s .peek" % k0) == "cache %d" % (48 + PEEK_PAY - 1),
          "no plate, no quick look: the heal writes nothing and deletes less")
    put("a.jpg", SZ, disc_blob(SZ, hdr_size=SZ + 1), ext=".disc")
    ln = ed.ask("heal %s %d" % (k0, SZ)).split()
    check(ln == ["heal", "0"],
          "a plate signed for another size is not this row's plate: the heal passes")
    put("a.jpg", SZ, disc_blob(SZ), ext=".disc")
    ed.ask("fxusb 1")
    ln = ed.ask("heal %s %d" % (k0, SZ)).split()
    _now = open(os.path.join(cache, k0 + ".peek"), "rb").read() if os.path.exists(os.path.join(cache, k0 + ".peek")) else b"<gone>"
    check(ln == ["heal", "0"] and _now == peek_bad,
          "while the computer holds the card the heal writes nothing at all: %d bytes vs %d"
          % (len(_now), len(peek_bad)))
    ed.ask("fxusb 0")
    ed.ask("fxmount 0")
    check(ed.ask("heal %s %d" % (k0, SZ)) == "heal 0", "and an unmounted card is the same refusal")
    ed.ask("fxmount 1")
    check(ed.ask("heal " + "zz" * 7 + " %d" % SZ) == "heal 0",
          "a key the cache will not name is refused before a single open")


def lint_peek(text):
    """gal6's shipped-text shapes: the 32 KB piece (ruling 15), the five-file unlink group,
    the quick tail that ends doubled and not cut, and the debug line's field order."""
    bad = []
    m = re.search(r"#define\s+GAL_PLANE_PIECE\s+\(?\s*(\d+)u?\s*\*\s*1024u?\s*\)?", text)
    if not m or int(m.group(1)) != 32:
        bad.append("GAL_PLANE_PIECE is not spelled as N*1024 at 32 (ruling 15, restored 2026-11-19)")
    grp = re.search(r"static void gal_unlink_key\(.*?\n\}", text, re.S)
    if not grp or grp.group(0).count('cache_path(gal_applied, key, ".') != 5 or '".peek"' not in grp.group(0):
        bad.append("gal_unlink_key does not unlink all five files of a photo")
    tail = re.search(r"orb_disc_expand_inplace\(\(uint8_t \*\)plane, GAL_PEEK_SIDE\);"
                     r"[^}]*?gal_peek_double\([^;]+;[^}]*?\}", text, re.S)
    if not tail:
        bad.append("the quick serve's expand-and-double tail is not there to read")
    elif "gal_disc_cut" in tail.group(0):
        bad.append("the quick serve re-cuts the plane it just doubled")
    for key in ("hold_ms", "read_ms", "copy_ms", "expand_ms", "peeks", "peek_ms"):
        if '\\"%s\\":%%u' % key not in text:
            bad.append("the debug line lost %s" % key)
    if text.find('\\"peek_ms\\"') > text.find('\\"plane_st\\"'):
        bad.append("the new debug fields sit behind the anchored plane_st")
    if "gal_peek_owed(row)" not in text or "orb_photo_peek_heal(row->key, row->size)" not in text:
        bad.append("the pass loop no longer asks the peek question and heals the owed row")
    return bad


def ck_peek_lints():
    """gal6 §4's shapes out of the shipped text: ruling 15's 32 KB piece (128 KB was tried
    and taken back on 2026-11-19), the five files a deleted photo leaves none of, and the quick tail that
    must not re-cut the plane it just doubled."""
    photo = open(PHOTO_C).read()
    bad = []
    m = re.search(r"#define\s+GAL_PLANE_PIECE\s+\(?\s*(\d+)u?\s*\*\s*1024u?\s*\)?", photo)
    if not m or int(m.group(1)) != 32:
        bad.append("GAL_PLANE_PIECE is not spelled as N*1024 at 32 (ruling 15, restored 2026-11-19)")
    grp = re.search(r"static void gal_unlink_key\(.*?\n\}", photo, re.S)
    if not grp or grp.group(0).count('cache_path(gal_applied, key, ".') != 5 or '".peek"' not in grp.group(0):
        bad.append("gal_unlink_key does not unlink all five files of a photo")
    tail = re.search(r"else \{[^}]*?orb_disc_expand_inplace\([^,]+, GAL_PEEK_SIDE\);"
                     r"[^}]*?gal_peek_double\([^;]+GAL_PEEK_SIDE\);\s*\}", photo, re.S)
    if not tail:
        bad.append("the quick serve's expand-and-double tail is not there to read")
    elif "gal_disc_cut" in tail.group(0):
        bad.append("the quick serve re-cuts what it doubled: the descriptor reads a strided square")
    if "gal_pl_hold_us = gal_pl_read_us = gal_pl_copy_us = gal_pl_expand_us = 0;" not in photo:
        bad.append("the four instruments are not zeroed as one line at the job's start")
    for key in ("hold_ms", "read_ms", "copy_ms", "expand_ms", "peeks", "peek_ms"):
        if '\\"%s\\":%%u' % key not in photo:
            bad.append("the debug line lost %s" % key)
    if photo.index('\\"peek_ms\\"') > photo.index('\\"plane_st\\"'):
        bad.append("the debug line's new fields come after plane_st: the anchored pins stop seeing them")
    return bad

def lint_plane_close(text):
    """gal2 §4.4: the FILE the plane read opens has to close under the card, and under the
    same kind of decision the engine's own writes are taken under — the handle outlives no
    hold, and the read that found nothing still hands its buffer back."""
    body = shared_body(text)
    bad = []
    close = re.search(
        r"\n    if \(f != NULL && card_hold\(\)\) \{[^}]*?fclose\(f\);[^}]*?card_release\(\);[^}]*?\}",
        "\n" + body)
    if close is None:
        bad.append("the plane read's fclose sits outside a card_hold()/card_release() pair")
    open_ = re.search(r"\nstatic int gal_plane_probe\(.*?\n\}", body, re.S)
    if open_ is None or "fclose(f)" not in open_.group(0):
        bad.append("gal_plane_probe can leave a handle open on a path that answers failure")
    if re.search(r"\nstatic int gal_plane_read\(.*?\n\}", body, re.S) is not None:
        read_ = re.search(r"\nstatic int gal_plane_read\(.*?\n\}", body, re.S).group(0)
        if "PB_HEAP_FREE(buf)" not in read_:
            bad.append("the plane read's piece buffer is not freed on the path out of the read")
    else:
        bad.append("gal_plane_read is not a static function of this file any more")
    serve = re.search(r"\nstatic void gal_plane_serve\(.*?\n\}", body, re.S)
    if serve is None or "gal_plane_read(slot" not in serve.group(0):
        bad.append("gal_plane_serve no longer reads through gal_plane_read, so the buffer pin "
                   "and the quick fallback would both be free to drift")
    return bad


# Lint mutants: text edits to the shipped files that a lint above must bite. Anchors name
# shipped lines, so a moved line reports MISSED rather than passing quietly.
LINT_MUTATIONS = [
    ("§71: the merge publishes another owner's rows (the epoch guard gone)", lint_owner_epoch, PHOTO_C,
     "            if (gal_epoch != e0) {                       /* §71: the owner moved mid-walk: this",
     "            if (0) {                       /* §71: the owner moved mid-walk: this"),
    ("§71: the pass saves a switched index over the old tree's file", lint_owner_epoch, PHOTO_C,
     "    if (gal_epoch_now() != e0) return true;              /* §71: never save the switched index",
     "    /* §71: never save the switched index"),
    ("§71: the index load unpacks over a switched index", lint_owner_epoch, PHOTO_C,
     "    if (gal_epoch != epoch) {                    /* §71: the owner moved: this tree's file is",
     "    if (0) {                    /* §71: the owner moved: this tree's file is"),
    ("§71: the walk's tallies land in another owner's state page", lint_owner_epoch, PHOTO_C,
     "        if (same) {\n            gal_walk_folders = wfld;",
     "        if (1) {\n            gal_walk_folders = wfld;"),
    ("§71: the album edit saves an index a forget emptied", lint_owner_epoch, PHOTO_C,
     "    if (gal_epoch_now() != e0) return ESP_ERR_INVALID_STATE;   /* §71: a forget or use emptied",
     "    /* §71: a forget or use emptied"),
    ("§71: a plane read under a switch is answered OK", lint_owner_epoch, PHOTO_C,
     "    if (gal_epoch_now() != ep_ask) {                     /* §71: the owner moved during the read:",
     "    if (0) {                     /* §71: the owner moved during the read:"),
    ("§71: the re-walk timer wakes a pass with no owner", lint_owner_epoch, PHOTO_C,
     "    if (owned) gal_job(GAL_JOB_ALL, 0);",
     "    gal_job(GAL_JOB_ALL, 0);"),
    ("main/net reaches for the ROM decoder again", lint_net_purity, NET_C,
     '#include "orb_net.h"', '#include "rom/tjpgd.h"\n#include "orb_net.h"'),
    ("the close after a failed open leaves the hold", lint_locks, PHOTO_C,
     'if (b.fd >= 0) { orb_sd_lock(); close(b.fd); orb_sd_unlock(); }',
     'if (b.fd >= 0) { close(b.fd); orb_sd_unlock(); }'),
    ("the engine stats and opens the source outside the lock", lint_locks, PHOTO_C,
     '    orb_sd_lock();\n    const int stok = stat(src->path, &st) == 0;',
     '    const int stok = stat(src->path, &st) == 0;'),
    ("a press waits on the whole piece loop", lint_locks, PHOTO_C,
     '    orb_sd_lock();\n    if (fd >= 0) close(fd);\n    const bool ok = fd >= 0 && got == tot && (unlink(path), rename(tmp, path) == 0);\n    orb_sd_unlock();',
     '    orb_sd_lock();\n    if (fd >= 0) close(fd);\n    while (fd >= 0 && got < tot) got++;\n    const bool ok = got == tot && (unlink(path), rename(tmp, path) == 0);\n    orb_sd_unlock();'),
    ("the reader stops returning the tile it lent", lint_tile, PHOTO_C,
     'display_tile_return(t); b->tiled++;', 'b->tiled++;'),
    ("the writer borrows the display tile", lint_tile, PHOTO_C,
     '    int fd = open(tmp, PB_O_RDWR_ALL, 0666);',
     '    size_t zl = 0; (void)display_tile_lend(&zl);\n    int fd = open(tmp, PB_O_RDWR_ALL, 0666);'),
    ("the Photos walk holds the card for the whole listing", lint_walk_holds, PHOTO_C,
     """        while (seen < ORB_GAL_WALK_BATCH && (de = readdir(dir)) != NULL) {
            seen++;
            const int kind = de->d_type == DT_DIR ? orb_fx_walk_dir_kind(de->d_name) : 0;""",
     """        while ((de = readdir(dir)) != NULL) {
            seen++;
            const int kind = de->d_type == DT_DIR ? orb_fx_walk_dir_kind(de->d_name) : 0;"""),
    ("a conversion starts inside the walk's hold", lint_walk_holds, PHOTO_C,
     """        while (seen < ORB_GAL_WALK_BATCH && (de = readdir(dir)) != NULL) {
            seen++;
            const int kind = de->d_type == DT_DIR ? orb_fx_walk_dir_kind(de->d_name) : 0;""",
     """        while (seen < ORB_GAL_WALK_BATCH && (de = readdir(dir)) != NULL) {
            seen++; orb_photo_convert(NULL, NULL, NULL);
            const int kind = de->d_type == DT_DIR ? orb_fx_walk_dir_kind(de->d_name) : 0;"""),
    ("the descent lists its photos ownerless", lint_walk_albums, PHOTO_C,
     "ents[*n].album = (uint8_t)id;",
     "ents[*n].album = 0;"),
    ("loose files arrive at the merge unrooted", lint_walk_albums, PHOTO_C,
     "ents[n].album = 0;",
     "ents[n].album = 1;"),
    ("the descent recurses a level deeper", lint_walk_albums, PHOTO_C,
     "static bool gal_walk_photos(gal_walk_entry_t *ents,",
     "static bool gal_walk_photos(gal_walk_entry_t *ents, bool deep);\nstatic bool gal_walk_photos(gal_walk_entry_t *ents,"),
    ("the cache walk stats from inside its hold", lint_walk_holds, PHOTO_C,
     """            seen++;
            if (!orb_sd_name_ok(de->d_name)) continue;             /* the dot, the length, the set */
            snprintf(pend[np], sizeof pend[0], "%.55s", de->d_name);""",
     """            seen++;
            if (!orb_sd_name_ok(de->d_name)) continue;             /* the dot, the length, the set */
            stat(GAL_PHOTOS, NULL);
            snprintf(pend[np], sizeof pend[0], "%.55s", de->d_name);"""),
    ("the cache walk opens its directory outside the hold", lint_walk_holds, PHOTO_C,
     """    if (!card_hold()) return false;
    DIR *dir = opendir(gal_dir_cache);
    card_release();""",
     """    if (!card_hold()) return false;
    card_release();
    DIR *dir = opendir(gal_dir_cache);"""),
    ("the engine is called with the card in hand", lint_locks, PHOTO_C,
     'if (card_hold()) { reg = stat(path, &st) == 0 && S_ISREG(st.st_mode); card_release(); }',
     'if (card_hold()) { orb_photo_convert(NULL, NULL, NULL); reg = stat(path, &st) == 0 && S_ISREG(st.st_mode); card_release(); }'),
    ("the plane read's close is not the card's business", lint_plane_close, PHOTO_C,
     '    if (f != NULL && card_hold()) {            /* the close, under its own decision: a pulled\n'
     '                                                    card simply lets the handle go */\n'
     '        fclose(f);\n        card_release();\n        fx_yield();\n    }',
     '    if (f != NULL) {\n        fclose(f);\n    }'),
      ("the plane read's tick comes before the release (ruling 15's cadence)", lint_locks, PHOTO_C,
     "        const bool held = card_hold();\n"
     "        const int64_t t_read0 = (int64_t)fx_clock();\n"
     "        if (held) got = fread(buf, 1, want, f);\n"
     "        gal_pl_read_us += (int64_t)fx_clock() - t_read0;\n"
     "        if (held) card_release();\n"
     "        gal_pl_hold_us += (int64_t)fx_clock() - t_hold0;\n"
     "        if (held) fx_yield();\n",
     "        const bool held = card_hold();\n"
     "        const int64_t t_read0 = (int64_t)fx_clock();\n"
     "        if (held) got = fread(buf, 1, want, f);\n"
     "        gal_pl_read_us += (int64_t)fx_clock() - t_read0;\n"
     "        if (held) fx_yield();\n"
     "        gal_pl_hold_us += (int64_t)fx_clock() - t_hold0;\n"
     "        if (held) card_release();\n"),
   ("the seek holds the card and never gives it back", lint_locks, PHOTO_C,
     '        if (card_hold()) {\n            seeked = fseek(f, ORB_GAL_HDR_BYTES, SEEK_SET) == 0;\n'
     '            card_release();\n            fx_yield();\n        }',
     '        if (card_hold()) {\n            seeked = fseek(f, ORB_GAL_HDR_BYTES, SEEK_SET) == 0;\n        }'),
    # ---- the reader's pieces and the crops table (design §3, rulings 13 and 15) -----------
    ("the reader takes a 64 KB piece", lint_pieces, PHOTO_C,
     "#define GAL_READ_PIECE  32768", "#define GAL_READ_PIECE  65536"),
    ("the reader never yields between its pieces", lint_pieces, PHOTO_C,
     "        taskYIELD();                                       /* the door and the UI get their turn */",
     "        (void)0;                                           /* the reader keeps going */"),
    ("one card hold covers the reader's whole piece loop", lint_pieces, PHOTO_C,
     "        if (!card_hold()) break;\n        r = fread(buf + got, 1, ask, f);\n        card_release();",
     "        r = fread(buf + got, 1, ask, f);"),
    ("the reader stats the file by name", lint_pieces, PHOTO_C,
     "        if (f != NULL && fstat(fileno(f), &st) == 0 && S_ISREG(st.st_mode) &&",
     "        if (f != NULL && stat(path, &st) == 0 && S_ISREG(st.st_mode) &&"),
    ("the crops table is sized by a guess, not by the document", lint_worker_crops, PHOTO_C,
     "    const int want = gal_crops_count((const char *)raw, n);",
     "    const int want = ORB_GAL_MAX_FILES;"),
    ("§71: the owner switch keeps the old tree's crops table", lint_worker_crops, PHOTO_C,
     "static void gal_tree_ram_free(void)\n{\n    gal_crops_free();",
     "static void gal_tree_ram_free(void)\n{\n    ;"),
    ("the crops table is freed in one place instead of three", lint_worker_crops, PHOTO_C,
     "    gal_crops_free();                           /* the editor's file: reread it */",
     "    /* the editor's file: nothing here frees it */"),
    ("a row is looked up by reading crops.json again", lint_worker_crops, PHOTO_C,
     "    const gal_crop_ent_t *ent = gal_crops_lookup(gal_crops, gal_crops_n, name);",
     "    gal_crop_ent_t one;\n    const gal_crop_ent_t *ent =\n        gal_crop_json_find(0, 0, name, &one.crop) ? &one : NULL;"),
    ("the crops table is a static array in internal RAM", lint_worker_ram, PHOTO_C,
     "static gal_crop_ent_t   *gal_crops;",
     "static gal_crop_ent_t    gal_crops_tbl[512];"),
    ("a refused crops.json is complained about every pass, not once a mount",
     lint_worker_crops, PHOTO_C,
     "        if (gal_crops_logged_gen != gal_served_gen) {",
     "        if (gal_crops_n < 0) {                             /* the table says how often */"),
    # ---- the worker's seams for the routes (gal3 design §4) -------------------------------
    ("the pass loads crops.json with no crops lock on it", lint_worker_crops, PHOTO_C,
     "    if (!gal_crops_take(GAL_CROPS_FOREVER)) return;      /* the loop has no bound: it cannot */",
     "    /* the save is rare enough: read it anyway */"),
    ("a hush held with no deadline: the worker never runs again", lint_hush_locks, PHOTO_C,
     "    if (gal_hush_on && gal_hush_all && now < gal_hush_until_us) {",
     "    if (gal_hush_on && gal_hush_all) {"),
    ("the conversion mark is taken with no lock around it at all", lint_hush_locks, PHOTO_C,
     "static bool gal_conv_begin(const char *name)\n{\n    ix_lock();",
     "static bool gal_conv_begin(const char *name)\n{\n    /* one writer at a time: trust the task */"),
    ("the pass marks itself idle before its own body has run", lint_slot_order, PHOTO_C,
     "    const bool ran = gal_pass_run(only);\n    ix_lock();\n    gal_in_pass = false;",
     "    ix_lock();\n    gal_in_pass = false;\n    ix_unlock();\n"
     "    const bool ran = gal_pass_run(only);\n    ix_lock();"),
    # the anchor reaches the gal_pass() call across the PLANE branch gal2 put between
    # them: the order inverted here is the free and the call, whatever stands in the
    # middle, and lint_slot_order reads exactly that order out of the worker's body.
            ("the request's slot is freed after the pass it asked for", lint_slot_order, PHOTO_C,
     "        if (job.kind == GAL_JOB_ONE && job.slot < GAL_PENDING_MAX) {\n"
     "            snprintf(name, sizeof name, \"%s\", gal_pending_name[job.slot]);\n"
     "            gal_pending_state[job.slot] = 0;\n"
     "        }\n"
     "        if (job.kind == GAL_JOB_ALL) gal_wake = false;  /* served, or refused and put back */\n"
     "        if (job.kind == GAL_JOB_PLANE) {   /* gal2 §4: the plane is served ahead of the pass —\n"
     "                                            * the pass is long, a plane read is one file, and\n"
     "                                            * neither starves the other beyond one of them */\n"
     "            gal_dbg_now = (uint8_t)(job.kind + 1);\n"
     "            const int64_t t0 = esp_timer_get_time();\n"
     "            gal_plane_serve(job.slot, job.seq);\n"
     "            gal_dbg_serve_ms = (uint32_t)((esp_timer_get_time() - t0) / 1000);\n"
     "            if (gal_dbg_serve_ms > gal_dbg_serve_max) gal_dbg_serve_max = gal_dbg_serve_ms;\n"
     "            /* gal6 §4: the same read's four parts, as the instruments left them. hold_ms and\n"
     "             * read_ms together are the ruling's point — what a piece costs is mostly the hold\n"
     "             * around it, which is why the piece grew and the read did not. */\n"
     "            gal_dbg_hold_ms   = (uint32_t)(gal_pl_hold_us / 1000);\n"
     "            gal_dbg_read_ms   = (uint32_t)(gal_pl_read_us / 1000);\n"
     "            gal_dbg_copy_ms   = (uint32_t)(gal_pl_copy_us / 1000);\n"
     "            gal_dbg_expand_ms = (uint32_t)(gal_pl_expand_us / 1000);\n"
     "            gal_dbg_planes++;\n"
     "            continue;\n"
     "        }\n"
     "        gal_dbg_now = (uint8_t)(job.kind + 1);\n"
     "        gal_dbg_passes++;\n"
     "        const int64_t tp = esp_timer_get_time();\n"
     "        const bool passed = gal_pass(name[0] != 0 ? name : NULL);\n"
     "        gal_dbg_pass_ms = (uint32_t)((esp_timer_get_time() - tp) / 1000);\n"
     "        if (!passed) {\n"
     "            gal_dbg_rejobs++;\n"
     "            /* the gate closed the door: the job goes back, the task parks for three seconds\n"
     "             * of no card work, and an upload in flight costs a wait and nothing else. A ONE job\n"
     "             * needs a fresh slot to go back on — the one it came in on is free again, and may\n"
     "             * already be holding the next ask. */\n"
     "            if (name[0] != 0) gal_rejob_one(name);\n",
     "        if (job.kind == GAL_JOB_ONE && job.slot < GAL_PENDING_MAX) {\n"
     "            snprintf(name, sizeof name, \"%s\", gal_pending_name[job.slot]);\n"
     "        }\n"
     "        if (job.kind == GAL_JOB_ALL) gal_wake = false;  /* served, or refused and put back */\n"
     "        if (job.kind == GAL_JOB_PLANE) {   /* gal2 §4: the plane is served ahead of the pass —\n"
     "                                            * the pass is long, a plane read is one file, and\n"
     "                                            * neither starves the other beyond one of them */\n"
     "            gal_dbg_now = (uint8_t)(job.kind + 1);\n"
     "            const int64_t t0 = esp_timer_get_time();\n"
     "            gal_plane_serve(job.slot, job.seq);\n"
     "            gal_dbg_serve_ms = (uint32_t)((esp_timer_get_time() - t0) / 1000);\n"
     "            if (gal_dbg_serve_ms > gal_dbg_serve_max) gal_dbg_serve_max = gal_dbg_serve_ms;\n"
     "            /* gal6 §4: the same read's four parts, as the instruments left them. hold_ms and\n"
     "             * read_ms together are the ruling's point — what a piece costs is mostly the hold\n"
     "             * around it, which is why the piece grew and the read did not. */\n"
     "            gal_dbg_hold_ms   = (uint32_t)(gal_pl_hold_us / 1000);\n"
     "            gal_dbg_read_ms   = (uint32_t)(gal_pl_read_us / 1000);\n"
     "            gal_dbg_copy_ms   = (uint32_t)(gal_pl_copy_us / 1000);\n"
     "            gal_dbg_expand_ms = (uint32_t)(gal_pl_expand_us / 1000);\n"
     "            gal_dbg_planes++;\n"
     "            continue;\n"
     "        }\n"
     "        gal_dbg_now = (uint8_t)(job.kind + 1);\n"
     "        gal_dbg_passes++;\n"
     "        const int64_t tp = esp_timer_get_time();\n"
     "        const bool passed = gal_pass(name[0] != 0 ? name : NULL);\n"
     "        gal_dbg_pass_ms = (uint32_t)((esp_timer_get_time() - tp) / 1000);\n"
     "        if (!passed) {\n"
     "            gal_dbg_rejobs++;\n"
     "            /* the gate closed the door: the job goes back, the task parks for three seconds\n"
     "             * of no card work, and an upload in flight costs a wait and nothing else. A ONE job\n"
     "             * needs a fresh slot to go back on — the one it came in on is free again, and may\n"
     "             * already be holding the next ask. */\n"
     "            gal_pending_state[job.slot] = 0;\n"
     "            if (name[0] != 0) gal_rejob_one(name);\n"),
    # ---- gal8-3: the engine half of the album routes ----
    ("the walk keys a folder's photo by its bare name again", lint_album_engine, PHOTO_C,
     "            gal_key(dpath, ents[*n].size, ents[*n].key);",
     "            gal_key(apend[i], ents[*n].size, ents[*n].key);"),
    ("the walk drops a too-long path silently", lint_album_engine, PHOTO_C,
     "            if (!gal_photo_path(fold, apend[i], dpath)) { (*bad_io)++; continue; }",
     "            if (!gal_photo_path(fold, apend[i], dpath)) continue;"),
    ("request() judges a bare name (a folder photo can never be re-rendered)", lint_album_engine,
     PHOTO_C,
     "    if (!started()) return ESP_ERR_NO_MEM;\n    if (name == NULL || !gal_photo_path_ok(name)) return ESP_ERR_INVALID_ARG;",
     "    if (!started()) return ESP_ERR_NO_MEM;\n    if (name == NULL || !gal_photo_name_ok(name)) return ESP_ERR_INVALID_ARG;"),
    ("the plane door refuses a folder photo's row", lint_album_engine, PHOTO_C,
     "    if (!gal_photo_path_ok(row->name) ||", "    if (!gal_photo_name_ok(row->name) ||"),
    ("quiesce refuses a folder photo", lint_album_engine, PHOTO_C,
     "    if (name != NULL && !gal_photo_path_ok(name)) return ESP_ERR_INVALID_ARG;",
     "    if (name != NULL && !gal_photo_name_ok(name)) return ESP_ERR_INVALID_ARG;"),
    ("the index edit runs on an unloaded index", lint_album_engine, PHOTO_C,
     "    if (!gal_index_load(NULL, e0)) return ESP_ERR_NO_MEM;\n", ""),
    ("the selection stays on a slot that moved", lint_album_engine, PHOTO_C,
     "        gal_sel_album = (int8_t)(sel == 0xFF ? 0 : sel);", "        (void)sel;"),
    ("the edit is never saved (the next pass reloads the old file)", lint_album_engine, PHOTO_C,
     "    return gal_index_save() ? ESP_OK : ESP_FAIL;", "    return ESP_OK;"),
    ("the edit runs outside the index lock", lint_album_engine, PHOTO_C,
     "    uint8_t map[ORB_GAL_ALBUM_MAX];\n    ix_lock();\n    const int r = gal_index_edit(",
     "    uint8_t map[ORB_GAL_ALBUM_MAX];\n    const int r = gal_index_edit("),
    ("the crops carry skips the one writer", lint_crop_writer, PHOTO_C,
     "    return gal_crops_change(from, NULL, op, to, wait_ms);",
     "    (void)from; (void)to; (void)wait_ms; return ESP_OK;"),
    ("crops.json is saved with no crops lock", lint_crop_writer, PHOTO_C,
     "    if (!gal_crops_take(wait_ms)) return ESP_ERR_TIMEOUT;",
     "    if (0) return ESP_ERR_TIMEOUT;                      /* the lock is for tourists */"),
    ("the crops writer's piece is doubled past ruling 15", lint_crop_writer, PHOTO_C,
     "#define GAL_WRITE_PIECE 32768", "#define GAL_WRITE_PIECE 65536"),
    ("the crops writer never tells the card it is writing", lint_crop_writer, PHOTO_C,
     "                orb_sd_note_write();                     /* the pass's gate stands aside */",
     "                /* the gate will notice the file, one way or the other */"),
    ("the crops lock taken while the card is already held", lint_lock_order, PHOTO_C,
     "    gal_crops_tried = true;\n    if (!gal_crops_take(GAL_CROPS_FOREVER)) return;",
     "    card_hold();\n    gal_crops_tried = true;\n"
     "    if (!gal_crops_take(GAL_CROPS_FOREVER)) return;"),
    ("the held name sits in internal RAM, not PSRAM", lint_hush_ram, PHOTO_C,
     "EXT_RAM_BSS_ATTR static char gal_hush_name[ORB_GAL_NAME_MAX];   /* the one held name (PSRAM, ruling 13) */",
     "static char gal_hush_name[ORB_GAL_NAME_MAX];"),
    ("a quiesce that waits for the worker holding the mutex it waits on", lint_hush_locks, PHOTO_C,
     "        const bool let_go = name == NULL ? !gal_in_pass : strcmp(gal_conv_name, name) != 0;\n"
     "        ix_unlock();\n        if (let_go) return ESP_OK;",
     "        const bool let_go = name == NULL ? !gal_in_pass : strcmp(gal_conv_name, name) != 0;\n"
     "        if (let_go) { ix_unlock(); return ESP_OK; }"),
    ("crops.json renamed onto a target that was never unlinked", lint_crop_writer, PHOTO_C,
     "            if (written) done = (unlink(target), rename(tmp, target)) == 0;",
     "            if (written) done = rename(tmp, target) == 0;"),
    ("a photo is deleted leaving its quick look", lint_peek, PHOTO_C,
     '    if (orb_photo_cache_path(gal_applied, key, ".peek", path, sizeof path)) unlink(path);\n', ""),
    ("the plane piece grows past the amended ruling's ceiling", lint_peek, PHOTO_C,
     "#define GAL_PLANE_PIECE   (32u * 1024u)", "#define GAL_PLANE_PIECE   (128u * 1024u)"),
    ("the quick serve ends by cutting the plane", lint_peek, PHOTO_C,
     "            gal_peek_double((uint16_t *)plane, GAL_PEEK_SIDE);\n        }",
     "            gal_peek_double((uint16_t *)plane, GAL_PEEK_SIDE);\n            (void)gal_disc_cut((uint16_t *)plane);\n        }"),
    ("the debug line's new fields move behind plane_st", lint_peek, PHOTO_C,
     "                    \"\\\"peeks\\\":%u,\\\"peek_ms\\\":%u,\\\"sheet\\\":%u,\\\"sheet_heals\\\":%u,\"\n                    "
     "\"\\\"yield_ms\\\":%u,\\\"yields_page\\\":%u,\"\n                    \"\\\"plane_st\\\":\\\"%s\\\"\", (unsigned)gal_dbg_now,",
     "                    \"\\\"plane_st\\\":\\\"%s\\\"\", (unsigned)gal_dbg_now,\n                    "
     "\"\\\"peeks\\\":%u,\\\"peek_ms\\\":%u,\"\n                    "
     "\"\\\"yield_ms\\\":%u,\\\"yields_page\\\":%u,\""),
    ("the debug line loses the page's own two fields", lint_page_lease, PHOTO_C,
     "                    \"\\\"yield_ms\\\":%u,\\\"yields_page\\\":%u,\"\n", ""),
    # ---- gal8-1: the page card lease, at the five places it lives in the text ----
    ("the pass's gate closes again while a page card is live", lint_page_lease, PHOTO_C,
     "    const bool g = orb_fx_gate(mounted, usb, share,",
     "    const bool g = orb_photo_page_live() && orb_fx_gate(mounted, usb, share,"),
    ("the worker's wait moves inside the piece it waits for", lint_locks, PHOTO_C,
     "        gal_yield_page();               /* ruling 28 revised: between pieces, never inside one */\n"
     "        const int64_t t_hold0 = (int64_t)fx_clock();\n        const bool held = card_hold();",
     "        const int64_t t_hold0 = (int64_t)fx_clock();\n        const bool held = card_hold();\n"
     "        gal_yield_page();"),
    ("the viewer refuses to show again while a page holds the card", lint_page_terms, PHOTOS_C,
     "    trans_finish(slot, p, 1);             // §1.3, and ruling 24's glance is instant: "
     "a quick look never dissolves\n    if ((r = scope(slot)) != ORB_PHOTOS_OK) goto out;\n"
     "    if (!orb_photos_on_glass(slot)) { r = ORB_PHOTOS_HIDDEN;"
     " goto out; }\n    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;",
     "    trans_finish(slot, p, 1);\n    if ((r = scope(slot)) != ORB_PHOTOS_OK) goto out;\n"
     "    if (!orb_photos_on_glass(slot)) { r = ORB_PHOTOS_HIDDEN;"
     " goto out; }\n    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;\n"
     "    if (orb_photo_page_live()) { r = ORB_PHOTOS_DENIED; goto out; }"),
    ("the settings document starts renewing the page's lease", lint_page_terms, NET_C,
     "static esp_err_t h_index(httpd_req_t *req)\n{",
     "static esp_err_t h_index(httpd_req_t *req)\n{\n    orb_photo_page_card();"),
    ("the stream loop stops renewing the page card", lint_page_renewals, HTTP_C,
     "        orb_photo_page_card();\n        orb_sd_lock();\n        const ssize_t got = read(fd,",
     "        orb_sd_lock();\n        const ssize_t got = read(fd,"),
    ("the upload body loop stops renewing the page card", lint_page_renewals, HTTP_C,
     "            orb_photo_page_card();\n            orb_sd_lock();", "            orb_sd_lock();"),
    ("the page's file loop stops renewing between its pieces", lint_page_fileloop, PAGE_C,
     "        orb_page_os_activity();\n        /* The build re-check rides",
     "        /* The build re-check rides"),
    ("the page's seam stops handing the card to the photo service", lint_page_seam, OS_C,
     "void orb_page_os_activity(void) { orb_photo_page_card(); }",
     "void orb_page_os_activity(void) { }"),
]


# ---------------------------------------------------------------------------------------
# The mutants. Each is one edit to the shipped .c: a mistake somebody could make moving this
# onto the device, or editing it next month. Every one of them bites somewhere above.
# ---------------------------------------------------------------------------------------
MUTATIONS = [
    # ---- §71: the owner ----
    ("§71: use does not empty the served index",
     "    gal_owner_set_locked(slug);\n    ix_unlock();", "    snprintf(gal_owner, sizeof gal_owner, \"%s\", slug);\n    ix_unlock();", "photo"),
    ("§71: forget drops the owner whoever is forgotten",
     "    const bool owner = strcmp(gal_owner, slug) == 0;\n    if (owner) gal_owner_set_locked(\"\");",
     "    const bool owner = true;\n    if (owner) gal_owner_set_locked(\"\");", "photo"),
    ("§71: a claim ignores the photo app on the glass",
     "    if (!owner && gal_glass_other(slug)) return ESP_ERR_INVALID_STATE;", "    (void)gal_glass_other;", "photo"),
    ("§71: a cache path is the owner's, whatever app asks",
     "    if (!orb_photo_tree_dir(dir, sizeof dir, slug, ORB_PHOTO_TREE_CACHED)) return false;",
     "    if (!orb_photo_tree_dir(dir, sizeof dir, gal_applied, ORB_PHOTO_TREE_CACHED)) return false;", "photo"),
    ("§71: a use under another app's claim switches anyway",
     "    if (gal_claimed[0] && strcmp(gal_claimed, slug) != 0) {", "    if (0) {", "photo"),
    # Gold, 2026-11-22: a photo app's start reached the owner doors before the engine stood up
    ("§71: owner_is takes the lock of an engine that never started (the boot assert)",
     "    if (slug == NULL || !slug[0] || !started()) return false;   /* no engine: nobody's index */",
     "    if (slug == NULL || !slug[0]) return false;", "photo"),
    ("§71: owner takes the lock of an engine that never started",
     "    if (!started()) { out[0] = '\\0'; return false; }\n    ix_lock();", "    out[0] = '\\0';\n    ix_lock();",
     "photo"),
    ("§71: forget takes the lock of an engine that never started",
     "    if (slug == NULL || !slug[0] || !started()) return;   /* the start picks from what is installed */",
     "    if (slug == NULL || !slug[0]) return;", "photo"),
    ("§71: unclaim takes the lock of an engine that never started",
     "    if (!started()) return;                     /* no claim was ever granted */\n", "", "photo"),
    ("§71: a plane asked of the old tree is read after the switch",
     "    if (ep_ask != ep_now) {                              /* §71: asked of another owner's tree */",
     "    if (0) {                              /* §71: asked of another owner's tree */", "photo"),
    # ---- gal8: the thumbnail sheet ----
    ("the sheet heals a key it already holds (a record per pass)",
     "    if (!sheet_load() || sheet_find(key) >= 0) return 0;", "    if (!sheet_load()) return 0;", "photo"),
    ("a .th of the wrong length is encoded anyway",
     "        const int n = got == th_bytes ? sheet_encode(th, jpg, ORB_GAL_SHEET_REC_MAX) : 0;",
     "        const int n = got > 0 ? sheet_encode(th, jpg, ORB_GAL_SHEET_REC_MAX) : 0;", "photo"),
    ("an append writes at the file's end, after a cut tail, not over it",
     "                bool ok = f != NULL && fseek(f, (long)gal_sheet_end, SEEK_SET) == 0 &&",
     "                bool ok = f != NULL && fseek(f, 0, SEEK_END) == 0 &&", "photo"),
    ("forget leaves the key held: a new crop never reaches the sheet",
     "    gal_sheet[i] = gal_sheet[--gal_sheet_n];", "    (void)i;", "photo"),
    ("the rewrite runs whatever the dead come to",
     "    if (dead < GAL_SHEET_SLACK || dead < keep) return 0;", "    (void)dead;", "photo"),
    ("the rewrite keeps the dead too",
     "        if (!live(gal_sheet[i].key)) continue;\n        const size_t n = ORB_GAL_SHEET_HDR",
     "        const size_t n = ORB_GAL_SHEET_HDR", "photo"),
    ("a record header with a non-hex key parses",
     "        const uint8_t c = hdr[2 + i];\n        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;",
     "        const uint8_t c = hdr[2 + i];\n        (void)c;", "fmt"),
    # ---- gal8-1, ruling 28 revised: the page card lease, in the worker's own half ----
    ("the worker stops yielding between its pieces",
     "        gal_yield_page();               /* ruling 28 revised: between pieces, never inside one */\n",
     "", "photo"),
    ("the quick look's plate walk stops waiting for the page",
     "            gal_yield_page();               /* ruling 28 revised: one wait per piece, from here */\n",
     "", "photo"),
    ("the conversion's reader stops waiting for the page",
     "            gal_yield_page();                      /* ruling 28 revised: the page's chunk first,\n"
     "                                                    * between pieces, never inside one */\n",
     "", "photo"),
    ("the wait loses its two second cap", "#define ORB_PHOTO_PAGE_WAIT_MS      2000",
     "#define ORB_PHOTO_PAGE_WAIT_MS      2000000", "photo"),
    ("the page's lease never lapses",
     "    return page_now() - gal_page_us < (int64_t)ORB_PHOTO_PAGE_LEASE_MS * 1000;",
     "    return true;", "photo"),
    ("a card piece stops stamping the lease",
     "void orb_photo_page_card(void) { gal_page_us = page_now(); }",
     "void orb_photo_page_card(void) { }", "photo"),
    ("the preview height is not floored to 16 (garbage chroma on Gold)",
     "    h &= ~15u;   /* and height too", "    h &= ~0u;   /* and height too"),
    # ---- ruling 20's photo name rule, judged by the formats' checks ----
    ("a trailing space is a photo name (FatFs would open another file)",
     "    return last != ' ' && last != '.';", "    return last != '.';"),
    ("a trailing dot is a photo name", "    return last != ' ' && last != '.';",
     "    return last != ' ';"),
    ("a photo name may hold a '\"'", "            c == '\"' || c == '<'", "            c == '<'"),
    ("a photo name may hold a '/'", "        if (c == '/' || c == '\\\\' ||", "        if (c == '\\\\' ||"),
    ("the high half of CP437 passes as a name", "if (c < 0x20 || c > 0x7E) return false;",
     "if (c < 0x20 || c > 0xFE) return false;"),
    ("a photo name may run one byte past its field", "        if (n >= GAL_NAME_MAX) return false;",
     "        if (n > GAL_NAME_MAX) return false;"),
    ("a hidden name is a photo",
     "    if (name == NULL || name[0] == '\\0' || name[0] == '.') return false;",
     "    if (name == NULL || name[0] == '\\0') return false;"),
    # ---- the walk's count of names it cannot use (ruling 20), judged by the worker's checks ----
    ("hidden twins are counted as unreadable photos",
     "return name != NULL && name[0] != '\\0' && name[0] != '.' ? -1 : 0;",
     "return name != NULL && name[0] != '\\0' ? -1 : 0;", "photo"),
    ("a refused name is dropped in silence again",
     "return name != NULL && name[0] != '\\0' && name[0] != '.' ? -1 : 0;",
     "return name != NULL && name[0] != '\\0' && name[0] != '.' && 0 ? -1 : 0;", "photo"),
    ("a folder with an odd name is counted as a photo",
     "    if (is_dir) return 0;                                  /* the kind decides, not the tally */",
     "    if (is_dir && 0) return 0;", "photo"),
    ("the descent treats a dot directory as an album",
     "    if (strcmp(name, \".\") == 0 || strcmp(name, \"..\") == 0) return ORB_GAL_DIR_SKIP;",
     "    if (strcmp(name, \".\") == 0 || strcmp(name, \"..\") == 0) return ORB_GAL_DIR_ALBUM;",
     "photo"),
    ("the walk's table grows a duplicate slot",
     "    if (at < *n && strcmp(albums[at].name, name) == 0) return (int)at;   /* one folder, one id */",
     "    if (false) return (int)at;", "photo"),
    ("the migration upgrades a card that has folders",
     "    if (fmt_ver == 1 && !folders_seen) return ORB_FX_MIG_UPGRADE;",
     "    if (fmt_ver == 1) return ORB_FX_MIG_UPGRADE;", "photo"),
    ("the served gen drops the selection's term",
     "    const uint32_t g = gal_ix.generation + gal_sel_gen;",
     "    const uint32_t g = gal_ix.generation;", "photo"),
    ("a no-op select still bumps the served gen",
     "    } else if ((uint32_t)gal_sel_album == (uint32_t)i) {",
     "    } else if (false) {", "photo"),
    # ---- the worker's own seams, mutated in main's file and judged by the policy checks ----
    ("the pass gate forgets the settle window",
     "return mounted && !usb_owned && !share_held && idle_ms >= 1000u;",
     "return mounted && !usb_owned && !share_held && (idle_ms >= 1000u || idle_ms > 99u);",
     "photo"),
    ("the pass gate lets a pass run through an upload",
     "!usb_owned && !share_held", "!(usb_owned > 1) && !share_held", "photo"),
    ("the pass gate ignores the share",
     "!usb_owned && !share_held", "!usb_owned && !(share_held > 1)", "photo"),
    ("the PSRAM gate is one byte too generous",
     "return largest_block >= need + slack;", "return largest_block > need + slack;", "photo"),
    ("a block the encoder took (its positive size) is read as an error, so (c) dies",
     "    if ((int)e < 0) {",
     "    if (e != JPEG_ERR_OK) {", "photo"),
    ("the end of the file is called a card failure",
     "            if (r < 0) { b->res->err = GAL_R_READ; return done; }",
     "            if (r <= 0) { b->res->err = GAL_R_READ; return done; }", "photo"),
    ("the reader never looks for the hush, and a delete unlinks under it",
     "            if (pb_hushed()) { b->res->err = GAL_R_READ; return done; }",
     "            if (pb_hushed() && 0) { b->res->err = GAL_R_READ; return done; }", "photo"),
    ("a hush is blamed on the file instead of the card",
     "            if (pb_hushed()) { b->res->err = GAL_R_READ; return done; }",
     "            if (pb_hushed()) { b->res->err = GAL_R_TRUNC; return done; }", "photo"),
    ("a READY photo missing its (c) is never finished",
     "    if (have_c || row->status != GAL_READY) return 0;",
     "    return 0;", "photo"),
    ("a given-up (c) comes due again for being missing",
     "    return !(row->reason == GAL_R_WRITE && row->fails >= 2);",
     "    return 1;", "photo"),
    ("a READY photo's (c) overflow is never retried at q60",
     "if (row->reason == GAL_R_WRITE && row->fails == 1) { *quality = 60; return 1; }",
     "if (0) { *quality = 60; return 1; }", "photo"),
    ("an overflow leaves the photo FAILED, so the dial never shows its (b)",
     "            row->status = GAL_READY; row->reason = GAL_R_WRITE; row->fails = 1;",
     "            row->status = GAL_FAILED; row->reason = GAL_R_WRITE; row->fails = 1;", "photo"),
    ("the (c) retry comes back at full quality",
     "row->reason == GAL_R_WRITE && row->fails == 1 ? 60 : 75;",
     "row->reason == GAL_R_WRITE && row->fails == 1 ? 75 : 75;", "photo"),
    ("a second overflow is retried anyway",
     "if (row->reason == GAL_R_WRITE && row->fails >= 2) {",
     "if (row->reason == GAL_R_WRITE && row->fails >= 3) {", "photo"),
    ("a parked row goes back in the queue",
     "if (row->status == GAL_PARKED)  { *quality = 0; return 0; }",
     "if (row->status == GAL_PARKED)  { *quality = 75; return 1; }", "photo"),
    ("the (c) ladder never climbs past its first rung",
     "row->fails = 2;", "row->fails = 1;", "photo"),
    ("a row parks only at four failures",
     "row->status = row->fails >= 3 ? GAL_PARKED : GAL_FAILED;",
     "row->status = row->fails >= 4 ? GAL_PARKED : GAL_FAILED;", "photo"),
    ("every pass bumps the generation",
     "return moved ? before + 1 : before;",
     "return moved ? before + 1 : before + 1;", "photo"),
    ("an I/O error is not a reason to keep the index",
     "return !io_error && !truncated && (counted == 0 || kept > 0);",
     "return !(io_error && 0) && !truncated && (counted == 0 || kept > 0);", "photo"),
    ("a walk that stopped at its cap still empties the index",
     "return !io_error && !truncated && (counted == 0 || kept > 0);",
     "return !io_error && !(truncated && 0) && (counted == 0 || kept > 0);", "photo"),
    ("a walk that kept nothing still empties the index",
     "(counted == 0 || kept > 0)", "(counted == 0 || kept > 1)", "photo"),
    ("staleness stops trusting the header's size",
     "if (!gal_disc_hdr_parse(hdr, &f) || f.size != row->size) return 1;",
     "if (!gal_disc_hdr_parse(hdr, &f)) return 1;", "photo"),
    ("a serving row is served whatever its status",
     "if (row->status != GAL_READY) return -1;",
     "if (row->status == GAL_PARKED) return -1;", "photo"),
    ("the cache path lets a short key through",
     """    if (strlen(key) != ORB_GAL_KEY_HEX) return false;
    for (int i = 0; i < ORB_GAL_KEY_HEX; i++)""",
     """    if (strlen(key) > ORB_GAL_KEY_HEX) return false;
    for (int i = 0; i < (int)strlen(key); i++)""", "photo"),
    ("the cache path takes any extension",
     '    if (strcmp(ext, ".disc") != 0 && strcmp(ext, ".th") != 0 && strcmp(ext, ".jpg") != 0 &&\n        strcmp(ext, ".crop.jpg") != 0 && strcmp(ext, ".peek") != 0) return false;',
     '    if (false) return false;', "photo"),
    ("index.bin's load skips its checksum",
     "    if (rd32(buf + 16) != gal_crc32(buf + 32, need - 32)) return false;\n    /* The name table, before any row reads it",
     "    if (0) return false;\n    /* The name table, before any row reads it"),
    ("index.bin's crc covers the header, not the records",
     "wr32(buf + 16, gal_crc32(buf + 32, need - 32));",
     "wr32(buf + 16, gal_crc32(buf, 32));"),
    # gal7-2: the name table and the album byte, each pinned by ck_index's v2 block
    # and ck_merge's adoption checks, each mutated on its own.
    ("index.bin writes the v1 version byte",
     "buf[24] = (uint8_t)ORB_GAL_FMT_VERSION;",
     "buf[24] = 1;"),
    ("index.bin's crc stops at the records, table unpaid",
     "    if (rd32(buf + 16) != gal_crc32(buf + 32, need - 32)) return false;\n    /* The name table, before any row reads it",
     "    if (rd32(buf + 16) != gal_crc32(buf + 32, (size_t)cnt * ORB_GAL_REC_BYTES)) return false;\n    /* The name table, before any row reads it"),
    ("the name table's padding may hold junk",
     "        for (size_t k = nl; k < ORB_GAL_NAME_MAX; k++)\n            if (slot[k] != 0) return false;                  /* padding is NUL, never junk */",
     "        for (size_t k = nl; k < ORB_GAL_NAME_MAX && 0; k++)\n            if (slot[k] != 0) return false;"),
    ("the record's album byte is not read",
     "        r->album = rec[76];",
     "        r->album = 0;"),
    ("the merge leaves a moved file's row in its old album",
     "        } else if (walk->albums && r->album != w->album) {",
     "        } else if (false) {"),
    ("the merge will not adopt the walk's table",
     "        memcpy(ix->albums, walk->albums, sizeof(gal_album_t) * (size_t)walk->album_n);\n        ix->album_n = walk->album_n;",
     "        ix->album_n = walk->album_n;\n        ix->album_n = walk->album_n;"),
    ("the READY count ignores the album filter",
     "        if (album >= 0 && (!sel || rows[r].album != (uint8_t)album)) continue;",
     "        if (false) continue;"),
    ("an album filter outside the table counts everything",
     "    const int sel = (album >= 0 && albums != NULL && album_n >= 1 &&\n                     (uint32_t)album < album_n && (uint32_t)album < ORB_GAL_ALBUM_MAX);",
     "    const int sel = (album >= 0);"),
    ("the merge matches rows by name alone",
     "if (strncmp(r->key, w->key, ORB_GAL_KEY_HEX + 1) != 0 || r->size != w->size) {",
     "if (r->size != w->size) {"),
    ("the merge does not prune a gone name's key",
     "            prune_add(prune, ix->rows[i].key);",
     "            if (ix->count > 1u << 30) prune_add(prune, ix->rows[i].key);"),
    ("the merge's collision leaves the survivor standing ready",
     "if (prune) prune->requeue++;",
     "if (prune && 0) prune->requeue++;"),
    ("gal_scale_for is one decimation off",
     "if ((rw >> s) >= ORB_GAL_SIDE && (rh >> s) >= ORB_GAL_SIDE) return s;",
     "if ((rw >> s) > ORB_GAL_SIDE && (rh >> s) > ORB_GAL_SIDE) return s;"),
    ("the preview's width is not floored to the encoder's 16",
     "w &= ~15u;",
     "w += 0u;"),
    ("the preview's 1024 cap is not applied",
     "if (long_side > ORB_GAL_PREV_MAX) {",
     "if (long_side > (uint32_t) -1) {"),
    ("EXIF: the IFD0 offset is taken on trust",
     "if (ifd > tn || tn - ifd < 2) return 1;",
     "if (0) return 1;"),
    ("EXIF: a big-endian TIFF is parsed as a little-endian one",
     "const bool le = t[0] == 'I';",
     "const bool le = true;"),
    ("EXIF: the segment walk reads through the SOS",
     "if (m == 0xDA || m == 0xD9) break;",
     "if (m == 0xD9) break;"),
    ("the marker walk does not say it reached the SOS",
     "if (flags) *flags |= GAL_M_SOS;",
     "if (flags && 0) *flags |= GAL_M_SOS;"),
    ("a progressive frame is judged by tjpgd alone",
     "if (flags & GAL_M_PROGRESSIVE) return GAL_R_PROGRESSIVE;",
     "if (0) return GAL_R_PROGRESSIVE;"),
    ("the flush rounds a dest row's source end down",
     "const int src_end = (int)(((int64_t)(d + 1) * b->side + ORB_GAL_SIDE - 1) / ORB_GAL_SIDE);",
     "const int src_end = (int)((int64_t)(d + 1) * b->side / ORB_GAL_SIDE);"),
    ("the flush leaves its sums behind when it clears a row",
     "a[x][0] = a[x][1] = a[x][2] = a[x][3] = 0;",
     "a[x][3] = 0;"),
    ("the disc cut walks its rows backwards",
     "for (uint32_t y = 0; y < ORB_DISC_SIDE; y++) {",
     "for (int y = (int)ORB_DISC_SIDE - 1; y >= 0; y--) {"),
    ("(b)'s payload count is not checked on the read",
     "    if (rd32(h + 8) != payload) return false;",
     "    if (0) return false;"),
    ("the staleness check ignores the original's size",
     "    if (f.size != size) return true;",
     "    if (size && 0) return true;"),
    ("the key drops the NUL between the name and the size",
     'h = gal_fnv1a64("", 1, h);',
     'h = gal_fnv1a64("", 0, h);'),
    ("crc32 answers without its final complement",
     "    return ~c;",
     "    return c;"),
    ("the crop's quarter-turn is not undone on its centre",
     "    gal_sym_undo(GAL_R[((c->rot % 4) + 4) % 4], &cx, &cy);\n",
     ""),
    ("the crop's centre is read on the stored pixels, not the EXIF-rotated photo (plan §2.5)",
     "    gal_sym_undo(GAL_E[orient - 1], &cx, &cy);\n",
     ""),
    ("the undo transposes before it unflips",
     "    *x = t[0] ? vy : vx;\n    *y = t[0] ? vx : vy;",
     "    *x = t[0] ? (t[2] ? 1.0f - *y : *y) : vx;\n    *y = t[0] ? (t[1] ? 1.0f - *x : *x) : vy;"),
    ("the index's load ignores the caller's cap",
     "    if (album_n < 1 || album_n > ORB_GAL_ALBUM_MAX) return false;\n    const uint32_t cnt = rd32(buf + 4);\n    if (cnt > cap || cnt > ORB_GAL_MAX_FILES) return false;",
     "    if (album_n < 1 || album_n > ORB_GAL_ALBUM_MAX) return false;\n    const uint32_t cnt = rd32(buf + 4);\n    if (cnt > ORB_GAL_MAX_FILES) return false;"),
    ("the band's row window is forgotten and sums land in one slot",
     "uint16_t (*a)[4] = b->acc + (dy % ORB_GAL_BAND_ROWS) * ORB_GAL_SIDE;",
     "uint16_t (*a)[4] = b->acc;"),
    ("the preview's height is floored to whole rows instead of rounded up",
     "        h = (uint32_t)((((uint64_t)fh * ORB_GAL_PREV_MAX) + long_side - 1) / long_side); /* ceil */",
     "        h = (uint32_t)(((uint64_t)fh * ORB_GAL_PREV_MAX) / long_side);                   /* floor */"),
    # ---- gal2 §4: the boundary, the flip, the pieces, the answers (§8's named set) ----
    ('a served .disc may be longer than the render (gal2 §4.3, the named mutant)',
     '    return size == (uint64_t)ORB_GAL_HDR_BYTES + ORB_GAL_PAYLOAD;',
     '    return size >= (uint64_t)ORB_GAL_HDR_BYTES + ORB_GAL_PAYLOAD;', "fmt"),
    ("the served .disc's boundary is one byte loose",
     '    return size == (uint64_t)ORB_GAL_HDR_BYTES + ORB_GAL_PAYLOAD;',
     '    return size == (uint64_t)ORB_GAL_HDR_BYTES + ORB_GAL_PAYLOAD + 1;', "fmt"),
    ("the app's numbering counts rows that are not READY",
     '        if (rows[r].status != GAL_READY) continue;',
     '        if (0 && rows[r].status != GAL_READY) continue;', "fmt"),
    ('ready_row answers the first READY row for every index',
     '        if (found < 0 && nth == i) found = (int32_t)r;',
     '        if (nth >= i) found = (int32_t)r;', "fmt"),
    ("the read takes the sidecar's size on faith (gal2 §4.3)",
     '             gal_disc_fits((uint64_t)st.st_size);',
     '             st.st_size == st.st_size;', "photo"),
    ("the payload is read before the header is signed (gal2 §4.3's named mutant)",
     "             (quick ? gal_peek_hdr_parse(hdr, hf) : gal_disc_hdr_parse(hdr, hf));",
     "             (quick ? gal_peek_hdr_parse(hdr, hf) : (hdr[0] == 'G'));", "photo"),
    ('a stale sidecar leaves the row where it stands',
     '            gal_row_re(gal_ix.rows + at, name, esize, GAL_PENDING, GAL_R_NONE, 0);',
     '            gal_row_re(gal_ix.rows + at, name, esize, GAL_READY, GAL_R_NONE, 0);', "photo"),
    ("the flip forgets the row's debt",
     '            gal_row_re(gal_ix.rows + at, name, esize, GAL_PENDING, GAL_R_NONE, 0);',
     '            gal_row_re(gal_ix.rows + at, name, esize, GAL_PENDING, GAL_R_WRITE,\n'
     '                       gal_ix.rows[at].fails);', "photo"),
    ('the flip moves the row and not the generation',
     '            gal_row_re(gal_ix.rows + at, name, esize, GAL_PENDING, GAL_R_NONE, 0);\n            gal_ix.generation++;',
     '            gal_row_re(gal_ix.rows + at, name, esize, GAL_PENDING, GAL_R_NONE, 0);', "photo"),
    ('the healed row is never posted for its render',
     '        if (ps >= 0) gal_job(GAL_JOB_ONE, (uint8_t)ps);',
     '        if (ps >= 0 && 0) gal_job(GAL_JOB_ONE, (uint8_t)ps);', "photo"),
    ("abandon is checked only at the dequeue (gal2 §4.4's named mutant)",
     '        if (left > 0 && !gal_plane_still_mine(slot, seq)) aborted = 1;',
     '        if (0 && left > 0 && !gal_plane_still_mine(slot, seq)) aborted = 1;', "photo"),
    ('an abandoned job is dropped without closing the entry',
     '    if (e->state == ORB_PHOTO_PLANE_ABANDON) {',
     '    if (0 && e->state == ORB_PHOTO_PLANE_ABANDON) {', "photo"),
    ("every piece lands at the plane's head, over its predecessor",
     '        memcpy((uint8_t *)plane + off, buf, want);',
     '        memcpy((uint8_t *)plane, buf, want);', "photo"),
    ("the payload skips the piece buffer, so the plane holds the file's cut rows",
     '            got = fread(buf, 1, want, f);',
     '            got = fread((uint8_t *)plane + off, 1, want, f);', "photo"),
    ("the read starts at the file's first byte, header and all",
     '            seeked = fseek(f, ORB_GAL_HDR_BYTES, SEEK_SET) == 0;',
     '            seeked = fseek(f, 0, SEEK_SET) == 0;', "photo"),
    ('the disc reaches the glass unexpanded (gal2 §4.5)',
     '        orb_disc_expand_inplace((uint8_t *)plane, ORB_GAL_SIDE); /*',
     '        (void)plane; /*', "photo"),
    ('no card answers with a read failure instead of its own reason',
     '        gal_plane_result(slot, seq, ORB_PHOTO_PLANE_FAIL, GAL_PLANE_NOCARD);',
     '        gal_plane_result(slot, seq, ORB_PHOTO_PLANE_FAIL, GAL_PLANE_READ);', "photo"),
    ('an OK result stays on offer forever (the one-shot is lost)',
     '    if (st == ORB_PHOTO_PLANE_OK || st == ORB_PHOTO_PLANE_FAIL)',
     '    if (st == ORB_PHOTO_PLANE_FAIL)', "photo"),
    ('a dropped post leaves the entry BUSY with no job behind it',
     '        e->state = ORB_PHOTO_PLANE_FREE;\n        pl_unlock();\n    }\n    return ESP_OK;',
     '        pl_unlock();\n    }\n    return ESP_OK;', "photo"),
    ("another original's header on this key reads as this row's render",
     "    if (!fail && hf.size != esize) fail = GAL_PLANE_STALE;",
     "    if (!fail && 0 && hf.size != esize) fail = GAL_PLANE_STALE;", "photo"),
    # ---- crops.json, format 2 (design §3): the reader's rules, the sort, the writer's bounds --
    ("the second row for a name wins over the first (§3's first-wins rule)",
     "        if (dup) continue;                                  /* §3: the first row for a name wins */",
     "        if (dup < 0) continue;                              /* every row for a name lands */"),
    ("rows for different names are treated as duplicates of each other",
     "            if (!strcmp(ents[i].name, nm)) { dup = 1; break; }",
     "            if (ents[i].name[0] == nm[0]) { dup = 1; break; }"),
    ("the crops table is sorted the other way, so the document is not canonical",
     "    return strcmp(((const gal_crop_ent_t *)a)->name, ((const gal_crop_ent_t *)b)->name);",
     "    return strcmp(((const gal_crop_ent_t *)b)->name, ((const gal_crop_ent_t *)a)->name);"),
    ("any version number is taken as format 2",
     "                if (r != ORB_JSON_NUM || t.num != 2.0) return -1;    /* any other v is no crops */",
     "                if (r != ORB_JSON_NUM) return -1;                   /* any number is a v */"),
    ("a member with a key over 31 bytes refuses the whole document",
     "        if (state == 1) {                                   /* the root's own members, by key */",
     "        if (state == 1) {                                   /* the root's own members, by key */\n"
     "            if (t.key_trunc) return -1;                     /* a cut key is not ours to read */"),
    ("a row whose name the photo rule refuses is kept anyway",
     "                        gal_photo_path_ok(t.str) && !nm[0])",
     "                        !nm[0])"),
    ("a centre past the ends is stored instead of clamped back",
     "        if (cx < 0.0f) cx = 0.0f; else if (cx > 1.0f) cx = 1.0f;",
     "        if (cx < -1e30f) cx = 0.0f; else if (cx > 1e30f) cx = 1.0f;"),
    ("the zoom's top clamp is set a hundred times too high",
     "        if (zoom > 16.0f) zoom = 16.0f;",
     "        if (zoom > 1600.0f) zoom = 16.0f;"),
    ("the count runs past the cap the table is sized to",
     "        if (ents == NULL) { if (kept < ORB_GAL_MAX_FILES) kept++; continue; }",
     "        if (ents == NULL) { kept++; continue; }"),
    ("the writer prints six digits instead of nine, and a crop stops round-tripping",
     "                           \"{\\\"name\\\":\\\"%s\\\",\\\"size\\\":%\" PRIu32 \",\\\"cx\\\":%.9g,\\\"cy\\\":%.9g,\"\n"
     "                           \"\\\"zoom\\\":%.9g,\\\"rot\\\":%d}\",",
     "                           \"{\\\"name\\\":\\\"%s\\\",\\\"size\\\":%\" PRIu32 \",\\\"cx\\\":%.6g,\\\"cy\\\":%.6g,\"\n"
     "                           \"\\\"zoom\\\":%.6g,\\\"rot\\\":%d}\","),
    ("a row is allowed past its own line by the width of the joiner",
     "        if (k == 0 || k + 2 > sizeof line) return 0;     /* a row over its own line: refused */",
     "        if (k == 0 || k > sizeof line) return 0;         /* the buffer's own edge only */"),
    ("the writer promises bytes past the buffer it was given",
     "    if (need > cap) return 0;                            /* §3: 0, and nothing promised in out */",
     "    if (need > cap + 1) return 0;                        /* a byte over is close enough */"),
    ("a table one row past its cap is allowed to grow",
     "    if (n >= cap) return -1;                            /* no room for one more name */",
     "    if (n > cap) return -1;                             /* room for one past the cap */"),
    ("the found row is taken to be the one above the match",
     "        if (c == 0) { *found = 1; return mid; }",
     "        if (c == 0) { *found = 1; return mid + 1; }"),
    ("the finder answers a crop whose size is not the file's",
     "    if (want && one.crop.size != want) return false;    /* a different file: back to auto */",
     "    if (0 && one.crop.size != want) return false;       /* any size is the same file */"),
    ("a fifth quarter-turn is a rotation the strict domain accepts",
     "    return c->rot >= 0 && c->rot <= 3;",
     "    return c->rot >= 0 && c->rot <= 4;"),
    ("the strict domain refuses a centre at exactly zero",
     "    if (!(c->cx >= 0.0f && c->cx <= 1.0f)) return false;",
     "    if (!(c->cx > 0.0f && c->cx <= 1.0f)) return false;"),
    # ---- the routes' door: the index's spelling of a name (ruling 20's case rule) ----
    ("the case fold is gone: IMG_1.JPG is no longer img_1.jpg to the route that opens it",
     "    return (c >= 'A' && c <= 'Z') ? c + 32u : c;", "    return c;", "photo"),
    ("the fold reaches past ASCII, so a route canonicalises onto a row the card cannot name",
     "    return (c >= 'A' && c <= 'Z') ? c + 32u : c;",
     # 0x80, not 0xC0: a UTF-8 accent's two bytes differ in the CONTINUATION byte ("É" is
     # C3 89, "é" is C3 A9), so only a fold that reaches there can answer true for a name the
     # index does not hold in the case it holds — which is the check this mutant must turn red.
     "    return ((c >= 'A' && c <= 'Z') || c >= 0x80) ? (c | 0x20u) : c;", "photo"),
    ("the row is found and the caller's own bytes are copied back anyway",
     '    snprintf(out, ORB_GAL_NAME_MAX, "%s", canon ? gal_ix.rows[at].name : name);',
     '    snprintf(out, ORB_GAL_NAME_MAX, "%s", name);', "photo"),
    ("a name with no row is answered true, and the route keys a photo that is not there",
     "    const bool canon = at < gal_ix.count;",
     "    const bool canon = at <= gal_ix.count;", "photo"),
    # ---- gal6: the quick look's own rules, each with the mutant that names it ----
    ("the fallback is cut: a missing quick look now fails the glance",
     "    if (quick && fail && !gone)\n        fail = gal_plane_read(slot, seq, false, plane, key, esize, &stale, &gone);",
     "    if (0 && quick && fail && !gone)\n        fail = gal_plane_read(slot, seq, false, plane, key, esize, &stale, &gone);", "photo"),
    ("the serve forgets which file its entry was owed",
     "    quick = e->quick != 0;                               /* gal6 \u00a73: which file this entry is owed */",
     "    quick = false;", "photo"),
    ("the peek is bounded by the plate's size rule",
     "             (quick ? gal_peek_fits((uint64_t)st.st_size)\n                    : gal_disc_fits((uint64_t)st.st_size));",
     "             gal_disc_fits((uint64_t)st.st_size);", "photo"),
    ("the peek's header is parsed as a plate header",
     "             (quick ? gal_peek_hdr_parse(hdr, hf) : gal_disc_hdr_parse(hdr, hf));",
     "             gal_disc_hdr_parse(hdr, hf);", "photo"),
    ("box-down ignores the buffer's capacity",
     "    if (out_cap_px < GAL_PEEK_SQUARE) return false;",
     "    if (out_cap_px < 1) return false;"),
    ("the doubling walks top-down and eats its own input",
     "    for (uint32_t y = small; y-- > 0;) {\n        uint16_t *d0 = sq + (size_t)(2u * y) * (2u * small);",
     "    for (uint32_t y = 0; y < small; y++) {\n        uint16_t *d0 = sq + (size_t)(2u * y) * (2u * small);"),
    ("the box-down truncates instead of rounding",
     "                                (((uint32_t)q1[0] >> 11) & 0x1Fu) + (((uint32_t)q1[1] >> 11) & 0x1Fu) + 2u) >> 2;",
     "                                (((uint32_t)q1[0] >> 11) & 0x1Fu) + (((uint32_t)q1[1] >> 11) & 0x1Fu)) >> 2;"),
    ("the peek's cut walks its rows backwards",
     "    for (uint32_t y = 0; y < GAL_PEEK_SIDE; y++) {\n        uint32_t x0, x1;\n        orb_disc_span_n(GAL_PEEK_SIDE, y, &x0, &x1);",
     "    for (uint32_t y = GAL_PEEK_SIDE; y-- > 0;) {\n        uint32_t x0, x1;\n        orb_disc_span_n(GAL_PEEK_SIDE, y, &x0, &x1);"),
    ("the .peek header packs the caller's side and payload",
     "    gal_hdr_fields g = *f;\n    g.side = GAL_PEEK_SIDE;\n    g.payload = GAL_PEEK_PAYLOAD;",
     "    gal_hdr_fields g = *f;"),
    ("the heal rewrites any peek the size agrees with",
     "        owed = !(stat(peek, &st) == 0 && S_ISREG(st.st_mode) &&\n                 gal_peek_fits((uint64_t)st.st_size));\n        card_release();\n        fx_yield();\n    } else return 0;                                   /* the card is gone: nothing is owed to it */\n    if (!owed && card_hold()) {       /* the right size is not yet the right file: a whole-sized\n                                       * .peek with a dead signature is a foreign file under this\n                                       * name, and the pass that trusts it shows garbage forever */\n        FILE *pf = fopen(peek, \"rb\");\n        uint8_t ph[ORB_GAL_HDR_BYTES];\n        owed = !(pf != NULL && fread(ph, 1, ORB_GAL_HDR_BYTES, pf) == ORB_GAL_HDR_BYTES &&\n                 gal_peek_hdr_parse(ph, &hf) && hf.size == size);",
     "        owed = !(stat(peek, &st) == 0 && S_ISREG(st.st_mode) &&\n                 gal_peek_fits((uint64_t)st.st_size));\n        card_release();\n        fx_yield();\n    } else return 0;                                   /* the card is gone: nothing is owed to it */\n    if (false && card_hold()) {\n        FILE *pf = fopen(peek, \"rb\");\n        uint8_t ph[ORB_GAL_HDR_BYTES];\n        owed = !(pf != NULL && fread(ph, 1, ORB_GAL_HDR_BYTES, pf) == ORB_GAL_HDR_BYTES &&\n                 gal_peek_hdr_parse(ph, &hf) && hf.size == size);", "photo"),
    ("one job's timings are not zeroed: serve two, read a sum",
     "    gal_pl_hold_us = gal_pl_read_us = gal_pl_copy_us = gal_pl_expand_us = 0;",
     "    ;", "photo"),
    ("the serve's quick tail re-cuts what it doubled",
     "            orb_disc_expand_inplace((uint8_t *)plane, GAL_PEEK_SIDE);\n            gal_peek_double((uint16_t *)plane, GAL_PEEK_SIDE);",
     "            orb_disc_expand_inplace((uint8_t *)plane, GAL_PEEK_SIDE);\n            gal_peek_double((uint16_t *)plane, GAL_PEEK_SIDE);\n            (void)gal_disc_cut((uint16_t *)plane);", "photo"),
    # ---- gal8-3: the display path, the index edits, the crops carry ----
    ("a display path may run past the record's 55 bytes",
     "    if (n > GAL_NAME_MAX) return false;\n    const char *slash", "    const char *slash"),
    ("a display path's bound is read with strlen (an unterminated record runs off)",
     "    const size_t n = strnlen(path, ORB_GAL_NAME_MAX);", "    const size_t n = strlen(path);"),
    ("a display path's folder half skips the name rule",
     "    return gal_photo_name_ok(album) && gal_photo_name_ok(slash + 1);",
     "    return album[0] != 0 && gal_photo_name_ok(slash + 1);"),
    ("a display path's file half skips the name rule",
     "    return gal_photo_name_ok(album) && gal_photo_name_ok(slash + 1);",
     "    return gal_photo_name_ok(album) && slash[1] != 0;"),
    ("a joined path is cut to the field instead of refused",
     "    if (n <= 0 || n > GAL_NAME_MAX) { out[0] = '\\0'; return false; }",
     "    if (n <= 0) { out[0] = '\\0'; return false; }"),
    ("a joined path's album skips the name rule",
     "    if (album[0] != '\\0' && !gal_photo_name_ok(album)) return false;", ""),
    ("the pack refuses a display path again",
     "        if (!gal_photo_path_ok(r->name) || strlen(r->key) != ORB_GAL_KEY_HEX) return 0;",
     "        if (!gal_photo_name_ok(r->name) || strlen(r->key) != ORB_GAL_KEY_HEX) return 0;"),
    ("the loader refuses a display path again",
     "        if (rec[ORB_GAL_NAME_MAX - 1] || !gal_photo_path_ok((const char *)rec)) return false;",
     "        if (rec[ORB_GAL_NAME_MAX - 1] || !gal_photo_name_ok((const char *)rec)) return false;"),
    ("crops.json drops a folder photo's row",
     "                        gal_photo_path_ok(t.str) && !nm[0])",
     "                        gal_photo_name_ok(t.str) && !nm[0])"),
    ("put refuses a folder photo's row",
     "    if (!gal_photo_path_ok(name)) return -1;\n    if (crop != NULL && !gal_crop_ok(crop)) return -1;",
     "    if (!gal_photo_name_ok(name)) return -1;\n    if (crop != NULL && !gal_crop_ok(crop)) return -1;"),
    ("the merge drops a folder photo's walk entry",
     "        if (nl == 0 || nl >= ORB_GAL_NAME_MAX || !gal_photo_path_ok(w->name)) continue;",
     "        if (nl == 0 || nl >= ORB_GAL_NAME_MAX || !gal_photo_name_ok(w->name)) continue;"),
    ("an album add lands on one the table holds",
     "        if (op != GAL_EDIT_ALBUM_DROP && alb_slot(ix, to) >= 0) return GAL_EDIT_EXISTS;", ""),
    ("the 16-slot table takes a seventeenth",
     "        if (op == GAL_EDIT_ALBUM_ADD && ix->album_n >= ORB_GAL_ALBUM_MAX) return GAL_EDIT_FULL;",
     "        if (op == GAL_EDIT_ALBUM_ADD && ix->album_n > ORB_GAL_ALBUM_MAX) return GAL_EDIT_FULL;"),
    ("a rename that its photos' paths cannot hold half-happens",
     "                if (!gal_photo_path(to, leaf ? leaf + 1 : ix->rows[i].name, np))\n                    return GAL_EDIT_LONG;",
     "                (void)gal_photo_path(to, leaf ? leaf + 1 : ix->rows[i].name, np);"),
    ("a renamed album's rows lose their folder (to the root)",
     "        if (op == GAL_EDIT_ALBUM_RENAME) map[from] = (uint8_t)alb_slot(ix, to);  /* its rows follow */\n", ""),
    ("a dropped album's rows stay behind",
     "            if (mine && op == GAL_EDIT_ALBUM_DROP) continue;   /* the folder went: so do its rows */\n", ""),
    ("rows keep their old slot after the table moves",
     "            r->album = map[r->album] == 0xFF ? 0 : map[r->album];", "            (void)map;"),
    ("an album edit never moves the generation",
     "        ix->count = keep;\n        ix->generation++;", "        ix->count = keep;"),
    ("a renamed album's photos keep their old keys",
     "                memcpy(r->name, np, strlen(np));\n                gal_key(r->name, r->size, r->key);",
     "                memcpy(r->name, np, strlen(np));"),
    ("the table sorts a new album the wrong way round",
     "        if (!placed && strcmp(add, was[i].name) < 0) {",
     "        if (!placed && strcmp(add, was[i].name) > 0) {"),
    ("a moved photo keeps its old key",
     "    memcpy(r->name, b, strlen(b));\n    gal_key(r->name, r->size, r->key);",
     "    memcpy(r->name, b, strlen(b));"),
    ("a moved photo keeps its old album",
     "    r->album = (uint8_t)slot;\n", ""),
    ("a move lands on a row that stands",
     "    if (edit_row(ix, b) >= 0) return GAL_EDIT_EXISTS;\n", ""),
    ("a copy runs past the row cap",
     "    if (op != GAL_EDIT_MOVE && (ix->count >= ix->cap || ix->count >= ORB_GAL_MAX_FILES))\n        return GAL_EDIT_FULL;\n",
     ""),
    ("a bare copy keeps the source's READY (the pass never converts it)",
     "        r->status = GAL_PENDING;\n        r->reason = GAL_R_NONE;\n        r->fails = 0;\n",
     "        r->reason = GAL_R_NONE;\n        r->fails = 0;\n"),
    ("a photo edit never moves the generation",
     "        r->fails = 0;\n    }\n    ix->generation++;\n    return GAL_EDIT_OK;",
     "        r->fails = 0;\n    }\n    return GAL_EDIT_OK;"),
    ("a moved crops row stays behind too",
     "        if (op == GAL_EDIT_MOVE) n2 = gal_crops_put(ents, n2, cap, a, NULL);\n", ""),
    ("an album rename's crops carry takes TX/ for T/",
     "            if (!strncmp(ents[i].name, a, al) && ents[i].name[al] == '/') { hit = i; break; }",
     "            if (!strncmp(ents[i].name, a, al)) { hit = i; break; }"),
    ("an album rename's crops carry counts nothing",
     "    if (moved) *moved = went;\n    return n;", "    return n;"),
]


def run_all(d, tmp):
    """Every check, in the order that reads best when one of them fails."""
    ck_key(d)
    ck_exif(d)
    ck_markers(d)
    ck_classify(d)
    ck_crop(d)
    ck_scale(d)
    ck_prev(d)
    ck_strip(d, tmp)
    ck_hdr(d)
    ck_index(d, tmp)
    ck_crops(d, tmp)
    ck_merge(d)
    ck_pname(d)
    ck_album_edit(d, tmp)
    ck_band(d, tmp)
    ck_map(d)
    ck_cut(d, tmp)
    ck_ready_fmt(d)
    ck_nulls(d)


def build_src(src, tmp, out, objdir=None):
    """The shipped .c verbatim, the tokenizer it uses, and the driver: one gcc call."""
    drv = os.path.join(tmp, "drv.c")
    with open(drv, "w") as f:
        f.write(DRIVER_A + DRIVER_B)
    args = ["gcc", "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror", "-D_GNU_SOURCE",
            "-fsanitize=address"]
    for i in INC:
        args += ["-I", i]
    r = subprocess.run(args + [drv, src, JSON_C, "-lm", "-o", out], capture_output=True, text=True)
    return r.stderr if r.returncode else ""


def build_engine(tmp, exe, csrc=None):
    """The engine .c verbatim beside the shipped fmt .c, its fixture driver, and a stand-in
    esp_err.h so the real sd headers can be read on the host: one gcc call. `csrc` replaces the
    shipped orb_photo.c — the mutation runner's hook for the worker's own half."""
    drv = os.path.join(tmp, "drve.c")
    with open(drv, "w") as f:
        f.write(DRIVER_E)
    stub = os.path.join(tmp, "esp_stub")
    os.makedirs(stub, exist_ok=True)
    with open(os.path.join(stub, "esp_err.h"), "w") as f:
        f.write(ESP_FIX)
    args = ["gcc", "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror", "-D_GNU_SOURCE",
            "-DORB_PHOTO_HOST_TEST", "-fsanitize=address", "-I", PAGE_INC]
    for i in INC:
        args += ["-I", i]
    r = subprocess.run(args + ["-I", stub, drv, csrc or PHOTO_C, TREE_C, RULES_C, FMT_C, JSON_C,
                               "-lm", "-o", exe],
                       capture_output=True, text=True)
    return r.stderr if r.returncode else ""


def main():
    global fails, checks
    mode_mut = "--mutations" in sys.argv[1:]
    with tempfile.TemporaryDirectory(prefix="hostphoto") as tmp:
        ck_name_lint()
        ck_engine_lints()
        ck_lease_lints()
        ck_album_lints()
        if mode_mut:
            caught = 0
            # the formats' half unmutated, once: ck_engine checks a mutated engine against it
            ref_exe = os.path.join(tmp, "refdrv")
            err = build_src(FMT_C, tmp, ref_exe)
            if err:
                sys.exit("COMPILE failed:\n" + err[-4000:])
            for entry in MUTATIONS:
                label, old, new = entry[:3]
                where = entry[3] if len(entry) > 3 else "fmt"
                base = open(PHOTO_C if where == "photo" else FMT_C).read()
                if base.count(old) != 1:
                    print("MISSED  %s (the anchor appears %d times: the code moved)"
                          % (label, base.count(old)))
                    continue
                src = os.path.join(tmp, "mut.c")
                with open(src, "w") as f:
                    f.write(base.replace(old, new))
                exe = os.path.join(tmp, "mutbin")
                err = (build_engine(tmp, exe, src) if where == "photo"
                       else build_src(src, tmp, exe))
                if err:
                    print("BIT     %-54s (will not compile: a guard the compiler holds)"
                          % label)
                    caught += 1
                    continue
                fails = 0
                if where == "photo":
                    # the worker's seams, judged by the checks that pin them: the same two
                    # functions the full run reaches, on the mutated .c
                    # and the engine's end-to-end checks, so a mutant in the conversion
                    # itself (the encoder's answers, the reader's end of file) is judged too
                    ed = EngineD(exe, tmp, os.path.join(tmp, "fx"))
                    d0 = Driver(ref_exe, tmp)
                    try:
                        ck_owner_cold(exe, tmp)
                        ck_worker_gates(None, ed)
                        ck_worker_policy(None, ed)
                        ck_engine(d0, ed, tmp)
                        ck_plane(ed, tmp)
                        ck_albums_os(ed)
                        ck_peek(ed, tmp, d0)
                        ck_canon(ed, tmp)
                        ck_lease(ed, tmp)
                        ck_owner(ed, tmp)
                        bit, how = fails > 0, "%d worker/engine checks failed" % fails
                    except (SystemExit, Exception) as ex:     # a check that cannot even read
                        bit, how = True, "the engine checks died under it (%s)" % type(ex).__name__
                    finally:
                        ed.close()
                        d0.close()
                else:
                    d = Driver(exe, tmp)
                    try:
                        run_all(d, tmp)
                        FMT_ONLY_RUN[0] = True
                        try:
                            ck_peek(None, tmp, d)
                        finally:
                            FMT_ONLY_RUN[0] = False
                        bit, how = fails > 0, "%d checks failed" % fails
                    except SystemExit:
                        bit, how = True, "the driver died under it: a bound the mutant let through"
                    finally:
                        d.close()
                if bit:
                    caught += 1
                    print("BIT     %-54s (%s)" % (label, how))
                else:
                    print("MISSED  " + label)
            total = len(MUTATIONS)
            for label, fn, path, old_t, new_t in LINT_MUTATIONS:
                total += 1
                base_t = open(path).read()
                if base_t.count(old_t) != 1:
                    print("MISSED  %s (the anchor appears %d times: the code moved)"
                          % (label, base_t.count(old_t)))
                    continue
                bad = fn(base_t.replace(old_t, new_t))
                if bad:
                    caught += 1
                    print("BIT     %-54s (%s)" % (label, bad[0]))
                else:
                    print("MISSED  " + label)
            print("mutants caught %d/%d" % (caught, total))
            return 0 if caught == total else 1

        exe = os.path.join(tmp, "drv")
        err = build_src(FMT_C, tmp, exe)
        if err:
            sys.exit("COMPILE failed:\n" + err[-4000:])
        d = Driver(exe, tmp)
        run_all(d, tmp)
        exe_e = os.path.join(tmp, "drve")
        err = build_engine(tmp, exe_e)
        if err:
            sys.exit("ENGINE COMPILE failed:\n" + err[-4000:])
        ed = EngineD(exe_e, tmp, os.path.join(tmp, "fx"))
        try:
            ck_owner_cold(exe_e, tmp)
            ck_engine(d, ed, tmp)
            ck_worker_gates(d, ed)
            ck_worker_policy(d, ed)
            ck_plane(ed, tmp)
            ck_peek(ed, tmp, d)
            ck_sheet(ed, tmp)
            ck_canon(ed, tmp)
            ck_lease(ed, tmp)
            ck_owner(ed, tmp)
        finally:
            ed.close()
            d.close()
    print("photo: %d/%d checks, %d failed" % (checks - fails, checks, fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
