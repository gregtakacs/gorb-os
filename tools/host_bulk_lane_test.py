#!/usr/bin/env python3
"""host_bulk_lane_test.py — an accepted upload no longer holds the one httpd task (bench
integration-9b F27).

The Pair seed's 3.5 MB Skeleton took 27.8 s to cross, and both upload doors read their whole body
inside the handler, on esp_http_server's ONE task: the bench's 2 s poller got three 8 s timeouts
and 5-11 s reads for the length of it. The doors now hand the body to a worker through httpd's
async request (bulk_handoff), and the worker reads it in BULK_SLICE pieces. This lifts the REAL
lane out of main/net/orb_net.c — gate_body_for, orb_gate_recv, bulk_recv_slice, bulk_claim,
bulk_release, bulk_up, bulk_serve_one, bulk_handoff and their defines — compiles it against
stubs for httpd's async API, FreeRTOS and the digest core, and drives it:

  1 slice-bounds      a slice is min(BULK_SLICE, what the declaration still owes), gathered
                      over short recvs, and never asks past the body (the next request's
                      bytes follow it on a keep-alive socket); a recv that fails is -1
  2 handoff-returns   with a worker, the door's call returns at once: the body fn has NOT run,
                      the async copy is the lane's request, the worker was notified, the lane
                      is still claimed
  3 own-digest        the handed request reads against the lane's digest, which the gate's
                      per-request reset (h_gate's memset for the NEXT request) cannot touch;
                      any other request reads against the gate's
  4 serve-order       the worker runs the body on the async copy, then completes it, then
                      frees the lane — in that order (a lane freed before the socket is handed
                      back lets a second body start on a request httpd still owns)
  5 short-body-close  a body fn that stopped before the whole body (a refusal mid-body) has
                      its socket closed, so the rest is never parsed as a request; a whole one
                      is not closed
  6 inline-fallbacks  no worker, or an async copy refused (NO_MEM): the body runs on the
                      caller's request right there, as before F27, and the lane is freed
  7 one-at-a-time     a claim while the lane is held fails (after its wait); free, it succeeds
And two source checks: both doors claim the lane before opening their scratch and hand off
through bulk_handoff, and neither body reads with a bare httpd_req_recv loop.
--mutations plants named defects in the lifted text; each must turn a check red.

Run:  python3 tools/host_bulk_lane_test.py [--mutations]
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))

PRE = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define EXT_RAM_BSS_ATTR
#define TAG "host"
#define ESP_LOGW(t, ...) do { (void)(t); } while (0)
#define ESP_LOGI(t, ...) do { (void)(t); } while (0)
#define CONFIG_SPIRAM 1
#define CONFIG_FREERTOS_TASK_CREATE_ALLOW_EXT_MEM 1
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NO_MEM 0x101
#define HTTPD_SOCK_ERR_FAIL -1
#define MALLOC_CAP_SPIRAM 1
#define MALLOC_CAP_8BIT 2
#define pdTRUE 1
#define pdPASS 1
#define portMAX_DELAY 0xffffffffu
#define pdMS_TO_TICKS(ms) (ms)
typedef struct { int count; } StaticSemaphore_t;
typedef StaticSemaphore_t *SemaphoreHandle_t;
typedef int *TaskHandle_t;
static char g_log[256];
static void ev(const char *e) { strncat(g_log, e, sizeof g_log - strlen(g_log) - 1); strncat(g_log, ",", sizeof g_log - strlen(g_log) - 1); }
static SemaphoreHandle_t xSemaphoreCreateBinaryStatic(StaticSemaphore_t *b) { b->count = 0; return b; }
static int xSemaphoreGive(SemaphoreHandle_t s) { if (!s || s == (SemaphoreHandle_t)1) return 1; s->count = 1; ev("release"); return 1; }
static int g_waited;
static int xSemaphoreTake(SemaphoreHandle_t s, unsigned t) { if (s == (SemaphoreHandle_t)1) return 1; if (s->count) { s->count = 0; return 1; } g_waited = (int)t; return 0; }
static int g_task_ok = 1, g_task_made, g_notified;
static int g_task_word;
static int xTaskCreateWithCaps(void (*fn)(void *), const char *n, unsigned st, void *a, int pr, TaskHandle_t *h, int caps)
{ (void)fn; (void)n; (void)st; (void)a; (void)pr; (void)caps; if (!g_task_ok) return 0; g_task_made++; *h = &g_task_word; return pdPASS; }
static void xTaskNotifyGive(TaskHandle_t t) { (void)t; g_notified++; }
static unsigned ulTaskNotifyTake(int c, unsigned t) { (void)c; (void)t; return 1; }
static void *heap_caps_malloc(size_t n, int caps) { (void)caps; return malloc(n); }
/* SV 2a: the wake channel's hold, which the lane takes with the body and gives back with it */
#define ORB_REACH_BY_LAN 2u
static int g_reach_held;
static void orb_reach_hold(unsigned who) { (void)who; g_reach_held++; }
static void orb_reach_release(unsigned who) { (void)who; g_reach_held--; }
/* the digest core: a counter per context, so the test sees which one each read fed */
typedef struct { int fed; bool armed, bad; } orb_auth_body_t;
static bool orb_auth_body_feed(orb_auth_body_t *b, const void *p, size_t n) { (void)p; b->fed += (int)n; return true; }
static SemaphoreHandle_t s_auth_mu = (SemaphoreHandle_t)1;
/* httpd: a request is a body source; the async copy is a second object on the same source */
typedef struct httpd_req { void *handle; const char *src; int len, off, chunk, fail_at; int fd; } httpd_req_t;
static int g_recv_asks_past;
static int (httpd_req_recv)(httpd_req_t *r, char *buf, size_t len)
{
    if (r->fail_at >= 0 && r->off >= r->fail_at) return -1;
    if (r->off + (int)len > r->len) g_recv_asks_past++;
    int n = (int)len < r->chunk ? (int)len : r->chunk;
    if (n > r->len - r->off) n = r->len - r->off;
    if (n <= 0) return 0;
    memcpy(buf, r->src + r->off, (size_t)n);
    r->off += n;
    return n;
}
static int g_async_ok = 1;
static httpd_req_t g_copy;
static esp_err_t httpd_req_async_handler_begin(httpd_req_t *r, httpd_req_t **out)
{ if (!g_async_ok) return ESP_ERR_NO_MEM; g_copy = *r; *out = &g_copy; ev("begin"); return ESP_OK; }
static esp_err_t httpd_req_async_handler_complete(httpd_req_t *r) { (void)r; ev("complete"); return ESP_OK; }
static int httpd_req_to_sockfd(httpd_req_t *r) { return r->fd; }
static int g_closed_fd = -1;
static esp_err_t httpd_sess_trigger_close(void *h, int fd) { (void)h; g_closed_fd = fd; ev("close"); return ESP_OK; }
EXT_RAM_BSS_ATTR static orb_auth_body_t s_gate_body;
"""

POST = r"""
static int fails;
static void expect(const char *n, bool ok, const char *d) { printf("%s %s%s%s\n", ok ? "PASS" : "FAIL", n, ok ? "" : "  :: ", ok ? "" : d); if (!ok) fails++; }
static char BODY[50000];
static httpd_req_t mk(int len, int chunk, int fail_at, int fd) { httpd_req_t r = { 0, BODY, len, 0, chunk, fail_at, fd }; return r; }
/* the door's body fn under test: reads the declared body in slices, as both doors do */
typedef struct { int clen; int stop_after; } targ_t;
static httpd_req_t *g_fn_req; static int g_fn_runs, g_fn_got, g_lane_fed, g_gate_fed; static bool g_fn_saw_lane;
static esp_err_t test_body(httpd_req_t *req, const void *argp, bool *whole)
{
    const targ_t *a = argp;
    ev("fn");
    g_fn_runs++; g_fn_req = req; g_fn_saw_lane = (s_bulk_req == req);
    *whole = false;
    static char rx[BULK_SLICE];
    int got = 0;
    while (got < a->clen) {
        if (a->stop_after >= 0 && got >= a->stop_after) return ESP_OK;   /* a refusal mid-body */
        const int r = bulk_recv_slice(req, rx, BULK_SLICE, a->clen - got);
        if (r <= 0) return ESP_OK;
        got += r;
    }
    g_fn_got = got;
    g_lane_fed = s_bulk_body.fed; g_gate_fed = s_gate_body.fed;
    *whole = true;
    return ESP_OK;
}
static void reset(void) { g_log[0] = 0; g_fn_runs = 0; g_fn_req = NULL; g_fn_got = 0; g_closed_fd = -1; g_notified = 0; g_recv_asks_past = 0; }
int main(void)
{
    char d[200];
    for (int i = 0; i < (int)sizeof BODY; i++) BODY[i] = (char)(i * 7);
    static char rx[BULK_SLICE];
    bulk_claim(); bulk_release();                     /* the lane's first claim makes it */

    /* 1: slice bounds */
    httpd_req_t r = mk(40000, 1460, -1, 3);
    int a = bulk_recv_slice(&r, rx, BULK_SLICE, 40000);
    int b = bulk_recv_slice(&r, rx, BULK_SLICE, 40000 - a);
    int c = bulk_recv_slice(&r, rx, BULK_SLICE, 40000 - a - b);
    snprintf(d, sizeof d, "%d %d %d past=%d", a, b, c, g_recv_asks_past);
    expect("case1 slices fill to BULK_SLICE over short recvs, last is the remainder",
           a == (int)BULK_SLICE && b == (int)BULK_SLICE && c == 40000 - 2 * (int)BULK_SLICE && g_recv_asks_past == 0, d);
    r = mk(100, 7, -1, 3); r.len = 160;              /* 60 bytes of the NEXT request follow */
    a = bulk_recv_slice(&r, rx, BULK_SLICE, 100);
    snprintf(d, sizeof d, "got %d off %d", a, r.off);
    expect("case1 a slice never reads past the declared body", a == 100 && r.off == 100, d);
    r = mk(5000, 1000, 2500, 3);
    a = bulk_recv_slice(&r, rx, BULK_SLICE, 5000);
    snprintf(d, sizeof d, "%d", a);
    expect("case1 a recv that fails mid-slice is -1", a == -1, d);

    /* 2-5: the worker path */
    reset();
    bulk_claim();                                     /* the door claims first */
    s_gate_body.armed = true; s_gate_body.fed = 0;    /* the gate armed this request's digest */
    httpd_req_t orig = mk(30000, 1460, -1, 9);
    targ_t ta = { 30000, -1 };
    esp_err_t e = bulk_handoff(&orig, test_body, &ta, sizeof ta);
    snprintf(d, sizeof d, "e=%d runs=%d lane=%p copy=%p notified=%d free=%d", e, g_fn_runs,
             (void *)s_bulk_req, (void *)&g_copy, g_notified, s_bulk_free ? s_bulk_free->count : -1);
    expect("case2 the door returns with the body not yet read", e == ESP_OK && g_fn_runs == 0 && s_bulk_req == &g_copy && g_notified == 1, d);
    expect("case2 the lane stays claimed until the worker is done", s_bulk_free && s_bulk_free->count == 0, d);
    memset(&s_gate_body, 0, sizeof s_gate_body);      /* h_gate, for the next request */
    s_gate_body.armed = true;                         /* ...which is armed too */
    httpd_req_t other = mk(10, 10, -1, 4);
    char tmp[16];
    orb_gate_recv(&other, tmp, 10);
    snprintf(d, sizeof d, "gate fed %d lane fed %d", s_gate_body.fed, s_bulk_body.fed);
    expect("case3 another request reads against the gate's digest", s_gate_body.fed == 10 && s_bulk_body.fed == 0, d);
    bulk_serve_one();                                 /* the worker's turn */
    snprintf(d, sizeof d, "fn req %p (copy %p) lane-seen %d got %d", (void *)g_fn_req, (void *)&g_copy, g_fn_saw_lane, g_fn_got);
    expect("case3 the worker reads the handed body on the async copy", g_fn_req == &g_copy && g_fn_saw_lane && g_fn_got == 30000, d);
    snprintf(d, sizeof d, "during the body: lane fed %d gate fed %d", g_lane_fed, g_gate_fed);
    expect("case3 the handed body fed its own digest, armed across the gate's reset", g_lane_fed == 30000 && g_gate_fed == 10, d);
    expect("case4 order: body, complete, then the lane frees", strcmp(g_log, "begin,fn,complete,release,") == 0, g_log);
    expect("case4 the lane is free and the request let go", s_bulk_free->count == 1 && s_bulk_req == NULL, d);
    expect("case5 a whole body keeps its socket", g_closed_fd == -1, g_log);

    reset();
    bulk_claim();
    s_gate_body.armed = false;
    orig = mk(30000, 1460, -1, 11);
    targ_t ts = { 30000, 4000 };
    bulk_handoff(&orig, test_body, &ts, sizeof ts);
    bulk_serve_one();
    snprintf(d, sizeof d, "closed fd %d log %s", g_closed_fd, g_log);
    expect("case5 a body refused mid-way has its socket closed before it is handed back",
           g_closed_fd == 11 && strcmp(g_log, "begin,fn,close,complete,release,") == 0, d);

    /* 6: inline fallbacks */
    reset();
    bulk_claim();
    g_async_ok = 0;
    orig = mk(20000, 1460, -1, 12);
    targ_t ti = { 20000, -1 };
    e = bulk_handoff(&orig, test_body, &ti, sizeof ti);
    snprintf(d, sizeof d, "runs %d req %p orig %p log %s", g_fn_runs, (void *)g_fn_req, (void *)&orig, g_log);
    expect("case6 an async copy refused: the body runs inline on the caller's request",
           g_fn_runs == 1 && g_fn_req == &orig && g_fn_got == 20000 && strcmp(g_log, "fn,release,") == 0 && s_bulk_req == NULL, d);
    g_async_ok = 1;
    reset();
    s_bulk_task = NULL; g_task_ok = 0;
    bulk_claim();
    orig = mk(20000, 1460, -1, 13);
    e = bulk_handoff(&orig, test_body, &ti, sizeof ti);
    snprintf(d, sizeof d, "runs %d log %s", g_fn_runs, g_log);
    expect("case6 no worker: the body runs inline and the lane frees", g_fn_runs == 1 && g_fn_req == &orig && strcmp(g_log, "fn,release,") == 0, d);
    g_task_ok = 1;

    /* 7: one at a time */
    bool c1 = bulk_claim();
    bool c2 = bulk_claim();
    snprintf(d, sizeof d, "first %d second %d waited %d", c1, c2, g_waited);
    expect("case7 a second claim while the lane is held fails after its wait", c1 && !c2 && g_waited == BULK_WAIT_MS, d);
    bulk_release();
    expect("case7 freed, a claim succeeds", bulk_claim(), d);
    bulk_release();
    return fails ? 1 : 0;
}
"""

NAMES = ["gate_body_for", "orb_gate_recv", "bulk_recv_slice", "bulk_claim", "bulk_release",
         "bulk_rx", "bulk_serve_one", "bulk_task", "bulk_up", "bulk_handoff"]


def lift(net_c):
    parts = []
    for k in ("BULK_SLICE", "BULK_STACK", "BULK_PRIO", "BULK_WAIT_MS"):
        m = re.search(r"#define %s +[^\n]*" % k, net_c)
        if not m:
            sys.exit("could not lift #define %s from orb_net.c" % k)
        parts.append(m.group(0))
    for decl in (r"EXT_RAM_BSS_ATTR static httpd_req_t \*s_bulk_req;",
                 r"EXT_RAM_BSS_ATTR static orb_auth_body_t s_bulk_body;",
                 r"typedef esp_err_t \(\*bulk_body_fn\)[^\n]*",
                 r"EXT_RAM_BSS_ATTR static struct \{\n.*?\n\} s_bulk;",
                 r"EXT_RAM_BSS_ATTR static StaticSemaphore_t s_bulk_free_buf;",
                 r"EXT_RAM_BSS_ATTR static SemaphoreHandle_t s_bulk_free;",
                 r"EXT_RAM_BSS_ATTR static TaskHandle_t s_bulk_task;",
                 r"EXT_RAM_BSS_ATTR static char \*s_bulk_rx;"):
        m = re.search(decl, net_c, re.S)
        if not m:
            sys.exit("could not lift %r from orb_net.c — did the lane move?" % decl)
        parts.append(m.group(0))
    parts.append("#define httpd_req_recv(r, b, n) orb_gate_recv((r), (b), (n))")
    for n in NAMES:
        m = (re.search(r"\nstatic [a-z_ *]*\b%s\([^)]*\)\n\{.*?\n\}\n" % n, net_c, re.S)
             or re.search(r"\nstatic [a-z_ *]*\b%s\([^)]*\) \{[^\n]*\}\n" % n, net_c))
        if not m:
            sys.exit("could not lift %s() from orb_net.c — did it move?" % n)
        parts.append(m.group(0))
    return "\n".join(parts)


def doors_ok(net_c):
    """Both doors: claim before begin, hand off, and slice their reads."""
    out, ok = [], True
    for door, begin, body in (("h_app_upload", "orb_app_upload_begin(&up)", "app_upload_body"),
                              ("h_theme_upload", "orb_theme_upload_begin(&up)", "theme_upload_body")):
        m = re.search(r"\nstatic esp_err_t %s\(httpd_req_t \*req\)\n\{.*?\n\}\n" % door, net_c, re.S)
        bm = re.search(r"\nstatic esp_err_t %s\([^)]*\)\n\{.*?\n\}\n" % body, net_c, re.S)
        if not m or not bm:
            out.append("FAIL source: %s or %s not found" % (door, body)); ok = False; continue
        t, bt = m.group(0), bm.group(0)
        good = (0 <= t.find("bulk_claim()") < t.find(begin)
                and "bulk_handoff(req, %s," % body in t and "httpd_req_recv(" not in t
                and "bulk_recv_slice(" in bt and "httpd_req_recv(" not in bt)
        out.append("%s source: %s claims the lane before %s, hands off to %s, which reads in slices"
                   % ("PASS" if good else "FAIL", door, begin, body))
        ok = ok and good
    return ok, "\n".join(out) + "\n"


def run(net_c):
    with tempfile.TemporaryDirectory() as w:
        c, exe = os.path.join(w, "bl.c"), os.path.join(w, "bl")
        open(c, "w").write(PRE + lift(net_c) + POST)
        r = subprocess.run(["gcc", "-std=gnu11", "-Wall", "-Wextra", "-Wno-unused-function",
                            "-Wno-unused-parameter", "-fsanitize=undefined", "-o", exe, c],
                           capture_output=True, text=True)
        if r.returncode:
            return False, "build failed:\n" + r.stderr[-3000:]
        r = subprocess.run([exe], capture_output=True, text=True, timeout=30)
        out = r.stdout + r.stderr
    dok, dout = doors_ok(net_c)
    return r.returncode == 0 and dok, out + dout


MUTANTS = {
    # the pre-fix shape of a read: one recv per loop, the slice asks for its full size
    "slice-reads-past-body": ("const int want = left < (int)cap ? left : (int)cap;",
                              "const int want = (int)cap; (void)left;"),
    # the handed body feeds the gate's digest, which the next request resets
    "lane-shares-gate-digest": ("return (s_bulk_req != NULL && req == s_bulk_req) ? &s_bulk_body : &s_gate_body;",
                                "return &s_gate_body;"),
    # the lane frees before the socket goes back
    "release-before-complete": ("    memset(&s_bulk_body, 0, sizeof s_bulk_body);\n    httpd_req_async_handler_complete(r);\n    bulk_release();",
                                "    memset(&s_bulk_body, 0, sizeof s_bulk_body);\n    bulk_release();\n    httpd_req_async_handler_complete(r);"),
    # a short body handed back with its tail still on the socket
    "no-close-on-short-body": ("    if (!whole) httpd_sess_trigger_close(r->handle, httpd_req_to_sockfd(r));\n", ""),
    # the inline fallback forgets the lane
    "inline-keeps-lane": ("    const esp_err_t e = fn(req, arg, &whole);\n    bulk_release();",
                          "    const esp_err_t e = fn(req, arg, &whole);"),
    # the door reads inline again (the pre-fix behaviour)
    "handoff-runs-inline": ("    if (n <= sizeof s_bulk.arg && bulk_up() && httpd_req_async_handler_begin(req, &a) == ESP_OK) {",
                            "    if (0 && n <= sizeof s_bulk.arg && bulk_up() && httpd_req_async_handler_begin(req, &a) == ESP_OK) {"),
    # a door opens its scratch before claiming the lane
    "app-door-claims-late": ("    if (orb_app_upload_busy() || !bulk_claim()) {", "    if (orb_app_upload_busy()) {"),
}


def main():
    root = os.path.normpath(os.path.join(HERE, ".."))
    if "--root" in sys.argv:
        root = sys.argv[sys.argv.index("--root") + 1]
    net_c = open(os.path.join(root, "main/net/orb_net.c"), encoding="utf-8").read()
    ok, out = run(net_c)
    if "--mutations" in sys.argv:
        if not ok:
            print(out, end="")
            sys.exit("the unmutated tree is red")
        rc = 0
        for name, (old, new) in MUTANTS.items():
            if net_c.count(old) != 1:
                print("MUT-FAIL stale anchor (%dx): %s" % (net_c.count(old), name)); rc = 1; continue
            mok, mout = run(net_c.replace(old, new))
            red = [ln for ln in mout.splitlines() if ln.startswith("FAIL")]
            print("%s %s :: %s" % ("MUT-ESCAPED" if mok else "MUT-CAUGHT", name, "; ".join(red)[:160]))
            rc |= 1 if mok else 0
        print("host_bulk_lane_test --mutations: %s" % ("all caught" if not rc else "FAIL"))
        return rc
    print(out, end="")
    print("host_bulk_lane_test: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
