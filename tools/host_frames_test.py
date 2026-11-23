#!/usr/bin/env python3
"""host_frames_test.py — GET /api/v1/debug/frames, the clock bench's frame-interval window, on gcc.

main/display/orb_frames_core.c is compiled VERBATIM beside a small C driver that reads a script
on stdin (begin / rec / finish / pct / parse / cap), so Python can feed it frame stamps and
hold every answer to its own reference: nearest-rank percentiles over the sorted intervals
(pN = the value at rank ceil(N/100 * n)), the mean rounded to the nearest us, the window
[t0, end) clamped to the poll time, fps = frames / window, intervals that find the buffer full
counted as dropped and left out of the statistics, and the ms argument's parse and cap.

The lints hold the orb side to the request's constraints: every file-scope variable in
orb_frames.c is EXT_RAM_BSS (no internal RAM growth), the samples are heap_caps_malloc'd in
PSRAM at the start and freed by the close, the door never sleeps on the httpd task, a busy
window answers 409, the display stamps exactly one site, and the route is registered only
under CONFIG_ORB_DEBUG_HTTP and refused by the hub's relay.

--mutations plants the regressions the readout is afraid of and proves each one fails here.

Run:  python3 tools/host_frames_test.py              (rc 0 = pass)
      python3 tools/host_frames_test.py --mutations  (also prove the checks bite)
"""
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = (sys.argv[sys.argv.index("--root") + 1] if "--root" in sys.argv
        else os.path.dirname(HERE))
DISP = os.path.join(ROOT, "main", "display")
CORE = os.path.join(DISP, "orb_frames_core.c")
HDR = os.path.join(DISP, "orb_frames_core.h")

DRIVER = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "orb_frames_core.h"

int main(void)
{
    static uint32_t buf[1 << 16];
    static uint32_t vals[1 << 16];
    orb_frames_run_t r;
    orb_frames_stats_t s;
    char cmd[16], arg[64], js[512];
    memset(&r, 0, sizeof r);
    while (scanf("%15s", cmd) == 1) {
        if (!strcmp(cmd, "begin")) {
            unsigned cap, ms; long long t0;
            if (scanf("%u %lld %u", &cap, &t0, &ms) != 3) return 3;
            orb_frames_begin(&r, buf, cap, t0, ms);
        } else if (!strcmp(cmd, "rec")) {
            long long t;
            if (scanf("%lld", &t) != 1) return 3;
            orb_frames_rec(&r, t);
        } else if (!strcmp(cmd, "due")) {
            long long t;
            if (scanf("%lld", &t) != 1) return 3;
            printf("due %d %u\n", orb_frames_due(&r, t) ? 1 : 0, (unsigned)orb_frames_left_ms(&r, t));
        } else if (!strcmp(cmd, "finish")) {
            long long t;
            if (scanf("%lld", &t) != 1) return 3;
            orb_frames_finish(&r, t, &s);
            orb_frames_json(js, sizeof js, &s);
            printf("{%s,\"fps_raw\":%.6f}\n", js, s.fps);
        } else if (!strcmp(cmd, "pct")) {
            unsigned n, p;
            if (scanf("%u %u", &n, &p) != 2) return 3;
            for (unsigned i = 0; i < n; i++) if (scanf("%u", &vals[i]) != 1) return 3;
            printf("pct %u\n", (unsigned)orb_frames_pct(vals, n, p));
        } else if (!strcmp(cmd, "parse")) {
            uint32_t ms = 777; bool capped = false;
            if (scanf("%63s", arg) != 1) return 3;
            const char *a = !strcmp(arg, "<null>") ? NULL : !strcmp(arg, "<empty>") ? "" : arg;
            const int rc = orb_frames_parse_ms(a, &ms, &capped);
            printf("parse %d %u %d\n", rc, (unsigned)ms, capped ? 1 : 0);
        } else if (!strcmp(cmd, "cap")) {
            unsigned ms;
            if (scanf("%u", &ms) != 1) return 3;
            printf("cap %u\n", (unsigned)orb_frames_cap_for(ms));
        } else return 4;
    }
    return 0;
}
"""


def find_cc():
    for cc in ("gcc", "cc", "clang"):
        if shutil.which(cc):
            return cc
    return None


class Core:
    """The core built once; run(script) feeds the driver and returns its lines."""

    def __init__(self, src, strict=True):
        self.tmp = tempfile.mkdtemp()
        self.exe = None
        shutil.copy(HDR, self.tmp)
        open(os.path.join(self.tmp, "orb_frames_core.c"), "w").write(src)
        open(os.path.join(self.tmp, "d.c"), "w").write(DRIVER)
        exe = os.path.join(self.tmp, "d")
        flags = ["-Wall", "-Wextra", "-Werror"] if strict else ["-w"]
        b = subprocess.run([find_cc(), "-std=c99", "-O1"] + flags + ["-I", self.tmp,
                            os.path.join(self.tmp, "d.c"), os.path.join(self.tmp, "orb_frames_core.c"),
                            "-o", exe], capture_output=True, text=True)
        self.err = b.stderr
        if b.returncode == 0:
            self.exe = exe

    def run(self, script):
        r = subprocess.run([self.exe], input=script, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("driver rc %d" % r.returncode)
        return r.stdout.splitlines()

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


def ref_pct(sorted_v, p):
    if not sorted_v:
        return 0
    rank = max(1, math.ceil(p * len(sorted_v) / 100))
    return sorted_v[rank - 1]


def ref_window(stamps, t0, ms, now, cap):
    end = t0 + ms * 1000
    frames, prev, kept, over = 0, 0, [], 0
    for t in stamps:
        if t < t0 or t >= end:
            continue
        frames += 1
        if prev:
            if len(kept) < cap:
                kept.append(t - prev)
            else:
                over += 1
        prev = t
    stop = min(now, end)
    win = max(0, stop - t0)
    kept.sort()
    n = len(kept)
    return {
        "window_ms": win // 1000, "frames": frames,
        "fps_raw": frames * 1e6 / win if win else 0.0,
        "frame_mean_us": (sum(kept) + n // 2) // n if n else 0,
        "frame_p50_us": ref_pct(kept, 50), "frame_p95_us": ref_pct(kept, 95),
        "frame_max_us": kept[-1] if kept else 0, "intervals": n, "dropped": over,
    }


def window_script(stamps, t0, ms, now, cap):
    return "begin %d %d %d\n" % (cap, t0, ms) + "".join("rec %d\n" % t for t in stamps) + "finish %d\n" % now


def run_core(src, strict=True):
    """0 pass, 1 fail, 2 the source did not build (a mutant that does not build proves nothing)."""
    if not find_cc():
        print("SKIP  no C compiler on PATH")
        return 0
    c = Core(src, strict)
    if not c.exe:
        print("FAIL COMPILE orb_frames_core.c + driver:\n" + c.err[-2000:])
        c.close()
        return 2
    fails = []

    def check(cond, msg):
        if not cond:
            fails.append(msg)
            print("FAIL " + msg)

    try:
        # -- the percentile, by hand --
        def pct(vals, p):
            return int(c.run("pct %d %d %s\n" % (len(vals), p, " ".join(map(str, vals))))[0].split()[1])
        check(pct([1, 2, 3, 4], 50) == 2, "p50 of {1,2,3,4} is 2 (nearest rank, no interpolation)")
        check(pct([1, 2, 3, 4], 95) == 4, "p95 of {1,2,3,4} is 4")
        check(pct([1, 2, 3, 4], 25) == 1, "p25 of {1,2,3,4} is 1 (rank ceil(1.0) = 1)")
        check(pct([1, 2, 3, 4], 26) == 2, "p26 of {1,2,3,4} is 2 (rank ceil(1.04) = 2)")
        check(pct(list(range(1, 21)), 95) == 19, "p95 of 1..20 is 19 (rank 19)")
        check(pct(list(range(1, 22)), 95) == 20, "p95 of 1..21 is 20 (rank ceil(19.95) = 20)")
        check(pct(list(range(1, 101)), 95) == 95, "p95 of 1..100 is 95")
        check(pct(list(range(1, 101)), 100) == 100, "p100 is the max")
        check(pct([7], 50) == 7 and pct([7], 95) == 7, "one value is every percentile")
        check(pct([], 95) == 0, "no values answer 0")
        check(pct([1, 2, 3], 0) == 1, "p0 is the minimum (rank clamps to 1)")

        # -- the ms argument --
        def parse(a):
            _, rc, ms, cap = c.run("parse %s\n" % a)[0].split()
            return int(rc), int(ms), int(cap)
        check(parse("<null>")[0] == -1 and parse("<empty>")[0] == -1, "no ms is a poll (-1)")
        check(parse("60000") == (0, 60000, 0), "ms=60000 is taken as asked")
        check(parse("1") == (0, 1, 0), "ms=1 is taken")
        check(parse("60001") == (0, 60000, 1), "ms=60001 is capped to 60000 and says so")
        check(parse("999999999") == (0, 60000, 1), "nine digits are capped")
        for bad in ("0", "-5", "abc", "1e3", "12x", "1234567890", "+10", "00"):
            check(parse(bad)[0] == -2, "ms=%s is refused (-2)" % bad)
        check(int(c.run("cap 60000\n")[0].split()[1]) == 7216, "a 60 s window keeps 7216 intervals (120/s + 16)")
        check(int(c.run("cap 1\n")[0].split()[1]) == 17, "a 1 ms window still keeps 17")

        # -- whole windows, against the reference --
        rnd = random.Random(20261122)
        cases = []
        t0 = 5_000_000
        # a steady ~60 fps panel with jitter and a few long frames, 60 s
        st, t = [], t0 + 400
        while t < t0 + 60_000_000 + 50_000:
            st.append(t)
            t += 16_667 + rnd.randint(-300, 300) + (rnd.random() < 0.03) * rnd.randint(10_000, 60_000)
        cases.append(("60 s at ~60 fps", st, t0, 60000, t0 + 61_000_000, 7216))
        # stamps before the window and at/after its end are not the window's
        cases.append(("edges", [t0 - 1, t0, t0 + 10_000, t0 + 30_000, t0 + 100_000 - 1, t0 + 100_000, t0 + 200_000],
                      t0, 100, t0 + 300_000, 64))
        # a poll before the end (finish early) reports the window so far
        cases.append(("closed early", [t0 + i * 20_000 for i in range(1, 30)], t0, 10_000, t0 + 400_000, 1216))
        # a still glass: no frame, and one frame (no interval)
        cases.append(("no frames", [], t0, 1000, t0 + 2_000_000, 136))
        cases.append(("one frame", [t0 + 5], t0, 1000, t0 + 2_000_000, 136))
        # a buffer too small: the overflow is dropped and counted, the stats cover what was kept
        cases.append(("overflow", [t0 + i * 1000 + (i % 7) * 50 for i in range(1, 200)], t0, 1000, t0 + 1_000_000, 50))
        # random cadences
        for k in range(6):
            st, t = [], t0 + rnd.randint(0, 5000)
            n = rnd.randint(2, 900)
            for _ in range(n):
                st.append(t)
                t += rnd.choice([rnd.randint(1, 40_000), rnd.randint(16_000, 17_000), rnd.randint(100_000, 900_000)])
            ms = rnd.randint(1000, 60000)
            cases.append(("random %d" % k, st, t0, ms, t0 + ms * 1000 + rnd.randint(-500_000, 500_000), rnd.randint(1, 1000)))
        for name, st, w0, ms, now, cap in cases:
            got = json.loads(c.run(window_script(st, w0, ms, now, cap))[0])
            want = ref_window(st, w0, ms, now, cap)
            for k, v in want.items():
                if k == "fps_raw":
                    check(abs(got[k] - v) < 1e-3, "%s: fps %.4f, want %.4f" % (name, got[k], v))
                else:
                    check(got[k] == v, "%s: %s %s, want %s" % (name, k, got[k], v))
            check(abs(got["fps"] - round(want["fps_raw"], 2)) < 0.006, "%s: the answer's fps is the window's, 2 places" % name)
        steady = json.loads(c.run(window_script(cases[0][1], t0, 60000, t0 + 61_000_000, 7216))[0])
        check(55 < steady["fps"] < 61 and 16_000 < steady["frame_p50_us"] < 17_500,
              "a 60 fps panel with 3 per cent long frames reads 55-61 fps and a ~16.7 ms p50 (got %s fps, %s us)" % (steady["fps"], steady["frame_p50_us"]))

        # -- due / left --
        out = c.run("begin 16 1000 2500\ndue 1000\ndue 2500001\ndue 2500999\ndue 2501000\n")
        check(out == ["due 0 2500", "due 0 1", "due 0 1", "due 1 0"],
              "due at t0 + ms exactly, left_ms rounded up until then (got %s)" % out)
    finally:
        c.close()
    if not fails:
        print("ok    core: nearest-rank percentiles, mean, fps, window edges, early close, overflow, "
              "ms parse/cap, due/left — %d windows against the reference" % len(cases))
    return 1 if fails else 0


FILES = {
    "core": CORE,
    "rt": os.path.join(DISP, "orb_frames.c"),
    "rth": os.path.join(DISP, "orb_frames.h"),
    "disp": os.path.join(DISP, "display.c"),
    "net": os.path.join(ROOT, "main", "net", "orb_net.c"),
    "cmake": os.path.join(ROOT, "main", "CMakeLists.txt"),
    "contract": os.path.join(ROOT, "tools", "orb-manager", "device_contract_test.go"),
}


def texts():
    return {k: open(p).read() for k, p in FILES.items()}


def fn_body(src, sig):
    i = src.find(sig)
    if i < 0:
        return None
    j = src.find("{", i)
    depth = 0
    for k in range(j, len(src)):
        if src[k] == "{":
            depth += 1
        elif src[k] == "}":
            depth -= 1
            if depth == 0:
                return src[j:k + 1]
    return None


def nocomment(s):
    return re.sub(r"/\*.*?\*/|//[^\n]*", "", s, flags=re.S)


def lints(t=None):
    t = t or texts()
    rc = 0

    def fail(msg):
        nonlocal rc
        print("FAIL " + msg)
        rc = 1

    core = nocomment(t["core"])
    for bad in ("esp_", "freertos", "heap_caps", "malloc("):
        if bad in core:
            fail("orb_frames_core.c must stay host-pure (found %r)" % bad)
    # every file-scope variable of the orb side lives in PSRAM
    rt = nocomment(t["rt"])
    depth, top = 0, []
    for line in rt.splitlines():
        if depth == 0:
            top.append(line)
        depth += line.count("{") - line.count("}")
    for line in top:
        s = line.strip()
        if re.match(r"^(static\s+|volatile\s+|extern\s+)*(volatile\s+)?(uint8_t|uint32_t|int|bool|orb_frames_\w+_t)\b[^(]*;$", s) \
                and "EXT_RAM_BSS_ATTR" not in s:
            fail("orb_frames.c: %r must be EXT_RAM_BSS_ATTR (no internal RAM growth)" % s)
    if "EXT_RAM_BSS_ATTR volatile uint8_t orb_frames_on;" not in rt:
        fail("orb_frames.c: the stamp's gate orb_frames_on must be a PSRAM byte")
    start = fn_body(rt, "orb_frames_start_t orb_frames_start(") or ""
    if "MALLOC_CAP_SPIRAM" not in start or "heap_caps_malloc" not in start:
        fail("orb_frames_start must allocate the samples in PSRAM, at the start")
    if "ORB_FRAMES_BUSY" not in start or start.find("ORB_FRAMES_BUSY") > start.find("heap_caps_malloc"):
        fail("orb_frames_start must refuse a second window before it allocates")
    close = fn_body(rt, "static void close_run(") or ""
    if "heap_caps_free(s_run.iv)" not in close:
        fail("close_run must free the samples")
    if close.find("s_st = ST_CLOSING") < 0 or close.find("s_busy") < close.find("s_st = ST_CLOSING") \
            or close.find("heap_caps_free") < close.find("s_busy"):
        fail("close_run must leave ST_RUN, then wait the stamp out, then free")
    stamp = fn_body(rt, "void orb_frames_stamp_(") or ""
    if stamp.find("s_busy = 1") < 0 or not (stamp.find("s_busy = 1") < stamp.find("s_st == ST_RUN") < stamp.find("s_busy = 0")):
        fail("orb_frames_stamp_ must raise busy before it reads the state and drop it after")
    if "if (orb_frames_on) orb_frames_stamp_(t_us);" not in t["rth"]:
        fail("orb_frames_stamp must cost one flag read when no window is open")
    # the display stamps one site: a frame that reaches the panel, after the TE wait
    disp = nocomment(t["disp"])
    if disp.count("orb_frames_stamp(") != 1 or "if (bands > 0) orb_frames_stamp(t_dma);" not in disp:
        fail("display.c must stamp once, at the commit of a frame with bands (t_dma, after present_wait)")
    i_pw, i_st = disp.find("present_wait();\n            s_bench_te_us"), disp.find("orb_frames_stamp(t_dma)")
    if i_pw < 0 or i_st < i_pw:
        fail("the stamp must follow the TE wait")
    # the door: debug-only, never sleeps, 202/409/400
    net = t["net"]
    door = nocomment(fn_body(net, "static esp_err_t h_debug_frames(httpd_req_t *req)") or "")
    if not door:
        fail("orb_net.c has no h_debug_frames")
    for bad in ("vTaskDelay", "ulTaskNotifyTake", "xSemaphoreTake", "while"):
        if bad in door:
            fail("h_debug_frames must not wait on the httpd task (found %r)" % bad)
    for want in ('"409 Conflict"', '"202 Accepted"', '"400 Bad Request"', "orb_frames_poll(", "orb_frames_start("):
        if want not in door:
            fail("h_debug_frames must answer %s" % want)
    if "EXT_RAM_BSS_ATTR static char b[" not in door:
        fail("h_debug_frames' answer buffer must be PSRAM, not the httpd stack or DRAM")
    reg = '{ .uri = "/api/v1/debug/frames", .method = HTTP_GET, .handler = h_debug_frames },'
    if net.count(reg) != 1:
        fail("orb_net.c must register GET /api/v1/debug/frames once")
    else:
        i = net.find(reg)
        if net.rfind("#if CONFIG_ORB_DEBUG_HTTP", 0, i) < net.rfind("#endif", 0, i):
            fail("/api/v1/debug/frames must register only under CONFIG_ORB_DEBUG_HTTP")
    hi = net.find("static esp_err_t h_debug_frames(")
    if hi < 0 or net.rfind("#if CONFIG_ORB_DEBUG_HTTP", 0, hi) < net.rfind("#endif", 0, hi):
        fail("h_debug_frames must be compiled only under CONFIG_ORB_DEBUG_HTTP")
    if '"display/orb_frames_core.c"' not in t["cmake"] or '"display/orb_frames.c"' not in t["cmake"]:
        fail("main/CMakeLists.txt must build orb_frames_core.c and orb_frames.c")
    if '"/api/v1/debug/frames": true' not in t["contract"]:
        fail("device_contract_test.go must list /api/v1/debug/frames among the doors the hub refuses")
    if not rc:
        print("ok    lints: core host-pure, every orb-side variable in PSRAM, samples PSRAM-allocated "
              "and freed after the stamp is out, one stamp site after the TE wait, the door never "
              "waits and answers 202/409/400, debug-only, refused by the hub's relay")
    return rc


MUTATIONS = [
    ("percentile floors its rank", "core", "uint64_t rank = ((uint64_t)pct * n + 99u) / 100u;",
     "uint64_t rank = ((uint64_t)pct * n) / 100u;"),
    ("percentile interpolates past the rank", "core", "return sorted[rank - 1];",
     "return rank < n ? (sorted[rank - 1] + sorted[rank]) / 2 : sorted[rank - 1];"),
    ("the window's end is inclusive", "core", "if (t < r->t0 || t >= r->end) return;",
     "if (t < r->t0 || t > r->end) return;"),
    ("a stamp before the window counts", "core", "if (t < r->t0 || t >= r->end) return;",
     "if (t >= r->end) return;"),
    ("the previous stamp is not carried", "core", "    r->prev = t;\n}", "    if (!r->prev) r->prev = t;\n}"),
    ("an overflow is not counted", "core", "        else r->over++;", "        else (void)0;"),
    ("the buffer is overrun", "core", "if (r->n < r->cap) r->iv[r->n++] = iv;",
     "if (r->n < r->cap + 1) r->iv[r->n++] = iv;"),
    ("the mean truncates", "core", "s->mean_us = (uint32_t)((sum + r->n / 2) / r->n);",
     "s->mean_us = (uint32_t)(sum / r->n);"),
    ("fps over the whole asked window, not the polled one", "core",
     "const int64_t stop = now < r->end ? now : r->end;", "const int64_t stop = r->end;"),
    ("the unsorted intervals feed the percentiles", "core",
     "    qsort(r->iv, r->n, sizeof r->iv[0], cmp_u32);\n", ""),
    ("ms is not capped", "core", "*ms = *capped ? ORB_FRAMES_MS_MAX : v;", "*ms = v;"),
    ("ms=0 starts a window", "core", "    if (v == 0) return -2;\n", ""),
    ("left_ms rounds down", "core", "(uint32_t)((r->end - now + 999) / 1000)", "(uint32_t)((r->end - now) / 1000)"),
    ("the run state moves to internal RAM", "rt", "EXT_RAM_BSS_ATTR static orb_frames_run_t s_run;",
     "static orb_frames_run_t s_run;"),
    ("the gate moves to internal RAM", "rt", "EXT_RAM_BSS_ATTR volatile uint8_t orb_frames_on;",
     "volatile uint8_t orb_frames_on;"),
    ("the samples come from internal RAM", "rt", "MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT", "MALLOC_CAP_INTERNAL"),
    ("the close frees before the stamp is out", "rt",
     "    for (int i = 0; s_busy && i < 200; i++) vTaskDelay(pdMS_TO_TICKS(1));\n", ""),
    ("the stamp reads the state before raising busy", "rt",
     "    s_busy = 1;\n    __sync_synchronize();\n    if (s_st == ST_RUN) orb_frames_rec(&s_run, t_us);",
     "    if (s_st == ST_RUN) orb_frames_rec(&s_run, t_us);\n    s_busy = 1;\n    __sync_synchronize();"),
    ("the samples are never freed", "rt", "    heap_caps_free(s_run.iv);\n", ""),
    ("the door sleeps out the window", "net", "        orb_frames_poll(b, sizeof b);\n",
     "        vTaskDelay(pdMS_TO_TICKS(ms));\n        orb_frames_poll(b, sizeof b);\n"),
    ("a busy window answers 200", "net", 'case ORB_FRAMES_BUSY:    httpd_resp_set_status(req, "409 Conflict"); break;',
     "case ORB_FRAMES_BUSY:    break;"),
    ("the display stamps every flush", "disp", "            if (bands > 0) orb_frames_stamp(t_dma);\n",
     "            orb_frames_stamp(t_dma);\n"),
    ("the hub may relay the door", "contract", '"/api/v1/debug/frames": true,', ""),
]


def run_all():
    rc = run_core(open(CORE).read())
    if rc == 0:
        rc = lints()
    return rc


def mutations():
    rc = 0
    base = texts()
    for name, which, old, new in MUTATIONS:
        src = base[which]
        if src.count(old) != 1:
            print("FAIL mutation %r: stale anchor (found %dx, want 1)" % (name, src.count(old)))
            rc = 1
            continue
        with open(os.devnull, "w") as dn:
            saved = sys.stdout
            sys.stdout = dn
            try:
                t = dict(base)
                t[which] = src.replace(old, new, 1)
                r = run_core(t["core"], strict=False) if which == "core" else lints(t)
            finally:
                sys.stdout = saved
        if r == 2:
            print("FAIL mutation %r does not build — it proves nothing" % name)
            rc = 1
        elif r == 0:
            print("FAIL mutation %r SURVIVED" % name)
            rc = 1
        else:
            print("ok    mutation %r caught" % name)
    print("mutations: %d planted, %s" % (len(MUTATIONS), "all caught" if rc == 0 else "SOME ESCAPED"))
    return rc


if __name__ == "__main__":
    if "--mutations" in sys.argv:
        sys.exit(mutations())
    sys.exit(run_all())
