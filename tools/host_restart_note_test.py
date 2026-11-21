#!/usr/bin/env python3
"""tools/host_restart_note_test.py — the restart note, compiled and driven, plus the
call-site lint (bench F8 item 1).

rst_name "sw" says only that esp_restart() ran; a dozen places in main/ call it. Each now
writes its reason with orb_restart_note() first, the OTA door writes its stage with
orb_restart_ota_stage()/_mark(), both into RTC memory a software reset keeps, and the next
boot logs one line naming them (main/util/orb_restart.c).

The behavioural half compiles the SHIPPING orb_restart.c on host gcc under ASan/UBSan —
included into the harness, so the harness can play the reset: the RTC records stay where
they are (they are RTC_NOINIT on the device), and orb_restart_boot() runs again as the
next boot would. Shims: esp_log.h (captured), esp_timer.h (a settable clock).

  1 note-survives-reset      a note + an OTA stage, then "reset" (rst 3): ONE line naming
                             the why, the noted time, "reset sw" and "ota was writing
                             8192/2555904 B", logged at W; orb_restart_last() keeps it
  2 reported-once            a second boot logs nothing, orb_restart_last() is ""
  3 garbage-is-none          random RTC bytes (a cold power-on), rst 1: nothing logged
  4 sw-without-note          rst 3 and no note: "software, reason not recorded"
  5 truncation-printables    a 70-char why with a control byte: 47 chars kept, '?' for it
  6 mark-keeps-counts        _mark("refused") keeps done/total of the last stage
  7 ota-only-panic           no note, an OTA stage, rst 4 (panic): "reset panic, nothing
                             noted; ota was erasing ...", logged at I
  8 torn-record-is-none      one byte of a written note flipped: the checksum refuses it

The lint walks every .c under main/: each esp_restart() call has orb_restart_note( in
the 3 lines before it, and the reasons are pairwise distinct (a literal argument, or the
format literal of the snprintf that built the argument). The pre-fix tree fails it.

Run:  python3 tools/host_restart_note_test.py [--root DIR]
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
NL = "\n"

SHIM_LOG = r"""#pragma once
#include <stdio.h>
extern char g_log[4096];
extern int  g_log_n;
#define ESP_LOG_PUT(l, t, ...) do { int _k = snprintf(g_log + g_log_n, sizeof g_log - (size_t)g_log_n, \
    l " %s: ", t); if (_k > 0) g_log_n += _k; _k = snprintf(g_log + g_log_n, sizeof g_log - (size_t)g_log_n, \
    __VA_ARGS__); if (_k > 0) g_log_n += _k; if (g_log_n < (int)sizeof g_log - 1) g_log[g_log_n++] = '\n'; \
    g_log[g_log_n] = '\0'; } while (0)
#define ESP_LOGI(t, ...) ESP_LOG_PUT("I", t, __VA_ARGS__)
#define ESP_LOGW(t, ...) ESP_LOG_PUT("W", t, __VA_ARGS__)
#define ESP_LOGE(t, ...) ESP_LOG_PUT("E", t, __VA_ARGS__)
"""
SHIM_TIMER = r"""#pragma once
#include <stdint.h>
extern int64_t g_now_us;
static inline int64_t esp_timer_get_time(void) { return g_now_us; }
"""

HARNESS = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
char    g_log[4096];
int     g_log_n;
int64_t g_now_us;
#include "orb_restart.c"

static int fails;
static void check(const char *name, bool ok)
{
    printf("%s %s%s%s\n", ok ? "PASS" : "FAIL", name, ok ? "" : " :: log=", ok ? "" : g_log);
    if (!ok) fails++;
}
static void clear_log(void) { g_log[0] = '\0'; g_log_n = 0; }
static int lines(void) { int n = 0; for (int i = 0; i < g_log_n; i++) n += g_log[i] == '\n'; return n; }

int main(void)
{
    /* 1: a restart with a note and the OTA door mid-write */
    clear_log();
    g_now_us = 12345678;                       /* +12.345 s */
    orb_restart_ota_stage("erasing", 0, 2555904);
    orb_restart_ota_stage("writing", 8192, 2555904);
    g_now_us = 19000250;
    orb_restart_note("display stall heal: menu");
    orb_restart_boot(3);
    check("1 note-survives-reset",
          lines() == 1 && g_log[0] == 'W' &&
          strstr(g_log, "last restart: display stall heal: menu (noted at +19.000 s, reset sw)") &&
          strstr(g_log, "; ota was writing 8192/2555904 B at +12.345 s") &&
          !strcmp(orb_restart_last(), "last restart: display stall heal: menu (noted at +19.000 s, "
                                      "reset sw); ota was writing 8192/2555904 B at +12.345 s"));

    /* 2: the boot after that one, a clean power path aside: nothing to say */
    clear_log();
    orb_restart_boot(1);
    check("2 reported-once", lines() == 0 && orb_restart_last()[0] == '\0');

    /* 3: RTC noise, as a cold power-on leaves it */
    srand(7);
    for (int round = 0; round < 200; round++) {
        unsigned char *a = (unsigned char *)&s_note, *b = (unsigned char *)&s_ota;
        for (size_t i = 0; i < sizeof s_note; i++) a[i] = (unsigned char)rand();
        for (size_t i = 0; i < sizeof s_ota; i++) b[i] = (unsigned char)rand();
        if (round == 0) { s_note.magic = 0x5242524fu; s_ota.magic = 0x4f42524fu; }  /* magic, bad sum */
        clear_log();
        orb_restart_boot(1);
        if (lines() != 0) break;
    }
    check("3 garbage-is-none", lines() == 0 && orb_restart_last()[0] == '\0');

    /* 4: a software reset nobody named */
    clear_log();
    orb_restart_boot(3);
    check("4 sw-without-note", lines() == 1 &&
          strstr(g_log, "W restart: last restart: software, reason not recorded\n") != NULL);

    /* 5: truncation and non-printables */
    clear_log();
    g_now_us = 1000;
    orb_restart_note("abc\x01" "defghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789");
    orb_restart_boot(3);
    check("5 truncation-printables",
          strstr(g_log, "last restart: abc?defghijklmnopqrstuvwxyz0123456789ABCDEFGHIJ (noted") != NULL);

    /* 6: a refusal keeps how far the upload had come */
    clear_log();
    g_now_us = 5000000;
    orb_restart_ota_stage("verifying", 2555904, 2555904);
    orb_restart_ota_mark("refused");
    orb_restart_note("reboot requested (POST /api/v1/reboot)");
    orb_restart_boot(3);
    check("6 mark-keeps-counts", strstr(g_log, "; ota was refused 2555904/2555904 B at +5.000 s") != NULL);

    /* 7: no note, the door mid-erase, a panic */
    clear_log();
    g_now_us = 7000000;
    orb_restart_ota_stage("erasing", 0, 1000000);
    orb_restart_boot(4);
    check("7 ota-only-panic", lines() == 1 && g_log[0] == 'I' &&
          strstr(g_log, "last restart: reset panic, nothing noted; ota was erasing 0/1000000 B at +7.000 s"));

    /* 8: a note torn after its checksum */
    clear_log();
    orb_restart_note("serial MODE");
    s_note.why[2] ^= 0x01;
    orb_restart_boot(2);
    check("8 torn-record-is-none", lines() == 0);

    printf("DONE fails=%d\n", fails);
    return fails ? 1 : 0;
}
"""


def lint(root):
    """Every esp_restart() call under main/ is noted, and every reason is its own."""
    problems, reasons = [], {}
    for dp, _dn, fns in os.walk(os.path.join(root, "main")):
        for fn in sorted(fns):
            if not fn.endswith(".c"):
                continue
            path = os.path.join(dp, fn)
            rel = os.path.relpath(path, root)
            lines = open(path, encoding="utf-8", errors="replace").read().split(NL)
            for i, ln in enumerate(lines):
                code = ln.split("//")[0]
                if not re.search(r"\besp_restart\(\)\s*;", code) or code.lstrip().startswith("*"):
                    continue
                back = lines[max(0, i - 3):i]
                note = [b for b in back if "orb_restart_note(" in b]
                if not note:
                    problems.append("%s:%d: esp_restart() with no orb_restart_note( in the 3 lines before"
                                    % (rel, i + 1))
                    continue
                m = re.search(r'orb_restart_note\("((?:[^"\\]|\\.)*)"\)', note[-1])
                if m:
                    why = m.group(1)
                else:
                    arg = re.search(r"orb_restart_note\((\w+)\)", note[-1])
                    why = None
                    if arg:
                        for b in reversed(lines[max(0, i - 8):i]):
                            f = re.search(r'snprintf\(\s*%s\s*,[^,]+,\s*"((?:[^"\\]|\\.)*)"' % arg.group(1), b)
                            if f:
                                why = f.group(1)
                                break
                    if why is None:
                        problems.append("%s:%d: the note's reason is neither a literal nor a "
                                        "snprintf format nearby" % (rel, i + 1))
                        continue
                if why in reasons:
                    problems.append("%s:%d: reason %r is also %s's" % (rel, i + 1, why, reasons[why]))
                reasons[why] = "%s:%d" % (rel, i + 1)
    return problems, reasons


def main(argv):
    root = os.path.dirname(HERE)
    rest = list(argv)
    while rest:
        a = rest.pop(0)
        if a == "--root":
            root = os.path.abspath(rest.pop(0))
        else:
            raise SystemExit("unknown argument: " + a)
    failed = []
    util = os.path.join(root, "main", "util")
    print("== behaviour ==")
    if not os.path.exists(os.path.join(util, "orb_restart.c")):
        print("FAIL behaviour :: no main/util/orb_restart.c in this tree")
        failed.append("behaviour")
    else:
        with tempfile.TemporaryDirectory(prefix="rnote-") as w:
            shim = os.path.join(w, "shim")
            os.makedirs(shim)
            open(os.path.join(shim, "esp_log.h"), "w").write(SHIM_LOG)
            open(os.path.join(shim, "esp_timer.h"), "w").write(SHIM_TIMER)
            c = os.path.join(w, "h.c")
            open(c, "w").write(HARNESS)
            exe = os.path.join(w, "h")
            r = subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined",
                                "-fno-sanitize-recover=all", "-Wall", "-Wextra", "-Werror",
                                "-I", shim, "-I", util, "-o", exe, c],
                               capture_output=True, text=True, timeout=120)
            if r.returncode:
                print("FAIL build ::" + NL + r.stderr[-3000:])
                failed.append("build")
            else:
                r = subprocess.run([exe], capture_output=True, text=True, timeout=60)
                sys.stdout.write(r.stdout + r.stderr[-2000:])
                if r.returncode or "DONE fails=0" not in r.stdout:
                    failed.append("behaviour")
    print("== lint ==")
    problems, reasons = lint(root)
    for p in problems:
        print("FAIL " + p)
    if problems:
        failed.append("lint")
    else:
        print("PASS lint: %d esp_restart() calls, each noted with its own reason" % len(reasons))
        if len(reasons) < 10:
            print("FAIL lint found only %d call sites: the walk is broken" % len(reasons))
            failed.append("lint-count")
    print("host_restart_note_test: %s" % ("green" if not failed else "FAILURES: " + ", ".join(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
