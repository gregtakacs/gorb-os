#!/usr/bin/env python3
"""tools/host_app_upload_test.py — the behavioural test for the app upload door (bench F3).

What F3 was: orb_app_upload_end called a re-upload "unchanged — kept as is" when the
header's IDENTITY TUPLE matched, before ever comparing bytes. The tuple cannot see the
K1 signature trailer (it sits after every CRC'd region) or any byte the region CRCs
leave uncovered, so an unsigned container and its signed twin of one stamp compared
equal: the signed bytes were dropped and the reply said "stored". "Unchanged" now
means BYTE-IDENTICAL — and only after the tuple, which stays as the cheap first test
(the install lints pin its words: host_orbapp_install_test.py, host_orbapp_wasm_test.py).

This is a behavioural test, not a lint: it LIFTS the shipping upload functions verbatim
out of main/app/orb_app_install.c — orb_app_upload_begin/_data/_end/_cancel, the header
validator, rd_at, and the byte comparison itself — compiles them with the SHIPPING
reader (main/app/orb_app_manifest.c, linked whole) against libc-backed shims for the
card layer, under -fsanitize=address,undefined, and drives them through the protocol
h_app_upload uses. A refusal of a bad header, a KEPT, an E_DUP, a replace, a cancel —
every verdict here comes out of the code the device runs, over bytes that really go to
a temp dir filed exactly where orb_files_path puts them.

Cases (each prints PASS/FAIL with its name; case 0 first pins the harness's own
sha256 against Python's, because the reader derives app_id from it, and case 10
re-reads the card after every refusal above to prove nothing moved):
  1 fresh-upload-stores       first file lands at apps/<slug>.orbapp, ESP_OK
  2 identical-resend-kept     byte-identical re-send -> ORB_APP_UPLOAD_KEPT, old file
                              untouched, scratch dropped; again with the PSRAM alloc
                              failing (the malloc fallback must answer the same)
 2c unreadable-old-file      the card file the door would compare cannot be opened:
                              the compare answers "different" and it refuses to claim bytes
                              it never read are stored. (The helper's allocator-exhaustion
                              branch is unreachable from a host — the fallback is plain libc
                              malloc, unwrapped here; the fail-safe direction is identical.)
  3 signed-twin-refused       THE F3 CASE: card holds the signed twin (4216 B), the
                              unsigned container (4096 B, identical header) arrives,
                              no overwrite -> E_DUP and the signed bytes stay. The
                              pre-fix code says ESP_OK here.
  4 overwrite-replaces        the same resend with overwrite=1 -> ESP_OK and the card
                              now holds EXACTLY the signed bytes
  5 same-size-flip-refused    a card byte flipped inside the trailer (same size, same
                              header) -> E_DUP without overwrite: the size pre-check
                              cannot catch this, the chunk compare must; overwrite=1
                              then repairs the card byte
  6 cancel-drops-scratch      a cancelled upload leaves no upload.part
  7 bad-header-refused        junk bytes -> ESP_ERR_INVALID_ARG, scratch deleted, the
                              card gains nothing
  8 over-limit-refused        past ORB_APP_UPLOAD_MAX the data door refuses BEFORE the
                              write (the harness caps the max small for this)
  9 one-upload-at-a-time      a second BEGIN is ESP_ERR_INVALID_STATE; cancel frees it
 11 card-free-between-slices  bench integration-9b F27: after BEGIN and after every DATA
                              the card lock is free (each slice is one hold), and the
                              upload still files (after case 10's final look)

After EVERY case the STATUS check asserts: the card lock is net-zero (every take was
given back on that path), the heap counters are balanced (no leak on any branch, the
KEPT one included), and no upload is left in flight.

--mutations rebuilds the same harness with named defects planted into the LIFTED code
— the text that ships — and each mutant must turn at least one case red, or this file
exits non-zero. The mutants: always-identical (the compare says yes at the top of its
body); size-blind-first-chunk (no size pre-check, only the first 512-byte chunk);
old-tuple-rule (a tuple match is the verdict again — F3 reborn); overwrite-skips-unlink
(the replace forgets unlink(final), and the FatFs-shaped rename shim refuses an
existing destination exactly as f_rename does); kept-forgets-unlock (the KEPT path
frees up without releasing the card lock).

--root DIR runs the battery against another checkout's sources: the PRE-FIX tree
(c2b6649e) must fail — case 3 above all, which is exactly the bug — proving these
assertions bite, not merely accommodate.

Run:  python3 tools/host_app_upload_test.py                (rc 0 = all green)
      python3 tools/host_app_upload_test.py --mutations    (each mutant caught)
      python3 tools/host_app_upload_test.py --root <tree>  (that tree's code)
"""
import hashlib
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
NL = "\n"

# esp_err_t values the door answers with (esp_err.h numbers; E_DUP/E_KEPT are lifted
# with the code and carried by the esp_err shim below).
E_OK, E_INVAL_ARG, E_INVAL_SIZE, E_INVAL_STATE = 0, 0x102, 0x104, 0x103
E_DUP, E_KEPT = 0x0101F3, 0x0101F4

# The harness overrides the upload cap so case 8 can exceed it without pushing 300 KB
# of hex through a pipe. Nothing else about the door is resized.
UPLOAD_CAP = 4224

# ---- the shims: the card layer and the esp_ surface the lifted code touches ----
SHIM_ESP_ERR = """#pragma once
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_INVALID_SIZE 0x104
/* The shipping door names these three on its own failure paths, so the shim carries
 * them at the numbers esp_err.h gives (0x101, 0x105, -1). */
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_NOT_FOUND 0x105
#define ESP_FAIL -1
/* The two upload-door codes, at the values orb_app_install.h gives them. The harness
 * defines them itself because the lifted .c text reaches them without the header
 * (install.h pulls in too much of the service layer for a host link). A pre-fix tree
 * defines neither in its source and never references them in its code, so the same
 * shim compiles both trees and the DIFFERENCE in verdicts is the finding. */
#define ORB_APP_UPLOAD_E_DUP ((esp_err_t)0x0101F3)
#define ORB_APP_UPLOAD_KEPT  ((esp_err_t)0x0101F4)
"""
SHIM_HEAP_CAPS = """#pragma once
#include <stddef.h>
#include <stdint.h>
#define MALLOC_CAP_SPIRAM 0u
#define MALLOC_CAP_INTERNAL 0u
#define MALLOC_CAP_8BIT 0u
void *heap_caps_malloc(size_t n, uint32_t caps);
void heap_caps_free(void *p);
"""
SHIM_ESP_LOG = """#pragma once
#include <stdio.h>
/* The lifted door's own sentences, on stderr: the test keeps the log and greps it.
 * The TAG argument is dropped, exactly as it is on the device's console line. */
#define ESP_LOGI(t, ...) fprintf(stderr, "I " __VA_ARGS__)
#define ESP_LOGW(t, ...) fprintf(stderr, "W " __VA_ARGS__)
#define ESP_LOGE(t, ...) fprintf(stderr, "E " __VA_ARGS__)
#define ESP_LOGD(t, ...) ((void)0)
"""
SHIM_CRC = """#pragma once
#include <stdint.h>
#include <stddef.h>
static inline uint32_t esp_rom_crc32_le(uint32_t crc, const uint8_t *buf, size_t len)
{
    crc = ~crc;
    for (size_t i = 0; i < len; i++) {
        crc ^= buf[i];
        for (int k = 0; k < 8; k++)
            crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
    }
    return ~crc;
}
"""
SHIM_SHA = """#pragma once
#include <stddef.h>
int mbedtls_sha256(const unsigned char *in, size_t ilen, unsigned char out[32], int is224);
"""

# ---- the lift: the shipping text, cut out verbatim -----------------------------
def brace_fn(text, sig):
    """The function whose definition starts at signature `sig`, braces matched."""
    i = text.index(sig)
    j = text.index("{", i)
    depth, k = 0, j
    while True:
        if text[k] == "{":
            depth += 1
        elif text[k] == "}":
            depth -= 1
            if depth == 0:
                return text[i:k + 1]
        k += 1


def lift(install_c):
    """The upload door, verbatim, in dependency order — plus the names of blocks that
    are NOT in this tree (a pre-fix checkout has no byte compare at all). A tree that
    lacks the comparison still builds and still runs the battery: the battery then
    fails on the F3 case, which is the whole point of --root."""
    missing = []
    m = re.search(r"struct orb_app_up \{.*?\n\};", install_c, re.S)
    out = [m.group(0), "\nstatic orb_app_up_t *s_up;\n"]
    out.append(re.search(r'#define APPS_SCRATCH .*\n', install_c).group(0))
    out.append("\n" + brace_fn(install_c, "static ssize_t rd_at(") + "\n")
    out.append(brace_fn(install_c, "static const char *app_hdr_validate(") + "\n")
    cmp_src = ""
    for pat in (r"enum \{ APP_CMP_CHUNK = \d+ \};",
                r"enum\s*\{\s*APP_CMP_CHUNK[^}]*\}\s*;"):
        m = re.search(pat, install_c)
        if m:
            cmp_src = m.group(0) + "\n" + brace_fn(
                install_c, "static bool app_upload_bytes_identical(") + "\n"
            break
    if cmp_src:
        out.append("\n" + cmp_src)
    else:
        missing.append("byte-compare")
    for sig in ("bool orb_app_upload_busy(",
                "esp_err_t orb_app_upload_begin(",
                "esp_err_t orb_app_upload_data(",
                "esp_err_t orb_app_upload_end(",
                "void orb_app_upload_cancel("):
        out.append("\n" + brace_fn(install_c, sig) + "\n")
    # Studio's staged-header read (Bronze, v1.9.7, 2026-11-28): a tree without it gets a
    # stand-in that reads nothing, and fails case 13 on behaviour
    if "esp_err_t orb_app_upload_head(" in install_c:
        out.append("\n" + brace_fn(install_c, "esp_err_t orb_app_upload_head(") + "\n")
    else:
        missing.append("upload-head")
        out.append("\nesp_err_t orb_app_upload_head(orb_app_up_t *u, void *buf, size_t n)"
                   " { (void)u; (void)buf; (void)n; return ESP_FAIL; }\n")
    return "".join(out), missing


# ---- the C harness around the lift --------------------------------------------
# HAR_PRE: everything the lifted shipping text needs to stand alone as one host TU.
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
#include "app/orb_app_manifest.h"
#include "sd/orb_sd.h"      /* the real orb_sd.h: the lifted door's prototypes */
#include "sd/orb_files.h"   /* the real orb_file_src_t, not a hand-copied one */

#define TAG "upt"
#define ORB_APP_EXT ".orbapp"   /* main/app/orb_app_scan.h's own value */
typedef struct orb_app_up orb_app_up_t;

/* The card layer is the only thing faked here, and it is faked at its own boundary:
 * the source row orb_files_src hands back points at the temp dir UPT_CARD_DIR names,
 * and orb_files_path below enforces the same name rule the shipping one does. The
 * door composes its paths from src->dir exactly as on the device. */
const orb_file_src_t *orb_files_src(const char *app_slug, const char *id);
bool orb_files_path(const orb_file_src_t *src, const char *name, char *out, size_t outsz);
esp_err_t orb_sd_ensure_mounted(void);
void orb_sd_ensure_store_dirs(void);
void orb_sd_lock(void);
void orb_sd_unlock(void);
void orb_sd_note_write(void);
bool orb_app_upload_busy(void);

/* The device renames through FatFs, where f_rename FAILS on an existing destina-
 * tion ("f_rename fails on an existing destination, so an overwrite is an unlink
 * plus a rename" — orb_app_upload_end's own comment). POSIX rename replaces, so a
 * host rename would let the overwrite branch pass even with that unlink removed.
 * The shim keeps the filesystem's shape: refuse while the destination is there. */
static int shim_fatfs_rename(const char *from, const char *to)
{
    struct stat st;
    if (stat(to, &st) == 0) { errno = ENOTEMPTY; return -1; }
    return rename(from, to);
}
#define rename shim_fatfs_rename

/* FatFs writes a file's size into its directory entry only at f_sync/f_close, so a second
 * handle on the open scratch sees 0 B until a sync (Bronze, v1.9.7: Studio's header read).
 * A host file shows the bytes either way; the count is what proves the sync is taken. */
static int g_fsyncs;
static int shim_fsync(int fd) { g_fsyncs++; return fsync(fd); }
#define fsync shim_fsync
esp_err_t orb_app_upload_head(orb_app_up_t *u, void *buf, size_t n);

/* BF8 (bf-v191 firmware §8.4): the registry's one answer the door asks — is this slug's row
 * held for want of a signature — set by the HELD verb; and the seal module's .held keep,
 * lifted verbatim from main/app/orb_app_seal.c (it renames through the FatFs shim above). */
#define ORB_SEAL_HELD_EXT ".held"
static bool g_held;
bool orb_app_card_held(const char *slug) { (void)slug; return g_held; }
int orb_seal_keep_held(const char *final_path, char *held, size_t cap);
"""

# HAR_POST: the card-layer shims (counting the locks so every path's pairing is
# watched), the allocation shim (case 2 forces the PSRAM miss and the fallback),
# and the command driver the Python side talks to over stdin/stdout.
HAR_POST = r"""
static char g_card[56], g_oldfile[128];
static orb_file_src_t g_src;
static int g_locks, g_allocs, g_frees, g_spi_calls, g_fail_alloc = -1, g_fail_fb = 0;
/* The CALLER's pointer, exactly as h_app_upload holds one: orb_app_upload_end is
 * free not to null it, and cancel's guard is `up == s_up`, so handing the door
 * its own static would silently skip the unlock and the unlink. */
static orb_app_up_t *g_up;

const orb_file_src_t *orb_files_src(const char *app_slug, const char *id)
{
    if (strcmp(app_slug, ORB_APP_SCAN_SLUG) || strcmp(id, ORB_APP_SCAN_ID)) return NULL;
    return &g_src;
}
bool orb_files_path(const orb_file_src_t *src, const char *name, char *out, size_t outsz)
{
    char probe[ORB_SD_PATH_MAX];
    if (!src || !name || !*name || strlen(name) > 23) return false;
    for (const char *p = name; *p; p++)
        if (!((*p >= 'a' && *p <= 'z') || (*p >= '0' && *p <= '9') || *p == '-' || *p == '_'))
            return false;
    const int n = snprintf(probe, sizeof probe, "%.63s/%.23s%.15s", src->dir, name, src->ext);
    if (n < 0 || (size_t)n >= outsz) return false;
    memcpy(out, probe, (size_t)n + 1);
    return true;
}
esp_err_t orb_sd_ensure_mounted(void) { return ESP_OK; }
void orb_sd_ensure_store_dirs(void) { mkdir(g_src.dir, 0755); }
void orb_sd_lock(void) { g_locks++; }
void orb_sd_unlock(void) { g_locks--; }
/* The laptop line's USB-disk writer count (orb_sd_write_begin/_end); the upload end the
 * harness lifts closes it on every path. The integration-9 merge brought the two together. */
bool orb_sd_write_begin(void);
void orb_sd_write_end(void);
bool orb_sd_write_begin(void) { return true; }
void orb_sd_write_end(void) { }
void orb_sd_note_write(void) { }

void *heap_caps_malloc(size_t n, uint32_t caps)
{
    g_allocs++;
    if ((caps & MALLOC_CAP_INTERNAL) == 0u) {
        g_spi_calls++;
        if (g_fail_alloc >= 0 && g_spi_calls == g_fail_alloc) return NULL;
    }
    return g_fail_fb ? NULL : malloc(n);      /* the door's own last resort, and no */
}
void heap_caps_free(void *p) { if (p) { g_frees++; free(p); } }

static const uint32_t K[64] = {
        0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,0x3956c25bu,0x59f111f1u,0x923f82a4u,0xab1c5ed5u,
        0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,
        0xe49b69c1u,0xefbe4786u,0x0fc19dc6u,0x240ca1ccu,0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
        0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,0xc6e00bf3u,0xd5a79147u,0x06ca6351u,0x14292967u,
        0x27b70a85u,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,
        0xa2bfe8a1u,0xa81a664bu,0xc24b8b70u,0xc76c51a3u,0xd192e819u,0xd6990624u,0xf40e3585u,0x106aa070u,
        0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,0x391c0cb3u,0x4ed8aa4au,0x5b9cca4fu,0x682e6ff3u,
        0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u };

static void upt_sha_round(uint32_t *h, const uint8_t *blk)
{
#define ROR(x,n) (((x) >> (n)) | ((x) << (32 - (n))))
    uint32_t w[64];
    for (int t = 0; t < 16; t++)
        w[t] = ((uint32_t)blk[t*4] << 24) | ((uint32_t)blk[t*4+1] << 16)
             | ((uint32_t)blk[t*4+2] << 8) | blk[t*4+3];
    for (int t = 16; t < 64; t++) {
        const uint32_t s0 = ROR(w[t-15],7) ^ ROR(w[t-15],18) ^ (w[t-15] >> 3);
        const uint32_t s1 = ROR(w[t-2],17) ^ ROR(w[t-2],19) ^ (w[t-2] >> 10);
        w[t] = w[t-16] + s0 + w[t-7] + s1;
    }
    uint32_t a=h[0],b=h[1],c=h[2],d=h[3],e=h[4],f=h[5],g=h[6],hh=h[7];
    for (int t = 0; t < 64; t++) {
        const uint32_t S1 = ROR(e,6) ^ ROR(e,11) ^ ROR(e,25);
        const uint32_t ch = (e & f) ^ ((~e) & g);
        const uint32_t t1 = hh + S1 + ch + K[t] + w[t];
        const uint32_t S0 = ROR(a,2) ^ ROR(a,13) ^ ROR(a,22);
        const uint32_t mj = (a & b) ^ (a & c) ^ (b & c);
        const uint32_t t2 = S0 + mj;
        hh=g; g=f; f=e; e=d+t1; d=c; c=b; b=a; a=t1+t2;
    }
#undef ROR
    h[0]+=a; h[1]+=b; h[2]+=c; h[3]+=d; h[4]+=e; h[5]+=f; h[6]+=g; h[7]+=hh;
}

int mbedtls_sha256(const unsigned char *in, size_t ilen, unsigned char out[32], int is224)
{
    /* The one fake that would do real damage: orbapp_check_header derives app_id
     * from sha256(slug), so the door's identity rule needs the real function. This
     * is FIPS 180-4 in the plainly correct form — copy, pad, compress. */
    if (is224) return -1;
    uint32_t h[8] = { 0x6a09e667u,0xbb67ae85u,0x3c6ef372u,0xa54ff53au,
                      0x510e527fu,0x9b05688cu,0x1f83d9abu,0x5be0cd19u };
    uint8_t *p = malloc(ilen + 128);
    if (!p) return -1;
    size_t n = 0;
    if (ilen) { memcpy(p, in, ilen); n = ilen; }
    const uint64_t bits = (uint64_t)ilen * 8u;
    p[n++] = 0x80;
    while (n % 64 != 56) p[n++] = 0;
    for (int b = 7; b >= 0; b--) p[n++] = (uint8_t)(bits >> (b * 8));
    for (size_t i = 0; i < n; i += 64) upt_sha_round(h, p + i);
    free(p);
    for (int t = 0; t < 8; t++) {
        out[t*4] = (uint8_t)(h[t] >> 24); out[t*4+1] = (uint8_t)(h[t] >> 16);
        out[t*4+2] = (uint8_t)(h[t] >> 8); out[t*4+3] = (uint8_t)h[t];
    }
    return 0;
}



static void hexdec(const char *s, unsigned char *buf, size_t cap, size_t *n)
{
    *n = 0;
    while (s[0] && s[1] && *n < cap) {
        unsigned v;
        sscanf(s, "%2x", &v);
        buf[(*n)++] = (unsigned char)v;
        s += 2;
    }
}

int main(void)
{
    const char *card = getenv("UPT_CARD_DIR");
    if (!card) { fprintf(stderr, "UPT_CARD_DIR unset\n"); return 2; }
    const size_t cl = strlen(card);
    if (cl == 0 || cl > 40) { fprintf(stderr, "UPT_CARD_DIR unusable (%zu chars)\n", cl); return 2; }
    memcpy(g_card, card, cl);
    g_card[cl] = 0;
    mkdir(g_card, 0755);
    snprintf(g_src.dir, sizeof g_src.dir, "%.40s/apps", g_card);
    mkdir(g_src.dir, 0755);
    snprintf(g_src.id, sizeof g_src.id, "%s", "apps");
    snprintf(g_src.ext, sizeof g_src.ext, "%s", ".orbapp");
    g_src.max_entries = 8;
    g_src.name_prefix[0] = 0;
    snprintf(g_oldfile, sizeof g_oldfile, "%.63s/%s", g_src.dir, "plain.orbapp");

    char line[16384];
    while (fgets(line, sizeof line, stdin)) {
        line[strcspn(line, "\n")] = 0;
        char *verb = strtok(line, " ");
        char *rest = strtok(NULL, "");
        if (!verb) continue;
        if (!strcmp(verb, "QUIT")) break;
        if (!strcmp(verb, "BEGIN")) {
            const orb_app_up_t *const held = g_up;   /* what h_app_upload's busy() gate
                                                      * would have refused; begin()
                                                      * NULLs out its argument on the
                                                      * way out and must not lose it */
            const esp_err_t ee = orb_app_upload_begin(&g_up);
            if (ee != ESP_OK) g_up = (orb_app_up_t *)held;
            printf("BEGIN %d %s\n", ee, (ee == ESP_OK && g_up) ? g_up->tmp : "-");
            fflush(stdout);
        } else if (!strcmp(verb, "DATA")) {
            static unsigned char buf[8192];
            size_t n = 0;
            hexdec(rest ? rest : "", buf, sizeof buf, &n);
            printf("DATA %d\n", orb_app_upload_data(g_up, buf, n));
            fflush(stdout);
        } else if (!strcmp(verb, "END")) {
            const char *why = NULL;
            const esp_err_t ee = orb_app_upload_end(&g_up, rest && rest[0] == '1', &why);
            g_up = NULL;              /* the handler drops its pointer on every answer */
            printf("END %d %s\n", ee, why ? why : "-");
            fflush(stdout);
        } else if (!strcmp(verb, "HEAD")) {
            /* HEAD <n> [stale]: the open upload's first n bytes back; "stale" hands the door a
             * pointer that is not the open upload (as a caller holding a dead one would) */
            static unsigned char buf[8192];
            char *sp = rest ? strchr(rest, ' ') : NULL;
            size_t n = rest ? (size_t)strtoul(rest, NULL, 10) : 0;
            if (n > sizeof buf) n = sizeof buf;
            static struct orb_app_up stale;
            const esp_err_t ee = orb_app_upload_head(sp ? &stale : g_up, buf, n);
            printf("HEAD %d ", ee);
            for (size_t i = 0; ee == ESP_OK && i < n; i++) printf("%02x", buf[i]);
            printf("-\n");
            fflush(stdout);
        } else if (!strcmp(verb, "CANCEL")) {
            orb_app_upload_cancel(&g_up);
            printf("CANCEL 0\n");
            fflush(stdout);
        } else if (!strcmp(verb, "CARDW")) {
            /* Plant bytes in the OLD card file out of band, as if a different writer
             * had touched it: no lock, no door. "<off> <hex>". */
            unsigned long off = strtoul(rest, NULL, 10);
            char *hx = strchr(rest, ' ');
            static unsigned char buf[8192];
            size_t n = 0;
            hexdec(hx ? hx + 1 : "", buf, sizeof buf, &n);
            const int fd = open(g_oldfile, O_WRONLY);
            int err = -1;
            if (fd >= 0) {
                err = (pwrite(fd, buf, n, (off_t)off) == (ssize_t)n) ? 0 : -1;
                close(fd);
            }
            printf("CARDW %d\n", err);
            fflush(stdout);
        } else if (!strcmp(verb, "CARDPERM")) {
            /* chmod the card file the door compares against, as an out-of-band event:
             * 0 makes it unopenable for the stat-then-open path. */
            const mode_t m = (mode_t)strtol(rest, NULL, 8);
            printf("CARDPERM %d\n", chmod(g_oldfile, m) == 0 ? 0 : -1);
            fflush(stdout);
        } else if (!strcmp(verb, "ALLOCFAIL")) {
            /* N: the Nth PSRAM ask returns NULL (the door must fall back to malloc).
             * -N: the Nth PSRAM ask AND the fallback both fail — the door's buffer is
             * then nothing at all, and the comparison must answer "different". */
            const int a = rest ? atoi(rest) : 0;
            g_fail_alloc = a < 0 ? -a : a;
            g_fail_fb = a < 0 ? 1 : 0;
            g_spi_calls = 0;
            printf("ALLOCFAIL 0\n");
            fflush(stdout);
        } else if (!strcmp(verb, "HASH")) {
            /* The battery's own sha256, pinned against Python's before any of it
             * trusts a header: orbapp_check_header derives app_id from this
             * function, so a wrong digest here would refuse good files. */
            static unsigned char buf[8192];
            size_t n = 0;
            hexdec(rest ? rest : "", buf, sizeof buf, &n);
            unsigned char d[32];
            mbedtls_sha256(buf, n, d, 0);
            printf("HASH ");
            for (int i = 0; i < 32; i++) printf("%02x", d[i]);
            printf(" %zu\n", n);
            fflush(stdout);
        } else if (!strcmp(verb, "HELD")) {
            g_held = rest && rest[0] == '1';
            printf("HELD %d\n", g_held ? 1 : 0);
            fflush(stdout);
        } else if (!strcmp(verb, "HELDF")) {
            /* the kept file beside the card file: its size, -1 when there is none */
            char hp[200];
            struct stat st;
            snprintf(hp, sizeof hp, "%s.held", g_oldfile);
            printf("HELDF %ld\n", stat(hp, &st) == 0 ? (long)st.st_size : -1L);
            fflush(stdout);
        } else if (!strcmp(verb, "STATUS")) {
            struct stat st;
            printf("STATUS locks=%d inflight=%d busy=%d allocs=%d frees=%d heapbal=%d "
                   "cardexists=%d cardsize=%ld fsyncs=%d\n",
                   g_locks, g_up ? 1 : 0, orb_app_upload_busy() ? 1 : 0,
                   g_allocs, g_frees, g_allocs - g_frees,
                   stat(g_oldfile, &st) == 0 ? 1 : 0,
                   stat(g_oldfile, &st) == 0 ? (long)st.st_size : -1L, g_fsyncs);
            fflush(stdout);
        } else {
            /* every verb answers: a command the harness does not know is a mistake
             * in this file, and silence here would look like a hang to the driver */
            printf("ERR unknown %s\n", verb);
            fflush(stdout);
        }
    }
    return 0;
}
"""


# ---- fixtures ------------------------------------------------------------------
def fixtures(root, work):
    """(unsigned container bytes, its signed twin's bytes). The pair is bench F3's
    shape exactly: orbsign writes the 120-byte trailer after every CRC'd region and
    leaves bytes 0..4095 untouched — identical header block, different file bytes."""
    plain = open(os.path.join(root, "tests", "fixtures", "plain.orbapp"), "rb").read()
    fx = os.path.join(work, "fx")
    os.makedirs(fx, exist_ok=True)
    out = os.path.join(fx, "plain-signed.orbapp")
    r = subprocess.run([sys.executable, os.path.join(root, "tools", "orbsign.py"),
                        "sign-app", "--key",
                        os.path.join(root, "tests", "fixtures", "keys", "private",
                                     "TEST-ONLY-app-a.pem"),
                        os.path.join(root, "tests", "fixtures", "plain.orbapp"), out],
                       capture_output=True, text=True)
    if r.returncode:
        raise SystemExit("fixture sign-app failed:" + NL + r.stderr)
    return plain, open(out, "rb").read()


# ---- mutants: named defects planted into the LIFTED shipping text ---------------
MUTANTS = {
    # Studio's staged-header read: the sync skipped (FatFs then reads 0 B), the lock kept
    "head-skips-sync": ("    if (fsync(u->fd) == 0) {", "    if (1) {"),
    "head-keeps-lock": ("    orb_sd_unlock();\n    if (r != ESP_OK) ESP_LOGW", "    if (r != ESP_OK) ESP_LOGW"),
    # BF8 §8.4: any row replaced without overwrite, the held file not kept, the old .held kept
    "any-row-replaced": ("if (!overwrite && !held_row) {", "if (!overwrite && !held_row && 0) {"),
    "held-not-kept": ("    if (replace && held_row) {", "    if (0) {"),
    "held-kept-twice": ("    (void)unlink(held);", "    (void)held;"),
    # a byte compare that always says yes: every tuple match becomes a quiet KEPT
    "always-identical": ("static bool app_upload_bytes_identical(const char *path_new, "
                         "const char *path_old)\n{",
                         "static bool app_upload_bytes_identical(const char *path_new, "
                         "const char *path_old)\n{\n    (void)path_new; (void)path_old; "
                         "return true;"),
    # the F3 shape with only a first look: no size pre-check, first chunk only
    "size-blind-first-chunk": [
        ("if (sn.st_size != so.st_size)", "if (sn.st_size == -1)"),
        ("while (same && npos < (size_t)sn.st_size) {",
         "const size_t lim_ = (size_t)sn.st_size < APP_CMP_CHUNK\n"
         "    ? (size_t)sn.st_size : (size_t)APP_CMP_CHUNK;\n"
         "    while (same && npos < lim_) {")],
    # F3 reborn: a tuple match is the verdict, no byte comparison runs at all
    "old-tuple-rule": ("if (app_upload_bytes_identical(up->tmp, final)) {", "if (1) {"),
    # an overwrite that forgets to clear the slot, which f_rename never allows
    "overwrite-skips-unlink": ("if (replace && !kept_held) unlink(final);", "if (replace && !kept_held && 0) unlink(final);"),
    # F27: the data door keeps the card past its slice (the pre-fix whole-body hold)
    "data-holds-the-card": ("u->got += (uint32_t)w;\n    }\n    orb_sd_unlock();\n    return ESP_OK;",
                            "u->got += (uint32_t)w;\n    }\n    return ESP_OK;"),
    # F27: the begin keeps the card it opened the scratch under
    "begin-keeps-the-card": ("    orb_sd_unlock();\n    s_up = u;", "    s_up = u;"),
    # the KEPT path frees its state and leaves the card locked: a hang, not a leak
    "kept-forgets-unlock": ("if (app_upload_bytes_identical(up->tmp, final)) {\n"
                            "                    unlink(up->tmp); orb_sd_unlock(); orb_sd_write_end(); free(up);",
                            "if (app_upload_bytes_identical(up->tmp, final)) {\n"
                            "                    unlink(up->tmp); orb_sd_write_end(); free(up);"),
}


# ---- the battery -----------------------------------------------------------------
class Runner:
    def __init__(self, plain, signed):
        self.plain, self.signed = plain, signed
        self.failed = []
        self.h = None

    def check(self, name, cond, detail=""):
        if not cond:
            self.failed.append(name)
        print("%-4s %s%s" % ("PASS" if cond else "FAIL", name,
                             ("" if cond or not detail else "  :: " + detail)))
        return cond

    def invariants(self, after):
        st = self.h.status()
        # the door's own bookkeeping: every take given back, every buffer freed, and
        # neither the caller's pointer nor the door's static left holding an upload.
        self.check("invariants@" + after,
                   st["locks"] == 0 and st["heapbal"] == 0 and st["inflight"] == 0
                   and st["busy"] == 0, str(st))

    def card_is(self, want):
        p = os.path.join(self.h.apps, "plain.orbapp")
        return os.path.exists(p) and open(p, "rb").read() == want

    def scratch_gone(self):
        return not os.path.exists(os.path.join(self.h.apps, "upload.part"))

    def battery(self, h):
        self.h = h
        h.start()
        plain, signed = self.plain, self.signed

        # 0: the harness's own crypto, before anything trusts a header --------------
        # orbapp_check_header derives app_id from sha256(slug): if the shim's hash is
        # wrong, every case below would refuse a good file for the wrong reason.
        dig = []
        for s in (b"", b"abc", b"plain", bytes(59), bytes(64), bytes(65)):
            r = h.cmd("HASH " + s.hex()).split()
            dig.append(r[1] == hashlib.sha256(s).hexdigest() and int(r[2]) == len(s))
        self.check("case0 harness-sha256-vectors", all(dig), str(dig))

        # 1: the first file lands and says so -----------------------------------
        ee, why, _ = h.upload(plain)
        self.check("case1 fresh-upload-stores", ee == E_OK and self.card_is(plain),
                   "rc=0x%x why=%s" % (ee & 0xFFFFFFFF, why))
        self.invariants("case1")

        # 2: the same bytes again are KEPT — with PSRAM and with the fallback ----
        ee, why, _ = h.upload(plain)
        self.check("case2 identical-resend-kept", ee == E_KEPT and self.card_is(plain),
                   "want KEPT(0x101F4), got rc=0x%x why=%s" % (ee & 0xFFFFFFFF, why))
        self.invariants("case2")
        h.cmd("ALLOCFAIL 1")
        ee, why, _ = h.upload(plain)
        self.check("case2b kept-on-malloc-fallback", ee == E_KEPT and self.card_is(plain),
                   "want KEPT, got rc=0x%x why=%s" % (ee & 0xFFFFFFFF, why))
        self.invariants("case2b")
        h.cmd("ALLOCFAIL 0")
        # The comparison's fail-safe direction, through the axis a host can hold: the
        # card file the door means to compare cannot be opened. The helper calls that
        # "different", and the door never reports bytes it could not read as stored.
        h.cmd("CARDPERM 0")
        ee, why, _ = h.upload(plain)
        self.check("case2c unreadable-old-file-never-reports-stored",
                   ee != E_OK and ee != E_KEPT,
                   "rc=0x%x why=%s" % (ee & 0xFFFFFFFF, why))
        self.invariants("case2c")
        h.cmd("CARDPERM 644")

        # 3: THE BENCH CASE — the signed twin is not "unchanged" -----------------
        ee, why, _ = h.upload(signed)
        self.check("case3 F3 signed-twin-not-called-unchanged",
                   ee == E_DUP and self.card_is(plain),
                   "rc=0x%x why=%s — pre-fix code answers ESP_OK here and the signed "
                   "bytes are dropped while the reply says stored" % (ee & 0xFFFFFFFF, why))
        self.invariants("case3")

        # 4: overwrite=1 puts the exact new bytes on the card --------------------
        ee, why, _ = h.upload(signed, overwrite=True)
        self.check("case4 overwrite-replaces-with-exact-bytes",
                   ee == E_OK and self.card_is(signed), "rc=0x%x why=%s" % (ee & 0xFFFFFFFF, why))
        self.invariants("case4")

        # 5: same size, same header, one trailer byte apart -----------------------
        at = len(signed) - 16
        h.cmd("CARDW %d %02x" % (at, signed[at] ^ 0xFF))
        ee, why, _ = h.upload(signed)
        self.check("case5 same-size-different-byte-refused", ee == E_DUP,
                   "want E_DUP, got rc=0x%x why=%s" % (ee & 0xFFFFFFFF, why))
        ee, why, _ = h.upload(signed, overwrite=True)
        self.check("case5b overwrite-rewrites-that-byte",
                   ee == E_OK and self.card_is(signed), "rc=0x%x why=%s" % (ee & 0xFFFFFFFF, why))
        self.invariants("case5")

        # 6: a cancel leaves nothing ----------------------------------------------
        h.cmd("BEGIN")
        h.cmd("DATA " + plain[:700].hex())
        h.cmd("CANCEL")
        self.check("case6 cancel-drops-scratch",
                   self.scratch_gone() and self.card_is(signed), "scratch or card state wrong")
        self.invariants("case6")

        # 7: junk is refused and deleted -------------------------------------------
        ee, why, _ = h.upload(bytes((i * 7 + 3) & 0xFF for i in range(300)))
        self.check("case7 bad-header-refused",
                   ee == E_INVAL_ARG and why and self.card_is(signed) and self.scratch_gone(),
                   "rc=0x%x why=%s" % (ee & 0xFFFFFFFF, why))
        self.invariants("case7")

        # 8: the cap refuses before the write ---------------------------------------
        h.cmd("BEGIN")
        ee = int(h.cmd("DATA " + bytes(UPLOAD_CAP + 1).hex()).split()[1])
        self.check("case8 over-limit-refused-before-write", ee == E_INVAL_SIZE,
                   "want INVALID_SIZE, got 0x%x" % (ee & 0xFFFFFFFF))
        h.cmd("CANCEL")
        self.invariants("case8")

        # 9: one upload at a time, and the door comes back --------------------------
        b1 = int(h.cmd("BEGIN").split()[1])
        b2 = int(h.cmd("BEGIN").split()[1])
        self.check("case9 one-upload-at-a-time", b1 == E_OK and b2 == E_INVAL_STATE,
                   "%d %d" % (b1, b2))
        h.cmd("CANCEL")
        self.check("case9b door-free-after-cancel", int(h.cmd("BEGIN").split()[1]) == E_OK)
        h.cmd("CANCEL")
        self.invariants("case9")

        st = h.status()
        self.check("case10 card-untouched-by-the-refusals",
                   st["locks"] == 0 and st["inflight"] == 0 and self.card_is(signed), str(st))
        # 11: bench integration-9b F27 -- the card is free between slices -----------
        # The door used to take the card lock in BEGIN and give it back only in END or
        # CANCEL, so a 3.5 MB body held the card for its whole crossing and every listing
        # asked meanwhile waited it out. Now each DATA is one hold.
        h.cmd("BEGIN")
        held = [h.status()["locks"]]
        for i in range(0, len(self.plain), 1024):
            h.cmd("DATA " + self.plain[i:i + 1024].hex())
            held.append(h.status()["locks"])
        ee = int(h.cmd("END 1").split()[1])
        self.check("case11 card-free-between-slices",
                   ee in (E_OK, E_KEPT) and held == [0] * len(held) and self.card_is(self.plain),
                   "locks after begin/each slice=%s end=0x%x" % (held, ee & 0xFFFFFFFF))
        self.invariants("case11")

        # 12: BF8 §8.4 — a held row is replaced without ?overwrite=1, the old file kept as .held
        def heldf():
            return int(h.cmd("HELDF").split()[1])
        self.check("case12 no .held before", heldf() == -1)
        h.cmd("HELD 0")
        ee, why, _ = h.upload(signed)
        self.check("case12a a row that is not held is never replaced without overwrite, nor renamed",
                   ee == E_DUP and self.card_is(self.plain) and heldf() == -1,
                   "rc=0x%x why=%s" % (ee & 0xFFFFFFFF, why))
        ee, why, _ = h.upload(signed, overwrite=True)
        self.check("case12b ... and an overwrite of it keeps no .held",
                   ee == E_OK and self.card_is(signed) and heldf() == -1, "rc=0x%x why=%s" % (ee & 0xFFFFFFFF, why))
        h.cmd("HELD 1")
        ee, why, _ = h.upload(self.plain)
        self.check("case12c a held row is replaced without overwrite, the old file kept as .held",
                   ee == E_OK and self.card_is(self.plain) and heldf() == len(signed),
                   "rc=0x%x why=%s heldf=%d" % (ee & 0xFFFFFFFF, why, heldf()))
        self.invariants("case12c")
        ee, why, _ = h.upload(signed)
        self.check("case12d a second replace keeps only the newest .held (through FatFs's rename)",
                   ee == E_OK and self.card_is(signed) and heldf() == len(self.plain),
                   "rc=0x%x why=%s heldf=%d" % (ee & 0xFFFFFFFF, why, heldf()))
        ee, why, _ = h.upload(signed)
        self.check("case12e byte-identical to the held row's file: kept as is, the .held untouched",
                   ee == E_KEPT and heldf() == len(self.plain), "rc=0x%x" % (ee & 0xFFFFFFFF))
        ee, why, _ = h.upload(bytes((i * 5 + 1) & 0xFF for i in range(300)))
        self.check("case12f a junk replacement for a held row is refused; nothing moves",
                   ee == E_INVAL_ARG and self.card_is(signed) and heldf() == len(self.plain),
                   "rc=0x%x" % (ee & 0xFFFFFFFF))
        h.cmd("HELD 0")
        self.invariants("case12")

        # 13: Studio's staged-header read (Bronze, v1.9.7, 2026-11-28) -- the open upload's
        # first bytes come back through the door, synced first, the card lock given back, and
        # the write goes on where it was. The pre-fix studio fopen()ed the open scratch a
        # second time, which FatFs shows as 0 B: every good app was "could not be read".
        HDR = 192
        h.cmd("BEGIN")
        f0 = h.status()["fsyncs"]
        h.cmd("DATA " + self.plain[:997].hex())
        r = h.cmd("HEAD %d" % HDR).split()
        st = h.status()
        self.check("case13 head-reads-back-the-open-scratch",
                   int(r[1]) == E_OK and r[2] == self.plain[:HDR].hex() + "-"
                   and st["fsyncs"] > f0 and st["locks"] == 0, "%r %s" % (r[:2], st))
        r = h.cmd("HEAD 998").split()
        self.check("case13b head-refuses-more-than-was-written", int(r[1]) == E_INVAL_SIZE, str(r[:2]))
        r = h.cmd("HEAD 16 stale").split()
        self.check("case13c head-refuses-a-pointer-that-is-not-the-open-upload",
                   int(r[1]) == E_INVAL_STATE, str(r[:2]))
        for i in range(997, len(self.plain), 997):
            h.cmd("DATA " + self.plain[i:i + 997].hex())
        ee = int(h.cmd("END 1").split()[1])
        self.check("case13d the upload files whole after a head read",
                   ee in (E_OK, E_KEPT) and self.card_is(self.plain), "0x%x" % (ee & 0xFFFFFFFF))
        r = h.cmd("HEAD 16").split()
        self.check("case13e head-with-no-upload-refuses", int(r[1]) == E_INVAL_STATE, str(r[:2]))
        self.invariants("case13")

        h.stop()
        return self.failed


# ---- the driver ------------------------------------------------------------------
class Harness:
    """One build of the lifted door plus the command pipe into it."""

    def __init__(self, root, work, lifted):
        self.root, self.work, self.bin, self.proc, self.logf = root, work, None, None, None
        self.card = os.path.join(tempfile.mkdtemp(dir=work), "card")
        self.apps = os.path.join(self.card, "apps")
        os.makedirs(self.apps, exist_ok=True)
        self.bin = self._build(lifted)

    def _build(self, lifted):
        w = tempfile.mkdtemp(dir=self.work)
        shim = os.path.join(w, "shim")
        os.makedirs(os.path.join(shim, "mbedtls"))
        for rel, txt in (("esp_err.h", SHIM_ESP_ERR), ("esp_heap_caps.h", SHIM_HEAP_CAPS),
                         ("esp_log.h", SHIM_ESP_LOG), ("esp_rom_crc.h", SHIM_CRC),
                         (os.path.join("mbedtls", "sha256.h"), SHIM_SHA)):
            open(os.path.join(shim, rel), "w").write(txt)
        cpath = os.path.join(w, "upload_harness.c")
        open(cpath, "w", encoding="utf-8").write(HAR_PRE + lifted + HAR_POST)
        r = subprocess.run(
            ["gcc", "-std=gnu11", "-D_GNU_SOURCE", "-O1", "-g",
             "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
             "-Wall", "-Wextra", "-Wno-unused-function", "-Werror",
             "-DORB_APP_SCAN_SLUG=\"orb\"", "-DORB_APP_SCAN_ID=\"apps\"",
             "-DORB_APP_UPLOAD_MAX=%d" % UPLOAD_CAP,
             "-I", shim, "-I", w,
             "-I", os.path.join(self.root, "main"),
             "-I", os.path.join(self.root, "main", "assets"),
             "-I", os.path.join(self.root, "assets"),
             "-I", os.path.join(self.root, "main", "art"),
             "-o", os.path.join(w, "harness"), cpath,
             os.path.join(self.root, "main", "app", "orb_app_manifest.c"),
             os.path.join(self.root, "main", "assets", "orb_assets.c")],
            capture_output=True, text=True)
        if r.returncode:
            raise SystemExit("harness build failed:" + NL + r.stderr[-4000:])
        return os.path.join(w, "harness")

    def start(self):
        self.logf = open(os.path.join(self.card, "..", "harness.log"), "w")
        self.proc = subprocess.Popen([self.bin], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=self.logf,
                                     text=True, bufsize=1,
                                     env=dict(os.environ, UPT_CARD_DIR=self.card))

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
        return {k: int(v) for k, v in
                (t.split("=") for t in self.cmd("STATUS").split()[1:])}

    def upload(self, blob, overwrite=False, chunk=997):
        """The whole door cycle the web handler runs: begin, data..., end."""
        r = self.cmd("BEGIN")
        if not r.startswith("BEGIN 0 "):
            return int(r.split()[1]), "begin refused", None
        tmp = r.split(" ", 2)[2]
        for i in range(0, len(blob), chunk):
            d = self.cmd("DATA " + blob[i:i + chunk].hex())
            if int(d.split()[1]) != E_OK:
                return int(d.split()[1]), "data refused", tmp
        e = self.cmd("END %d" % (1 if overwrite else 0))
        p = e.split(None, 2)
        return int(p[1]), (p[2] if len(p) > 2 and p[2] != "-" else None), tmp


def mutated(lifted, pairs):
    if pairs and isinstance(pairs[0], str):
        pairs = [pairs]                       # one (old, new) written bare
    for old, new in pairs:
        if lifted.count(old) != 1:
            raise SystemExit("mutant anchor occurs %d times, not once: %r"
                             % (lifted.count(old), old[:60]))
        lifted = lifted.replace(old, new)
    return lifted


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
    src = os.path.join(root, "main", "app", "orb_app_install.c")
    if not os.path.exists(src):
        raise SystemExit("no main/app/orb_app_install.c under --root " + root)
    work = tempfile.mkdtemp(prefix="upt-")     # short: the door's own path bound
    plain, signed = fixtures(root, work)
    lifted, missing = lift(open(src, encoding="utf-8").read())
    seal_c = open(os.path.join(root, "main", "app", "orb_app_seal.c"), encoding="utf-8").read()
    if "int orb_seal_keep_held(" in seal_c:
        lifted += "\n" + brace_fn(seal_c, "int orb_seal_keep_held(") + "\n"
    else:
        missing.append("held-keep")
    if missing:
        print("lift-missing: " + ", ".join(missing)
              + "  (a pre-fix tree: the byte compare does not exist there)")

    def run(tag, text):
        print("== %s ==" % tag)
        h = Harness(root, work, text)
        try:
            return Runner(plain, signed).battery(h)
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
        if "byte-compare" not in missing:
            for name, pairs in MUTANTS.items():
                bad = run("mutant " + name, mutated(lifted, pairs))
                print("%-24s %s" % ("mutant " + name,
                                    "CAUGHT (%d checks red)" % len(bad) if bad else "SURVIVED"))
                if not bad:
                    failed.append("mutant:" + name)
        else:
            print("mutants skipped: the lifted source has no byte compare to break")
            failed.append("mutants-unavailable")

    if not keep:
        subprocess.run(["rm", "-rf", work])
    print("host_app_upload_test: %s" % ("green" if not failed
                                        else "FAILURES: " + ", ".join(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))





