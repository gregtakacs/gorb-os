#!/usr/bin/env python3
"""v1.9.8 (owner, 2026-11-28): the Studio Mode pill on every screen, Settings included.

    python3 tools/host_pill_overlay_test.py

The pill is an LVGL object on the top layer, so every LVGL screen (the menu, the Settings pages,
set-up, the apps) shows it. The views that hold the glass and push whole frames they compose
themselves through display_fx_frame_try (the carousel, its Settings card above all, and the theme
strip) painted over it: the pill was gone for as long as they stood.

  core     main/app/orb_pill_core.c, built with the system compiler: the capsule test (the
           straight middle in, the corners out, symmetric), and the row blit (only the plane's
           pixels inside the capsule are written, clipped to the frame, nothing for NULLs)
  wired    every function in main/ handed to display_fx_frame_try ends by laying the pill over
           its rows (orb_link_badge_overlay), so no frame-pushing view can drop it again; the
           badge makes the plane when the pill shows or changes words and drops it when it hides
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "main", "app")
MAIN = os.path.join(ROOT, "main")

DRIVER = r"""
#include <stdio.h>
#include <string.h>
#include "orb_pill_core.h"
int main(void)
{
    /* the capsule: one row per line, '#' inside */
    for (int y = 0; y < 24; y++) {
        for (int x = 0; x < 80; x++) putchar(orb_pill_inside(x, y, 80, 24) ? '#' : '.');
        putchar('\n');
    }
    printf("edge %d %d %d %d %d\n", orb_pill_inside(-1, 5, 80, 24), orb_pill_inside(80, 5, 80, 24),
           orb_pill_inside(5, 24, 80, 24), orb_pill_inside(0, 0, 0, 24), orb_pill_inside(0, 0, 80, 0));
    /* the blit: a 10 x 6 plane of 0x1234 onto a 0-filled 20 wide frame, rows 2..9 of it, the
       plane at (15, 3): clipped at x = 20 */
    static uint16_t plane[60], dst[20 * 8];
    for (int i = 0; i < 60; i++) plane[i] = 0x1234;
    memset(dst, 0, sizeof dst);
    orb_pill_blit_rows(plane, 15, 3, 10, 6, 2, 8, dst, 20);
    for (int r = 0; r < 8; r++) {
        for (int x = 0; x < 20; x++) putchar(dst[r * 20 + x] == 0x1234 ? '#' : dst[r * 20 + x] ? '?' : '.');
        putchar('\n');
    }
    orb_pill_blit_rows(NULL, 0, 0, 10, 6, 0, 8, dst, 20);
    orb_pill_blit_rows(plane, 0, 0, 10, 6, 0, 8, NULL, 20);
    orb_pill_blit_rows(plane, 0, 0, 0, 6, 0, 8, dst, 20);
    puts("survived");
    return 0;
}
"""


def fn_body(src, name):
    m = re.search(r"\n(?:static\s+)?(?:bool|void|esp_err_t|int)\s+%s\s*\([^)]*\)\s*\{" % re.escape(name), src)
    if not m:
        return None
    i, depth = m.end() - 1, 0
    for j in range(i, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
    return None


def main():
    fails, n = [], [0]

    def check(ok, why):
        n[0] += 1
        if not ok:
            fails.append(why)
            print("FAIL  " + why)

    cc = next((c for c in ("cc", "gcc", "clang") if shutil.which(c)), None)
    if cc is None:
        print("SKIP  no C compiler: the capsule went unbuilt")
    else:
        with tempfile.TemporaryDirectory() as td:
            drv, exe = os.path.join(td, "d.c"), os.path.join(td, "d")
            open(drv, "w").write(DRIVER)
            p = subprocess.run([cc, "-std=c99", "-Wall", "-Wextra", "-Werror", "-I", APP, "-o", exe, drv,
                                os.path.join(APP, "orb_pill_core.c")], capture_output=True, text=True)
            check(p.returncode == 0, "orb_pill_core.c does not build: " + p.stderr[:400])
            out = subprocess.run([exe], capture_output=True, text=True).stdout.splitlines() if p.returncode == 0 else []
            if out:
                cap = out[:24]
                check(all(r == r[::-1] for r in cap) and cap == cap[::-1], "the capsule is not symmetric")
                check(cap[12] == "#" * 80 and cap[11] == "#" * 80, "the centre rows are not full width")
                check(cap[0][0] == "." and cap[0][79] == "." and cap[23][0] == "." and cap[23][79] == ".",
                      "a corner pixel is inside the capsule")
                check(all(r[12:68] == "#" * 56 for r in cap), "the straight middle has a hole")
                check(cap[0].count("#") < 80 and cap[0].count("#") > 40, "the top row's ends are not rounded: %r" % cap[0])
                check(out[24] == "edge 0 0 0 0 0", "outside the box or a zero size counts as inside: " + out[24])
                blit = out[25:33]
                check(blit[0] == "." * 20 and blit[7] == "." * 20, "the blit wrote rows outside the plane: %r" % blit)
                check(all(r[:15] == "." * 15 for r in blit), "the blit wrote left of the plane")
                check(blit[3][15:] == "#####", "the plane's middle row, clipped at the frame's edge: %r" % blit[3])
                check(blit[1][15] == ".", "the plane's corner was written outside its capsule: %r" % blit[1])
                check(out[-1] == "survived", "a NULL plane, frame or zero size crashed the blit")

    # ---- the wiring: every frame-pushing view lays the pill ----
    callers = []
    for dp, _, fs in os.walk(MAIN):
        for f in fs:
            if not f.endswith(".c"):
                continue
            path = os.path.join(dp, f)
            src = open(path, encoding="utf-8").read()
            if re.search(r"esp_err_t\s+display_fx_frame_try\s*\(", src):
                continue                                   # the definition itself
            for m in re.finditer(r"display_fx_frame_try\(\s*(\w+)\s*,", src):
                callers.append((os.path.relpath(path, ROOT), m.group(1), src))
    check(len(callers) >= 3, "fewer frame-pushing composers than the carousel's two and the theme strip's: %r"
          % [(a, b) for a, b, _ in callers])
    for path, fn, src in callers:
        body = fn_body(src, fn)
        check(body is not None, "%s: %s is not found" % (path, fn))
        if body:
            last = [l.strip() for l in body.strip("{}").strip().splitlines() if l.strip()][-1]
            check(last.startswith("orb_link_badge_overlay(y0, rows, dst, "),
                  "%s: %s does not end by laying the Studio Mode pill over its rows (last: %r)" % (path, fn, last))
    badge = open(os.path.join(APP, "orb_link_badge.c"), encoding="utf-8").read()
    tick = fn_body(badge, "badge_tick") or ""
    check("plane_hide();" in tick.split("if (!want[0])")[1].split("return;")[0] if "if (!want[0])" in tick else False,
          "the badge does not drop the plane when the pill hides")
    check(tick.rstrip("}").strip().splitlines()[-1].strip().startswith("plane_make(&a, want);") if tick else False,
          "the badge does not make the plane each time the pill shows or changes words")
    cm = open(os.path.join(MAIN, "CMakeLists.txt"), encoding="utf-8").read()
    check('"app/orb_pill_core.c"' in cm, "the build leaves orb_pill_core.c out")
    if fails:
        print("FAIL %d/%d pill-overlay checks" % (len(fails), n[0]))
        return 1
    print("ok %d/%d pill-overlay checks" % (n[0], n[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
