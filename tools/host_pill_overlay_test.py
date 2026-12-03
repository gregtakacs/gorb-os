#!/usr/bin/env python3
"""v1.9.8 (owner, 2026-11-28): the Studio Mode pill on every screen, Settings included.

    python3 tools/host_pill_overlay_test.py [--mutations]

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
  band     v1.9.16d F-glass (bench D2/D3, greg): the pill covered "your" in "Getting your designs"
           and the middle of the same-release knob question. The probe table and its read are
           lifted verbatim from orb_link_badge.c and driven; the menu and set-up register probes
  lower    v1.9.16e (greg: "the studio pill on every text/menu page should move further down so
           the text is not covered by it. On app pages ... it's in the right spot"): the pill no
           longer steps aside; orb_pill_place_y (orb_pill_core.c, built here) is driven with the
           word boxes of every text screen, read from the layout menu_view.c and setup_view.c set
           (titles, list rows, bodies of 1..5 lines, hints, the pairing number, the codes at every
           size, the message box), at the STUDIO width and the widest words: a place is found,
           lower than the app spot, LINK_CLEAR px off every box, all four corners on the glass.
           The badge's wiring (app spot unless a text screen is up; boxes from the laid-out
           screen; the pill, its keep-out box and pushed-frame copy moved together) is read from
           the source. --mutations: each listed fault must turn this red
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


BAND_DRIVER = r"""
#include <stdbool.h>
#include <stdio.h>
#define ESP_LOGE(tag, ...) (logs++)
#define TAG "t"
static int logs;
#define ORB_LINK_BAND_PROBES @N@
typedef bool (*orb_link_band_probe_t)(void);
@LIFTED@
static bool up_a, up_b;
static bool pa(void) { return up_a; }
static bool pb(void) { return up_b; }
static bool p3(void) { return false; }
static bool p4(void) { return false; }
static bool p5(void) { return true; }
int main(void)
{
    printf("empty %d\n", band_taken());
    orb_link_badge_band_probe(NULL);
    orb_link_badge_band_probe(pa);
    orb_link_badge_band_probe(pa);                  /* a repeat is one */
    orb_link_badge_band_probe(pb);
    printf("none %d\n", band_taken());
    up_a = true;  printf("a %d\n", band_taken());
    up_a = false; up_b = true; printf("b %d\n", band_taken());
    up_b = false; printf("off %d\n", band_taken());
    orb_link_badge_band_probe(p3);
    orb_link_badge_band_probe(p4);
    orb_link_badge_band_probe(p5);                  /* the table is full: said, not written */
    printf("full %d logs %d\n", band_taken(), logs);
    return 0;
}
"""


DISC = 466
# Montserrat line heights (the fonts sdkconfig.defaults ships); checked against LVGL's own files
# when the managed component is in the tree (an idf.py build fetched it)
LINE_H = {14: 16, 18: 21, 28: 30, 48: 52}


def font_line_heights(root):
    fd = os.path.join(root, "managed_components", "lvgl__lvgl", "src", "font")
    out = {}
    for sz in LINE_H:
        f = os.path.join(fd, "lv_font_montserrat_%d.c" % sz)
        if os.path.exists(f):
            m = re.search(r"\.line_height\s*=\s*(\d+)", open(f, encoding="utf-8").read())
            if m:
                out[sz] = int(m.group(1))
    return out


def qr_sides(glass_px, versions, quiet):
    """Every side a code of versions 1..versions takes on the glass: whole pixels a module."""
    return sorted({(glass_px // (v * 4 + 17 + 2 * quiet)) * (v * 4 + 17 + 2 * quiet)
                   for v in range(1, versions + 1)})


def text_screens(menu, setup):
    """Every text screen's word boxes, from the layout the sources set: [(name, [(x1,y1,x2,y2,what)])].
    Labels are centred like the pill, so each box spans the glass's width: only rows matter, and a
    box that wide is the strictest a centred pill can meet."""
    def num(rx, src, cast=int):
        m = re.search(rx, src)
        return cast(m.group(1)) if m else None
    full = lambda y1, y2, what: (0, y1, DISC - 1, y2, what)
    top_y = num(r"lv_obj_align\(s_title, LV_ALIGN_TOP_MID, 0, (\d+)\);", menu)
    rows = re.search(r"const int row_h = (\d+), row_w = (\d+), row_gap = (\d+), row_top = (\d+);", menu)
    row_n = num(r"#define ROW_MAX\s+(\d+)", menu)
    st_b = num(r"lv_obj_align\(s_status, LV_ALIGN_BOTTOM_MID, 0, -(\d+)\);", menu)
    hi_b = num(r"lv_obj_align\(s_hint, LV_ALIGN_BOTTOM_MID, 0, -(\d+)\);", menu)
    pair_y = num(r"lv_obj_align\(s_pair_lbl, LV_ALIGN_TOP_MID, 0, (\d+)\);", menu)
    qr_px = num(r"#define QR_GLASS_PX (\d+)", menu)
    nb = re.search(r"lv_obj_set_size\(s_note_box, (\d+), (\d+)\);\s*lv_obj_align\(s_note_box, LV_ALIGN_CENTER, 0, (-?\d+)\);", menu)
    if None in (top_y, rows, row_n, st_b, hi_b, pair_y, qr_px, nb):
        return []
    row_h, _, row_gap, row_top = (int(g) for g in rows.groups())
    L = LINE_H
    title = lambda sz: full(top_y, top_y + L[sz] - 1, "the %d px title" % sz)
    status = lambda k: full(DISC - st_b - k * L[14], DISC - st_b - 1, "the %d-line body" % k)
    hint = lambda k: full(DISC - hi_b - k * L[14], DISC - hi_b - 1, "the %d-line hint" % k)
    row_boxes = [full(row_top + i * (row_h + row_gap), row_top + i * (row_h + row_gap) + row_h - 1,
                      "list row %d" % (i + 1)) for i in range(row_n)]
    code = full(DISC // 2 - qr_px // 2, DISC // 2 - qr_px // 2 + qr_px - 1, "the %d px code" % qr_px)
    nw, nh, noff = (int(g) for g in nb.groups())
    note = full(DISC // 2 + noff - nh // 2, DISC // 2 + noff - nh // 2 + nh - 1, "the message box")
    pair = full(pair_y, pair_y + L[48] - 1, "the pairing number")
    sc = []
    for k in (1, 2):
        sc.append(("Settings list page, hint %d line(s)" % k, [title(14)] + row_boxes + [status(1), hint(k)]))
        sc.append(("Settings list with a message box, hint %d line(s)" % k, [title(14), note, hint(k)]))
        sc.append(("the SETTINGS landing" if k == 1 else "the SETTINGS landing, 2-line hint", [title(48), hint(k)]))
        sc.append(("the about code, hint %d line(s)" % k, [title(14), code, status(1), hint(k)]))
        sc.append(("the link code, hint %d line(s)" % k, [title(28), code, status(1), hint(k)]))
        sc.append(("the moved card, hint %d line(s)" % k, [title(48), code, status(1), hint(k)]))
    for body in range(1, 6):
        sc.append(("'Getting your designs' landing, %d-line body" % body, [title(28), status(body), hint(1)]))
        sc.append(("a knob question with a 48 px title, %d-line body" % body, [title(48), status(body), hint(1)]))
        sc.append(("the same-release question (28 px title), %d-line body" % body, [title(28), status(body), hint(2)]))
        sc.append(("the pairing card, %d-line body" % body, [title(48), pair, status(body)]))
        sc.append(("the reset card, %d-line body" % body, [title(48), status(body), hint(1)]))
        sc.append(("the USB share card, %d-line body" % body, [title(48), status(body)]))
    # set-up: labels centred on the glass's middle at their offsets, the code centred +off
    sl = dict(re.findall(r"s_(title|hint|alt)\s*= label\(s_box, &lv_font_montserrat_(\d+), 0x[0-9A-Fa-f]+, (-?\d+)\);", setup) and
              [(m[0], (int(m[1]), int(m[2]))) for m in
               re.findall(r"s_(title|hint|alt)\s*= label\(s_box, &lv_font_montserrat_(\d+), 0x[0-9A-Fa-f]+, (-?\d+)\);", setup)])
    sq = num(r"#define QR_GLASS_PX\s+(\d+)", setup)
    sv = num(r"#define QR_VER_MAX\s+(\d+)", setup)
    sqz = num(r"#define QR_QUIET\s+(\d+)", setup)
    soff = num(r"lv_obj_align\(s_img, LV_ALIGN_CENTER, 0, (-?\d+)\);", setup)
    if len(sl) != 3 or None in (sq, sv, sqz, soff) or any(sz not in L for sz, _ in sl.values()):
        return []
    def mid(name, k=1, what=None):
        sz, off = sl[name]
        h = k * L[sz]
        y1 = DISC // 2 + off - h // 2
        return full(y1, y1 + h - 1, what or "set-up's %s (%d px)" % (name, sz))
    for side in qr_sides(sq, sv, sqz):
        y1 = DISC // 2 + soff - side // 2
        sc.append(("the set-up screen, a %d px code" % side,
                   [mid("title"), full(y1, y1 + side - 1, "set-up's %d px code" % side), mid("hint"), mid("alt")]))
    # set-up's knob question and erase card: the hint, 330 px wide, wraps about the middle
    t_sz, t_off = sl["title"]
    for k in range(1, 6):
        h = k * L[18]
        sc.append(("set-up's knob question, %d-line body" % k,
                   [mid("title"), full(DISC // 2 - h // 2, DISC // 2 - h // 2 + h - 1, "the %d-line question" % k),
                    mid("alt")]))
    return sc


PLACE_DRIVER = r"""
#include <stdio.h>
#include "orb_pill_core.h"
@CASES@
int main(void)
{
    for (int i = 0; i < NCASES; i++)
        printf("%d\n", orb_pill_place_y(cases[i].b, cases[i].n, @W@, @H@, @TOP@, 466, @CLEAR@));
    return 0;
}
"""


def build_run(cc, drv_src):
    with tempfile.TemporaryDirectory() as td:
        drv, exe = os.path.join(td, "p.c"), os.path.join(td, "p")
        open(drv, "w").write(drv_src)
        p = subprocess.run([cc, "-std=c99", "-Wall", "-Wextra", "-Werror", "-I", APP, "-o", exe, drv,
                            os.path.join(APP, "orb_pill_core.c")], capture_output=True, text=True)
        if p.returncode != 0:
            print("FAIL  the placement driver does not build: " + p.stderr[:400])
            return []
        r = subprocess.run([exe], capture_output=True, text=True, timeout=30)
        return [int(x) for x in r.stdout.split()]


def place_all(cc, screens, w, h, top, clear):
    decl = []
    for i, (_, bands) in enumerate(screens):
        decl.append("static const orb_pill_band_t b%d[] = { %s };" % (
            i, ", ".join("{%d, %d, %d, %d}" % b[:4] for b in bands)))
    decl.append("static const struct { const orb_pill_band_t *b; int n; } cases[] = { %s };" % ", ".join(
        "{ b%d, %d }" % (i, len(bands)) for i, (_, bands) in enumerate(screens)))
    decl.append("#define NCASES %d" % len(screens))
    src = (PLACE_DRIVER.replace("@CASES@", "\n".join(decl)).replace("@W@", str(w)).replace("@H@", str(h))
           .replace("@TOP@", str(top)).replace("@CLEAR@", str(clear)))
    return build_run(cc, src)


CORE_DRIVER = r"""
#include <stdio.h>
#include "orb_pill_core.h"
int main(void)
{
    const orb_pill_band_t top[] = { { 0, 58, 465, 81 } };
    const orb_pill_band_t two[] = { { 0, 58, 465, 81 }, { 0, 86, 465, 120 } };
    const orb_pill_band_t side[] = { { 0, 58, 150, 81 } };          /* off to the left of an 80 px pill */
    const orb_pill_band_t all[] = { { 0, 0, 465, 465 } };
    const orb_pill_band_t empty[] = { { 10, 60, 5, 90 } };          /* x2 < x1: no box */
    const orb_pill_band_t above[] = { { 0, 10, 465, 54 } };         /* ends exactly 4 px above y 58 */
    const orb_pill_band_t below[] = { { 0, 85, 465, 100 } };        /* starts exactly 4 px under 58+24 */
    const orb_pill_band_t late[] = { { 0, 0, 10, 5 }, { 0, 58, 465, 81 } };   /* the clash is the 2nd */
    printf("%d %d %d %d\n", orb_pill_place_y(above, 1, 80, 24, 58, 466, 4),
           orb_pill_place_y(below, 1, 80, 24, 58, 466, 4), orb_pill_place_y(late, 2, 80, 24, 58, 466, 4),
           orb_pill_place_y(above, 1, 80, 24, 58, 466, 3));
    printf("%d %d %d %d %d %d %d %d %d %d %d\n",
           orb_pill_place_y(NULL, 0, 80, 24, 58, 466, 4),       /* nothing: its spot */
           orb_pill_place_y(NULL, 0, 80, 24, 0, 466, 4),        /* from 0: the first y inside the disc */
           orb_pill_place_y(top, 1, 80, 24, 58, 466, 4),        /* under the band, 4 px clear */
           orb_pill_place_y(top, 1, 80, 24, 58, 466, 0),        /* no margin: right under it */
           orb_pill_place_y(two, 2, 80, 24, 58, 466, 4),        /* a 4 px gap is no room: under both */
           orb_pill_place_y(side, 1, 80, 24, 58, 466, 4),       /* not in its columns: its spot */
           orb_pill_place_y(all, 1, 80, 24, 58, 466, 4),        /* no room anywhere */
           orb_pill_place_y(empty, 1, 80, 24, 58, 466, 4),      /* an empty box is nothing */
           orb_pill_place_y(top, 1, 0, 24, 58, 466, 4),         /* bad sizes */
           orb_pill_place_y(NULL, 1, 80, 24, 58, 466, 4),
           orb_pill_place_y(NULL, 0, 80, 24, 450, 466, 4));    /* the foot of the glass: no fit */
    return 0;
}
"""
# the first y an 80 x 24 box centred on the 466 disc has all four corners inside it is 3
CORE_WANT = [59, 105, 86, 58, 58, 3, 86, 82, 125, 58, -1, 58, -1, -1, -1]


def place_cases(cc):
    return build_run(cc, CORE_DRIVER)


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
    # ---- v1.9.16d F-glass: the text screens register; the probe table still reads as asked ----
    probe_fn = fn_body(badge, "orb_link_badge_band_probe") or ""
    taken_fn = fn_body(badge, "band_taken") or ""
    nprobes = re.search(r"#define ORB_LINK_BAND_PROBES\s+(\d+)",
                        open(os.path.join(APP, "orb_link_badge.h"), encoding="utf-8").read())
    check(bool(probe_fn and taken_fn and nprobes), "the band probe table is not in orb_link_badge.c/.h")
    if cc and probe_fn and taken_fn and nprobes:
        lifted = ("static orb_link_band_probe_t s_band[ORB_LINK_BAND_PROBES];\n"
                  "void orb_link_badge_band_probe(orb_link_band_probe_t taken)\n" + probe_fn +
                  "\nstatic bool band_taken(void)\n" + taken_fn + "\n")
        drv = BAND_DRIVER.replace("@LIFTED@", lifted).replace("@N@", "4")
        with tempfile.TemporaryDirectory() as td:
            src_c, exe = os.path.join(td, "b.c"), os.path.join(td, "b")
            open(src_c, "w").write(drv)
            p = subprocess.run([cc, "-std=c99", "-Wall", "-Wextra", "-Werror", "-o", exe, src_c],
                               capture_output=True, text=True)
            check(p.returncode == 0, "the lifted band probe does not build: " + p.stderr[:400])
            out = subprocess.run([exe], capture_output=True, text=True).stdout.split("\n") if p.returncode == 0 else []
            check(out[:6] == ["empty 0", "none 0", "a 1", "b 1", "off 0", "full 0 logs 1"],
                  "F-glass: the band probes do not read as asked (none free, any one takes it, a repeat "
                  "is one, a full table says so and keeps out the fifth): %r" % out[:6])
    check("s_tick = lv_timer_create(badge_tick, LINK_MS, NULL);" in badge and
          "if (s_tick) lv_timer_ready(s_tick);" in (fn_body(badge, "orb_link_badge_band_poke") or ""),
          "F-glass: a poke does not run the badge's tick at once")
    menu = open(os.path.join(MAIN, "menu", "menu_view.c"), encoding="utf-8").read()
    mb = fn_body(menu, "menu_band_taken") or ""
    check(re.search(r"return s_scr && lv_screen_active\(\) == s_scr && !theme_strip_active\(\);", mb) is not None,
          "16e pill: the menu's probe is not 'this screen is the glass' (every list page, card, question "
          "and the landing), with the theme strip's pictures left to the app spot: %r" % mb)
    check(re.search(r"s_scr = lv_obj_create\(NULL\);\s*if \(!s_scr\) return ESP_ERR_NO_MEM;\s*"
                    r"orb_link_badge_band_probe\(menu_band_taken\);", menu) is not None and
          "orb_link_badge_band_poke();" in "\n".join((fn_body(menu, "repaint") or "").split("\n")[:3]),
          "F-glass: the menu does not register its probe at init and poke at each repaint")
    setup = open(os.path.join(MAIN, "setup", "setup_view.c"), encoding="utf-8").read()
    check("orb_link_badge_band_probe(setup_band_taken);" in setup and
          "lv_screen_active() == s_scr" in (fn_body(setup, "setup_band_taken") or ""),
          "F-glass: set-up does not register its probe")

    # ---- v1.9.16e (greg): on a text screen the pill moves lower, clear of every word ----
    check("want[0] = '\\0'" not in tick and "band_taken()) want" not in tick,
          "16e pill: the badge still steps aside (hides) on a text screen instead of moving lower")
    py = fn_body(badge, "pill_y") or ""
    check(re.search(r"if \(!band_taken\(\)\) return LINK_TOP;", py) is not None and
          "bands_of(scr, b, &n, 0);" in py and
          "return orb_pill_place_y(b, n, w, LINK_H, LINK_TOP, SCREEN_WIDTH, LINK_CLEAR);" in py and
          py.find("lv_obj_update_layout(scr);") >= 0 and
          py.find("lv_obj_update_layout(scr);") < py.find("bands_of("),
          "16e pill: pill_y does not keep LINK_TOP on an app's glass and place it from the active text "
          "screen's laid-out words otherwise")
    bo = fn_body(badge, "bands_of") or ""
    check(all(w in bo for w in ("if (!c || lv_obj_is_hidden(c)) continue;", "&lv_label_class",
                                "if (!t || !t[0]) continue;", "&lv_image_class", "lv_image_get_scale(c)",
                                "lv_area_get_width(&a) * sc / 256", "lv_area_get_height(&a) * sc / 256",
                                "w >= SCREEN_WIDTH * 3 / 4) continue;",
                                "bands_of(c, b, n, depth + 1)", "*n == before")),
          "16e pill: bands_of does not read words, codes as drawn and worded rows, skipping hidden ones")
    tk = tick
    i_y, i_al = tk.find("const int y = pill_y("), tk.find("lv_obj_align(s_pill, LV_ALIGN_TOP_MID, 0, y);")
    i_same = tk.find("if (!strcmp(want, s_shown) && y == s_shown_y) return;")
    i_neg = tk.find("if (y < 0) {")
    check(0 <= i_y < i_same < i_neg < i_al < tk.find("gfx_keepout_set(GFX_KO_LINK, a.x1, a.y1, a.x2, a.y2);")
          < tk.find("plane_make(&a, want);"),
          "16e pill: the tick does not place the pill (and its keep-out box and pushed-frame copy) at the "
          "y it chose each time the words or the place change")
    check("lv_obj_align(s_pill, LV_ALIGN_TOP_MID, 0, LINK_TOP);" in (fn_body(badge, "orb_link_badge_init") or ""),
          "the pill no longer starts at its app spot (LINK_TOP)")

    lt = int(re.search(r"#define LINK_TOP\s+(\d+)", badge).group(1)) if re.search(r"#define LINK_TOP\s+(\d+)", badge) else None
    lh = int(re.search(r"#define LINK_H\s+(\d+)", badge).group(1)) if re.search(r"#define LINK_H\s+(\d+)", badge) else None
    lw = int(re.search(r"#define LINK_W\s+(\d+)", badge).group(1)) if re.search(r"#define LINK_W\s+(\d+)", badge) else None
    lc = int(re.search(r"#define LINK_CLEAR\s+(\d+)", badge).group(1)) if re.search(r"#define LINK_CLEAR\s+(\d+)", badge) else None
    check(None not in (lt, lh, lw, lc) and lc >= 2, "16e pill: LINK_TOP/LINK_H/LINK_W/LINK_CLEAR missing (clear >= 2 px)")
    screens = text_screens(menu, setup)
    qr_menu = re.search(r"#define QR_GLASS_PX (\d+)", menu)
    check(bool(qr_menu) and int(qr_menu.group(1)) < 466 * 3 // 4,
          "16e pill: a code as wide as a theme preview would read as a backdrop (bands_of's 3/4 rule)")
    check(len(screens) >= 20, "16e pill: the text screens could not be read from the sources (%d)" % len(screens))
    if cc and None not in (lt, lh, lw, lc) and screens:
        for pw in sorted({lw, 150}):                        # STUDIO, and "receiving 1/3 43%"
            got = place_all(cc, screens, pw, lh, lt, lc)
            check(len(got) == len(screens), "16e pill: the placement driver did not answer every screen")
            for (name, bands), y in zip(screens, got):
                check(y >= 0, "16e pill (%d px): no clear place on %s" % (pw, name))
                if y < 0:
                    continue
                check(y > lt, "16e pill (%d px): on %s it does not stand lower than its app spot (y=%d)" % (pw, name, y))
                x1 = (DISC - pw) // 2
                for (bx1, by1, bx2, by2, what) in bands:
                    hit = not (x1 + pw - 1 < bx1 or x1 > bx2 or y + lh - 1 < by1 or y > by2)
                    check(not hit, "16e pill (%d px): on %s at y=%d it covers %s (%d..%d)" % (pw, name, y, what, by1, by2))
                    near = not (x1 + pw - 1 + lc < bx1 or x1 - lc > bx2 or y + lh - 1 + lc < by1 or y - lc > by2)
                    check(not near, "16e pill (%d px): on %s at y=%d it is closer than %d px to %s" % (pw, name, y, lc, what))
                r = DISC / 2.0
                for cx in (x1 + 0.5, x1 + pw - 0.5):
                    for cy in (y + 0.5, y + lh - 0.5):
                        check((cx - r) ** 2 + (cy - r) ** 2 <= r * r,
                              "16e pill (%d px): on %s at y=%d a corner leaves the glass" % (pw, name, y))
        # the core itself: no bands, the first in-disc y; a band at the spot pushes it under; a glass
        # full of words gives -1; the margin counts; bad sizes give -1
        core = place_cases(cc)
        check(core == CORE_WANT, "16e pill: orb_pill_place_y's own cases: %r (want %r)" % (core, CORE_WANT))
    cm = open(os.path.join(MAIN, "CMakeLists.txt"), encoding="utf-8").read()
    check('"app/orb_pill_core.c"' in cm, "the build leaves orb_pill_core.c out")
    if fails:
        print("FAIL %d/%d pill-overlay checks" % (len(fails), n[0]))
        return 1
    print("ok %d/%d pill-overlay checks" % (n[0], n[0]))
    return 0


# v1.9.16e: each fault below must turn the suite red (python3 tools/host_pill_overlay_test.py --mutations)
MUTANTS = [
    ("the pill steps aside again", "app/orb_link_badge.c",
     "    const int y = pill_y((int)lv_obj_get_width(s_pill));",
     "    const int y = band_taken() ? -1 : pill_y((int)lv_obj_get_width(s_pill));"),
    ("the pill stays in the title band on text screens", "app/orb_link_badge.c",
     "    if (!band_taken()) return LINK_TOP;", "    if (true) return LINK_TOP;"),
    ("the pill is placed but not moved", "app/orb_link_badge.c",
     "    lv_obj_align(s_pill, LV_ALIGN_TOP_MID, 0, y);", "    (void)0;"),
    ("a new place on the same words is never shown", "app/orb_link_badge.c",
     "if (!strcmp(want, s_shown) && y == s_shown_y) return;", "if (!strcmp(want, s_shown)) return;"),
    ("code images count unscaled", "app/orb_link_badge.c",
     "lv_area_get_width(&a) * sc / 256", "lv_area_get_width(&a)"),
    ("worded rows are not boxes", "app/orb_link_badge.c",
     "if (depth < 3) bands_of(c, b, n, depth + 1);", "(void)depth;"),
    ("no margin", "app/orb_pill_core.c",
     "            if (x2 + margin < b->x1 || x1 - margin > b->x2) continue;\n"
     "            if (y + h - 1 + margin < b->y1 || y - margin > b->y2) continue;",
     "            if (x2 < b->x1 || x1 > b->x2) continue;\n"
     "            if (y + h - 1 < b->y1 || y > b->y2) continue;"),
    ("an off-by-one overlap", "app/orb_pill_core.c",
     "if (y + h - 1 + margin < b->y1 || y - margin > b->y2) continue;",
     "if (y + h - 1 + margin <= b->y1 || y - margin >= b->y2) continue;"),
    ("the disc is not checked", "app/orb_pill_core.c",
     "        if (!box_in_disc(x1, y, w, h, disc)) continue;", "        (void)box_in_disc;"),
    ("the jump skips a free gap", "app/orb_pill_core.c",
     "        y = bands[clash].y2 + margin;", "        y = bands[clash].y2 + margin + 20;"),
    ("a clash is not looked for past the first band", "app/orb_pill_core.c",
     "        for (int i = 0; i < n && clash < 0; i++) {", "        for (int i = 0; i < n && i < 1; i++) {"),
    ("hidden words count", "app/orb_link_badge.c",
     "if (!c || lv_obj_is_hidden(c)) continue;", "if (!c) continue;"),
    ("an empty label counts as words", "app/orb_link_badge.c",
     "            if (!t || !t[0]) continue;", "            (void)t;"),
    ("no room reads as the top", "app/orb_pill_core.c",
     "    }\n    return -1;\n}\n", "    }\n    return y_from;\n}\n"),
    ("the menu's list pages keep the pill in the title band", "menu/menu_view.c",
     "    return s_scr && lv_screen_active() == s_scr && !theme_strip_active();",
     "    return s_scr && lv_screen_active() == s_scr && !s_armed && !theme_strip_active();"),
    ("the theme strip moves the pill", "menu/menu_view.c",
     "    return s_scr && lv_screen_active() == s_scr && !theme_strip_active();",
     "    return s_scr && lv_screen_active() == s_scr;"),
    ("set-up never registers", "setup/setup_view.c",
     "    orb_link_badge_band_probe(setup_band_taken);   /* F-glass */", "    (void)setup_band_taken;"),
]


def run_mutants():
    global ROOT, APP, MAIN
    import contextlib
    import io
    survived = 0
    real = (ROOT, APP, MAIN)
    for name, rel, old, new in MUTANTS:
        path = os.path.join(real[2], rel)
        src = open(path, encoding="utf-8").read()
        if src.count(old) != 1:
            print("MUTANT-STALE %s: the anchor is in %s %dx, not once" % (name, rel, src.count(old)))
            survived += 1
            continue
        with tempfile.TemporaryDirectory() as td:
            shutil.copytree(real[2], os.path.join(td, "main"))
            open(os.path.join(td, "main", rel), "w", encoding="utf-8").write(src.replace(old, new))
            ROOT, APP, MAIN = td, os.path.join(td, "main", "app"), os.path.join(td, "main")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = main()
            ROOT, APP, MAIN = real
        first = next((l for l in buf.getvalue().splitlines() if l.startswith("FAIL  ")), "")
        if rc == 0:
            print("SURVIVED %s" % name)
            survived += 1
        else:
            print("killed   %s: %s" % (name, first[6:110]))
    print("%s: %d/%d pill mutants killed" % ("MUTATION TEST PASSED" if not survived else "MUTATION TEST FAILED",
                                            len(MUTANTS) - survived, len(MUTANTS)))
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(run_mutants() if "--mutations" in sys.argv else main())
