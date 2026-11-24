#!/usr/bin/env python3
"""TLS placement per task (main/net/orb_tls_mem.c, BF10 §10 fixes 1-3).

The v1.9.0 bench found the two-slot PSRAM table dropping the third asker in
silence: appnet's session died in ssl_setup with -0x7F00 while 1.4 MB of PSRAM
idled unused. The mark is a thread-local pointer on the task's own TCB now, so
there is no capacity, nothing to give back, and a recycled handle inherits
nothing. The shipped file compiles here against a fake FreeRTOS whose tasks are
structs with a TLS array, a two-pool heap stub, and a log stub that collects
what the file says:

- A10.1: five opted-in tasks all get PSRAM (the old table served two); a task
  that never opted in stays on internal RAM; a dead task's mark does not
  survive its handle being recycled; the internal-live bookkeeping follows
  internal bytes only.
- A10.2: an opted-in task whose PSRAM ask is refused logs once, stays quiet for
  a minute, and speaks again after it — and a refusal for a task that never
  opted in logs nothing at all.
- F2 (i4-4, unchanged): the scoped pair still serves 4 concurrent scopes, nests,
  clamps an unmatched end, and the fifth task keeps internal behaviour with its
  one line.
- A10.4: the build-level guard — every file that calls orb_https_new or
  esp_http_client_init must opt in — passes on this tree and fails on a fixture
  that adds an un-opted caller and on one that strips studio's opt-in.
- A10.6: the file refuses to build unless configNUM_THREAD_LOCAL_STORAGE_POINTERS
  exceeds ORB_TLS_PSRAM_TLS_INDEX, and sdkconfig.defaults raises the count.

Run:  python3 tools/host_tls_mem_test.py              (rc 0 = pass)
      python3 tools/host_tls_mem_test.py --mutations  (proves the checks bite)
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "main", "net", "orb_tls_mem.c")
HDR = os.path.join(ROOT, "main", "net", "orb_tls_mem.h")

MUTATIONS = [
    # (a) the mark never stored: back to a caller that quietly gets nothing.
    ("    vTaskSetThreadLocalStoragePointer(NULL, ORB_TLS_PSRAM_TLS_INDEX, (void *)1);",
     "    ;"),
    # (b) the refusal line unthrottled (per alloc, the shape that buries the log).
    ("    if (now - s_refused_us < 60 * 1000 * 1000) return;",
     "    ;"),
    # (c) internal bytes booked the wrong way round.
    ("    if (p && esp_ptr_internal(p)) s_int_live += (int32_t)heap_caps_get_allocated_size(p);",
     "    if (p && !esp_ptr_internal(p)) s_int_live += (int32_t)heap_caps_get_allocated_size(p);"),
    # (d) the scoped path ignores nesting: an inner psram_begin keeps no extra count.
    ("        if (s_scope_task[i] == me) { s_scope_count[i]++; scoped = true; break; }",
     "        if (s_scope_task[i] == me) { scoped = true; break; }"),
    # (e) a silent refusal: the -0x7F00 shape, back to saying nothing.
    ("    ESP_LOGW(\"tls_mem\", \"PSRAM refused %u B for \\\"%s\\\"; internal instead\",\n"
     "             (unsigned)bytes, tn ? tn : \"?\");",
     "    (void)tn;"),
]

# A10.4: the fix-3 guard. A file that starts an outbound TLS session must opt
# its task in (psram_for_me) or scope the check (psram_begin/end); orb_https.c
# itself is the wrapper every caller goes through, so it is the one exempt.
CALL_RE = re.compile(r"\b(orb_https_new|esp_http_client_init)\s*\(")
OPTIN_RE = re.compile(r"\borb_tls_mem_psram_(for_me|begin)\s*\(")
EXEMPT = {"orb_tls_mem.c", "orb_https.c"}


def guard(sources):
    """Files under main/ that start a TLS session without opting in."""
    missing = []
    for path, text in sorted(sources.items()):
        if os.path.basename(path) in EXEMPT:
            continue
        if CALL_RE.search(text) and not OPTIN_RE.search(text):
            missing.append(os.path.basename(path))
    return missing


def tree_sources(root):
    """{path: source} for every main/**/*.c under root."""
    out = {}
    for dirpath, _dirs, files in os.walk(os.path.join(root, "main")):
        for f in files:
            if f.endswith(".c"):
                p = os.path.join(dirpath, f)
                with open(p, encoding="utf-8", errors="replace") as h:
                    out[p] = h.read()
    return out

STUBS = {
    "esp_heap_caps.h": "#pragma once\n#include <stddef.h>\n#include <stdint.h>\n"
                       "#define MALLOC_CAP_SPIRAM 0x1\n#define MALLOC_CAP_INTERNAL 0x2\n"
                       "#define MALLOC_CAP_8BIT 0x4\n"
                       "void *heap_caps_calloc(size_t n, size_t sz, uint32_t caps);\n"
                       "void heap_caps_free(void *p);\n"
                       "size_t heap_caps_get_allocated_size(const void *p);\n",
    "esp_log.h": "#pragma once\n#include <stdarg.h>\n"
                 "void fake_log(const char *tag, const char *fmt, ...);\n"
                 "#define ESP_LOGI(t, ...) fake_log(t, __VA_ARGS__)\n"
                 "#define ESP_LOGW(t, ...) fake_log(t, __VA_ARGS__)\n"
                 "#define ESP_LOGE(t, ...) fake_log(t, __VA_ARGS__)\n"
                 "#define ESP_LOGD(t, ...) fake_log(t, __VA_ARGS__)\n",
    "esp_timer.h": "#pragma once\n#include <stdint.h>\nint64_t esp_timer_get_time(void);\n",
    "esp_memory_utils.h": "#pragma once\nint fake_is_internal(const void *p);\n"
                          "#define esp_ptr_internal fake_is_internal\n",
    "mbedtls/platform.h": "#pragma once\n#include <stddef.h>\n"
                          "typedef void *(*mbedtls_calloc_t)(size_t, size_t);\n"
                          "typedef void (*mbedtls_free_t)(void *);\n"
                          "int mbedtls_platform_set_calloc_free(mbedtls_calloc_t c, mbedtls_free_t f);\n",
    "freertos/FreeRTOS.h": "#pragma once\n#include <stdint.h>\n#include <stdbool.h>\n#include <stddef.h>\n"
                           "typedef int BaseType_t; typedef unsigned int UBaseType_t;\n"
                           "typedef void *TaskHandle_t; typedef int portMUX_TYPE;\n"
                           "#define portMUX_INITIALIZER_UNLOCKED 0\n"
                           "#ifndef configNUM_THREAD_LOCAL_STORAGE_POINTERS\n"
                           "#define configNUM_THREAD_LOCAL_STORAGE_POINTERS 2\n#endif\n",
    "freertos/task.h": "#pragma once\n#include \"freertos/FreeRTOS.h\"\n"
                       "TaskHandle_t xTaskGetCurrentTaskHandle(void);\n"
                       "void vTaskSetThreadLocalStoragePointer(TaskHandle_t x, int i, void *v);\n"
                       "void *pvTaskGetThreadLocalStoragePointer(TaskHandle_t x, int i);\n"
                       "const char *pcTaskGetName(TaskHandle_t x);\n"
                       "#define taskENTER_CRITICAL(m) fake_crit(m)\n"
                       "#define taskEXIT_CRITICAL(m) fake_crit(m)\n",
}

# The fakes the file under test links against: tasks with a TLS array each, a
# two-pool heap, a clock the test drives, and a log the test reads back.
HARNESS = r"""
#include <assert.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "esp_heap_caps.h"
#include "esp_memory_utils.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "orb_tls_mem.h"

#define NTASK 8
#define NTLS configNUM_THREAD_LOCAL_STORAGE_POINTERS
typedef struct { const char *name; void *tls[NTLS]; } ftask;
static ftask g_t[NTASK];
static int g_cur = -1;
TaskHandle_t xTaskGetCurrentTaskHandle(void) { return &g_t[g_cur]; }
void vTaskSetThreadLocalStoragePointer(TaskHandle_t x, int i, void *v)
{
    ftask *t = x ? (ftask *)x : &g_t[g_cur];
    if (0 <= i && i < NTLS) t->tls[i] = v;   /* out of range: dropped, like FreeRTOS */
}
void *pvTaskGetThreadLocalStoragePointer(TaskHandle_t x, int i)
{
    ftask *t = x ? (ftask *)x : &g_t[g_cur];
    return (0 <= i && i < NTLS) ? t->tls[i] : NULL;
}
const char *pcTaskGetName(TaskHandle_t x)
{
    ftask *t = x ? (ftask *)x : &g_t[g_cur];
    return t->name;
}
void fake_crit(void *m) { (void)m; }

/* Recreate a task the way xTaskCreateStatic does: a fresh TCB, TLS all zero. */
static void task_recycle(int id, const char *name)
{
    memset(&g_t[id], 0, sizeof g_t[id]);
    g_t[id].name = name;
}

static int64_t g_now;
int64_t esp_timer_get_time(void) { return g_now; }
static char g_logs[64][256];
static int g_nlog;
void fake_log(const char *tag, const char *fmt, ...)
{
    va_list ap;
    char *slot = g_logs[g_nlog % 64];
    snprintf(slot, sizeof g_logs[0], "%s: ", tag);
    va_start(ap, fmt);
    vsnprintf(slot + strlen(slot), sizeof g_logs[0] - strlen(slot), fmt, ap);
    va_end(ap);
    g_nlog++;
}
static int logs_containing(const char *needle)
{
    int n = 0;
    for (int i = 0; i < g_nlog && i < 64; i++)
        if (strstr(g_logs[i], needle)) n++;
    return n;
}
static void logs_reset(void) { g_nlog = 0; }

/* Two pools; PSRAM can be told to refuse. Internal asks never refuse. */
#define POOL 256
typedef struct { void *p; size_t n; int internal; } blk;
static blk g_pool[POOL];
static int g_pool_n;
static int g_psram_refuse;
static size_t g_psram_bytes, g_internal_bytes;
void *heap_caps_calloc(size_t n, size_t sz, uint32_t caps)
{
    const int want_psram = (caps & MALLOC_CAP_SPIRAM) != 0;
    if (want_psram && g_psram_refuse) return NULL;
    void *p = calloc(n, sz);
    if (!p) return NULL;
    if (want_psram) { p = (void *)((uintptr_t)p | (uintptr_t)1); g_psram_bytes += n * sz; }
    else g_internal_bytes += n * sz;
    assert(g_pool_n < POOL);
    g_pool[g_pool_n++] = (blk){ p, n * sz, !want_psram };
    return p;
}
static blk *find(const void *p)
{
    for (int i = 0; i < g_pool_n; i++) if (g_pool[i].p == p) return &g_pool[i];
    return NULL;
}
size_t heap_caps_get_allocated_size(const void *p)
{
    blk *b = find(p);
    return b ? b->n : 0;
}
void heap_caps_free(void *p)
{
    blk *b = find(p);
    if (!b) return;
    if (b->internal) g_internal_bytes -= b->n; else g_psram_bytes -= b->n;
    free((void *)((uintptr_t)b->p & ~(uintptr_t)1));
    *b = g_pool[--g_pool_n];
}
int fake_is_internal(const void *p)
{
    blk *b = find(p);
    return b && b->internal;
}
#include "orb_tls_mem.c"

static mbedtls_calloc_t hook_calloc;   /* what orb_tls_mem_init handed mbedTLS */
static mbedtls_free_t hook_free;
int mbedtls_platform_set_calloc_free(mbedtls_calloc_t c, mbedtls_free_t f)
{
    hook_calloc = c; hook_free = f; return 0;
}

static int fails, checks;
#define CK(c, m) do { checks++; if (!(c)) { fails++; printf("FAIL %s\n", m); } \
                      else printf("ok   %s\n", m); } while (0)
static int last_psram;                /* did the last ask() come from PSRAM? */
static void *ask(int id, size_t bytes)
{
    g_cur = id;
    const size_t before = g_psram_bytes;
    void *p = hook_calloc(1, bytes);
    last_psram = p && g_psram_bytes > before;
    g_cur = -1;
    return p;
}
static void give(void *p) { hook_free(p); }

int main(void)
{
    for (int i = 0; i < NTASK; i++) task_recycle(i, "idle");
    orb_tls_mem_init();
    CK(hook_calloc && hook_free, "orb_tls_mem_init hands mbedTLS the pair");

    /* A10.1: five tasks all opt in — the two-slot table dropped the third. */
    static const char *names[] = { "studio", "claim", "appnet", "httpserver", "ota" };
    void *keep[5];
    int all_psram = 1;
    for (int i = 0; i < 5; i++) {
        task_recycle(i, names[i]);
        g_cur = i; orb_tls_mem_psram_for_me();
        keep[i] = ask(i, 16384);
        if (!keep[i] || !last_psram) all_psram = 0;
    }
    CK(all_psram, "five opted-in tasks all get their 16 KB session from PSRAM");
    CK(g_internal_bytes == 0, "and none of it touched the internal pool");
    for (int i = 0; i < 5; i++) give(keep[i]);

    /* A10.1: a task that never opted in keeps today's behaviour. */
    task_recycle(6, "supplicant");
    void *w = ask(6, 2048);
    CK(w && !last_psram, "a task that never opted in allocates on internal RAM");
    give(w);

    /* A10.1: the mark dies with the task — a recycled handle inherits nothing. */
    task_recycle(7, "flight");
    g_cur = 7; orb_tls_mem_psram_for_me();
    task_recycle(7, "someone_new");
    void *r = ask(7, 4096);
    CK(r && !last_psram, "a recycled TCB starts unmarked: no inheritance");
    give(r);

    /* internal_live bookkeeping: internal bytes only, in and back out. */
    task_recycle(0, "plain");
    void *a = ask(0, 1024), *b = ask(0, 2048);
    CK(orb_tls_mem_internal_live() == 3072, "internal_live counts internal bytes");
    give(a);
    CK(orb_tls_mem_internal_live() == 2048, "and takes them back on free");
    give(b);
    task_recycle(1, "studio");
    g_cur = 1; orb_tls_mem_psram_for_me();
    void *ps = ask(1, 8192);
    CK(last_psram && orb_tls_mem_internal_live() == 0, "a PSRAM session leaves internal_live alone");
    give(ps);

    /* A10.2: a refusal for an opted-in task speaks once a minute. */
    task_recycle(2, "appnet");
    g_cur = 2; orb_tls_mem_psram_for_me();
    logs_reset();
    g_psram_refuse = 1;
    g_now = 1000000000;
    void *f1 = ask(2, 16384);
    CK(f1 && !last_psram, "the refused ask still gets its buffer, internally");
    CK(logs_containing("tls_mem: PSRAM refused 16384 B for \"appnet\"; internal instead") == 1,
       "and the refusal says so once");
    void *f2 = ask(2, 16384);
    CK(logs_containing("PSRAM refused") == 1, "and stays quiet for the rest of the minute");
    g_now += 59 * 1000000;
    give(ask(2, 16384));
    CK(logs_containing("PSRAM refused") == 1, "still quiet at 59 s");
    g_now += 2 * 1000000;
    give(ask(2, 16384));
    CK(logs_containing("PSRAM refused") == 2, "and it speaks again after the minute");
    give(f1); give(f2);
    g_psram_refuse = 0;

    /* A10.2: a task that never opted in is not "refused", so it says nothing. */
    logs_reset();
    g_psram_refuse = 1;
    task_recycle(3, "supplicant");
    give(ask(3, 16384));
    CK(logs_containing("PSRAM refused") == 0, "a non-opted task's internal alloc logs nothing");
    g_psram_refuse = 0;

    /* F2 (i4-4): the scoped pair, unchanged. */
    logs_reset();
    int scoped_ok = 1;
    static const char *snames[] = { "httpserver", "worker", "a", "b" };
    for (int i = 0; i < 4; i++) {
        task_recycle(i, snames[i]);
        g_cur = i; orb_tls_mem_psram_begin();
        void *p = ask(i, 4096);
        if (!p || !last_psram) scoped_ok = 0;
        give(p);
    }
    CK(scoped_ok, "four concurrent psram scopes are all served from PSRAM");
    task_recycle(4, "fifth");
    g_cur = 4; orb_tls_mem_psram_begin();
    void *p5 = ask(4, 4096);
    CK(p5 && !last_psram, "the fifth keeps internal behaviour");
    CK(logs_containing("psram scope: table full") == 1, "and says so once");
    give(p5);
    for (int i = 0; i < 4; i++) { g_cur = i; orb_tls_mem_psram_end(); }   /* the loop's four scopes close */
    g_cur = 0; orb_tls_mem_psram_begin(); orb_tls_mem_psram_begin();      /* a nested pair */
    p5 = ask(0, 4096); CK(last_psram, "a scope nests: inner begin keeps PSRAM");
    g_cur = 0; orb_tls_mem_psram_end();
    give(p5);
    p5 = ask(0, 4096); CK(last_psram, "one end of the pair keeps the outer scope");
    g_cur = 0; orb_tls_mem_psram_end();
    give(p5);
    p5 = ask(0, 4096); CK(!last_psram, "and the matching ends close it");
    give(p5);
    g_cur = 0; orb_tls_mem_psram_end(); orb_tls_mem_psram_end();
    p5 = ask(0, 4096); CK(p5 && !last_psram, "an unmatched end clamps at zero");
    give(p5);

    printf("%d/%d checks\n", checks - fails, checks);
    return fails ? 1 : 0;
}
"""


def build_and_run(src_text, hdr_text, tls_count=None, expect_compile_fail=False):
    """Compile the file + harness with host gcc and run it. tls_count overrides the
    FreeRTOS TLS-pointers define (for the A10.6 #error check)."""
    with tempfile.TemporaryDirectory() as d:
        inc = os.path.join(d, "inc")
        os.makedirs(os.path.join(inc, "freertos"))
        for name, text in STUBS.items():
            path = os.path.join(inc, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(text)
        with open(os.path.join(d, "orb_tls_mem.h"), "w") as f:
            f.write(hdr_text)
        with open(os.path.join(d, "orb_tls_mem.c"), "w") as f:
            f.write(src_text)
        with open(os.path.join(d, "t.c"), "w") as f:
            f.write(HARNESS)
        exe = os.path.join(d, "t")
        cmd = ["gcc", "-std=gnu11", "-Wall", "-Werror", "-Wno-unused-function", "-Imain",
               "-I", d, "-I", inc, os.path.join(d, "t.c"), "-o", exe]
        if tls_count is not None:
            cmd.insert(1, "-DconfigNUM_THREAD_LOCAL_STORAGE_POINTERS=%d" % tls_count)
        cc = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
        if expect_compile_fail:
            return (1 if cc.returncode else 0), cc.stderr
        if cc.returncode:
            return 2, cc.stderr
        r = subprocess.run([exe], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr


def check_guard():
    """A10.4: the shipped tree passes; both fixtures fail."""
    ok = True
    missing = guard(tree_sources(ROOT))
    if missing:
        print("FAIL shipped tree: %s call TLS without opting in" % ", ".join(missing))
        ok = False
    else:
        print("ok   guard: every caller in the shipped tree opts in")

    with tempfile.TemporaryDirectory() as d:
        srcs = tree_sources(ROOT)
        srcs[os.path.join(d, "main", "net", "orb_newcomer.c")] = (
            '#include "orb_https.h"\n'
            "void orb_newcomer_task(void *arg)\n{\n"
            "    orb_https_t *h = orb_https_new(\"https://x\", \"ua\", false, 1000);\n"
            "    orb_https_free(h);\n}\n")
        missing = guard(srcs)
        if missing == ["orb_newcomer.c"]:
            print("ok   guard: a new caller that does not opt in is named")
        else:
            print("FAIL guard missed the fixture caller: %r" % (missing,))
            ok = False

        stripped = srcs[os.path.join(ROOT, "main", "net", "orb_studio.c")].replace(
            "orb_tls_mem_psram_for_me();", "(void)0;")
        assert stripped != srcs[os.path.join(ROOT, "main", "net", "orb_studio.c")]
        srcs = tree_sources(ROOT)   # fresh: the previous fixture's caller is not part of this one
        srcs[os.path.join(ROOT, "main", "net", "orb_studio.c")] = stripped
        missing = guard(srcs)
        if missing == ["orb_studio.c"]:
            print("ok   guard: studio's opt-in stripped is named")
        else:
            print("FAIL guard on stripped studio: %r" % (missing,))
            ok = False
    return ok


def main():
    with open(SRC) as f:
        src = f.read()
    with open(HDR) as f:
        hdr = f.read()
    if "CONFIG_FREERTOS_NUM_THREAD_LOCAL_STORAGE_POINTERS=2" not in open(
            os.path.join(ROOT, "sdkconfig.defaults")).read():
        print("FAIL sdkconfig.defaults does not raise the TLS pointer count")
        return 1
    print("ok   sdkconfig.defaults carries CONFIG_FREERTOS_NUM_THREAD_LOCAL_STORAGE_POINTERS=2")

    # A10.6: the file must refuse a build whose FreeRTOS has no room for the index.
    rc, out = build_and_run(src, hdr, tls_count=None)
    print(out, end="")
    if rc:
        print("host_tls_mem_test: FAIL")
        return 1
    rc, _ = build_and_run(src, hdr, tls_count=1, expect_compile_fail=True)
    if rc:
        print("ok   the build refuses configNUM_THREAD_LOCAL_STORAGE_POINTERS=1 (A10.6)")
    else:
        print("FAIL the build accepted a FreeRTOS with no room for the TLS index")
        return 1
    if not check_guard():
        return 1

    if "--mutations" in sys.argv:
        caught = 0
        for a, b in MUTATIONS:
            if src.count(a) != 1:
                print("mutant anchor missing or repeated: %r" % a[:60])
                return 1
            mrc, mout = build_and_run(src.replace(a, b), hdr)
            ok = mrc in (1, 2)
            caught += ok
            print("%s mutant %r" % ("caught" if ok else "MISSED", a.strip()[:60]))
            if mrc == 2:
                print(mout[:400])
        print("%d/%d mutants caught" % (caught, len(MUTATIONS)))
        if caught != len(MUTATIONS):
            return 1
    print("host_tls_mem_test: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
