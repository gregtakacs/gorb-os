#!/usr/bin/env python3
"""host_note_glass_test.py — the note card over a live dial, pixel for pixel (v1.9.5, bench v1.9.3 A3/A4/A5).

On the v1.9.3 bench (Bronze, clock face, Studio Mode on) the "Studio Mode is on for 15 minutes"
card never cleared, came back after the "Arriving" card ran out, and the glass under it was a
frozen patch: the second hand was not drawn where it passed under the card while it swept
everywhere else. This bench puts the card path and the compositor's keep-out together over a
466 x 466 mirror and runs them in time, so those three things are measured as pixels:

  - the note path, lifted VERBATIM from main/app/orb_link_badge.c (host_link_pill_test.lifted);
  - the keep-out slots and the commit's keep-out cut, lifted VERBATIM from main/gfx/orb_gfx.c
    (host_keepout_test.lifted);
  - a fake LVGL that renders the card (its rounded box, its rise, its show and hide) into the
    mirror the way the chunk path does: the card where it is, and LVGL's own screen (the static
    face, no hands: the frozen patch) wherever it redraws and the card is not;
  - a fake dial whose second hand sweeps at 6 deg/s, marking the rows it leaves and enters, and a
    commit that composites the dial and hand into a band and writes it through the lifted cut.

After every frame the bench compares the mirror with what the glass should show (the dial and
the hand where they are, the card where it stands): any pixel outside the card's box that is not
the dial is a frozen one. The card's corners (inside its box, outside its rounded shape) are
counted apart: every chrome on the glass is kept out by its box, the house rule.

Run:  python3 tools/host_note_glass_test.py                  (rc 0 = pass)
      python3 tools/host_note_glass_test.py --shots DIR      (also save the frames as PNGs; Pillow)
      python3 tools/host_note_glass_test.py --mutations      (proves the checks bite)
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import host_keepout_test as hk      # noqa: E402  (the keep-out slots and the cut, verbatim)
import host_link_pill_test as hp    # noqa: E402  (the note path, verbatim)

PILL = "Studio Mode is on for 15 minutes; send a design now"

HARNESS = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#define W 466
static uint16_t fb[W * W];                 /* the mirror: what the panel shows */
static int64_t g_now;
static int64_t esp_timer_get_time(void) { return g_now; }
typedef int portMUX_TYPE;
#define portMUX_INITIALIZER_UNLOCKED 0
#define portENTER_CRITICAL(m) do { (void)(m); } while (0)
#define portEXIT_CRITICAL(m)  do { (void)(m); } while (0)

/* ---- the dial ---- */
#define DIAL_BG   0x18E3
#define LVGL_BG   0x0000
#define HAND      0xF800
#define CARD_BG   0x2124
#define CARD_EDGE 0x2B6B
#define CARD_INK  0xFFFF
static double g_sec0 = 27.3;               /* the second hand's start: its ticks fall between the badge's */
static int dial_px(int x, int y)
{
    const int dx = x - 233, dy = y - 233;
    const int r2 = dx * dx + dy * dy;
    if (r2 > 233 * 233) return 0x0000;
    const double a = atan2(dx, -dy) * 30.0 / M_PI;         /* 0..60 "seconds" */
    const double fa = a < 0 ? a + 60 : a;
    if (r2 > 205 * 205 && r2 < 222 * 222 && fabs(fa - floor(fa + 0.5)) < 0.06) return 0xC618;   /* minute ticks */
    return ((x / 24 + y / 24) & 1) ? DIAL_BG : 0x2104;
}
/* The second hand ticks once a second, the classic tick: the stage marks it only when it moves,
 * so a pixel the commit is not asked to repaint stays whatever the mirror holds. */
static double hand_sec(void) { return floor(g_sec0 + (double)g_now / 1e6); }
static double g_ux, g_uy, g_pose = -1;
static void pose(double sec) { if (sec != g_pose) { g_pose = sec; g_ux = sin(sec * M_PI / 30.0); g_uy = -cos(sec * M_PI / 30.0); } }
static bool hand_px(int x, int y)
{
    const double px = x - 233, py = y - 233, t = px * g_ux + py * g_uy;
    if (t < -20 || t > 210) return false;
    return fabs(px * g_uy - py * g_ux) <= 2.0;
}
static uint16_t glass_px(int x, int y) { return hand_px(x, y) ? HAND : (uint16_t)dial_px(x, y); }

/* ---- the compositor's mark set and the lifted keep-out ---- */
static bool need[W];
static int32_t need_x0[W], need_x1[W];     /* each marked row's restored x-extent */
static void gfx_mark_rows(int32_t y0, int32_t y1, int32_t x0, int32_t x1, bool f)
{
    (void)f;
    if (y0 < 0) y0 = 0;
    if (y1 > W - 1) y1 = W - 1;
    if (x0 < 0) x0 = 0;
    if (x1 > W - 1) x1 = W - 1;
    for (int32_t y = y0; y <= y1; y++) {
        if (!need[y]) { need[y] = true; need_x0[y] = x0; need_x1[y] = x1; continue; }
        if (x0 < need_x0[y]) need_x0[y] = x0;
        if (x1 > need_x1[y]) need_x1[y] = x1;
    }
}
ENUM
FNS
static uint16_t s_band[1][W];
static void cut_row(int32_t y, int32_t xa, int32_t xb, uint16_t *fbrow)
{
    const int r = 0;
    bool send = false;
CUT
    (void)send;
}
static void commit(void)
{
    for (int y = 0; y < W; y++) {
        if (!need[y]) continue;
        for (int x = need_x0[y]; x <= need_x1[y]; x++) s_band[0][x] = glass_px(x, y);
        cut_row(y, need_x0[y], need_x1[y], fb + (size_t)y * W);
        need[y] = false;
    }
}
static void hand_marks(double sec)        /* each row a hand pose covers, over the hand's own span */
{
    const double ux = sin(sec * M_PI / 30.0), uy = -cos(sec * M_PI / 30.0);
    for (double t = -20; t <= 210; t += 0.5) {
        const int x = (int)floor(233 + t * ux), y = (int)floor(233 + t * uy);
        gfx_mark_rows(y - 3, y + 3, x - 4, x + 4, false);
    }
}

/* ---- a fake LVGL: one card on the top layer ---- */
typedef struct { int32_t x1, y1, x2, y2; } lv_area_t;
typedef struct { int hidden; int32_t tr; char text[512]; } lv_obj_t;
typedef struct { void *var; int32_t a, b; uint32_t dur; void (*cb)(void *, int32_t); } lv_anim_t;
static lv_obj_t card_obj = { 1, 0, "" }, label_obj;
static bool inval; static lv_area_t inv;
static int g_lines(void) { int n = (int)strlen(label_obj.text) * 7; return n <= 252 ? 1 : (n + 251) / 252; }
static void box_of(lv_area_t *a)
{
    a->x1 = 93; a->x2 = 372;
    a->y2 = W - 60 - 1 + card_obj.tr;
    a->y1 = a->y2 - (g_lines() * 17 + 20 + 2) + 1;
}
static void invalidate(void)
{
    if (card_obj.hidden) return;
    lv_area_t a; box_of(&a);
    if (!inval) { inv = a; inval = true; return; }
    if (a.x1 < inv.x1) inv.x1 = a.x1;
    if (a.y1 < inv.y1) inv.y1 = a.y1;
    if (a.x2 > inv.x2) inv.x2 = a.x2;
    if (a.y2 > inv.y2) inv.y2 = a.y2;
}
static void lv_label_set_text(lv_obj_t *o, const char *t) { (void)o; invalidate(); snprintf(label_obj.text, sizeof label_obj.text, "%s", t); invalidate(); }
static void lv_obj_set_hidden(lv_obj_t *o, bool h) { invalidate(); o->hidden = h; invalidate(); }
static void lv_obj_update_layout(lv_obj_t *o) { (void)o; }
static void lv_obj_get_coords(lv_obj_t *o, lv_area_t *a) { (void)o; box_of(a); }
static void lv_obj_set_style_translate_y(lv_obj_t *o, int32_t v, int part) { (void)part; invalidate(); o->tr = v; invalidate(); }
static lv_anim_t g_anim; static int64_t g_anim_t0; static bool g_anim_on;
static void lv_anim_init(lv_anim_t *a) { memset(a, 0, sizeof *a); }
static void lv_anim_set_var(lv_anim_t *a, void *v) { a->var = v; }
static void lv_anim_set_values(lv_anim_t *a, int32_t f, int32_t t) { a->a = f; a->b = t; }
static void lv_anim_set_duration(lv_anim_t *a, uint32_t d) { a->dur = d; }
static void lv_anim_set_exec_cb(lv_anim_t *a, void (*cb)(void *, int32_t)) { a->cb = cb; }
static void lv_anim_start(const lv_anim_t *a) { g_anim = *a; g_anim_t0 = g_now; g_anim_on = true; a->cb(a->var, a->a); }
static void anim_step(void)
{
    if (!g_anim_on) return;
    const int64_t dt = g_now - g_anim_t0, d = (int64_t)g_anim.dur * 1000;
    const int32_t v = dt >= d ? g_anim.b : g_anim.a + (int32_t)((g_anim.b - g_anim.a) * dt / d);
    g_anim.cb(g_anim.var, v);
    if (dt >= d) g_anim_on = false;
}
static bool card_has(int x, int y)          /* inside the card's rounded shape */
{
    if (card_obj.hidden) return false;
    lv_area_t a; box_of(&a);
    if (x < a.x1 || x > a.x2 || y < a.y1 || y > a.y2) return false;
    const int R = 14;
    int cx = x < a.x1 + R ? a.x1 + R : x > a.x2 - R ? a.x2 - R : x;
    int cy = y < a.y1 + R ? a.y1 + R : y > a.y2 - R ? a.y2 - R : y;
    return (x - cx) * (x - cx) + (y - cy) * (y - cy) <= R * R;
}
static uint16_t card_px(int x, int y)
{
    lv_area_t a; box_of(&a);
    if (x <= a.x1 + 1 || x >= a.x2 - 1 || y <= a.y1 || y >= a.y2) return CARD_EDGE;
    const int line = (y - a.y1 - 11) / 17, row = (y - a.y1 - 11) % 17;
    const int len = (int)strlen(label_obj.text) * 7, lw = len > 252 ? 252 : len;
    const int lx = x - (233 - lw / 2);
    if (line >= 0 && line < g_lines() && row > 3 && row < 13 && lx >= 0 && lx < lw && (lx % 7) < 5) return CARD_INK;
    return CARD_BG;
}
static void lvgl_render(void)               /* the chunk path: LVGL's pixels into the mirror */
{
    if (!inval) return;
    for (int y = inv.y1 < 0 ? 0 : inv.y1; y <= inv.y2 && y < W; y++)
        for (int x = inv.x1; x <= inv.x2; x++)
            fb[(size_t)y * W + x] = card_has(x, y) ? card_px(x, y) : (uint16_t)dial_px(x, y);
    inval = false;
}
NUMS
CAP
CARD

/* ---- the clock ---- */
static int64_t g_next_tick;
static int stale_rows(int y0);
static int g_max_stale = 0, g_frames_stale = 0;
static void frame(void)                     /* 50 ms: the badge timer when due, LVGL, the dial */
{
    const double before = hand_sec();
    g_now += 50000;
    if (g_now >= g_next_tick) { note_tick(); g_next_tick += 500000; }
    anim_step();
    lvgl_render();
    if (hand_sec() != before) { hand_marks(before); hand_marks(hand_sec()); }
    pose(hand_sec());
    commit();
    const int st = stale_rows(300);         /* every frame, over the card's band of the glass */
    if (st > g_max_stale) g_max_stale = st;
    g_frames_stale += st > 0;
}
static int stale_rows(int y0)              /* stale pixels outside the card's box, rows y0.. */
{
    lv_area_t a; box_of(&a);
    int n = 0;
    for (int y = y0; y < W; y++)
        for (int x = 0; x < W; x++) {
            if (!card_obj.hidden && x >= a.x1 && x <= a.x2 && y >= a.y1 && y <= a.y2) continue;
            n += fb[(size_t)y * W + x] != glass_px(x, y);
        }
    return n;
}
static void count(int *out_box, int *corner, int *in_card)
{
    lv_area_t a; box_of(&a);
    *out_box = *corner = *in_card = 0;
    for (int y = 0; y < W; y++)
        for (int x = 0; x < W; x++) {
            const uint16_t v = fb[(size_t)y * W + x];
            const bool inbox = !card_obj.hidden && x >= a.x1 && x <= a.x2 && y >= a.y1 && y <= a.y2;
            if (card_has(x, y)) { *in_card += v != card_px(x, y); continue; }
            if (v == glass_px(x, y)) continue;
            if (inbox) (*corner)++; else (*out_box)++;
        }
}
int main(void)
{
    char ln[700];
    pose(hand_sec());
    for (int y = 0; y < W; y++)
        for (int x = 0; x < W; x++) fb[(size_t)y * W + x] = glass_px(x, y);
    s_note = &card_obj; s_note_text = &label_obj;
    g_next_tick = 500000;
    while (fgets(ln, sizeof ln, stdin)) {
        ln[strcspn(ln, "\n")] = 0;
        if (!strncmp(ln, "open ", 5)) orb_link_badge_studio_open(ln + 5);
        else if (!strcmp(ln, "close")) orb_link_badge_studio_close();
        else if (!strncmp(ln, "note ", 5)) { unsigned ms; int k = 0; sscanf(ln + 5, "%u %n", &ms, &k); orb_link_badge_note(ln + 5 + k, ms); }
        else if (!strncmp(ln, "run ", 4)) { long ms = atol(ln + 4); for (long i = 0; i < ms / 50; i++) frame(); }
        else if (!strncmp(ln, "dump ", 5)) { FILE *f = fopen(ln + 5, "wb"); if (f) { fwrite(fb, 2, (size_t)W * W, f); fclose(f); } }
        int ob, co, ic; count(&ob, &co, &ic);
        lv_area_t a; box_of(&a);
        printf("T %lld UP %d TEXT %s STALE %d CORNER %d CARD %d BOX %d %d KO %d %d %d MAX %d %d\n", (long long)(g_now / 1000),
               !card_obj.hidden, card_obj.hidden ? "-" : label_obj.text, ob, co, ic, a.y1, a.y2,
               (int)s_ko_up[GFX_KO_NOTE], (int)s_ko[GFX_KO_NOTE][1], (int)s_ko[GFX_KO_NOTE][3], g_max_stale, g_frames_stale);
        g_max_stale = 0; g_frames_stale = 0;
        fflush(stdout);
    }
    return 0;
}
"""


def build(badge_mut=None, gfx_mut=None):
    nums, cap, body = hp.lifted(badge_mut)
    enum, fns, cut = hk.lifted(gfx_mut)
    src = (HARNESS.replace("ENUM", enum).replace("FNS", fns).replace("CUT", cut)
           .replace("NUMS", nums).replace("CAP", cap).replace("CARD\n", body + "\n"))
    d = tempfile.mkdtemp(prefix="noteglass_")
    c, exe = os.path.join(d, "g.c"), os.path.join(d, "g")
    with open(c, "w") as f:
        f.write(src)
    r = subprocess.run(["gcc", "-std=gnu11", "-O2", "-Wall", "-Wno-unused-function", "-fsanitize=undefined",
                        "-fno-sanitize-recover=all", "-o", exe, c, "-lm"], capture_output=True, text=True)
    if r.returncode:
        print("COMPILE FAILED:\n" + r.stderr[-2500:])
        return None, d
    return exe, d


def run(exe, script):
    r = subprocess.run([exe], input="".join(l + "\n" for l in script), capture_output=True, text=True)
    rows = []
    for l in r.stdout.splitlines():
        p = l.split(" TEXT ", 1)
        head, rest = p[0].split(), p[1]
        text, tail = rest.split(" STALE ", 1)
        t = tail.split()
        rows.append({"t": int(head[1]), "up": head[3] == "1", "text": text, "stale": int(t[0]),
                     "corner": int(t[2]), "card": int(t[4]), "box": (int(t[6]), int(t[7])),
                     "ko": (t[9] == "1", int(t[10]), int(t[11])), "max": int(t[13]), "frames": int(t[14])})
    return rows, r.returncode


def scenario_a(d):
    """A3 + A5: the window opens; the second hand passes under the card; the card's time runs out."""
    s = ["open " + PILL, "run 1000", "dump %s/a1.raw" % d, "run 2000", "dump %s/a2.raw" % d]
    for i in range(12):                         # to t = 9 s, in half-second steps
        s.append("run 500")
    s += ["dump %s/a3.raw" % d, "run 20000", "dump %s/a4.raw" % d]
    return s


def scenario_b(d):
    """A4: an arriving note over the sentence, then nothing comes back."""
    return ["open " + PILL, "run 2000", "note 3000 Arriving seamaster", "run 1000", "dump %s/b1.raw" % d,
            "run 3000", "dump %s/b2.raw" % d, "run 30000", "dump %s/b3.raw" % d]


def checks(exe, d):
    out = []
    sa = scenario_a(d)
    rows, rc = run(exe, sa)
    out.append(("scenario A ran clean (rc %d)" % rc, rc == 0 and len(rows) == len(sa)))
    if len(rows) != len(sa):
        return out
    by = dict((i, r) for i, r in enumerate(rows))
    a1, a2 = by[2], by[4]                       # t = 1 s and t = 3 s, the card risen
    out.append(("A3 the window opens: the card goes up wearing the sentence", a1["up"] and a1["text"] == PILL))
    out.append(("A5 risen, the keep-out is the card's own box, not the strip below it (t=1 s: KO %r, box %r)"
                % (a1["ko"][1:], a1["box"]), a1["ko"] == (True, a1["box"][0], a1["box"][1])))
    out.append(("A5 t=1 s: no pixel outside the card's box is stale (%d are)" % a1["stale"], a1["stale"] == 0))
    out.append(("A5 t=3 s, the second hand under the card: no pixel outside its box is stale (%d are)"
                % a2["stale"], a2["stale"] == 0))
    out.append(("the card itself is intact while it stands (%d px off)" % (a1["card"] + a2["card"]),
                a1["card"] == 0 and a2["card"] == 0))
    late = [r for l, r in zip(sa, rows) if l.startswith("run") and r["t"] > 1000]
    out.append(("A5 every frame from the rise's end on, card up or gone, has nothing stale outside the box "
                "(worst frame %d px, %d frames)" % (max(r["max"] for r in late), sum(r["frames"] for r in late)),
                all(r["max"] == 0 for r in late)))
    first = next((i for i, r in enumerate(rows) if r["up"]), len(rows))
    end = [r for r in rows[first:] if not r["up"]]
    out.append(("A3 the sentence comes down after its 8 s (down at %s ms)" % (end[0]["t"] if end else "never"),
                bool(end) and 8000 <= end[0]["t"] <= 9000))
    a3, a4 = by[len(sa) - 3], by[len(sa) - 1]
    out.append(("A3 and the glass is the dial again, every pixel, at %d ms (%d stale, %d corner)"
                % (a3["t"], a3["stale"], a3["corner"]), not a3["up"] and a3["stale"] == 0 and a3["corner"] == 0
                and not a3["ko"][0]))
    out.append(("A3 still down and whole 20 s later (%d stale)" % a4["stale"], not a4["up"] and a4["stale"] == 0))

    sb = scenario_b(d)
    rows, rc = run(exe, sb)
    out.append(("scenario B ran clean (rc %d)" % rc, rc == 0 and len(rows) == len(sb)))
    if len(rows) != len(sb):
        return out
    b1, b2, b3 = rows[4], rows[6], rows[8]
    out.append(("A4 the arriving note takes the card", b1["up"] and b1["text"] == "Arriving seamaster"))
    out.append(("A4 its 3 s up: the card is down and the sentence does not come back (%r)" % b2["text"],
                not b2["up"]))
    out.append(("A4 and the glass is whole (%d stale, %d corner)" % (b2["stale"], b2["corner"]),
                b2["stale"] == 0 and b2["corner"] == 0))
    out.append(("A4 still nothing on the card 30 s later", not b3["up"] and b3["stale"] == 0))
    runs = [r for l, r in zip(sb, rows) if l.startswith("run")]
    # The runs in which a card appears hold its rise (up to one badge tick, 500 ms, with the strip it
    # rises out of kept out, on purpose: LVGL is still drawing there). Every frame after is checked.
    out.append(("A4 every frame from the arriving card's rise on has nothing stale outside the box (worst %d px)"
                % max(r["max"] for r in runs[2:]), all(r["max"] == 0 for r in runs[2:])))
    return out


def shots(d, dest):
    from PIL import Image, ImageDraw
    os.makedirs(dest, exist_ok=True)
    names = {"a1": "a1-open-1s-risen", "a2": "a2-open-3s-hand-under-card", "a3": "a3-open-9s-card-gone",
             "a4": "a4-open-29s-still-gone", "b1": "b1-arriving-over-sentence",
             "b2": "b2-arriving-gone-sentence-not-back", "b3": "b3-30s-later"}
    saved = []
    for k, n in names.items():
        p = os.path.join(d, k + ".raw")
        if not os.path.exists(p):
            continue
        raw = open(p, "rb").read()
        img = Image.new("RGB", (466, 466))
        px = img.load()
        for i in range(466 * 466):
            v = raw[2 * i] | raw[2 * i + 1] << 8
            px[i % 466, i // 466] = (((v >> 11) & 31) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31)
        mask = Image.new("L", (466, 466), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, 465, 465), fill=255)
        out = Image.new("RGB", (466, 466))
        out.paste(img, (0, 0), mask)
        f = os.path.join(dest, n + ".png")
        out.resize((932, 932), Image.NEAREST).save(f)
        saved.append(f)
    return saved


MUTATIONS = [
    ("the strip stays kept out for the card's whole life (v1.9.3)",
     [("        if (s_rise_until && now >= s_rise_until) {", "        if (0) {")], None),
    ("the shrink forgets to re-mark the strip it gives back",
     [("            gfx_keepout_clear(GFX_KO_NOTE);          /* re-marks the strip the rise kept out */\n", "")],
     None),
    ("the sentence never clears (v1.9.3's standing card)",
     [("        if (s_note_until && now >= s_note_until) {", "        if (0) {")], None),
    ("the keep-out's clear does not re-mark its box", None,
     ("    gfx_mark_rows(s_ko[slot][1], s_ko[slot][3], s_ko[slot][0], s_ko[slot][2], false);", "")),
]


def main():
    if "--mutations" in sys.argv:
        exe, d = build()
        if not exe or not all(ok for _, ok in checks(exe, d)):
            print("FAIL  the unmutated bench does not pass")
            sys.exit(1)
        caught = 0
        for name, bm, gm in MUTATIONS:
            exe, d = build(bm, gm)
            ok = exe is None or not all(good for _, good in checks(exe, d))
            print(("ok    mutation caught: %s" if ok else "FAIL  mutation survived: %s") % name)
            caught += ok
        print("%d/%d mutations caught" % (caught, len(MUTATIONS)))
        sys.exit(0 if caught == len(MUTATIONS) else 1)
    exe, d = build()
    if exe is None:
        sys.exit(1)
    fails = 0
    for name, good in checks(exe, d):
        print(("ok    %s" if good else "FAIL  %s") % name)
        fails += not good
    if "--shots" in sys.argv:
        dest = sys.argv[sys.argv.index("--shots") + 1]
        for f in shots(d, dest):
            print("shot  %s" % f)
    print("FAILED" if fails else "all host checks pass")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
