#!/usr/bin/env python3
"""Host suite for apps/clock/clk_text.h: the clock's words (docs/specs/clock-text-design.md).

    python3 tools/host_clock_text_test.py [--mutations]

The clock app's own table reader and formatter compile with gcc. Every line of
tools/data/clock_text_vectors.json (a compiled format, a moment, and what the editor's
watch-engine.js dtRun writes for it) must come out of clk_text_format byte for byte; the
table reader must walk a table the editor would write and refuse torn ones. --mutations
breaks guarded lines in a private copy and expects a check to fail.
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "apps", "clock", "clk_text.h")
VEC = os.path.join(ROOT, "tools", "data", "clock_text_vectors.json")

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "clk_text.h"
int main(void) {
    char line[4096];
    while (fgets(line, sizeof line, stdin)) {
        if (line[0] == 'F') {               /* F cs n b0 b1 .. sec min hour mday mon year wday yday */
            int cs, n, p = 1, k; unsigned char prog[256]; clk_tm_t t;
            char *s = line + 1;
            cs = (int)strtol(s, &s, 10); n = (int)strtol(s, &s, 10);
            for (k = 0; k < n; k++) prog[k] = (unsigned char)strtol(s, &s, 10);
            t.sec = (int)strtol(s, &s, 10); t.min = (int)strtol(s, &s, 10); t.hour = (int)strtol(s, &s, 10);
            t.mday = (int)strtol(s, &s, 10); t.mon = (int)strtol(s, &s, 10); t.year = (int)strtol(s, &s, 10);
            t.wday = (int)strtol(s, &s, 10); t.yday = (int)strtol(s, &s, 10);
            char o[CLK_TEXT_OUT]; (void)p;
            clk_text_format(prog, n, cs, &t, o, sizeof o);
            printf("%s\n", o);
        } else if (line[0] == 'T') {        /* T n b0 b1 ..: parse a table */
            int n, k; unsigned char b[512]; char *s = line + 1; clk_text_t e[CLK_TEXT_MAX];
            n = (int)strtol(s, &s, 10);
            for (k = 0; k < n; k++) b[k] = (unsigned char)strtol(s, &s, 10);
            int c = clk_text_parse(b, (unsigned)n, e, CLK_TEXT_MAX);
            printf("%d", c);
            for (k = 0; k < c; k++) printf(" %u:%u:%u:%u:%u:%u:%u", e[k].tag, e[k].kind, e[k].src, e[k].digit, e[k].vmin, e[k].cs, e[k].len);
            printf("\n");
        }
    }
    return 0;
}
"""

fails = 0
checked = 0


def ok(cond, name, extra=""):
    global fails, checked
    checked += 1
    if not cond or os.environ.get("VERBOSE"):
        print(("PASS " if cond else "FAIL ") + name + (("  [" + extra + "]") if extra else ""))
    if not cond:
        fails += 1


def build(src_text, td):
    with open(os.path.join(td, "clk_text.h"), "w") as f:
        f.write(src_text)
    with open(os.path.join(td, "h.c"), "w") as f:
        f.write(HARNESS)
    exe = os.path.join(td, "h")
    r = subprocess.run(["gcc", "-std=c99", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                        "-I", td, os.path.join(td, "h.c"), "-o", exe], capture_output=True, text=True)
    if r.returncode:
        return None, r.stderr
    return exe, ""


def run(exe, lines):
    r = subprocess.run([exe], input="\n".join(lines) + "\n", capture_output=True, text=True)
    return r.stdout.splitlines()


TABLES = [
    # (bytes, expected) -- a pick and a label, the editor's shape
    ([2, 5, 1, 3, 2, 0, 9, 2, 0, 3, 0x95, 58, 0x97], "2 5:1:3:2:0:0:0 9:2:0:0:0:0:3"),
    ([0], "0"),
    ([1, 5, 1, 3, 2], "-1"),                      # a torn pick
    ([1, 9, 2, 0, 5, 0x95], "-1"),                # a label longer than the table
    ([1, 9, 7], "-1"),                            # an unknown kind
]


def check(src_text, quiet=False):
    global fails, checked
    f0, c0 = fails, checked
    vec = json.load(open(VEC))["cases"]
    with tempfile.TemporaryDirectory() as td:
        exe, err = build(src_text, td)
        if not exe:
            ok(False, "clk_text.h compiles", err[:400])
            return fails - f0
        lines = ["F %d %d %s %s" % (c["cs"], len(c["prog"]), " ".join(str(b) for b in c["prog"]), " ".join(str(v) for v in c["tm"])) for c in vec]
        got = run(exe, lines)
        bad = [(c, g) for c, g in zip(vec, got) if c["out"] != g]
        ok(len(got) == len(vec) and not bad, "every vector writes what the editor writes (%d lines)" % len(vec),
           "; ".join("%s %s -> %r want %r" % (c["fmt"], c["tm"], g, c["out"]) for c, g in bad[:3]))
        fmts = sorted(set(c["fmt"] for c in vec))
        ok(len(fmts) >= 12 and any("%S" in f for f in fmts) and any("Do" in f for f in fmts), "the vectors hold the time, ordinals, years and weeks", ", ".join(fmts))
        tg = run(exe, ["T %d %s" % (len(b), " ".join(str(x) for x in b)) for b, _ in TABLES])
        for (b, want), g in zip(TABLES, tg):
            ok(g == want, "the table %s reads %s" % (b, want), g)
        long = run(exe, ["F 0 3 149 58 151 59 59 23 31 11 2026 4 364"])
        ok(long == ["23:59"], "a line writes the time at a year's last second", repr(long))
    if quiet:
        return fails - f0
    return fails - f0


MUTATIONS = [
    ("case 0x16: v = tm->hour % 12 ? tm->hour % 12 : 12;", "case 0x16: v = tm->hour % 12;"),
    ("if (b & 0x40) while", "if (0) while"),
    ("(r >= 11 && r <= 13) ? \"th\"", "(r >= 12 && r <= 13) ? \"th\""),
    ("case 0x13: v = tm->mday; w = 2; pad = ' ';", "case 0x13: v = tm->mday; w = 2;"),
    ("if (at + e->len > n) return -1;", ""),
    ("const int32_t thu = day - (t->wday + 6) % 7 + 3;", "const int32_t thu = day - t->wday + 3;"),
]


def main():
    src = open(SRC).read()
    if "--mutations" in sys.argv:
        dead = 0
        for a, b in MUTATIONS:
            if a not in src:
                print("FAIL mutation target missing: " + a)
                dead += 1
                continue
            global fails
            f0 = fails
            caught = check(src.replace(a, b), quiet=True)
            fails = f0
            print(("ok   " if caught else "LIVE ") + "mutation: " + a[:60])
            dead += 0 if caught else 1
        print("mutations: %d of %d caught" % (len(MUTATIONS) - dead, len(MUTATIONS)))
        sys.exit(1 if dead else 0)
    check(src)
    print(("FAIL " if fails else "all green ") + "host_clock_text_test: %d checks%s" % (checked, ", %d failed" % fails if fails else ""))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
