#!/usr/bin/env python3
"""host_app_install_answer_test.py — i6-1 F7: the install door answers its first decision.

The behavioural test for the bounded rendezvous between h_apps_install (orb_net.c)
and the install worker (orb_app_install.c). It lifts the REAL pipeline — the answer
block, the ladder, sig_gate, open_verified_stem, install_from_stem, install_job,
orb_app_install_post, and h_apps_install itself — verbatim out of the shipping
sources (dying by name if any of them moves), compiles it under
-fsanitize=address,undefined against libc-backed shims for the platform (the card
layer over a temp dir exactly as host_app_upload_test.py does, a pthread runner for
orb_jobs, a scripted orb_sig_app_check / orb_confirm_ask / slot ledger), and drives
the DOOR end to end: a query string goes in, the status line and body come back,
and every body is parsed with Python's json.

Cases (spec docs/specs/i6-1-install-answer.md):
  1 unsigned, dev-mode off      403 signature + verdict unsigned, the K1 sentence,
                                try_* set, the copy never began
  2 unsigned, dev-mode on       200 installing checked:true AFTER the publish
  3 damaged / tampered          403 with the matching verdict word
  4 identical version           409 same_version + version; no signature check ran
  5 downgrade                   200 confirming from/to; NO -> try_error
                                downgrade_not_confirmed; YES -> the copy begins
  6 reader / card / partition   flipped geometry CRC 422 bad_file; no such stem 404
                                not_found; no apps partition 503 no_app_storage
  7 full dial                   install_decide refuses -> 507 no_room
  8 slower than the bound       200 checked:false; the late refusal lands in try_*
  9 title with quote+backslash  the 409 body still parses, the detail round-trips
 10 the menu front              orb_app_install() refuses and the answer is untouched
 11 two posts in a row          each reply is its own; a slow second never wears the
                                first's answer
 12 everywhere                  no body says "card job"; lock and heap balance;
                                ASan/UBSan clean (the runner would die otherwise)
 14 the knob ask frees the card (F13) an httpd-side card request during the ask
                                gets the lock; a file appended, flipped, deleted, or
                                a row that moved while asking refuses
                                changed_while_asking with no copy; unchanged installs
 15 a second install under an ask (F19) answers F14's 409 confirm_busy with its own stem;
                                a plain copy in flight still answers the card-job 409
 13 another card on the glass   (F14) a downgrade answers 409 confirm_busy, the knob
                                is never asked; an upgrade still installs; the race
                                (card arrives after the probe) answers confirming
                                and try_error says confirm_busy

--root DIR lifts from another checkout: against the PRE-FIX tree (d052b5ed) the
harness still compiles, calls the old two-argument orb_app_install_post, and case 1
must FAIL on behaviour — a 200 where a 403 is owed. That is the finding.

--mutations plants the named defects into the lifted text; every one must turn a
case red: no-copying (2), no-signature-kind (1), no-escape (9),
publish-after-copy (2), try-error-never (1), no-confirming (5), no-busy-probe (13), no-f19-glass (15), ask-under-lock / no-length-check /
no-digest-check / no-row-recheck (14).

Run:  python3 tools/host_app_install_answer_test.py
      python3 tools/host_app_install_answer_test.py --mutations
      T=$(mktemp -d) && git archive d052b5ed | tar -x -C "$T"
      python3 tools/host_app_install_answer_test.py --root "$T"     (case 1 FAILs)
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from urllib.parse import unquote

NL = "\n"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import orbapp  # the one writer of .orbapp containers — the fixtures are real

SHIM_ESP_ERR = """#pragma once
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_INVALID_SIZE 0x104
#define ESP_ERR_NOT_FOUND 0x105
#define ESP_ERR_NOT_ALLOWED 0x10C   /* M1f: a paid app without its licence */
#define ESP_ERR_INVALID_CRC 0x106
#define ESP_ERR_NOT_SUPPORTED 0x107
#define ESP_ERR_TIMEOUT 0x108
"""
SHIM_HEAP = """#pragma once
#include <stddef.h>
#include <stdint.h>
#define MALLOC_CAP_SPIRAM 0u
#define MALLOC_CAP_INTERNAL 0u
#define MALLOC_CAP_8BIT 0u
void *heap_caps_malloc(size_t n, uint32_t caps);
void heap_caps_free(void *p);
"""
SHIM_LOG = """#pragma once
#include <stdio.h>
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
/* F13: an FNV-1a stand-in, not SHA-256 — but a changed byte changes it, which is what
 * the changed-while-asking re-check needs the double to show. */
typedef struct { unsigned long long h; } mbedtls_sha256_context;
static inline void mbedtls_sha256_init(mbedtls_sha256_context *c) { c->h = 0; }
static inline int mbedtls_sha256_starts(mbedtls_sha256_context *c, int x) { (void)x; c->h = 1469598103934665603ULL; return 0; }
static inline int mbedtls_sha256_update(mbedtls_sha256_context *c, const unsigned char *d, size_t l) { for (size_t i = 0; i < l; i++) { c->h ^= d[i]; c->h *= 1099511628211ULL; } return 0; }
static inline int mbedtls_sha256_finish(mbedtls_sha256_context *c, unsigned char *o) { for (int i = 0; i < 32; i++) o[i] = (unsigned char)(c->h >> ((i % 8) * 8)); return 0; }
static inline void mbedtls_sha256_free(mbedtls_sha256_context *c) { (void)c; }
"""
SHIM_FREERTOS = """#pragma once
#include <unistd.h>
typedef int TickType_t;
#define pdMS_TO_TICKS(ms) ((TickType_t)(ms))
void vTaskDelay(TickType_t ticks);
"""
SHIM_TLSMEM = """#pragma once
#define orb_tls_mem_psram_begin() ((void)0)
#define orb_tls_mem_psram_end()   ((void)0)
"""

# ---- the harness C: preamble (before the lift) and driver (after it) ----------
HAR_PRE = r"""
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#include "esp_err.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_rom_crc.h"
#include "mbedtls/sha256.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "orb_tls_mem.h"

#include "app/orb_app_manifest.h"   /* orbapp_hdr_t, the reader the link ships */
#include "app/orb_app_install.h"    /* the answer API, the slot ledger types */
#include "app/orb_app_scan.h"       /* ORB_APP_EXT, the ("orb","apps") source id */
#include "app/orb_svc.h"            /* orb_setting_desc_t, ORB_CFG_QUOTA_BYTES */
#include "app/orb_app.h"            /* orb_app_t, ORB_APP_BASE, ORB_APP_CAP */
#include "app/orb_app_seal.h"       /* orb_seal_t, ORB_SEAL_* (types only) */
#include "app/orb_jobs.h"           /* orb_jobs_post's prototype */
#include "app/orb_confirm.h"        /* orb_confirm_t, ORB_CONFIRM_WAIT_MS */
#include "sd/orb_sd.h"              /* the real card API, shimmed below */
#include "sd/orb_files.h"           /* the real walk API, shimmed below */
#include "orb_sig.h"
#include "orb_trusted_keys.h"
#include "orb_sigstore.h"
#include "orb_version.h"

#define TAG "appinstall"
#ifndef EXT_RAM_BSS_ATTR
#define EXT_RAM_BSS_ATTR
#endif

/* M1f: the card's encryption and the licences, shimmed for a card of plain files and an orb
 * whose licences always allow (tools/host_cardenc_test.py and tools/host_licence_test.py hold
 * the real modules). The lifted card layer runs as shipped over these. */
#define ORB_ENC_HDR 48u
#define ORB_ENC_CHUNK 4096u
#define ORB_ENC_TAG 16u
typedef enum { ORB_ENC_OK = 0, ORB_ENC_OTHER_ORB, ORB_ENC_DAMAGED, ORB_ENC_IO, ORB_ENC_NOMEM } orb_enc_result_t;
typedef struct { uint32_t plain_len, n_chunks; } orb_enc_t;
typedef int (*orb_enc_read_fn)(void *ctx, uint64_t off, void *dst, size_t n);
typedef struct { void *ctx; } orb_enc_reader_t;
static bool orb_enc_is_sealed(const uint8_t *b) { return memcmp(b, "ORBENC01", 8) == 0; }
static void orb_enc_orb_key(const uint8_t m[6], uint8_t k[32]) { memset(k, m[0], 32); }
static orb_enc_result_t orb_enc_open(orb_enc_t *e, const uint8_t *k, const char *s, const uint8_t *h,
                                     uint64_t fl, uint32_t mx)
{ (void)k; (void)s; (void)h; (void)fl; (void)mx; memset(e, 0, sizeof *e); return ORB_ENC_DAMAGED; }
static void orb_enc_close(orb_enc_t *e) { (void)e; }
static void orb_enc_reader_init(orb_enc_reader_t *r, orb_enc_t *e, orb_enc_read_fn rd, void *ctx,
                                uint8_t *ct, uint8_t *pt) { (void)e; (void)rd; (void)ct; (void)pt; r->ctx = ctx; }
static orb_enc_result_t orb_enc_pread(orb_enc_reader_t *r, uint64_t o, void *d, size_t n)
{ (void)r; (void)o; (void)d; (void)n; return ORB_ENC_DAMAGED; }
static orb_enc_result_t orb_enc_begin(orb_enc_t *e, const uint8_t *k, const char *s, uint32_t n,
                                      const uint8_t *sa, const uint8_t *np, uint8_t *h)
{ (void)e; (void)k; (void)s; (void)n; (void)sa; (void)np; (void)h; return ORB_ENC_NOMEM; }
static orb_enc_result_t orb_enc_seal_chunk(orb_enc_t *e, uint32_t i, const uint8_t *p, uint8_t *c, uint8_t *t)
{ (void)e; (void)i; (void)p; (void)c; (void)t; return ORB_ENC_NOMEM; }
static uint32_t orb_enc_chunk_len(const orb_enc_t *e, uint32_t i) { (void)e; (void)i; return 0; }
#define ESP_MAC_BASE 0
static int esp_read_mac(uint8_t *m, int t) { (void)t; memset(m, 0xaa, 6); return ESP_OK; }
static void esp_fill_random(void *b, size_t n) { memset(b, 0x5a, n); }
typedef enum { ORB_LIC_RUN = 0, ORB_LIC_NO_LINK, ORB_LIC_NONE, ORB_LIC_BAD, ORB_LIC_OTHER, ORB_LIC_WITHDRAWN } orb_lic_rule_t;
enum { ORB_LIC_FORM_HELD = 0, ORB_LIC_FORM_SENTENCE, ORB_LIC_FORM_GLASS };
static orb_lic_rule_t orb_lic_store_rule(const char *slug) { (void)slug; return ORB_LIC_RUN; }
static const char *orb_lic_rule_word(orb_lic_rule_t r, int f) { (void)r; (void)f; return "a licence"; }
static const char *orb_lic_word(const char *k) { (void)k; return "a card word"; }
static size_t host_strlcpy(char *dst, const char *src, size_t sz)
{
    size_t n = strlen(src);
    if (sz) { size_t c = n < sz - 1 ? n : sz - 1; memcpy(dst, src, c); dst[c] = '\0'; }
    return n;
}
#define strlcpy(d, s, n) host_strlcpy((d), (s), (n))

/* The fake partition handle the shimmed slot layer trades in. */
typedef struct esp_partition { uint32_t base_addr; uint32_t size; const char *label; } esp_partition_t;

/* The door's answer buffers (orb_net.c keeps them in PSRAM; same job here). */
#ifndef PRE_FIX
static orb_app_answer_t s_ans_door;
static char s_ans_status[40];
static char s_ans_body[768];
#endif

/* ---- the httpd surface h_apps_install touches (the recording shims) -------- */
typedef struct httpd_req { const char *query; } httpd_req_t;
#define HTTPD_RESP_USE_STRLEN (-1)
static char g_status[64];
static char g_body[1024];
static int  g_body_len;
static char g_ctype[64];

/* ---- the script every case sets, and the recorders every case reads ------- */
static int      g_verdict          = ORB_SIG_UNSIGNED;  /* scripted check outcome */
static int      g_devmode          = 0;
static int      g_confirm          = ORB_CONFIRM_YES;
static int      g_glass_held       = 0;   /* F14: a pairing/reset card or another ask is up */
static int      g_ask_calls;              /* F14: knob asks the ladder made */
static int      g_ask_card_free, g_ask_card_held;   /* F13: what an httpd card request met */
static int      g_ask_mutate;             /* F13: 1 append, 2 flip, 3 unlink, 4 row moves */
static int      g_ask_hold;               /* F19: the ask waits on the glass until released */
static int      g_asking;                 /* F19: an ask is on the glass right now */
static pthread_mutex_t g_hold_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t  g_hold_cv = PTHREAD_COND_INITIALIZER;
static int      g_have_partition   = 1;
static int      g_mounted          = 1;
static int      g_slots_full       = 0;
static long     g_sig_delay_us     = 0;
static int      g_land_ret         = 0;
static int      g_sig_calls, g_erase_began, g_copy_calls, g_header_live, g_forget_calls;
static int      g_downlog_calls, g_reboot_calls, g_land_calls, g_owe_calls;
static char     g_reboot_reason[64];
static int      g_lock_net, g_lock_max;
static long     g_heap_live;
static int      g_viol;             /* order violations the shims flag */
#define V_NO_CONFIRM_PUBLISH 1      /* orb_confirm_ask ran with no CONFIRMING published */
#define V_NO_COPYING_PUBLISH 2      /* copy_prefix ran with no COPYING published */
#define V_JOB_LEAK           4
#define V_LOCK_MISUSE        8      /* the card lock taken twice, or given by a non-holder */
static char     g_row_slug[40] = "", g_row_version[40] = "";   /* scripted installed row */

static const char *g_card_dir(void) { return getenv("ANS_CARD_DIR"); }

/* ---- the platform shims defined after the lift (they see the answer state) - */
void vTaskDelay(TickType_t ticks);
void *heap_caps_malloc(size_t n, uint32_t caps);
void  heap_caps_free(void *p);
int64_t esp_timer_get_time(void);
const char *esp_err_to_name(esp_err_t e);

/* orb_sd / orb_files: the card layer over the temp dir, at its own boundary.
 * The real headers above carry the prototypes; the definitions are the
 * temp-dir shims after the lift. */

/* the slot ledger and the flash side: scripted, per the spec's shim list. */
static const esp_partition_t *apps_partition(void);
static void read_slots(const esp_partition_t *p, const char *slug, orbapp_install_slots_t *sl);
static esp_err_t copy_prefix(const esp_partition_t *p, const void *s, const orbapp_hdr_t *h,
                             int slot, const char **why);
static esp_err_t verify_slot_geom(const esp_partition_t *p, const orbapp_hdr_t *h, int slot,
                                  const char **why);
static esp_err_t write_slot_seal(const esp_partition_t *p, int slot, const orb_seal_t *seal,
                                 const char **why);
static esp_err_t write_slot_header(const esp_partition_t *p, int slot, const uint32_t *raw,
                                   const char **why);
static uint32_t slot_base(int slot);

/* the job tail's helpers (not lifted — the landing and owe list are the job's
 * far side, outside this contract): scripted after the lift. */
static bool land_post(const char *slug);
static void owe(const char *stem);
static volatile int s_n_owed;
static int g_copy_calls;   /* extern for SHOW; counted in copy_prefix */
static bool s_installed_code;
/* v1.9.16 bench round 2: an install tells the studio; the site's side is not this contract */
static int g_holds_changed;
static void orb_studio_holds_changed(void) { g_holds_changed++; }

/* verify_payload's read buffer, at the same boundary as everywhere else. */
static uint8_t *s_chunk;
static uint32_t s_chunk_bytes;
static void chunk_release(void);   /* defined with ensure_chunk below; install_close calls it (F8) */
static esp_err_t ensure_chunk(void);

/* the door's httpd surface and query reader, recorded after the lift. */
void httpd_resp_set_type(httpd_req_t *r, const char *t);
void httpd_resp_set_hdr(httpd_req_t *r, const char *k, const char *v);
void httpd_resp_set_status(httpd_req_t *r, const char *s);
esp_err_t httpd_resp_sendstr(httpd_req_t *r, const char *s);
static bool q_param(httpd_req_t *req, const char *key, char *out, size_t outsz);
"""

# ---- HAR_POST: every shim defined after the lift, plus the command driver -----
HAR_POST = r"""
/* ================================ shims ==================================== */
const orb_trusted_key_t orb_trusted_keys[1];
const size_t orb_trusted_keys_n = 0;

void vTaskDelay(TickType_t ticks) { usleep((useconds_t)ticks * 1000u); }
static void *g_hp[1024]; static long g_hs[1024];
void *heap_caps_malloc(size_t n, uint32_t caps)
{
    (void)caps; void *p = malloc(n ? n : 1);
    if (!p) return NULL;
    g_heap_live += (long)n;
    for (int i = 0; i < 1024; i++) if (!g_hp[i]) { g_hp[i] = p; g_hs[i] = (long)n; break; }
    return p;
}
void heap_caps_free(void *p)
{
    if (!p) return;
    for (int i = 0; i < 1024; i++)
        if (g_hp[i] == p) { g_heap_live -= g_hs[i]; g_hp[i] = NULL; break; }
    free(p);
}
int64_t esp_timer_get_time(void)
{
    struct timeval tv; gettimeofday(&tv, NULL);
    return (int64_t)tv.tv_sec * 1000000 + tv.tv_usec;
}
const char *esp_err_to_name(esp_err_t e) { return e == ESP_OK ? "ESP_OK" : "ESP_FAIL"; }

esp_err_t orb_sd_ensure_mounted(void) { return g_mounted ? ESP_OK : ESP_FAIL; }
const char *orb_sd_why(void) { return g_mounted ? "" : "no card in the socket"; }
/* F13: the card lock is a real (error-checking) mutex, so a request from another thread —
 * the httpd's GET /apps — meets exactly what it would on the orb. */
static pthread_mutex_t g_card_mx;
static pthread_once_t  g_card_once = PTHREAD_ONCE_INIT;
static void card_mx_init(void)
{
    pthread_mutexattr_t a;
    pthread_mutexattr_init(&a);
    pthread_mutexattr_settype(&a, PTHREAD_MUTEX_ERRORCHECK);
    pthread_mutex_init(&g_card_mx, &a);
}
void orb_sd_lock(void)
{
    pthread_once(&g_card_once, card_mx_init);
    if (pthread_mutex_lock(&g_card_mx) != 0) g_viol |= V_LOCK_MISUSE;
    g_lock_net++; if (g_lock_net > g_lock_max) g_lock_max = g_lock_net;
}
void orb_sd_unlock(void)
{
    g_lock_net--;
    pthread_once(&g_card_once, card_mx_init);
    if (pthread_mutex_unlock(&g_card_mx) != 0) g_viol |= V_LOCK_MISUSE;
}
/* an httpd request that needs the card, made while the knob is asked: 300 ms is plenty
 * for a free lock and far less than the minute a held one would cost it */
static void *card_probe(void *arg)
{
    (void)arg;
    pthread_once(&g_card_once, card_mx_init);
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    ts.tv_nsec += 300000000L;
    if (ts.tv_nsec >= 1000000000L) { ts.tv_sec++; ts.tv_nsec -= 1000000000L; }
    if (pthread_mutex_timedlock(&g_card_mx, &ts) == 0) {
        g_ask_card_free++;
        pthread_mutex_unlock(&g_card_mx);
    } else {
        g_ask_card_held++;
    }
    return NULL;
}
/* what lands on the card (or the registry) while the owner is deciding */
static void ask_mutate(void)
{
    char path[600];
    snprintf(path, sizeof path, "%s/apps/ansplain.orbapp", getenv("ANS_CARD_DIR"));
    if (g_ask_mutate == 1 || g_ask_mutate == 2) {
        FILE *f = fopen(path, g_ask_mutate == 1 ? "ab" : "r+b");
        if (!f) return;
        if (g_ask_mutate == 1) fputc(0x5A, f);
        else { fseek(f, -1, SEEK_END); const int c = fgetc(f); fseek(f, -1, SEEK_END); fputc(c ^ 0xFF, f); }
        fclose(f);
    } else if (g_ask_mutate == 3) {
        unlink(path);
    } else if (g_ask_mutate == 4) {
        snprintf(g_row_version, sizeof g_row_version, "v8.8.8");
    }
}
bool orb_sd_name_ok(const char *n)
{
    if (!n || !n[0] || strlen(n) > 31) return false;
    for (const char *p = n; *p; p++)
        if (!((*p >= 'a' && *p <= 'z') || (*p >= 'A' && *p <= 'Z') || (*p >= '0' && *p <= '9')
              || *p == '_' || *p == '.' || *p == '-')) return false;
    return n[0] != '.';
}
static orb_file_src_t g_src;
const orb_file_src_t *orb_files_src(const char *app_slug, const char *id)
{
    (void)app_slug; (void)id;
    if (!g_src.dir[0]) {
        snprintf(g_src.dir, sizeof g_src.dir, "%s/apps", g_card_dir());
        snprintf(g_src.ext, sizeof g_src.ext, ".orbapp");
        g_src.max_entries = 16;
    }
    return &g_src;
}
bool orb_files_path(const orb_file_src_t *src, const char *name, char *out, size_t outsz)
{
    if (!orb_sd_name_ok(name)) return false;
    snprintf(out, outsz, "%s/%s%s", src->dir, name, src->ext);
    return true;
}
int orb_files_walk(const orb_file_src_t *src, orb_file_each_fn cb, void *arg, int *counted)
{
    if (counted) *counted = 0;
    if (!g_mounted) return -1;
    DIR *d = opendir(src->dir);
    if (!d) return -1;
    int kept = 0;
    const size_t elen = strlen(src->ext);
    struct dirent *de;
    while ((de = readdir(d)) != NULL) {
        const size_t nlen = strlen(de->d_name);
        if (nlen <= elen || strcmp(de->d_name + nlen - elen, src->ext) != 0) continue;
        char name[ORB_FILES_MAX_NAME + 1];
        snprintf(name, sizeof name, "%.*s", (int)(nlen - elen), de->d_name);
        char path[512];
        snprintf(path, sizeof path, "%s/%s", src->dir, de->d_name);
        const int fd = open(path, O_RDONLY);
        if (fd < 0) continue;
        orb_file_rec_t rec;
        memset(&rec, 0, sizeof rec);
        strlcpy(rec.name, name, sizeof rec.name);
        struct stat st;
        rec.size = fstat(fd, &st) == 0 ? (uint32_t)st.st_size : 0;
        kept += cb(arg, &rec, fd) ? 1 : 0;
        close(fd);
    }
    closedir(d);
    return kept;
}

static const esp_partition_t g_part = { 0, 0xD0000, "apps" };
static const esp_partition_t *apps_partition(void) { return g_have_partition ? &g_part : NULL; }
static uint32_t slot_base(int slot) { return (uint32_t)slot * APPS_SLOT_STRIDE; }
static void read_slots(const esp_partition_t *p, const char *slug, orbapp_install_slots_t *sl)
{
    (void)p; (void)slug;
    memset(sl, 0, sizeof *sl);
    sl->existing_slot = -1;
    if (g_slots_full) {
        for (int i = 0; i < APPS_N_SLOTS; i++) sl->slot_used[i] = true;
        sl->installed_count = APPS_N_SLOTS;
    }
}
/* The copy is a temp-dir file standing in for the slot, so the copy really
 * reads the container through the lifted src_read path — and it asserts the
 * COPYING decision was already published, exactly where the ladder may claim it. */
static esp_err_t copy_prefix(const esp_partition_t *p, const void *s, const orbapp_hdr_t *h,
                             int slot, const char **why)
{
    (void)p; (void)slot;
#ifndef PRE_FIX
    /* "at most one decision per job": on the downgrade path CONFIRMING is the
     * decision that stands and the COPYING publish is the contract's no-op.
     * Either state, decided for this very job before this line, is the order. */
    if (!(s_ans_decided == s_ans_posted
          && (s_ans.state == ORB_APP_ANS_COPYING
              || s_ans.state == ORB_APP_ANS_CONFIRMING)))
        g_viol |= V_NO_COPYING_PUBLISH;
#endif
    const appsrc_t *src = s;
    uint8_t buf[1024];
    size_t want = h->geom_off + h->geom_size;
    if (h->code_size && (size_t)h->code_off + h->code_size > want) want = h->code_off + h->code_size;
    for (size_t off = 0; off < want; off += sizeof buf) {
        const size_t n = want - off < sizeof buf ? want - off : sizeof buf;
        if (src_read(src, off, buf, n) != (ssize_t)n) { *why = "the copy read short"; return ESP_ERR_INVALID_SIZE; }
    }
    g_erase_began = 1;
    g_copy_calls++;
    *why = NULL;
    return ESP_OK;
}
static esp_err_t verify_slot_geom(const esp_partition_t *p, const orbapp_hdr_t *h, int slot,
                                  const char **why) { (void)p; (void)h; (void)slot; *why = NULL; return ESP_OK; }
static esp_err_t write_slot_seal(const esp_partition_t *p, int slot, const orb_seal_t *seal,
                                 const char **why) { (void)p; (void)slot; (void)seal; *why = NULL; return ESP_OK; }
static esp_err_t write_slot_header(const esp_partition_t *p, int slot, const uint32_t *raw,
                                   const char **why)
{ (void)p; (void)slot; (void)raw; *why = NULL; g_header_live = 1; return ESP_OK; }

static orb_app_t g_row;
const orb_app_t *orb_app_find_slug(const char *slug)
{
    if (!g_row_slug[0] || strcmp(g_row_slug, slug)) return NULL;
    memset(&g_row, 0, sizeof g_row);
    g_row.slug = g_row_slug;
    g_row.installed = true;
    g_row.title = "Scripted";
    g_row.version = g_row_version;
    return &g_row;
}
bool orb_app_card_has(const char *slug) { return g_row_slug[0] && !strcmp(g_row_slug, slug); }
static int g_upsert_calls;
int orb_app_card_upsert(const orb_app_t *row) { (void)row; g_upsert_calls++; return 1; }
esp_err_t orb_svc_forget_row(int svc_id) { (void)svc_id; g_forget_calls++; return ESP_OK; }
/* v1.9.8: a new build into its own slot clears the slot's fault record (host_install_faults_test pins when) */
esp_err_t orb_svc_clear_faults(orb_app_t *a) { (void)a; return ESP_OK; }
void orb_sig_app_check(orb_sig_read_fn rd, void *ctx, size_t file_len,
                       const char *slug, const char *version,
                       const orb_trusted_key_t *keys, size_t nkeys, orb_sig_verdict_t *v)
{
    (void)rd; (void)ctx; (void)file_len; (void)slug; (void)version; (void)keys; (void)nkeys;
    g_sig_calls++;
    if (g_sig_delay_us) usleep((useconds_t)g_sig_delay_us);
    memset(v, 0, sizeof *v);
    v->result = (orb_sig_result_t)g_verdict;
    v->role = ORB_KEY_APP;
    if (g_verdict == ORB_SIG_DAMAGED) strlcpy(v->why, "the trailer lies", sizeof v->why);
    if (g_verdict == ORB_SIG_TAMPERED) strlcpy(v->why, "the bytes moved", sizeof v->why);
}
bool orb_sigstore_devmode(void) { return g_devmode != 0; }
void orb_sigstore_downlog(const char *kind, const char *from, const char *to)
{ (void)kind; (void)from; (void)to; g_downlog_calls++; }
/* F14: the probe answers what the glass holds; the ask under a held glass refuses at once,
 * exactly as the real one does, whatever the knob script says. */
bool orb_confirm_would_busy(void)
{   /* F19: an ask that is up IS a question on the glass, as orb_confirm_busy() says on the orb */
    pthread_mutex_lock(&g_hold_mu);
    const bool b = g_glass_held != 0 || g_asking != 0;
    pthread_mutex_unlock(&g_hold_mu);
    return b;
}
orb_confirm_t orb_confirm_ask(const char *title, const char *body, uint32_t timeout_ms)
{
    (void)title; (void)body; (void)timeout_ms;
    g_ask_calls++;
    if (g_glass_held) return ORB_CONFIRM_BUSY;
    pthread_mutex_lock(&g_hold_mu);
    g_asking = 1;
    pthread_cond_broadcast(&g_hold_cv);
    while (g_ask_hold) pthread_cond_wait(&g_hold_cv, &g_hold_mu);
    g_asking = 0;
    pthread_mutex_unlock(&g_hold_mu);
    pthread_t t;
    if (pthread_create(&t, NULL, card_probe, NULL) == 0) pthread_join(t, NULL);
    if (g_ask_mutate) ask_mutate();
#ifndef PRE_FIX
    if (!(s_ans_decided == s_ans_posted && s_ans.state == ORB_APP_ANS_CONFIRMING))
        g_viol |= V_NO_CONFIRM_PUBLISH;
#endif
    return (orb_confirm_t)g_confirm;
}
"""
HAR_POST_2 = r"""
#include <ctype.h>
/* ---- the sha the reader needs, the door's httpd surface, the pthread job
 * runner, the job tail's far side, the door's answer statics. ------------- */

/* ---- SHA-256 (vendored from host_app_upload_test.py's shim) ----------------
 * orbapp_check_header derives app_id from sha256(slug), so the reader needs
 * the real function. FIPS 180-4 in the plainly correct form — copy, pad,
# compress. */
static const uint32_t ans_sha_k[64] = {
        0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,0x3956c25bu,0x59f111f1u,0x923f82a4u,0xab1c5ed5u,
        0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,
        0xe49b69c1u,0xefbe4786u,0x0fc19dc6u,0x240ca1ccu,0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
        0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,0xc6e00bf3u,0xd5a79147u,0x06ca6351u,0x14292967u,
        0x27b70a85u,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,
        0xa2bfe8a1u,0xa81a664bu,0xc24b8b70u,0xc76c51a3u,0xd192e819u,0xd6990624u,0xf40e3585u,0x106aa070u,
        0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,0x391c0cb3u,0x4ed8aa4au,0x5b9cca4fu,0x682e6ff3u,
        0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u };

static void ans_sha_round(uint32_t *h, const uint8_t *blk)
{
#define ROR(x,n) (((x) >> (n)) | ((x) << (32 - (n))))
    uint32_t w[64];
    for (int t = 0; t < 16; t++)
        w[t] = ((uint32_t)blk[t*4] << 24) | ((uint32_t)blk[t*4+1] << 16)
             | ((uint32_t)blk[t*4+2] << 8) | (uint32_t)blk[t*4+3];
    for (int t = 16; t < 64; t++) {
        const uint32_t s0 = ROR(w[t-15],7) ^ ROR(w[t-15],18) ^ (w[t-15] >> 3);
        const uint32_t s1 = ROR(w[t-2],17) ^ ROR(w[t-2],19) ^ (w[t-2] >> 10);
        w[t] = w[t-16] + s0 + w[t-7] + s1;
    }
    uint32_t a=h[0],b=h[1],c=h[2],d=h[3],e=h[4],f=h[5],g=h[6],hh=h[7];
    for (int t = 0; t < 64; t++) {
        const uint32_t S1 = ROR(e,6) ^ ROR(e,11) ^ ROR(e,25);
        const uint32_t ch = (e & f) ^ ((~e) & g);
        const uint32_t t1 = hh + S1 + ch + ans_sha_k[t] + w[t];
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
    for (size_t i = 0; i < n; i += 64) ans_sha_round(h, p + i);
    free(p);
    for (int t = 0; t < 8; t++) {
        out[t*4] = (uint8_t)(h[t] >> 24); out[t*4+1] = (uint8_t)(h[t] >> 16);
        out[t*4+2] = (uint8_t)(h[t] >> 8); out[t*4+3] = (uint8_t)h[t];
    }
    return 0;
}

/* ---- the httpd surface h_apps_install calls, and q_param's reader --------- */
void httpd_resp_set_type(httpd_req_t *r, const char *t) { (void)r; snprintf(g_ctype, sizeof g_ctype, "%s", t); }
void httpd_resp_set_hdr(httpd_req_t *r, const char *k, const char *v) { (void)r; (void)k; (void)v; }
void httpd_resp_set_status(httpd_req_t *r, const char *s) { (void)r; snprintf(g_status, sizeof g_status, "%s", s); }
esp_err_t httpd_resp_sendstr(httpd_req_t *r, const char *s)
{
    (void)r;
    g_body_len = (int)strlen(s);
    snprintf(g_body, sizeof g_body, "%s", s);
    return ESP_OK;
}
static bool q_param(httpd_req_t *req, const char *key, char *out, size_t outsz)
{
    if (!out || !outsz) return false;
    out[0] = '\0';
    const char *q = req->query;
    if (!q) return false;
    const size_t klen = strlen(key);
    for (const char *seg = q; seg && *seg; ) {
        const char *amp = strchr(seg, '&');
        const char *eq = strchr(seg, '=');
        if (eq && (!amp || eq < amp) && (size_t)(eq - seg) == klen && !strncmp(seg, key, klen)) {
            size_t o = 0;
            for (const char *p = eq + 1; p < (amp ? amp : seg + strlen(seg)); p++) {
                char c = *p;
                if (c == '%') {
                    if (!isxdigit((unsigned char)p[1]) || !isxdigit((unsigned char)p[2])) return false;
                    char hx[3] = { p[1], p[2], 0 };
                    c = (char)strtol(hx, NULL, 16);
                    p += 2;
                }
                if (c == '\0' || o + 1 >= outsz) return false;
                out[o++] = c;
            }
            out[o] = '\0';
            return true;
        }
        seg = amp ? amp + 1 : NULL;
    }
    return false;
}

/* ---- orb_jobs: the copy-and-run-pthread runner, and the reboot door ------ */
typedef struct { orb_job_fn fn; void *arg; } ans_job_t;
static volatile int g_jobs_live;
static void *ans_job_thunk(void *p)
{
    ans_job_t *j = p;
    j->fn(j->arg);
    free(j->arg); free(j);
    g_jobs_live--;
    return NULL;
}
static int g_jobs_gate;   /* F19: orb_jobs' one-job rule (s_busy), for the cases that need it */
esp_err_t orb_jobs_post(orb_job_fn fn, void *arg, size_t arglen)
{
    pthread_t th;
    if (g_jobs_gate && __atomic_load_n(&g_jobs_live, __ATOMIC_SEQ_CST) > 0)
        return ESP_ERR_INVALID_STATE;     /* the real worker's "if (s_busy)" */
    ans_job_t *j = malloc(sizeof *j);
    if (!j) return ESP_ERR_NO_MEM;
    j->arg = malloc(arglen ? arglen : 1);
    if (!j->arg) { free(j); return ESP_ERR_NO_MEM; }
    memcpy(j->arg, arg, arglen);
    j->fn = fn;
    g_jobs_live++;
    if (pthread_create(&th, NULL, ans_job_thunk, j) != 0) {
        g_jobs_live--; free(j->arg); free(j); return ESP_ERR_NO_MEM;
    }
    pthread_detach(th);
    return ESP_OK;
}
static void ans_wait_jobs(void) { while (g_jobs_live) usleep(2000); }
esp_err_t orb_jobs_reboot_soon(const char *why)
{
    g_reboot_calls++;
    snprintf(g_reboot_reason, sizeof g_reboot_reason, "%s", why ? why : "");
    return ESP_OK;
}

/* ---- the job tail's far side: landing, the owe list, the chunk ----------- */
#define APPS_CHUNK_BYTES 4096
static bool land_post(const char *slug) { (void)slug; g_land_calls++; return g_land_ret != 0; }
static void owe(const char *stem) { (void)stem; g_owe_calls++; s_n_owed++; }
static esp_err_t ensure_chunk(void)
{
    if (!s_chunk) { s_chunk = malloc(APPS_CHUNK_BYTES); if (s_chunk) s_chunk_bytes = APPS_CHUNK_BYTES; }
    return s_chunk ? ESP_OK : ESP_ERR_NO_MEM;
}
/* F8 (i6-f8) made install_close free the read buffer; the host twin of orb_app_install.c's
 * chunk_release, with malloc/free standing in for heap_caps_malloc/heap_caps_free. */
static void chunk_release(void)
{
    free(s_chunk);
    s_chunk = NULL;
    s_chunk_bytes = 0;
}

/* ---- orb_jobs: the copy-and-run-pthread runner, and the reboot door ------ */
"""

# ---- the command driver: the other side of the pipe is the Python battery ----
DRIVER = r"""
/* =============================== driver ===================================== */
static const char *pct(const char *s)   /* three rotating buffers: one printf may
                                          * carry up to three calls, in any order */
{
    static char pool[3][4096];
    static int turn;
    char *out = pool[(turn = (turn + 1) % 3)];
    size_t j = 0;
    for (const char *p = s ? s : ""; *p && j < sizeof pool[0] - 4; p++) {
        const unsigned char c = (unsigned char)*p;
        if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9')
            || c == ' ' || c == ':' || c == '-' || c == '.' || c == ',' || c == ';'
            || c == '!' || c == '?' || c == '(' || c == ')' || c == '{' || c == '}'
            || c == '[' || c == ']' || c == '/' || c == '=' || c == '+' || c == '_')
            out[j++] = (char)c;
        else j += (size_t)sprintf(out + j, "%%%02X", c);
    }
    out[j] = '\0';
    return out;
}
static void set_var(const char *key, const char *val)
{
    const long iv = strtol(val, NULL, 10);
#define SETK(k) if (!strcmp(key, k)) 
    SETK("verdict") g_verdict = (int)iv;
    else SETK("devmode") g_devmode = (int)iv;
    else SETK("confirm") g_confirm = (int)iv;
    else SETK("glass_held") g_glass_held = (int)iv;
    else SETK("ask_mutate") g_ask_mutate = (int)iv;
    else SETK("jobs_gate") g_jobs_gate = (int)iv;
    else SETK("ask_hold") {
        pthread_mutex_lock(&g_hold_mu);
        g_ask_hold = (int)iv;
        pthread_cond_broadcast(&g_hold_cv);
        pthread_mutex_unlock(&g_hold_mu);
    }
    else SETK("have_partition") g_have_partition = (int)iv;
    else SETK("mounted") g_mounted = (int)iv;
    else SETK("slots_full") g_slots_full = (int)iv;
    else SETK("sig_delay_us") g_sig_delay_us = iv;
    else SETK("land_ret") g_land_ret = (int)iv;
    else SETK("row") snprintf(g_row_slug, sizeof g_row_slug, "%s", val[0] == '-' ? "" : val);
    else SETK("rowver") snprintf(g_row_version, sizeof g_row_version, "%s", val[0] == '-' ? "" : val);
    else { fprintf(stderr, "unknown SET %s\n", key); return; }
#undef SETK
}
int main(void)
{
    if (!getenv("ANS_CARD_DIR")) { fprintf(stderr, "ANS_CARD_DIR unset\n"); return 2; }
    printf("READY\n"); fflush(stdout);
    char line[8192];
    while (fgets(line, sizeof line, stdin)) {
        line[strcspn(line, "\n")] = '\0';
        char *verb = strtok(line, " ");
        char *rest = strtok(NULL, "");
        if (!verb) continue;
        if (!strcmp(verb, "QUIT")) break;
        if (!strcmp(verb, "SET")) {
            char *sp = rest ? strchr(rest, ' ') : NULL;
            if (!sp) { printf("SET -\n"); fflush(stdout); continue; }
            *sp = '\0';
            set_var(rest, sp + 1);
            printf("SET ok\n"); fflush(stdout);
        } else if (!strcmp(verb, "DOOR")) {
            httpd_req_t req; memset(&req, 0, sizeof req);
            req.query = rest && rest[0] ? rest : "";
            memset(g_status, 0, sizeof g_status);
            memset(g_body, 0, sizeof g_body);
            g_body_len = -1;
            h_apps_install(&req);
            if (!g_status[0])   /* an unset status line is 200 to the real httpd */
                snprintf(g_status, sizeof g_status, "200 OK");
            printf("DOOR\t%s\t%d\t%s\n", g_status, g_body_len, pct(g_body));
            fflush(stdout);
        } else if (!strcmp(verb, "MENU")) {
            char w[128] = "";
            const esp_err_t e = orb_app_install(rest, w, sizeof w);
            printf("MENU\t%d\t%s\n", (int)e, pct(w));
            fflush(stdout);
        } else if (!strcmp(verb, "TRY")) {
#ifdef PRE_FIX
            printf("TRY\t%s\t%s\t%s\n", pct(orb_app_install_try_stem()),
                   pct(orb_app_install_try_why()), pct(""));
#else
            printf("TRY\t%s\t%s\t%s\n", pct(orb_app_install_try_stem()),
                   pct(orb_app_install_try_why()), pct(orb_app_install_try_error()));
#endif
            fflush(stdout);
        } else if (!strcmp(verb, "ASKS")) {
            printf("ASKS %d %d %d\n", g_ask_calls, g_ask_card_free, g_ask_card_held); fflush(stdout);
        } else if (!strcmp(verb, "ASKING")) {   /* F19: until the held ask is on the glass */
            pthread_mutex_lock(&g_hold_mu);
            struct timespec until;
            clock_gettime(CLOCK_REALTIME, &until);
            until.tv_sec += 5;
            int rc = 0;
            while (!g_asking && rc == 0) rc = pthread_cond_timedwait(&g_hold_cv, &g_hold_mu, &until);
            const int up = g_asking;
            pthread_mutex_unlock(&g_hold_mu);
            printf("ASKING %d\n", up); fflush(stdout);
        } else if (!strcmp(verb, "WAIT")) {
            ans_wait_jobs();
            printf("WAIT 0\n"); fflush(stdout);
        } else if (!strcmp(verb, "CLRVIOL")) {
            g_viol = 0;
            printf("CLRVIOL 0\n"); fflush(stdout);
        } else if (!strcmp(verb, "FLUSHANS")) {
#ifdef PRE_FIX
            printf("FLUSHANS 0\n");
#else
            s_ans_posted = 0; s_ans_decided = 0; s_ans_job = 0;
            memset(&s_ans, 0, sizeof s_ans);
            s_ans_kind[0] = '\0'; s_ans_http = 0;
            printf("FLUSHANS 0\n");
#endif
            fflush(stdout);
        } else if (!strcmp(verb, "SHOW")) {
#ifdef PRE_FIX
            const int decided = 0, posted = 0, state = 0;
#else
            const int decided = (int)s_ans_decided, posted = (int)s_ans_posted,
                      state = (int)s_ans.state;
#endif
            printf("SHOW\t%s\t%s\t%d\t%d\t%d\t%d\t%d\t%d\t%d\t%d\t%d\t%d\t%d\t%d\t%d\t%d\t%d\t%d\t%d\t%s\n",
                   g_status, pct(g_body), g_sig_calls, g_erase_began, g_copy_calls, g_viol,
                   g_lock_net, g_lock_max, (int)g_heap_live,
                   decided, posted, state, g_header_live, g_forget_calls,
                   g_upsert_calls, g_downlog_calls, g_land_calls, g_owe_calls,
                   g_reboot_calls, pct(g_reboot_reason));
            fflush(stdout);
        } else { fprintf(stderr, "unknown verb %s\n", verb); }
    }
    printf("BYE\n"); fflush(stdout);
    return 0;
}
"""

# ---- the lift: the shipping text, cut out verbatim, dying by name ------------
WAIT_MS = 300          # the test-sized bound the lifted header's define is rewritten to

def brace_fn(text, sig, where):
    """The function whose definition starts at signature `sig`, braces matched."""
    try:
        i = text.index(sig)
    except ValueError:
        raise SystemExit("lift died by name: %r not in %s" % (sig, where))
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

def rx(text, pat, where):
    m = re.search(pat, text, re.S)
    if not m:
        raise SystemExit("lift died by name: /%s/ not in %s" % (pat, where))
    return m.group(0)

LIFT_FNS = ("static ssize_t rd_at(",
            # M1f's card layer, where the tree has it (its statics are lifted beside it)
            "M1F?static const uint8_t *card_key(", "M1F?static int enc_fd_read(",
            "M1F?static const char *src_card_attach(", "M1F?static void src_card_detach(",
            "static ssize_t src_read(", "static size_t src_len(",
            "static int sig_src_read(", "static esp_err_t install_failed(",
            "bool install_decide(", "F13?bool install_new_build(",   # v1.9.8, where the tree has it
            "static const char *read_and_check_header(",
            "static const char *verify_payload(", "static bool resolve_entry(",
            "static void install_close(", "F13?static esp_err_t src_digest(", "M1F?static void seal_card_file(",
            "F13?static void card_park(", "F13?static const char *card_resume(",
            "static esp_err_t sig_gate(",
            "static void app_confirm_words(", "static int open_verified_stem(",
            "static esp_err_t install_ladder(", "static esp_err_t install_from_stem(",
            "esp_err_t orb_app_install(", "static void install_job(",
            "esp_err_t orb_app_install_post(")

def lift(root):
    """(lifted C text, pre-fix flag) for root=another checkout of this repo.
    Order: typedefs, the try_* machinery, the answer block, the pipeline, the
    door. A pre-fix tree has no answer block: the lift still succeeds, the
    battery then fails case 1 on behaviour — which is the finding."""
    ipath = os.path.join(root, "main", "app", "orb_app_install.c")
    npath = os.path.join(root, "main", "net", "orb_net.c")
    hpath = os.path.join(root, "main", "app", "orb_app_install.h")
    ic = open(ipath, encoding="utf-8").read()
    nc = open(npath, encoding="utf-8").read()
    ih = open(hpath, encoding="utf-8").read()
    pre = "ANSWER-HDR-BEGIN" not in ih
    if not pre:                                   # the contract's marker pair must stand
        rx(ih, r"==ANSWER-HDR-BEGIN==.*==ANSWER-HDR-END==", hpath)
    out = ["#undef ORB_APP_ANSWER_WAIT_MS\n" if not pre else "",
           "#define ORB_APP_ANSWER_WAIT_MS %d\n" % WAIT_MS,
           rx(ic, r"#define APPS_STR_WORST [^\n]*\n#define APPS_NUM_WORST [^\n]*\n", ipath),
           rx(ic, r"typedef struct \{[^{}]*\} appsrc_t;", ipath) + "\n",
           rx(ic, r"typedef struct \{[^{}]*\} resolve_t;", ipath) + "\n",
           rx(ic, r"typedef struct \{ char stem[^{}]*\} install_req_t;", ipath) + "\n"]
    t0 = ic.index("\nstatic char s_try_stem[ORB_SD_NAME_MAX + 1];")
    tn = brace_fn(ic, "static void try_note(", ipath)
    end = ic.index(tn) + len(tn)
    if not pre:
        tc = brace_fn(ic, "static void try_code_note(", ipath)
        end = ic.index(tc) + len(tc)
    out.append(ic[t0:end] + "\n")
    if not pre:
        out.append(rx(ic, r"/\* ==ANSWER-BEGIN==.*==ANSWER-END== \*/", ipath) + "\n")
    if "static orb_enc_reader_t           s_enc_rd;" in ic:   # M1f: the card layer's statics
        out.append(rx(ic, r"EXT_RAM_BSS_ATTR static orb_enc_t s_enc;.*?static bool +s_korb_ok;", ipath) + "\n")
        out.append("static bool s_last_paid;\n")
    for sig in LIFT_FNS:
        if sig.startswith(("F13?", "M1F?")):  # F13's and M1f's helpers: lifted where the tree has them
            sig = sig[4:]
            if sig not in ic:
                continue
        out.append(brace_fn(ic, sig, ipath) + "\n")
    out.append(brace_fn(nc, "static esp_err_t h_apps_install(", npath) + "\n")
    return "".join(out), pre

# ---- mutants: planted defects, each anchored to one unique lifted line -------
class StaleAnchor(Exception):
    """A mutant's anchor no longer names exactly one lifted line. Not a SystemExit on
    purpose: the loop counts a harness that cannot stand a defect as a catch, and a
    stale anchor plants no defect at all, so it must fail the run instead."""


def _hit_once(lines, marker):
    hits = [i for i, l in enumerate(lines) if marker in l]
    if len(hits) != 1:
        raise StaleAnchor("mutant anchor %r hit %d lines (the lift moved?)" % (marker, len(hits)))
    return hits[0]

def mut_drop(marker):
    def f(t):
        ls = t.split("\n")
        ls.pop(_hit_once(ls, marker))
        return "\n".join(ls)
    return f

def mut_line(marker, repl):
    def f(t):
        ls = t.split("\n")
        ls[_hit_once(ls, marker)] = repl
        return "\n".join(ls)
    return f

def mut_publish_after_copy(t):
    ls = t.split("\n")
    i = _hit_once(ls, "ans_publish(ORB_APP_ANS_COPYING")
    line = ls.pop(i)
    j = _hit_once(ls, "copy_prefix(p, src, h")
    ls.insert(j + 1, line)
    return "\n".join(ls)

# (name, mutation, the case that must turn red)
MUTANTS = [
    ("no-copying",         mut_drop("ans_publish(ORB_APP_ANS_COPYING"), "case2"),
    ("no-signature-kind",  mut_drop('ans_refuse("signature", 403)'),    "case1"),
    ("no-escape",          mut_line("""if (c == '"'""",
                                    '        if (0) { }'),               "case9"),
    ("publish-after-copy", mut_publish_after_copy,                       "case2"),
    ("try-error-never",    mut_line("try_code_note((e == ESP_OK)",
                                    "    try_code_note(NULL);"),         "case1"),
    ("no-confirming",      mut_drop("ans_publish_confirming(installed_v, h->version);"), "case5"),
    ("no-busy-probe",      mut_line("if (orb_confirm_would_busy()) {",
                                    "        if (0) {"),                 "case13"),
    ("no-f19-glass",       mut_line("if (on_glass) {", "        if (on_glass && 0) {"), "case15"),
    ("ask-under-lock",     mut_drop("if (park) card_park(src);"),        "case14"),
    ("no-length-check",    mut_drop('if (src_len(s) != len0) return "its length changed";'), "case14"),
    ("no-digest-check",    mut_line('if (memcmp(dig, dig0, sizeof dig) != 0) return "its bytes changed";',
                                    "    (void)dig0;"),                  "case14"),
    ("no-row-recheck",     mut_line('moved = "the installed app changed";',
                                    "                (void)now;"),       "case14"),
]

# ---- the harness: one build of the lifted door plus the command pipe ----------
class Harness:
    def __init__(self, root, work, lifted, pre, tag):
        w = tempfile.mkdtemp(dir=work)
        self.card = os.path.join(w, "card")
        self.apps = os.path.join(self.card, "apps")
        os.makedirs(self.apps)
        self.bodies = []
        shim = os.path.join(w, "shim")
        os.makedirs(os.path.join(shim, "mbedtls"))
        os.makedirs(os.path.join(shim, "freertos"))
        for rel, txt in (("esp_err.h", SHIM_ESP_ERR), ("esp_heap_caps.h", SHIM_HEAP),
                         ("esp_log.h", SHIM_LOG), ("esp_rom_crc.h", SHIM_CRC),
                         ("esp_tls_mem.h", SHIM_TLSMEM), ("orb_tls_mem.h", SHIM_TLSMEM),
                         ("freertos/FreeRTOS.h", SHIM_FREERTOS),
                         ("freertos/task.h", SHIM_FREERTOS),
                         (os.path.join("mbedtls", "sha256.h"), SHIM_SHA)):
            open(os.path.join(shim, rel), "w", encoding="utf-8").write(txt)
        cpath = os.path.join(w, "answer_harness.c")
        open(cpath, "w", encoding="utf-8").write(HAR_PRE + lifted + HAR_POST + HAR_POST_2 + DRIVER)
        argv = ["gcc", "-std=gnu11", "-D_GNU_SOURCE", "-O1", "-g",
                "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                "-Wall", "-Wextra", "-Wno-unused-function", "-Werror", "-pthread"]
        if pre:
            argv.append("-DPRE_FIX")
        argv += ["-I", shim, "-I", w,
                 "-I", os.path.join(root, "main"),
                 "-I", os.path.join(root, "main", "assets"),
                 "-I", os.path.join(root, "assets"),
                 "-I", os.path.join(root, "main", "art"),
                 "-I", os.path.join(root, "main", "sign"),
                 "-o", os.path.join(w, "harness"), cpath,
                 os.path.join(root, "main", "app", "orb_app_manifest.c"),
                 os.path.join(root, "main", "assets", "orb_assets.c"),
                 os.path.join(root, "main", "sign", "orb_version.c")]
        r = subprocess.run(argv, capture_output=True, text=True)
        if r.returncode:
            raise SystemExit("harness build failed (" + tag + "):" + NL + r.stderr[-6000:])
        self.logf = open(os.path.join(w, "harness.log"), "w")
        self.proc = subprocess.Popen([os.path.join(w, "harness")], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=self.logf,
                                     text=True, bufsize=1,
                                     env=dict(os.environ, ANS_CARD_DIR=self.card))
        ready = self.proc.stdout.readline()
        if ready.strip() != "READY":
            raise SystemExit("harness died at start (" + tag + "): " + repr(ready))

    def cmd(self, line):
        if self.proc.poll() is not None:
            raise SystemExit("harness is gone (ASan/UBSan died? see harness.log)")
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()
        out = self.proc.stdout.readline()
        if out == "":
            raise SystemExit("harness pipe closed mid-run")
        return out.rstrip("\n")

    def setv(self, k, v):
        assert self.cmd("SET %s %s" % (k, v)).startswith("SET ok")

    def defaults(self):
        for k, v in (("verdict", "1"), ("devmode", "0"), ("confirm", "1"),
                     ("have_partition", "1"), ("mounted", "1"), ("slots_full", "0"),
                     ("sig_delay_us", "0"), ("land_ret", "1"), ("row", "-"), ("rowver", "-"),
                     ("glass_held", "0"), ("ask_mutate", "0"), ("ask_hold", "0"),
                     ("jobs_gate", "0")):
            self.setv(k, v)
        self.cmd("CLRVIOL")
        self.cmd("WAIT")

    def door(self, q):
        r = self.cmd("DOOR " + q)
        _, status, blen, body = r.split("\t")
        body = unquote(body)
        self.bodies.append(body)
        return status, int(blen), body

    def asks(self):
        return int(self.cmd("ASKS").split()[1])

    def ask_card(self):
        """(free, held): what the httpd-side card probes met during the asks so far."""
        p = self.cmd("ASKS").split()
        return int(p[2]), int(p[3])

    def tryv(self):
        r = self.cmd("TRY")
        _, a, b, c = r.split("\t")
        return unquote(a), unquote(b), unquote(c)

    def show(self):
        r = self.cmd("SHOW")
        p = r.split("\t")
        keys = ("status body sig erase copy viol locks lockmax heap decided posted state "
                "hdr forget upsert downlog land owe reboot rebootwhy").split()
        d = dict(zip(keys, p[1:]))
        for k in keys[2:-1]:
            d[k] = int(d[k])
        d["body"], d["rebootwhy"] = unquote(d["body"]), unquote(d["rebootwhy"])
        return d

    def stop(self):
        try:
            self.cmd("QUIT")
        except SystemExit:
            pass
        self.proc.wait(timeout=30)
        rc = self.proc.returncode
        self.logf.close()
        return rc

# ---- the battery ----------------------------------------------------------------
BUSY_SENT = "another question is on the orb's glass; try again"
MOVED_SENT = ("the app changed while the orb was asking; nothing was installed — "
              "install it again")
K1_SENT = ("this app is not signed by a key this orb trusts; "
           "turn on developer mode in Settings to install it")
GEOM = bytes((i * 7 + 3) & 0xFF for i in range(128))

def fixtures(h):
    orbapp.write_container(os.path.join(h.apps, "ansplain.orbapp"), "ansplain",
                           "Plain App", geometry=GEOM, version="v1.0.0")
    orbapp.write_container(os.path.join(h.apps, "anstitle.orbapp"), "anstitle",
                           'x"y\\z\x01w', geometry=GEOM, version="v1.0.0")
    flip = os.path.join(h.apps, "ansflip.orbapp")
    orbapp.write_container(flip, "ansflip", "Flip Me", geometry=GEOM, version="v1.0.0")
    data = bytearray(open(flip, "rb").read())
    i = data.find(GEOM)
    assert i >= 0, "the geometry payload is not where the writer said"
    data[i] ^= 0xFF
    open(flip, "wb").write(bytes(data))
    open(os.path.join(h.apps, "broken.orbapp"), "wb").write(bytes(range(256)) * 2)

class Battery:
    def __init__(self):
        self.results = []
    def check(self, name, ok, detail=""):
        self.results.append((name, bool(ok)))
        print(("PASS " if ok else "FAIL ") + name + ("" if ok else " — " + str(detail)))
        sys.stdout.flush()
    def jcheck(self, name, status, want_status, body, want):
        """status + a body that must parse and carry exactly the wanted keys."""
        try:
            j = json.loads(body)
        except Exception as e:
            self.check(name, False, "body is not JSON (%s): %r" % (e, body[:160]))
            return None
        bad = {k: (j.get(k), v) for k, v in want.items() if j.get(k) != v}
        self.check(name, status == want_status and not bad,
                   "status %s want %s; fields %s" % (status, want_status, bad) if (status != want_status or bad) else "")
        return j
    def failed(self):
        return {name.split()[0] for name, ok in self.results if not ok}
    def nfailed(self):
        return sum(1 for _, ok in self.results if not ok)

    def run(self, h, pre):
        d = lambda a, k: h.show()[k] - a[k]
        if pre:   # the pre-fix tree: the door answers a constant 200 — case 1 IS the finding
            h.defaults()
            s0 = h.show()
            st, n, b = h.door("id=ansplain")
            h.cmd("WAIT")
            self.jcheck("case1 unsigned-refusal-answers-403", st, "403 Forbidden", b,
                        {"state": "installing"})
            self._tail(h, s0)
            return
        # ---- 1: unsigned, developer mode off: the refusal arrives in the reply
        h.defaults(); s0 = h.show()
        st, n, b = h.door("id=ansplain")
        h.cmd("WAIT")
        j = self.jcheck("case1 unsigned-refusal-answers-403", st, "403 Forbidden", b,
                        {"error": "signature", "stem": "ansplain", "verdict": "unsigned",
                         "detail": K1_SENT})
        stem, why, err = h.tryv()
        self.check("case1 try-trio-set",
                   (stem, why, err) == ("ansplain", K1_SENT, "signature"),
                   repr((stem, why, err)))
        self.check("case1 refused-before-anything",
                   d(s0, "copy") == 0 and d(s0, "sig") == 1 and h.show()["viol"] == 0,
                   h.show())
        h.heap_base = h.show()["heap"]
        # ---- 2: developer mode on: checked:true, and the copy began AFTER the publish
        h.defaults(); h.setv("devmode", "1"); h.setv("sig_delay_us", "150000")
        s0 = h.show()
        st, n, b = h.door("id=ansplain")
        h.cmd("WAIT")
        self.jcheck("case2 devmode-answers-checked-true", st, "200 OK", b,
                    {"state": "installing", "stem": "ansplain", "checked": True})
        s1 = h.show()
        self.check("case2 copy-followed-decision",
                   s1["erase"] - s0["erase"] == 1 and s1["hdr"] - s0["hdr"] == 1
                   and s1["upsert"] - s0["upsert"] == 1 and s1["viol"] == 0,
                   s1)
        stem, why, err = h.tryv()
        self.check("case2 success-clears-the-note",
                   stem == "ansplain" and why == "" and err == "", repr((stem, why, err)))
        # ---- 3: damaged and tampered verdicts name themselves
        for verdict, word, frag in ((3, "damaged", "signature block is damaged: the trailer lies"),
                                    (4, "tampered", "signature does not match it: the bytes moved")):
            h.defaults(); h.setv("verdict", str(verdict)); s0 = h.show()
            st, n, b = h.door("id=ansplain")
            h.cmd("WAIT")
            j = self.jcheck("case3 %s-verdict-403" % word, st, "403 Forbidden", b,
                            {"error": "signature", "verdict": word})
            self.check("case3 %s-sentence" % word, j and frag in (j.get("detail") or ""),
                       repr(j and j.get("detail")))
            self.check("case3 %s-no-copy" % word, d(s0, "copy") == 0, s0)
        # ---- 4: the same version is refused BEFORE the signature check runs
        h.defaults(); h.setv("verdict", "0"); h.setv("row", "ansplain"); h.setv("rowver", "v1.0.0")
        s0 = h.show()
        st, n, b = h.door("id=ansplain")
        h.cmd("WAIT")
        self.jcheck("case4 same-version-409", st, "409 Conflict", b,
                    {"error": "same_version", "stem": "ansplain", "version": "v1.0.0",
                     "detail": "Plain App v1.0.0 is already installed"})
        stem, why, err = h.tryv()
        self.check("case4 checked-before-the-sig",
                   d(s0, "sig") == 0 and err == "same_version" and d(s0, "copy") == 0,
                   h.show())
        # ---- 5: the downgrade asks; the door answers confirming, the knob decides
        h.setv("rowver", "v9.9.9"); h.setv("confirm", "2"); s0 = h.show()
        st, n, b = h.door("id=ansplain")
        h.cmd("WAIT")
        self.jcheck("case5 downgrade-answers-confirming", st, "200 OK", b,
                    {"state": "confirming", "stem": "ansplain",
                     "from": "v9.9.9", "to": "v1.0.0"})
        stem, why, err = h.tryv()
        self.check("case5 declined-lands-in-try",
                   err == "downgrade_not_confirmed" and d(s0, "copy") == 0
                   and h.show()["viol"] == 0, (err, s0))
        h.setv("confirm", "1"); s0 = h.show()
        st, n, b = h.door("id=ansplain")
        h.cmd("WAIT")
        self.jcheck("case5 accepted-answers-confirming", st, "200 OK", b,
                    {"state": "confirming"})
        s1 = h.show()
        self.check("case5 accepted-copy-began",
                   s1["copy"] - s0["copy"] == 1 and s1["viol"] == 0, s1)
        # ---- 6: the card-side and partition-side refusals
        h.defaults(); s0 = h.show()
        st, n, b = h.door("id=nosuchapp")
        self.jcheck("case6 no-such-stem-404", st, "404 Not Found", b,
                    {"error": "not_found", "detail": "no such app on the card"})
        h.setv("mounted", "0")
        st, n, b = h.door("id=ansplain")
        self.jcheck("case6 unmounted-404", st, "404 Not Found", b,
                    {"error": "not_found", "detail": "no card in the socket"})
        h.setv("mounted", "1"); h.setv("have_partition", "0")
        st, n, b = h.door("id=ansplain")
        self.jcheck("case6 no-app-storage-503", st, "503 Service Unavailable", b,
                    {"error": "no_app_storage", "detail": "this board has no app storage"})
        h.setv("have_partition", "1")
        st, n, b = h.door("id=ansflip")
        self.jcheck("case6 bad-geometry-crc-422", st, "422 Unprocessable Entity", b,
                    {"error": "bad_file"})
        self.check("case6 geometry-sentence", "geometry does not match" in json.loads(b).get("detail", ""), b[:120])
        st, n, b = h.door("id=broken")
        self.jcheck("case6 bad-reader-422", st, "422 Unprocessable Entity", b,
                    {"error": "bad_file"})
        self.check("case6 reader-sentence", "failed the app reader" in json.loads(b).get("detail", ""), b[:120])
        h.cmd("WAIT")
        self.check("case6 nothing-erased", d(s0, "erase") == 0, s0)
        # ---- 7: a full dial answers 507 with the cap in its sentence
        h.defaults(); h.setv("verdict", "0"); h.setv("slots_full", "1"); s0 = h.show()
        st, n, b = h.door("id=ansplain")
        h.cmd("WAIT")
        j = self.jcheck("case7 full-dial-507", st, "507 Insufficient Storage", b,
                        {"error": "no_room"})
        self.check("case7 cap-sentence", j and "the dial already holds 8 apps" in (j.get("detail") or ""), b[:120])
        self.check("case7 no-erase", d(s0, "erase") == 0, s0)
        # ---- 8: a job slower than the bound answers checked:false; the refusal is not lost
        h.defaults(); h.setv("sig_delay_us", "500000"); s0 = h.show()
        st, n, b = h.door("id=ansplain")
        self.jcheck("case8 slow-job-answers-unchecked", st, "200 OK", b,
                    {"state": "installing", "stem": "ansplain", "checked": False})
        h.cmd("WAIT")
        stem, why, err = h.tryv()
        self.check("case8 late-refusal-in-try",
                   (stem, why, err) == ("ansplain", K1_SENT, "signature"), repr((stem, why, err)))
        self.check("case8 published-after-the-bound", h.show()["decided"] == s0["decided"] + 1,
                   h.show())
        # ---- 9: a title with ", \ and a control byte survives the reply
        h.defaults(); h.setv("verdict", "0"); h.setv("row", "anstitle"); h.setv("rowver", "v1.0.0")
        st, n, b = h.door("id=anstitle")
        h.cmd("WAIT")
        try:
            j = json.loads(b)
        except Exception as e:
            j = None
            self.check("case9 quote-backslash-title-parses", False, "%s: %r" % (e, b[:200]))
        want_detail = 'x"y\\z?w v1.0.0 is already installed'   # the escaper's ? for \\x01
        self.check("case9 quote-backslash-title-parses",
                   j is not None and status_is(st, "409") and j.get("error") == "same_version"
                   and j.get("detail") == want_detail and j.get("version") == "v1.0.0",
                   repr(b[:220]))
        stem, why, err = h.tryv()
        self.check("case9 detail-is-try-why",
                   j is not None and j.get("detail") == why.replace("\x01", "?"),
                   repr((j and j.get("detail"), why)))
        # ---- 10: the menu front stays exactly as it was: no answer, no seq
        h.defaults(); h.cmd("FLUSHANS")
        r = h.cmd("MENU ansplain")
        rc, w = int(r.split("\t")[1]), unquote(r.split("\t")[2])
        self.check("case10 menu-front-refuses-as-ever", rc != 0 and "not signed" in w, r)
        s = h.show()
        self.check("case10 menu-front-publishes-nothing",
                   s["decided"] == 0 and s["posted"] == 0 and s["state"] == 0, s)
        # ---- 11: two posts in a row; the second never wears the first's answer
        st, n, b = h.door("id=ansplain")                      # refused, fast
        self.jcheck("case11 first-reply-own-403", st, "403 Forbidden", b,
                    {"error": "signature"})
        s = h.show()
        self.check("case11 first-reply-consumed", s["decided"] == s["posted"] == s0["decided"] + 1
                   if False else s["decided"] == s["posted"] and s["posted"] == 1, s)
        h.setv("verdict", "0"); h.setv("sig_delay_us", "500000")   # slow and sure to pass
        st, n, b = h.door("id=ansplain")
        self.jcheck("case11 second-reply-is-its-own", st, "200 OK", b,
                    {"state": "installing", "checked": False})   # a stale copy would say 403
        h.cmd("WAIT")
        s = h.show()
        self.check("case11 late-decision-counted", s["decided"] == 2 and s["copy"] > 0, s)
        h.setv("sig_delay_us", "0")
        # ---- 13 (F14): another card holds the glass. The downgrade's reply is the refusal —
        # 409 confirm_busy, the OTA door's word — never a confirming no card follows; the knob
        # is not asked and nothing is copied. The signature still ran first (the ladder order).
        h.defaults(); h.setv("verdict", "0"); h.setv("row", "ansplain"); h.setv("rowver", "v9.9.9")
        h.setv("glass_held", "1"); s0 = h.show(); a0 = h.asks()
        st, n, b = h.door("id=ansplain")
        h.cmd("WAIT")
        self.jcheck("case13 glass-held-answers-409-confirm-busy", st, "409 Conflict", b,
                    {"error": "confirm_busy", "stem": "ansplain", "detail": BUSY_SENT})
        stem, why, err = h.tryv()
        self.check("case13 glass-held-try-trio",
                   (stem, why, err) == ("ansplain", BUSY_SENT, "confirm_busy"), repr((stem, why, err)))
        self.check("case13 glass-held-no-ask-no-copy",
                   h.asks() == a0 and d(s0, "copy") == 0 and d(s0, "erase") == 0
                   and d(s0, "sig") == 1 and h.show()["viol"] == 0, (h.asks() - a0, h.show()))
        # an upgrade under the same card asks nothing, so the probe never refuses it
        h.setv("rowver", "v0.0.1"); s0 = h.show(); a0 = h.asks()
        st, n, b = h.door("id=ansplain")
        h.cmd("WAIT")
        self.jcheck("case13 glass-held-upgrade-still-installs", st, "200 OK", b,
                    {"state": "installing", "checked": True})
        self.check("case13 glass-held-upgrade-no-ask", h.asks() == a0 and d(s0, "copy") == 1,
                   (h.asks() - a0, h.show()))
        # the accepted race: the glass was free at the probe and a card beat the ask. The
        # reply already said confirming; the late refusal still lands as confirm_busy.
        h.setv("rowver", "v9.9.9"); h.setv("glass_held", "0"); h.setv("confirm", "4")
        s0 = h.show(); a0 = h.asks()
        st, n, b = h.door("id=ansplain")
        h.cmd("WAIT")
        self.jcheck("case13 race-answers-confirming", st, "200 OK", b,
                    {"state": "confirming", "from": "v9.9.9", "to": "v1.0.0"})
        stem, why, err = h.tryv()
        self.check("case13 race-lands-confirm-busy-in-try",
                   (why, err) == (BUSY_SENT, "confirm_busy") and h.asks() == a0 + 1
                   and d(s0, "copy") == 0, repr((why, err, h.asks() - a0)))
        h.setv("confirm", "1")
        # ---- 14 (F13): the card is free while the knob is asked, and what the second hold
        # finds is checked before the copy. Each run: an older ansplain over v9.9.9, signed.
        def older(confirm, mutate):
            orbapp.write_container(os.path.join(h.apps, "ansplain.orbapp"), "ansplain",
                                   "Plain App", geometry=GEOM, version="v1.0.0")
            h.defaults(); h.setv("verdict", "0"); h.setv("row", "ansplain")
            h.setv("rowver", "v9.9.9"); h.setv("confirm", confirm); h.setv("ask_mutate", mutate)
            s0 = h.show(); c0 = h.ask_card()
            st, n, b = h.door("id=ansplain")
            h.cmd("WAIT")
            c1 = h.ask_card()
            return st, b, s0, (c1[0] - c0[0], c1[1] - c0[1])
        st, b, s0, card = older("1", "0")
        self.check("case14 pressed-ask-card-free", card == (1, 0),
                   "an httpd card request during the ask: free %d held %d" % card)
        self.jcheck("case14 pressed-answers-confirming", st, "200 OK", b, {"state": "confirming"})
        stem, why, err = h.tryv()
        self.check("case14 unchanged-file-installs",
                   err == "" and d(s0, "copy") == 1 and d(s0, "downlog") == 1
                   and h.show()["viol"] == 0 and h.show()["locks"] == 0,
                   (err, why, h.show()))
        st, b, s0, card = older("2", "0")
        stem, why, err = h.tryv()
        self.check("case14 turned-ask-card-free-and-balanced",
                   card == (1, 0) and err == "downgrade_not_confirmed" and d(s0, "copy") == 0
                   and h.show()["viol"] == 0 and h.show()["locks"] == 0,
                   (card, err, h.show()))
        for mutate, what in (("1", "appended"), ("2", "same-length-flipped"),
                             ("3", "deleted"), ("4", "row-moved")):
            st, b, s0, card = older("1", mutate)
            stem, why, err = h.tryv()
            self.check("case14 %s-refused-changed-while-asking" % what,
                       (stem, why, err) == ("ansplain", MOVED_SENT, "changed_while_asking")
                       and d(s0, "copy") == 0 and d(s0, "erase") == 0 and d(s0, "downlog") == 0
                       and h.show()["viol"] == 0 and h.show()["locks"] == 0,
                       (why, err, h.show()))
        orbapp.write_container(os.path.join(h.apps, "ansplain.orbapp"), "ansplain",
                               "Plain App", geometry=GEOM, version="v1.0.0")
        h.setv("confirm", "1"); h.setv("ask_mutate", "0")
        # ---- 15 (F19): a second install while the first one's OLDER APP ask is on the glass
        # answers F14's 409 confirm_busy (stem = the stem it asked for), not the card-job line;
        # the first ask is untouched and decides as the knob says.
        h.defaults(); h.setv("verdict", "0"); h.setv("row", "ansplain"); h.setv("rowver", "v9.9.9")
        h.setv("ask_hold", "1"); h.setv("jobs_gate", "1"); s0 = h.show()
        st, n, b = h.door("id=ansplain")
        self.jcheck("case15 first-answers-confirming", st, "200 OK", b, {"state": "confirming"})
        self.check("case15 the-ask-is-up", h.cmd("ASKING") == "ASKING 1", "the held ask never came up")
        st, n, b = h.door("id=ansplain")
        self.jcheck("case15 second-under-the-ask-409-confirm-busy", st, "409 Conflict", b,
                    {"error": "confirm_busy", "stem": "ansplain", "detail": BUSY_SENT})
        st, n, b = h.door("id=anstitle")
        self.jcheck("case15 another-stem-names-itself", st, "409 Conflict", b,
                    {"error": "confirm_busy", "stem": "anstitle", "detail": BUSY_SENT})
        h.setv("ask_hold", "0"); h.cmd("WAIT")
        stem, why, err = h.tryv()
        self.check("case15 the-first-ask-decides", err == "" and d(s0, "copy") == 1
                   and h.show()["viol"] == 0 and h.show()["locks"] == 0, (err, why, h.show()))
        # a plain copy (no card) still holds the worker: that answer is the card-job one
        h.defaults(); h.setv("verdict", "0"); h.setv("sig_delay_us", "500000"); h.setv("jobs_gate", "1")
        st, n, b = h.door("id=ansplain")
        st2, n2, b2 = h.door("id=ansplain")
        self.check("case15 no-card-job-busy-keeps-its-409", status_is(st2, "409")
                   and json.loads(b2).get("error") == "a card job is already running", (st2, b2))
        h.bodies.pop()                       # case 12's rule is about the card, not this line
        h.cmd("WAIT"); h.setv("sig_delay_us", "0"); h.setv("jobs_gate", "0")
        # ---- 12: the everywhere rules over every reply this battery drew
        st, n, b = h.door("")
        self.jcheck("case12 missing-id-400", st, "400 Bad Request", b,
                    {"error": "id is missing or not a usable app name"})
        self._tail(h, s0)
        return

    def _tail(self, h, s0):
        s = h.show()
        self.check("case12 no-body-says-card-job",
                   all("card job" not in body for body in h.bodies),
                   [x[:60] for x in h.bodies if "card job" in x])
        self.check("case12 lock-and-heap-balance",
                   s["locks"] == 0 and s["viol"] == 0
                   and s["heap"] == getattr(h, "heap_base", s["heap"]),
                   s)

def status_is(st, pre):
    return st.startswith(pre)

# ---- main: the battery, or the mutant sweep ------------------------------------
def run_battery(root, lifted, pre, work, tag):
    h = Harness(root, work, lifted, pre, tag)
    try:
        fixtures(h)
        b = Battery()
        b.run(h, pre)
    finally:
        rc = h.stop()
    if rc != 0 and not pre:
        print("FAIL case12 harness-exit-clean — the runner died with rc=%d (harness.log)" % rc)
        b.results.append(("case12", False))
    return b, rc

def main(argv):
    root, mutations = HERE + "/..", False
    rest = []
    i = 0
    while i < len(argv):
        if argv[i] == "--root":
            root = argv[i + 1]; i += 2
        elif argv[i] == "--mutations":
            mutations = True; i += 1
        else:
            rest.append(argv[i]); i += 1
    if rest:
        print("usage: host_app_install_answer_test.py [--root DIR] [--mutations]")
        return 2
    root = os.path.abspath(root)
    work = tempfile.mkdtemp(prefix="i61answer")
    lifted, pre = lift(root)
    print("mode: %s tree at %s" % ("PRE-FIX" if pre else "post-fix", root))
    if mutations:
        if pre:
            print("cannot plant mutants into a pre-fix tree")
            return 2
        escaped, stale = [], []
        for name, mut, case in MUTANTS:
            try:
                text = mut(lifted)
            except StaleAnchor as e:
                print("MUT-FAIL stale anchor: %s (%s)" % (name, e))
                stale.append(name)
                continue
            try:
                b, rc = run_battery(root, text, pre, tempfile.mkdtemp(dir=work), "mut-" + name)
            except SystemExit as e:      # an unbuildable mutant is a caught mutant
                print("MUT-PASS %s (the harness could not stand the defect: %s)" % (name, e))
                continue
            caught = case in b.failed() or rc != 0
            if caught:
                print("MUT-PASS %s (caught by %s)" % (name, case))
            else:
                print("MUT-FAIL %s escaped; battery: %s" % (name, b.results))
            if not caught:
                escaped.append(name)
        print("mutants: %d planted, %d escaped, %d stale anchors"
              % (len(MUTANTS) - len(stale), len(escaped), len(stale)))
        return 1 if escaped or stale else 0
    b, rc = run_battery(root, lifted, pre, work, "battery")
    print("%s: %d checks, %d failed%s" %
          ("battery" if not pre else "pre-fix battery", len(b.results), b.nfailed(),
           "" if rc == 0 else " (runner rc=%d)" % rc))
    return 1 if (b.nfailed() or rc != 0) else 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
