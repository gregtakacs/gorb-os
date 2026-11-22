#!/usr/bin/env python3
"""tools/host_theme_upload_test.py — the behavioural test for the theme upload door.

The theme twin of bench F3 (tools/host_app_upload_test.py). orb_theme_upload_end called
a re-upload "unchanged — kept as is" when the header's IDENTITY TUPLE matched (owner
name, geom_crc, art_crc, serial), before it ever looked at ?overwrite=1. The tuple
cannot see the header's bake stamps (baked_ms, baked_s) or the D43 P7 design an app
carries after its banks, so a re-bake that changed only those was dropped while
h_theme_upload answered {"state":"stored"} and queued a store of the OLD file. The rule
the app door got in F3 now holds here too:
  - byte-identical            -> ORB_THEME_UPLOAD_KEPT (200 stored, "unchanged":true);
  - a different file, no ?overwrite -> ORB_THEME_UPLOAD_E_DUP (409), old bytes stay;
  - a different file with ?overwrite -> the card holds exactly the new bytes;
  - nothing is ever answered as stored when it was not.
The tuple stays as the cheap first test (host_sd_test.py's upload lint pins its words).

This is a behavioural test, not a lint: it LIFTS the shipping door verbatim out of
main/art/orb_theme.c — orb_theme_upload_begin/_data/_end/_cancel/_recommit, the staged
commit token, card_check3 and verify_bundle3, the stem and path builders, the chunk
buffer, rd_at (both its plain and its display-tile path) and the byte comparison — and
compiles them with the SHIPPING FORMAT 3 reader (main/art/orb_bundle.c, linked whole)
under -fsanitize=address,undefined. Files are real FORMAT 3 containers written by
tools/orbbundle.py and land in a temp dir exactly where theme_file() puts them.

What is faked, each at its own boundary: the card layer (lock counted, mount always
there, a FatFs-shaped rename that refuses an existing destination as f_rename does), the
heap (counted, PSRAM asks failable on demand), the display tile rd_at borrows (switch-
able, so both read paths run), esp_random, and clock3_verdict — the §31 projection of
the clock section onto this panel, which parses the clock dialect and is not what this
door decides; the fixtures carry an app section, and the verdict answers "draws".

Cases (PASS/FAIL each; after every case the card lock is net-zero, the heap balanced
apart from the door's one long-lived chunk buffer, and no upload is left in flight):
  0 harness-sha256-vectors     the shim's sha256 against Python's (the stem hashes it)
  1 fresh-upload-stores        the first file lands under its stem, ESP_OK
  2 identical-resend-kept      byte-identical -> KEPT, card untouched, scratch dropped,
                               id still reported; 2b again over the plain pread path
                               (no display tile); 2d with ?overwrite=1 (still KEPT)
 2c compare-without-buffer     the compare's PSRAM ask refused: never "identical", so
                               E_DUP without overwrite, and the card is untouched
  3 design-twin-refused        THE CASE: same name/geometry/pixels/serial plus a D43 P7
                               design, no overwrite -> E_DUP, old bytes stay. The
                               pre-fix door says ESP_OK here and keeps the old file
  4 overwrite-replaces         the same file with overwrite=1 -> the card holds EXACTLY
                               the new bytes (pre-fix: ESP_OK over the old bytes)
  5 same-size-late-byte        a card byte flipped in the last chunk (same size, same
                               header) -> E_DUP; overwrite=1 then repairs it
 5c same-size-baked-stamp      baked_s differs, every tuple word agrees, same size ->
                               E_DUP; overwrite=1 replaces
  6 unreadable-old-file        the card file is there and will not open: never KEPT,
                               never filed unasked -> E_DUP; 6b overwrite=1 replaces it
  7 staged-commit-files-new    E_DUP's token commits exactly the refused bytes, which
                               then re-send as KEPT
  8 cancel / junk              cancel drops the scratch; a junk body is refused and
                               deleted; the card is untouched by both

--mutations plants named defects in the LIFTED text and requires each to turn a case
red. --root DIR runs against another checkout: integration-5 (the pre-fix door) must
fail cases 3, 4 and 6b.

Run:  python3 tools/host_theme_upload_test.py
      python3 tools/host_theme_upload_test.py --mutations
      python3 tools/host_theme_upload_test.py --root <tree>
"""
import hashlib
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import host_app_upload_test as hau   # brace_fn and the log/crc/sha shims, one copy
import orbbundle as ob

NL = "\n"
E_OK, E_FAIL = 0, -1
E_NO_MEM, E_INVAL_ARG, E_INVAL_STATE, E_INVAL_SIZE, E_NOT_FOUND = 0x101, 0x102, 0x103, 0x104, 0x105
E_INVAL_CRC = 0x109
E_DUP, E_KEPT = 0x0101F2, 0x0101F5

SHIM_ESP_ERR = """#pragma once
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_INVALID_SIZE 0x104
#define ESP_ERR_NOT_FOUND 0x105
#define ESP_ERR_INVALID_CRC 0x109
/* The two door codes at the values orb_theme.h gives them. orb_theme.h itself pulls in
 * the clock and voice layers, so the harness carries them; a pre-fix tree never
 * references KEPT, so one shim builds both trees and the verdicts differ. */
#define ORB_THEME_UPLOAD_E_DUP ((esp_err_t)0x0101F2)
#define ORB_THEME_UPLOAD_KEPT  ((esp_err_t)0x0101F5)
"""
SHIM_HEAP_CAPS = """#pragma once
#include <stddef.h>
#include <stdint.h>
#define MALLOC_CAP_SPIRAM   (1u << 0)
#define MALLOC_CAP_INTERNAL (1u << 1)
#define MALLOC_CAP_8BIT     (1u << 2)
#define MALLOC_CAP_DMA      (1u << 3)
void *heap_caps_malloc(size_t n, uint32_t caps);
void heap_caps_free(void *p);
"""
SHIM_MEMUTIL = """#pragma once
#include <stdbool.h>
bool esp_ptr_internal(const void *p);
"""
SHIM_RANDOM = """#pragma once
#include <stdint.h>
uint32_t esp_random(void);
"""


# ---- the lift ------------------------------------------------------------------
def _re(text, pat, what):
    m = re.search(pat, text, re.S | re.M)
    if not m:
        raise SystemExit("lift: %s not found — the code moved; this test has no fallback" % what)
    return m.group(0)


def lift(theme_c, theme_h):
    """The door, verbatim, in dependency order — plus the blocks NOT in this tree (a
    pre-fix checkout has no byte compare). Such a tree still builds and runs: it then
    fails the cases that are the bug."""
    bf = hau.brace_fn
    missing = []
    out = []
    for name in ("ORB_THEME_EXT", "ORB_THEME_HANDLE_MAX", "ORB_THEME_UPLOAD_MAX"):
        out.append(_re(theme_h, r"^#define %s\b[^\n]*$" % name, name))
    out.append(_re(theme_c, r"^enum \{\s*W_MAGIC = 0.*?\n\};", "the W_ header enum"))
    for name in ("THEME_SECTOR", "THEME_NAME_MAX", "THEME_ID_HEX"):
        out.append(_re(theme_c, r"^#define %s\b[^\n]*$" % name, name))
    out.append(bf(theme_c, "static void theme_id("))
    out.append(_re(theme_c, r"^#define THEME_TOKEN_MAX\b[^\n]*$", "THEME_TOKEN_MAX"))
    out.append(bf(theme_c, "static void theme_name_token("))
    out.append(bf(theme_c, "static void theme_stem("))
    out.append(bf(theme_c, "static const char *one_section_why("))
    out.append(_re(theme_c, r"^static uint8_t \*s_chunk;.*?^static uint32_t  s_chunk_bytes;.*?$",
                   "the chunk buffer"))
    out.append(bf(theme_c, "static esp_err_t ensure_chunk("))
    out.append(bf(theme_c, "static bool theme_file("))
    out.append(_re(theme_c, r"^#define RD_BOUNCE_MIN\b[^\n]*$", "RD_BOUNCE_MIN"))
    out.append(bf(theme_c, "static ssize_t rd_at_bounced("))
    out.append(bf(theme_c, "static ssize_t rd_at("))
    out.append(bf(theme_c, "static const char *card_check3("))
    out.append(bf(theme_c, "static const char *verify_bundle3("))
    out.append(_re(theme_c, r"^struct orb_theme_up \{.*?\n\};", "struct orb_theme_up"))
    out.append("static orb_theme_up_t *s_up;")
    out.append(_re(theme_c, r'^#define THEME_SCRATCH [^\n]*$', "THEME_SCRATCH"))
    out.append("static char s_stage_tok[17];")
    out.append(_re(theme_c, r"^static void stage_forget\(void\)[^\n]*$", "stage_forget"))
    out.append(_re(theme_c, r"^const char \*orb_theme_staged_commit\(void\)[^\n]*$", "staged_commit"))
    out.append(_re(theme_c, r"^bool orb_theme_upload_busy\(void\)[^\n]*$", "upload_busy"))
    m = re.search(r"^enum \{ THEME_CMP_CHUNK = [^}]*\};", theme_c, re.M)
    if m and "static bool theme_upload_bytes_identical(" in theme_c:
        out.append(m.group(0))
        out.append(bf(theme_c, "static bool theme_upload_bytes_identical("))
    else:
        missing.append("byte-compare")
    for sig in ("esp_err_t orb_theme_upload_begin(", "esp_err_t orb_theme_upload_data(",
                "esp_err_t orb_theme_upload_end(", "esp_err_t orb_theme_upload_recommit(",
                "void orb_theme_upload_cancel("):
        out.append(bf(theme_c, sig))
    return NL.join(out) + NL, missing


HAR_PRE = r"""
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>
#include "esp_err.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_memory_utils.h"
#include "esp_random.h"
#include "esp_rom_crc.h"
#include "mbedtls/sha256.h"
#include "orb_bundle.h"     /* the real FORMAT 3 reader's types (orb_bundle.c is linked) */
#include "sd/orb_sd.h"      /* the real card-layer prototypes the door calls */
#include "sd/orb_files.h"   /* the real orb_file_src_t */

#define TAG "tut"
typedef struct orb_theme_up orb_theme_up_t;

/* glibc has strlcpy only from 2.38 and the worker image is older: the door's own
 * calls go to this one (BSD semantics). */
static size_t tut_strlcpy(char *d, const char *s, size_t n)
{
    const size_t l = strlen(s);
    if (n) { const size_t c = l < n - 1 ? l : n - 1; memcpy(d, s, c); d[c] = 0; }
    return l;
}
#define strlcpy tut_strlcpy

void *display_tile_lend(size_t *out_bytes);
void display_tile_return(void *tile);
static const orb_file_src_t *theme_src(void);

/* §31's panel verdict: parses the clock dialect, not this door's decision. The
 * fixtures carry an app section; the projection answers "draws". */
static const char *clock3_verdict(const orb_bundle_t *b) { (void)b; return NULL; }

/* f_rename FAILS on an existing destination; POSIX rename replaces. Keeping the
 * filesystem's shape is what makes a forgotten unlink(final) visible. */
static int shim_fatfs_rename(const char *from, const char *to)
{
    struct stat st;
    if (stat(to, &st) == 0) { errno = EEXIST; return -1; }
    return rename(from, to);
}
#define rename shim_fatfs_rename
"""

HAR_POST = r"""
static char g_card[64];
static orb_file_src_t g_src;
static int g_between;   /* F27: the most card locks held between two slices of a body */
static int g_locks, g_allocs, g_frees, g_spi_calls, g_fail_spi = -1, g_tile_on = 1, g_tile_lends;
static orb_theme_up_t *g_up;          /* the CALLER's pointer, as h_theme_upload holds it */

#define LIVE_MAX 64
static struct { void *p; int internal; } g_live[LIVE_MAX];

static const orb_file_src_t *theme_src(void) { return &g_src; }
esp_err_t orb_sd_ensure_mounted(void) { return ESP_OK; }
void orb_sd_ensure_store_dirs(void) { mkdir(g_src.dir, 0755); }
const char *orb_sd_why(void) { return "no card"; }
void orb_sd_lock(void) { g_locks++; }
void orb_sd_unlock(void) { g_locks--; }
/* The laptop line's USB-disk writer count (orb_sd_write_begin/_end); the upload end the
 * harness lifts closes it on every path. The integration-9 merge brought the two together. */
bool orb_sd_write_begin(void);
void orb_sd_write_end(void);
bool orb_sd_write_begin(void) { return true; }
void orb_sd_write_end(void) { }
void orb_sd_note_write(void) { }
bool orb_sd_theme_path(char *out, size_t outsz, const char *name)
{
    if (!name || !*name || strlen(name) > 63) return false;
    for (const char *p = name; *p; p++)
        if (!((*p >= 'a' && *p <= 'z') || (*p >= '0' && *p <= '9') || *p == '-' || *p == '_'))
            return false;
    const int n = snprintf(out, outsz, "%s/%s", g_src.dir, name);
    return n > 0 && (size_t)n < outsz;
}
uint32_t esp_random(void) { static uint32_t x = 0x9E3779B9u; x = x * 1664525u + 1013904223u; return x; }

void *heap_caps_malloc(size_t n, uint32_t caps)
{
    if (caps & MALLOC_CAP_SPIRAM) {
        g_spi_calls++;
        if (g_fail_spi > 0 && g_spi_calls == g_fail_spi) return NULL;
    }
    void *p = malloc(n);
    if (!p) return NULL;
    g_allocs++;
    for (int i = 0; i < LIVE_MAX; i++)
        if (!g_live[i].p) { g_live[i].p = p; g_live[i].internal = (caps & MALLOC_CAP_INTERNAL) != 0; break; }
    return p;
}
void heap_caps_free(void *p)
{
    if (!p) return;
    for (int i = 0; i < LIVE_MAX; i++) if (g_live[i].p == p) g_live[i].p = NULL;
    g_frees++;
    free(p);
}
bool esp_ptr_internal(const void *p)
{
    for (int i = 0; i < LIVE_MAX; i++) if (g_live[i].p == p) return g_live[i].internal;
    return true;   /* statics and the stack are internal RAM */
}
/* One tile of the display ring: 18,640 B, as display_tile_lend hands out. */
static uint8_t g_tile[18640];
static int g_tile_out;
void *display_tile_lend(size_t *out_bytes)
{
    if (!g_tile_on || g_tile_out) return NULL;
    g_tile_out = 1; g_tile_lends++;
    *out_bytes = sizeof g_tile;
    return g_tile;
}
void display_tile_return(void *tile) { if (tile == g_tile) g_tile_out = 0; }

int main(void)
{
    const char *card = getenv("TUT_CARD_DIR");
    if (!card || !*card || strlen(card) > 40) { fprintf(stderr, "TUT_CARD_DIR unusable\n"); return 2; }
    snprintf(g_card, sizeof g_card, "%s", card);
    mkdir(g_card, 0755);
    snprintf(g_src.dir, sizeof g_src.dir, "%.40s/themes", g_card);
    mkdir(g_src.dir, 0755);
    snprintf(g_src.id, sizeof g_src.id, "%s", "themes");
    snprintf(g_src.ext, sizeof g_src.ext, "%s", ORB_THEME_EXT);
    g_src.max_entries = 8;

    char line[1024];
    while (fgets(line, sizeof line, stdin)) {
        line[strcspn(line, "\n")] = 0;
        char *verb = strtok(line, " ");
        char *rest = strtok(NULL, "");
        if (!verb) continue;
        if (!strcmp(verb, "QUIT")) break;
        if (!strcmp(verb, "BEGIN")) {
            orb_theme_up_t *const held = g_up;
            const esp_err_t ee = orb_theme_upload_begin(&g_up);
            if (ee != ESP_OK) g_up = held;
            if (ee == ESP_OK && g_locks > g_between) g_between = g_locks;
            printf("BEGIN %d\n", ee);
        } else if (!strcmp(verb, "DATAF")) {
            /* "<path>": the body, fed in the 4 KB receive chunks h_theme_upload uses */
            FILE *f = fopen(rest ? rest : "", "rb");
            esp_err_t de = f ? ESP_OK : ESP_FAIL;
            static char rx[4096];
            size_t n;
            while (f && de == ESP_OK && (n = fread(rx, 1, sizeof rx, f)) > 0)
            {
                de = orb_theme_upload_data(g_up, rx, n);
                if (g_locks > g_between) g_between = g_locks;
            }
            if (f) fclose(f);
            printf("DATAF %d\n", de);
        } else if (!strcmp(verb, "END")) {
            const char *why = NULL;
            char id[ORB_THEME_HANDLE_MAX + 1] = "";
            const esp_err_t ee = orb_theme_upload_end(&g_up, rest && rest[0] == '1', &why, id);
            g_up = NULL;
            printf("END %d %s %s\n", ee, id[0] ? id : "-", why ? why : "-");
        } else if (!strcmp(verb, "COMMIT")) {
            /* "<token>" or "-" for the token the last refusal issued */
            const char *why = NULL;
            char id[ORB_THEME_HANDLE_MAX + 1] = "";
            uint32_t sz = 0;
            char tok[20];
            snprintf(tok, sizeof tok, "%s", (rest && strcmp(rest, "-")) ? rest : orb_theme_staged_commit());
            const esp_err_t ce = orb_theme_upload_recommit(tok, &why, id, &sz);
            printf("COMMIT %d %s %lu %s\n", ce, id[0] ? id : "-", (unsigned long)sz, why ? why : "-");
        } else if (!strcmp(verb, "TOKEN")) {
            printf("TOKEN %s\n", orb_theme_staged_commit()[0] ? orb_theme_staged_commit() : "-");
        } else if (!strcmp(verb, "CANCEL")) {
            orb_theme_upload_cancel(&g_up);
            printf("CANCEL 0\n");
        } else if (!strcmp(verb, "TILE")) {
            g_tile_on = rest ? atoi(rest) : 1;
            printf("TILE %d\n", g_tile_on);
        } else if (!strcmp(verb, "SPIFAIL")) {
            /* "N": the Nth PSRAM ask from here on is refused; 0 clears */
            g_fail_spi = rest ? atoi(rest) : 0;
            g_spi_calls = 0;
            printf("SPIFAIL %d\n", g_fail_spi);
        } else if (!strcmp(verb, "HASH")) {
            static unsigned char buf[256];
            size_t n = 0;
            for (const char *s = rest ? rest : ""; s[0] && s[1] && n < sizeof buf; s += 2) {
                unsigned v; sscanf(s, "%2x", &v); buf[n++] = (unsigned char)v;
            }
            unsigned char d[32];
            mbedtls_sha256(buf, n, d, 0);
            printf("HASH ");
            for (int i = 0; i < 32; i++) printf("%02x", d[i]);
            printf("\n");
        } else if (!strcmp(verb, "STATUS")) {
            printf("STATUS locks=%d inflight=%d busy=%d heapbal=%d tileout=%d lends=%d spi=%d between=%d\n",
                   g_locks, g_up ? 1 : 0, orb_theme_upload_busy() ? 1 : 0,
                   g_allocs - g_frees - (s_chunk ? 1 : 0), g_tile_out, g_tile_lends, g_spi_calls, g_between);
        } else {
            printf("ERR unknown %s\n", verb);
        }
        fflush(stdout);
    }
    return 0;
}
"""


def sha_impl():
    """The app harness's FIPS 180-4 sha256, sliced out of its HAR_POST (one copy)."""
    t = hau.HAR_POST
    a = t.find("static const uint32_t K[64]")
    b = t.find("static void upt_sha_round(")
    if a < 0 or b < a or "int mbedtls_sha256(" not in t:
        raise SystemExit("lift: host_app_upload_test.py's sha256 moved")
    return (t[a:b] + hau.brace_fn(t, "static void upt_sha_round(") + NL
            + hau.brace_fn(t, "int mbedtls_sha256(") + NL)


# ---- fixtures: real FORMAT 3 containers from the shipping writer ------------------
NAME, SLUG, SERIAL = "Mirage", "tint", 7
ART = bytes((i * 31 + 7) & 0xFF for i in range(10000))      # three compare chunks
DESIGN = b'{"app":"tint","layers":[' + b'{"k":"plate","c":"#203040"},' * 9 + b'{}]}'


def fixtures(work):
    """{tag: bytes}. A, then its two same-identity twins: D adds a D43 P7 design after
    the banks (the realistic re-bake: same dial, the editable design now carried), S is
    D with a later baked_s (same size as D, every tuple word equal). Different files,
    one name, one geometry CRC, one art CRC, one serial — the tuple calls all three
    the same theme."""
    out = {}
    for tag, kw in (("A", {}), ("D", {"design": DESIGN}),
                    ("S", {"design": DESIGN, "baked_s": 1_800_000_001})):
        p = os.path.join(work, tag + ".orbtheme")
        args = dict(serial=SERIAL, baked_ms=5, baked_s=1_800_000_000)
        args.update(kw)
        ob.write_bundle(p, NAME, [{"slug": SLUG, "art": ART}], **args)
        out[tag] = p
    j = os.path.join(work, "junk.orbtheme")
    open(j, "wb").write(bytes((i * 7 + 3) & 0xFF for i in range(5000)))
    out["junk"] = j
    raw = {k: open(v, "rb").read() for k, v in out.items()}
    hs = {k: ob.parse_header3(raw[k][:128]) for k in ("A", "D", "S")}
    for k in ("geom_crc", "art_crc", "serial", "name"):
        if not (hs["A"][k] == hs["D"][k] == hs["S"][k]):
            raise SystemExit("fixture: %s differs across the twins — they would not be the bug's "
                             "shape" % k)
    if len(raw["D"]) != len(raw["S"]) or raw["D"] == raw["S"] or len(raw["A"]) == len(raw["D"]):
        raise SystemExit("fixture: the twins' sizes are not the shapes the cases need")
    return out, raw


# ---- mutants: named defects planted into the LIFTED shipping text ---------------
MUTANTS = {
    "always-identical": ("static bool theme_upload_bytes_identical(const char *path_new, "
                         "const char *path_old)\n{",
                         "static bool theme_upload_bytes_identical(const char *path_new, "
                         "const char *path_old)\n{\n    (void)path_new; (void)path_old; return true;"),
    "size-blind-first-chunk": [
        ("if (sn.st_size != so.st_size)", "if (sn.st_size == -1)"),
        ("while (same && npos < (size_t)sn.st_size) {",
         "const size_t lim_ = (size_t)sn.st_size < THEME_CMP_CHUNK\n"
         "    ? (size_t)sn.st_size : (size_t)THEME_CMP_CHUNK;\n"
         "    while (same && npos < lim_) {")],
    "old-tuple-rule": ("if (theme_upload_bytes_identical(up->tmp, final)) {", "if (1) {"),
    "unreadable-as-absent": ("if (efd >= 0 || oe != ENOENT) {", "if (efd >= 0) { (void)oe;"),
    "overwrite-skips-unlink": ("if (replace) unlink(final);", "if (replace && 0) unlink(final);"),
    "kept-forgets-unlock": ("unlink(up->tmp); orb_sd_unlock(); orb_sd_write_end(); free(up);\n"
                            "                    if (committed_id)",
                            "unlink(up->tmp); orb_sd_write_end(); free(up);\n"
                            "                    if (committed_id)"),
    # F27: the data door keeps the card past its slice (the pre-fix whole-body hold)
    "data-holds-the-card": ("u->got += (uint32_t)w;\n    }\n    orb_sd_unlock();\n    return ESP_OK;",
                            "u->got += (uint32_t)w;\n    }\n    return ESP_OK;"),
}


def mutated(lifted, pairs):
    if pairs and isinstance(pairs[0], str):
        pairs = [pairs]
    for old, new in pairs:
        if lifted.count(old) != 1:
            raise SystemExit("mutant anchor occurs %d times, not once: %r" % (lifted.count(old), old[:60]))
        lifted = lifted.replace(old, new)
    return lifted


# ---- the driver ------------------------------------------------------------------
class Harness:
    def __init__(self, root, work, lifted):
        self.root, self.work, self.proc, self.logf = root, work, None, None
        self.card = os.path.join(tempfile.mkdtemp(dir=work), "card")
        self.themes = os.path.join(self.card, "themes")
        os.makedirs(self.themes, exist_ok=True)
        self.bin = self._build(lifted)

    def _build(self, lifted):
        w = tempfile.mkdtemp(dir=self.work)
        shim = os.path.join(w, "shim")
        os.makedirs(os.path.join(shim, "mbedtls"))
        for rel, txt in (("esp_err.h", SHIM_ESP_ERR), ("esp_heap_caps.h", SHIM_HEAP_CAPS),
                         ("esp_log.h", hau.SHIM_ESP_LOG), ("esp_rom_crc.h", hau.SHIM_CRC),
                         ("esp_memory_utils.h", SHIM_MEMUTIL), ("esp_random.h", SHIM_RANDOM),
                         (os.path.join("mbedtls", "sha256.h"), hau.SHIM_SHA)):
            open(os.path.join(shim, rel), "w").write(txt)
        cpath = os.path.join(w, "theme_upload_harness.c")
        open(cpath, "w", encoding="utf-8").write(HAR_PRE + lifted + sha_impl() + HAR_POST)
        r = subprocess.run(
            ["gcc", "-std=gnu11", "-D_GNU_SOURCE", "-O1", "-g",
             "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
             "-Wall", "-Wextra", "-Wno-unused-function", "-Werror",
             # one_section_why sizes its %lu for the target's 32-bit long; a 64-bit host
             # long is 20 digits, which only the host's truncation analysis can see
             "-Wno-format-truncation",
             "-I", shim, "-I", os.path.join(self.root, "main"),
             "-I", os.path.join(self.root, "main", "art"),
             "-o", os.path.join(w, "harness"), cpath,
             os.path.join(self.root, "main", "art", "orb_bundle.c")],
            capture_output=True, text=True)
        if r.returncode:
            raise SystemExit("harness build failed:" + NL + r.stderr[-4000:])
        return os.path.join(w, "harness")

    def start(self):
        self.logf = open(os.path.join(self.card, "..", "harness.log"), "w")
        self.proc = subprocess.Popen([self.bin], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=self.logf, text=True, bufsize=1,
                                     env=dict(os.environ, TUT_CARD_DIR=self.card))

    def cmd(self, line):
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()
        out = self.proc.stdout.readline()
        if out == "":
            self.proc.kill()
            tail = ""
            try:
                with open(os.path.join(self.card, "..", "harness.log")) as f:
                    tail = "".join(f.readlines()[-15:])
            except OSError:
                pass
            raise SystemExit("the harness died on %s :: %s" % (line.split()[0], tail.strip()))
        return out.strip()

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.stdin.write("QUIT\n")
            self.proc.stdin.flush()
            self.proc.wait(timeout=10)
        self.proc = None
        if self.logf:
            self.logf.close()
            self.logf = None

    def status(self):
        return {k: int(v) for k, v in (t.split("=") for t in self.cmd("STATUS").split()[1:])}

    def upload(self, path, overwrite=False):
        """The cycle h_theme_upload runs: begin, the body, end. (rc, id, why)."""
        r = self.cmd("BEGIN")
        if r != "BEGIN 0":
            return int(r.split()[1]), None, "begin refused"
        d = self.cmd("DATAF " + path)
        if d != "DATAF 0":
            self.cmd("CANCEL")
            return int(d.split()[1]), None, "data refused"
        p = self.cmd("END %d" % (1 if overwrite else 0)).split(None, 3)
        return (int(p[1]), None if p[2] == "-" else p[2],
                None if len(p) < 4 or p[3] == "-" else p[3])


# ---- the battery -----------------------------------------------------------------
class Runner:
    def __init__(self, paths, raw):
        self.p, self.raw = paths, raw
        self.failed = []
        self.h = None
        self.id = None

    def check(self, name, cond, detail=""):
        if not cond:
            self.failed.append(name)
        print("%-4s %s%s" % ("PASS" if cond else "FAIL", name,
                             ("" if cond or not detail else "  :: " + detail)))
        return cond

    def invariants(self, after):
        st = self.h.status()
        self.check("invariants@" + after,
                   st["locks"] == 0 and st["heapbal"] == 0 and st["inflight"] == 0
                   and st["busy"] == 0 and st["tileout"] == 0, str(st))

    def card_file(self):
        return os.path.join(self.h.themes, (self.id or "?") + ".orbtheme")

    def card_is(self, tag):
        p = self.card_file()
        try:
            return open(p, "rb").read() == self.raw[tag]
        except OSError:
            return False

    def scratch_gone(self):
        return not os.path.exists(os.path.join(self.h.themes, "upload.part"))

    def battery(self, h):
        self.h, P = h, self.p
        h.start()
        rc = lambda e: "rc=0x%x" % (e & 0xFFFFFFFF)

        # 0: the stem is sha256("slug/name"): a wrong shim would file under a wrong name
        ok = all(h.cmd("HASH " + s.hex()).split()[1] == hashlib.sha256(s).hexdigest()
                 for s in (b"", b"abc", b"tint/Mirage", bytes(55), bytes(64), bytes(65)))
        self.check("case0 harness-sha256-vectors", ok)
        want_id = "%s-mirage-%s" % (SLUG, hashlib.sha256(("%s/%s" % (SLUG, NAME)).encode()).hexdigest()[:12])

        # 1: the first file lands under its stem
        ee, self.id, why = h.upload(P["A"])
        self.check("case1 fresh-upload-stores",
                   ee == E_OK and self.id == want_id and self.card_is("A") and self.scratch_gone(),
                   "%s id=%s why=%s" % (rc(ee), self.id, why))
        self.invariants("case1")
        # 1b: bench integration-9b F27 -- the card is free between slices. The door took the
        # card lock in BEGIN and gave it back only in END/CANCEL, so a 3.5 MB body held the card
        # for its whole 27.8 s crossing; each DATA is one hold now.
        self.check("case1b card-free-between-slices", h.status()["between"] == 0,
                   "most locks held after BEGIN or a DATA: %d (want 0)" % h.status()["between"])

        # 2: byte-identical is KEPT — over the tile path, the plain path, with overwrite
        lends0 = h.status()["lends"]
        ee, i2, why = h.upload(P["A"])
        self.check("case2 identical-resend-kept",
                   ee == E_KEPT and i2 == self.id and self.card_is("A") and self.scratch_gone(),
                   "want KEPT(0x101F5), got %s id=%s why=%s" % (rc(ee), i2, why))
        self.check("case2a compare-read-through-the-tile", h.status()["lends"] > lends0)
        self.invariants("case2")
        h.cmd("TILE 0")
        ee, i2, why = h.upload(P["A"])
        self.check("case2b identical-kept-on-plain-reads", ee == E_KEPT and self.card_is("A"),
                   "%s why=%s" % (rc(ee), why))
        h.cmd("TILE 1")
        self.invariants("case2b")
        ee, i2, why = h.upload(P["A"], overwrite=True)
        self.check("case2d identical-with-overwrite-still-kept", ee == E_KEPT and self.card_is("A"),
                   "%s why=%s" % (rc(ee), why))
        self.invariants("case2d")
        # The compare's PSRAM ask refused (the region read is the 1st, the compare the
        # 2nd): with no buffer the compare cannot say "identical", so it is a collision.
        h.cmd("SPIFAIL 2")
        ee, _, why = h.upload(P["A"])
        asks = h.status()["spi"]
        h.cmd("SPIFAIL 0")
        self.check("case2c compare-without-buffer-never-kept",
                   ee == E_DUP and self.card_is("A") and asks >= 2,
                   "want E_DUP with the 2nd PSRAM ask refused, got %s why=%s asks=%d"
                   % (rc(ee), why, asks))
        self.invariants("case2c")

        # 3: THE CASE — the design twin is not "unchanged"
        ee, _, why = h.upload(P["D"])
        self.check("case3 design-twin-not-called-unchanged",
                   ee == E_DUP and self.card_is("A"),
                   "%s why=%s — the pre-fix door answers ESP_OK here (h_theme_upload: "
                   "\"stored\") and keeps the old file" % (rc(ee), why))
        self.invariants("case3")

        # 4: overwrite=1 puts the exact new bytes on the card
        ee, _, why = h.upload(P["D"], overwrite=True)
        self.check("case4 overwrite-replaces-with-exact-bytes",
                   ee == E_OK and self.card_is("D") and self.scratch_gone(),
                   "%s why=%s card-is-A=%s" % (rc(ee), why, self.card_is("A")))
        self.invariants("case4")

        # 5: same size, same header, one byte apart in the LAST chunk
        ee, _, _ = h.upload(P["D"])
        self.check("case5a replaced-file-is-now-the-identical-one", ee == E_KEPT, rc(ee))
        at = len(self.raw["D"]) - 9
        with open(self.card_file(), "r+b") as f:
            f.seek(at)
            f.write(bytes([self.raw["D"][at] ^ 0xFF]))
        ee, _, why = h.upload(P["D"])
        self.check("case5 same-size-late-byte-refused", ee == E_DUP and not self.card_is("D"),
                   "want E_DUP, got %s why=%s" % (rc(ee), why))
        ee, _, why = h.upload(P["D"], overwrite=True)
        self.check("case5b overwrite-rewrites-that-byte", ee == E_OK and self.card_is("D"),
                   "%s why=%s" % (rc(ee), why))
        self.invariants("case5")

        # 5c: a later baked_s — same size, every tuple word equal
        ee, _, why = h.upload(P["S"])
        self.check("case5c same-size-baked-stamp-refused", ee == E_DUP and self.card_is("D"),
                   "%s why=%s" % (rc(ee), why))
        ee, _, why = h.upload(P["S"], overwrite=True)
        self.check("case5d baked-stamp-overwrite-replaces", ee == E_OK and self.card_is("S"),
                   "%s why=%s" % (rc(ee), why))
        self.invariants("case5c")

        # 6: the card file is there and will not open — identical bytes or not, the door
        # cannot say so: never KEPT, never filed over it unasked, never "stored"
        os.chmod(self.card_file(), 0)
        can_read = os.access(self.card_file(), os.R_OK)
        self.check("case6-precondition card-file-unreadable", not can_read,
                   "the file still reads (running as root?) — run as an unprivileged user")
        ee, _, why = h.upload(P["S"])
        self.check("case6 unreadable-old-file-refused", ee == E_DUP,
                   "want E_DUP, got %s why=%s" % (rc(ee), why))
        self.invariants("case6")
        ee, _, why = h.upload(P["S"], overwrite=True)
        self.check("case6b unreadable-old-file-replaced-on-overwrite",
                   ee == E_OK and self.card_is("S"),
                   "%s why=%s — the pre-fix door took the unopenable file for no file and its "
                   "rename then failed" % (rc(ee), why))
        if os.path.exists(self.card_file()):
            os.chmod(self.card_file(), 0o644)
        self.invariants("case6b")

        # 7: E_DUP keeps the refused bytes staged; the commit files exactly those
        ee, _, _ = h.upload(P["A"])
        tok = h.cmd("TOKEN").split()[1]
        self.check("case7 refusal-issues-a-token", ee == E_DUP and tok != "-" and self.card_is("S"),
                   "%s tok=%s" % (rc(ee), tok))
        c = h.cmd("COMMIT -").split(None, 4)
        self.check("case7b commit-files-the-refused-bytes",
                   int(c[1]) == E_OK and c[2] == self.id and int(c[3]) == len(self.raw["A"])
                   and self.card_is("A") and self.scratch_gone(), " ".join(c))
        ee, _, _ = h.upload(P["A"])
        self.check("case7c committed-bytes-resend-kept", ee == E_KEPT, rc(ee))
        c = h.cmd("COMMIT " + tok).split()
        self.check("case7d token-is-one-shot", int(c[1]) == E_NOT_FOUND, " ".join(c))
        self.invariants("case7")

        # 8: cancel and junk leave the card as it was
        h.cmd("BEGIN")
        h.cmd("DATAF " + P["D"])
        h.cmd("CANCEL")
        self.check("case8 cancel-drops-scratch", self.scratch_gone() and self.card_is("A"))
        ee, _, why = h.upload(P["junk"])
        self.check("case8b junk-refused-and-deleted",
                   ee == E_INVAL_CRC and why and self.scratch_gone() and self.card_is("A"),
                   "%s why=%s" % (rc(ee), why))
        self.invariants("case8")
        h.stop()
        return self.failed


def main(argv):
    root, do_mut, keep = os.path.dirname(HERE), False, False
    rest = list(argv)
    while rest:
        a = rest.pop(0)
        if a == "--root":
            root = os.path.abspath(rest.pop(0))
        elif a == "--mutations":
            do_mut = True
        elif a == "--keep":
            keep = True
        else:
            raise SystemExit("unknown argument: " + a)
    tc, th = (os.path.join(root, "main", "art", f) for f in ("orb_theme.c", "orb_theme.h"))
    if not (os.path.exists(tc) and os.path.exists(th)):
        raise SystemExit("no main/art/orb_theme.[ch] under --root " + root)
    work = tempfile.mkdtemp(prefix="tut-")     # short: the card paths stay well inside the bound
    paths, raw = fixtures(work)
    lifted, missing = lift(open(tc, encoding="utf-8").read(), open(th, encoding="utf-8").read())
    if missing:
        print("lift-missing: " + ", ".join(missing) + "  (a pre-fix tree: no byte compare there)")

    def run(tag, text):
        print("== %s ==" % tag)
        h = Harness(root, work, text)
        try:
            return Runner(paths, raw).battery(h)
        except SystemExit as e:
            print("FAIL %s run aborted :: %s" % (tag, e))
            return ["aborted"]
        finally:
            if h.proc:
                try:
                    h.stop()
                except Exception:
                    pass

    failed = run("battery", lifted)
    if do_mut:
        if "byte-compare" in missing:
            print("mutants skipped: the lifted source has no byte compare to break")
            failed.append("mutants-unavailable")
        else:
            for name, pairs in MUTANTS.items():
                bad = run("mutant " + name, mutated(lifted, pairs))
                print("%-30s %s" % ("mutant " + name,
                                    "CAUGHT (%d checks red)" % len(bad) if bad else "SURVIVED"))
                if not bad:
                    failed.append("mutant:" + name)
    if not keep:
        subprocess.run(["rm", "-rf", work])
    print("host_theme_upload_test: %s" % ("green" if not failed else "FAILURES: " + ", ".join(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
