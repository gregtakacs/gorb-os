#!/usr/bin/env python3
"""tools/host_switch_heal_test.py — the display-stall heal, lifted and driven (bench F8 item 1).

What F8 saw: one software restart (rst_name "sw") about 7 s after an unsigned-image
refusal, during the next upload (Bronze, 2026-11-19), not reproduced on a retry. The one
esp_restart() reachable there without a request is the heal in input_router.c
switch_window_close(): every OTA upload parks the glass (a switch to the home row, which
opens the heal's 1.5 s window) and esp_ota_begin then erases up to 2.5 MB with the flash
cache disabled, block after block. The heal excused a silent glass only for the card lock
(used in the last 5 s) and the display's DMA loan; the OTA path touches neither unless
internal DMA RAM is short. With frames already drawn and the card idle, it rebooted a
healthy update. h_ota brackets the whole upload with orb_io_heavy_begin/end, and the heal
now asks that bracket too.

This LIFTS the shipping text out of main/input/input_router.c — the window statics and
the two bounds, switch_window_close() whole, and the window-opening lines of
set_screen() — compiles it on host gcc under ASan/UBSan beside shims for the display
counters, the card lock, the io bracket, the restart note and esp_restart (counted; it
returns here), and drives a fake clock:

  1 genuine-stall-heals     frames frozen past the window, card idle 6 s, no transfer,
                            f > 0 -> one restart, noted "display stall heal: <screen>"
  2 ota-bracket-open        the same with h_ota's bracket open (an erase) -> no restart,
                            the window re-armed; once the bracket closes, a stall that
                            outlasts a fresh window still heals (2b)
  3 bracket-inside-window   a bracket that began and ended inside the window (the
                            generation moved) -> no restart
  4 card-recent             card lock used 1 s ago -> no restart (the existing excuse)
  5 never-drew              f == 0 -> no restart (the dead-panel fuse)
  6 frame-lands             a commit lands -> the window closes, no restart
  7 lock-held               a card lock held 9 s (idle 0) -> no restart

--mutations plants defects into the lifted text and each must turn a case red: the
heavy-now excuse removed (2), the generation excuse removed (3), the card excuse
removed (4).
--root DIR runs against another tree: the pre-fix tree (i6-merge) must fail case 2.

Run:  python3 tools/host_switch_heal_test.py [--mutations] [--root DIR]
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
NL = "\n"


def brace_fn(text, sig):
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


def lift(src):
    """The heal, verbatim; dies by name if a piece moved."""
    out = []
    m = re.search(r"^static int64_t\s+s_sw_open_us;.*?\n\n", src, re.S | re.M)
    if not m:
        raise SystemExit("lift: the s_sw_* statics block is gone from input_router.c")
    out.append(m.group(0))
    for name in ("SW_WINDOW_MS", "SW_CARD_QUIET_MS"):
        m = re.search(r"^#define %s .*$" % name, src, re.M)
        if not m:
            raise SystemExit("lift: #define %s is gone" % name)
        out.append(m.group(0) + NL)
    out.append(brace_fn(src, "static void switch_window_close(") + NL)
    m = re.search(r"^    display_bench_snapshot\(&s_sw_frames, &s_sw_us, NULL\);\n.*?"
                  r"^    s_sw_name    = screen_name\(app\);\n", src, re.S | re.M)
    if not m:
        raise SystemExit("lift: set_screen's window-opening lines are gone")
    out.append("static void open_window(const char *app)\n{\n"
               "    const int64_t sw_t0 = g_now;\n" + m.group(0) + "}\n")
    return "".join(out)


PRE = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define TAG "input"
#define ESP_LOGI(t, ...) (fprintf(stderr, "I " __VA_ARGS__), fputc('\n', stderr))
#define ESP_LOGW(t, ...) (fprintf(stderr, "W " __VA_ARGS__), fputc('\n', stderr))
#define ESP_LOGE(t, ...) (fprintf(stderr, "E " __VA_ARGS__), fputc('\n', stderr))
#define screen_name(a) (a)

static int64_t  g_now;                /* us, the fake clock */
static uint32_t g_frames;             /* display commits */
static int64_t  g_lock_release_us;    /* last card lock release (0 = never) */
static bool     g_lock_held;
static int64_t  g_lock_taken_us;
static bool     g_dma_lent;
static int      g_heavy;              /* open brackets */
static uint32_t g_heavy_gen;
static int      g_restarts;
static char     g_note[64];

static void display_bench_snapshot(uint32_t *f, uint64_t *u, uint32_t *mx)
{
    if (f) *f = g_frames;
    if (u) *u = (uint64_t)g_frames * 1000u;
    if (mx) *mx = 1000u;
}
static int64_t orb_sd_lock_idle_ms(void)
{
    if (g_lock_held) return 0;
    if (!g_lock_release_us) return INT64_MAX / 2;
    return (g_now - g_lock_release_us) / 1000;
}
static int64_t orb_sd_lock_held_ms(void) { return g_lock_held ? (g_now - g_lock_taken_us) / 1000 : 0; }
static bool display_dma_lent(void) { return g_dma_lent; }
static bool orb_io_heavy_now(void) { return g_heavy > 0; }
static uint32_t orb_io_heavy_gen(void) { return g_heavy_gen; }
static void heavy_begin(void) { g_heavy++; g_heavy_gen++; }
static void heavy_end(void) { g_heavy--; }
static void orb_restart_note(const char *why) { snprintf(g_note, sizeof g_note, "%s", why); }
static void orb_svc_note_clean_reboot(void) {}
static void esp_restart(void) { g_restarts++; }
"""

POST = r"""
static int fails;
static void check(const char *name, bool ok, const char *detail)
{
    printf("%s %s%s%s\n", ok ? "PASS" : "FAIL", name, ok ? "" : " :: ", ok ? "" : detail);
    if (!ok) fails++;
}

static void reset(void)
{
    g_now = 100000000;  /* 100 s of uptime */
    g_frames = 40; g_lock_release_us = 0; g_lock_held = false; g_lock_taken_us = 0;
    g_dma_lent = false; g_heavy = 0; g_heavy_gen = 7; g_restarts = 0; g_note[0] = '\0';
    s_sw_open_us = 0; s_sw_since_us = 0;
}

/* The poll timer's check, every 60 ms of fake time, for ms milliseconds. */
static void poll_for(int ms)
{
    for (int t = 0; t < ms; t += 60) {
        g_now += 60000;
        if (s_sw_open_us) switch_window_close(g_now);
    }
}

int main(void)
{
    char d[160];

    reset();                                    /* 1 */
    g_lock_release_us = g_now - 6000000;        /* card idle 6 s */
    open_window("clock");
    poll_for(2000);
    snprintf(d, sizeof d, "restarts=%d note='%s'", g_restarts, g_note);
    check("1 genuine-stall-heals", g_restarts == 1 && !strcmp(g_note, "display stall heal: clock"), d);

    reset();                                    /* 2: the OTA erase */
    g_lock_release_us = g_now - 6000000;
    heavy_begin();                              /* h_ota opened before the park's switch */
    open_window("menu");
    poll_for(9000);                             /* a 9 s erase, frames frozen */
    snprintf(d, sizeof d, "restarts=%d open=%d", g_restarts, s_sw_open_us != 0);
    check("2 ota-bracket-open", g_restarts == 0 && s_sw_open_us != 0, d);
    heavy_end();                                /* the door answered; the glass still frozen */
    poll_for(3000);
    snprintf(d, sizeof d, "restarts=%d", g_restarts);
    check("2b stall-after-bracket-heals", g_restarts == 1, d);

    reset();                                    /* 3: a short bracket inside the window */
    g_lock_release_us = g_now - 6000000;
    open_window("menu");
    poll_for(600);
    heavy_begin(); poll_for(300); heavy_end();
    poll_for(900);                              /* past 1.5 s: the first verdict */
    snprintf(d, sizeof d, "restarts=%d", g_restarts);
    check("3 bracket-inside-window", g_restarts == 0, d);

    reset();                                    /* 4 */
    g_lock_release_us = g_now - 1000000;        /* card used 1 s ago */
    open_window("clock");
    poll_for(1700);
    snprintf(d, sizeof d, "restarts=%d", g_restarts);
    check("4 card-recent", g_restarts == 0, d);

    reset();                                    /* 5 */
    g_frames = 0;
    g_lock_release_us = g_now - 6000000;
    open_window("clock");
    poll_for(2000);
    snprintf(d, sizeof d, "restarts=%d", g_restarts);
    check("5 never-drew", g_restarts == 0, d);

    reset();                                    /* 6 */
    g_lock_release_us = g_now - 6000000;
    open_window("clock");
    poll_for(300);
    g_frames++;
    poll_for(2000);
    snprintf(d, sizeof d, "restarts=%d open=%d", g_restarts, s_sw_open_us != 0);
    check("6 frame-lands", g_restarts == 0 && s_sw_open_us == 0, d);

    reset();                                    /* 7 */
    g_lock_held = true; g_lock_taken_us = g_now - 9000000;
    open_window("clock");
    poll_for(2000);
    snprintf(d, sizeof d, "restarts=%d", g_restarts);
    check("7 lock-held", g_restarts == 0, d);

    printf("DONE fails=%d\n", fails);
    return fails ? 1 : 0;
}
"""

MUTANTS = {
    "no-heavy-now": ("orb_io_heavy_now() || ", "", "2 ota-bracket-open"),
    "no-generation": (" || orb_io_heavy_gen() != s_sw_io_gen", "", "3 bracket-inside-window"),
    "no-card-excuse": (" || idle < SW_CARD_QUIET_MS", "", "4 card-recent"),
}


def build_run(work, text, tag):
    c = os.path.join(work, tag.replace(" ", "_") + ".c")
    exe = c[:-2]
    open(c, "w", encoding="utf-8").write(PRE + text + POST)
    r = subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined",
                        "-fno-sanitize-recover=all", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-function", "-Wno-unused-variable", "-o", exe, c],
                       capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise SystemExit("harness build failed (%s):%s%s" % (tag, NL, r.stderr[-3000:]))
    r = subprocess.run([exe], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout


def main(argv):
    root, do_mut = os.path.dirname(HERE), False
    rest = list(argv)
    while rest:
        a = rest.pop(0)
        if a == "--root":
            root = os.path.abspath(rest.pop(0))
        elif a == "--mutations":
            do_mut = True
        else:
            raise SystemExit("unknown argument: " + a)
    src = open(os.path.join(root, "main", "input", "input_router.c"), encoding="utf-8").read()
    lifted = lift(src)
    failed = []
    with tempfile.TemporaryDirectory(prefix="heal-") as work:
        rc, out = build_run(work, lifted, "battery")
        print("== battery ==")
        sys.stdout.write(out)
        if rc or "DONE fails=0" not in out:
            failed.append("battery")
        if do_mut:
            for name, (old, new, case) in MUTANTS.items():
                if lifted.count(old) != 1:
                    print("mutant %-16s anchor found %d times: %r" % (name, lifted.count(old), old))
                    failed.append("mutant:" + name)
                    continue
                rc, out = build_run(work, lifted.replace(old, new), "mut " + name)
                caught = ("FAIL " + case) in out
                print("mutant %-16s %s" % (name, "CAUGHT (%s red)" % case if caught else "SURVIVED"))
                if not caught:
                    failed.append("mutant:" + name)
    print("host_switch_heal_test: %s" % ("green" if not failed else "FAILURES: " + ", ".join(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
