#!/usr/bin/env python3
"""v1.9.8: the LOC console verb (orb-os-net docs/specs/setup-location-verb.md).

    python3 tools/host_loc_test.py

  parse     main/net/orb_loc_core.c built with the system compiler: good lines (two decimals,
            six, none, the edges, "-" for no zone) and every hostile one (out-of-range lat/lon,
            more than six decimals or three integer digits, signs and spaces in the wrong place,
            a missing, empty or fourth field, control characters, an odd, non-hex, overlong or
            unprintable zone), each with its NAK word
  words     orb_home_set's refusals become not-ready and refused
  wired     orb_net.c's dispatcher answers LOC-ACK / LOC-NAK <word> through orb_home_set (the
            call POST /api/v1/home makes), with the zone table key for the browser's zone; the
            setup boot starts the home and the units; ORB-INFO ends in loc=1; the build has it
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NET = os.path.join(ROOT, "main", "net")

DRIVER = r"""
#include <stdio.h>
#include <string.h>
#include "orb_loc_core.h"
int main(void)
{
    char line[512];
    while (fgets(line, sizeof line, stdin)) {
        size_t n = strlen(line);
        if (n && line[n - 1] == '\n') line[--n] = 0;
        /* \\xNN in the test's line stands for that byte (control characters) */
        char in[512]; size_t j = 0;
        for (size_t i = 0; i < n; i++) {
            if (line[i] == '\\' && line[i + 1] == 'x') { unsigned v; sscanf(line + i + 2, "%2x", &v); in[j++] = (char)v; i += 3; }
            else in[j++] = line[i];
        }
        in[j] = 0;
        int32_t la = 7, lo = 7; char zone[ORB_LOC_ZONE_MAX + 1];
        const char *w = orb_loc_parse(in, &la, &lo, zone, sizeof zone);
        if (w) printf("NAK %s\n", w); else printf("OK %ld %ld %s\n", (long)la, (long)lo, zone);
        fflush(stdout);
    }
    printf("W %s %s %s\n", orb_loc_why_word("home not ready"), orb_loc_why_word("position out of range"),
           orb_loc_why_word(NULL) ? "x" : "null");
    char z[4];
    printf("S %s\n", orb_loc_parse("1 2 -", NULL, NULL, z, sizeof z) ? "refused" : "taken");
    return 0;
}
"""

HEX = lambda s: s.encode().hex()

CASES = [
    # good
    ("41.88 -87.63 " + HEX("America/Chicago"), "OK 41880000 -87630000 America/Chicago"),
    ("41.878113 -87.629799 -", "OK 41878113 -87629799 "),
    ("0 0 -", "OK 0 0 "),
    ("-90 180 -", "OK -90000000 180000000 "),
    ("90.000000 -180.0 " + HEX("Etc/GMT+5"), "OK 90000000 -180000000 Etc/GMT+5"),
    ("-33.87 151.21 " + HEX("Australia/Sydney").upper(), "OK -33870000 151210000 Australia/Sydney"),
    ("1.5 2.25 " + HEX("A" * 48), "OK 1500000 2250000 " + "A" * 48),
    # out of range, out of grammar
    ("90.000001 0 -", "NAK bad-place"),
    ("-90.5 0 -", "NAK bad-place"),
    ("0 180.000001 -", "NAK bad-place"),
    ("0 -181 -", "NAK bad-place"),
    ("0 1000 -", "NAK bad-place"),
    ("1.1234567 0 -", "NAK bad-place"),
    ("+1 0 -", "NAK bad-place"),
    ("1. 0 -", "NAK bad-place"),
    (".5 0 -", "NAK bad-place"),
    ("--1 0 -", "NAK bad-place"),
    ("1e1 0 -", "NAK bad-place"),
    ("0x1 0 -", "NAK bad-place"),
    ("nan 0 -", "NAK bad-place"),
    ("1,5 0 -", "NAK bad-place"),
    # fields
    ("", "NAK bad-place"),
    ("1 2", "NAK bad-place"),
    ("1 2 ", "NAK bad-place"),
    ("1  2 -", "NAK bad-place"),
    ("1 2 - extra", "NAK bad-place"),
    ("1 2 - ", "NAK bad-place"),
    (" 1 2 -", "NAK bad-place"),
    ("1\\x092 -", "NAK bad-place"),
    ("1\\x0d 2 -", "NAK bad-place"),
    ("1 2\\x00 -", "NAK bad-place"),
    # zones
    ("1 2 " + HEX("America/Chicago")[:-1], "NAK bad-zone"),
    ("1 2 zz", "NAK bad-zone"),
    ("1 2 " + HEX("A" * 49), "NAK bad-zone"),
    ("1 2 " + HEX("Bad Zone"), "NAK bad-zone"),
    ("1 2 " + HEX("Ame\x07rica"), "NAK bad-zone"),
    ("1 2 " + HEX("Zone\n"), "NAK bad-zone"),
    ("1 2 " + HEX("Zone;rm"), "NAK bad-zone"),
    ("1 2 00", "NAK bad-zone"),
    ("1 2 --", "NAK bad-zone"),
    ("1 2 " + "\\x01", "NAK bad-zone"),
]


def main():
    fails, n = [], [0]

    def check(ok, why):
        n[0] += 1
        if not ok:
            fails.append(why)
            print("FAIL  " + why)

    cc = next((c for c in ("cc", "gcc", "clang") if shutil.which(c)), None)
    if cc is None:
        print("SKIP  no C compiler: the LOC parser went unbuilt")
    else:
        with tempfile.TemporaryDirectory() as td:
            drv, exe = os.path.join(td, "d.c"), os.path.join(td, "d")
            open(drv, "w").write(DRIVER)
            p = subprocess.run([cc, "-std=c99", "-Wall", "-Wextra", "-Werror", "-I", NET, "-o", exe, drv,
                                os.path.join(NET, "orb_loc_core.c")], capture_output=True, text=True)
            check(p.returncode == 0, "orb_loc_core.c does not build: " + p.stderr[:400])
            if p.returncode == 0:
                r = subprocess.run([exe], input="".join(c[0] + "\n" for c in CASES), capture_output=True, text=True)
                out = r.stdout.splitlines()
                for (line, want), got in zip(CASES, out):
                    check(got == want, "LOC %r answered %r, want %r" % (line, got, want))
                check(len(out) == len(CASES) + 2, "the driver stopped early: %d lines" % len(out))
                check(out[-2] == "W not-ready refused null", "orb_home_set's refusals: %r" % out[-2])
                check(out[-1] == "S refused", "a NULL out pointer was taken: %r" % out[-1])

    net = open(os.path.join(NET, "orb_net.c"), encoding="utf-8").read()
    i = net.find('if (vlen == 3 && !memcmp(line, "LOC", 3)) {')
    check(i >= 0, "the dispatcher has no LOC verb")
    body = net[i:net.index("return true;\n    }", i)] if i >= 0 else ""
    check("orb_loc_parse(operand, &la, &lo, zone, sizeof zone)" in body, "LOC does not parse its operand with the core")
    check(re.search(r"orb_home_set\(la, lo, NULL, zi >= 0 \? orb_net_tz_key\(zi\) : NULL,\s*zone\[0\] \? zone : NULL\)", body)
          is not None, "LOC does not store through orb_home_set as POST /api/v1/home does")
    check("orb_net_tz_find_iana(zone)" in body, "LOC does not look the browser's zone up in the zone table")
    check('ESP_LOGI(TAG, "LOC-NAK %s", nak)' in body and 'ESP_LOGI(TAG, "LOC-ACK")' in body, "LOC's two answers")
    post = net[net.index("static esp_err_t h_home_post"):]
    post = post[:post.index("\n}\n")]
    check("orb_home_set(" in post, "POST /api/v1/home no longer stores through orb_home_set")
    info = open(os.path.join(NET, "orb_info_core.c"), encoding="utf-8").read()
    check('hw=%02x:%02x:%02x:%02x:%02x:%02x loc=1"' in info, "ORB-INFO does not end in loc=1")
    mc = open(os.path.join(ROOT, "main", "main.c"), encoding="utf-8").read()
    sb = mc[mc.index("static void setup_boot(void)"):]
    sb = sb[:sb.index("\n}\n")]
    check("orb_home_init();" in sb and "orb_units_init();" in sb, "the setup boot does not start the home and the units")
    check(sb.index("orb_home_init();") < sb.index("orb_net_start()"), "the home starts after the console can take LOC")
    cm = open(os.path.join(ROOT, "main", "CMakeLists.txt"), encoding="utf-8").read()
    check('"net/orb_loc_core.c"' in cm, "the build leaves orb_loc_core.c out")
    if fails:
        print("FAIL %d/%d loc checks" % (len(fails), n[0]))
        return 1
    print("ok %d/%d loc checks" % (n[0], n[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
