#!/usr/bin/env python3
"""host_code_boot_test.py — the shelf's code apps, installed and booted on the host model (F26).

Why this file exists
--------------------
Bronze (bench 9b, 2026-11-22, F26): the clock-art clock (v1.8.4, the shelf's
tools/orb-manager/apps/clock.orbapp) installed over v1.8.3 answered 200, and every boot
after it hung 1.7 s in, just after "appwasm: slot 0: wasm module resident (30485 B code)".
wasm3 compiles each export where it is resolved, on the native stack of whoever asks, and
its compiler recurses once per nested block. The clock's orb_tick nests 43 blocks deep
(clk_text's token switch); the load ran on main's 6 KB stack at boot, ~10 KB deep, into
the heap below it, and the next flash read never came back. Nothing on the host ever ran
the engine, so nothing saw it: every suite stopped at the header.

What it does
------------
It builds the vendored wasm3 (components/wasm3/source) for the host with the dial's own
configuration branch (-DESP32: the 256-slot compiler, the validator's 64-deep control
stack), and runs the SHIPPED boot path over a RAM apps partition:

  install   the shipped reader (orb_app_manifest.c), read_slots, install_decide,
            copy_prefix, verify_slot_geom, write_slot_seal (a developer-mode seal with the
            code's sha256) and write_slot_header, lifted from orb_app_install.c, put each
            container in its slot the way the worker does;
  boot      orb_app_install_apply_code and wasm_row_load, lifted, read every slot back,
            check the seal, the hash and the CRC, and hand the bytes to the engine; the
            engine half is orb_app_wasm.c's sequence (parse, the D27 ceiling, load, link
            against the lifted import table, resolve every lifted entry point).

Every stack the dial would use is a pattern-filled host thread, so the test reads how deep
each one went: the ladder's (main) and, when orb_wasm_load hands its engine half to
engine_run (read from the source), the guest stack's. Each is held to the stack the dial
gives it: main's CONFIG_ESP_MAIN_TASK_STACK_SIZE less what app_main and main_task hold
above the rung, and half of ORB_WASM_NATIVE_STACK (host frames are a model of the
xtensa ones: ~244 B a nesting level here against 240 B in the device .su; the half is the
slack). Run against the pre-fix tree (--root), the clock's load is ~9 KB on main and the
case fails, as Bronze did; v1.8.0's clock (17 deep) would have passed, as it did.

Cases
-----
  bronze      slot 0 a v1.8.3 clock stand-in (same slug, a small module), slots 1-5 the
              shelf's other five apps; then the shelf clock installed over slot 0 as a
              code app; the boot loads all six, every export resolved, within both stacks.
  deep        the same, then a clock stand-in nested 43 deep (Bronze's v1.8.4 orb_tick)
              installed over the shelf clock: all six still load, within both stacks.
  bound       a module nested to the validator's limit loads within the guest stack; one
              level deeper is refused at load with its reason, and the six beside it
              still load: one bad install fails, logs, and the boot goes on.

Run:  python3 tools/host_code_boot_test.py [--root DIR]
"""
import glob
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = (os.path.abspath(sys.argv[sys.argv.index("--root") + 1]) if "--root" in sys.argv
        else os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import orbapp  # noqa: E402  (the writer: the synthetic modules are real containers)

M = lambda *a: os.path.join(ROOT, "main", *a)
W3 = os.path.join(ROOT, "components", "wasm3", "source")
INSTALL_C, INSTALL_H = M("app", "orb_app_install.c"), M("app", "orb_app_install.h")
WASM_C, WASM_H = M("app", "orb_app_wasm.c"), M("app", "orb_app_wasm.h")
SHELF = os.path.join(ROOT, "tools", "orb-manager", "apps")
NL = "\n"

# What app_main and main_task hold above the rung on the dial: their frames between
# main_task's entry and orb_app_install_apply_code's (Bronze's backtrace SPs,
# 0x3FCC2B30 -> 0x3FCC2A30, rounded up).
LADDER_ABOVE = 512


def read(p):
    if not os.path.exists(p):
        sys.exit("missing " + p + " — this suite compiles the shipped file")
    return open(p, encoding="utf-8").read()


def lift(text, pattern, where):
    m = re.search(pattern, text, re.S)
    if not m:
        sys.exit("could not lift %r from %s — did the code move? Dying here is the point: an "
                 "empty lift would keep this suite green while testing nothing." % (pattern[:60], where))
    return m.group(0)


inst, insth = read(INSTALL_C), read(INSTALL_H)
# M1f: src_read reads a paid app's encrypted card file through orb_cardenc's reader. This suite
# boots from flash slots and never opens one (tools/host_cardenc_test.py holds the real reader),
# so the reader is a stub that is never reached: no source here sets enc.
M1F_CARD_SHIM = r"""
typedef struct { unsigned plain_len; } orb_enc_t;
typedef struct { void *ctx; } orb_enc_reader_t;
enum { ORB_ENC_OK = 0 };
static orb_enc_t s_enc;
static orb_enc_reader_t s_enc_rd;
static int orb_enc_pread(orb_enc_reader_t *r, uint64_t o, void *d, size_t n)
{ (void)r; (void)o; (void)d; (void)n; return -1; }
"""
wasm, wasmh = read(WASM_C), read(WASM_H)
LIFTS = NL.join([
    lift(inst, r"static uint32_t slot_base\(int slot\) \{[^\n]*\}", INSTALL_C),
    lift(inst, r"typedef struct \{\s*\n\s*int\s+fd;[\s\S]*?\} appsrc_t;", INSTALL_C),
    M1F_CARD_SHIM,
    lift(inst, r"static ssize_t src_read\(const appsrc_t \*s[\s\S]*?\n\}", INSTALL_C),
    lift(inst, r"static uint32_t seal_crc\([\s\S]*?\n\}", INSTALL_C),
    lift(inst, r"static void read_slots\(const esp_partition_t \*p[\s\S]*?\n\}", INSTALL_C),
    lift(inst, r"bool install_decide\(const orbapp_hdr_t \*h[\s\S]*?\n\}", INSTALL_C),
    lift(inst, r"static esp_err_t copy_prefix\([\s\S]*?\n\}", INSTALL_C),
    lift(inst, r"static esp_err_t verify_slot_geom\([\s\S]*?\n\}", INSTALL_C),
    lift(inst, r"static esp_err_t write_slot_header\([\s\S]*?\n\}", INSTALL_C),
    lift(inst, r"static esp_err_t write_slot_seal\([\s\S]*?\n\}", INSTALL_C),
    lift(inst, r"static esp_err_t wasm_row_load\(const esp_partition_t \*p, orb_app_t \*row,"
               r"[\s\S]*?\n\}", INSTALL_C),
    lift(inst, r"void orb_app_install_apply_code\(void\)\n\{.*?\n\}\n", INSTALL_C),
])
DEFS = NL.join([
    lift(insth, r"#define APPS_PARTITION_NAME[\s\S]*?#define APPS_N_SLOTS[^\n]*\n", INSTALL_H),
    lift(insth, r"typedef struct \{[^}]*\} orbapp_install_slots_t;", INSTALL_H),
    lift(insth, r"typedef struct \{[^}]*\} orbapp_install_verdict_t;", INSTALL_H),
    lift(inst, r"#define APPS_STR_WORST[\s\S]*?#define APPS_NUM_WORST[^\n]*\n", INSTALL_C),
    lift(wasmh, r"#ifndef ORB_WASM_MEM_MAX\s*\n#define ORB_WASM_MEM_MAX[^\n]*\n#endif\n", WASM_H),
    lift(wasmh, r"typedef struct \{\s*\n\s*bool\s+load;[\s\S]*?\} orb_wasm_plan_t;", WASM_H),
])
APPCAP = lift(read(M("app", "orb_app.h")), r"#define ORB_APP_CAP [^\n]*", M("app", "orb_app.h"))
PLAN = lift(wasm, r"orb_wasm_plan_t orb_wasm_plan\(const orbapp_hdr_t \*h\)\s*\{[\s\S]*?\n\}", WASM_C)
BINDS = re.findall(r'\{\s*"orb",\s*"(\w+)",\s*"([^"]+)",\s*imp_\w+\s*\}', wasm)
ENTRIES = re.findall(r'\[W_\w+\]\s*=\s*\{\s*"(\w+)",\s*(true|false)\s*\}', wasm)
if len(BINDS) < 20 or len(ENTRIES) < 5:
    sys.exit("could not lift the import table (%d) or the entry points (%d) from %s"
             % (len(BINDS), len(ENTRIES), WASM_C))
GUEST_STACK = int(lift(wasm, r"#define ORB_WASM_NATIVE_STACK \((\d+)u \* 1024u\)", WASM_C)
                  .split("(")[1].split("u")[0]) * 1024
VSTACK = int(re.search(r"#define ORB_WASM_STACK_BYTES\s+(\d+)u", wasm).group(1))
MAIN_STACK = int(re.search(r"^CONFIG_ESP_MAIN_TASK_STACK_SIZE=(\d+)",
                           read(os.path.join(ROOT, "sdkconfig.defaults")), re.M).group(1))
# Where the engine half runs: on the guest stack only when orb_wasm_load hands it to
# engine_run and engine_run switches stacks. The pre-F26 tree ran it in place.
_ld = re.search(r"esp_err_t orb_wasm_load\(int slot[^)]*\)\s*\{(.*?)\n\}", wasm, re.S)
_er = re.search(r"static const char \*engine_run\([^)]*\)\s*\{(.*?)\n\}", wasm, re.S)
ENGINE_ON_GUEST = bool(_ld and re.search(r"engine_run\(\s*xload_fn\s*,", _ld.group(1))
                       and _er and "xstack_run(fn, arg);" in _er.group(1))
# The validator's control-stack bound on this configuration, which is the deepest a module
# may nest: d_m3ValCtrlDepth = d_m3MaxFunctionStackHeight / 4, the function frame included.

SHIMS = {
    "esp_err.h": "#pragma once\ntypedef int esp_err_t;\n#define ESP_OK 0\n#define ESP_FAIL -1\n"
                 "#define ESP_ERR_NO_MEM 0x101\n#define ESP_ERR_INVALID_ARG 0x102\n"
                 "#define ESP_ERR_INVALID_STATE 0x103\n#define ESP_ERR_INVALID_SIZE 0x104\n"
                 "#define ESP_ERR_NOT_FOUND 0x105\n#define ESP_ERR_INVALID_CRC 0x109\n"
                 "#define ESP_ERR_NOT_ALLOWED 0x10C\n",
    "esp_rom_crc.h": "#pragma once\n#include <stdint.h>\n#include <stddef.h>\n"
                     "static inline uint32_t esp_rom_crc32_le(uint32_t crc, const uint8_t *b, size_t n)\n"
                     "{ crc = ~crc; for (size_t i = 0; i < n; i++) { crc ^= b[i];\n"
                     "  for (int k = 0; k < 8; k++) crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u))); }\n"
                     "  return ~crc; }\n",
    "mbedtls/sha256.h": "#pragma once\n#include <stddef.h>\n"
                        "int mbedtls_sha256(const unsigned char *in, size_t ilen, unsigned char out[32], int is224);\n",
}

HARNESS = r'''
#define _GNU_SOURCE
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include "esp_err.h"
#include "esp_rom_crc.h"
#include "mbedtls/sha256.h"
#include "orb_app_manifest.h"
#include "orb_app_seal.h"
#include "wasm3.h"

/* ---- the leaves the lifted code reaches ---------------------------------- */
#define ESP_LOGW(tag, ...) (fprintf(stderr, "W %s: ", tag), fprintf(stderr, __VA_ARGS__), fputc('\n', stderr))
#define ESP_LOGI(tag, ...) ((void)(tag))
#define MALLOC_CAP_SPIRAM 0x400
#define MALLOC_CAP_8BIT 0x4
static void *heap_caps_malloc(size_t n, unsigned caps) { (void)caps; return malloc(n); }
static void heap_caps_free(void *p) { free(p); }
static const char *TAG = "boot";
typedef struct { uint8_t *mem; uint32_t size; } esp_partition_t;
@APPCAP@
@DEFS@
static esp_partition_t s_part;
static const esp_partition_t *apps_partition(void) { return &s_part; }
static esp_err_t esp_partition_read(const esp_partition_t *p, size_t off, void *dst, size_t n)
{ if (off + n > p->size) return ESP_FAIL; memcpy(dst, p->mem + off, n); return ESP_OK; }
static esp_err_t esp_partition_write(const esp_partition_t *p, size_t off, const void *src, size_t n)
{   /* NOR: a write can only clear bits; anything else is a missed erase */
    if (off + n > p->size) return ESP_FAIL;
    const uint8_t *s = src;
    for (size_t i = 0; i < n; i++) {
        if ((p->mem[off + i] & s[i]) != s[i]) return ESP_ERR_INVALID_STATE;
        p->mem[off + i] &= s[i];
    }
    return ESP_OK;
}
static esp_err_t esp_partition_erase_range(const esp_partition_t *p, size_t off, size_t n)
{ if (off % APPS_SECTOR || n % APPS_SECTOR || off + n > p->size) return ESP_ERR_INVALID_ARG;
  memset(p->mem + off, 0xFF, n); return ESP_OK; }
static uint8_t s_chunk_buf[4096];
static uint8_t *s_chunk = s_chunk_buf;
static uint32_t s_chunk_bytes = sizeof s_chunk_buf;
static esp_err_t ensure_chunk(void) { return ESP_OK; }
static ssize_t rd_at(int fd, size_t *pos, uint8_t *dst, size_t n) { (void)fd; (void)pos; (void)dst; (void)n; return -1; }

/* ---- SHA-256, so the seal's code hash is checked for real ---------------- */
static const uint32_t K[64] = {
 0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
 0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
 0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
 0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
 0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
 0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
 0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
 0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
#define ROR(x, n) (((x) >> (n)) | ((x) << (32 - (n))))
static void sha_block(uint32_t h[8], const uint8_t *p)
{
    uint32_t w[64];
    for (int i = 0; i < 16; i++) w[i] = (uint32_t)p[4*i] << 24 | p[4*i+1] << 16 | p[4*i+2] << 8 | p[4*i+3];
    for (int i = 16; i < 64; i++) {
        uint32_t s0 = ROR(w[i-15], 7) ^ ROR(w[i-15], 18) ^ (w[i-15] >> 3);
        uint32_t s1 = ROR(w[i-2], 17) ^ ROR(w[i-2], 19) ^ (w[i-2] >> 10);
        w[i] = w[i-16] + s0 + w[i-7] + s1;
    }
    uint32_t a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], k = h[7];
    for (int i = 0; i < 64; i++) {
        uint32_t t1 = k + (ROR(e, 6) ^ ROR(e, 11) ^ ROR(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i];
        uint32_t t2 = (ROR(a, 2) ^ ROR(a, 13) ^ ROR(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
        k = g; g = f; f = e; e = d + t1; d = c; c = b; b = a; a = t1 + t2;
    }
    h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += k;
}
int mbedtls_sha256(const unsigned char *in, size_t n, unsigned char out[32], int is224)
{
    if (is224) return -1;
    uint32_t h[8] = {0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19};
    size_t i = 0;
    for (; i + 64 <= n; i += 64) sha_block(h, in + i);
    uint8_t t[128] = {0};
    size_t r = n - i;
    memcpy(t, in + i, r);
    t[r] = 0x80;
    size_t tl = (r < 56) ? 64 : 128;
    uint64_t bits = (uint64_t)n * 8;
    for (int k = 0; k < 8; k++) t[tl - 1 - k] = (uint8_t)(bits >> (8 * k));
    sha_block(h, t);
    if (tl == 128) sha_block(h, t + 64);
    for (int k = 0; k < 8; k++) { out[4*k] = h[k] >> 24; out[4*k+1] = h[k] >> 16; out[4*k+2] = h[k] >> 8; out[4*k+3] = h[k]; }
    return 0;
}

/* ---- the registry rows the rung walks --------------------------------------- */
enum { ORB_BEHAVIOUR_WASM = 2 };
#define ORB_APP_BASE 1
#define NROWS (ORB_APP_BASE + APPS_N_SLOTS)
struct orb_app {                 /* orb_svc.h's orb_app_t, the fields the rung reads */
    const char *slug;
    bool installed, failed;
    int behaviour_kind, flash_slot, sig_state;
};
enum { ORB_APP_SIG_BUILTIN = 0, ORB_APP_SIG_SIGNED = 1, ORB_APP_SIG_DEV = 2,
       ORB_APP_SIG_LEGACY = 3, ORB_APP_SIG_HELD = 4 };
static orb_app_t s_rows[NROWS];
static char s_slugs[NROWS][ORBAPP_SLUG_MAX];
static size_t orb_app_rows(void) { return NROWS; }
static const orb_app_t *orb_app_row(size_t i) { return i < NROWS ? &s_rows[i] : NULL; }
bool orb_svc_faulted(const orb_app_t *a) { (void)a; return false; }
static char s_refused[NROWS][160];
void orb_svc_note_refused(const orb_app_t *a, const char *why)
{ snprintf(s_refused[a - s_rows], sizeof s_refused[0], "%s", why); }
void orb_svc_boot_stamp(const orb_app_t *a) { (void)a; }

/* ---- the engine half: orb_app_wasm.c's sequence, the real wasm3 ----------- */
@PLAN@
static const struct { const char *name, *sig; } BINDS[] = { @BINDS@ };
static const struct { const char *name; bool required; } ENTRIES[] = { @ENTRIES@ };
static const void *imp_stub(IM3Runtime r, IM3ImportContext c, uint64_t *sp, void *m)
{ (void)r; (void)c; (void)sp; (void)m; return m3Err_none; }

#define HOST_STACK (1u << 20)
#define FILL 0xA5
static int s_loaded[APPS_N_SLOTS];
static unsigned s_engine_peak[APPS_N_SLOTS];
static char s_load_why[96];        /* the device's is as small; the rung copies it into 128 */
static int s_exports[APPS_N_SLOTS];
static struct { int slot; const orbapp_hdr_t *hdr; const uint8_t *bytes; uint32_t len; esp_err_t e; } s_job;

static void engine(void)
{
    const int slot = s_job.slot;
    s_job.e = ESP_FAIL;
    orb_wasm_plan_t plan = orb_wasm_plan(s_job.hdr);
    if (!plan.load) { snprintf(s_load_why, sizeof s_load_why, "%s", plan.why); s_job.e = ESP_ERR_INVALID_SIZE; return; }
    uint8_t *code = malloc(s_job.len);
    memcpy(code, s_job.bytes, s_job.len);
    IM3Environment env = m3_NewEnvironment();
    IM3Module mod = NULL;
    M3Result r = m3_ParseModule(env, &mod, code, s_job.len);
    if (r) { snprintf(s_load_why, sizeof s_load_why, "would not parse: %s", r); return; }
    IM3Runtime rt = m3_NewRuntime(env, @VSTACK@, NULL);
    if (m3_SetResourceLimit(rt, c_m3Limit_MemoryBytes, plan.mem_cap)) { s_job.e = ESP_ERR_INVALID_SIZE; return; }
    r = m3_LoadModule(rt, mod);
    if (r) { snprintf(s_load_why, sizeof s_load_why, "the engine would not load its code: %s", r); return; }
    for (size_t i = 0; i < sizeof BINDS / sizeof BINDS[0]; i++) {
        M3Result br = m3_LinkRawFunction(mod, "orb", BINDS[i].name, BINDS[i].sig, imp_stub);
        if (br && br != m3Err_functionLookupFailed) { snprintf(s_load_why, sizeof s_load_why, "bind %s: %s", BINDS[i].name, br); return; }
    }
    const char *missing = m3_FirstUnlinkedImport(mod);
    if (missing) { snprintf(s_load_why, sizeof s_load_why, "needs orb.%s, which this firmware lacks", missing); return; }
    int n = 0;
    for (size_t i = 0; i < sizeof ENTRIES / sizeof ENTRIES[0]; i++) {
        IM3Function f = NULL;
        M3Result fr = m3_FindFunction(&f, rt, ENTRIES[i].name);
        if (fr || !f) {
            if ((fr && fr != m3Err_functionLookupFailed) || ENTRIES[i].required) {
                snprintf(s_load_why, sizeof s_load_why, "its %s would not compile: %s", ENTRIES[i].name, fr ? fr : "missing");
                return;
            }
            continue;
        }
        n++;
    }
    s_exports[slot] = n;
    s_job.e = ESP_OK;
}

static void *thread_fn(void *arg) { ((void (*)(void))arg)(); return NULL; }
/* Run fn on a fresh pattern-filled stack and say how deep it went, less what an empty
 * thread costs (glibc keeps the thread's static TLS at the top of a stack it is handed). */
static unsigned s_thread_base;
static unsigned on_stack_raw(void (*fn)(void));
static void nop(void) { }
static unsigned on_stack(void (*fn)(void))
{
    if (!s_thread_base) s_thread_base = on_stack_raw(nop);
    const unsigned d = on_stack_raw(fn);
    return d > s_thread_base ? d - s_thread_base : 0;
}
static unsigned on_stack_raw(void (*fn)(void))
{
    uint8_t *stk = aligned_alloc(4096, HOST_STACK);
    memset(stk, FILL, HOST_STACK);
    pthread_attr_t at; pthread_attr_init(&at); pthread_attr_setstack(&at, stk, HOST_STACK);
    pthread_t t; pthread_create(&t, &at, thread_fn, (void *)fn); pthread_join(t, NULL);
    size_t i = 0;
    while (i < HOST_STACK && stk[i] == FILL) i++;
    free(stk);
    return (unsigned)(HOST_STACK - i);
}

static bool orb_wasm_loaded(int slot) { return slot >= 0 && slot < APPS_N_SLOTS && s_loaded[slot]; }
static void orb_wasm_bind_app(int slot, orb_app_t *row) { (void)slot; (void)row; }
static const char *orb_wasm_load_why(void) { return s_load_why; }
static esp_err_t orb_wasm_load(int slot, const orbapp_hdr_t *hdr, const uint8_t *bytes, uint32_t len)
{
    s_load_why[0] = 0;
    s_job.slot = slot; s_job.hdr = hdr; s_job.bytes = bytes; s_job.len = len;
#if ENGINE_ON_GUEST
    s_engine_peak[slot] = on_stack(engine);      /* engine_run: the guest stack */
#else
    engine();                                    /* in place, on the ladder's stack */
#endif
    if (s_job.e == ESP_OK) s_loaded[slot] = 1;
    return s_job.e;
}

@LIFTS@

/* ---- the install: the worker's order, through the lifted steps ------------ */
static int install(const char *path)
{
    FILE *f = fopen(path, "rb");
    if (!f) return -1;
    fseek(f, 0, SEEK_END); long n = ftell(f); rewind(f);
    uint8_t *buf = malloc((size_t)n);
    if (fread(buf, 1, (size_t)n, f) != (size_t)n) return -1;
    fclose(f);
    uint32_t raw[ORBAPP_HDR_WORDS];
    memcpy(raw, buf, sizeof raw);
    orbapp_hdr_t h; char why[256];
    if (orbapp_parse_header(raw, &h, why, sizeof why)) { printf("install-refused %s %s\n", path, why); return -1; }
    orbapp_install_slots_t sl; read_slots(&s_part, h.slug, &sl);
    orbapp_install_verdict_t v;
    if (!install_decide(&h, &sl, &v)) { printf("install-refused %s %s\n", h.slug, v.why); return -1; }
    const appsrc_t src = { .fd = -1, .mem = buf, .mem_len = (size_t)n, .locked = false };
    const char *w = "";
    orb_seal_t seal; memset(&seal, 0, sizeof seal);
    seal.state = ORB_SEAL_UNSIGNED_DEV;              /* the bench's case: developer mode, unsigned */
    if (h.code_size) mbedtls_sha256(buf + h.code_off, h.code_size, seal.code_sha256, 0);
    seal.hdr_crc = raw[ORBAPP_W_HDR_CRC];
    if (copy_prefix(&s_part, &src, &h, v.slot, &w) != ESP_OK ||
        verify_slot_geom(&s_part, &h, v.slot, &w) != ESP_OK ||
        write_slot_seal(&s_part, v.slot, &seal, &w) != ESP_OK ||
        write_slot_header(&s_part, v.slot, raw, &w) != ESP_OK) {
        printf("install-failed %s %s\n", h.slug, w);
        return -1;
    }
    printf("installed %s %s slot %d%s code %u\n", h.slug, h.version, v.slot,
           v.reinstall ? " (over its old copy)" : "", (unsigned)h.code_size);
    free(buf);
    return v.slot;
}

/* ---- the boot: the resolver's rows, then the rung on main's stand-in -------- */
static void rung(void) { orb_app_install_apply_code(); }

int main(int argc, char **argv)
{
    s_part.size = APPS_N_SLOTS * APPS_SLOT_STRIDE;
    s_part.mem = malloc(s_part.size);
    memset(s_part.mem, 0xFF, s_part.size);
    for (int i = 1; i < argc; i++) if (install(argv[i]) < 0) return 3;
    for (int slot = 0; slot < APPS_N_SLOTS; slot++) {
        uint32_t raw[ORBAPP_HDR_WORDS]; orbapp_hdr_t h; char why[128];
        esp_partition_read(&s_part, slot_base(slot), raw, sizeof raw);
        if (orbapp_parse_header(raw, &h, why, sizeof why)) continue;
        uint8_t sb[ORB_SEAL_BYTES]; orb_seal_t seal;
        esp_partition_read(&s_part, slot_base(slot) + ORB_SEAL_OFF, sb, sizeof sb);
        const orb_seal_state_t st = orb_seal_parse(sb, &seal, seal_crc);
        const orb_load_rule_t rule = orb_seal_load_rule(st, &seal, raw[ORBAPP_W_HDR_CRC], true, false);
        orb_app_t *r = &s_rows[ORB_APP_BASE + slot];
        snprintf(s_slugs[ORB_APP_BASE + slot], ORBAPP_SLUG_MAX, "%s", h.slug);
        *r = (orb_app_t){ .slug = s_slugs[ORB_APP_BASE + slot], .installed = true,
                          .failed = rule != ORB_LOAD_YES, .behaviour_kind = h.behaviour_kind,
                          .flash_slot = slot,
                          .sig_state = rule == ORB_LOAD_YES ? ORB_APP_SIG_DEV : ORB_APP_SIG_HELD };
    }
    const unsigned main_peak = on_stack(rung);
    printf("main-peak %u\n", main_peak);
    for (int i = ORB_APP_BASE; i < NROWS; i++) {
        const orb_app_t *r = &s_rows[i];
        if (!r->installed) continue;
        printf("row %s slot %d %s exports %d engine-peak %u why %s\n", r->slug, r->flash_slot,
               s_loaded[r->flash_slot] ? "resident" : r->failed ? "held" : "refused",
               s_exports[r->flash_slot], s_engine_peak[r->flash_slot],
               s_refused[i][0] ? s_refused[i] : "-");
    }
    return 0;
}
'''


def build(tmp):
    """The vendored wasm3, for the host, in the dial's configuration branch."""
    objs = []
    for c in sorted(glob.glob(os.path.join(W3, "*.c"))):
        o = os.path.join(tmp, os.path.basename(c)[:-2] + ".o")
        r = subprocess.run(["gcc", "-std=gnu11", "-Os", "-DESP32", "-DM3_IN_IRAM",
                            "-fno-strict-aliasing", "-w", "-I", W3, "-c", c, "-o", o],
                           capture_output=True, text=True)
        if r.returncode:
            sys.exit("COMPILE FAILED (wasm3 %s)\n%s" % (os.path.basename(c), r.stderr[-1500:]))
        objs.append(o)
    shim = os.path.join(tmp, "shim")
    os.makedirs(os.path.join(shim, "mbedtls"), exist_ok=True)
    for n, body in SHIMS.items():
        open(os.path.join(shim, n), "w").write(body)
    src = (HARNESS.replace("@APPCAP@", APPCAP).replace("@DEFS@", DEFS).replace("@LIFTS@", LIFTS).replace("@PLAN@", PLAN)
           .replace("@VSTACK@", str(VSTACK))
           .replace("@BINDS@", ", ".join('{ "%s", "%s" }' % b for b in BINDS))
           .replace("@ENTRIES@", ", ".join('{ "%s", %s }' % e for e in ENTRIES)))
    hc = os.path.join(tmp, "boot.c")
    open(hc, "w").write(src)
    exe = os.path.join(tmp, "boot")
    r = subprocess.run(["gcc", "-std=gnu11", "-O1", "-Wall", "-Werror", "-Wno-unused-function",
                        "-DENGINE_ON_GUEST=%d" % ENGINE_ON_GUEST,
                        "-I", shim, "-I", M(), "-I", M("app"), "-I", M("assets"), "-I", os.path.join(ROOT, "assets"),
                        "-I", M("art"), "-I", W3, hc, M("app", "orb_app_manifest.c"),
                        M("assets", "orb_assets.c"), M("app", "orb_app_seal.c")] + objs +
                       ["-lpthread", "-lm", "-o", exe], capture_output=True, text=True)
    if r.returncode:
        sys.exit("COMPILE FAILED (harness)\n" + r.stderr[-3000:])
    return exe


def leb(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def nested_module(depth):
    """A module whose orb_init is `depth` nested blocks and nothing else."""
    def sec(i, body):
        return bytes([i]) + leb(len(body)) + body
    body = b"\x00" + b"\x02\x40" * depth + b"\x0b" * depth + b"\x0b"
    exports = b"\x02" + leb(8) + b"orb_init" + b"\x00\x00" + leb(6) + b"memory" + b"\x02\x00"
    return (b"\x00asm\x01\x00\x00\x00" + sec(1, b"\x01\x60\x00\x00") + sec(3, b"\x01\x00") +
            sec(5, b"\x01\x01\x01\x01") + sec(7, exports) +
            sec(10, b"\x01" + leb(len(body)) + body))


def container(tmp, slug, version, code, serial):
    out = os.path.join(tmp, "src-" + slug + "-" + version.replace(".", "_"))
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, slug + ".orbapp")      # the writer names it by its slug
    orbapp.write_container(path, slug, slug.title(), caps=0, behaviour_kind=2, serial=serial,
                           code=code, wasm_mem_max=65536, version=version)
    if not os.path.exists(path):
        sys.exit("the writer did not leave %s" % path)
    return path


def run(exe, files):
    r = subprocess.run([exe] + files, capture_output=True, text=True, timeout=120)
    if r.returncode:
        sys.exit("harness rc=%d\n%s%s" % (r.returncode, r.stdout, r.stderr[-2000:]))
    rows, main_peak, installed = {}, 0, []
    for line in r.stdout.splitlines():
        p = line.split()
        if p[0] == "main-peak":
            main_peak = int(p[1])
        elif p[0] == "row":
            rows[p[1]] = {"slot": int(p[3]), "state": p[4], "exports": int(p[6]),
                          "peak": int(p[8]), "why": line.split(" why ", 1)[1]}
        elif p[0] == "installed":
            installed.append(line)
    return rows, main_peak, installed


def main():
    fails, n = [], 0

    def ck(name, cond, detail=""):
        nonlocal n
        n += 1
        print(("ok    " if cond else "FAIL  ") + name + ("" if cond else "  " + detail))
        if not cond:
            fails.append(name)

    main_budget = MAIN_STACK - LADDER_ABOVE
    guest_budget = GUEST_STACK // 2
    print("stacks: main %d B (%d for the rung), guest %d B (%d held to); engine on the %s stack"
          % (MAIN_STACK, main_budget, GUEST_STACK, guest_budget,
             "guest" if ENGINE_ON_GUEST else "ladder's (main)"))
    import vendored_apps  # noqa: E402  (ORB_CLOSED's one answer)
    if vendored_apps.closed_absent():
        # CI builds with the closed apps out (vendored-shelf-design §11): this suite boots the real
        # six-app shelf, closed apps and their true sizes included, so it runs where they are
        # present (every local make check) and says so here rather than booting stand-ins.
        print("SKIP host_code_boot_test: ORB_CLOSED=absent, the closed apps are not built here; "
              "the six-app boot runs where they are (make check with the closed builds)")
        return
    shelf_clock = os.path.join(SHELF, "clock.orbapp")
    others = [os.path.join(SHELF, a + ".orbapp")
              for a in ("color_picker", "flights", "pomodoro", "radar", "weather")]
    for p in [shelf_clock] + others:
        if not os.path.exists(p):
            sys.exit("missing " + p + " — the shelf is what this suite boots")
    clock_hdr = orbapp.read_header(shelf_clock)
    with tempfile.TemporaryDirectory() as tmp:
        exe = build(tmp)
        # The v1.8.3 stand-in: the clock's slug and serial line with a small module, as the
        # card held before the clock-art clock arrived (19,301 B of code on Bronze).
        old = container(tmp, "clock", "v1.8.3", nested_module(4), clock_hdr["serial"] - 1)

        # ---- bronze: the bench's install, replayed ----------------------------------
        rows, main_peak, installed = run(exe, [old] + others + [shelf_clock])
        for line in installed:
            print("      " + line)
        ck("the shelf clock (%s, %d B code) installs over the old clock, into its slot"
           % (clock_hdr["version"], clock_hdr["code_size"]),
           any(l.startswith("installed clock %s " % clock_hdr["version"]) and "slot 0 (over its old copy)" in l
               for l in installed), str(installed))
        ck("the boot loads all six code apps, the clock among them",
           len(rows) == 6 and all(r["state"] == "resident" for r in rows.values()),
           str({k: (v["state"], v["why"]) for k, v in rows.items()}))
        ck("every entry point each app exports is resolved (compiled) at the load",
           all(r["exports"] >= 1 for r in rows.values()) and rows.get("clock", {}).get("exports", 0) >= 7,
           str({k: v["exports"] for k, v in rows.items()}))
        for slug, r in sorted(rows.items()):
            print("      %-13s slot %d  engine %6d B on the %s stack" % (
                slug, r["slot"], r["peak"] if ENGINE_ON_GUEST else 0,
                "guest" if ENGINE_ON_GUEST else "ladder's"))
        print("      the rung on main: %d B" % main_peak)
        ck("the rung fits main's stack (%d B deep, %d B to spend)" % (main_peak, main_budget),
           main_peak <= main_budget,
           "the boot ladder would run %d B past the bottom of main's stack — F26's hang"
           % (main_peak - main_budget))
        worst = max(r["peak"] for r in rows.values())
        ck("each engine load fits the guest stack (%d B deep at most, %d B held to)"
           % (worst, guest_budget), worst <= guest_budget)

        # ---- deep: the depth itself, whatever the shelf clock nests to today ----------
        # (from the v1.9.0 port: Bronze's 43 nested blocks, the clk_text token switch, on
        # the clock's slug and serial line, over the shelf's, so a shallower clock later
        # cannot make this suite stop pinning F26)
        art = container(tmp, "clock", "v1.8.4", nested_module(43), clock_hdr["serial"] + 1)
        rows_a, mp_a, inst_a = run(exe, [old] + others + [shelf_clock, art])
        ck("a clock nested 43 deep (Bronze's v1.8.4) installs over the shelf clock, into its slot",
           any(l.startswith("installed clock v1.8.4 ") and "slot 0 (over its old copy)" in l
               for l in inst_a), str(inst_a))
        ck("the boot loads all six code apps, the deep clock among them",
           len(rows_a) == 6 and all(r["state"] == "resident" for r in rows_a.values()),
           str({k: (v["state"], v["why"]) for k, v in rows_a.items()}))
        ck("the rung fits main's stack with the deep clock (%d B deep, %d B to spend)"
           % (mp_a, main_budget), mp_a <= main_budget,
           "the boot ladder would run %d B past the bottom of main's stack — F26's hang"
           % (mp_a - main_budget))
        ck("and the deep clock's load fits the guest stack (%d B, %d B held to)"
           % (rows_a.get("clock", {}).get("peak", 0), guest_budget),
           rows_a.get("clock", {}).get("peak", 0) <= guest_budget)

        # ---- bound: the validator's limit, and one past it --------------------------
        depth_ok = None
        for d in (63, 64, 62):          # the bound counts the function's own frame
            rows_b, mp_b, _ = run(exe, [old] + others[:4] + [shelf_clock] +
                                  [container(tmp, "deep", "v1.0.%d" % d, nested_module(d), 1)])
            if rows_b.get("deep", {}).get("state") == "resident":
                depth_ok = (d, rows_b, mp_b)
                break
        ck("a module nested as deep as the validator allows still loads", depth_ok is not None)
        if depth_ok:
            d, rows_b, mp_b = depth_ok
            ck("and it fits both stacks (nesting %d: engine %d B, rung %d B)"
               % (d, rows_b["deep"]["peak"], mp_b),
               rows_b["deep"]["peak"] <= guest_budget and mp_b <= main_budget)
            rows_c, mp_c, _ = run(exe, [old] + others[:4] + [shelf_clock] +
                                  [container(tmp, "deep", "v1.0.%d" % (d + 1), nested_module(d + 1), 1)])
            deep = rows_c.get("deep", {})
            ck("one level deeper is refused at load, with its reason, not run past the stack",
               deep.get("state") == "refused" and "compile" in deep.get("why", ""),
               str(deep))
            ck("and the boot goes on: every other app still loads beside the refused one",
               all(r["state"] == "resident" for k, r in rows_c.items() if k != "deep")
               and len(rows_c) == 6, str({k: v["state"] for k, v in rows_c.items()}))
    print("%d checks, %d failed" % (n, len(fails)))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
