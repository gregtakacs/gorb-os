#!/usr/bin/env python3
"""The setup erase's progress line: the paint rule and the sector estimate.

    python3 tools/host_sdw_erase_test.py

v192 ruling 2 says a clean-slate erase shows where it is; ruling 3 says the bar must not
invent a figure it does not have. Both halves are arithmetic, so both are lifted out of the
shipped sources and compiled here rather than restated in Python:

1. THE ESTIMATE (orb_sd.c's fmt_estimate_sectors). FatFs f_mkfs on the geometry this build
   asks for: 30,757 sectors on the 32 GB card, a 2 GB card 1,957, and every geometry f_mkfs
   would not answer FAT32 for — too big, too small, a sector size no FatFs build can hold, a
   card reporting nothing at all — answers 0, which is the caller's signal to draw no bar.
   Checked against an independent Python reading of ff.c (6035, 6239-6241, 6343-6355, 6372).
2. THE PAINT RULE (orb_sdw.c's orb_sdw_erase_step). A report is clamped to its target, never
   moves backwards, and between the first frame and the last arrives at most once per
   ORB_SDW_ERASE_PAINT_US — with the frame that fills the bar allowed through the window,
   because an erase that ends between two beats must end honest on the glass. An unknown
   total (0) is the stage line with the figures (0, 0): never a bar, never a percentage. The
   clock is an argument, so the rows below are exact rather than timing-dependent.
3. THE SHAPE OF THE CALL, by lint: the first moment of the boot paints before the first slow
   call of the setup boot; the erase's overlay call carries its figures instead of the old
   (0, 0, 0); the counting hook is taken back off the drive it went on; and nothing this step
   added reaches the knob's press gate (R6 — the fresh bit is still RAM, still read once).

The lifts fail LOUDLY if the code they extract has moved: a lift that silently came back
empty would keep reporting green while testing nothing.
"""
import os, re, shutil, subprocess, sys, tempfile

ROOT = (sys.argv[sys.argv.index("--root") + 1] if "--root" in sys.argv
        else os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
P = lambda *a: os.path.join(ROOT, *a)
SDW_C, SD_C, SD_H = (P("main", "sd", f) for f in ("orb_sdw.c", "orb_sd.c", "orb_sd.h"))
MAIN_C = P("main", "main.c")
for p in (SDW_C, SD_C, SD_H, MAIN_C):
    if not os.path.exists(p):
        sys.exit("missing " + p + " — the lifts below have no fallback")
sdw, sd, mn = (open(p, errors="replace").read() for p in (SDW_C, SD_C, MAIN_C))


def lift(text, pattern, where):
    m = re.search(pattern, text, re.S)
    if not m:
        sys.exit("could not lift %r from %s — did the code move? Dying here is the point: "
                 "an empty lift would keep this suite green while testing a copy that no "
                 "longer ships." % (pattern, where))
    return m.group(0)


# ---- lifted text -------------------------------------------------------------------------
PAINT_DEF = lift(sdw, r"#define ORB_SDW_ERASE_PAINT_US\s+\d+", SDW_C)
ERASE_T = lift(sdw, r"typedef struct \{[^{}]*\} orb_sdw_erase_t;", SDW_C)
F_STEP = lift(sdw, r"static bool orb_sdw_erase_step\(orb_sdw_erase_t \*v[\s\S]*?\n\}", SDW_C)
TRACK_DEF = lift(sd, r"#define FMT_N_SEC_TRACK\s+\d+", SD_C)
F_EST = lift(sd, r"static uint32_t fmt_estimate_sectors\(const sdmmc_card_t \*card\)"
                 r"\n\{[\s\S]*?\n\}", SD_C)
AU_DEF = lift(sd, r"#define ORB_SD_ALLOC_UNIT\s+\(?[\d\s*]+\)?", SD_C)
AU_M = re.search(r"#define\s+ORB_SD_ALLOC_UNIT\s+\(?(\d+)\s*\*\s*(\d+)\)?", sd)
if not AU_M:
    sys.exit("could not read ORB_SD_ALLOC_UNIT from orb_sd.c — the estimate prices a cluster "
             "size this suite can no longer see")
AU = int(AU_M.group(1)) * int(AU_M.group(2))


# Python's independent reading of the same ff.c arithmetic, for the rows below.
def est(sector_size, capacity, track=63, au=AU):
    ss, cap = sector_size, capacity
    if ss == 0 or cap <= track or ss > 4096 or ss & (ss - 1):
        return 0
    pau = au // ss
    if pau == 0 or pau & (pau - 1):
        return 0
    sz_vol = cap - track
    n_clst = sz_vol // pau
    if n_clst <= 0xFFF5 or n_clst > 0x0FFFFFF5:
        return 0                              # f_mkfs would not answer FAT32 here
    sz_fat = (n_clst * 4 + 8 + ss - 1) // ss
    total = 1 + 1 + 3 + 2 * sz_fat + pau      # MBR, VBR, 3 partners, both FATs, root dir
    return 0 if total > cap or total > 0xFFFFFFFF else total


CARDS = [
    (512, 62914560, "32 GB card"),
    (512, 31457280, "16 GB card"),
    (512, 15728640, "8 GB card"),
    (512, 3932160, "2 GB card"),
    (512, 1973248, "1 GB card: FAT16 geometry, so no bar"),
    (512, 4294967295, "the largest count a uint32 can name (2 TB)"),
    (4096, 7864320, "a 4 Kn sector card"),
    (8192, 62914560, "a sector size past what FatFs is built for"),
    (512, 63, "a card whose volume would be empty"),
    (512, 64, "a card two sectors bigger than that"),
    (0, 62914560, "a card that reported no sector size"),
    (3, 62914560, "a sector size that is not a power of two"),
    (512, 0, "a card reporting no capacity"),
]
ROWS = "\n".join('    { %dULL, %dULL, %dUL, "%s" },' % (ss, cap, est(ss, cap), why)
                 for ss, cap, why in CARDS)
C_MAIN = r"""
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>

/* The fake card: the two fields the estimate reads, in the shape it reads them. */
typedef struct { uint32_t sector_size; uint32_t capacity; } fake_csd_t;
typedef struct { fake_csd_t csd; } fake_card_t;
#define sdmmc_card_t fake_card_t

static const struct { uint64_t ss, cap; uint32_t want; const char *why; } k_cards[] = {
%(ROWS)s
};

/* ---- lifted from orb_sdw.c ------------------------------------------------------------ */
%(PAINT_DEF)s
%(ERASE_T)s
%(F_STEP)s

/* ---- lifted from orb_sd.c ------------------------------------------------------------- */
%(AU_DEF)s
%(TRACK_DEF)s
%(F_EST)s

static int fails;
#define CHECK(ok, what) do { if (!(ok)) { printf("FAIL %%s\n", what); fails++; } } while (0)

static orb_sdw_erase_t v;
static uint32_t pd, pt;

static int paint(uint32_t done, uint32_t total, int64_t at)
{
    if (!orb_sdw_erase_step(&v, done, total, at))
        return 0;
    pd = v.done; pt = v.total;
    return 1;
}
static void reset(void) { memset(&v, 0, sizeof v); pd = pt = 0xFFFFFFFFu; }

int main(void)
{
    /* ---- 1. the estimate: priced, or honestly zero ------------------------------------ */
    CHECK(ORB_SD_ALLOC_UNIT == %(AU)s,
          "the mount config's cluster size and the one Python's mirror priced the rows at "
          "are the same number");
    CHECK(fmt_estimate_sectors(0) == 0, "no card at all answers 0 (no bar)");
    for (unsigned i = 0; i < sizeof k_cards / sizeof k_cards[0]; i++) {
        const fake_card_t c = { { (uint32_t)k_cards[i].ss, (uint32_t)k_cards[i].cap } };
        const uint32_t got = fmt_estimate_sectors((const sdmmc_card_t *)&c);
        char m[160];
        snprintf(m, sizeof m, "estimate(%%s) = %%u, expected %%u",
                 k_cards[i].why, got, k_cards[i].want);
        CHECK(got == k_cards[i].want, m);
    }
    CHECK(fmt_estimate_sectors((const sdmmc_card_t *)&(fake_card_t){{512, 62914560}}) == 30757,
          "the 32 GB card is priced at 30,757 sectors (5 + two 15,360-sector FATs + the "
          "32-sector root dir) — the figure the bar moves toward");

    /* ---- 2. clamp, and what an unknown total looks like on the glass ------------------ */
    reset();
    CHECK(paint(500, 1000, 0), "the first frame paints");
    CHECK(pd == 500 && pt == 1000, "and shows the figures it was given");
    CHECK(paint(1500, 1000, 50000) && pd == 1000 && pt == 1000,
          "an overshoot is never shown as more than 100%%, and lands as the full bar");
    reset();
    CHECK(paint(0xFFFFFFFFu, 1000, 0) && pd == 1000,
          "a uint32 report on a small target clamps to the target");
    reset();
    CHECK(paint(0, 0, 0) && pd == 0 && pt == 0, "an unknown total paints (0, 0): no bar");
    CHECK(!paint(7, 0, 200000), "and a stray figure never turns it into a bar");

    /* ---- 3. the 100 ms rule, and the frame that always gets through ------------------- */
    reset();
    CHECK(paint(0, 1000, 0), "the empty bar is the first frame");
    CHECK(!paint(3, 1000, 50000), "50 ms later: still inside the window");
    CHECK(paint(4, 1000, 100000) && pd == 4, "100 ms later: the newest figure, not the skipped one");
    CHECK(!paint(999, 1000, 120000), "a mid-window frame is dropped");
    CHECK(paint(1000, 1000, 120000) && pd == 1000 && pt == 1000,
          "the frame that FILLS the bar goes through the window");

    /* ---- 4. monotone across reorder, over a whole erase ------------------------------- */
    reset();
    paint(400, 1000, 0);
    CHECK(!paint(300, 1000, 200000), "a report backwards is not painted");
    CHECK(pd == 400, "and the glass keeps the figure it had");
    CHECK(paint(420, 1000, 300000), "the next step forward still paints");
    reset();
    for (uint32_t d = 0; d <= 30757; d++)              /* every sector, one report each */
        paint(d, 30757, (int64_t)d * 1000);
    CHECK(pd == 30757 && pt == 30757, "a format reporting every sector ends on a full bar");
    reset();
    paint(30757, 30757, 0);
    for (uint32_t d = 1; d < 30757; d++)               /* the same erase, reported backwards */
        paint(d, 30757, (int64_t)d * 100000);
    CHECK(pd == 30757, "and a backwards stream never rewinds the line");

    /* ---- 5. the counter's edge -------------------------------------------------------- */
    reset();
    CHECK(paint(0xFFFFFFFFu, 0xFFFFFFFFu, 0) && pd == 0xFFFFFFFFu && pt == 0xFFFFFFFFu,
          "the largest card geometry's last frame is (total, total), not an overflow");

    printf("%%s %%d failure(s)\n", fails ? "FAIL" : "ok", fails);
    return fails != 0;
}
""" % dict(ROWS=ROWS, PAINT_DEF=PAINT_DEF, ERASE_T=ERASE_T, F_STEP=F_STEP,
           AU_DEF=AU_DEF, TRACK_DEF=TRACK_DEF, F_EST=F_EST, AU=AU)


def run_c():
    cc = next((c for c in ("gcc", "cc", "clang") if shutil.which(c)), None)
    if not cc:
        print("SKIP  no C compiler on PATH — the lifted rule above is untested")
        return 0
    tmp = tempfile.mkdtemp()
    try:
        src = os.path.join(tmp, "h.c")
        open(src, "w").write(C_MAIN)
        exe = os.path.join(tmp, "h")
        b = subprocess.run([cc, "-O1", "-Wall", "-Wextra", "-std=c11", src, "-o", exe],
                           capture_output=True, text=True)
        if b.returncode:
            print("FAIL the lifted sources do not compile:\n" + b.stderr)
            return 1
        warn = [w for w in b.stderr.splitlines() if "warning:" in w]
        if warn:
            print("FAIL the lifted sources warn:\n" + "\n".join(warn))
            return 1
        r = subprocess.run([exe], capture_output=True, text=True)
        sys.stdout.write(r.stdout)
        return r.returncode
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def fn_body(src, sig):
    i = src.find(sig)
    if i < 0:
        return None
    j = src.index("{", i)
    depth = 0
    for k in range(j, len(src)):
        if src[k] == "{":
            depth += 1
        elif src[k] == "}":
            depth -= 1
            if depth == 0:
                return src[j:k + 1]
    return None
def lints():
    """What a host build cannot see: when the line first appears, what it carries, that the
    hook is undoable, and that the press gate is still alone in its own business."""
    rc = 0

    def fail(m):
        nonlocal rc
        print("FAIL " + m)
        rc = 1

    # -- the first moment: the panel is up and a word is on the glass before the boot's first
    #    slow call, so the erase's line is never the first thing the overlay is asked for --
    app = re.sub(r"/\*.*?\*/|//[^\n]*", "", fn_body(mn, "void app_main(void)") or "", flags=re.S)
    order = [app.find(x) for x in ("display_panel_early()", "orb_boot_overlay_word(ORB_BOOT_STARTING",
                                   "setup_boot(", "orb_sdw_boot()")]
    if min(order) < 0 or order != sorted(order):
        fail("main.c: the panel and the first boot word must come before setup_boot() and "
             "before orb_sdw_boot() — the erase's line has to land on a live overlay")

    # -- the erase line carries its figures --
    if "orb_boot_overlay_word(ORB_BOOT_ERASING_SD_CARD, 0, 0, 0)" in sdw:
        fail("orb_sdw.c: the erase still paints (0, 0, 0) — a bare stage line is exactly "
             "what this step replaced")
    if "orb_boot_overlay_word(ORB_BOOT_ERASING_SD_CARD, s_erase.done, s_erase.total, 0)" not in sdw:
        fail("orb_sdw.c: the erase's overlay call must carry the frame's own done/total")

    # -- the counting hook is a visit, not a move: the pristine glue goes back on --
    fmt = fn_body(sd, "esp_err_t orb_sd_format_mounted(orb_sd_fmt_pct_t pct, void *ctx)") or ""
    if not fmt:
        fail("orb_sd.c: orb_sd_format_mounted no longer takes the progress callback")
    if fn_body(sd, "esp_err_t orb_sd_format_unreadable(orb_sd_fmt_pct_t pct, void *ctx)") is None:
        fail("orb_sd.c: orb_sd_format_unreadable no longer takes the progress callback")
    if "fmt_hook(s_card, 1)" not in fmt or "fmt_hook(s_card, 0)" not in fmt:
        fail("orb_sd.c: the counting diskio hook must go on AND come off the same drive")
    if "ff_diskio_register_sdmmc(pdrv" not in sd:
        fail("orb_sd.c: taking the hook off means re-registering IDF's own glue, not a copy of it")
    impl = sd[sd.find("static const ff_diskio_impl_t s_fmt_impl_counting = {"):]
    impl = impl[:impl.find("};") + 1] if impl else ""
    if ".write = &fmt_glue_write," not in impl:
        fail("orb_sd.c: the counting impl no longer routes writes through fmt_glue_write")
    w = fn_body(sd, "static DRESULT fmt_glue_write(BYTE pdrv, const BYTE *buff, DWORD sector, UINT count)") or ""
    if "sdmmc_write_sectors" not in w or "fmt_report(s_fmt.done += count)" not in w:
        fail("orb_sd.c: fmt_glue_write must count the sectors the card accepted — the count "
             "is the bar, and a failed write is not progress")
    # The trap this step already fell into once: IDF's own sdmmc glue is `static` in
    # diskio_sdmmc.c, so an extern-declared ff_sdmmc_* compiles and dies at the link.
    if re.search(r"\bextern\s+\w+\s+ff_sdmmc_", sd):
        fail("orb_sd.c: externs an ff_sdmmc_* symbol — IDF keeps those static, so the build "
             "would fail at the link. The counting copy calls the public sdmmc API instead.")
    if "orb_sd_format_mounted(erase_pct" not in sdw or "orb_sd_format_unreadable(erase_pct" not in sdw:
        fail("orb_sdw.c: the boot step must hand the format its own progress thunk")

    # -- the cluster size the estimate prices is the one the volume is mounted with: one
    #    name, used at both places, or the two drift apart and the bar moves toward a
    #    sector count the format will not reach --
    if ".allocation_unit_size   = ORB_SD_ALLOC_UNIT," not in sd:
        fail("orb_sd.c: the mount config no longer takes its allocation_unit_size from "
             "ORB_SD_ALLOC_UNIT — the estimate would price a cluster size the card was not "
             "mounted with")

    # -- R6: nothing here touches the press gate. The fresh bit stays RAM-only, declared/set/
    #    read at three places, and the erase's progress code names no storage and no knob. --
    if "static bool s_fresh_chip;" not in sdw:
        fail("orb_sdw.c: R6's fresh-chip bit is no longer RAM-only")
    n = len(re.findall(r"\bs_fresh_chip\b", sdw))
    if n != 3:
        fail("orb_sdw.c: R6's fresh bit should appear at exactly three places, declared, set "
             "and read (%d)" % n)
    block = sdw[sdw.find("#define ORB_SDW_ERASE_PAINT_US"):sdw.find("bool orb_sdw_boot(void)")]
    if re.search(r"nvs_|SDW_NVS_KEY|orb_sdw_door|orb_sdw_serial|knob|rec_store", block):
        fail("orb_sdw.c: the erase's progress code reaches for storage or the press gate")
    for name in ("orb_sd_format_mounted", "orb_sd_format_unreadable"):
        who = sorted({f for dp, _, fs in os.walk(P("main")) for f in fs
                      if f.endswith((".c", ".h")) and f not in ("orb_sd.c", "orb_sd.h")
                      and re.search(r"\b" + name + r"\s*\(",
                                    open(os.path.join(dp, f), errors="replace").read())})
        if who != ["orb_sdw.c"]:
            fail("%s is now called from %s — the setup erase's boot step is its only caller"
                 % (name, who or "nowhere"))
    return rc


rc = run_c() or lints()
print("%s %d failure(s)" % ("FAIL" if rc else "ok", 1 if rc else 0))
sys.exit(1 if rc else 0)

