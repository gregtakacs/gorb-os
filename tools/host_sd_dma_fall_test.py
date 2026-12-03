#!/usr/bin/env python3
"""v192 §8 — the SD DMA fall-through coalescer, at the host.

The shipped main/sd/orb_sd_dma.c keeps the coalescer between two markers as
pure C99 (+ <string.h>/<stdio.h>); this suite lifts that block verbatim,
compiles it against a fake clock and a fake mutex, and drives the fall paths
as the firmware's calls would. Everything it asserts:

  pins     the source carries the markers, the window/row-cap defines, and
           exactly the two line shapes §8 names, and the fall paths around the
           region still count what they always counted;
  lines    every emitted line, character for character, for the shapes the
           soak and the boot leave behind;
  ledger   the readout's arithmetic: falls named, owed, folded, lost, cache-off
           — and no fall that vanishes;
  soak     the flood's shape: one loop's 12,057 falls cost two lines, and a
           distinct problem inside the flood still gets its own line.

Run with --mutations to check that this file's assertions actually bite: each
listed source mutation must break at least one scenario.

No ESP-IDF, no device: cc and python3 only.
"""
import os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SRC  = os.path.join(HERE, "..", "main", "sd", "orb_sd_dma.c")

BEGIN = "/* orb_sd_dma fall coalescer begin */"
END   = "/* orb_sd_dma fall coalescer end */"

CHECKS = []
def ck(cond, what):
    CHECKS.append((bool(cond), what))
    return cond

# ---------------------------------------------------------------- source pins
# The region and its knobs live in the shipped file; the host copy below must
# stay in step with them, so a rename or a reworded line fails here first.
DEFINES = [
    "#define ORB_SD_DMA_FALL_WINDOW_US   60000000",
    "#define ORB_SD_DMA_FALL_SOURCES     8",
    "#define ORB_SD_DMA_TASK_MAX         24",
]
FMTS = [
    '"%u B from \\"%s\\" fell through (%s)"',            # the verbatim line
    '"fell through: %s more from \\"%s\\" (%s) in %us"', # the summary line
]

def region(text):
    """The lifted block, verbatim, plus the stats getter that follows it."""
    i = text.index(BEGIN); j = text.index(END, i)
    block = text[i:j]
    # The readout getter sits between the region and the next firmware function.
    k = text.index("/* An internal-DMA ask that came from task context", j)
    block += text[j:k]
    return block

def pins(src):
    for d in DEFINES:
        ck(d in src, "the source defines " + d.split()[1] + " at §8's value")
    for f in FMTS:
        ck(f in src, "the source keeps the line shape " + f)
    ck(src.count(BEGIN) == 1 and src.count(END) == 1,
       "the coalescer region is delimited exactly once, and the suite lifts it")
    # Counting philosophy: s_falls still moves on every fall path, ISR callers
    # still pass through unlogged, and cache-off falls are counted, not printed.
    for pat, what in [
        (r"static inline IRAM_ATTR bool for_arena\(.*?size && size <= ORB_SD_DMA_MAX_ASK && !xPortInIsrContext\(\);",
         "an ISR-context ask still passes through the arena untouched"),
        (r"too_big_fall\(.*?\{\s*if \(s_heap && .*?\{\s*s_falls\+\+;",
         "a too-big ask still bumps s_falls before anything else"),
        (r"if \(!spi_flash_cache_enabled\(\)\) \{ s_unshown\+\+; return; \}",
         "a cache-off fall is counted as unprintable and reaches no line"),
        # v1.9.16c F1: the room test sits before the coalescer and before any line is built, so
        # a short-stacked caller (tiT) counts its fall as unshown and prints nothing.
        (r"if \(!orb_sd_dma_fall_room\(stack_left_here\(\)\)\) \{ s_unshown\+\+; return; \}"
         r"[^\n]*\n\s*const TaskHandle_t me = xTaskGetCurrentTaskHandle\(\);[\s\S]*?orb_sd_dma_fall_note\(",
         "a caller short of stack (lwIP's tiT) is counted as unshown before any line is built"),
        (r"const uint8_t \*lo = pxTaskGetStackStart\(NULL\);\s*"
         r"const uint8_t \*sp = \(const uint8_t \*\)esp_cpu_get_sp\(\);\s*"
         r"return \(lo && sp > lo\) \? \(uint32_t\)\(sp - lo\) : 0u;",
         "the room is the running task's own: stack pointer minus its stack's lowest address, 0 unknown"),
    ]:
        ck(re.search(pat, src, re.S), what)
    # The door's readout: the line exists, is guarded by a real fall count, and
    # every ledger word the suite checks appears in it.
    net = open(os.path.join(HERE, "..", "main", "net", "orb_net.c"),
               encoding="utf-8").read()
    # The door's readout: the whole block is the SD module's own rendering,
    # reached through a weak seam (a build without the SD module linked, host
    # harnesses included, simply shows no `# sd:` line — see host_log_door_test).
    net = open(os.path.join(HERE, "..", "main", "net", "orb_net.c"),
               encoding="utf-8").read()
    ck("__attribute__((weak)) extern int orb_sd_dma_fall_line(char *, int);" in net and
       "&orb_sd_dma_fall_line != NULL" in net,
       "the log door's `# sd:` line rides a weak seam into the SD module's renderer")
    ck('"# sd: dma_falls %u shown %u owed %u lost %u folded %u cache-off %u\\n"' in src and
       '"# sd:   %s %-12s %u fell %u unlogged\\n"' in src,
       "the renderer owns the door's wording: the ledger line and one row per source")

# ------------------------------------------------------------- the host build
# The four knobs the lifted block needs, plus the two readout structs, are read
# from the shipped files themselves — no second copy to drift.
def harness_c(text, hdr):
    defines = "\n".join(d for d in DEFINES) + "\n#define ORB_SD_DMA_MAX_ASK  4096\n"
    st = re.search(r"typedef struct \{\n(?:[^\}]*?)\} orb_sd_dma_fall_row_out_t;", hdr)
    ss = re.search(r"typedef struct \{\n(?:[^\}]*?)\} orb_sd_dma_fall_stats_t;", hdr)
    hdefs = "\n".join(l for l in hdr.splitlines()
                      if l.startswith("#define ORB_SD_DMA_FALL_"))
    assert st and ss and hdefs, "the header's readout structs and knobs are shaped as expected"
    return f'''#include <stdint.h>
#include <stdio.h>
#include <string.h>
/* The lifted block's world: a mutex that never blocks, the two counters the
 * firmware's fall paths keep, and nothing else. */
typedef int portMUX_TYPE;
static portMUX_TYPE s_mux;
#define portENTER_CRITICAL_SAFE(m) ((void)(m))
#define portEXIT_CRITICAL_SAFE(m)  ((void)(m))
static volatile uint32_t s_logged;
static volatile uint32_t s_unshown;
/* The arena's own stats entry, as the real file defines it above the region:
 * the fall count is exactly what the driver's fall1 noted. */
void orb_sd_dma_stats(uint32_t *, uint32_t *, uint32_t *);
{defines}
{hdefs}
{st.group(0)}
{ss.group(0)}
{region(text)}
/* the driver: feeds falls at named clock times, prints every line that came
 * out, then the ledger, exactly as the door reads it */
static char line[128];
static int  shown;
static uint32_t s_falls_noted;
static void fall(const char *task, uint32_t size, long long t_us) {{
    orb_sd_dma_fall_note(task, size, (int64_t)t_us, line, sizeof line);
    if (line[0]) {{ shown++; s_logged++; printf("L %02d|%s|\\n", shown, line); }}
}}
static void ledger(void) {{
    orb_sd_dma_fall_stats_t st;
    orb_sd_dma_fall_row_out_t rows[12];
    orb_sd_dma_fall_stats(&st, rows, 12);
    printf("T logged=%u unshown=%u owed=%u lost=%u folded=%u live=%u shown=%u\\n",
           st.logged, st.unshown, st.owed, st.lost, st.folded, st.live, st.rows_shown);
    printf("B %u %u|%u %u\\n", st.live_total[0], st.live_pending[0],
           st.live_total[1], st.live_pending[1]);
    uint32_t rec = st.live_total[0] + st.live_total[1] + st.folded + st.lost;
    uint32_t noted = (uint32_t)s_falls_noted;
    printf("R %s (noted=%u rec=%u)\\n", rec == noted ? "ok" : "MISMATCH", noted, rec);
    for (uint32_t i = 0; i < st.rows_shown; i++)
        printf("W %s|%s|%u|%u\\n", rows[i].name[0] ? rows[i].name : "-",
               rows[i].bucket ? "big" : "busy", rows[i].total, rows[i].pending);
}}
static uint32_t s_falls_noted;
void orb_sd_dma_stats(uint32_t *f, uint32_t *m, uint32_t *fa)
{{
    if (f) *f = 4608u - (s_falls_noted & 15u);
    if (m) *m = 3072u;
    if (fa) *fa = s_falls_noted;
}}
static void fall1(const char *t, uint32_t sz, long long us) {{ s_falls_noted++; fall(t, sz, us); }}
int main(int argc, char **argv) {{
    const char *s = argv[1];
    if (!strcmp(s, "s1")) {{                       /* one source's window */
        fall1("ring", 1024, 0);
        fall1("ring", 1024, 10000000); fall1("ring", 1024, 20000000);
        fall1("ring", 1024, 30000000); fall1("ring", 1024, 60000000);
        ledger();
    }} else if (!strcmp(s, "s2")) {{                /* two buckets stay distinct */
        fall1("http", 1024, 0); fall1("http", 4097, 0);
        fall1("http", 1024, 61000000); fall1("http", 4097, 61000000);
        ledger();
    }} else if (!strcmp(s, "s3")) {{                /* a caller with no name */
        fall1(NULL, 512, 0); fall1("", 60000, 0);
        ledger();
    }} else if (!strcmp(s, "s4")) {{                /* the cap evicts, never drops */
        char nm[8];
        for (int i = 0; i < 9; i++) {{
            snprintf(nm, sizeof nm, "t%u", (unsigned)i);
            fall1(nm, 1024, i * 1000000);
        }}
        ledger();
        for (int i = 0; i < 9; i++) {{
            snprintf(nm, sizeof nm, "t%u", (unsigned)i);
            fall1(nm, 1024, 100000000 + i * 1000000);
        }}
        ledger();
    }} else if (!strcmp(s, "s5")) {{                /* saturation: 9999+ once */
        for (int i = 0; i < 10002; i++) fall1("flood", 1024, i);
        fall1("flood", 1024, 200000000);
        ledger();
    }} else if (!strcmp(s, "s6")) {{                /* a clock that jumped back */
        fall1("jump", 1024, 100000000);
        fall1("jump", 1024, 50000000); fall1("jump", 1024, 59000000);
        fall1("jump", 1024, 111000000);
        ledger();
    }} else if (!strcmp(s, "s7")) {{                /* the soak's shape */
        for (int i = 0; i < 30000; i++) fall1("disp_ring", 18640, i * 10000);
        fall1("boot", 4097, 0);
        fall1("boot", 1024, 0);
        printf("N %u\\n", (unsigned)shown);
        ledger();
    }} else if (!strcmp(s, "s8")) {{                /* eviction of a row owed a line */
        char nm[8];
        for (int i = 0; i < 9; i++) {{
            snprintf(nm, sizeof nm, "t%u", (unsigned)i);
            fall1(nm, 1024, i * 1000000);
        }}
        fall1("t5", 1024, 65000000);                        /* its summary */
        fall1("t5", 1024, 66000000); fall1("t5", 1024, 67000000);
        for (int i = 0; i < 5; i++) {{                      /* the hand reaches t5 */
            snprintf(nm, sizeof nm, "n%u", (unsigned)i);
            fall1(nm, 1024, 68000000 + i * 1000000);
        }}
        ledger();
    }} else if (!strcmp(s, "s9")) {{                /* the door's own rendering */
        char dl[320];
        printf("Q %d\\n", orb_sd_dma_fall_line(dl, sizeof dl));
        fall1("door", 1024, 0); fall1("door", 1024, 1000000);
        fall1("dbig", 5000, 0);
        int w = orb_sd_dma_fall_line(dl, (int)sizeof dl);
        printf("D %d|%s", w, dl);
        int s = orb_sd_dma_fall_line(dl, 8);                    /* too small: 0 and empty */
        printf("S %d %d\\n", s, dl[0]);
    }} else if (!strcmp(s, "s10")) {{               /* §8's hostile rows */
        fall1("abcdefghijklmnopqrstuvwxyz0123", 1024, 0);  /* 30 chars: caps at 24 */
        fall1("abcdefghijklmnopqrstuvwx", 1024, 65000000);  /* the cap's form: same row */
        fall1("bound", 4096, 0);                            /* at MAX_ASK: served-shaped */
        fall1("bound", 4097, 0);                            /* one past: the too-big half */
        ledger();
    }} else if (!strcmp(s, "s11")) {{               /* F1: the stack-room test's edge */
        const uint32_t at[] = {{ 0u, 1024u, 3071u, 3072u, 8192u }};
        for (int i = 0; i < 5; i++) printf("F %u %d\\n", (unsigned)at[i], orb_sd_dma_fall_room(at[i]));
    }} else return 2;
    return 0;
}}
'''

def build(tmp, text, hdr):
    c = os.path.join(tmp, "fall.c")
    with open(c, "w", encoding="utf-8") as f:
        f.write(harness_c(text, hdr))
    exe = os.path.join(tmp, "fall")
    r = subprocess.run(["cc", "-std=c99", "-O1", "-Wall", "-Wextra", "-Wno-unused-parameter",
                        "-o", exe, c], capture_output=True, text=True)
    return (exe, r.stderr) if r.returncode == 0 else (None, r.stderr)

def run(exe, scen):
    r = subprocess.run([exe, scen], capture_output=True, text=True, timeout=120)
    return r.stdout.strip().splitlines()

# What each scenario must print, line for line. The wording here IS §8's: a
# first occurrence verbatim, one summary per source per window, and a ledger
# that adds up. The R line is the reconciliation: every fall the driver noted
# is in a live row or in a fold, none of them gone.
EXPECT = {
    "s1": ["L 01|1024 B from \"ring\" fell through (arena busy)|",
           "L 02|fell through: 4 more from \"ring\" (arena busy) in 60s|",
           "T logged=2 unshown=0 owed=0 lost=0 folded=0 live=1 shown=1",
           "B 5 0|0 0", "R ok (noted=5 rec=5)",
           "W ring|busy|5|0"],
    "s2": ["L 01|1024 B from \"http\" fell through (arena busy)|",
           "L 02|4097 B from \"http\" fell through (too big)|",
           "L 03|fell through: 1 more from \"http\" (arena busy) in 61s|",
           "L 04|fell through: 1 more from \"http\" (too big) in 61s|",
           "T logged=4 unshown=0 owed=0 lost=0 folded=0 live=2 shown=2",
           "B 2 0|2 0", "R ok (noted=4 rec=4)",
           "W http|busy|2|0", "W http|big|2|0"],
    "s3": ["L 01|512 B from \"?\" fell through (arena busy)|",
           "L 02|60000 B from \"?\" fell through (too big)|",
           "T logged=2 unshown=0 owed=0 lost=0 folded=0 live=2 shown=2",
           "B 1 0|1 0", "R ok (noted=2 rec=2)",
           "W -|busy|1|0", "W -|big|1|0"],
    "s4": ["L 01|1024 B from \"t0\" fell through (arena busy)|",
           "L 02|1024 B from \"t1\" fell through (arena busy)|",
           "L 03|1024 B from \"t2\" fell through (arena busy)|",
           "L 04|1024 B from \"t3\" fell through (arena busy)|",
           "L 05|1024 B from \"t4\" fell through (arena busy)|",
           "L 06|1024 B from \"t5\" fell through (arena busy)|",
           "L 07|1024 B from \"t6\" fell through (arena busy)|",
           "L 08|1024 B from \"t7\" fell through (arena busy)|",
           "L 09|1024 B from \"t8\" fell through (arena busy)|",
           "T logged=9 unshown=0 owed=0 lost=0 folded=1 live=8 shown=9",
           "B 8 0|0 0", "R ok (noted=9 rec=9)",
           "W t8|busy|1|0", "W t1|busy|1|0", "W t2|busy|1|0", "W t3|busy|1|0",
           "W t4|busy|1|0", "W t5|busy|1|0", "W t6|busy|1|0", "W t7|busy|1|0",
           "W -|busy|1|0",
           # pass two: nine more falls. Every name the eviction cascade already
           # dropped is a NEW source and gets its verbatim line again; every fold
           # carries its row's whole count. Nothing is owed: no row was summarized.
           "L 10|1024 B from \"t0\" fell through (arena busy)|",
           "L 11|1024 B from \"t1\" fell through (arena busy)|",
           "L 12|1024 B from \"t2\" fell through (arena busy)|",
           "L 13|1024 B from \"t3\" fell through (arena busy)|",
           "L 14|1024 B from \"t4\" fell through (arena busy)|",
           "L 15|1024 B from \"t5\" fell through (arena busy)|",
           "L 16|1024 B from \"t6\" fell through (arena busy)|",
           "L 17|1024 B from \"t7\" fell through (arena busy)|",
           "L 18|1024 B from \"t8\" fell through (arena busy)|",
           "T logged=18 unshown=0 owed=0 lost=0 folded=10 live=8 shown=9",
           "B 8 0|0 0", "R ok (noted=18 rec=18)",
           "W t7|busy|1|0", "W t8|busy|1|0", "W t1|busy|1|0", "W t2|busy|1|0",
           "W t3|busy|1|0", "W t4|busy|1|0", "W t5|busy|1|0", "W t6|busy|1|0",
           "W -|busy|10|0"],
    "s8": ["L 01|1024 B from \"t0\" fell through (arena busy)|",
           "L 02|1024 B from \"t1\" fell through (arena busy)|",
           "L 03|1024 B from \"t2\" fell through (arena busy)|",
           "L 04|1024 B from \"t3\" fell through (arena busy)|",
           "L 05|1024 B from \"t4\" fell through (arena busy)|",
           "L 06|1024 B from \"t5\" fell through (arena busy)|",
           "L 07|1024 B from \"t6\" fell through (arena busy)|",
           "L 08|1024 B from \"t7\" fell through (arena busy)|",
           "L 09|1024 B from \"t8\" fell through (arena busy)|",
           "L 10|fell through: 1 more from \"t5\" (arena busy) in 60s|",
           "L 11|1024 B from \"n0\" fell through (arena busy)|",
           "L 12|1024 B from \"n1\" fell through (arena busy)|",
           "L 13|1024 B from \"n2\" fell through (arena busy)|",
           "L 14|1024 B from \"n3\" fell through (arena busy)|",
           "L 15|1024 B from \"n4\" fell through (arena busy)|",
           "T logged=15 unshown=0 owed=2 lost=0 folded=9 live=8 shown=9",
           "B 8 0|0 0", "R ok (noted=17 rec=17)",
           "W t8|busy|1|0", "W n0|busy|1|0", "W n1|busy|1|0", "W n2|busy|1|0",
           "W n3|busy|1|0", "W n4|busy|1|0", "W t6|busy|1|0", "W t7|busy|1|0",
           "W -|busy|9|2"],
    "s5": ["L 01|1024 B from \"flood\" fell through (arena busy)|",
           "L 02|fell through: 9999+ more from \"flood\" (arena busy) in 0s|",
           "T logged=2 unshown=0 owed=0 lost=3 folded=0 live=1 shown=1",
           "B 10000 0|0 0", "R ok (noted=10003 rec=10003)",
           "W flood|busy|10000|0"],
    "s6": ["L 01|1024 B from \"jump\" fell through (arena busy)|",
           "L 02|fell through: 3 more from \"jump\" (arena busy) in 61s|",
           "T logged=2 unshown=0 owed=0 lost=0 folded=0 live=1 shown=1",
           "B 4 0|0 0", "R ok (noted=4 rec=4)",
           "W jump|busy|4|0"],
}
# s4's second ledger call (pass two of the scenario): nine more falls, every
# one of them a first occurrence for a (possibly reused) row — and the folds
# grew by what eviction owed. Those numbers are the eviction rule's own
# arithmetic, listed with the scenario.

# s9: the door's rendering, built from the renderer's format the way the SD
# module assembles it: ledger line first, then a row per source, and a `Q 0`
# before any fall was counted. The last row is the too-small buffer: the door
# gets nothing, never half a ledger.
_S9_HDR = "# sd: dma_falls 3 shown 2 owed 0 lost 0 folded 0 cache-off 0\n"
_S9_R1  = "# sd:   door (arena busy) 2 fell 1 unlogged\n"
_S9_R2  = "# sd:   dbig " + "(too big)".ljust(12) + " 1 fell 0 unlogged\n"
EXPECT["s9"] = ["Q 0",
                "L 01|1024 B from \"door\" fell through (arena busy)|",
                "L 02|5000 B from \"dbig\" fell through (too big)|",
                "D %d|%s" % (len(_S9_HDR + _S9_R1 + _S9_R2), _S9_HDR.rstrip("\n")),
                _S9_R1.rstrip("\n"), _S9_R2.rstrip("\n"),
                "S 0 0"]

# v1.9.16c F1 (bench C5): lwIP's tcpip task ("tiT", 3072 B) printed a summary line from inside the
# Wi-Fi driver's transmit and overflowed. A caller with under 3 KB of stack left never logs.
EXPECT["s11"] = ["F 0 0", "F 1024 0", "F 3071 0", "F 3072 1", "F 8192 1"]
EXPECT["s10"] = ["L 01|1024 B from \"abcdefghijklmnopqrstuvwx\" fell through (arena busy)|",
                 "L 02|fell through: 1 more from \"abcdefghijklmnopqrstuvwx\" (arena busy) in 65s|",
                 "L 03|4096 B from \"bound\" fell through (arena busy)|",
                 "L 04|4097 B from \"bound\" fell through (too big)|",
                 "T logged=4 unshown=0 owed=0 lost=0 folded=0 live=3 shown=3",
                 "B 3 0|1 0", "R ok (noted=4 rec=4)",
                 "W abcdefghijklmnopqrstuvwx|busy|2|0",
                 "W bound|busy|1|0", "W bound|big|1|0"]

def behaviors(exe):
    for scen in ("s1", "s2", "s3", "s4", "s5", "s6", "s8", "s9", "s10", "s11"):
        got = run(exe, scen)
        ck(got == EXPECT[scen], f"{scen}: the driver's transcript is the lines §8 promises"
                                + ("" if got == EXPECT[scen] else f"\n    got: {got}"))
    soak = run(exe, "s7")
    n = [l for l in soak if l.startswith("N ")]
    ck(n and n[0] == "N 4", "s7: a 30,000-fall saturating source costs verbatim once, "
       "one summary, then the 9999+ silence; plus the boot's two"
                            + ("" if n else f"\n    got: {soak}"))
    ck(soak[0] == "L 01|18640 B from \"disp_ring\" fell through (too big)|" and
       sum(1 for l in soak if l.startswith("L ")) == 4,
       "s7: the first line is the verbatim §8 keeps, and the soak's shout stays at "
       "one plus one per window")
    T = [l for l in soak if l.startswith("T ")]
    ck(T == ["T logged=4 unshown=0 owed=0 lost=20000 folded=0 live=3 shown=3"] and
       [l for l in soak if l.startswith("R ")] == ["R ok (noted=30002 rec=30002)"],
       "s7: the ledger is whole — the row's cap holds 10,000, the 20,000 beyond it "
       "are named as lost, and every fall the driver noted is one or the other"
                            + ("" if T else f"\n    got: {soak}"))
    boot = [l for l in soak if l.startswith("L ") and "\"boot\"" in l]
    ck(len(boot) == 2 and "(too big)" in boot[0] and "(arena busy)" in boot[1],
       "s7: the boot's two distinct shapes survive a 30,000-fall flood: each got its "
       "own verbatim line, in its own bucket")

# ------------------------------------------------------------------ mutations
# Each of these must make at least one scenario above fail: an assertion that
# no mutation can falsify is not an assertion. The names are what the patch
# below looks for in the lifted text; the comment says what the mutation means.
MUTATIONS = [
    ("window closed", "ORB_SD_DMA_FALL_WINDOW_US)", "0ull)"),
    ("verbatim re-logs", "r->verbatim_shown  = 1;", "r->verbatim_shown  = 0;"),
    ("summary never clears pending", "r->pending = 0;\n    }",
     "r->pending += 0;\n    }"),
    ("counts not saturating", "r->total     = 10000u;", "r->total += 1u;"),
    ("folds dropped on eviction", "orb_sd_dma_fall_fold(r);", "(void)0;"),
    ("eviction never folds the owed count", "s_fold_owed[b] += r->pending;",
     "s_fold_owed[b] += 0;"),
    ("F1: the room test off by one", "return stack_left >= (uint32_t)ORB_SD_DMA_FALL_LOG_STACK;",
     "return stack_left > (uint32_t)ORB_SD_DMA_FALL_LOG_STACK;"),
    ("F1: the room test waved through", "return stack_left >= (uint32_t)ORB_SD_DMA_FALL_LOG_STACK;",
     "return 1;"),
    ("the clock jump ignored", "r->last_emitted_us = now_us;\n        since_last = 0;",
     "since_last = 0;"),
]

def bites(exe):
    """True when at least one scenario's transcript stopped matching."""
    if any(run(exe, s) != EXPECT[s] for s in EXPECT):
        return True
    return [l for l in run(exe, "s7") if l.startswith("N ")] != ["N 4"]

def mutations(text, hdr, tmp):
    for label, old, new in MUTATIONS:
        mtext = text.replace(old, new, 1)
        ck(mtext != text, f"mutation {label}: the source still contains `{old[:40]}...`")
        exe, err = build(tmp, mtext, hdr)
        if not ck(exe is not None, f"mutation {label} still compiles"):
            continue
        ck(bites(exe), f"mutation {label}: at least one scenario's transcript changed")

def main():
    mode = "mutations" if "--mutations" in sys.argv[1:] else "checks"
    src = open(SRC, encoding="utf-8").read()
    hdr = open(os.path.join(HERE, "..", "main", "sd", "orb_sd_dma.h"),
               encoding="utf-8").read()
    pins(src)
    with tempfile.TemporaryDirectory() as tmp:
        exe, err = build(tmp, src, hdr)
        if not ck(exe is not None, "the lifted region compiles as C99:\n" + err):
            report(mode); return
        ck(not err.strip(), "the lifted region compiles warning-clean")
        if mode == "checks":
            behaviors(exe)
        else:
            mutations(src, hdr, tmp)
    report(mode)

def report(mode):
    bad = [w for ok, w in CHECKS if not ok]
    for ok, w in CHECKS:
        print(("ok    " if ok else "FAIL  ") + w)
    print(f"\n{len(CHECKS) - len(bad)}/{len(CHECKS)} {'mutation ' if mode == 'mutations' else ''}checks")
    sys.exit(1 if bad else 0)

if __name__ == "__main__":
    main()

