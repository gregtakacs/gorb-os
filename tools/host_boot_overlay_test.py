#!/usr/bin/env python3
"""host_boot_overlay_test.py — the boot overlay, mirrored on the host.

Compiles the SHIPPED main/display/orb_boot_overlay.c with host gcc behind small
shims (panel capture, fake clock, heap), then checks the two claims §6.2/§6.4
make about it that a boot log alone cannot show:

  1. it paints the stage it names: the band bytes handed to draw_bitmap must
     decode, with an independent python walk of the same font table, back to
     the exact string passed in — every glyph, centered, at scale 3;
  2. the 4 s rule promotes the frame: at t<4 s the stage band carries only the
     stage word; at t>=4 s it carries the word and its seconds; and a repeat
     of the same (stage, done) under 4 s redraws at most at 10 Hz.

The font table is lifted from the shipped file, not mirrored, so a retyped
glyph fails here rather than on a dial on a wall.

  python3 tools/host_boot_overlay_test.py
"""
import os, re, struct, subprocess, sys, tempfile

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SRC  = os.path.join(ROOT, "main", "display", "orb_boot_overlay.c")

def lift_font(s):
    body = s.split("FONT5x7[95][5] = {", 1)[1].split("\n};", 1)[0]
    rows = re.findall(r"\{([^}]*)\}", body)
    assert len(rows) == 95, f"expected 95 glyphs, got {len(rows)}"
    out = []
    for r in rows:
        cols = [int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{2})", r)]
        assert len(cols) == 5 and all(c <= 0x7F for c in cols), "column bytes malformed"
        out.append(cols)
    return out

PROLOG = r"""
#include <stdint.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include "esp_err.h"
#include "esp_lcd_panel_ops.h"
int g_calls; int g_y[16]; uint16_t *g_b[16]; int64_t g_now_us;
int g_wipe; int g_wipe_y[48];
int g_pend_y = -1; uint16_t g_pend[466 * 12];   /* a band's first 12-row piece */
int g_borrow, g_return;  /* display_dma_borrow/return calls (the band's fallback) */
int g_heap_fail;         /* when > 0, heap_caps_malloc refuses that many asks       */
int g_freed;             /* heap_caps_free calls: the band released                 */
int g_fail_left;   /* §32.5: when > 0, the next non-black commit returns a timeout and
                    * is NOT counted, so the capture list never carries a refused band. */
int g_inflight;    /* §32.5 residual (a): a refused band is still on the wire     */
int g_quiet;       /* display_band_quiet() calls the overlay actually made        */
int g_quiet_left;  /* when > 0, the next display_band_quiet() times out holding it */
int g_violation;   /* content committed while a band was still in flight          */
static int all_black(const uint16_t *b, size_t n)
{
    for (size_t i = 0; i < n; i++) if (b[i]) return 0;
    return 1;
}
esp_err_t display_band_quiet(void)
{
    /* Models the shipped drain: retire the refused band, or time out holding
     * it when the harness says the bus stays busy. */
    g_quiet++;
    if (g_quiet_left > 0) { g_quiet_left--; return 258; }
    g_inflight = 0;
    return 0;
}
esp_err_t display_band_commit(int y1, int rows, const uint16_t *data)
{
    /* §32's boot wipe arrives as black 12-row strips at y = 0, 12, 24, ...; the
     * content bands ride y=184/208/232 as two 12-row pieces each at rows that are
     * not multiples of 12, so an all-black strip there is never a stage frame. The
     * two pieces of a band are reassembled below into the 24-row capture the
     * decoders read, exactly as the glass shows them. Wipes are counted on their own so
     * the capture indexes the scenario decodes below do not shift. §32.5: the
     * overlay paints only through this seam, and the seam is exactly where the
     * shipped display.c drains; the capture below is the band as it goes out.
     * §32.5 residual (a): a band handed over while g_inflight is still 1 was
     * stamped while the refused transaction owned the wire — the double-green-
     * bar race — and the violation counter below fails the suite on it. */
    if (g_inflight) g_violation++;
    if (y1 % 12 == 0 && all_black(data, (size_t)rows * 466)) {
        if (g_wipe < 48) g_wipe_y[g_wipe] = y1;
        g_wipe++;
        return ESP_OK;
    }
    if (g_fail_left > 0) { g_fail_left--; g_inflight = 1; g_pend_y = -1; return 258; }
    if (rows == 12 && g_pend_y < 0) {          /* first piece: hold it for its twin */
        memcpy(g_pend, data, sizeof g_pend);
        g_pend_y = y1;
        return ESP_OK;
    }
    if (rows == 12 && y1 == g_pend_y + 12) {   /* second piece: one 24-row band */
        if (g_calls < 16) { g_y[g_calls] = g_pend_y;
            g_b[g_calls] = malloc((size_t)24 * 466 * 2);
            memcpy(g_b[g_calls], g_pend, sizeof g_pend);
            memcpy(g_b[g_calls] + 12 * 466, data, (size_t)12 * 466 * 2); }
        g_calls++;
        g_pend_y = -1;
        return ESP_OK;
    }  /* ESP_ERR_TIMEOUT: refused band,
        * not counted and not captured — the seam never hands it to the panel,
        * and its DMA stays on the wire until the overlay drains it. */
    if (g_calls < 16) { g_y[g_calls] = y1;
        g_b[g_calls] = malloc((size_t)rows * 466 * 2);
        memcpy(g_b[g_calls], data, (size_t)rows * 466 * 2); }
    g_calls++;
    return ESP_OK;
}
int64_t esp_timer_get_time(void) { return g_now_us; }
void *display_get_panel(void) { return (void *)1; }
void *heap_caps_malloc(size_t n, int flags)
{
    (void)flags;
    if (g_heap_fail > 0) { g_heap_fail--; return NULL; }
    return malloc(n);
}
void heap_caps_free(void *p) { g_freed++; free(p); }
size_t display_dma_borrow(void) { g_borrow++; return 37280; }
esp_err_t display_dma_return(void) { g_return++; return 0; }
"""

HDRS = {
    "esp_err.h": "typedef int esp_err_t;\n#define ESP_OK 0\n#define ESP_ERROR_CHECK(x) (void)(x)\n",
    "esp_timer.h": "#include <stdint.h>\nint64_t esp_timer_get_time(void);\n",
    "esp_log.h": "#define ESP_LOGI(t, ...)\n#define ESP_LOGW(t, ...)\n",
    "esp_heap_caps.h": "#include <stddef.h>\nvoid *heap_caps_malloc(size_t, int);\n"
                      "void heap_caps_free(void *);\n"
                      "#define MALLOC_CAP_INTERNAL 0\n#define MALLOC_CAP_DMA 0\n",
    "esp_lcd_panel_ops.h": "#include \"esp_err.h\"\ntypedef void *esp_lcd_panel_handle_t;\n"
      "esp_err_t esp_lcd_panel_draw_bitmap(esp_lcd_panel_handle_t, int, int, int, int, const void *);\n",
    "display.h": "#include \"esp_lcd_panel_ops.h\"\n#include <stdint.h>\n"
      "esp_lcd_panel_handle_t display_get_panel(void);\n"
      "esp_err_t display_band_commit(int, int, const uint16_t *);\n"
      "esp_err_t display_band_quiet(void);\n"
      "size_t display_dma_borrow(void);\nesp_err_t display_dma_return(void);\n",
    "board_config.h": "#define SCREEN_WIDTH 466\n#define SCREEN_HEIGHT 466\n",
}


DRIVER = r"""
extern int g_calls; extern int g_y[16]; extern uint16_t *g_b[16]; extern int64_t g_now_us;
extern int g_wipe; extern int g_wipe_y[48];
extern int g_fail_left;
extern int g_inflight, g_quiet, g_quiet_left, g_violation;
void orb_boot_overlay(const char *, unsigned, unsigned, unsigned);
void orb_boot_overlay_backdrop(void);
/* One process, one scenario, in the order the boot lives it: the fake clock
 * steps forward and every band handed to the panel is dumped with its step
 * index, so throttle and promotion are observed as STATE, not as luck. */
#define NSTEP 8
static const struct { int64_t t; const char *stage; unsigned done, total; } STEPS[NSTEP] = {
    {  500000, "mapping", 0, 0 },                /* 0: first stage            */
    { 3000000, "mapping", 0, 0 },                /* 1: same word, no promotion*/
    { 4500000, "mapping", 0, 0 },                /* 2: promoted frame         */
    { 4550000, "loading", 512u*1024u, 1024u*1024u }, /* 3: install frame       */
    { 4560000, "loading", 512u*1024u, 1024u*1024u }, /* 4: 10 Hz throttle      */
    { 5600000, "loading", 512u*1024u, 1024u*1024u }, /* 5: named second ticks  */
    { 7000000, "store\342\200\224cut", 0, 0 },   /* 6: em dash -> ???           */
    { 7100000, "theme load failed 0123456789abcdef0123456789abcdef0123456789abcdef", 0, 0 },
                                                /* 7: over-wide line (§32.3)   */
};
/* F5 (v1.9.16c bench): the update card, mid-run, long after the boot's first frame. A frame
 * with a bar names no seconds (ORB_BOOT_OVERLAY_NO_SECS), the failure line names none either,
 * and the 4 s rule's seconds count from the card's own backdrop, not from the boot. */
static int card_scenario(void)
{
    const unsigned total = 2953216u;
    g_now_us = 600000000;                       /* +600 s: the boot's frames are long gone */
    orb_boot_overlay("starting", 0, 0, 0);      /* the boot's own first frame (wipe + clock) */
    g_now_us = 700000000;
    int c0 = g_calls;
    orb_boot_overlay_backdrop();
    g_now_us += 200000;
    orb_boot_overlay("Updating the firmware", 1210000u, total, ORB_BOOT_OVERLAY_NO_SECS);
    printf("card calls %d\n", g_calls - c0);
    g_now_us += 6000000;                        /* 6 s into the card: still no seconds */
    c0 = g_calls;
    orb_boot_overlay("Updating the firmware", total, total, ORB_BOOT_OVERLAY_NO_SECS);
    printf("full calls %d\n", g_calls - c0);
    orb_boot_overlay_backdrop();
    g_now_us += 100000;
    c0 = g_calls;
    orb_boot_overlay("Update failed", 0, 0, ORB_BOOT_OVERLAY_NO_SECS);
    printf("failed calls %d\n", g_calls - c0);
    orb_boot_overlay_backdrop();
    g_now_us += 300000;
    orb_boot_overlay("rebooting", 0, 0, 0);
    g_now_us += 5000000;
    orb_boot_overlay("rebooting", 0, 0, 0);
    for (int i = 0; i < g_calls && i < 16; i++) {
        char path[160];
        snprintf(path, sizeof path, "%s.b%d.y%d", getenv("OV_TAG"), i, g_y[i]);
        FILE *f = fopen(path, "wb");
        fwrite(g_b[i], 1, 466 * 24 * 2, f); fclose(f);
    }
    return 0;
}

int main(void)
{
    if (getenv("OV_CARD")) return card_scenario();
    for (int i = 0; i < NSTEP; i++) {
        int before = g_calls;
        g_now_us = STEPS[i].t;
        orb_boot_overlay(STEPS[i].stage, STEPS[i].done, STEPS[i].total, 0);
        printf("step %d calls %d\n", i, g_calls - before);
    }
    /* §32.5 starvation: a boot on store pressure. A fresh stage ("verifying") forces a
     * redraw; the seam refuses its FIRST band (LINE1), so the overlay must abandon the
     * rest of the frame — no stamping LINE2/BAR onto the s_band still in flight — and
     * must NOT abort the task. Then the SAME frame one beat later, which the throttle
     * would normally swallow, must be retried because the starved flag forces it. */
    g_now_us = 8000000;
    int s_before = g_calls;
    g_fail_left = 1;
    orb_boot_overlay("verifying", 512u*1024u, 1024u*1024u, 0);
    printf("starve step calls %d\n", g_calls - s_before);      /* expect 0: refused, nothing counted */
    g_now_us = 8100000;                                       /* < 100 ms later, identical frame */
    s_before = g_calls;
    orb_boot_overlay("verifying", 512u*1024u, 1024u*1024u, 0);
    printf("retry step calls %d\n", g_calls - s_before);       /* expect 3: the starved frame redrawn */
    g_fail_left = 0;
    /* §32.5 residual (a): the restamp after a starvation must DRAIN first. Refuse a
     * fresh-stage band (starved set, band in flight), then run one beat where the
     * drain itself times out — the overlay must abandon it with s_band untouched —
     * and one beat where the drain succeeds. g_violation counts content committed
     * while the refused band was still on the wire; it must end at zero. */
    g_now_us = 8200000;                                       /* new stage word forces the frame */
    g_fail_left = 1;
    s_before = g_calls;
    orb_boot_overlay("storing", 640u*1024u, 1024u*1024u, 0);
    printf("refused step calls %d\n", g_calls - s_before);     /* expect 0, band in flight */
    g_now_us = 8300000;
    g_quiet_left = 1;                                         /* the stale band will not retire */
    s_before = g_calls;
    orb_boot_overlay("storing", 640u*1024u, 1024u*1024u, 0);
    printf("drain-timeout step calls %d\n", g_calls - s_before); /* expect 0: abandoned before stamping */
    g_now_us = 8400000;
    s_before = g_calls;
    orb_boot_overlay("storing", 640u*1024u, 1024u*1024u, 0);
    printf("drained step calls %d\n", g_calls - s_before);     /* expect 3: quiet first, then the frame */
    printf("quiet %d violations %d\n", g_quiet, g_violation);  /* expect >= 3 and 0 */
    g_fail_left = 0;
    for (int i = 0; i < g_calls && i < 16; i++) {
        char path[160];
        snprintf(path, sizeof path, "%s.b%d.y%d", getenv("OV_TAG"), i, g_y[i]);
        FILE *f = fopen(path, "wb");
        fwrite(g_b[i], 1, 466 * 24 * 2, f); fclose(f);
    }
    printf("wipe %d", g_wipe);
    for (int i = 0; i < g_wipe && i < 48; i++) printf(" %d", g_wipe_y[i]);
    printf("\n");

    /* §32.8 store backdrop: the store door calls orb_boot_overlay_backdrop() to
     * wipe the live glass before the first "storing" frame. Fresh wipe
     * accounting, then assert it tiles the whole panel and that the frame that
     * follows repaints despite the throttle the backdrop cleared. */
    g_wipe = 0;
    int bb = g_calls;
    orb_boot_overlay_backdrop();
    printf("backdrop wipes %d calls %d", g_wipe, g_calls - bb);
    for (int i = 0; i < g_wipe && i < 48; i++) printf(" %d", g_wipe_y[i]);
    printf("\n");
    g_now_us = 8150000;                                     /* 50 ms after the retry */
    int br = g_calls;
    orb_boot_overlay("verifying", 512u*1024u, 1024u*1024u, 0);
    printf("backdrop retry calls %d\n", g_calls - br);       /* expect 3: throttle cleared */

    /* The band is held only while the overlay owns the glass (orb-B's Wi-Fi, 2026-10-31):
     * release frees it; the next frame takes it back with no second boot wipe; a heap
     * that cannot give it falls back to the tile ring, which release then returns. */
    orb_boot_overlay_release();
    int rf = g_freed;
    orb_boot_overlay_release();                             /* nothing held: a no-op */
    g_wipe = 0;
    int rr = g_calls;
    g_now_us = 9000000;
    orb_boot_overlay("stored, rebooting", 0, 0, 0);
    printf("release freed %d twice %d rewipe %d redraw %d\n", rf, g_freed, g_wipe, g_calls - rr);
    orb_boot_overlay_release();
    g_heap_fail = 1;
    int bw = g_calls;
    g_now_us = 9500000;
    orb_boot_overlay("storing", 1u, 2u, 0);
    int b0 = g_borrow, r0 = g_return;
    orb_boot_overlay_release();
    printf("fallback borrow %d return_before %d return_after %d drawn %d\n",
           b0, r0, g_return, g_calls - bw);
    return 0;
}
"""

W, BANDS = 466, 24

def render(ink_font, s):
    """Glyph-space white cells of band_text(s): 5x7 bits, scale 3, pitch 18."""
    ink = []
    for gi, ch in enumerate(s):
        c = ord(ch)
        if c < 0x20 or c > 0x7E: c = 0x3F
        g = ink_font[c - 0x20]
        for col in range(5):
            for row in range(7):
                if g[col] & (1 << row):
                    ink.append((gi * 18 + col * 3, row * 3))
    return ink


def band_has_string(band, F, s, ncells=None):
    # centering counts the RAW bytes handed to the painter (each non-UTF8 byte
    # still costs one advance cell and prints as '?'), the same as band_text
    n = ncells if ncells is not None else len(s)
    w = n * 18
    x0 = (W - w) // 2
    want = {(x0 + px + sx, py + sy) for (px, py) in render(F, s)
            for sx in range(3) for sy in range(3)}
    got  = {(x, y) for y in range(BANDS) for x in range(W) if band[y * W + x] == 0xFFFF}
    return want == got

fails = checked = 0
def ok(cond, name, extra=""):
    global fails, checked
    checked += 1
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  [{extra}]"))
    if not cond: fails += 1

def main():
    src = open(SRC).read()
    F = lift_font(src)
    with tempfile.TemporaryDirectory() as tmp:
        inc = os.path.join(tmp, "inc")
        os.makedirs(inc)
        for name, body in HDRS.items():
            open(os.path.join(inc, name), "w").write(body)
        one = os.path.join(tmp, "one.c")
        open(one, "w").write(PROLOG + src + DRIVER)
        exe = os.path.join(tmp, "drv")
        cc = subprocess.run(["gcc", "-std=gnu11", "-O0", "-Wall", one, "-I", inc,
                             "-I", os.path.join(ROOT, "main", "display"), "-o", exe],
                            capture_output=True, text=True)
        if cc.returncode != 0:
            print(cc.stderr[:3000]); return 1
        ok(True, "the shipped overlay compiles standalone against the shim")

        env = dict(os.environ, OV_TAG=os.path.join(tmp, "ov"))
        out = subprocess.run([exe], capture_output=True, text=True,
                             check=True, env=env).stdout
        steps = {int(m.group(1)): int(m.group(2))
                 for m in re.finditer(r"step (\d+) calls (\d+)", out)}
        bands = {}
        for i in range(16):
            for f in os.listdir(tmp):
                m = re.fullmatch(r"ov\.b(\d+)\.y(\d+)", f)
                if m and int(m.group(1)) == i:
                    raw = open(os.path.join(tmp, f), "rb").read()
                    bands[i] = (int(m.group(2)),
                                list(struct.unpack("<" + "H" * (W * BANDS), raw)))

        # §32: the first draw of a boot wipes the panel. Every 466 rows must be
        # black before the first stage line — count AND coverage, so a wipe that
        # stopped halfway down the glass cannot pass. The CO530 keeps its frame
        # memory across a warm reset; without the wipe the new boot's three text
        # bands land composited onto the old life's frozen progress bar (orb-B,
        # 2026-10-22: a torn store's 47% bar under the fallback sentences).
        wm = re.search(r"wipe (\d+)([^\n]*)", out)
        wn = int(wm.group(1)) if wm else -1
        wy = [int(x) for x in wm.group(2).split()] if wm else []
        ok(wn == (466 + 11) // 12, f"the first draw blacks the panel: {wn} wipe strips", str(wn))
        ok(wy == list(range(0, 466, 12)), "the wipe strips tile the panel from row 0 past row 456", str(wy))

        # §32.8 store backdrop: the store door wipes the whole live glass before
        # the first "storing" frame, so the card cannot land on the parked menu.
        # It also clears the throttle so the following frame cannot be swallowed.
        bm = re.search(r"backdrop wipes (\d+) calls (\d+)([^\n]*)", out)
        bn, bc = (int(bm.group(1)), int(bm.group(2))) if bm else (-1, -1)
        by = [int(x) for x in bm.group(3).split()] if bm else []
        ok(bn == (466 + 11) // 12, f"the store backdrop blacks the whole panel: {bn} strips", str(bn))
        ok(by == list(range(0, 466, 12)), "the backdrop strips tile the panel from row 0 past row 456", str(by))
        ok(bn == (466 + 11) // 12 and bc == 0,
           "the backdrop commits only black strips — no content band counted", str(bc))
        brm = re.search(r"backdrop retry calls (\d+)", out)
        ok(brm and int(brm.group(1)) == 3,
           "the frame after the backdrop repaints, not throttled by the wipe it cleared",
           brm.group(1) if brm else "no line")

        # the band's lifetime: released when the dial takes the glass, taken back on
        # demand without re-wiping a live panel, and borrowed from the tile ring when
        # the heap cannot give it — then the ring goes back with it.
        rm = re.search(r"release freed (\d+) twice (\d+) rewipe (\d+) redraw (\d+)", out)
        ok(rm and rm.group(1) == "1" and rm.group(2) == "1",
           "release frees the band once, and a second release holds nothing to free",
           rm.group(0) if rm else "no line")
        ok(rm and rm.group(3) == "0" and rm.group(4) == "1",
           "the next frame takes the band back and draws, without a second boot wipe",
           rm.group(0) if rm else "no line")
        fm = re.search(r"fallback borrow (\d+) return_before (\d+) return_after (\d+) drawn (\d+)", out)
        ok(fm and fm.group(1) == "1" and fm.group(2) == "0" and fm.group(3) == "1" and fm.group(4) == "3",
           "a heap that refuses the band borrows the tile ring, draws the frame, and returns the ring on release",
           fm.group(0) if fm else "no line")

        # the scenario's draw counts, step by step
        ok(steps.get(0) == 1, "step 0: the first stage draws one band", str(steps))
        ok(steps.get(1) == 1, "step 1: same word at 2.5 s may redraw once (<= 10 Hz)")
        ok(steps.get(2) == 1, "step 2: the 4 s promotion redraws once")
        ok(steps.get(3) == 3, "step 3: the install frame costs three bands")
        ok(steps.get(4) == 0, "step 4: 10 ms later, identical frame is refused", str(steps))
        ok(steps.get(5) == 3, "step 5: a new named second redraws the frame", str(steps))
        ok(steps.get(6) == 1, "step 6: a new stage word always repaints")
        # §32.5 starvation: the seam refusing the first band must make the overlay
        # abandon the frame (0 counted) and the next identical beat must retry it (3),
        # proving (a) no restamp of the in-flight s_band, (b) no task abort, (c) the
        # starved flag defeats the 10 Hz throttle so a half-drawn frame is completed.
        sm = re.search(r"starve step calls (\d+)", out)
        rm = re.search(r"retry step calls (\d+)", out)
        ok(sm and int(sm.group(1)) == 0,
           "a refused first band abandons the frame — no band counted, task not aborted",
           sm.group(1) if sm else "no line")
        ok(rm and int(rm.group(1)) == 3,
           "the starved frame is retried on the next beat despite the throttle",
           rm.group(1) if rm else "no line")

        # §32.5 residual (a): the restamp AFTER a starvation must drain first.
        # The harness models the refused band as on-the-wire until the overlay
        # calls display_band_quiet(); a content commit handed over while it is
        # still inflight counts as a violation — the second-green-bar race the
        # 2026-10-23 store watched, pinned as an ORDERING rule, not a hope.
        fm = re.search(r"refused step calls (\d+)", out)
        ok(fm and int(fm.group(1)) == 0,
           "a band refused mid-store abandons that frame too", fm.group(1) if fm else "no line")
        tm = re.search(r"drain-timeout step calls (\d+)", out)
        ok(tm and int(tm.group(1)) == 0,
           "a starved frame whose drain times out is abandoned before any stamp lands",
           tm.group(1) if tm else "no line")
        dm = re.search(r"drained step calls (\d+)", out)
        ok(dm and int(dm.group(1)) == 3,
           "the beat after a successful drain paints the full three-band frame",
           dm.group(1) if dm else "no line")
        qm = re.search(r"quiet (\d+) violations (\d+)", out)
        ok(qm and int(qm.group(1)) >= 3 and int(qm.group(2)) == 0,
           "every restamp of the shared s_band followed a quiet-bus drain — zero commits rode "
           "the wire behind an un-retired band",
           qm.group(0) if qm else "no line")
        disp_src = open(os.path.join(ROOT, "main", "display", "display.c")).read()
        ok("esp_err_t display_band_quiet(void)" in disp_src
           and "band at r%d refused: the bus is not quiet" in disp_src,
           "display.c ships the drain seam and refuses a commit whose bus never quieted")

        # what those bands actually carry, decoded independently
        drawn = sorted(bands.items())          # global capture order preserved
        ok(band_has_string(drawn[0][1][1], F, "mapping"),
           "the first band decodes back to the word passed in — every glyph, centered")
        ok(band_has_string(drawn[2][1][1], F, "mapping 4s"),
           "the promoted frame names the elapsed seconds beside the stage")
        ok(band_has_string(drawn[3][1][1], F, "loading 4s"),
           "the install frame still names its stage (elapsed suffix rides with it)")
        ok(band_has_string(drawn[4][1][1], F, "50% 512/1024 KB"),
           "the second band does the bytes-in-KB arithmetic §6.2 asks for")
        bar = drawn[5][1][1]
        filled = {(x, y) for y in range(7, 17) for x in range(W) if bar[y * W + x] == 0xF507}
        track  = {(x, y) for y in range(7, 17) for x in range(W) if bar[y * W + x] == 0x0421}
        ok(len(filled) == 160 * 10, "half the track is arc-coloured at done/total = 1/2",
           f"px={len(filled)}")
        ok(len(track) == 160 * 10, "the other half stays on the dark track",
           f"px={len(track)}")

        # §32.5: a progress frame's three lines must LAND on the rows §6.2
        # names. The capture records the row of every committed band, and the
        # install frame of step 3 is captures 3, 4, 5 in global order. The
        # 2026-10-23 report of correct lines sent to incorrect rows was the
        # reused-buffer DMA race, fixed at the seam (display_band_commit
        # returns only drained); these pins are the geometry the glass keeps.
        ys = [bands[i][0] for i in sorted(bands)]
        ok(ys[3:6] == [184, 208, 232],
           "§32.7: the install frame's three bands form one contiguous card (rows 184/208/232, no gaps)", str(ys))
        ok(all(y % 2 == 0 for y in ys),
           "every committed band starts on an even row for the CO5300's row pairing", str(ys))
        ok(band_has_string(drawn[9][1][1], F, "store???cut 6s", 14),
           "an em dash lands as three ? — every byte renderable from the table")

        # §32.3: an over-wide line clips at the RIGHT edge only. Step 7 hands the
        # painter a 66-char failure line — the old code centered it at x=-361 and
        # the guards ate both ends, which is the cut-off "theme load failed
        # xxxxx" the operator read on the glass on 2026-10-23. The head must
        # start at x=0, every column the panel can hold must land, and the first
        # column past the edge must be gone.
        ok(steps.get(7) == 1, "step 7: the over-wide failure line paints once", str(steps))
        LONG = ("theme load failed 0123456789abcdef0123456789abcdef"
                "0123456789abcdef")
        want = set()
        for gi, ch in enumerate(LONG):
            g = F[ord(ch) - 0x20]
            for col in range(5):
                px = gi * 18 + col * 3          # the clamp: x0 = 0, never negative
                if px >= W:
                    break                      # the painter's own column break
                bits = g[col]
                for row in range(7):
                    if bits & (1 << row):
                        for sx in range(3):
                            for sy in range(3):
                                if px + sx < W:
                                    want.add((px + sx, row * 3 + sy))
        got = {(x, y) for y in range(BANDS) for x in range(W)
               if drawn[10][1][1][y * W + x] == 0xFFFF}
        ok(got == want and min(px for px, _ in got) == 0,
           "an over-wide line clips at the right edge, its head whole from x=0",
           f"want {len(want)}px, got {len(got)}px, min_x={min([px for px, _ in got] or [-1])}")
        main_src = open(os.path.join(ROOT, "main", "main.c")).read()
        ok('snprintf(line, sizeof line, "theme load failed %.6s"' in main_src
           and "char line[32];" in main_src,
           "the glass names the failure and six hex; the whole id rides the log")

        # F5: the update card, driven in its own process (card_scenario above)
        cenv = dict(os.environ, OV_TAG=os.path.join(tmp, "cv"), OV_CARD="1")
        cout = subprocess.run([exe], capture_output=True, text=True, check=True, env=cenv).stdout
        cb = {}
        for f in os.listdir(tmp):
            m = re.fullmatch(r"cv\.b(\d+)\.y(\d+)", f)
            if m:
                raw = open(os.path.join(tmp, f), "rb").read()
                cb[int(m.group(1))] = (int(m.group(2)), list(struct.unpack("<" + "H" * (W * BANDS), raw)))
        ok("card calls 3" in cout and "full calls 3" in cout and "failed calls 1" in cout,
           "F5: the update card is three bands, its last frame three, the failure line one", cout)
        ok(len(cb) >= 10 and band_has_string(cb[1][1], F, "Updating the firmware")
           and band_has_string(cb[2][1], F, "40% 1181/2884 KB"),
           "F5: the update card names its stage with no seconds 700 s into the boot, and its percent")
        ok(len(cb) >= 10 and band_has_string(cb[4][1], F, "Updating the firmware")
           and band_has_string(cb[5][1], F, "100% 2884/2884 KB"),
           "F5: 6 s into the card it still names no seconds (the bar is the progress)")
        ok(len(cb) >= 10 and band_has_string(cb[7][1], F, "Update failed") and cb[7][0] == 184,
           "F5: the failure line alone, on the stage row, no seconds")
        ok(len(cb) >= 10 and band_has_string(cb[8][1], F, "rebooting")
           and band_has_string(cb[9][1], F, "rebooting 5s"),
           "F5: a reboot parked mid-run counts its seconds from its own backdrop, not from the boot "
           "(it read \"rebooting 158s\" on the bench)")
        full = cb.get(6, (0, []))[1]
        if full:
            fill = {(x, y) for y in range(7, 17) for x in range(W) if full[y * W + x] == 0xF507}
            ok(len(fill) == 320 * 10, "F5: the last frame's bar is full", "px=%d" % len(fill))

        ok(F[0] == [0, 0, 0, 0, 0], "codepoint 0x20 is blank")
        ok(F[ord("A") - 0x20][0] == 0x7E and F[ord("Z") - 0x20][0] == 0x61,
           "ASCII extremes keep their bit patterns")
        ok(all(any(c for c in g) for g in F[1:]), "no other codepoint is blank-by-accident")

        print(f"\n== boot overlay mirror: {checked} checks, {fails} failure(s)")
        return 1 if fails else 0

if __name__ == "__main__":
    sys.exit(main())