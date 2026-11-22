#!/usr/bin/env python3
"""Host suite for orb_label_compose_arc (main/stage/orb_label.c): a label round an arc
(docs/specs/clock-text-design.md §5.2).

    python3 tools/host_label_arc_test.py [--mutations]

The shipped orb_label.c compiles with gcc against a synthetic coverage font: 'A' a block two
columns wide and three rows tall (its top half), 'B' five wide and six tall, the rest absent. A glowing font (clock-text: glow baked into the cells, the
ink inset by the font's halo) keeps its glyphs' advances and places. The checks read the plane back:
a line along the top sits on the circle's top, centred on its zero and reading left to right;
the same line along the bottom (a negative radius) sits on the circle's foot and still reads
left to right (upright); a line centred at 3 o'clock runs down the right; no radius draws
nothing but the panel; a line off the plane is clipped, never written outside it; with no
panel (a clear one ships as an empty frame) the line lands on a cleared plane, a clear panel's
pixels byte for byte.
--mutations breaks guarded lines in a private copy and expects a check to fail.
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "main", "stage", "orb_label.c")
INC = ["-I", os.path.join(ROOT, "main", "stage"), "-I", os.path.join(ROOT, "main", "art")]

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "orb_label.h"

#define CW 6
#define CH 8
static uint8_t cells[2][CW * CH];
int main(int argc, char **argv) {
    (void)argc;
    int pw = atoi(argv[1]), ph = atoi(argv[2]), cx = atoi(argv[3]), cy = atoi(argv[4]), r = atoi(argv[5]), z = atoi(argv[6]);
    const char *text = argv[7];
    const int halo = argc > 8 ? atoi(argv[8]) : 0;     /* a glowing font: bodies inset by halo, a faint ring round them */
    static uint8_t hcells[2 * 16 * 16];
    for (int g = 0; g < 2; g++)
        for (int y = 1; y < (g ? 7 : 4); y++)                    /* A: the top half only */
            for (int x = 0; x < (g ? 5 : 2); x++) cells[g][y * CW + x] = 255;
    orb_font_t f; memset(&f, 0, sizeof f);
    f.w = CW; f.h = CH; f.n = 95; f.bpp = 1; f.c0 = f.c1 = 0xFFFF; f.space = 3; f.track = 1;
    f.sparse = true; memset(f.rank, ORB_GLYPH_NONE, sizeof f.rank);
    f.rank['A' - 0x20] = 0; f.rank['B' - 0x20] = 1;
    f.glyphs = &cells[0][0];
    if (halo) {
        const int W = CW + 2 * halo, H = CH + 2 * halo;
        for (int g = 0; g < 2; g++) for (int y = 0; y < H; y++) for (int x = 0; x < W; x++) {
            const int sx = x - halo, sy = y - halo;
            const int body = sx >= 0 && sy >= 0 && sx < CW && sy < CH && cells[g][sy * CW + sx];
            int near = 0;
            for (int dy = -halo; dy <= halo && !near; dy++) for (int dx = -halo; dx <= halo; dx++) {
                const int qx = sx + dx, qy = sy + dy;
                if (qx >= 0 && qy >= 0 && qx < CW && qy < CH && cells[g][qy * CW + qx]) { near = 1; break; }
            }
            hcells[g * W * H + y * W + x] = body ? 255 : near ? 60 : 0;
        }
        f.w = W; f.h = H; f.glyphs = hcells; f.halo = (uint8_t)halo;
    }
    if (argc > 9 && !strcmp(argv[9], "adv")) { orb_font_measure(&f); printf("ADV %d %d\n", f.adv['A' - 0x20], f.adv['B' - 0x20]); return 0; }
    if (argc > 9 && !strcmp(argv[9], "line")) {
        size_t nn = (size_t)pw * ph * 3; uint8_t *pl = calloc(nn, 1);
        orb_label_compose(pl, pw, ph, NULL, &f, text, 3, 0, 1);   /* start-aligned in a 3 px pad: the glow reaches past it */
        for (int y = 0; y < ph; y++) for (int x = 0; x < pw; x++) { int a = pl[(size_t)pw * ph * 2 + (size_t)y * pw + x]; if (a) printf("%d %d %d\n", x, y, a); }
        printf("END\n"); return 0;
    }
    if (argc > 9 && !strcmp(argv[9], "nopanel")) {   /* a label with no panel (an empty frame) */
        size_t nn = (size_t)pw * ph * 3; uint8_t *want = calloc(nn, 1), *clr = calloc(nn, 1), *pl = malloc(nn);
        orb_label_compose_arc(want, pw, ph, clr, &f, text, cx, cy, r, z);    /* over a clear panel */
        for (int i = 0; i < pw * ph; i++) { ((uint16_t *)pl)[i] = 0xF800; pl[(size_t)pw * ph * 2 + i] = 255; }
        orb_label_compose_arc(pl, pw, ph, NULL, &f, text, cx, cy, r, z);     /* over a plane still red */
        size_t inked = 0;
        for (int i = 0; i < pw * ph; i++) inked += want[(size_t)pw * ph * 2 + i] != 0;
        printf("NOPANEL %d %zu\n", !memcmp(pl, want, nn), inked);
        return 0;
    }
    size_t n = (size_t)pw * ph * 3;
    uint8_t *plane = malloc(n + 64), *panel = malloc(n);
    memset(plane + n, 0xA5, 64);
    for (size_t i = 0; i < n; i++) panel[i] = 0;
    for (int i = 0; i < pw * ph; i++) panel[(size_t)pw * ph * 2 + i] = 7;   /* a faint panel */
    orb_label_compose_arc(plane, pw, ph, panel, &f, text, cx, cy, r, z);
    for (int i = 0; i < 64; i++) if (plane[n + i] != 0xA5) { printf("OVERRUN\n"); return 1; }
    for (int y = 0; y < ph; y++) for (int x = 0; x < pw; x++)
        if (plane[(size_t)pw * ph * 2 + (size_t)y * pw + x] > 128) printf("%d %d\n", x, y);
    printf("END\n");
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


def build(src_path, td):
    exe = os.path.join(td, "arc")
    with open(os.path.join(td, "h.c"), "w") as f:
        f.write(HARNESS)
    r = subprocess.run(["gcc", "-std=gnu99", "-O1", "-Wall", "-Wextra", "-Werror"] + INC +
                       [src_path, os.path.join(td, "h.c"), "-lm", "-o", exe], capture_output=True, text=True)
    return (exe, "") if r.returncode == 0 else (None, r.stderr)


def ink(exe, *a):
    out = subprocess.run([exe] + [str(x) for x in a], capture_output=True, text=True).stdout.split("\n")
    if "OVERRUN" in out:
        return None
    return [tuple(int(v) for v in l.split()) for l in out if l and l != "END"]


def centroid(pts):
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)) if pts else (None, None)


def check(src_path):
    global fails
    f0 = fails
    with tempfile.TemporaryDirectory() as td:
        exe, err = build(src_path, td)
        if not exe:
            ok(False, "orb_label.c compiles with the arc composer", err[:400])
            return fails - f0
        top = ink(exe, 100, 50, 50, 60, 40, 0, "AB")
        # the line's middle on the zero: 'AB' and 'BA' have the same ink, mirrored about it
        ab, ba = ink(exe, 100, 50, 50, 60, 40, 0, "AAB"), ink(exe, 100, 50, 50, 60, 40, 0, "BAA")
        ok(ab and ba and abs((centroid(ab)[0] - 50) + (centroid(ba)[0] - 50)) < 3.0, "the line is centred on its zero (a word and its mirror balance)",
           "%s %s" % (centroid(ab or [])[0], centroid(ba or [])[0]))
        cx, cy = centroid(top or [])
        ok(top and abs(cx - 50) < 4 and abs(cy - 20) < 4, "a line along the top sits on the circle's top, centred on its zero", "%s,%s" % (cx, cy))
        tail = ink(exe, 100, 50, 50, 60, 40, 0, "AAAAB")
        head = ink(exe, 100, 50, 50, 60, 40, 0, "BAAAA")
        ok(tail and head and centroid(tail)[0] > centroid(head)[0] + 0.8, "and reads left to right (a wide B at the end lies right of one at the start)",
           "%s / %s" % (centroid(tail or [])[0], centroid(head or [])[0]))
        bot = ink(exe, 100, 50, 50, -10, -40, 1800, "AB")
        bx, by = centroid(bot or [])
        ok(bot and abs(bx - 50) < 4 and abs(by - 30) < 4, "a line along the bottom (radius < 0) sits on the circle's foot", "%s,%s" % (bx, by))
        btail = ink(exe, 100, 50, 50, -10, -40, 1800, "AAAAB")
        bhead = ink(exe, 100, 50, 50, -10, -40, 1800, "BAAAA")
        ok(btail and bhead and centroid(btail)[0] > centroid(bhead)[0] + 0.8, "and still reads left to right: upright",
           "%s / %s" % (centroid(btail or [])[0], centroid(bhead or [])[0]))
        up = ink(exe, 100, 50, 50, 60, 40, 0, "AAAA")
        dn = ink(exe, 100, 50, 50, -10, -40, 1800, "AAAA")
        ok(up and dn and centroid(up)[1] < 20 and centroid(dn)[1] < 30, "both read upright: a glyph's top points up, away from the centre on top and towards it on the foot",
           "%s / %s" % (centroid(up or [])[1], centroid(dn or [])[1]))
        foot = ink(exe, 30, 30, 15, -5, -34, 1800, "BBBBBB")
        ok(foot is not None, "a line crossing the plane's foot writes nothing past the plane")
        rt = ink(exe, 50, 100, -10, 50, 40, 900, "AB")
        rx, ry = centroid(rt or [])
        ok(rt and abs(rx - 30) < 4 and abs(ry - 50) < 4, "a line centred at 3 o'clock runs down the right of its circle", "%s,%s" % (rx, ry))
        rtail = ink(exe, 50, 100, -10, 50, 40, 900, "AAAAB")
        rhead = ink(exe, 50, 100, -10, 50, 40, 900, "BAAAA")
        ok(rtail and rhead and centroid(rtail)[1] > centroid(rhead)[1] + 0.8, "clockwise: what comes later lies further round (B below)", "%s / %s" % (centroid(rtail or [])[1], centroid(rhead or [])[1]))
        ok(ink(exe, 100, 50, 50, 60, 0, 0, "AB") == [], "no radius draws the panel alone")
        # a glowing font (clock-text: glow baked into the cells): the halo leaves the advance and
        # the body's place as they were, and the glow lies round the body
        def run2(*a):
            return subprocess.run([exe] + [str(x) for x in a], capture_output=True, text=True).stdout.split("\n")
        a0 = run2(10, 10, 0, 0, 1, 0, "A", 0, "adv")[0]
        a2 = run2(10, 10, 0, 0, 1, 0, "A", 2, "adv")[0]
        ok(a0.startswith("ADV") and a0 == a2, "a font's halo leaves each glyph's advance its body's", "%s / %s" % (a0, a2))
        def line(h):
            pts = [tuple(int(v) for v in l.split()) for l in run2(40, 20, 0, 0, 1, 0, "AB", h, "line") if l and l != "END"]
            return [p for p in pts if p[2] == 255], [p for p in pts if p[2] < 255]
        b0, _ = line(0)
        b2, g2 = line(2)
        ok(b0 and sorted(p[:2] for p in b0) == sorted(p[:2] for p in b2), "the bodies land on the same texels, halo or not")
        ok(g2 and min(p[0] for p in g2) < min(p[0] for p in b2) and min(p[0] for p in b2) == 3, "and the glow lies round them, past the padded box at the line's start", str(min(p[0] for p in g2) if g2 else None))
        # no panel (a clear one ships as an empty frame): the line over a cleared plane is the
        # line over a clear panel, byte for byte, whatever the plane held before
        for args in ((100, 50, 50, 60, 40, 0, "AB"), (100, 50, 50, -10, -40, 1800, "BAAB")):
            np = run2(*(args + (0, "nopanel")))[0].split()
            ok(np[:2] == ["NOPANEL", "1"] and int(np[2]) > 0, "no panel: the line round the %s over a cleared plane is a clear panel's, byte for byte"
               % ("top" if args[4] > 0 else "foot"), " ".join(np))
        off = ink(exe, 40, 20, 300, 300, 40, 0, "ABAB")
        ok(off == [], "a line wholly off the plane writes nothing, and nothing past it", repr(off)[:80])
        edge = ink(exe, 30, 30, 15, 40, 30, 0, "BBBBBBBB")
        ok(edge is not None and all(0 <= x < 30 and 0 <= y < 30 for x, y in edge), "a line running off the plane is clipped to it")
    return fails - f0


MUTATIONS = [
    ("const double rot = an + (low ? M_PI : 0.0);", "const double rot = an;"),
    ("an = low ? a0 - da : a0 + da;", "an = a0 + da;"),
    ("if (lx < 0 || ly < 0 || lx >= f->w || ly >= f->h) continue;", "if (lx < 0 || ly < 0) continue;"),
    ("if (Y < 0 || Y >= (int)ph) continue;", "if (Y < 0) continue;"),
    ("double u = -lw / 2.0;", "double u = 0;"),
    ("int adv = right < 0 ? f->space : right + 1 + f->track - 2 * f->halo;", "int adv = right < 0 ? f->space : right + 1 + f->track;"),
    ("blit(plane, w, h, f, g, x - f->halo, y - f->halo, cx0, cy0, cx1, cy1);", "blit(plane, w, h, f, g, x, y, cx0, cy0, cx1, cy1);"),
    ("const int cx0 = x0 - hl < 0 ? 0 : x0 - hl", "const int cx0 = x0"),
    ("else memset(plane, 0, (size_t)w * h * 3u);\n    if (!f || !f->glyphs || !text || !r) return;",
     "if (!f || !f->glyphs || !text || !r) return;"),
]


def main():
    if "--mutations" in sys.argv:
        src = open(SRC).read()
        live = 0
        global fails
        for a, b in MUTATIONS:
            if a not in src:
                print("FAIL mutation target missing: " + a)
                live += 1
                continue
            with tempfile.TemporaryDirectory() as td:
                p = os.path.join(td, "orb_label.c")
                open(p, "w").write(src.replace(a, b))
                f0 = fails
                caught = check(p)
                fails = f0
            print(("ok   " if caught else "LIVE ") + "mutation: " + a[:60])
            live += 0 if caught else 1
        print("mutations: %d of %d caught" % (len(MUTATIONS) - live, len(MUTATIONS)))
        sys.exit(1 if live else 0)
    check(SRC)
    print(("FAIL " if fails else "all green ") + "host_label_arc_test: %d checks%s" % (checked, ", %d failed" % fails if fails else ""))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
