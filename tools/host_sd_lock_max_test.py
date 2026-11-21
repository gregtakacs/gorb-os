#!/usr/bin/env python3
"""host_sd_lock_max_test.py — F13: the "# net:" line reports the LONGEST card-lock hold.

Bronze (2026-11-20): an install's knob ask held the card lock for 58 s, and the log door's
`card lock held 0 ms` never showed it — it sampled orb_sd_lock_held_ms() after the hold had
ended. orb_sd_unlock() now records the longest hold and its holder, and the log door reads
it with orb_sd_lock_max_take(), which resets the window and counts a hold still running.

This lifts the REAL orb_sd_unlock, orb_sd_lock_held_ms, orb_sd_lock_max_take and the two
PSRAM statics out of main/sd/orb_sd.c (dying by name if they move), compiles them against a
scripted clock, task names and lock, and checks:
  1 nothing held yet            0 ms, "-"
  2 one 58 s hold by orb_jobs   58000 ms "orb_jobs"; the next read is 0 "-" (reset on read)
  3 two holds                   the longer one and its holder, not the last one
  4 a hold still running        its age so far and the holder now; the holder is untouched
  5 a long task name            cut to the record's 11 characters, terminated
  6 the log door                log_door_head prints the take, and no longer the instant
                                orb_sd_lock_held_ms() sample
--mutations plants: no-reset, no-running-hold, sample-after-release — each must turn red.

Against a pre-F13 tree (--root) the lift dies by name: that tree has no longest-hold record,
which is the finding.
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def lift(text, pattern, where):
    m = re.search(pattern, text)
    if not m:
        sys.exit("could not lift %r from %s — did the code move? (a pre-F13 tree has no "
                 "longest-hold record: that is the finding)" % (pattern[:60], where))
    return m.group(0)


HAR_PRE = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdbool.h>
#define EXT_RAM_BSS_ATTR
typedef void *TaskHandle_t;
typedef int *SemaphoreHandle_t;
static int64_t g_now_us;
static int64_t esp_timer_get_time(void) { return g_now_us; }
static const char *pcTaskGetName(TaskHandle_t h) { return (const char *)h; }
static int g_gives;
static void xSemaphoreGive(SemaphoreHandle_t s) { (void)s; g_gives++; }
static void orb_sd_dma_owner(TaskHandle_t t) { (void)t; }
static void display_dma_return(void) { }
static void orb_io_heavy_end(void) { }
static int g_sem;
static SemaphoreHandle_t  s_lock = &g_sem;
static TaskHandle_t       s_lock_holder;
static int64_t            s_lock_taken_us;
static bool               s_ring_lent;
static volatile int64_t   s_lock_last_release_us;
int64_t orb_sd_lock_held_ms(void);
uint32_t orb_sd_lock_max_take(char *who, size_t whosz);
void orb_sd_unlock(void);
"""

HAR_POST = r"""
/* the lock side, scripted: who takes it and when (orb_sd_lock's two lines that matter) */
static void take(const char *who, int64_t at_ms)
{
    g_now_us = at_ms * 1000;
    s_lock_holder = (TaskHandle_t)who;
    s_lock_taken_us = g_now_us ? g_now_us : 1;
}
static void give(int64_t at_ms) { g_now_us = at_ms * 1000; orb_sd_unlock(); }
static int fails;
static void expect(const char *name, uint32_t want_ms, const char *want_who)
{
    char who[12];
    memset(who, 'X', sizeof who);
    const uint32_t ms = orb_sd_lock_max_take(who, sizeof who);
    const bool ok = ms == want_ms && memchr(who, 0, sizeof who) && strcmp(who, want_who) == 0;
    printf("%s %s (got %u \"%.*s\", want %u \"%s\")\n", ok ? "PASS" : "FAIL", name,
           (unsigned)ms, (int)sizeof who, who, (unsigned)want_ms, want_who);
    if (!ok) fails++;
}
int main(void)
{
    g_now_us = 5000000;
    expect("case1 nothing-held-yet", 0, "-");
    take("orb_jobs", 10000); give(68000);
    expect("case2 one-long-hold", 58000, "orb_jobs");
    expect("case2 reset-on-read", 0, "-");
    take("httpd", 70000); give(70040);
    take("orb_jobs", 71000); give(73500);
    take("httpd", 74000); give(74010);
    expect("case3 longest-not-last", 2500, "orb_jobs");
    take("httpd", 80000); give(80100);
    take("lvgl", 90000); g_now_us = 95000 * 1000;
    expect("case4 running-hold-counts", 5000, "lvgl");
    const bool still = s_lock_holder && strcmp((const char *)s_lock_holder, "lvgl") == 0;
    printf("%s case4 holder-untouched\n", still ? "PASS" : "FAIL");
    if (!still) fails++;
    give(95001);
    expect("case4 its-end-is-the-next-window", 5001, "lvgl");
    take("a_very_long_task_name", 100000); give(100777);
    expect("case5 long-name-cut", 777, "a_very_long");
    printf("%s case5 one-give-per-unlock\n", g_gives == 7 ? "PASS" : "FAIL");
    if (g_gives != 7) fails++;
    return fails ? 1 : 0;
}
"""


def build_and_run(sd_c, work):
    parts = [
        lift(sd_c, r"EXT_RAM_BSS_ATTR static uint32_t s_lock_max_ms;", "orb_sd.c"),
        lift(sd_c, r"EXT_RAM_BSS_ATTR static char\s+s_lock_max_who\[\d+\];", "orb_sd.c"),
        lift(sd_c, r"void orb_sd_unlock\(void\)\n\{[\s\S]*?\n\}", "orb_sd.c"),
        lift(sd_c, r"int64_t orb_sd_lock_held_ms\(void\)\n\{[\s\S]*?\n\}", "orb_sd.c"),
        lift(sd_c, r"uint32_t orb_sd_lock_max_take\(char \*who, size_t whosz\)\n\{[\s\S]*?\n\}",
             "orb_sd.c"),
    ]
    src = HAR_PRE + "\n".join(parts) + HAR_POST
    c = os.path.join(work, "lockmax.c")
    exe = os.path.join(work, "lockmax")
    open(c, "w", encoding="utf-8").write(src)
    r = subprocess.run(["gcc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                        "-o", exe, c], capture_output=True, text=True)
    if r.returncode:
        return 1, "build failed:\n" + r.stderr[-3000:]
    r = subprocess.run([exe], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout + r.stderr


def door_lint(net_c):
    """case6: the "# net:" line reads the take, not the instant sample."""
    i = net_c.find("static size_t log_door_head(")
    if i < 0:
        return ["log_door_head vanished from orb_net.c"]
    body = net_c[i:net_c.index("\n}", i)]
    bad = []
    if "orb_sd_lock_max_take(" not in body:
        bad.append("log_door_head does not read orb_sd_lock_max_take")
    if "orb_sd_lock_held_ms()" in body:
        bad.append("log_door_head still prints the instant orb_sd_lock_held_ms() sample")
    if "card lock longest hold %u ms (%s) since the last read" not in body:
        bad.append("the # net: wording for the longest hold is gone")
    return bad


MUTANTS = [
    ("no-reset", "    s_lock_max_ms = 0;\n", ""),
    ("no-running-hold", "    if (h && now_ms > (int64_t)ms) {", "    if (0) {"),
    ("sample-after-release",
     "        if (s_lock_taken_us && held_ms > (int64_t)s_lock_max_ms) {",
     "        if (0) {"),
]


def main(argv):
    root = os.path.join(HERE, "..")
    if "--root" in argv:
        root = argv[argv.index("--root") + 1]
    sd_c = open(os.path.join(root, "main", "sd", "orb_sd.c"), encoding="utf-8").read()
    net_c = open(os.path.join(root, "main", "net", "orb_net.c"), encoding="utf-8").read()
    work = tempfile.mkdtemp(prefix="lockmax")
    fails = 0
    rc, out = build_and_run(sd_c, work)
    print(out.rstrip())
    fails += rc != 0
    bad = door_lint(net_c)
    for b in bad:
        print("FAIL case6 " + b)
    if not bad:
        print("PASS case6 log-door-reads-the-longest-hold")
    fails += len(bad)
    if "--mutations" in argv:
        for name, old, new in MUTANTS:
            if sd_c.count(old) != 1:
                print("FAIL mutant %s: anchor hit %d times" % (name, sd_c.count(old)))
                fails += 1
                continue
            mrc, mout = build_and_run(sd_c.replace(old, new), tempfile.mkdtemp(dir=work))
            if mrc == 0:
                print("FAIL mutant %s survived" % name)
                fails += 1
            else:
                first = next((l for l in mout.splitlines() if l.startswith("FAIL")), mout[:80])
                print("ok   mutant %s caught: %s" % (name, first))
    print("host_sd_lock_max_test: %d failed" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
